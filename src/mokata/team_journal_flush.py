"""Split out of ``mokata.team_journal`` (0.0.31 X2b2): a pure move, no behaviour change."""

from __future__ import annotations
from .swallow import swallowed

import os
import uuid
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from . import run_mode as _rm, teamdb
from .degrade import FAILURE_PARTIAL_APPLY, FAILURE_UNREACHABLE, note_degraded
from .oslock import LockTimeout, file_lock
from .errors import ControlSignal
from mokata.team_journal import ApplyOutcome, ConflictView, FLUSH_LOCK_TIMEOUT, FlushResult, JournalEntry, OP_DELETE, SyncResult, TeamJournal, _BLOCKED, _CONFLICT, _DROPPED, _FLUSHED, _PENDING, _default_connect, _default_scan, _read_remote, apply_memory_write


CONTENDED_REASON = ("another window is already flushing this journal — skipped (its flush covers "
                    "these writes; nothing lost, nothing duplicated)")


def flush(surface: Any, *, environ: Optional[dict] = None, health: Any = None,
          probe: Optional[Callable[[str], Any]] = None,
          connect: Optional[Callable[..., Any]] = None, ledger: Any = None,
          scan: Optional[Callable[[JournalEntry], list]] = None,
          out: Optional[Callable[[str], None]] = None) -> FlushResult:
    """Flush the journal to Postgres in one batch — the shared primitive `mokata sync` drives.

    NEVER blocks and NEVER raises: an unhealthy connection returns `skipped` immediately (the
    journal stays pending — explicit work-locally, nothing lost). When healthy, each pending
    entry is secret-scanned (a secret hard-blocks that entry), then applied via CAS; a success
    marks it flushed AND records the inherited approval ledger id (C5), a lost-update marks it
    conflicted for the human gate. `health`/`connect`/`scan`/`ledger` are injectable for tests.

    MS.S5 (M-5) — SINGLE FLUSHER. The whole pass runs under a non-blocking cross-process mutex on a
    sidecar beside the journal. If another process holds it, this call returns `skipped`+`contended`
    IMMEDIATELY: no wait, no connect, no probe. That is safe, not lossy — the holder is draining the
    SAME journal file this process appends to, so these entries are in its batch (an entry appended
    after the holder's snapshot simply stays pending for the next touchpoint). The pending set is
    re-read INSIDE the lock, so a process that queued behind a just-finished flusher sees the
    entries it already flushed as flushed, and never applies them twice."""
    from . import team_health
    journal = TeamJournal.for_surface(surface)

    # Cheap unlocked pre-check: an empty journal takes no lock at all and never reaches the apply
    # path (nothing to apply), so the common single-window "nothing to flush" call is byte-identical
    # — same verdict, same result — and costs exactly what it did before.
    if not journal.pending():
        verdict = health if health is not None else team_health.check(
            surface, environ=environ, probe=probe)
        return FlushResult(flushed=0, pending=0, skipped=False, verdict=verdict,
                           reason="nothing to flush")

    try:
        with file_lock(journal.flush_lock_path, timeout=FLUSH_LOCK_TIMEOUT):
            return _flush_locked(surface, journal, environ=environ, health=health, probe=probe,
                                 connect=connect, ledger=ledger, scan=scan, out=out)
    except LockTimeout:
        if out:
            out(f"· flush skipped: {CONTENDED_REASON}")
        return FlushResult(flushed=0, pending=journal.pending_count(), skipped=True,
                           contended=True, reason=CONTENDED_REASON)


class _GroupRollback(ControlSignal):
    """Raised INSIDE a group's transaction block to roll the whole group back. Never escapes
    `_apply_approval_group`; it exists only because a transaction context manager rolls back on an
    exception, and "one member conflicted" is not an error worth propagating to the caller.

    A `ControlSignal`, NOT a `MokataError`, and the base is load-bearing rather than decorative.
    This is not a failure being reported: nothing broke, nothing degraded, the compare-and-set did
    precisely its job and the human is about to be asked. Filing it under the error base meant a
    caller doing the one thing that base exists for — `except MokataError`, to catch a failure
    mokata DEFINED — would intercept a rollback signal mid-transaction and leave the group
    half-applied with no marker on any member. The signal base makes that unrepresentable; the D5
    sweep still sees the class, so opting out of the error taxonomy is a NAMED decision, not a gap.
    """


def _approval_groups(pend: List[JournalEntry]) -> List[List[JournalEntry]]:
    """Partition the pending entries into ATOMIC UNITS: the writes that one human approval
    authorised (DB.S6/I1).

    Why `ledger_id`, and why only an INT one. A gated store method that makes several durable
    writes — `apply_proposal` on a contradiction supersedes the old row AND updates the winner —
    computes `len(ledger)+1` for each of them inside ONE WriteGate hold, so they carry the SAME
    approval seq. That shared int IS the approval, which makes it the correct atomic boundary: one
    decision by one human should have one durable outcome, not two independent ones that can half
    land. Anything that is not an int is deliberately NOT grouped: `None` (no ledger) would collapse
    every unrelated write into one giant transaction, and `"floor-recovery"` (the recovery
    migration's shared marker) would do the same to a whole rescued corpus.

    JOURNAL ORDER IS PRESERVED EVERYWHERE — across groups and within them. Sorting a group by key
    was tempting (a fleet-wide lock order makes a cross-machine deadlock unrepresentable) and is
    deliberately NOT done: "flush order is journal order" is a contract MS.S5 pinned, and a
    reordering that only pays off in a rare cross-machine cycle is not worth quietly breaking it.
    The cycle is already handled safely without it — Postgres detects the deadlock and aborts one
    side, which reaches the flush as a mid-apply exception, and that path leaves every entry
    PENDING with no marker, so the next flush simply re-applies the group."""
    groups: Dict[Any, List[JournalEntry]] = {}
    order: List[Any] = []
    for i, e in enumerate(pend):
        key = _approval_key(e)
        key = key if key is not None else ("_solo", i)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(e)
    return [groups[key] for key in order]


def _approval_key(entry: JournalEntry) -> Optional[int]:
    """The approval this entry belongs to — an INT `ledger_id`, or None for "no group".

    Extracted so that the flush's partition (`_approval_groups`) and the resolver's membership
    question (`retire_without_replace_refusal`) cannot drift: "same approval" has to mean the same
    thing to the code that applies a group atomically and to the code that refuses to break one up
    by hand, or the guard would protect a boundary the flush does not actually use. `None` and
    `"floor-recovery"` deliberately do NOT group (see `_approval_groups`), and `bool` is excluded
    because `True == 1` would silently fold a flag into approval #1."""
    led = entry.ledger_id
    return led if isinstance(led, int) and not isinstance(led, bool) else None


# I1b — the payload statuses that TAKE a fact out of the active set. `superseded` is the one the
# heal path actually writes (`apply_proposal` on a contradiction sets it on `p.old`); the rest are
# listed because they are the other ways an item stops being live, and a status that retires a fact
# must not slip past a guard that only knew about one word for it.
_RETIRING_STATUSES = frozenset({"superseded", "stale", "rejected", "archived", "deleted"})


_KEPT_LOCAL = "kept-local"


def _retires_a_fact(entry: JournalEntry) -> bool:
    """Does landing this write REMOVE a fact from the active set? A delete always does; otherwise
    it is the plain `status` column the flush already writes — read from the payload rather than
    the embedded doc, because that column is what the shared row is actually SET to."""
    if entry.op == OP_DELETE:
        return True
    return str((entry.payload or {}).get("status") or "").lower() in _RETIRING_STATUSES


def retire_without_replace_refusal(journal: "TeamJournal", conflict_id: str,
                                   resolution: str) -> Optional[str]:
    """I1b — the FAIL-CLOSED guard on resolving ONE member of a rolled-back approval group.
    Returns the refusal text, or None to allow.

    WHY THIS EXISTS ON TOP OF I1. The group transaction makes the FLUSH all-or-nothing, so a heal
    can no longer half-land by accident. But a rolled-back group surfaces as N SEPARATE conflicts
    and the resolver settles them one prompt at a time — so the very end state the transaction
    prevents is still reachable by hand: approve the write that retires the old fact, discard (or
    simply never decide) the write that installs its replacement, and the subject is left with no
    active value at all. Atomicity at the flush, non-atomicity at the resolution.

    THE ONE DIRECTION IT CLOSES is retire-without-replace, because that is the one that LOSES a
    fact silently. Keeping both sides is the opposite failure — two active facts on one subject —
    and that is visible, reviewable, and already surfaced as a contradiction proposal; nothing is
    lost while it waits. So this refuses, and nothing more: it does not decide the group, re-order
    the prompts, or offer a group verdict. Deciding a whole approval in one prompt is the
    group-decision surface, and it is DB.S7/K2 — building half of it here would be worse than the
    gap, because a half-built group verdict is one a human would trust.

    ALLOWED, deliberately: the replacement is PENDING (re-queued by a `kept-local` resolution, or
    never conflicted — either way it is landing on the next flush) or already FLUSHED. REFUSED: it
    is still CONFLICT (nobody has decided), DROPPED (`kept-remote` — discarded), or BLOCKED (a
    secret means it will never publish). A member that was compacted away is a member that FLUSHED,
    which is why an absent sibling reads as "landed" rather than as "missing".

    Costs an extra pass when the human resolves in journal order — the retirement comes first, is
    refused, and lands after the replacement is decided. That is the intended shape of a minimal
    guard: it never loses a fact, and the ergonomics of one-prompt group resolution are DB.S7's."""
    if resolution != _KEPT_LOCAL:
        # `kept-remote` DROPS the local retirement, so the fact stays active in the shared row.
        # Only publishing the retirement can lose anything.
        return None
    entries, status, _conflicts, order = journal._replay()
    entry = entries.get(conflict_id)
    if entry is None or not _retires_a_fact(entry):
        return None
    key = _approval_key(entry)
    if key is None:
        return None
    members = [i for i in order if _approval_key(entries[i]) == key]
    if len(members) < 2:
        return None
    stranded = [(i, status.get(i)) for i in members
                if i != conflict_id and not _retires_a_fact(entries[i])
                and status.get(i) not in (_PENDING, _FLUSHED)]
    if not stranded:
        return None
    why = ", ".join(f"'{entries[i].key}' {_STRANDED_WORDS.get(s, 'is not going to land')}"
                    for i, s in stranded)
    return (f"refused: this write RETIRES '{entry.key}', and it is "
            f"{members.index(conflict_id) + 1} of {len(members)} writes approved together — but "
            f"its replacement {why}. Publishing the retirement on its own leaves the subject with "
            f"NO active fact at all, and nothing anywhere saying so. Nothing was changed; the "
            f"whole approval is still open — resolve them together, deciding the replacement "
            f"first.")


_STRANDED_WORDS = {_CONFLICT: "is still undecided", _DROPPED: "was discarded",
                   _BLOCKED: "is blocked — a secret was found in it"}


def duplicate_both_active_refusal(journal: "TeamJournal", conflict_id: str,
                                  resolution: str) -> Optional[str]:
    """DB.S7d — the MIRROR of `retire_without_replace_refusal`, and the direction DB.S6 left open.

    WHY IT WAS LEFT OPEN, AND WHY IT CLOSES NOW. I1b guards the resolution that LOSES a fact. This
    guards the one that DUPLICATES it: drop the retirement (`kept-remote`, so the teammate's row —
    still the old fact, still active — stands) while the replacement lands, and the subject carries
    two active facts from a single approval nobody decided as a whole. DB.S6 judged that benign
    because nothing is lost, and it was right that nothing is lost. But nothing-lost is not
    decided: the approval ends up half-settled, in silence, by a human who never saw its two halves
    as one thing. The reason it could not be refused THERE is that refusing it would have been a
    deadlock — there was no way to settle the group as a unit. `group_decision_refusal` +
    `TeamJournal.resolve_group` are that way, so the refusal now has an exit and can exist.

    BOTH ORDERS, because the human can arrive either way and it is always the SECOND decision that
    creates the duplicate: dropping the retirement while the replacement is already landing, or
    landing the replacement when the retirement was already dropped. Guarding one order only would
    leave a guard that fires on the ordering it was written for and waves the other one through.

    NARROW BY CONSTRUCTION, so the DB.S6 allowances survive: an UNDECIDED retirement is not a
    dropped one (nothing is duplicated yet — `test_the_replacement_side_is_never_blocked_by_the_
    guard` still passes), and keeping THEIRS on both sides duplicates nothing at all."""
    entries, status, _conflicts, order = journal._replay()
    entry = entries.get(conflict_id)
    if entry is None:
        return None
    key = _approval_key(entry)
    if key is None:
        return None
    members = [i for i in order if _approval_key(entries[i]) == key and i != conflict_id]
    if not members:
        return None
    retires = _retires_a_fact(entry)
    if resolution == _KEPT_LOCAL and not retires:
        # Landing a replacement. The duplicate exists iff its retiring sibling was DISCARDED — the
        # old fact will stay active on the shared row with this one beside it.
        other = [i for i in members
                 if _retires_a_fact(entries[i]) and status.get(i) == _DROPPED]
        dropped, kept = entry.key, (entries[other[0]].key if other else "")
    elif resolution != _KEPT_LOCAL and retires:
        # Discarding a retirement. The duplicate exists iff a replacement sibling IS going to land —
        # PENDING (re-queued by a `kept-local`, landing on the next flush) or already FLUSHED. Still
        # CONFLICT, DROPPED or BLOCKED means nothing is coming, so nothing is duplicated.
        other = [i for i in members
                 if not _retires_a_fact(entries[i]) and status.get(i) in (_PENDING, _FLUSHED)]
        dropped, kept = (entries[other[0]].key if other else ""), entry.key
    else:
        return None
    if not other:
        return None
    return (f"refused: this leaves TWO ACTIVE facts on one subject. Discarding the retirement of "
            f"'{kept}' keeps it live on the shared row, and '{dropped}' — approved in the SAME "
            f"group of {len(members) + 1} writes — lands beside it. Nothing is lost, but half the "
            f"approval has now been decided one way and half the other, with nothing recording "
            f"that. Nothing was changed: decide the WHOLE APPROVAL in one prompt instead, or keep "
            f"the retirement so the replacement actually replaces something.")


class _ProjectedJournal:
    """The journal as it WOULD replay if a set of resolutions had been committed.

    This is what lets a group verdict be checked by the very guards that police one-at-a-time
    resolution, instead of by a group-shaped re-derivation of them. Both guards ask their question
    of `journal._replay()`, and the replay is a pure function of the record list
    (`_replay_records`) — so "what would the state be after this verdict" is just the records plus
    the resolutions it would write. The guards are then run UNCHANGED against that.

    It matters that this is a projection and not a rewrite of the predicates: a member the verdict
    is about to settle must not read as stranding its siblings (every member of a `kept-local`
    verdict is PENDING in the projection, so none of them strands another), while a member settled
    in an EARLIER pass keeps whatever state that pass left it in — which is exactly the case a
    fresh group-shaped predicate would have been most likely to miss."""

    def __init__(self, journal: "TeamJournal",
                 decisions: Sequence[Tuple[str, str, Optional[int]]]) -> None:
        extra = [{"kind": "resolved", "id": eid, "resolution": res, "remote_revision": rev}
                 for eid, res, rev in decisions]
        self._state = journal._replay_records(list(journal._records()) + extra)

    def _replay(self):
        return self._state


def group_decision_refusal(journal: "TeamJournal",
                           decisions: Sequence[Tuple[str, str, Optional[int]]]) -> Optional[str]:
    """DB.S7d — every per-member guard, run against the state this whole-approval verdict WOULD
    produce, BEFORE any of it is committed. Returns the first refusal, or None to allow.

    THE POINT OF THIS FUNCTION IS WHAT IT DOES NOT DO. A one-prompt group verdict looks safe by
    construction — one decision for every member, so no member can strand another — and that
    reasoning is true only for members STILL CONFLICTED. A member settled in an earlier
    one-at-a-time pass is already outside the group's reach: discard the replacement on Monday, and
    Tuesday's "keep local for the whole approval" has one member left to decide, lands the
    retirement, and the fact is gone in a single prompt the human trusted precisely because it
    claimed to cover everything. DB.S6's docstring named this in advance: a half-built group
    verdict is worse than the gap it fills.

    So the group path runs `retire_without_replace_refusal` and `duplicate_both_active_refusal`
    THEMSELVES — the shipped functions, on the shipped predicates, resolved through the module
    globals so there is exactly one definition of each question in the codebase and no second copy
    to drift. All the group layer contributes is the state they are asked about."""
    projected = _ProjectedJournal(journal, decisions)
    for entry_id, resolution, _rev in decisions:
        for guard in (retire_without_replace_refusal, duplicate_both_active_refusal):
            refusal = guard(projected, entry_id, resolution)
            if refusal is not None:
                return refusal
    return None


def approval_group_conflicts(journal: "TeamJournal", conflict_id: str) -> List[str]:
    """The still-CONFLICTED entry ids sharing this conflict's approval, in journal order.

    Membership is `_approval_key`'s answer and nothing else, so the group a human DECIDES is the
    same group the flush APPLIES — the drift `_approval_key`'s own docstring exists to prevent. A
    conflict with no approval key (`None`, or the `floor-recovery` marker) is a group of ONE rather
    than an error: the surface must degrade to the single-member case, never refuse to open."""
    entries, status, _conflicts, order = journal._replay()
    entry = entries.get(conflict_id)
    if entry is None:
        return []
    key = _approval_key(entry)
    if key is None:
        return [conflict_id]
    return [i for i in order
            if _approval_key(entries[i]) == key and status.get(i) == _CONFLICT]


def _group_transaction(conn: Any) -> Any:
    """A transaction context manager for `conn`, or None if it cannot offer one.

    I1 — psycopg3's `conn.transaction()` works on an AUTOCOMMIT connection: it emits an explicit
    BEGIN/COMMIT around the block and leaves autocommit behaviour outside it untouched (measured
    on a live PG 16 before this was written). So mokata's connection posture does not have to
    change to get all-or-nothing, and the file locks the flush relies on — the single-flusher mutex
    and the append lock — are not DB-level constructs and are unaffected either.

    Returning None is the honest degrade for a connection object that has no `transaction` (an
    injected double). The caller then falls back to per-entry apply and reports any partial
    outcome LOUDLY, rather than pretending an atomicity it did not get."""
    factory = getattr(conn, "transaction", None)
    if not callable(factory):
        return None
    try:
        return factory()
    except Exception:  # pragma: no cover - a driver that has the name but not the behaviour
        swallowed()
        return None


def _record_flushed(journal: TeamJournal, entry: JournalEntry, outcome: ApplyOutcome,
                    ledger: Any) -> None:
    journal.mark_flushed(entry.id, remote_revision=outcome.new_revision)
    if ledger is not None:
        # C5 / P2 — the flush INHERITS the original approval; record its ledger id so the audit
        # trail links deferred durability back to the human decision (no bypass). `already_applied`
        # keeps that trail HONEST about the M-5 case: this pass recognised the write as already
        # landed and marked it flushed, rather than applying it twice.
        ledger.record("team_flush", journal_id=entry.id, table=entry.table,
                      key=entry.key, actor=entry.actor,
                      approval_ledger_id=entry.ledger_id, revision=outcome.new_revision,
                      already_applied=outcome.already_applied,
                      reason=("already applied by another flush — marked flushed, NOT "
                              "re-applied (exactly-once, MS.S5)"
                              if outcome.already_applied
                              else "flush inherits the original human approval (P2)"))


def _apply_approval_group(conn: Any, journal: TeamJournal, group: List[JournalEntry], *,
                          ledger: Any, out: Optional[Callable[[str], None]],
                          do_scan: Callable[[JournalEntry], list]) -> tuple:
    """Apply ONE approval's writes. Returns `(flushed, conflicts, blocked, already_applied)`.

    A single-entry group is byte-identical to the pre-DB.S6 loop: same scan, same apply, same
    markers, same ledger record, and no transaction is opened at all.

    A MULTI-entry group is the case I1 exists for. `apply_proposal` on a contradiction issues two
    durable writes — retire the old fact, install the new one — under one human decision. Applied
    independently, the first can land and the second lose its CAS, which leaves the shared store
    with the old fact retired and the new one absent: the subject has NO active value, and nothing
    anywhere says so. That is silent fact-loss, and it is the reachable-by-accident kind.

    So the group is applied inside ONE transaction and any conflict rolls back ALL of it. The human
    then sees the whole approval as conflicted — N proposals carrying a detail that says they are
    one unit — instead of a half-applied heal nobody can see.

    A secret in ANY member blocks the WHOLE group: the offending entries are marked blocked and the
    rest are left PENDING (no marker, so the next flush retries them). Publishing the innocent half
    of a blocked approval would be the same partial apply by another route."""
    solo = len(group) == 1

    # --- secret scan first: nothing in a group publishes if any member is blocked.
    findings = {e.id: do_scan(e) for e in group}
    if any(findings.values()):
        blocked = 0
        for e in group:
            if findings[e.id]:
                journal.mark_blocked(
                    e.id, detail="blocked: secret detected in the payload — NOT published")
                blocked += 1
                if out:
                    out(f"⚠ blocked publish of {e.key}: secret detected "
                        f"(remove it, then re-sync)")
        if not solo and out:
            out(f"⚠ the other {len(group) - blocked} write(s) approved alongside it were NOT "
                f"published either — one approval lands as a unit (they stay pending)")
        return 0, 0, blocked, 0

    def _apply(entry: JournalEntry) -> Optional[ApplyOutcome]:
        try:
            return apply_memory_write(conn, entry)
        except Exception as exc:
            # D5 — the DB failed MID-APPLY (the statement, or `_read_remote`'s CAS-miss re-read,
            # which no longer lies about it). Broad by necessity: `conn` is a psycopg connection
            # and psycopg is an OPTIONAL extra, so its error class cannot be named at module scope
            # — and narrowing it wrong here would turn a transient DB blip into a CRASHED flush.
            #
            # The entry is simply left PENDING: we append NO marker, so the replay still reads it
            # as pending and the next healthy flush re-applies it (idempotently — MS.S5). That is
            # the ONLY safe outcome. Marking it flushed on a failed read is precisely the false
            # success this fix removes; marking it conflicted would invent a concurrent writer that
            # does not exist. Loud once per process, and `pending` stays true.
            swallowed()
            note_degraded("team-flush", FAILURE_UNREACHABLE,
                          fallback="the entry stays PENDING — nothing is lost",
                          fix="run `mokata sync` once the connection is healthy",
                          detail=f"{type(exc).__name__}: {exc}")
            return None

    if solo:
        outcome = _apply(group[0])
        if outcome is None:
            return 0, 0, 0, 0
        if outcome.status == "ok":
            _record_flushed(journal, group[0], outcome, ledger)
            return 1, 0, 0, (1 if outcome.already_applied else 0)
        journal.mark_conflict(group[0].id, detail=outcome.detail, remote=outcome.remote)
        return 0, 1, 0, 0

    txn = _group_transaction(conn)
    if txn is None:
        return _apply_group_without_transaction(conn, journal, group, ledger=ledger, out=out,
                                                apply=_apply)

    outcomes: Dict[str, ApplyOutcome] = {}
    try:
        with txn:
            for entry in group:
                outcome = _apply(entry)
                if outcome is None or outcome.status != "ok":
                    outcomes[entry.id] = outcome or ApplyOutcome(
                        "conflict", detail="the database was unreachable mid-apply")
                    raise _GroupRollback
                outcomes[entry.id] = outcome
    except _GroupRollback:
        _mark_group_conflicted(conn, journal, group, outcomes, out=out)
        return 0, len(group), 0, 0

    already = 0
    for entry in group:
        _record_flushed(journal, entry, outcomes[entry.id], ledger)
        already += 1 if outcomes[entry.id].already_applied else 0
    return len(group), 0, 0, already


def _mark_group_conflicted(conn: Any, journal: TeamJournal, group: List[JournalEntry],
                           outcomes: Dict[str, ApplyOutcome], *,
                           out: Optional[Callable[[str], None]]) -> None:
    """Roll-back bookkeeping: EVERY member of the group is marked conflicted, including the ones
    whose statement succeeded before the rollback undid it.

    The remote state is re-read per member rather than reused from the outcome, because the members
    that "succeeded" have no remote to report and a `ConflictView` with `remote=None` renders the
    other writer's value as unreadable — which would be a worse conflict prompt than one extra
    SELECT costs. The detail names the group, so the human resolving these knows they belong to one
    approval and should be decided together."""
    n = len(group)
    for entry in group:
        own = outcomes.get(entry.id)
        try:
            remote = _read_remote(conn, entry.key)
        except Exception:
            # A re-read that fails after a rollback costs only the richness of the prompt; the
            # conflict marker itself must still land, or the entry would silently stay pending and
            # be retried forever against a row it can never win.
            swallowed()
            remote = own.remote if own is not None else None
        detail = (own.detail if own is not None and own.status == "conflict"
                  else "rolled back with the rest of this approval")
        journal.mark_conflict(
            entry.id,
            detail=(f"{detail} — this write is 1 of {n} approved together and the whole approval "
                    f"was rolled back atomically (nothing partial was published); resolve all "
                    f"{n} together"),
            remote=remote)
    if out:
        out(f"⚠ an approval of {n} writes hit a conflict — ALL {n} were rolled back "
            f"(nothing partial was published). Resolve them together: `mokata sync`")


def _apply_group_without_transaction(conn: Any, journal: TeamJournal, group: List[JournalEntry], *,
                                     ledger: Any, out: Optional[Callable[[str], None]],
                                     apply: Callable[[JournalEntry], Optional[ApplyOutcome]]
                                     ) -> tuple:
    """The DETECT-AND-SURFACE fallback for a connection that cannot open a transaction.

    Every real deployment takes the prevention path — psycopg3 offers `transaction()` on an
    autocommit connection, which is measured, not assumed. This branch exists for an injected
    connection object that does not (a test double, an exotic adapter), and its contract is
    narrower and honest: it applies per entry exactly as the pre-DB.S6 flush did, and if the
    approval lands only PARTLY it says so LOUDLY through the degrade channel rather than returning
    a clean-looking verdict over a half-written heal."""
    flushed = conflicts = already = 0
    for entry in group:
        outcome = apply(entry)
        if outcome is None:
            continue
        if outcome.status == "ok":
            _record_flushed(journal, entry, outcome, ledger)
            flushed += 1
            already += 1 if outcome.already_applied else 0
        else:
            journal.mark_conflict(entry.id, detail=outcome.detail, remote=outcome.remote)
            conflicts += 1
    if flushed and (conflicts or flushed != len(group)):
        message = (f"{flushed} of {len(group)} writes from ONE approval landed — the rest did "
                   f"not. The shared store is in a PARTIAL state for this decision.")
        note_degraded("team-flush", FAILURE_PARTIAL_APPLY,
                      fallback=message,
                      fix=("run `mokata sync` and resolve the remaining conflicts, then re-check "
                           "`mokata memory` for this subject"),
                      detail="this connection could not open a transaction, so the approval could "
                             "not be applied atomically")
        if out:
            out(f"⚠ {message}")
    return flushed, conflicts, 0, already


def _flush_locked(surface: Any, journal: TeamJournal, *, environ: Optional[dict], health: Any,
                  probe: Optional[Callable[[str], Any]], connect: Optional[Callable[..., Any]],
                  ledger: Any, scan: Optional[Callable[[JournalEntry], list]],
                  out: Optional[Callable[[str], None]]) -> FlushResult:
    """One flush pass, run as the SOLE flusher of this journal (MS.S5). Identical to the pre-MS.S5
    flush except that the pending set is snapshotted HERE — under the mutex — so it can't be stale:
    an entry another process just flushed replays as flushed, not as pending."""
    from . import team_health
    verdict = health if health is not None else team_health.check(
        surface, environ=environ, probe=probe)
    pend = journal.pending()

    if not pend:
        return FlushResult(flushed=0, pending=0, skipped=False, verdict=verdict,
                           reason="nothing to flush")

    if not getattr(verdict, "ok", False):
        return FlushResult(flushed=0, pending=len(pend), skipped=True, verdict=verdict,
                           reason=("connection not healthy — journaled locally; "
                                   "run `mokata sync` when reconnected (work-locally, nothing lost)"))

    conn = (connect or _default_connect)(surface, environ)
    if conn is None:
        return FlushResult(flushed=0, pending=len(pend), skipped=True, verdict=verdict,
                           reason="no reachable connection to flush to (driver/DSN unavailable)")

    do_scan = scan or _default_scan
    flushed = conflicts = blocked = already = 0
    for group in _approval_groups(pend):
        f, c, b, a = _apply_approval_group(conn, journal, group, ledger=ledger, out=out,
                                           do_scan=do_scan)
        flushed += f
        conflicts += c
        blocked += b
        already += a

    # J-PERF — compact the dead history this flush (and every flush before it) left behind. Here,
    # at the END of a successful pass, is the one moment the journal is at its most settled: we are
    # the sole flusher (the mutex is held by our caller), every entry we could resolve has its
    # marker on disk, and no further append is coming from this pass. Past the threshold only — a
    # normal flush leaves the file untouched. Best-effort by construction: compaction is pure
    # housekeeping, so a failure to take the append lock (a stuck concurrent writer) must never turn
    # a SUCCESSFUL flush into an error. The dead lines simply stay and the next flush tries again.
    try:
        journal.compact_if_needed()
    except (LockTimeout, OSError):
        pass

    return FlushResult(flushed=flushed, conflicts=conflicts, blocked=blocked, already_applied=already,
                       pending=len(journal.pending()), skipped=False, verdict=verdict)


# --------------------------------------------------------------------------- sync (reconcile)
def _conflict_prompt(c: ConflictView) -> str:
    remote_rev = (c.remote or {}).get("revision")
    return (f"mokata · sync conflict on '{c.key}': {c.detail}\n"
            f"  your local write vs the remote version (revision {remote_rev}).\n"
            f"  Keep your LOCAL version (overwrite the remote)?  "
            f"[y = keep local / n = keep remote]")


def _ask_conflict(c: ConflictView, *, assume_yes: bool,
                  confirm: Optional[Callable[[str], bool]],
                  emit: Callable[[str], None]) -> str:
    """ASK the human which side wins → 'approve' (keep yours) | 'discard' (keep theirs) | 'defer'.

    DB.S6/R4 — this only ASKS. It settles nothing: the decision is handed to
    `MemoryStore.apply_proposal`, which is the ONE place a conflict's state actually changes. That
    split is the whole point of R4 — `sync` used to own a second, independent resolver, so
    resolving here and resolving through the healing path could drift apart.

    NEVER silently picks a winner: with no way to ask (non-interactive, no `confirm`) it DEFERS
    (leaves the entry conflicted) rather than last-writer-wins. The vocabulary is the healing
    path's, so the two entry points cannot disagree about what a word means."""
    emit(_conflict_prompt(c))
    if confirm is not None:
        return "approve" if confirm(_conflict_prompt(c)) else "discard"
    if assume_yes:
        return "defer"                         # can't decide safely without a human
    from .prompt import read_yes_no
    try:
        keep_local = read_yes_no(_conflict_prompt(c),
                                 "Keep your LOCAL version (overwrite the remote)?")
    except Exception:                          # non-interactive stdin → fail-closed to defer
        swallowed()
        return "defer"
    return "approve" if keep_local else "discard"


def _group_prompt(group: List[ConflictView]) -> str:
    """DB.S7d — the ONE question for a whole rolled-back approval. It lists every member, for the
    same reason `render_group_decision` does: a single prompt that hides how many durable writes it
    covers is worse than the N honest prompts it replaces."""
    rows = "\n".join(f"    · '{c.key}': {c.detail}" for c in group)
    return (f"mokata · sync conflict — {len(group)} writes approved TOGETHER all lost their CAS:\n"
            f"{rows}\n"
            f"  They were one approval, so they are decided as one: keeping only some of them is "
            f"how a fact gets retired with nothing in its place, or duplicated on the shared row.\n"
            f"  Keep your LOCAL versions for ALL of them (overwrite the remote)?  "
            f"[y = keep local / n = keep remote]")


def _ask_group(group: List[ConflictView], *, assume_yes: bool,
               confirm: Optional[Callable[[str], bool]],
               emit: Callable[[str], None]) -> str:
    """ASK once for the whole approval → 'approve' | 'discard' | 'defer'. Settles nothing, exactly
    as `_ask_conflict` settles nothing: the decision is handed to `MemoryStore
    .apply_group_decision`, which is where the guards run and the state changes."""
    prompt = _group_prompt(group)
    emit(prompt)
    if confirm is not None:
        return "approve" if confirm(prompt) else "discard"
    if assume_yes:
        return "defer"                         # can't decide safely without a human
    from .prompt import read_yes_no
    try:
        keep_local = read_yes_no(prompt, "Keep your LOCAL versions for ALL of them?")
    except Exception:                          # non-interactive stdin → fail-closed to defer
        swallowed()
        return "defer"
    return "approve" if keep_local else "discard"


def _conflict_groups(journal: "TeamJournal",
                     conflicts: List[ConflictView]) -> List[List[ConflictView]]:
    """Partition the conflicts into approvals, computed ONCE from the pre-resolution snapshot.

    Deriving it up front rather than per iteration matters: resolving one group rewrites the
    journal, and a membership question asked mid-loop would be answered against a state the
    partition was not built from."""
    by_id = {c.id: c for c in conflicts}
    groups: List[List[ConflictView]] = []
    seen: set = set()
    for c in conflicts:
        if c.id in seen:
            continue
        ids = [i for i in approval_group_conflicts(journal, c.id) if i in by_id] or [c.id]
        seen.update(ids)
        groups.append([by_id[i] for i in ids])
    return groups


def _conflict_resolver(surface: Any, ledger: Any) -> Callable[..., bool]:
    """R4 — the delegation seam: `(ConflictView, decision) -> committed?`, routed through
    `MemoryStore.apply_proposal`.

    `sync` no longer knows HOW a conflict is settled; it only knows who to ask and who to tell.
    The projection into plain fields happens where it belongs (the memory layer's team-writer
    boundary), so the same `CROSS_WRITER` proposal object drives both entry points — resolving via
    `sync` and resolving via `apply_proposal` are the same code, not two implementations that
    happen to agree today (I8).

    `assume_yes=True` on the store call is NOT a bypass of the human gate: the human has already
    been asked, one prompt above, exactly as `mokata memory edit` has done since Stage 54c. The
    WriteGate's SECRET hard-block still fires — approve cannot override a security block.

    Degrade-clean: if the store cannot be built at all (memory disabled, an unreachable backend),
    the conflict is simply not resolved and stays conflicted, which is the safe state and the one
    `sync` already reports as deferred."""
    from .memory.store import MemoryStore
    try:
        store = MemoryStore.from_surface(surface)
    except Exception as exc:
        # D5 — BROAD by necessity: `from_surface` composes the configured backend chain (SQLite,
        # Postgres via an OPTIONAL driver, the vault backend), so its raisable set spans classes
        # this module cannot name without depending on the optional extras. The fallback is the
        # SAFE direction and it is LOUD: every conflict stays conflicted and is counted as
        # deferred, so `sync` prints "some conflicts need your decision" rather than reporting a
        # clean pass over conflicts it silently could not touch.
        swallowed()
        note_degraded("sync-conflicts", FAILURE_UNREACHABLE,
                      fallback="conflicts stay CONFLICTED — none were resolved",
                      fix="run `mokata doctor`, then `mokata sync` again",
                      detail=f"{type(exc).__name__}: {exc}")
        return lambda _c, _d: False

    def _resolve(c: ConflictView, decision: str, *, whole_group: bool = False) -> bool:
        # Looked up FRESH per conflict rather than snapshotted: resolving one conflict re-queues a
        # write and can flush, so a snapshot taken before the loop would carry stale remote
        # revisions into later decisions — and a stale revision is exactly what a CAS is for.
        proposal = next((p for p in store.cross_writer_proposals() if p.conflict_id == c.id), None)
        if proposal is None:                   # already resolved (a sibling window got there first)
            return False
        # DB.S7d — the group verdict is the SAME resolver, one method along: `apply_group_decision`
        # runs the identical guards and the identical gate, then commits every member in one
        # append. `sync` still settles nothing itself (R4).
        if whole_group:
            return bool(store.apply_group_decision(proposal, decision, assume_yes=True).changed)
        return bool(store.apply_proposal(proposal, decision, assume_yes=True).changed)

    return _resolve


def sync(surface: Any, *, environ: Optional[dict] = None, assume_yes: bool = False,
         confirm: Optional[Callable[[str], bool]] = None, health: Any = None,
         connect: Optional[Callable[..., Any]] = None, ledger: Any = None,
         recover: Optional[Callable[[], int]] = None,
         out: Optional[Callable[[str], None]] = None) -> SyncResult:
    """`mokata sync` = manual flush + reconcile (doc 48 E3). Recovers stranded floor rows, flushes
    the journal (carrying each original approval, C5), then reconciles every CAS conflict through
    the human gate (P2) — keep-local re-queues + re-flushes, keep-remote drops the local write,
    and an un-decided conflict stays deferred. Never silent last-writer-wins."""
    emit = out or (lambda *_a: None)
    recovered = 0
    if recover is not None:
        try:
            recovered = int(recover() or 0)
        except Exception as exc:               # recovery is best-effort — never break sync
            swallowed()
            emit(f"floor recovery skipped: {exc}")

    r1 = flush(surface, environ=environ, health=health, connect=connect, ledger=ledger, out=emit)
    if r1.skipped:
        return SyncResult(recovered=recovered, skipped=True, verdict=r1.verdict,
                          reason=r1.reason, pending=r1.pending)

    journal = TeamJournal.for_surface(surface)
    conflicts = journal.conflicts()
    resolved_local = resolved_remote = deferred = 0
    if conflicts:
        # R4 — ONE resolver. `sync` asks; the STORE settles. Built once, outside the loop, because
        # `apply_proposal` is the same gated path `mokata memory` drives, and a per-conflict store
        # would re-open the backend for every decision.
        resolve = _conflict_resolver(surface, ledger)
    # DB.S7d — conflicts are settled by APPROVAL, not one row at a time. A rolled-back approval
    # surfaces as N conflicts, and deciding them separately is what produced both half-decided end
    # states the guards refuse; it also cost an extra `mokata sync` pass, because the retirement
    # comes first in journal order and is refused until its replacement is decided. A group of one
    # takes the byte-identical single-conflict path below.
    for group in (_conflict_groups(journal, conflicts) if conflicts else []):
        whole_group = len(group) > 1
        c = group[0]
        decision = (_ask_group(group, assume_yes=assume_yes, confirm=confirm, emit=emit)
                    if whole_group
                    else _ask_conflict(c, assume_yes=assume_yes, confirm=confirm, emit=emit))
        if decision == "defer":
            deferred += len(group)
            continue
        if not resolve(c, decision, whole_group=whole_group):
            # The store refused (a guard, the gate declined, or a secret was found in the value
            # being re-published). Every entry stays CONFLICTED — which is the safe state — and the
            # next `detect_issues` surfaces them again. Counting them as deferred keeps the verdict
            # honest: nothing was resolved.
            deferred += len(group)
            continue
        if decision == "approve":
            resolved_local += len(group)
        else:
            resolved_remote += len(group)
        if ledger is not None:
            for member in group:
                ledger.record("team_sync_conflict", journal_id=member.id, key=member.key,
                              decision=("kept-local" if decision == "approve" else "kept-remote"),
                              remote_revision=(member.remote or {}).get("revision"),
                              reason="sync conflict resolved by a person (P2)")

    # re-flush the kept-local entries (now re-queued at the current remote revision).
    r2 = FlushResult()
    if resolved_local:
        r2 = flush(surface, environ=environ, health=health, connect=connect, ledger=ledger,
                   out=emit)

    return SyncResult(recovered=recovered, flushed=r1.flushed + r2.flushed,
                      conflicts_found=len(conflicts), resolved_local=resolved_local,
                      resolved_remote=resolved_remote, deferred=deferred,
                      blocked=r1.blocked + r2.blocked, pending=len(journal.pending()),
                      skipped=False, verdict=r1.verdict)


# --------------------------------------------------------------------------- floor recovery
def recover_stranded_floor(surface: Any, *, floor_rows: List[Dict[str, Any]],
                           remote_ids, project: Optional[str] = None, actor: str = "user",
                           ledger_id: Any = "floor-recovery") -> int:
    """Recovery migration (doc 48 finding 3): rows the OLD silent fallback stranded in the local
    SQLite floor are enqueued into the journal so they flush through the SAME gated path. A floor
    row already present remotely (`remote_ids`) or already pending is skipped, so re-running is
    idempotent. Returns the number newly enqueued. Team-mode only (no-op in local mode)."""
    if _rm.read_mode(surface) != _rm.TEAM:
        return 0
    journal = TeamJournal.for_surface(surface)
    have = {e.key for e in journal.pending()} | {e.key for e in journal.blocked()}
    have |= {c.key for c in journal.conflicts()}
    remote = set(remote_ids or ())
    n = 0
    for row in floor_rows:
        rid = row.get("id")
        if not rid or rid in remote or rid in have:
            continue
        journal.append(JournalEntry(
            id=uuid.uuid4().hex, op="memory_put", table=teamdb.MEMORY_TABLE, key=rid,
            payload=row, ledger_id=ledger_id, project=project, actor=actor,
            base_revision=None, source="recovery"))
        have.add(rid)
        n += 1
    return n


def _floor_rows(surface: Any, project: Optional[str]) -> List[Dict[str, Any]]:
    """Read the local SQLite memory floor as flush-ready payload rows. These are the rows the OLD
    silent fallback may have stranded off the shared DB.

    D5 — this used to be `except Exception: return []`, and "[] on any error" is the one answer a
    RECOVERY step must never give: a locked or corrupt floor DB read back as "no stranded rows", so
    floor recovery silently NEVER RAN and `mokata sync` reported a clean pass over a floor it had
    not managed to open. The error now PROPAGATES to the sole caller path (`live_recover`, driven
    only by `sync`'s `recover=` hook), whose EXISTING handler prints `floor recovery skipped: {exc}`
    — the loud channel already exists, so this needs no new notice, only an end to the silence.

    An ABSENT floor is still `[]`: that is genuinely "nothing was stranded", not a failure."""
    import json as _json
    from . import TEMP_LOCAL_DIRNAME as _tl
    from .memory.backends import SQLiteBackend
    path = os.path.join(surface.mokata_dir, _tl, "memory", "memory.db")
    if not os.path.exists(path):
        return []
    floor = SQLiteBackend(path)
    try:
        return [{"id": item.id, "mtype": item.mtype, "subject": item.subject,
                 "status": item.status, "doc": _json.dumps(item.to_dict()),
                 "project": project}
                for item in floor.all()]
    finally:
        floor.close()                          # never leak the handle on a failed read


def _db_errors() -> tuple:
    """The exception classes a LIVE psycopg connection raises, or `()` when the driver is absent.

    psycopg is an OPTIONAL extra, so `psycopg.Error` cannot be named at module scope. It can be
    named HERE, at call time — and when it can't be, there is no live connection either (the connect
    already degraded to `None`), so the empty tuple is not a gap: the guarded block never runs."""
    try:
        import psycopg
    except ImportError:                         # pragma: no cover - the extra is absent
        return ()
    return (psycopg.Error,)


def live_recover(surface: Any, environ: Optional[dict], *, project: Optional[str] = None,
                 actor: str = "user") -> int:
    """The CLI's floor-recovery step: read the SQLite floor + the remote id set, then enqueue any
    stranded rows. A floor that cannot be READ now propagates (D5 — see `_floor_rows`): `sync`'s
    `recover=` handler prints `floor recovery skipped: {exc}` rather than reporting a clean pass."""
    rows = _floor_rows(surface, project)
    if not rows:
        return 0
    conn = _default_connect(surface, environ)
    remote_ids = set()
    if conn is not None:
        try:
            got = conn.execute(f"SELECT id FROM {teamdb.MEMORY_TABLE}").fetchall()  # nosec B608
            remote_ids = {r[0] for r in got}
        except _db_errors():
            # An unread remote id-set is SAFE to treat as empty: a floor row that IS already remote
            # is re-enqueued, flushes as an INSERT ... ON CONFLICT DO NOTHING, and the CAS miss is
            # recognised as already-applied (MS.S5) — never a duplicate, never an overwrite. This is
            # a real fallback, not a false success, so it stays a fallback.
            swallowed()
            remote_ids = set()
    return recover_stranded_floor(surface, floor_rows=rows, remote_ids=remote_ids,
                                  project=project, actor=actor, ledger_id="floor-recovery")
