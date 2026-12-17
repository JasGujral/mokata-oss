"""TM.S5 — ONE write path: journal always, flush when healthy (doc 48 E3 + C1 + C5).

Every durable TEAM write lands in a crash-safe LOCAL journal FIRST, then flushes to Postgres in
batches. Healthy and offline use the SAME path — offline just means the flush waits. This is the
opposite of the old silent fallback (doc 48 finding 3): nothing diverges silently, nothing is
lost, and a broken connection degrades to an EXPLICIT, journaled work-locally state that
`mokata sync` reconciles later.

Three correctness guarantees ride the flush:
  * **CAS (doc 48 C1):** each memory write carries the `revision` it was based on; the flush is a
    compare-and-set. A lost-update (a concurrent writer advanced the row) SURFACES as a conflict —
    never a silent last-writer-wins. Conflicts are resolved through the human gate in `mokata sync`.
  * **Approval inheritance (doc 48 C5 / P2):** each journal entry records the LEDGER ID of the
    human approval that authorised it; the flush re-records that id, so deferred durability is
    never deferred consent — the flush inherits the original gate decision, never bypasses it.
  * **Per-publish secret-scan (P2):** every payload is scanned again at flush time; a secret is a
    hard block (that entry is not published), independent of the earlier approval.

MS.S5 (M-5) makes the flush EXACTLY-ONCE across processes. Two Claude Code windows on one repo are
two OS processes sharing ONE journal file, and the flush had no identity: both snapshotted the same
pending list and both applied it. The second apply lost its CAS (the row it was inserting/updating
was already there — put there by its own sibling) and was recorded as a CONFLICT: a PHANTOM
self-conflict, warning the user about a write that had in fact succeeded. Two mechanisms close it:

  * **Single flusher (the mutex).** A flush takes a NON-BLOCKING cross-process `oslock` on a sidecar
    beside the journal and re-reads the pending set INSIDE it. A process that finds the lock held
    SKIPS quietly — it never waits, never connects, and never probes: the holder is flushing the
    SAME shared journal, so the skipper's entries are already in the batch the holder reads. No
    daemon, no timer, no background thread.
  * **Idempotent apply.** A CAS miss is no longer conflict-by-assumption. The remote row is read and
    compared to the end state the entry wants: if it is ALREADY that state (a sibling flush — or
    this machine's own pre-crash flush — landed it), the entry is marked flushed, never conflicted
    and never applied twice. A row that diverges (different content) is a REAL concurrent-writer
    conflict and surfaces exactly as it always has.

Together they hold across the ugly cases: two windows racing, a crash mid-flush (the OS lock dies
with the process; the next flush re-applies the un-acked entries idempotently), and two SEPARATE
journals (worktrees) flushing overlapping writes to one shared DB — where the mutex does not apply
but the idempotent apply still yields exactly-once.

Local mode is untouched: `record_team_write` is a no-op guard in local mode (there is no team
write path), so zero-config stays byte-for-byte the default. The journal file is append-only
JSONL (crash-safe: state is replayed, never rewritten in place).

J-PERF makes the READ path stop paying for that history. Every team-mode read replayed the ENTIRE
file — `pending`/`pending_count`/`conflicts`/`blocked` each re-opened and re-parsed it, so one
`flush` replayed three times and the memory overlay replayed once per read — and the append-only
file never shrank, so every read got slower for the life of the repo. Two changes, no new infra:

  * **The replay is cached on file identity** (`(st_mtime_ns, st_size)`, re-stat'd on EVERY access).
    Sound because BOTH writers of the file hold the append lock and move that pair one-directionally
    — see `_identity` for the full argument, including the cross-process case.
  * **A settled flush compacts** past `COMPACT_FLUSHED_THRESHOLD` flushed entries. Append-only is
    still the rule for every WRITE; compaction is a separate, atomic (`R-MAN`), append-locked
    rewrite that only ever REMOVES whole lines that the replay has already resolved to FLUSHED —
    entries whose audit record lives durably on the LEDGER, not here. See `TeamJournal.compact`.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations
from .swallow import swallowed

import json
import os
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from . import TEMP_LOCAL_DIRNAME, run_mode as _rm, teamdb
from .atomicfile import atomic_write_text, lock_path_for
from .degrade import FAILURE_SCHEMA, note_degraded
from .memory import edges as _edges                   # DB.S7a — the ONE edge projection
from .memory import item as _item                     # DB.S7a — `now_iso`, the one clock
from .memory.backends import scope_columns_from_doc   # DB.S2b — the ONE scope-column projection
from .oslock import DEFAULT_TIMEOUT, file_lock
from .errors import DegradedCapability

JOURNAL_FILENAME = "team_journal.jsonl"

# MS.S5 (M-5) — the single-flusher mutex. A dot-prefixed sidecar BESIDE the journal (never the
# journal file itself, which is appended to under the lock), so the lock is keyed on exactly the
# journal a set of processes shares. Held only for the duration of one flush pass; being an OS
# advisory lock it dies with the process, so a crashed flusher leaves nothing to reap.
FLUSH_LOCK_FILENAME = ".team_journal.jsonl.flush.lock"

# Non-blocking by construction: ONE attempt, then skip. A flush never waits on another flusher —
# the holder is draining the same shared journal, and an un-drained entry simply stays pending for
# the next touchpoint (work-locally, nothing lost).
FLUSH_LOCK_TIMEOUT = 0.0

# MS.S8 — the APPEND lock. A SECOND, separate sidecar (`lock_path_for`, the standard convention), and
# emphatically NOT the flush mutex above: the flush appends its own markers while holding that mutex,
# so sharing them would self-deadlock (`oslock` is not reentrant across fds).
#
# It exists because `open(path, "a")` is NOT atomic on Windows. POSIX's `O_APPEND` makes "seek to
# EOF, then write" one indivisible step; the Windows CRT has no such handle and EMULATES append mode
# — it seeks to the end (`_lseeki64_nolock`) and then writes, two steps, serialised only between
# THREADS of one process. Two processes therefore both seek to EOF=N and both write at N, and the
# second write lands on top of the first: a record is silently GONE, in a file that still parses.
#
# That is reachable here because appends arrive under THREE different lock contexts that exclude each
# other not at all: a gated write's `append` (under the LEDGER lock, held by the WriteGate across its
# commit closure), the flusher's `mark_flushed`/`mark_conflict`/`mark_blocked` (under the FLUSH mutex
# above), and `resolve`/`recover_stranded_floor` (under NO lock — `sync` runs them after the flush
# mutex is released). A lost `write` record is the data-loss case: a human-approved team write that
# never flushes and never even reports as pending, because it is not in the journal to be counted.
#
# Held across open→write→fsync inside `_append`, so EVERY append site inherits it — they all funnel
# through there. It is a LEAF lock (it takes nothing else while held), so it cannot form a cycle with
# the ledger or flush locks: the only orders it can appear in are LEDGER→APPEND, FLUSH→APPEND and
# ∅→APPEND. Bounded (appends are tiny and uncontended in the common case); a timeout is a genuine
# stuck-lock error and PROPAGATES rather than dropping the write on the floor.
APPEND_LOCK_TIMEOUT = DEFAULT_TIMEOUT

# J-PERF — COMPACTION THRESHOLD. Past this many FLUSHED entries in the replayed state, a successful
# flush rewrites the journal without them (see `TeamJournal.compact`). Deliberately a plain, tunable
# constant rather than a setting: it trades a rare O(n) rewrite against the read cost of carrying
# dead history forever, and there is no user decision in it. 500 is ~a month of heavy team writing
# on one repo — high enough that a normal session NEVER compacts (the flush stays exactly what it
# was), low enough that the file cannot grow without bound for the life of the repo.
COMPACT_FLUSHED_THRESHOLD = 500

# The durable memory ops a journal entry can carry (TM.S5c). Every gated store method passes one so
# the flush picks the right compare-and-set: `put` = a believed-new INSERT-or-conflict, `update` =
# a revision-guarded UPDATE, `delete` = a revision-guarded DELETE (a PRUNE never hard-deletes a
# shared row — a concurrent change SURFACES as a conflict instead).
OP_PUT = "memory_put"
OP_UPDATE = "memory_update"
OP_DELETE = "memory_delete"

# Entry lifecycle (append-only markers, replayed to a status):
_PENDING = "pending"       # waiting to flush
_FLUSHED = "flushed"       # committed to Postgres (done)
_CONFLICT = "conflict"     # CAS lost-update — needs a human decision in `sync`
_BLOCKED = "blocked"       # a secret was found at publish time — needs the secret removed
_DROPPED = "dropped"       # a `kept-remote` resolution discarded the local write


# --------------------------------------------------------------------------- data types
@dataclass
class JournalEntry:
    """One durable team write, buffered locally. `ledger_id` is the id of the human approval
    that authorised it (C5). `base_revision` is the revision the write was based on (None = a
    believed-new row); the flush CAS uses it. `source` is `write` (normal) or `recovery`
    (a row rescued from the SQLite floor — doc 48 finding 3)."""

    id: str
    op: str
    table: str
    key: str
    payload: Dict[str, Any]
    ledger_id: Any = None
    project: Optional[str] = None
    actor: str = "user"
    base_revision: Optional[int] = None
    source: str = "write"


@dataclass
class ConflictView:
    """A surfaced CAS conflict awaiting a human decision in `mokata sync`."""

    id: str
    key: str
    entry: JournalEntry
    detail: str
    remote: Optional[Dict[str, Any]] = None


@dataclass
class ApplyOutcome:
    status: str                      # "ok" | "conflict"
    new_revision: Optional[int] = None
    detail: str = ""
    remote: Optional[Dict[str, Any]] = None
    already_applied: bool = False    # MS.S5 — the row already held this exact end state (no re-apply)


@dataclass
class FlushResult:
    """The verdict of one flush pass. `skipped` = nothing was pushed (work-locally; nothing lost),
    for one of two reasons: the connection wasn't healthy, or (MS.S5) `contended` — another process
    holds the flush mutex and is draining this same journal. `already_applied` counts the entries
    that were found ALREADY landed and marked flushed idempotently (they are counted in `flushed`
    too: they are done). Never raises — a flush is best-effort by construction."""

    flushed: int = 0
    conflicts: int = 0
    blocked: int = 0
    pending: int = 0
    skipped: bool = False
    reason: str = ""
    verdict: Any = None
    contended: bool = False
    already_applied: int = 0


@dataclass
class SyncResult:
    """The verdict of `mokata sync` (manual flush + reconcile). Conflicts are surfaced and
    resolved through the human gate — a conflict left un-decided stays `deferred` (still
    conflicted), never silently last-writer-wins."""

    recovered: int = 0
    flushed: int = 0
    conflicts_found: int = 0
    resolved_local: int = 0
    resolved_remote: int = 0
    deferred: int = 0
    blocked: int = 0
    pending: int = 0
    skipped: bool = False
    reason: str = ""
    verdict: Any = None


# --------------------------------------------------------------------------- the journal
class TeamJournal:
    """The append-only local write journal for team mode. State is REPLAYED from the log, so a
    crash mid-flush loses nothing: an un-acked write simply replays as still-pending on the next
    run. Every WRITE is an append (`_append` is the sole funnel); the only rewrite is J-PERF's
    `compact`, which drops already-flushed lines atomically under the append lock and leaves the
    replayed state — and therefore every caller-visible read — bit-for-bit identical."""

    def __init__(self, path: str) -> None:
        self.path = path
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        # J-PERF — the replay cache. PER INSTANCE and nothing wider: no module-level dict, no
        # daemon, no cross-instance sharing. A `TeamJournal` is constructed per call site, so the
        # cache's whole lifetime is one logical operation — it can never outlive the state it
        # describes the way a process-global cache would.
        self._cache_identity: Optional[tuple] = None
        self._cache: Optional[tuple] = None

    @classmethod
    def for_surface(cls, surface: Any) -> "TeamJournal":
        return cls(cls.path_for(surface))

    @staticmethod
    def path_for(surface: Any) -> str:
        """This surface's journal path, resolved WITHOUT touching the disk.

        DB.S6/I6 — `__init__` creates the parent directory, which is right for a writer and wrong
        for the propose-only detection arm: constructing a journal just to ask "are there any
        conflicts?" would make a read path create `.mokata/temp_local/`. The detector resolves the
        path through here and only constructs when the file already exists, so detection writes
        nothing at all — not a row, not a file, not a directory."""
        return os.path.join(surface.mokata_dir, TEMP_LOCAL_DIRNAME, JOURNAL_FILENAME)

    @property
    def flush_lock_path(self) -> str:
        """The single-flusher mutex for THIS journal (MS.S5). Derived from the journal path, so every
        process that shares the journal shares the lock — and a process on a different journal (a
        separate worktree) takes a different one and is free to flush its own entries."""
        return os.path.join(os.path.dirname(self.path) or ".", FLUSH_LOCK_FILENAME)

    @property
    def append_lock_path(self) -> str:
        """The APPEND lock for THIS journal (MS.S8) — distinct from the flush mutex above, which the
        flush already holds when it appends its markers. Keyed on the journal path, so every process
        sharing the file shares the lock."""
        return lock_path_for(self.path)

    # --- append-only writers -------------------------------------------------
    def _append(self, rec: Dict[str, Any]) -> None:
        """One record through the funnel — the single-record case of `_append_all`."""
        self._append_all([rec])

    def _append_all(self, recs: List[Dict[str, Any]]) -> None:
        """The ONE funnel every journal record goes through — and therefore the one place the append
        lock has to be taken (MS.S8). Held across open→write→fsync, because on Windows `open(path,
        "a")` is a SEEK then a WRITE, not an atomic append: without this, a gated write (LEDGER lock)
        and a flusher's marker (FLUSH mutex) can both seek to EOF and both write there, and one
        record is silently overwritten. See `APPEND_LOCK_TIMEOUT`.

        DB.S7d — takes a LIST, and that is the whole atomicity mechanism for a group decision. All
        records are serialised into ONE buffer and written with ONE `write` under ONE lock hold, so
        a set of records either reaches the log together or not at all. Appending them one at a time
        would leave N-1 windows in which a crash lands a half-resolved approval on disk — the
        durable form of exactly the half-decided state `group_decision_refusal` exists to prevent.
        Serialising BEFORE the open matters too: a record that cannot be encoded raises with the
        file untouched rather than after its siblings are already down."""
        if not recs:
            return
        blob = "".join(json.dumps(rec) + "\n" for rec in recs)
        with file_lock(self.append_lock_path, timeout=APPEND_LOCK_TIMEOUT):
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(blob)
                fh.flush()
                try:
                    os.fsync(fh.fileno())    # crash-safe: the write is durable before we return
                except OSError:  # pragma: no cover - fsync is unsupported on some filesystems
                    pass

    def append(self, entry: JournalEntry) -> JournalEntry:
        self._append({"kind": "write", "id": entry.id, "op": entry.op, "table": entry.table,
                      "key": entry.key, "payload": entry.payload, "ledger_id": entry.ledger_id,
                      "project": entry.project, "actor": entry.actor,
                      "base_revision": entry.base_revision, "source": entry.source})
        return entry

    def mark_flushed(self, entry_id: str, *, remote_revision: Optional[int] = None) -> None:
        self._append({"kind": _FLUSHED, "id": entry_id, "remote_revision": remote_revision})

    def mark_conflict(self, entry_id: str, *, detail: str,
                      remote: Optional[Dict[str, Any]] = None) -> None:
        self._append({"kind": _CONFLICT, "id": entry_id, "detail": detail, "remote": remote})

    def mark_blocked(self, entry_id: str, *, detail: str) -> None:
        self._append({"kind": _BLOCKED, "id": entry_id, "detail": detail})

    def resolve(self, entry_id: str, resolution: str, *,
                remote_revision: Optional[int] = None) -> None:
        """Human decision on a conflict (P2). `kept-local` re-queues the local write at the
        CURRENT remote revision (so a re-flush CAS overwrites remote — an explicit choice);
        `kept-remote` drops the local write."""
        self.resolve_group([(entry_id, resolution, remote_revision)])

    def resolve_group(self, decisions: List["Tuple[str, str, Optional[int]]"]) -> None:
        """DB.S7d — commit N human decisions as ONE durable act (`resolve` is the 1-member case).

        A whole-approval verdict that reached the log one record at a time would not be a group
        decision: a crash between two appends replays as an approval where some members are settled
        and the rest are still conflicted, which is precisely the half-decided state the surface
        exists to remove. Routed through `_append_all`, the set is one buffer, one write, one lock
        hold — the members land together or not at all."""
        self._append_all([{"kind": "resolved", "id": eid, "resolution": res,
                           "remote_revision": rev} for eid, res, rev in decisions])

    # --- replay --------------------------------------------------------------
    def _lines(self) -> List[tuple]:
        """Every parseable record as `(raw_line, parsed)`. The RAW line is carried alongside the
        parse for exactly one caller — `compact`, which writes surviving lines back BYTE-FOR-BYTE
        rather than re-serialising them. Re-dumping would be a schema change by accident (key
        order, unicode escaping, separators); keeping the bytes means compaction can only ever
        REMOVE lines, never alter the shape of one."""
        if not os.path.exists(self.path):
            return []
        out: List[tuple] = []
        with open(self.path, encoding="utf-8") as fh:
            for line in fh:
                stripped = line.strip()
                if stripped:
                    try:
                        out.append((line, json.loads(stripped)))
                    except json.JSONDecodeError:  # pragma: no cover - skip a torn last line
                        pass
        return out

    def _records(self) -> List[Dict[str, Any]]:
        return [rec for _line, rec in self._lines()]

    def _identity(self) -> Optional[tuple]:
        """J-PERF — the file-identity the replay cache is keyed on: `(st_mtime_ns, st_size)`, or
        `None` when the journal does not exist (itself a valid, cacheable state: "empty").

        WHY THIS IS A SOUND INVALIDATION SIGNAL. There are exactly TWO writers of `self.path`:
        `_append` (every marker and every write record funnels through it — MS.S8) and `compact`
        (J-PERF). Both hold the APPEND lock, and their effects on the pair are one-directional:
        an append strictly GROWS `st_size`; a compaction strictly SHRINKS it (it only ever removes
        whole lines, and only runs when there is at least one to remove). There is no in-place,
        same-size overwrite anywhere in the module — no `seek`+write, no fixed-width field, no
        truncate-and-rewrite — so a content change without a size change is not a shape this file
        can take. `st_mtime_ns` is the second axis and the defense against the one pathological
        interleaving size alone would miss (append → compact → append back to the identical byte
        count): all three are separate `fsync`'d writes under a lock, which cannot land inside one
        nanosecond tick.

        CROSS-PROCESS. This is a STAT, taken on EVERY access — the cache stores the PARSE, never
        the stat. Another process's append is taken under the same append lock and moves the pair,
        so the very next read here re-parses and sees it. That is the whole cross-process argument:
        we never assume our own writes are the only ones."""
        try:
            st = os.stat(self.path)
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size)

    def _invalidate(self) -> None:
        self._cache_identity = None
        self._cache = None

    def _replay(self):
        """The replayed state, cached on file identity (J-PERF). Re-stats every call (cheap) and
        re-parses ONLY when the journal actually changed — so `flush`'s three reads, and the
        overlay's per-read `pending()`, cost one parse between them instead of one each.

        The cached tuple is returned BY REFERENCE. That is safe because the replayed state is
        read-only by contract: every caller (`pending`/`conflicts`/`blocked`/the overlay/the flush
        loop) reads the entries and builds its own list; nothing mutates a `JournalEntry` it was
        handed. The one mutation in the module (`base_revision` on a `kept-local` resolve) happens
        DURING the build, off the record, not on a returned object."""
        identity = self._identity()
        if self._cache is not None and self._cache_identity == identity:
            return self._cache
        state = self._replay_uncached()
        self._cache_identity = identity
        self._cache = state
        return state

    def _replay_uncached(self):
        return self._replay_records(self._records())

    def _replay_records(self, records):
        entries: Dict[str, JournalEntry] = {}
        status: Dict[str, str] = {}
        conflicts: Dict[str, ConflictView] = {}
        order: List[str] = []
        # J-PERF — the membership set beside `order`. `order` still IS the order (the replay's
        # output shape is unchanged); the set only answers "have I seen this id", which used to be
        # a linear scan of a growing list INSIDE the per-record loop — O(n²) over the journal.
        seen: set = set()
        for rec in records:
            k, rid = rec.get("kind"), rec.get("id")
            if not rid:
                continue
            if k == "write":
                entries[rid] = JournalEntry(
                    id=rid, op=rec.get("op", ""), table=rec.get("table", ""),
                    key=rec.get("key", ""), payload=rec.get("payload", {}),
                    ledger_id=rec.get("ledger_id"), project=rec.get("project"),
                    actor=rec.get("actor", "user"), base_revision=rec.get("base_revision"),
                    source=rec.get("source", "write"))
                status[rid] = _PENDING
                if rid not in seen:
                    seen.add(rid)
                    order.append(rid)
            elif k == _FLUSHED:
                status[rid] = _FLUSHED
                conflicts.pop(rid, None)
            elif k == _CONFLICT:
                status[rid] = _CONFLICT
                if rid in entries:
                    conflicts[rid] = ConflictView(rid, entries[rid].key, entries[rid],
                                                  rec.get("detail", ""), rec.get("remote"))
            elif k == _BLOCKED:
                status[rid] = _BLOCKED
                conflicts.pop(rid, None)
            elif k == "resolved":
                if rec.get("resolution") == "kept-local":
                    status[rid] = _PENDING
                    if rid in entries:
                        entries[rid].base_revision = rec.get("remote_revision")
                    conflicts.pop(rid, None)
                else:                                   # kept-remote → discard the local write
                    status[rid] = _DROPPED
                    conflicts.pop(rid, None)
        return entries, status, conflicts, order

    def pending(self) -> List[JournalEntry]:
        entries, status, _c, order = self._replay()
        return [entries[i] for i in order if status.get(i) == _PENDING]

    def pending_count(self) -> int:
        """The number of approved-but-unflushed team writes waiting locally (CM.S4). O(pending)
        over the replayed status — the count the badge/doctor/MCP surface so a backlog is never
        silent (a team can no longer accumulate local-only writes with zero signal)."""
        _e, status, _c, order = self._replay()
        return sum(1 for i in order if status.get(i) == _PENDING)

    def conflicts(self) -> List[ConflictView]:
        _e, status, conflicts, order = self._replay()
        return [conflicts[i] for i in order if status.get(i) == _CONFLICT and i in conflicts]

    def blocked(self) -> List[JournalEntry]:
        entries, status, _c, order = self._replay()
        return [entries[i] for i in order if status.get(i) == _BLOCKED]

    def has_pending_key(self, key: str) -> bool:
        return any(e.key == key for e in self.pending())

    # --- compaction (J-PERF) -------------------------------------------------
    def flushed_count(self) -> int:
        """How many entries the replay resolves to FLUSHED — the dead weight compaction removes."""
        _e, status, _c, _o = self._replay()
        return sum(1 for s in status.values() if s == _FLUSHED)

    def compact(self) -> int:
        """Rewrite the journal without its FLUSHED entries. Returns the number of lines dropped.

        WHAT IS PRUNABLE, AND WHY IT IS ONLY THIS. A FLUSHED entry is DONE: it is in Postgres, and
        `ledger.record("team_flush", ...)` wrote the durable audit row that links it back to the
        human approval that authorised it (C5). The LEDGER is the audit trail, not the journal —
        nothing in the codebase reads a flushed journal record. The replay is the journal's only
        reader, and its four outputs are consumed solely as `pending`/`pending_count`/`conflicts`/
        `blocked`; a FLUSHED id appears in none of them. So dropping a flushed id's records is
        invisible to every caller, which is precisely the bar.

        Everything else STAYS: PENDING entries (still to flush), CONFLICT entries and their
        `ConflictView` detail (awaiting the human gate in `sync`), BLOCKED entries (awaiting a
        removed secret), and the `base_revision` each carries for its CAS. DROPPED (`kept-remote`)
        entries stay too — they are terminal and unread, but keeping them costs nothing and
        pruning them is a second argument this stage does not need to make.

        Records are filtered BY ID, so an entry's `write` record and its `flushed` marker leave
        together — never one without the other (dropping a marker while keeping its write would
        RESURRECT a flushed write as pending, which is the one way compaction could lose data).

        WHICH LOCK PROTECTS THE REWRITE: the APPEND lock, taken here. NOT the flush mutex — the
        flush mutex excludes other FLUSHERS and nothing else, which is the very gap MS.S8 added the
        append lock to close (a gated write appends under the LEDGER lock, `resolve` under no lock
        at all). Holding the append lock across read→filter→replace is what makes "an append racing
        the compact window" impossible: the appender either lands before we read (its line is in
        `kept`) or blocks until the replace is done (it appends to the new file). Taking it here is
        also cycle-free — the append lock is a LEAF, and FLUSH→APPEND is the order the flusher's own
        `mark_flushed` already runs in. Nothing inside this window calls `_append`, so the
        non-reentrant `oslock` is never asked to nest.

        The rewrite itself is `atomic_write_text` (R-MAN): same-directory temp, fsync, `os.replace`.
        A crash at any point leaves the WHOLE old journal — which is the correct outcome, since the
        old journal is a superset of the new one and simply replays the same live state."""
        dropped = 0
        with file_lock(self.append_lock_path, timeout=APPEND_LOCK_TIMEOUT):
            # Re-read INSIDE the lock: whatever a concurrent appender landed before we got here is
            # part of the input, so it survives into the rewritten file.
            lines = self._lines()
            _e, status, _c, _o = self._replay_records([rec for _l, rec in lines])
            prunable = {rid for rid, s in status.items() if s == _FLUSHED}
            if not prunable:
                return 0
            kept = [raw for raw, rec in lines if rec.get("id") not in prunable]
            dropped = len(lines) - len(kept)
            if not dropped:
                return 0
            # Byte-preserving: `kept` holds the ORIGINAL lines, so the file can only ever have had
            # lines removed. Nothing is written here that was not already in the journal.
            atomic_write_text(self.path, "".join(kept))
        self._invalidate()
        return dropped

    def compact_if_needed(self, *, threshold: Optional[int] = None) -> int:
        """Compact past `threshold` FLUSHED entries; below it, the journal is left byte-untouched.

        The default is resolved HERE, at call time, not bound into the signature — so the module
        constant is the single source of truth and stays patchable (a default argument would
        snapshot it at import and silently ignore every later change)."""
        if threshold is None:
            threshold = COMPACT_FLUSHED_THRESHOLD
        if self.flushed_count() <= threshold:
            return 0
        return self.compact()


# --------------------------------------------------------------------------- record (entry)
def record_team_write(surface: Any, *, op: str, table: str, key: str,
                      payload: Dict[str, Any], ledger_id: Any, project: Optional[str] = None,
                      actor: str = "user", base_revision: Optional[int] = None,
                      source: str = "write") -> Optional[JournalEntry]:
    """The ONE entry point every durable team write calls. Journals the write locally (crash-
    safe) and returns the entry. In LOCAL mode it is a no-op guard (returns None) — there is no
    team write path, so zero-config is completely unaffected."""
    if _rm.read_mode(surface) != _rm.TEAM:
        return None
    entry = JournalEntry(id=uuid.uuid4().hex, op=op, table=table, key=key, payload=payload,
                         ledger_id=ledger_id, project=project, actor=actor,
                         base_revision=base_revision, source=source)
    return TeamJournal.for_surface(surface).append(entry)


# --------------------------------------------------------------------------- CAS apply
# DB.S2b — the flush is a memory WRITE PATH, so it populates the scope/precedence columns like
# every other one. It was easy to miss: the row reaches Postgres through the journal here, NOT
# through `PostgresBackend.put`, so leaving it out would have left team-flushed rows carrying the
# DDL default while locally-written rows carried the truth — a projection gap that only appears in
# team mode, i.e. exactly where the cross-tenant filter runs. The values come from the entry's own
# `doc` via `scope_columns_from_doc`, the same single definition the two `put()`s use.
_INSERT_SQL = (
    f"INSERT INTO {teamdb.MEMORY_TABLE} (id, mtype, subject, status, doc, project, "  # nosec B608
    f"{teamdb.MEMORY_SCOPE_LEVEL_COLUMN}, {teamdb.MEMORY_SCOPE_ID_COLUMN}, "
    f"{teamdb.MEMORY_PIN_COLUMN}, {teamdb.MEMORY_PRIORITY_COLUMN}, "
    f"{teamdb.MEMORY_REVISION_COLUMN}, {teamdb.MEMORY_UPDATED_AT_COLUMN}) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1, now()) ON CONFLICT (id) DO NOTHING"
)
_UPDATE_SQL = (
    f"UPDATE {teamdb.MEMORY_TABLE} SET mtype=%s, subject=%s, status=%s, doc=%s, project=%s, "  # nosec B608
    f"{teamdb.MEMORY_SCOPE_LEVEL_COLUMN}=%s, {teamdb.MEMORY_SCOPE_ID_COLUMN}=%s, "
    f"{teamdb.MEMORY_PIN_COLUMN}=%s, {teamdb.MEMORY_PRIORITY_COLUMN}=%s, "
    f"{teamdb.MEMORY_REVISION_COLUMN}={teamdb.MEMORY_REVISION_COLUMN}+1, "
    f"{teamdb.MEMORY_UPDATED_AT_COLUMN}=now() "
    f"WHERE id=%s AND {teamdb.MEMORY_REVISION_COLUMN}=%s"
)
_SELECT_SQL = (
    f"SELECT doc, {teamdb.MEMORY_REVISION_COLUMN} FROM {teamdb.MEMORY_TABLE} WHERE id=%s"  # nosec B608
)
_DELETE_SQL = (
    f"DELETE FROM {teamdb.MEMORY_TABLE} "  # nosec B608
    f"WHERE id=%s AND {teamdb.MEMORY_REVISION_COLUMN}=%s"
)


def _read_remote(conn: Any, key: str) -> Optional[Dict[str, Any]]:
    """The remote row for `key`, or None when there ISN'T ONE. `None` means EXACTLY that — never
    "we couldn't tell".

    D5 — this used to be `except Exception: return None`, and that swallow was a DATA-LOSS bug, not
    a fallback. `apply_memory_write` reads `None` as "no such row remotely", which on the DELETE
    path is the *success* signal: a transient DB error made the flush mark the entry FLUSHED and
    write a `team_flush` ledger row for a delete that NEVER TOUCHED Postgres. The user's gated PRUNE
    silently didn't prune, and the journal, doctor and the ledger all agreed it had. On the
    INSERT/UPDATE paths the same swallow turned a read failure into a phantom CONFLICT.

    A false success is not a degrade — there is nothing to fall back TO — so the error PROPAGATES.
    The flush loop catches it per-entry, leaves the entry PENDING, and says so loudly (nothing is
    lost; the next healthy flush re-applies it idempotently, MS.S5)."""
    row = conn.execute(_SELECT_SQL, (key,)).fetchone()
    if not row:
        return None
    return {"doc": row[0], "revision": row[1]}


def _canon_doc(value: Any) -> Optional[str]:
    """A `doc` value in a comparable canonical form. The column is TEXT holding the item's JSON, but
    a driver may hand back bytes (or a dict, on a jsonb-typed column), and two equal documents can
    serialise with different key order — so parse-then-re-dump with sorted keys where possible, and
    fall back to the raw string when it isn't JSON. Returns None only when there is nothing to
    compare (which never counts as a match)."""
    if value is None:
        return None
    if isinstance(value, (bytes, bytearray)):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:              # pragma: no cover - undecodable bytes never match
            return None
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True)
    if isinstance(value, str):
        try:
            return json.dumps(json.loads(value), sort_keys=True)
        except (json.JSONDecodeError, ValueError):
            return value                        # not JSON — compare the raw text
    return str(value)                           # pragma: no cover - defensive


def _doc_mapping(value: Any) -> Dict[str, Any]:
    """DB.S2b — a journal payload's `doc` as a plain mapping, for projecting the scope columns.

    Same input variety `_canon_doc` already copes with (a JSON string, or a dict when the column is
    jsonb-typed), and the same refusal to raise: anything unparseable degrades to `{}`, which
    `scope_columns_from_doc` turns into the item model's defaults. A malformed doc must not fail a
    flush — and defaulting lands the row at the NARROWEST scope, which is the direction that
    cannot leak."""
    if isinstance(value, dict):
        return value
    if isinstance(value, (bytes, bytearray)):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:              # pragma: no cover - undecodable bytes
            return {}
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (json.JSONDecodeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _already_applied(remote: Optional[Dict[str, Any]], entry: JournalEntry) -> bool:
    """MS.S5 (M-5) — does the remote row ALREADY hold exactly the end state this entry wants?

    This is the phantom-self-conflict test. A CAS miss means only "the row is not where I thought it
    was"; it does NOT mean someone else's change is about to be lost. When the remote content is
    IDENTICAL to what this entry would write, the write has already landed — put there by a sibling
    process flushing the same approved write, or by this machine's own flush before it crashed. The
    entry is done: re-applying it would be a double-apply and calling it a conflict would warn about
    a write that in fact succeeded. Content-equality (not provenance) is deliberately the test: if
    the shared row already says exactly what we were approved to make it say, the end state is the
    approved one, whoever typed it.

    Anything else — a different doc, a row that is absent when we expect one — is a REAL conflict and
    is returned to the human gate unchanged."""
    if remote is None:
        return False
    mine = _canon_doc(entry.payload.get("doc"))
    if mine is None:
        return False
    return _canon_doc(remote.get("doc")) == mine


# --------------------------------------------------------------- DB.S7a · the edge projection
# The attribute the v5 capability probe is memoized under, ON THE CONNECTION. Per-connection
# because that is what the answer is about: one flush applies several entries against one
# connection, and re-asking the catalog per entry would be a round trip per write to learn
# something that cannot change mid-flush (only `team init` creates the table, and it is not
# running concurrently with this — the single-flusher mutex sees to that).
_EDGES_PRESENT_ATTR = "_mokata_edges_present"


def _edges_present(conn: Any) -> bool:
    """Does the shared store carry the v5 edge table? Probed, memoized, and FAIL-CLOSED.

    **This is what "a v4 team degrades byte-identically" is made of (E3).** A v4 store has no
    `mokata_memory_edges`, so this returns False and `_project_edges_for` below does nothing at
    all: the flush issues exactly the statements it issued before DB.S7a, in the same order, with
    the same outcomes. Nothing about the CAS, the conflicts, the markers or the ledger moves.

    It must be a PROBE and not a try/except around the projection, and the reason is specific to
    Postgres: a statement that errors inside an open transaction ABORTS that transaction, so a
    "just try it and catch the missing table" projection would poison the approval group's
    transaction and turn a v4 store's every flush into a rollback. Asking first is the only shape
    that degrades instead of breaking.

    HONEST BOUNDARY of the per-connection memo, stated rather than left to be discovered: a process
    that probed a v4 store and cached False keeps that answer for the life of the connection, so if
    a TEAMMATE migrates the store to v5 underneath it, this process stops short of projecting until
    its connection is replaced. That is a lag, not a loss, and the reason it is acceptable is the
    same reason the projection can be derived at all — the inline doc fields are authoritative and
    still flush normally, and the next `team init` backfill re-derives every missing edge
    idempotently. Re-probing per entry would trade a real per-write round trip for a window that
    closes itself.
    """
    cached = getattr(conn, _EDGES_PRESENT_ATTR, None)
    if cached is not None:
        return bool(cached)
    try:
        row = conn.execute("SELECT to_regclass(%s)", (teamdb.EDGES_TABLE,)).fetchone()
        present = bool(row and row[0])
    except Exception as exc:
        # D5 — deliberately BROAD, deliberately fail-CLOSED, and LOUD. There is no narrower class
        # worth naming: an old server without `to_regclass`, a driver error and an injected double
        # that does not model the catalog all mean the same thing to this caller — we could not
        # establish that the table is there, and unknown is not permission.
        #
        # But it is NOT silent, and that distinction matters more here than the fallback does. A
        # genuinely v4 store answers this probe successfully with NULL and never reaches this
        # handler, so arriving here means something ELSE went wrong on a store that may well be v5
        # — and the consequence is a projection that quietly stops tracking its docs. The notice is
        # what makes that recoverable: it names the drift and the fix (`mokata team init`, whose
        # backfill re-derives the whole projection). Once per subsystem per process, so a flush of
        # fifty entries cannot turn one bad connection into fifty lines.
        swallowed()
        note_degraded("memory-edges", FAILURE_SCHEMA, detail=str(exc),
                      fallback="edge projection skipped — the item write is unaffected",
                      fix="run `mokata team init` to (re-)provision and re-derive the edges")
        present = False
    # No try/except on the memoization, and that is a decision rather than an omission: psycopg3's
    # Connection is a plain class (no `__slots__` — checked against the live driver), so this cannot
    # fail for any connection mokata actually uses. A guard here would hide a genuinely novel
    # connection object behind a silent per-entry re-probe instead of surfacing it.
    setattr(conn, _EDGES_PRESENT_ATTR, present)
    return present


def _project_edges_for(conn: Any, entry: JournalEntry) -> None:
    """Maintain the edge projection for an entry whose compare-and-set JUST MATCHED.

    **CAS-guarded by CONSTRUCTION, not by a second CAS (E4).** Every call site below sits on the
    `rowcount > 0` branch — the branch reached only when Postgres itself decided this writer won
    the row. A losing writer returns a conflict several lines earlier and never arrives here, so
    two writers racing one item can no more produce two conflicting edge sets than they can produce
    two item rows. Inventing a revision column for edges would have added a second, weaker CAS over
    data that is derived from the first one's result.

    It also runs INSIDE whatever transaction the caller holds. For a multi-entry approval group
    that is the group's explicit BEGIN/COMMIT (I1), so a rollback takes the edges with it: an
    approval that does not land as a whole leaves no half of it behind, edges included.

    Skipped entirely when the entry carries no parseable doc — the projection is derived FROM the
    doc, so no doc means nothing to derive, not an error.
    """
    if not _edges_present(conn):
        return
    doc = _doc_mapping(entry.payload.get("doc"))
    if not doc:
        return
    doc = dict(doc)
    doc.setdefault("id", entry.payload.get("id") or entry.key)
    _edges.project_edges(conn, teamdb.EDGES_TABLE, doc, now=_item.now_iso(), placeholder="%s",
                         # C5 / P2 — the edge rows carry the SAME approval id the item write
                         # inherits, so the audit trail from a relation back to the human decision
                         # that created it is a column, not an inference.
                         approval_ledger_id=entry.ledger_id)


def _close_edges_for(conn: Any, entry: JournalEntry) -> None:
    """A gated PRUNE (`OP_DELETE`) removed the item — close its OPEN edges, never delete them.

    Never-delete applies to the projection too. The item row is gone (that is what a prune IS), but
    the relations it asserted were TRUE for a while, and a closed window says so honestly while a
    `DELETE FROM memory_edges` would erase the only record that they ever held. Same CAS guarantee
    as `_project_edges_for`: reached only after the revision-guarded DELETE matched a row.
    """
    if not _edges_present(conn):
        return
    now = _item.now_iso()
    for kind in _edges.WIRED_KINDS:
        sql, params = _edges.close_withdrawn_sql(teamdb.EDGES_TABLE, kind, (), placeholder="%s")
        conn.execute(sql, (now, entry.payload.get("id") or entry.key, kind, *params))


def apply_memory_write(conn: Any, entry: JournalEntry) -> ApplyOutcome:
    """Compare-and-set a memory write against the shared table (doc 48 C1). A believed-new row
    is an INSERT ... ON CONFLICT DO NOTHING; an update is a revision-guarded UPDATE; a delete
    (TM.S5c — the gated PRUNE path) is a revision-guarded DELETE. A row that doesn't match is a
    CONFLICT — never a silent overwrite and never a silent hard-delete of a shared row.

    MS.S5 (M-5): a CAS miss is checked for IDEMPOTENCY first. If the remote row already holds this
    entry's exact end state (`_already_applied` — or, for a delete, is already gone), the write has
    already landed and the entry is `ok`/`already_applied`: marked flushed, not re-applied, and NOT
    reported as a conflict. Only a genuine divergence still surfaces as a conflict."""
    p = entry.payload
    # DB.S2b — the scope/precedence columns are projected from the entry's OWN `doc`, so a flushed
    # row lands in Postgres as faithful a projection as a locally-`put()` one. `_doc_mapping`
    # degrades to `{}` on an unparseable payload, which `scope_columns_from_doc` turns into the
    # item model's defaults (personal/''/false/0) — the narrowest scope, which leaks nothing.
    cols = (p.get("mtype"), p.get("subject"), p.get("status"), p.get("doc"), p.get("project"),
            *scope_columns_from_doc(_doc_mapping(p.get("doc"))))
    if entry.op == OP_DELETE:
        # TM.S5c — a PRUNE in team mode. Revision-guarded so a concurrent writer's change is NOT
        # silently destroyed: the delete only lands if the row is still at the base revision.
        if entry.base_revision is None:
            # No known base (an item read off a non-revision backend). If it isn't remote there is
            # nothing to lose (ok); if it IS, we can't safely CAS-delete → surface a conflict.
            remote = _read_remote(conn, entry.key)
            if remote is None:
                return ApplyOutcome("ok")
            return ApplyOutcome("conflict",
                                detail="cannot delete without a known base revision — the row "
                                       "exists remotely (a concurrent state)", remote=remote)
        cur = conn.execute(_DELETE_SQL, (p.get("id"), entry.base_revision))
        if (getattr(cur, "rowcount", 0) or 0) > 0:
            _close_edges_for(conn, entry)      # DB.S7a — the pruned item's edges CLOSE, never drop
            return ApplyOutcome("ok")
        remote = _read_remote(conn, entry.key)
        if remote is None:
            # MS.S5 — the row is already GONE: this same delete already landed (a sibling flush, or
            # our own pre-crash one). The end state is the approved one → flushed, not conflicted.
            return ApplyOutcome("ok", already_applied=True,
                                detail="already applied — the row is already gone (this delete "
                                       "landed in an earlier/other flush)")
        return ApplyOutcome("conflict",
                            detail=(f"remote revision advanced past base {entry.base_revision} "
                                    "(the row changed or was already removed) — a concurrent "
                                    "writer touched this row"),
                            remote=remote)
    if entry.base_revision is None:
        cur = conn.execute(_INSERT_SQL, (p.get("id"), *cols))
        if (getattr(cur, "rowcount", 0) or 0) > 0:
            _project_edges_for(conn, entry)    # DB.S7a — the row landed; project its edges with it
            return ApplyOutcome("ok", new_revision=1)
        remote = _read_remote(conn, entry.key)
        if _already_applied(remote, entry):
            return ApplyOutcome("ok", new_revision=(remote or {}).get("revision"),
                                already_applied=True,
                                detail="already applied — the remote row already holds this exact "
                                       "write (an earlier/other flush landed it)")
        return ApplyOutcome("conflict",
                            detail="a row with this id already exists remotely (concurrent create)",
                            remote=remote)
    cur = conn.execute(_UPDATE_SQL, (*cols, p.get("id"), entry.base_revision))
    if (getattr(cur, "rowcount", 0) or 0) > 0:
        _project_edges_for(conn, entry)        # DB.S7a — only the CAS WINNER projects (E4)
        return ApplyOutcome("ok", new_revision=int(entry.base_revision) + 1)
    remote = _read_remote(conn, entry.key)
    if _already_applied(remote, entry):
        return ApplyOutcome("ok", new_revision=(remote or {}).get("revision"),
                            already_applied=True,
                            detail="already applied — the remote row already holds this exact write "
                                   "(an earlier/other flush landed it)")
    return ApplyOutcome("conflict",
                        detail=(f"remote revision advanced past base {entry.base_revision} "
                                "(lost update) — a concurrent writer changed this row"),
                        remote=remote)


# --------------------------------------------------------------------------- flush
class _JournalUnavailable(DegradedCapability):
    pass


def _default_connect(surface: Any, environ: Optional[dict]) -> Any:
    env = os.environ if environ is None else environ
    # Resolve the CONFIGURED shared-DB env-var NAME (C-1) so the flush connects to the SAME DB
    # memory reads/health resolve — a custom `team connect --dsn-env` no longer strands writes.
    from .dsn import resolve_dsn_env
    dsn = (env.get(resolve_dsn_env(surface)) or "").strip()
    if not dsn:
        return None
    from .memory._pg import get_connection
    try:
        # `get_connection` funnels EVERY failure it can produce — a missing psycopg (the optional
        # extra) and any connect/timeout failure alike — into the typed unavailable we hand it, so
        # this is the whole raisable set. The caller degrades LOUDLY on `None` (the flush returns
        # `skipped` with "no reachable connection", journal intact — nothing lost).
        return get_connection(dsn, _JournalUnavailable)
    except _JournalUnavailable:
        return None


def _default_scan(entry: JournalEntry) -> list:
    """Per-publish secret-scan of the payload (P2). Egress-strength (`for_send`) — a durable
    shared write leaves this machine, so it is held to the outbound bar."""
    from .govern.secrets_scan import scan
    return scan(text=json.dumps(entry.payload), path=entry.key, for_send=True)


