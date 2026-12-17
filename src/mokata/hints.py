"""0.0.27 P14 `ID-NEXT-STEP-HINTS` — the next step, DERIVED from what mokata recorded, never guessed.

px0 shows a random tip fetched from its website. mokata says what THIS run owes next — "approve the
approach", "3 ACs have no test", "tests ran before your last write: re-run", "reviewed: land it" —
from the run's own recorded state, offline, with every hint citing the fact it came from. The rule
is summarised here.

ONE derivation, three surfaces: `mokata suggest` (no arguments), the MCP `suggest` tool (no
arguments), the IDE Activity panel (`/api/hints`); and bare `mokata`'s "next:" line. All four call
`derive_batch` / `derive`, so they cannot disagree.

THE ANSWER — `status` is exactly one of (doc 85 §7g: an absent answer and a real one never share a
representation):
  * `hints`   — one or more hints apply;
  * `none`    — ONLY from a positive fact: the run is recorded finished (rung C0);
  * `unknown` — a store the ladder needed could not be read, or a read hit its bound before the
                fact was settled; the reason names the store. Never rendered as "nothing to do".

THE RULE — at most: every R2 (a proposal waiting on you) + ONE pipeline hint (tier B or the tier C
ladder, never both) + R12. Tier B (writes are blocked) suppresses tier C, so a hint never says
"develop" while development writes are blocked; the tier C ladder is first-match, so two hints can
never give contradicting advice (`test_no_two_hints_give_conflicting_advice` checks the product).

  R1   identity: no run / several runs, none identifiably yours
  R2   an unapproved proposal for this run or its session chain        → mokata approve <id>
  B·R4 a spec amendment is open (development writes blocked)           → /mokata:spec
  B·R3 the newest gate decision blocks, nothing written since (live)   → the gate's unblock
  B·R3e the same block, in a session that ended                        → mokata resume
  C0   run finished (RUN_FINISHED or checkpoint completed_at)          → status none
  C1   approach not approved  C2 no emitted spec  C3 ACs with no test  C4 amendment owes RED
  C5   mapped tests never run C6 not current (a write / Bash call / test edit after the last suite)
  C6u  currentness cannot be settled (a read bound)                    → re-run (clears itself)
  C7   failing at the last run  C8 review missing/failed/stale/changed since  C9 reviewed → ship
  R12  the code graph is adopted but not built                         → mokata graph build

NEVER: a hint writes, spawns, calls git / the graph / the proof trace / a model, or reads a key. It
is text plus a command string; the human runs the command, and that command asks for its own
consent (P2). No caching anywhere in here — the cost is bounded by the run's state, not the repo.

WHAT AN ANSWER DEPENDS ON (0.0.28 F `HINTS-UNIFY-RESUME`) — so a cache of it (the SessionStart
resume line, `bootstrap.refresh_resume_hint`) needs no hand-typed key:
  * `basis.inputs` — every path the derivation READ, captured while it ran (a Python audit hook,
    armed only inside `derive_batch`): file opens for reading, directory listings (`basis.listed`)
    and SQLite databases (+ their `-wal`), under the repo. A file it never read cannot be in it.
  * `valid_until` — the earliest moment the SAME inputs give a different answer: a heartbeat
    leaving the 15-minute liveness window, a passed review leaving its age bound, a proposal
    expiring. None when no such boundary applies (the inputs alone decide).

READS (each three-state — ABSENT / UNREADABLE / OK — and read-only):
  run identity `run_resolver.resolve_run` · approach `approved_approach__<run>` · spec
  `emitted_spec__<run>` · amendment `spec_amend__<run>` · RED set `tdd_phase__<run>` · test record
  `test_runs__<run>` · checkpoint `pipeline_run__<run>` · proposals `approval.pending_strict` · gate
  decisions + Bash calls `EventStore.read_run_readonly` (bracketed, writes nothing) · review verdicts
  + finishes: the progress log, read BACKWARD once per batch until each run's start · writes: the
  snapshot timeline (bounded by its own pruning), read once per batch · the code graph: one `os.path.exists`.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .errors import ControlSignal, MokataError
from .gate_blocks import epoch_of     # stdlib-only; per line of the log scan, so not per call
from .plugin_runtime import slash_command

HINTS_VERSION = 1
STATUS_HINTS, STATUS_NONE, STATUS_UNKNOWN = "hints", "none", "unknown"

#: rule ids (the IDE, the CLI and the tests switch on these)
R_INIT, R_NO_RUN, R_AMBIGUOUS = "init", "no-run", "ambiguous"
R_APPROVE = "approve"
R_AMEND_OPEN, R_GATE, R_GATE_ENDED = "amend-open", "gate-block", "gate-block-ended"
C_APPROACH, C_SPEC, C_UNMAPPED, C_RED_OWED, C_NEVER_RUN = (
    "approach", "spec", "unmapped-acs", "red-owed", "never-run")
C_RERUN, C_RERUN_UNSURE, C_FAILING = "rerun", "rerun-unsure", "failing"
C_REVIEW, C_REVIEW_FAILED, C_SHIP, C_FINISHED = "review", "review-failed", "ship", "finished"
R_GRAPH = "graph-unbuilt"

#: the ADVICE each rule gives — what the conflict property test reasons over
ADVICE = {R_INIT: "init", R_NO_RUN: "start", R_AMBIGUOUS: "pick-run", R_APPROVE: "approve",
          R_AMEND_OPEN: "writes-blocked", R_GATE: "writes-blocked", R_GATE_ENDED: "resume",
          C_APPROACH: "approve-approach", C_SPEC: "spec", C_UNMAPPED: "test",
          C_RED_OWED: "test", C_NEVER_RUN: "run-tests", C_RERUN: "re-run",
          C_RERUN_UNSURE: "re-run", C_FAILING: "develop", C_REVIEW: "review",
          C_REVIEW_FAILED: "develop", C_SHIP: "ship", C_FINISHED: "done", R_GRAPH: "build-graph"}

#: a session with no end marker and activity within this window is live (the IDE's own window) —
#: `session_index.LIVE_SECS`, so the cached resume key judges the window the same way (0.0.29 F)
from .session_index import LIVE_SECS  # noqa: E402  (stdlib-only)
#: one test id / text field longer than this is clipped when shown
TEXT_MAX = 120
#: gate decisions / tool calls read per run (newest) — see `_gate_facts` for why the gate answer
#: is complete at ANY limit ≥ 1, and `_bash_after` for what a full page of tool calls means
EVENT_ROWS = 500
#: timeline / progress-log reads tolerate this much clock skew between writers (seconds)
SKEW = 5.0
#: the progress log's backward-scan bound (the same 8 MiB the ship gate reads under)
LOG_BYTE_CAP = 8 * 1024 * 1024
_BLOCK = 64 * 1024


class HintRefused(MokataError):
    """A hint with no cited fact — a guess. Never constructed (HARD: a bug in a rule, not a state
    of the repo — there is no floor to fall back to)."""


@dataclass(frozen=True)
class Cite:
    """The recorded fact a hint came from: which store, which row/key, when."""
    source: str
    ref: str
    at: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {"source": self.source, "ref": self.ref, "at": self.at}


@dataclass(frozen=True)
class Hint:
    rule: str
    text: str
    command: str
    cites: Tuple[Cite, ...]
    writes: bool = False          # the command makes a (gated) durable write — it will ask
    optional: bool = False        # offered, not owed (C0's "start the next run")

    def __post_init__(self) -> None:
        if not self.cites:
            raise HintRefused(f"hint '{self.rule}' cites no recorded fact — a hint is derived, "
                              "never guessed")

    @property
    def key(self) -> str:
        """The dismissal key: the rule + THIS hint's own cited facts — an unrelated run's events,
        a token spend or the shared log growing never change it; its own fact changing does."""
        raw = json.dumps([self.rule, [[c.source, c.ref, c.at] for c in self.cites]],
                         sort_keys=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> Dict[str, Any]:
        return {"rule": self.rule, "advice": ADVICE.get(self.rule, ""), "text": self.text,
                "command": self.command, "writes": self.writes, "optional": self.optional,
                "key": self.key, "cites": [c.to_dict() for c in self.cites]}


# ------------------------------------------------------------------------------------ helpers

def _clip(s: Any, n: int = TEXT_MAX) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _ago(t: Optional[float], now: float) -> str:
    if not t:
        return "at an unknown time"
    s = max(0, int(now - t))
    if s < 60:
        return f"{s}s ago"
    if s < 3600:
        return f"{s // 60} min ago"
    if s < 86400:
        return f"{s // 3600} h ago"
    return f"{s // 86400} d ago"


def _epoch(ts: Any) -> float:
    if isinstance(ts, (int, float)) and not isinstance(ts, bool):
        return float(ts)
    return epoch_of(ts)


def _names(ids: Sequence[str], n: int = 3) -> str:
    shown = ", ".join(_clip(i, 60) for i in ids[:n])
    return shown + (f" and {len(ids) - n} more" if len(ids) > n else "")


class _Unknown(ControlSignal):
    """A fact the ladder needed could not be settled. Carries the honest reason. A CONTROL signal,
    not a failure: caught one frame up (`derive_batch`), where it becomes `status: unknown`."""


@dataclass
class _Read:
    """Byte / row counts of one batch — reported in `basis.read`, so V-SCALE can assert them."""
    log_bytes: int = 0
    timeline_lines: int = 0
    event_rows: int = 0
    state_files: int = 0

    def to_dict(self) -> Dict[str, int]:
        return {"log_bytes": self.log_bytes, "timeline_lines": self.timeline_lines,
                "event_rows": self.event_rows, "state_files": self.state_files}


# ----------------------------------------------------------------------- per-run state reads

def _state_dir(root: str) -> str:
    from .tdd_state import state_dir
    return state_dir(root)


def _strict(root: str, name: str, rd: _Read) -> Any:
    from .state import StateStore
    rd.state_files += 1
    return StateStore(_state_dir(root)).read_strict(name)


def _need(got: Any, what: str) -> Any:
    """OK → the value; ABSENT → None; UNREADABLE → `_Unknown` naming the store."""
    if got.state == "ok":
        return got.value
    if got.state == "absent":
        return None
    raise _Unknown(f"{what} {got.reason} ({os.path.basename(got.path)}) — `mokata doctor`")


def _canon(test_id: str) -> Tuple[str, str, str]:
    """One identity for every spelling of a test id: `./t.py::x`, `t.py::x` and `t.py::x` are one."""
    from .test_ids import test_key_of, test_param_of, test_path_of
    return (test_path_of(test_id), test_key_of(test_id), test_param_of(test_id))


def _label(c: Tuple[str, str, str]) -> str:
    path, key, param = c
    return (f"{path}::{key.replace('.', '::')}" if path else key) + (f"[{param}]" if param else "")


@dataclass
class _Run:
    """What one subject's ladder reads — gathered lazily, so a rung only pays for its facts."""
    root: str
    run: str
    chain: List[str]
    rd: _Read
    now: float
    log: Dict[str, Any] = field(default_factory=dict)        # filled by the batch log scan
    _cache: Dict[str, Any] = field(default_factory=dict)
    #: the time boundaries the ladder crossed a rule at (`valid_until` is the earliest)
    bounds: List[float] = field(default_factory=list)

    def get(self, name: str, fn: Any) -> Any:
        if name not in self._cache:
            self._cache[name] = fn()
        return self._cache[name]

    # -- run state
    def checkpoint(self) -> Dict[str, Any]:
        from .govern.resume import CHECKPOINT_PREFIX
        return self.get("checkpoint", lambda: _need(
            _strict(self.root, CHECKPOINT_PREFIX + self.run, self.rd),
            "the run's checkpoint") or {})

    def approach(self) -> Optional[Dict[str, Any]]:
        def read() -> Optional[Dict[str, Any]]:
            from .brainstorm import Handoff
            data = _need(_strict(self.root, f"approved_approach__{self.run}", self.rd),
                         "the approved approach")
            if not data:
                return None
            try:
                h = Handoff.from_dict(data)
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                raise _Unknown(f"the approved approach is present but unreadable "
                               f"({type(exc).__name__}) — `mokata doctor`") from exc
            return {"approver": h.approver, "at": h.approved_at}
        return self.get("approach", read)

    def spec(self) -> Optional[Any]:
        def read() -> Optional[Any]:
            from .engine.spec import Spec
            data = _need(_strict(self.root, f"emitted_spec__{self.run}", self.rd),
                         "the emitted spec")
            if not data:
                return None
            try:
                return Spec.from_dict(data)
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                raise _Unknown(f"the emitted spec is present but unreadable "
                               f"({type(exc).__name__}) — `mokata spec show`") from exc
        return self.get("spec", read)

    def amend(self) -> Any:
        def read() -> Any:
            from .spec_scope import NO_AMEND, STATUS_CLOSED, STATUS_OPEN, amend_from_state, \
                amend_key
            data = _need(_strict(self.root, amend_key(self.run), self.rd),
                         "the spec-amendment record")
            if data is None:
                return NO_AMEND
            if not isinstance(data, dict) or data.get("status") not in (STATUS_OPEN,
                                                                        STATUS_CLOSED):
                # `amend_from_state` reads this as "no amendment" — its fail-OPEN floor. A hint
                # must not: a record is there and says nothing it can trust.
                raise _Unknown("the spec-amendment record has the wrong shape — "
                               "`mokata doctor`")
            return amend_from_state(data)
        return self.get("amend", read)

    def red(self) -> set:
        def read() -> set:
            from .tdd_state import from_state, state_key
            data = _need(_strict(self.root, state_key(self.run), self.rd), "the TDD record")
            return set(from_state(data)[0]) if data else set()
        return self.get("red", read)

    def tests(self) -> Optional[Dict[str, Any]]:
        def read() -> Optional[Dict[str, Any]]:
            from .test_runs import read_test_record_strict
            self.rd.state_files += 1
            got = read_test_record_strict(self.root, self.run)
            return _need(got, "the test record")
        return self.get("tests", read)

    # -- events (gate decisions, Bash calls) — bracketed, write-free
    def events(self, typ: str) -> Any:
        def read() -> Any:
            from .events.store import store_for_root
            r = store_for_root(self.root).read_run_readonly(
                run_id=self.run, session_ids=self.chain, types=[typ], limit=EVENT_ROWS)
            box = _EVENTS.get()
            if box is not None:          # 0.0.29 F: the query and what it answered, keyed
                box.append([self.run, list(self.chain), typ, EVENT_ROWS, events_print(r)])
            self.rd.event_rows += len(r.rows)
            if r.fault:
                raise _Unknown(f"{r.fault} — `mokata doctor`")
            return r
        return self.get("events:" + typ, read)


# ------------------------------------------------------------------ the batch backward scans

def _scan_log(root: str, runs: Dict[str, "_Run"], rd: _Read) -> None:
    """ONE backward read of the shared progress log for every run in the batch. Per run: its
    newest `review_verdict`, whether a `run_finished` exists, and whether the scan reached the
    run's START (its checkpoint `created_at`, minus skew) — only then is "no verdict" / "not
    finished" ABSENT rather than unknown. A corrupt line inside the window, an unreadable log or
    the byte bound reached before a run's start are recorded per run as the reason; the ladder
    raises it only if it needs that fact."""
    from .progress_events import (DAMAGED, PROGRESS_EVENTS_FILENAME, REVIEW_VERDICT,
                                  RUN_FINISHED, shared_scan)
    path = os.path.join(_state_dir(root), PROGRESS_EVENTS_FILENAME)
    want: Dict[str, Dict[str, Any]] = {}
    for rid, r in runs.items():
        try:
            created = r.checkpoint().get("created_at")
        except _Unknown as exc:
            r.log = {"fault": str(exc)}
            continue
        start = float(created) - SKEW if isinstance(created, (int, float)) and \
            not isinstance(created, bool) else None
        r.log = {"verdict": None, "finished": None, "settled": False, "fault": "",
                 "start": start}
        want[rid] = r.log
    if not want:
        return
    try:
        # inside the SessionStart hook the log is parsed ONCE for the whole start-up (0.0.28 F r3)
        shared = shared_scan(path, LOG_BYTE_CAP)
        fh = open(path, "rb") if shared is None else None
    except FileNotFoundError:
        for st in want.values():
            st["settled"] = True                       # no log at all: nothing was recorded
        return
    except OSError as exc:
        for st in want.values():
            st["fault"] = f"the progress log could not be read ({type(exc).__name__})"
        return
    open_runs = set(want)
    try:
        if shared is None:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
        else:
            size, rows = shared
        floor = max(0, size - LOG_BYTE_CAP)
        pos, carry = size, b""

        def take(raw: bytes) -> None:
            line = raw.strip()
            if not line:
                return
            try:
                e = json.loads(line)
            except ValueError:
                e = None
            see(e)

        def see(e: Any) -> None:
            if not isinstance(e, dict):
                for rid in list(open_runs):
                    want[rid]["fault"] = ("the progress log has a damaged line in the window "
                                          "read — `mokata doctor`")
                    open_runs.discard(rid)
                return
            ts = e.get("ts")
            t = epoch_of(ts) if ts.__class__ is str else _epoch(ts)
            if hi[0] != len(open_runs):
                latest_start()
            if not (t and t < hi[1]):
                # 0.0.28 F round 4 — no open run can settle on this line (it is not older than
                # any open run's start), so the loop below would touch only the run it names,
                # and `own` changes nothing for a line that is neither a finish nor a verdict:
                # do just that. On a log at its bound this is every line, 64.5k of them.
                typ = e.get("type")
                if typ == RUN_FINISHED or typ == REVIEW_VERDICT:
                    rv = e.get("run_id")
                    if isinstance(rv, str) and rv in open_runs:
                        own(rv, want[rv], e)
                return
            for rid in list(open_runs):
                st = want[rid]
                if st["start"] is not None and t and t < st["start"]:
                    st["settled"] = True               # past this run's start: nothing older
                    open_runs.discard(rid)
                    continue
                if e.get("run_id") != rid:
                    continue
                own(rid, st, e)

        def own(rid: str, st: Dict[str, Any], e: Dict[str, Any]) -> None:
            if e.get("type") == RUN_FINISHED and st["finished"] is None:
                st["finished"] = e
            elif e.get("type") == REVIEW_VERDICT and st["verdict"] is None and \
                    isinstance(e.get("data"), dict):
                st["verdict"] = e
            if st["finished"] is not None:
                st["settled"] = True                   # C0 decides; nothing older matters
                open_runs.discard(rid)

        hi = [-1, float("-inf")]                       # [len(open_runs) it was taken at, value]

        def latest_start() -> float:
            """The latest START among the open runs (-inf when none has one): a line older than
            it settles some run; a line not older settles none. Re-taken only when a run closes
            (`open_runs` only shrinks)."""
            if hi[0] != len(open_runs):
                starts = [want[r]["start"] for r in open_runs if want[r]["start"] is not None]
                hi[0], hi[1] = len(open_runs), max(starts) if starts else float("-inf")
            return hi[1]

        if shared is not None:
            low = size
            for off, e in rows:
                low = off
                see(None if e is DAMAGED else e)
                if not open_runs:
                    break
            rd.log_bytes += size - low
            pos = floor                                # every line above the bound was seen
        while pos > floor and open_runs:
            step = min(_BLOCK, pos - floor)
            pos -= step
            fh.seek(pos)
            chunk = fh.read(step)
            rd.log_bytes += len(chunk)
            parts = (chunk + carry).split(b"\n")
            carry = parts.pop(0)
            for raw in reversed(parts):
                take(raw)
                if not open_runs:
                    break
        if open_runs and pos == 0:
            if carry:
                take(carry)
            for rid in list(open_runs):
                want[rid]["settled"] = True            # read the whole log
                open_runs.discard(rid)
        for rid in open_runs:
            want[rid]["fault"] = (f"the progress log's read bound ({LOG_BYTE_CAP // (1024 * 1024)}"
                                  f" MiB) was reached before run {rid}'s start")
    except OSError as exc:
        for rid in open_runs:
            want[rid]["fault"] = f"the progress log could not be read ({type(exc).__name__})"
    finally:
        if fh is not None:
            fh.close()


_SCAN_ONCE = json.decoder.JSONDecoder().scan_once


def _loads_line(s: str) -> Any:
    """`json.loads(s)` for one line, without its Python wrappers when the C scanner's answer is
    already the whole of it (0.0.28 F round 4: per line of a 20k-line timeline). A line the fast
    path does not settle — not an object at its first character, trailing text, a scanner error —
    goes to `json.loads` itself, which returns or raises exactly as it always did."""
    if s[:1] == "{":
        try:
            obj, end = _SCAN_ONCE(s, 0)
        except (ValueError, StopIteration):  # what scan_once raises; json.loads raises the real one
            return json.loads(s)
        if end == len(s) or not s[end:].strip(" \t\n\r"):
            return obj
    return json.loads(s)


def timeline_path(root: str) -> str:
    """The snapshot timeline — `ide/snapshots._timeline_path`'s file, located here WITHOUT
    importing `mokata.ide` (the hints serve the CLI and MCP without the `[ide]` extra)."""
    return os.path.join(os.path.dirname(_state_dir(root)), "snapshots", "timeline.jsonl")


#: `ide/snapshots.MAX_ENTRIES` — the timeline keeps the newest this-many lines (pinned equal by a
#: test, so the two cannot drift).
TIMELINE_KEEP = 20000


def _scan_timeline(root: str, runs: Dict[str, "_Run"], rd: _Read) -> Dict[str, Any]:
    """ONE read of the snapshot timeline for the batch: per run, the times of its AFTER captures
    (its recorded writes). The file is bounded by its own pruning (`TIMELINE_KEEP` lines, kept
    newest), so a whole read is bounded too. `pruned` + `oldest` say how far back "no write after
    X" can be SETTLED: always when the file was never pruned, else only for X at or after its
    oldest line."""
    path = timeline_path(root)
    out: Dict[str, Any] = {"writes": {rid: [] for rid in runs}, "oldest": None,
                           "pruned": False, "fault": ""}
    members = {rid: (r.run, set(r.chain)) for rid, r in runs.items()}
    lines = 0
    try:
        with open(path, encoding="utf-8") as fh:
            for raw in fh:
                if not raw.strip():
                    continue
                lines += 1
                try:
                    d = _loads_line(raw)
                except ValueError:
                    out["fault"] = "the snapshot timeline has a damaged line — `mokata doctor`"
                    break
                if not isinstance(d, dict):
                    continue
                try:
                    t = float(d.get("t") or 0.0)
                except (TypeError, ValueError):
                    t = 0.0
                if out["oldest"] is None or t < out["oldest"]:
                    out["oldest"] = t
                if d.get("kind") != "after":
                    continue
                for rid, (run, chain) in members.items():
                    if (run and d.get("run") == run) or (d.get("session") in chain):
                        out["writes"][rid].append(t)
    except FileNotFoundError:
        pass
    except (OSError, UnicodeDecodeError) as exc:
        out["fault"] = f"the snapshot timeline could not be read ({type(exc).__name__})"
    rd.timeline_lines += lines
    out["pruned"] = lines >= TIMELINE_KEEP
    return out


def _writes_after(tl: Dict[str, Any], rid: str, x: float) -> Tuple[Optional[int], str]:
    """(how many recorded writes after `x`, "") when settled; (None, why) when the timeline
    cannot say (it was pruned past `x`)."""
    if tl["fault"]:
        raise _Unknown(tl["fault"])
    n = sum(1 for t in tl["writes"].get(rid, []) if t > x)
    if n:
        return n, ""
    oldest = tl.get("oldest")
    if not tl["pruned"] or (oldest is not None and oldest <= x):
        return 0, ""
    return None, (f"the snapshot timeline keeps only the newest {TIMELINE_KEEP:,} writes, and "
                  "they all came after that moment")


def _latest_write(tl: Dict[str, Any], rid: str) -> Optional[float]:
    w = tl["writes"].get(rid) or []
    return max(w) if w else None


# ----------------------------------------------------------------------------- liveness

def session_live(root: str, chain: Sequence[str], run: str, now: float) -> Tuple[bool, str]:
    """(live?, basis) for a session chain — from records only, no process spawn: a SessionEnd
    marker on the newest session's last segment = ended; its recorded Claude pid gone = ended;
    otherwise a heartbeat within `LIVE_SECS`, or the run's MCP process registered alive, = live."""
    live, basis, _until = _session_live(root, chain, run, now)
    return live, basis


def _session_live(root: str, chain: Sequence[str], run: str, now: float
                  ) -> Tuple[bool, str, Optional[float]]:
    """`session_live` plus the moment its answer flips with no file changing: a heartbeat-live
    session is live until heartbeat + `LIVE_SECS`. (A run's MCP registration and a recorded pid
    are not time boundaries the records state — disclosed in the 0.0.28 F report.)"""
    from . import session_index as SI
    from .run_resolver import live_runs
    from .session_registry import pid_alive
    for sid in list(chain)[:1]:
        # 0.0.29 F §3e.3 — the row is read ONLY through `liveness_read`: its projection is what the
        # stored resume answer is keyed by (`briefing_cache.resume_holds`), so nothing here may
        # branch on a field the projection does not carry.
        proj, pid, hb = SI.liveness_read(SI.read(root, sid), now)
        if proj["has_end"]:
            return False, "SessionEnd recorded", None
        if pid is not None and not pid_alive(pid):
            return False, "its Claude Code process is gone", None
        if proj["heartbeat_live"]:
            return True, f"activity {_ago(hb, now)}", hb + LIVE_SECS
    if run and live_runs(root, {run}):
        return True, "its run's MCP process is registered alive", None
    return False, "no SessionEnd, and no activity recorded in the last 15 min", None


# ----------------------------------------------------------------------------- the ladder

def _gate_facts(r: _Run, latest_write: Optional[float]) -> Optional[Any]:
    """The standing block, or None. COMPLETE at any page size: a block stands only while it is the
    NEWEST gate decision (any later non-blocking decision supersedes it — `gate_blocks`), and the
    newest decisions are exactly what the newest-first page holds."""
    from .events.schema import GATE_DECISION
    from .gate_blocks import pending_block
    page = r.events(GATE_DECISION)
    return pending_block(list(reversed(page.rows)), latest_write or 0.0)


def _bash_after(r: _Run, x: float) -> Tuple[Optional[List[float]], str]:
    """Bash calls recorded after `x` (newest first), or (None, why) when the page cannot say."""
    from .events.schema import TOOL_CALL
    page = r.events(TOOL_CALL)
    times = [_epoch(e.ts) for e in page.rows if str((e.data or {}).get("tool")) == "Bash"]
    after = [t for t in times if t > x]
    if after:
        return after, ""
    if page.truncated:
        oldest = min((_epoch(e.ts) for e in page.rows), default=None)
        if oldest is None or oldest > x:
            return None, (f"more than {EVENT_ROWS} tool calls since the last test run "
                          "(the read stopped there)")
    return [], ""


def _bridge(root: str) -> Tuple[bool, str]:
    from pathlib import Path
    from .harness_setup import LOCAL_SETTINGS, SetupError
    from .harness_bridge import ide_bridge_surfaces
    try:
        return bool(ide_bridge_surfaces(Path(root) / ".claude" / LOCAL_SETTINGS)), ""
    except SetupError as exc:
        return False, _clip(str(exc), 200)
    except OSError as exc:
        return False, type(exc).__name__


def _unblock_command(gate: str, root: Optional[str] = None) -> Tuple[str, str]:
    from .legibility import unblock_hint
    line = unblock_hint(gate, root) or ""
    cmd = ""
    if "`" in line:
        cmd = line.split("`")[1]
    return line, cmd or "mokata progress"


def _tier_b(r: _Run, tl: Dict[str, Any], live: bool, live_basis: str,
            finished: bool) -> Optional[Hint]:
    am = r.amend()
    if am.is_open:
        return Hint(R_AMEND_OPEN,
                    f"spec amendment v{am.from_version} → v{am.to_version} is open: development "
                    "writes are blocked until it closes" +
                    (f" ({_clip(am.reason, 80)})" if am.reason else ""),
                    slash_command("spec", r.root), (Cite("state", f"spec_amend__{r.run}"),), writes=True)
    block = _gate_facts(r, _latest_write(tl, r.run) if not tl["fault"] else None)
    if block is None:
        return None
    if tl["fault"]:
        raise _Unknown(tl["fault"])
    gate = str((block.data or {}).get("gate", ""))
    at = _epoch(block.ts)
    n_after, why = _writes_after(tl, r.run, at + 1.0)
    if n_after is None:
        raise _Unknown(f"cannot tell whether anything was written after the gate block ({why})")
    cite = (Cite("events", f"gate_decision#{block.seq}", at),)
    if not live:
        if finished:
            return None                                   # a finished run's blocks are history
        return Hint(R_GATE_ENDED,
                    f"gate '{_clip(gate, 40)}' blocked {_ago(at, r.now)} in a session that ended "
                    f"({live_basis}) — resume the run to clear it",
                    "mokata resume", cite)
    secret = "secret" in gate.lower()
    line, cmd = _unblock_command(gate, r.root)
    if secret:
        text = (f"a write was blocked for a secret {_ago(at, r.now)}: remove it — a security "
                "block cannot be approved away")
    else:
        subj = _clip((block.data or {}).get("subject", ""), TEXT_MAX)
        text = (f"gate '{_clip(gate, 40)}' blocked {subj or 'a write'} {_ago(at, r.now)}; "
                "no write recorded since" + (f" — {line}" if line else ""))
    return Hint(R_GATE, text, cmd, cite)


def _ladder(r: _Run, tl: Dict[str, Any], bridge: Tuple[bool, str], live: bool,
            live_basis: str) -> Tuple[str, List[Hint], str]:
    """(status, hints, none-reason) for one run's pipeline part — tier B or tier C, never both."""
    cp = r.checkpoint()
    finished_ev = r.log.get("finished") if r.log else None
    completed = cp.get("completed_at") if isinstance(cp.get("completed_at"), str) else ""
    finished = bool(finished_ev or completed)
    b = _tier_b(r, tl, live, live_basis, finished)
    if b is not None:
        return STATUS_HINTS, [b], ""
    # ---- C0: a recorded finish is the ONLY `none`
    if finished:
        when = (finished_ev or {}).get("ts") or completed
        landing = ((finished_ev or {}).get("data") or {}).get("landing", "")
        cite = (Cite("progress_log", f"run_finished:{r.run}", _epoch(when)) if finished_ev
                else Cite("state", f"pipeline_run__{r.run}.completed_at", _epoch(completed)))
        reason = f"run {r.run} finished {when}" + (f" ({landing})" if landing else "")
        return STATUS_NONE, [Hint(C_FINISHED, reason + " — start the next run when you are "
                                  "ready", slash_command("brainstorm", r.root), (cite,), optional=True)], reason
    if r.log.get("fault"):
        raise _Unknown(r.log["fault"])
    # ---- C1 / C2
    ap = r.approach()
    if ap is None:
        return STATUS_HINTS, [Hint(C_APPROACH, "the approach is waiting for your approval",
                                   slash_command("brainstorm", r.root),
                                   (Cite("state", f"approved_approach__{r.run}: absent"),),
                                   writes=True)], ""
    spec = r.spec()
    if spec is None:
        return STATUS_HINTS, [Hint(C_SPEC, "the approach is approved; no spec has been emitted",
                                   slash_command("spec", r.root),
                                   (Cite("state", f"approved_approach__{r.run}",
                                         _epoch(ap.get("at"))),
                                    Cite("state", f"emitted_spec__{r.run}: absent")),
                                   writes=True)], ""
    # ---- C3 / C4 / C5 (the test map)
    rec = r.tests() or {"last_suite": None, "ac_tests": {}, "planned": {}, "tests": {},
                        "qualified": {}}
    acs = [c.id for c in spec.criteria]
    mapped: Dict[str, List[str]] = {}
    for ac in acs:
        mapped[ac] = sorted(set(rec["ac_tests"].get(ac, [])) | set(rec["planned"].get(ac, [])))
    unmapped = [ac for ac in acs if not mapped[ac]]
    if unmapped:
        return STATUS_HINTS, [Hint(C_UNMAPPED, f"{len(unmapped)} acceptance criteria have no "
                                   f"test: {_names(unmapped, 5)}", slash_command("test", r.root),
                                   tuple(Cite("spec", f"{r.run}:{ac}") for ac in unmapped))], ""
    am = r.amend()
    if am.red_owed:
        owed = list(am.owed(r.red()))
        if owed:
            return STATUS_HINTS, [Hint(C_RED_OWED, f"the amended spec owes a failing run for "
                                       f"{len(owed)} test(s): {_names(owed)}", slash_command("test", r.root),
                                       (Cite("state", f"spec_amend__{r.run}.red_owed"),))], ""
    # one identity per test, whatever spelling recorded it
    alias = {}
    for full, spellings in rec.get("qualified", {}).items():
        for sp in spellings:
            alias[sp] = full
    hist: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    for tid, h in rec["tests"].items():
        c = _canon(alias.get(tid, tid))
        cur = hist.get(c)
        if cur is None or (h.get("last_at") or 0) > (cur.get("last_at") or 0):
            hist[c] = dict(h, id=tid)
    wanted = sorted({_canon(alias.get(t, t)) for ts in mapped.values() for t in ts})
    never = [c for c in wanted if c not in hist or hist[c].get("last") is None]
    if never:
        return STATUS_HINTS, [Hint(C_NEVER_RUN, f"{len(never)} mapped test(s) have never run: "
                                   f"{_names([_label(c) for c in never])} — run them and "
                                   "expect RED", "mokata progress test-run <full id>",
                                   (Cite("test_record", f"test_runs__{r.run}: no outcome for "
                                         f"{len(never)}"),))], ""
    # ---- C6 / C6u: are the outcomes still CURRENT?  T = the last suite run (ruling 3)
    suite = rec.get("last_suite") or {}
    t_suite = suite.get("at") if isinstance(suite.get("at"), (int, float)) else None
    T = float(t_suite) if t_suite is not None else max(
        float(hist[c].get("last_at") or 0.0) for c in wanted)
    bash_off = not bridge[0]
    tail = (" (writes made through Bash are not tracked: the IDE bridge is off — "
            "`mokata setup claude --ide-bridge`)") if bash_off else ""
    n_writes, why_w = _writes_after(tl, r.run, T)
    bash_times: Optional[List[float]] = []
    why_b = ""
    if bridge[0]:
        bash_times, why_b = _bash_after(r, T)
    stale_stamp = _stale_stamps(r.root, [hist[c] for c in wanted])
    latest = max([t for t in tl["writes"].get(r.run, [])] + (bash_times or []), default=0.0)
    if n_writes or bash_times or stale_stamp:
        behind = sorted({_label(c) for c in wanted
                         if float(hist[c].get("last_at") or 0.0) < latest} |
                        {_label(_canon(h["id"])) for h in stale_stamp})
        what = []
        if n_writes:
            what.append(f"{n_writes} write(s)")
        if bash_times:
            what.append(f"{len(bash_times)} Bash command(s)")
        if stale_stamp:
            what.append(f"{len(stale_stamp)} test(s) edited")
        cites = [Cite("test_record", f"test_runs__{r.run}.last_suite", T)]
        if n_writes:
            cites.append(Cite("timeline", f"{n_writes} write(s) after", latest or None))
        if bash_times:
            cites.append(Cite("events", f"tool_call Bash ×{len(bash_times)}", max(bash_times)))
        if stale_stamp:
            cites.append(Cite("test_record", "stamp changed: " + _names(
                [h["id"] for h in stale_stamp], 2)))
        return STATUS_HINTS, [Hint(C_RERUN, f"tests last ran {_ago(T, r.now)}; "
                                   f"{' and '.join(what)} since — re-run: "
                                   f"{_names(behind) if behind else 'the suite'}",
                                   "mokata progress test-run <full id>…", tuple(cites))], ""
    if n_writes is None or bash_times is None:
        return STATUS_HINTS, [Hint(C_RERUN_UNSURE, f"cannot confirm the tests ran after the latest "
                                   f"change ({why_w or why_b}) — re-run them",
                                   "mokata progress test-run <full id>…",
                                   (Cite("test_record", f"test_runs__{r.run}.last_suite", T),))], ""
    # ---- C7: failing at the last (current) run
    red = [c for c in wanted if hist[c].get("last") == "red"]
    if red:
        return STATUS_HINTS, [Hint(C_FAILING, f"{len(red)} test(s) failing at the last run "
                                   f"{_ago(T, r.now)}: {_names([_label(c) for c in red])}{tail}",
                                   slash_command("develop", r.root),
                                   tuple(Cite("test_record", _label(c), hist[c].get("last_at"))
                                         for c in red[:20]))], ""
    # ---- C8 / C9: the review
    ev = r.log.get("verdict")
    if ev is None:
        return STATUS_HINTS, [Hint(C_REVIEW, f"tests are green; no review is recorded{tail}",
                                   slash_command("review", r.root),
                                   (Cite("test_record", f"test_runs__{r.run}.last_suite", T),
                                    Cite("progress_log", f"review_verdict:{r.run}: absent")))], ""
    vt = _epoch(ev.get("ts"))
    vcite = Cite("progress_log", f"review_verdict:{ev.get('event_id', '')}", vt)
    if not ev["data"].get("passed"):
        return STATUS_HINTS, [Hint(C_REVIEW_FAILED, "review did not pass: address its findings, "
                                   "then review again", slash_command("develop", r.root), (vcite,))], ""
    max_age = _max_age(r.root)
    if max_age > 0 and (not vt or (r.now - vt) / 3600.0 > max_age):
        return STATUS_HINTS, [Hint(C_REVIEW, f"the review is older than {max_age:g} h "
                                   f"(recorded {_ago(vt, r.now)}) — review again",
                                   slash_command("review", r.root), (vcite,))], ""
    if max_age > 0:
        r.bounds.append(vt + max_age * 3600.0)        # past it, this rung becomes "review again"
    n_since, why_v = _writes_after(tl, r.run, vt)
    bash_v: Optional[List[float]] = []
    if bridge[0]:
        bash_v, why_b2 = _bash_after(r, vt)
        why_v = why_v or why_b2
    if n_since or bash_v:
        return STATUS_HINTS, [Hint(C_REVIEW, f"the code changed after the review "
                                   f"({_ago(vt, r.now)}) — review again", slash_command("review", r.root),
                                   (vcite, Cite("timeline", "writes after the verdict")))], ""
    if n_since is None or bash_v is None:
        return STATUS_HINTS, [Hint(C_REVIEW, f"cannot confirm nothing changed after the review "
                                   f"({why_v}) — review again", slash_command("review", r.root), (vcite,))], ""
    return STATUS_HINTS, [Hint(C_SHIP, f"reviewed {_ago(vt, r.now)}, tests green and current — "
                               f"ready to land{tail}", slash_command("ship", r.root), (vcite,))], ""


def _stale_stamps(root: str, hs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The tests whose content stamp NOW differs from the stamp of their latest outcome (an edit to
    the test — Bash or not — since it ran). Only tests that recorded a stamp are compared."""
    from .test_runs import stamps_of
    with_stamp = [h for h in hs if h.get("stamp")]
    if not with_stamp:
        return []
    now = stamps_of(root, [h["id"] for h in with_stamp])
    return [h for h in with_stamp if h["id"] in now and now[h["id"]] != h["stamp"]]


def _max_age(root: str) -> float:
    from .progress_events import REVIEW_VERDICT_MAX_AGE_HOURS, review_verdict_max_age_hours
    from .config import ConfigError, Surface
    from .manifest import ManifestError
    try:
        return review_verdict_max_age_hours(Surface.load(root))
    except (ConfigError, ManifestError, OSError):
        return REVIEW_VERDICT_MAX_AGE_HOURS   # an unloadable surface keeps the bound ON (gate floor)


def _crg_state() -> Tuple[str, str, str]:
    """(state, path, why) for the code-review-graph mokata would run, decided WITHOUT a spawn and by
    the SAME predicates `crg_resolve.resolve_crg` uses (INTEG-FIX2 r2: the hint and the resolver
    agree on every case). state is one of:
      ok        — in mokata's environment, its installed version (dist-info) in range: `path`
      refused   — present but resolve_crg refuses it (no dist-info, version out of range): `why`
      unchecked — named by MOKATA_CRG: only a `--version` spawn could check it, and P14 spawns
                  nothing, so this is said as "cannot confirm", never as "run graph build"
      missing   — not installed (`why`)
      off       — MOKATA_CRG=off
    The environment case IS `resolve_crg()` (a PATH lookup + a dist-info directory listing)."""
    import shutil
    from .crg_resolve import OFF_VALUES, OVERRIDE_ENV, resolve_crg
    override = os.environ.get(OVERRIDE_ENV, "").strip()
    if override.lower() in OFF_VALUES:
        return "off", "", f"switched off ({OVERRIDE_ENV}={override})"
    if override:
        hit = shutil.which(override) if not os.path.isabs(override) else (
            override if os.path.isfile(override) and os.access(override, os.X_OK) else None)
        if not hit:
            return "refused", "", (f"{OVERRIDE_ENV} names {override}, which is not an "
                                   "executable — refused")
        return "unchecked", hit, (f"{OVERRIDE_ENV} names {hit}; its version cannot be confirmed "
                                  "without running it")
    res = resolve_crg()
    if res.ok:
        return "ok", res.path or "", ""
    if res.refused:
        return "refused", "", res.refused
    return "missing", "", "not installed in the environment mokata runs from"


R_GRAPH_MISSING = "graph-tool-missing"
ADVICE[R_GRAPH_MISSING] = "install-graph"


def _graph_hint(root: str) -> Tuple[Optional[Hint], str]:
    """R12: the committed manifest adopts a code graph and its index does not exist. ONE manifest
    read, ONE `os.path.exists` (the index is never opened, M6) and ONE presence check of the tool
    (INTEG-FIX2 ruling: the hint never claims what it has not checked — "run graph build" is said
    only when the tool is on disk; absent, it says so and how to install it)."""
    from . import fixes
    from .crg_resolve import CRG_COMMAND
    from .knowledge.crg_build import db_path
    from .knowledge.graph_adopt import _load_manifest_data, graph_pinned_tool
    try:
        tool = graph_pinned_tool(_load_manifest_data(root))
    except (OSError, ValueError) as exc:
        return None, f"code-graph check skipped: the manifest could not be read ({type(exc).__name__})"
    if not tool or os.path.exists(db_path(root)):
        return None, ""
    if tool != CRG_COMMAND:
        return None, f"code-graph check skipped: mokata cannot check whether {tool} is installed"
    state, path, why = _crg_state()
    if state == "off":
        return None, f"code graph adopted but {why}"
    if state != "ok":
        fix = fixes.fix_for("code-graph", "unreachable" if state == "unchecked" else
                            "not-installed", root=root)
        return Hint(R_GRAPH_MISSING, f"{tool} is adopted but {why} — impact and blast radius "
                    f"answer from the floor; {fixes.render(fix)}", fix.command,
                    (Cite("manifest", f"code_graph pins {tool}"),
                     Cite("fs", f"{tool}: {state}"))), ""
    built = fixes.fix_for("code-graph", "unbuilt", root=root)
    return Hint(R_GRAPH, f"{tool} is adopted but this repo's code graph is not built — impact "
                f"and blast radius answer from the floor until it is; {fixes.render(built)}",
                built.command,
                (Cite("manifest", f"code_graph pins {tool}"),
                 Cite("fs", f"{tool}: on disk at {path}"),
                 Cite("fs", ".code-review-graph/graph.db: absent")), writes=True), ""


# ----------------------------------------------------------------------------- the API

@dataclass(frozen=True)
class Subject:
    """Whose next step: a Claude session (and its resumed chain) and/or a run. Either may be
    unknown — the identity rules (R1) decide what that means."""
    session: str = ""
    run: str = ""
    chain: Tuple[str, ...] = ()
    #: True for a card that IS one session (the IDE): its run is the session's own or none — the
    #: repo-wide fallback would put another window's run on this card (AC15).
    own_only: bool = False


def _resolve(root: str, s: Subject) -> Tuple[Optional[str], str, Optional[Hint], str]:
    """(run, basis, R1-hint-or-None, note)."""
    from .run_resolver import ATTACHED_BASES, live_runs, resolve_run, run_ids
    if s.run:
        return s.run, "explicit", None, ""
    res = None
    for sid in (s.chain or ((s.session,) if s.session else ())):
        res = resolve_run(root, session_id=sid)
        if res.basis == "bound":
            break
    if s.own_only and (res is None or res.basis != "bound"):
        return None, "none", Hint(R_NO_RUN, "this session has no tracked run — start one",
                                  slash_command("brainstorm", root),
                                  (Cite("run_resolver", f"session {s.session[:12]}: no run "
                                                        "bound"),)), ""
    if res is None or res.basis != "bound":
        res = resolve_run(root)
    if res.run_id is None:
        if res.ambiguous:
            return None, res.basis, Hint(
                R_AMBIGUOUS, f"{len(res.candidates)} runs, none identifiably yours — pick one",
                "mokata sessions", (Cite("run_resolver", "ambiguous: " +
                                         _names(list(res.candidates), 4)),)), ""
        return None, res.basis, Hint(R_NO_RUN, "no tracked run in this repository — start one",
                                     slash_command("brainstorm", root),
                                     (Cite("run_resolver", "no run state"),)), ""
    if res.basis not in ATTACHED_BASES:
        live = live_runs(root, set(run_ids(_state_dir(root))))
        if len(live) >= 2:
            return None, res.basis, Hint(
                R_AMBIGUOUS, f"{len(live)} live runs, and nothing ties this caller to one — "
                "pick one", "mokata sessions",
                (Cite("run_resolver", f"{res.basis}: {len(live)} live runs"),)), ""
    return res.run_id, res.basis, None, ""


#: `rules=` for a caller that wants only the pipeline step and its proposals (the SessionStart
#: resume line): the code-graph check (R12) is not run. `primary()` is the same either way.
PIPELINE_ONLY = "pipeline"

#: The capture box `derive_batch` arms while it runs: (files read, directories listed).
_CAPTURE: "ContextVar[Optional[Tuple[set, set]]]" = ContextVar("mokata_hints_inputs", default=None)
_AUDIT_INSTALLED = [False]
_WRITE_FLAGS = (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC)


def _audit(event: str, args: Tuple[Any, ...]) -> None:
    """The audit hook: a no-op unless THIS context is inside `derive_batch`. It cannot raise —
    every step below is a type-checked read of the event's own arguments (an audit hook that
    raised would break the open it observes, anywhere in the process)."""
    box = _CAPTURE.get()
    if box is None:
        return
    path: Any = None
    if event == "open" and len(args) == 3:
        path, mode, flags = args
        if isinstance(mode, str) and any(c in mode for c in "wax+"):
            return
        if mode is None and isinstance(flags, int) and flags & _WRITE_FLAGS:
            return
        if isinstance(path, (str, bytes)):
            box[0].add(os.fsdecode(path))
    elif event in ("os.listdir", "os.scandir") and args:
        path = "." if args[0] is None else args[0]
        if isinstance(path, (str, bytes)):
            box[1].add(os.fsdecode(path))
    elif event == "sqlite3.connect" and args and isinstance(args[0], (str, bytes)):
        db = os.fsdecode(args[0])
        if db.startswith("file:"):
            db = db[5:].split("?", 1)[0]
        if db and db != ":memory:":
            box[0].update((db, db + "-wal"))


#: 0.0.29 F §3e.1 — every `session_registry.pid_alive` result the derivation obtains, ANYWHERE
#: (`_session_live`, `run_resolver.live_runs` on the LIVE rung, `_resolve`'s ambiguity check): the
#: box `derive_batch` arms while it runs. A stored answer that rested on a process being alive is
#: re-probed against exactly these pairs (`briefing_cache.resume_holds`) — captured where the pids
#: are probed, never a list someone remembered.
_PIDS: "ContextVar[Optional[List[List[Any]]]]" = ContextVar("mokata_hints_pids", default=None)
#: The environment variables `derive` reads — keyed by value: `run_resolver.PIN_ENV` (the run pin)
#: and what `plugin_runtime.slash_command` renders every command from (the route, and the home whose
#: user-scope commands it looks for). `EveryReadIsKeyed` (tests) runs `derive` under a recording
#: environ over every rung and reds on any name not here. The home is `os.path.expanduser`'s, so it
#: is keyed under every name it reads: `HOME` (POSIX), `USERPROFILE` and its `HOMEDRIVE`+`HOMEPATH`
#: fallback (Windows) — a moved Windows home re-renders the command line as a moved `HOME` does.
KEYED_ENV = ("MOKATA_SESSION_ID", "CLAUDE_PLUGIN_ROOT", "MOKATA_VIA_PLUGIN", "HOME",
             "USERPROFILE", "HOMEDRIVE", "HOMEPATH")


#: 0.0.29 F — every event-store query the derivation made, with what it answered
#: (`[run, chain, type, limit, events_print(answer)]`). The store is keyed by THESE, not by the
#: database file's stat signature: every SessionStart appends its own event to that file before the
#: briefing, so a signature never matched and every start re-derived (measured on the real hook).
#: `briefing_cache.resume_holds` re-runs each query and misses on any different answer.
_EVENTS: "ContextVar[Optional[List[List[Any]]]]" = ContextVar("mokata_hints_events", default=None)


def events_print(r: Any) -> Dict[str, Any]:
    """What a `read_run_readonly` answer says, comparably: the rows' ids, and why there are none."""
    return {"ids": [str(e.event_id) for e in r.rows], "truncated": bool(r.truncated),
            "absent": bool(r.absent), "fault": bool(r.fault)}


#: 0.0.31 (stat-blind) — every presence check the derivation makes, with its first answer
#: (`{path: exists}`): a stat reads no bytes, so the audit hook never sees it, and an answer that
#: rested on "the graph index is absent" must miss when the index appears. ONE control, the class
#: and not its instances: every stat door (`os.stat`/`lstat`, `os.path.exists/isfile/isdir/lexists`
#: — on Windows those ARE the `nt._path_*` fast paths) is wrapped once by `_arm_stat_recorder`, a
#: pass-through outside `derive_batch`, so a new presence check needs no helper to be recorded. Reported as `basis.probed` (the
#: repo's paths only); `briefing_cache.resume_holds` re-probes each one.
_PROBED: "ContextVar[Optional[Dict[str, bool]]]" = ContextVar("mokata_hints_probed", default=None)


def _record_probe(path: Any, found: bool) -> None:
    box = _PROBED.get()
    if box is None or not isinstance(path, (str, bytes, os.PathLike)):
        return
    try:
        box.setdefault(os.path.abspath(os.fsdecode(path)), bool(found))
    except (TypeError, ValueError):
        pass


def _arm_stat_recorder() -> None:
    """Wrap the stat doors once (re-wrapped if something replaced one, e.g. a test's patch)."""
    lexists = getattr(os.path.lexists, "__wrapped__", os.path.lexists)

    def stat_door(owner: Any, name: str, kind: str) -> None:
        cur = getattr(owner, name, None)
        if cur is None or getattr(cur, "_mokata_stat_recorder", False):
            return

        def door(path: Any, *a: Any, **kw: Any) -> Any:
            if _PROBED.get() is None:
                return cur(path, *a, **kw)
            try:
                out = cur(path, *a, **kw)
            except OSError:
                _record_probe(path, False)
                raise
            if kind == "stat":
                _record_probe(path, True)
            elif kind == "exists" or out:
                _record_probe(path, bool(out))
            else:                              # isfile/isdir False: absent, or the other kind
                _record_probe(path, bool(lexists(path)))
            return out
        door._mokata_stat_recorder = True            # type: ignore[attr-defined]
        door.__wrapped__ = cur                       # type: ignore[attr-defined]
        door.__doc__ = cur.__doc__
        setattr(owner, name, door)
    stat_door(os, "stat", "stat")
    stat_door(os, "lstat", "stat")
    stat_door(os.path, "exists", "exists")
    stat_door(os.path, "lexists", "exists")
    stat_door(os.path, "isfile", "kind")
    stat_door(os.path, "isdir", "kind")


def _arm_pid_recorder() -> None:
    """Wrap `session_registry.pid_alive` (once — re-wrapped if something replaced it, e.g. a test's
    patch) with a recorder that is a pass-through unless THIS context is inside `derive_batch`.
    Every caller imports it at call time (`from .session_registry import pid_alive` inside the
    function — pinned by a test), so the wrapper is what each probe calls."""
    from . import session_registry as SR
    cur = SR.pid_alive
    if getattr(cur, "_mokata_pid_recorder", False):
        return

    def pid_alive(pid: Any) -> bool:
        alive = cur(pid)
        box = _PIDS.get()
        if box is not None:
            fact = [pid if isinstance(pid, (int, str)) else None, bool(alive)]
            if fact not in box:
                box.append(fact)
        return alive
    pid_alive._mokata_pid_recorder = True        # type: ignore[attr-defined]
    pid_alive.__wrapped__ = cur                  # type: ignore[attr-defined]
    pid_alive.__doc__ = cur.__doc__
    SR.pid_alive = pid_alive


def _inputs(root: str, files: set, dirs: set) -> Tuple[List[str], List[str]]:
    """The captured paths that are the REPO's (this tree or its main checkout): never the
    interpreter's, never a bytecode cache."""
    from .fs_identity import require_inside
    from .repo_identity import canonical_repo_root
    bases = {os.path.realpath(root), os.path.realpath(canonical_repo_root(root))}
    skip = {os.path.realpath(p) for p in (sys.prefix, sys.base_prefix, sys.exec_prefix)}

    def keep(p: str) -> Optional[str]:
        a = os.path.abspath(p)
        rp = os.path.realpath(a)
        if "__pycache__" in rp.split(os.sep):
            return None
        if any(require_inside(rp, s) for s in skip):
            return None
        if any(require_inside(rp, b) for b in bases):
            return a
        return None
    listed = sorted({k for k in map(keep, dirs) if k})
    read = sorted({k for k in map(keep, files) if k} - set(listed))
    return sorted(set(read) | set(listed)), listed


def derive_batch(root: str, subjects: Sequence[Subject], *, now: Optional[float] = None,
                 rules: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every subject's answer, reading each SHARED store once for the whole batch (the progress
    log and the timeline, backward). Pure read: nothing is written, spawned or cached. Each answer
    carries what it read (`basis.inputs`, `basis.listed`) and `valid_until` (module doc)."""
    if rules not in (None, PIPELINE_ONLY):
        raise ValueError(f"rules must be None or {PIPELINE_ONLY!r}, not {rules!r}")
    if not _AUDIT_INSTALLED[0]:
        _AUDIT_INSTALLED[0] = True
        sys.addaudithook(_audit)
    _arm_pid_recorder()
    _arm_stat_recorder()
    box: Tuple[set, set] = (set(), set())
    pids: List[List[Any]] = []
    events: List[List[Any]] = []
    probed: Dict[str, bool] = {}
    token = _CAPTURE.set(box)
    qtoken = _PROBED.set(probed)
    ptoken = _PIDS.set(pids)
    etoken = _EVENTS.set(events)
    try:
        out = _derive_batch(root, subjects, now=now, rules=rules)
    finally:
        _PROBED.reset(qtoken)
        _EVENTS.reset(etoken)
        _PIDS.reset(ptoken)
        _CAPTURE.reset(token)
    if events:                       # the event store is keyed by its queries' answers instead
        from .events.store import store_for_root
        from .fs_identity import same_entry
        db = store_for_root(root).path
        box[0].difference_update({p for p in box[0]
                                  if any(same_entry(p, d) for d in (db, db + "-wal", db + "-shm"))})
    inputs, listed = _inputs(root, *box)
    mine = set(_inputs(root, set(probed), set())[0])
    facts = [[p, probed[p]] for p in sorted(mine)]
    env = {k: os.environ.get(k, "") for k in KEYED_ENV}
    for a in out:
        a["basis"]["inputs"] = inputs
        a["basis"]["listed"] = listed
        a["basis"]["pids"] = [list(p) for p in pids]      # 0.0.29 F: every pid fact it rested on
        a["basis"]["env"] = dict(env)                      # 0.0.29 F: every variable it read
        a["basis"]["events"] = [list(q) for q in events]   # 0.0.29 F: every event query it made
        a["basis"]["probed"] = [list(p) for p in facts]    # 0.0.31: every presence check it made
    return out


def _until(bounds: Iterable[float], now: float) -> Optional[float]:
    later = [b for b in bounds if b > now]
    return min(later) if later else None


def _derive_batch(root: str, subjects: Sequence[Subject], *, now: Optional[float],
                  rules: Optional[str]) -> List[Dict[str, Any]]:
    from .repo_identity import is_initialized, state_root
    now = time.time() if now is None else now
    rd = _Read()
    if not is_initialized(state_root(root)):         # P31: a linked worktree reads the main store
        h = Hint(R_INIT, "mokata is not set up in this repository", "mokata init",
                 (Cite("fs", ".mokata/: absent"),), writes=True)
        return [_answer(STATUS_HINTS, [h], subject=s, run=None, basis="none", now=now, rd=rd)
                for s in subjects]
    resolved: List[Tuple[Subject, Optional[str], str, Optional[Hint]]] = []
    runs: Dict[str, _Run] = {}
    for s in subjects:
        run, basis, r1, _note = _resolve(root, s)
        resolved.append((s, run, basis, r1))
        if run and run not in runs:
            chain = list(s.chain or ((s.session,) if s.session else ()))
            runs[run] = _Run(root, run, chain, rd, now)
    _scan_log(root, runs, rd)
    tl = _scan_timeline(root, runs, rd)
    bridge = _bridge(root)
    graph, graph_note = (None, "") if rules == PIPELINE_ONLY else _graph_hint(root)
    try:
        from .approval import pending_strict
        proposals, bad = pending_strict(root, now)
    except OSError as exc:
        proposals, bad = [], [f"the proposal store could not be read ({type(exc).__name__})"]
    from .gate_blocks import in_chain
    out = []
    for s, run, basis, r1 in resolved:
        hints: List[Hint] = []
        if r1 is not None:
            out.append(_answer(STATUS_HINTS, [r1] + ([graph] if graph else []), subject=s,
                               run=None, basis=basis, now=now, rd=rd, note=graph_note))
            continue
        r = runs[run]
        if bad:
            out.append(_answer(STATUS_UNKNOWN, [], subject=s, run=run, basis=basis, now=now,
                               rd=rd, reason="; ".join(bad[:3]) + " — `mokata approve --list`"))
            continue
        for p in proposals:
            if p.approved or not in_chain(run, r.chain, p.run_id, p.run_id):
                continue
            r.bounds.append(p.expires_at)            # it stops waiting on you when it expires
            hints.append(Hint(R_APPROVE, f"proposal {p.proposal_id} ({_clip(p.tool, 40)}) is "
                              "waiting on you", f"mokata approve {p.proposal_id}",
                              (Cite("approvals", p.proposal_id, p.created_at),)))
        try:
            live, live_basis, live_until = _session_live(root, r.chain, run, now)
            if live_until is not None:
                r.bounds.append(live_until)
            status, pipe, none_reason = _ladder(r, tl, bridge, live, live_basis)
        except _Unknown as exc:
            out.append(_answer(STATUS_UNKNOWN, [], subject=s, run=run, basis=basis, now=now,
                               rd=rd, reason=str(exc)))
            continue
        if status == STATUS_NONE and hints:
            status = STATUS_HINTS                 # a finished run with a proposal still owed
        hints += pipe
        if graph:
            hints.append(graph)
        out.append(_answer(status, hints, subject=s, run=run, basis=basis, now=now, rd=rd,
                           reason=none_reason, note=graph_note,
                           bash="observed" if bridge[0] else "unobserved (IDE bridge off)",
                           valid_until=_until(r.bounds, now)))
    return out


def derive(root: str, *, session: str = "", run: str = "", chain: Iterable[str] = (),
           now: Optional[float] = None, rules: Optional[str] = None) -> Dict[str, Any]:
    """One subject's answer (see `derive_batch`)."""
    return derive_batch(root, [Subject(session or "", run or "", tuple(chain))], now=now,
                        rules=rules)[0]


def _answer(status: str, hints: List[Hint], *, subject: Subject, run: Optional[str],
            basis: str, now: float, rd: _Read, reason: str = "", note: str = "",
            bash: str = "", valid_until: Optional[float] = None) -> Dict[str, Any]:
    return {"version": HINTS_VERSION, "status": status, "valid_until": valid_until,
            "hints": [h.to_dict() for h in hints], "count": len(hints),
            "reason": reason,
            "subject": {"session": subject.session, "run": run or "",
                        "chain": list(subject.chain)},
            "basis": {"run": basis, "source": "recorded state", "read": rd.to_dict(),
                      "bash": bash, "note": note},
            "derived_at": now}


#: Hints that sit BESIDE the pipeline step rather than being it (approvals, the code graph).
_SIDE_RULES = frozenset({R_APPROVE, R_GRAPH, R_GRAPH_MISSING})


def primary(ans: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The answer's ONE pipeline step (what bare `mokata` shows as next), else its first hint."""
    hs = ans.get("hints") or []
    for h in hs:
        if h["rule"] not in _SIDE_RULES:
            return h
    return hs[0] if hs else None


def render(ans: Dict[str, Any]) -> str:
    """The CLI's text: one line per hint with its command, the cites indented under it. `unknown`
    is said as unknown, never as "no suggestions"."""
    lines: List[str] = []
    run = ans["subject"].get("run")
    head = f"next step{' for run ' + run if run else ''} (from recorded state; " \
           f"run picked by: {ans['basis']['run']})"
    lines.append(head)
    if ans["status"] == STATUS_UNKNOWN:
        lines.append(f"  unknown — {ans['reason']}")
        return "\n".join(lines)
    if ans["status"] == STATUS_NONE:
        lines.append(f"  nothing owed — {ans['reason']}")
    for h in ans["hints"]:
        lines.append(f"  {'(optional) ' if h['optional'] else ''}{h['text']}")
        lines.append(f"    → {h['command']}" + ("   (asks before it writes)" if h["writes"]
                                                  else ""))
        for c in h["cites"]:
            lines.append(f"      from {c['source']}: {c['ref']}")
    if ans["basis"].get("note"):
        lines.append(f"  note: {ans['basis']['note']}")
    lines.append("  (nothing is run for you)")
    return "\n".join(lines)


__all__ = ["HINTS_VERSION", "STATUS_HINTS", "STATUS_NONE", "STATUS_UNKNOWN", "ADVICE", "Cite",
           "Hint", "HintRefused", "PIPELINE_ONLY", "Subject", "derive", "primary", "derive_batch",
           "render", "session_live", "timeline_path", "TIMELINE_KEEP"]
