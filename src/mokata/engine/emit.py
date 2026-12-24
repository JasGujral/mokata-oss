"""SI-DEV.0 — THE spec-emit path: one committer, re-invoked by every surface.

Before this module, `emitted_spec` had exactly one writer — a `store.write` buried in
`phases.py:_emit` — reachable only through `run_pipeline()`, which nothing in `src/` called. The
spec that the whole methodology turns on (the `spec-persisted` gate, the completeness gate, the
`spec-check` regression guard) could not be produced by any command a human or a model could run.
The gate that demanded it therefore blocked forever, and the guard that read it always found
nothing. This module is that missing writer, and it is deliberately the ONLY one:

    spec_commit(store, spec)      the durable write itself — emitted_spec + spec_corpus
    emit_spec(surface, ...)       the use-case: the REAL completeness gate, then a gated commit

`phases.py:_emit` (the engine pipeline), `cli_commands/spec.py` (`mokata spec emit`) and
`mcp/tools_write.py:spec_emit` all land here. One committer means one place where the spec's shape
is decided, one place the corpus is kept in step, and one place a later stage (SI-DEV's scope
section) has to touch.

The two writes are ONE commit
-----------------------------
`emitted_spec` is THIS RUN's spec — session-scoped by `SessionScopedStore`, so it lands at the
physical `emitted_spec__<run_id>` the SI.1 hook resolves. `spec_corpus` is the SHARED, cross-run
archive that `spec-check` (`engine/spec_awareness.load_spec_corpus`) reads — deliberately NOT
session-scoped, because a regression guard that could only see the current window's spec would
miss exactly the specs it exists to protect. Both are written inside the same `commit=` closure
the WriteGate runs, so a spec is never on record without the corpus knowing about it (which was
the state the whole repo was in until now).

Supersede-by-title, not append-blindly
--------------------------------------
Re-emitting a spec (a refined AC, a second pass) must not leave two contradictory copies in the
corpus for the guard to trip over. An entry with the same title is REPLACED; anything else is
appended. The corpus is capped (`MAX_CORPUS`, oldest dropped) so a long-lived repo cannot grow an
unbounded state file. Both are bounded, honest choices, not deep semantics — real spec versioning
(vN superseded-not-deleted, diffs ledgered) is SI-DEV's job, and this module leaves room for it.

SPEC-REEMIT-CLOBBER — the run's spec is superseded, never overwritten
--------------------------------------------------------------------
The paragraph above was true of the CORPUS and quietly false of the RUN's spec. `spec_commit`
archived the prior spec only when a caller PASSED `archive_key` — which `amend.py:finish_amend`
does and no emit surface ever did — so a second emit overwrote `emitted_spec` outright: no bump, no
archive, the prior spec gone. Its `version=1` DEFAULT made it worse than a no-op, rewinding a v3
spec's counter to 1 so the next amendment archived on top of a key it had already used.

So the supersede now DERIVES here, in the one committer, whenever a caller says nothing
(`reemit_verdict`): vN is copied to `spec_archive__<run>__v<N>` and the new spec lands as vN+1, on
every surface at once. A surface that forgets cannot lose a spec — the committer will not let it.

The CONSENT question that rides on top of it is deliberately NOT the committer's (see
`reemit_verdict`): whether a given replacement may happen at all is a gate decision, and it is
answered before a human is ever shown a proposal.

Clean-room. Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations
from ..swallow import swallowed

import json
import os
from dataclasses import dataclass, replace
from typing import Any, Callable, Dict, List, Optional

from ..govern import WriteGate, WriteRequest
from ..govern.trust import CLI_SURFACE
from ..errors import MokataError
from ..spec_scope import SCOPE_KEY, DeferredItem, SpecScope, scope_from_dict
from .completeness import run_completeness_gate, standalone_note
from .spec import Spec, TestRef
from .spec_awareness import SPEC_CORPUS_KEY
from .spec_gate import SPEC_STATE_KEY
from .spec_quality import GATE as SQ_GATE

# The WriteGate identity of a spec emit — the `tool` the trust dial (K3/SI.4) and the audit ledger
# see. Already the name `phases.py:_emit` used; now it is a real, registered surface too.
EMIT_TOOL = "spec_emit"

# The gate's write kind + target (what a human sees in the approval preview).
EMIT_KIND = "config"
EMIT_TARGET = "spec:emit"

# The most specs kept in the shared corpus. Generous — a repo would need this many DISTINCT spec
# titles before the oldest is dropped — and bounded, so `spec_corpus.json` cannot grow forever.
MAX_CORPUS = 64


@dataclass(frozen=True)
class EmitOutcome:
    """What an emit did (doc 85 §3: a `*Outcome` is a gate verdict)."""

    committed: bool
    reason: str
    gate: str = ""                       # the gate that decided, when one refused
    ac_count: int = 0
    unmapped: tuple = ()                 # ACs with no test — why completeness refused
    corpus_size: int = 0
    version: int = 1                     # the version this emit landed as (SPEC-REEMIT-CLOBBER)
    superseded: str = ""                 # where the spec it REPLACED is archived ("" on a first emit)
    # SPEC-STANDALONE-SILENT — the completeness gate's standalone note, or "" when an approved
    # direction IS on record. The gate has always KNOWN this (`approach_present` /
    # `refinements_present`); the `GateResult` was simply discarded on the PASS path, so the CLI had
    # nothing to print and a supported path emitted in total silence. Carried as the note itself
    # rather than a bool so there is one truth and no surface re-words it.
    standalone_note: str = ""
    # SPEC-ANCHOR S3 (0.0.23 D4) — the completeness gate's NON-blocking advisories (anchorless or
    # unresolved anchors, a decision-less approach), carried so the surface can show them.
    warnings: tuple = ()
    # SQ.S1 (0.0.23 D5) — the spec-quality verdict (`engine/spec_quality.QualityVerdict`), on every
    # outcome that reached the battery. None when the emit was refused before it.
    quality: Any = None
    # SPEC-STANDALONE residual (2) (0.0.23 D6) — the completeness `GateResult` itself, so a surface
    # renders the gate's OWN `render()` rather than re-wording it (it had no production caller).
    completeness: Any = None

    @property
    def blocked_by_quality(self) -> bool:
        return not self.committed and self.gate == SQ_GATE

    @property
    def standalone(self) -> bool:
        """No approved brainstorm approach or refinement set stood behind this spec."""
        return bool(self.standalone_note)

    @property
    def blocked_by_completeness(self) -> bool:
        return not self.committed and self.gate == "completeness"

    @property
    def blocked_by_reemit(self) -> bool:
        """Refused because the run has work in flight — the answer is `spec_amend`, not approval."""
        return not self.committed and self.gate == REEMIT_GATE


# ======================================================================================
# AP-SD — ONE truth: the spec's deferred scope DERIVES from the approved approach's decisions[]
# ======================================================================================

def derive_scope(scope: Optional[SpecScope], decisions: Any) -> Optional[SpecScope]:
    """The spec's DEFERRED scope, derived at emit from the approved approach's `decisions[].deferred`
    — never hand-written a second time. The AUTHORIZED surface stays the spec payload's (the approach
    declares no authorized set); the DEFERRED list is the decisions' deferrals, UNIONED with any the
    spec payload still declared whose id the decisions did not already cover (dedup by id — the
    decision is the source of truth).

    Pure and total. Byte-identical when the decisions carry NO deferrals: returns `scope` unchanged
    (the same object), so a pre-AP-SD approach leaves SI-DEV's scope semantics exactly as today."""
    derived: List[DeferredItem] = []
    for d in decisions or []:
        for df in (getattr(d, "deferred", None) or []):
            derived.append(DeferredItem(
                id=getattr(df, "id", "") or "", item=getattr(df, "item", "") or "",
                paths=tuple(getattr(df, "paths", ()) or ()),
                markers=tuple(getattr(df, "markers", ()) or ())))
    if not derived:
        return scope
    # 0.0.31 S2 — a payload deferral the decisions supersede by id still DEFERS its page items: the
    # `covers` it named are carried onto the decision's item, never lost in the dedup.
    named = {i.id: i.covers for i in (scope.deferred if scope is not None else ()) if i.covers}
    derived = [replace(i, covers=named[i.id]) if i.id in named else i for i in derived]
    seen = {i.id for i in derived}
    authorized = scope.authorized if scope is not None else ()
    kept = tuple(i for i in (scope.deferred if scope is not None else ()) if i.id not in seen)
    return SpecScope(authorized=authorized, deferred=tuple(derived) + kept)


# ======================================================================================
# the durable write
# ======================================================================================

def preview_content(store: Any, spec: Spec, tests: Any = None) -> str:
    """The JSON a human PREVIEWS for a spec emit — with the scope DERIVED exactly as
    `spec_commit` will write it (AP-SD-FU). The derivation lives in the committer, so the raw
    payload preview understated the deferred items the approved approach's `decisions[].deferred`
    adds; this projects them into the preview so the human sees precisely what lands. Pure display:
    the durable write is still `spec_commit` (which derives), so what is WRITTEN is unchanged. Reads
    decisions from the SAME `store` the paired `spec_commit` uses, so preview and write never diverge;
    byte-identical to `json.dumps(spec.to_dict())` when the approach records no deferrals."""
    from ..brainstorm import load_decisions
    derived = derive_scope(spec.scope, load_decisions(store))
    shown = spec if derived is spec.scope else replace(spec, scope=derived)
    # SPEC-ANCHOR S1 — the per-AC anchors `spec_commit` will derive, projected the same way, on a
    # COPY (the preview must not mutate the spec it describes).
    import copy
    from .spec_anchor import derive_anchors
    approved = _approved(store)
    shown = derive_anchors(copy.deepcopy(shown), approved)
    # 0.0.25 Lane D — the domains `spec_commit` will derive, projected onto the same copy, so the
    # human approves the routing (which domain skills develop + review will load) with the plan.
    from ..domains import derive_spec_domains
    derive_spec_domains(shown, approved, root=_repo_root(store))
    body = shown.to_dict()
    mapping = page_mapping(store, spec)
    if mapping:
        body["change_page"] = mapping
    # L9 r4 — a bare test name the emit resolved to a file is NAMED in what the human approves.
    from ..committed_specs import resolution_lines
    resolved = resolution_lines(tests or [])
    if resolved:
        body["test_resolutions"] = resolved
    return json.dumps(body)


def page_mapping(store: Any, spec: Spec) -> List[Dict[str, Any]]:
    """0.0.31 S2 — what the human approving a spec sees of the change page: every approved item
    with the criteria / deferrals that cover it (`[]` → none, so a thin mapping is visible).
    Empty when no page was asked for, and then nothing is added to any preview."""
    from .completeness import page_items
    out = []
    for i in page_items(spec, _approved(store)):
        iid = str(i.get("id"))
        by = [ac.id for ac in spec.criteria if iid in ac.covers]
        by += [f"deferred {d.id}" for d in (spec.scope.deferred if spec.scope else ())
               if iid in d.covers]
        out.append({"id": iid, "label": i.get("label", ""), "covered_by": by})
    return out


def page_lines(store: Any, spec: Spec) -> str:
    """`page_mapping` as preview lines ("" when there is no page)."""
    rows = page_mapping(store, spec)
    if not rows:
        return ""
    return "\n".join(["change-page items (each with what covers it):"] + [
        f"  {r['id']} {r['label']!r} -> {', '.join(r['covered_by']) or 'NOTHING'}" for r in rows])


def _repo_root(store: Any) -> str:
    """The repo behind a StateStore (`tdd_state.root_of_state_dir`), or "" when it is not a mokata
    state dir — in which case no package manifest is read and no framework-gated domain fires."""
    from ..tdd_state import root_of_state_dir
    root = getattr(store, "root", "")
    if not (isinstance(root, str) and root):
        return ""
    # L9 — `mokata spec emit` from inside the repo (the default `--path .`) hands over a RELATIVE
    # state dir (`./.mokata/temp_local/state`), which `root_of_state_dir` (rightly) will not guess
    # a repo for. The opt-in committed spec was announced and never written. Resolving against the
    # cwd HERE, where "." is known to mean the repo being emitted into, closes it.
    return root_of_state_dir(os.path.abspath(root)) or ""


def _approved(store: Any) -> Any:
    """The run's approved approach Handoff, or None — never raises (anchors are advisory)."""
    try:
        from ..brainstorm import load_approved_approach
        return load_approved_approach(store)
    except Exception:  # noqa: BLE001
        swallowed()
        return None


def _corpus_after(current: Any, spec: Spec, run_id: str = "") -> List[Dict[str, Any]]:
    """The corpus with `spec` recorded — replacing a same-titled entry, else appended, capped at
    `MAX_CORPUS` (oldest first out). Degrade-clean: an absent/corrupt corpus starts fresh rather
    than raising into a commit closure."""
    entries: List[Dict[str, Any]] = []
    if isinstance(current, list):
        entries = [e for e in current if isinstance(e, dict)]
    kept = [e for e in entries if e.get("title") != spec.title]
    entry = spec.to_dict()
    if run_id:
        entry["run_id"] = run_id        # the change form names `<run_id>/<ac_id>`; never sealed
    kept.append(entry)
    return kept[-MAX_CORPUS:]


def _corpus_with(store: Any, spec: Spec, run_id: str) -> Callable[[Any], List[Dict[str, Any]]]:
    """The one committer's corpus update: `spec` recorded under its run (the change form names
    `<run_id>/<ac_id>`)."""
    run = _reemit_run(store, run_id) or ""
    return lambda cur: _corpus_after(cur, spec, run)


def mark_emitted(store: Any, run_id: str, ledger: Any = None) -> None:
    """Checkpoint the two gates an emit just earned — `completeness_gate` and `emit`.

    `run_pipeline` already did this for its own phases (SS.S1's double-wire); the emit SURFACES did
    not, because before SI-DEV nothing read it back. SI-DEV does: `spec amend` regresses the run by
    dropping exactly these two from the passed set, and "resume from the last PASSED gate" (P17) is
    only meaningful if they were ever marked. Degrade-clean — a checkpoint failure never fails the
    emit; the spec is already committed and safe.

    D5 — but it is no longer SILENT. A lost checkpoint is a lost RESUME: the two gates this emit
    just earned are not on record, so an interrupted run restarts from a phase it already passed and
    the human re-approves a spec they already approved. `phases.py:_mark_gate_passed` handles the
    IDENTICAL failure through `session_flow.note_persist_failure` — the same channel, the same
    once-per-moment key shape, is used here rather than a second vocabulary for one failure."""
    try:
        from ..govern.resume import PipelineCheckpoint
        cp = PipelineCheckpoint(store, run_id, ledger=ledger)
        for phase in ("completeness_gate", "emit"):
            cp.mark_passed(phase)
    except Exception as exc:
        # BROAD ON PURPOSE (and matching `phases.py:_mark_gate_passed` exactly): the checkpoint
        # write goes through a caller-supplied store, whose failure modes are not knowable here.
        # The emit itself already succeeded and MUST NOT be failed by its own bookkeeping — but the
        # human is told the checkpoint is gone, so a lost resume is a fact, not a surprise.
        # ⚠ BROAD IS NOT THE SAME AS BLIND. Catching everything is right; DISCARDING it was not —
        # `exc` is what tells the reader whether to look at their disk or at mokata (OSS #67).
        swallowed()
        from ..session_flow import note_persist_failure
        note_persist_failure("gate:emit", error=exc)


def spec_version(store: Any) -> int:
    """The persisted spec's version (1 when it carries none — every spec written before SI-DEV)."""
    try:
        data = store.read(SPEC_STATE_KEY)
    except (OSError, AttributeError):
        return 0
    if not isinstance(data, dict):
        return 0
    try:
        return int(data.get("version", 1) or 1)
    except (TypeError, ValueError):
        return 1


# ======================================================================================
# SPEC-REEMIT-CLOBBER — a second emit onto a run that already has a spec
# ======================================================================================

# The gate identity a refused re-emit reports (sibling of "completeness" / "graph-required" /
# "prior-art"). It is a REFUSAL, not a proposal: there is nothing here a human could approve,
# because the answer is a different tool.
REEMIT_GATE = "re-emit"


@dataclass(frozen=True)
class ReemitVerdict:
    """What a NEW emit onto this run must do about the spec already on it (doc 85 §3: a `*Verdict`
    is a gate answer). Two separable questions, deliberately answered together here so no surface
    can get one right and the other wrong:

      THE MECHANICS — `version` + `archive`: where the new spec lands and where the old one is
      kept. Always non-destructive, for every `kind`, INCLUDING `amend-required`. If a surface ever
      commits despite the refusal, the committer still preserves history; the refusal decides
      whether the write happens, never whether the prior spec survives it.

      THE CONSENT — `kind`. See `reemit_verdict` for where the line is drawn and why."""

    kind: str                       # "first" | "replace" | "amend-required"
    from_version: int = 0           # the version on record now (0 == none)
    version: int = 1                # the version this emit would land as
    archive: str = ""               # where `from_version` is kept ("" on a first emit)
    red: tuple = ()                 # tests already recorded RED for this run — the (b) evidence
    amend_open: bool = False        # an amendment already in flight — also (b)
    reason: str = ""                # why amend is required (empty unless refused)
    deferred_items: tuple = ()      # 0.0.31 S2 — change-page items this emit would newly defer

    @property
    def refused(self) -> bool:
        return self.kind == "amend-required"

    @property
    def replaces(self) -> bool:
        return self.kind == "replace"


def _reemit_run(store: Any, run_id: str) -> str:
    """The run identity the archive key is built from.

    NOT a resolution path (doc 85 — there is exactly one, `run_resolver.resolve_run`, and
    both MCP callers reach it through `consent._evidence_store`). Every caller that HAS a resolved
    run passes it. The fallback covers only the callers that structurally have none — the engine
    pipeline's `phases.py:_emit`, and the CLI's standalone-repo branch where `_run_scoped_store`
    returns `(surface.state, None, None)` — and in BOTH of those the store is scoped to this
    process's own session, so `current_run_id()` is not a guess about which pipeline this is: it is
    the same identity the store in hand is already addressed by. Archiving under any other name
    would file the history somewhere its own spec is not.

    DELIBERATELY UNGUARDED (D5). The obvious `try/except Exception -> ""` here is worse than no
    handler: `session.current_session_id` is a total in-process accessor (an env read, a uuid4 and a
    lock — it does not touch disk and does not raise), so the handler could only ever catch a fault
    that means mokata is already broken — and its "" fallback is precisely the state that DISABLES
    the archive and lets the clobber this stage exists to fix happen again, silently. A fault loud
    enough to fail the emit is the honest outcome; a spec quietly destroyed is not."""
    if not run_id:
        from ..session import current_run_id
        return current_run_id()
    return run_id


def _new_page_deferrals(previous: Dict[str, Any], spec: Optional[Spec]) -> tuple:
    """0.0.31 S2 — the change-page item ids `spec` defers that the spec on record did not. Deferring
    an approved item after emit is a scope change: it goes through `spec_amend`, never a re-emit."""
    if spec is None or spec.scope is None:
        return ()
    now = {c for d in spec.scope.deferred for c in d.covers}
    if not now:
        return ()
    try:
        before = Spec.from_dict(previous).scope
    except (KeyError, TypeError, ValueError):
        before = None
    had = {c for d in (before.deferred if before is not None else ()) for c in d.covers}
    return tuple(sorted(now - had))


def reemit_verdict(store: Any, run_id: str = "", spec: Optional[Spec] = None) -> ReemitVerdict:
    """May this emit REPLACE the spec already on the run — and if so, as which version?

    WHY THIS IS A GATE AND NOT A CONVENIENCE
    ----------------------------------------
    `spec_amend` exists to make a scope change EXPENSIVE in the right way: it regresses the run
    (development writes blocked while it stands), re-runs completeness over old AND new criteria,
    re-computes the blast radius when scope WIDENS, surfaces the change through
    `DeviationGate(SCOPE)`, ledgers the diff, and makes every NEW criterion owe a RED. `spec_emit`
    is a different tool with a different trust dial on purpose (`amend.AMEND_TOOL`: "a team may
    well want to let a tool emit the FIRST spec and still hold a scope CHANGE to a stricter dial").
    If a second emit could simply replace the spec, an agent blocked by the scope hook could re-emit
    with a wider `authorized` list and land the identical change under the weaker dial with none of
    those rungs. That is not a hypothetical shape — it is the shortest path around the gate.

    WHERE THE LINE IS: WORK IN FLIGHT
    ---------------------------------
    Refusing EVERY re-emit would be wrong too. Jas's case is real — "the same brainstorm might have
    multiple specs as we review and refine code" — and routing a pre-implementation refinement
    through amend would open a REGRESSION on a run that never entered develop, blocking writes that
    were never happening and demanding a RED for criteria nothing has been built against. Consent
    theatre, and P16 fatigue.

    So the line is drawn where amend's rungs start to MEAN something — where there is work in
    flight for them to protect:

      (a) REPLACE, PREVIEWED — no test has ever been recorded RED for this run and no amendment is
          open. The spec is not yet enforcing anything against code, so replacing it costs only
          history, and the archive keeps that. Still one human-gated commit, but the proposal NAMES
          what it replaces (version, title, AC delta, scope delta) so the human approves a
          REPLACEMENT knowingly rather than approving "an emit" (P2 — consent is only consent if
          you can see what you are consenting to).
      (b) REFUSE, and route to `spec_amend` — this run has produced a RED, or an amendment is
          already open. A red test IS work in flight against vN: the spec's boundary is live, the
          TDD gate is holding an obligation against it, and changing it now is exactly the act
          amend's ladder is built for. `red` is SI.2's own high-water mark (the same set
          `amend.red_owed_for` reasons about), so the two tools agree on what "in flight" means
          rather than each inventing a definition.

    The refusal is a RE-ROUTE, not a wedge: `spec_amend` accepts the identical payload plus a
    `reason`, and `test_spec_reemit` pins that it lands where the re-emit refused.

    Run-scoped by construction. `store` is the resolved evidence store (STATE-SCOPE) and `run_id`
    the run it is scoped to, so the spec being superseded, the RED being read and the archive being
    written are all the PIPELINE's — not the writing process's. Read through a process's own scope
    this gate would go SILENT cross-session, which is the one outcome worse than blocking.

    Degrade-clean on every read: an unreadable store answers "first" (there is no spec to protect),
    which is exactly today's behaviour and cannot destroy anything."""
    from ..spec_scope import amend_from_state, amend_key, archive_key

    # 0.0.30 C (ST-8, §7h) — a spec we cannot READ is still a spec we must not DESTROY, so the read
    # is the THREE-state one: an unreadable `emitted_spec` is a REFUSAL, never "first". (The old
    # collapsing read answered "first" and the committer then replaced the spec it could not read.)
    from ..state import UNREADABLE, _door_read
    from ..errors import StateUnreadable
    strict = getattr(store, "read_strict", None)
    if strict is not None:
        got = strict(SPEC_STATE_KEY)
        if got.state == UNREADABLE:
            return ReemitVerdict("amend-required", reason=StateUnreadable(
                got.path, SPEC_STATE_KEY, _door_read(got.path).reason or "parse").line())
        previous = got.value
    else:                       # a store with no strict read (a test double): its plain read
        previous = store.read(SPEC_STATE_KEY)
    if not isinstance(previous, dict) or not previous:
        return ReemitVerdict("first")

    # A spec IS on record. `spec_version` reads 1 for every spec written before SI-DEV (and for one
    # that is present but unparseable) — which is the right answer for both: unversioned means v1,
    # and a spec we cannot READ is still a spec we must not DESTROY.
    frm = spec_version(store) or 1
    run = _reemit_run(store, run_id)
    plan = {"from_version": frm, "version": frm + 1,
            "archive": archive_key(run, frm) if run else ""}

    red: tuple = ()
    amend_open = False
    if run:
        try:
            from ..tdd_state import load as load_tdd
            red_set, _green = load_tdd(store, run)
            red = tuple(sorted(red_set))
            amend_open = amend_from_state(store.read(amend_key(run))).is_open
        except (OSError, AttributeError, TypeError, ValueError):
            # The consent EVIDENCE could not be read. Fail to (a): the mechanics above already keep
            # the prior spec, and refusing on an unreadable side-channel would wedge a legitimate
            # pre-implementation refinement behind a fault it cannot see or fix. Nothing is lost
            # either way — this decides which TOOL, not whether history survives.
            red, amend_open = (), False

    if amend_open:
        return ReemitVerdict(
            "amend-required", red=red, amend_open=True, reason=(
                f"an amendment of this spec is already OPEN (v{frm} -> v{frm + 1}) and the run is "
                f"REGRESSED — development writes are blocked while it stands. A re-emit now would "
                f"land the very change that amendment is being judged for, around the judgement, "
                f"and leave the regression pointing at a spec that is no longer there. Finish the "
                f"amendment (`mokata approve <id>`) or abandon it (`mokata spec amend --abort`), "
                f"then emit. Nothing was written; v{frm} is untouched."), **plan)

    if red:
        return ReemitVerdict(
            "amend-required", red=red, reason=(
                f"a spec is already on record for this run (v{frm}) and this run has WORK IN "
                f"FLIGHT against it — {', '.join(red)} {'has' if len(red) == 1 else 'have'} been "
                f"recorded RED. Replacing the spec now is a scope change against a boundary that "
                f"is already being enforced, which is what `spec_amend` is for: it regresses the "
                f"run, re-computes the blast radius if scope widens, ledgers the diff, and makes "
                f"each new criterion OWE a failing test. A re-emit would land the same change with "
                f"none of that. Send this spec to `spec_amend` with a `reason` instead. Nothing "
                f"was written; v{frm} is untouched."), **plan)

    newly = _new_page_deferrals(previous, spec)
    if newly:
        return ReemitVerdict(
            "amend-required", deferred_items=newly, reason=(
                f"this emit DEFERS approved change-page item(s) {', '.join(newly)} that the spec "
                f"on record (v{frm}) did not — dropping an approved item after emit goes through "
                f"`spec_amend` (its reason ledgered with the diff), never a re-emit. Send this "
                f"spec to `spec_amend` with a `reason`. Nothing was written; v{frm} is "
                f"untouched."), **plan)

    return ReemitVerdict("replace", **plan)


def replacement_preview(store: Any, spec: Spec, verdict: ReemitVerdict) -> str:
    """What this re-emit REPLACES, in the words a human needs to approve it knowingly.

    Reuses `amend.diff_specs` rather than re-deriving a second notion of "what changed", so the
    delta a human reads before a REPLACE is the same vocabulary they read before an AMEND. Imported
    inside the function because `amend` imports this module at module scope.

    Empty string when there is nothing being replaced (a first emit) — callers splice it in, so a
    first emit's preview is byte-identical to before this stage."""
    if not verdict.replaces:
        return ""
    from .spec_gate import load_emitted_spec
    previous = load_emitted_spec(store)
    head = (f"REPLACES v{verdict.from_version} -> v{verdict.version} "
            f"(this run already has a spec; the old one is NOT edited, it is superseded)")
    if previous is None:
        # A spec is present but unreadable (D5's malformed case). Say so — do not pretend to diff
        # it, and do not pretend there is nothing there.
        return (f"{head}\n  v{verdict.from_version} is present but UNREADABLE — it is archived "
                f"as-is at {verdict.archive} and cannot be diffed here.")
    from .amend import diff_specs
    lines = [head,
             f"  v{verdict.from_version}: '{previous.title}' ({len(previous.criteria)} AC)",
             f"  v{verdict.version}: '{spec.title}' ({len(spec.criteria)} AC)"]
    if previous.title != spec.title:
        lines.append(f"  TITLE CHANGES: '{previous.title}' -> '{spec.title}'")
    lines.append(diff_specs(previous, spec).render())
    lines.append(f"  v{verdict.from_version} is archived at {verdict.archive} — nothing is lost.")
    return "\n".join(lines)


def note_supersede(ledger: Any, run_id: str, verdict: ReemitVerdict, title: str) -> None:
    """Record the supersede on the audit ledger — the ONE wording both emit surfaces share.

    This is how a superseded spec stays REACHABLE. No archive-read tool ships in this stage (the
    registry stays at 58 tools), so `mokata audit` is what points at the key: what was replaced,
    by what, and where the old version lives. `spec_amend` already does exactly this with its own
    `superseded=` field; a re-emit that quietly replaced a spec with no such entry would be the one
    version transition in the system with no trail. Degrade-clean — a ledger fault never fails a
    commit that has already landed."""
    if ledger is None or not verdict.replaces:
        return
    try:
        ledger.record("spec_reemit", run=run_id, title=title,
                      from_version=verdict.from_version, to_version=verdict.version,
                      superseded=verdict.archive)
    except Exception as exc:         # noqa: BLE001 — the spec is committed; bookkeeping cannot undo it
        swallowed()
        from ..session_flow import note_persist_failure
        note_persist_failure("ledger:spec_reemit", error=exc)


def _derive_at_commit(store: Any, spec: Spec) -> None:
    """What the one committer derives into the spec from the approved brainstorm, in place: the
    deferred scope, the per-AC anchors and the domains-in-play (split out of `spec_commit`)."""
    # AP-SD ONE-truth — the deferred scope derives from the approved approach's decisions[] at emit,
    # so it is never hand-written twice. Every emit surface (CLI/pipeline/MCP) lands here, so one
    # wiring binds them all. A no-op (byte-identical) when the approach records no deferrals.
    from ..brainstorm import load_decisions
    spec.scope = derive_scope(spec.scope, load_decisions(store))
    # SPEC-ANCHOR S1 (0.0.23 D4) — per-AC anchors captured AT EMIT, in the one committer, from the
    # brainstorm artifacts already on record (zero new exploration). After the scope, whose
    # `authorized` globs are the coarse fallback. Idempotent; byte-identical when nothing derives.
    from .spec_anchor import derive_anchors
    approved = _approved(store)
    derive_anchors(spec, approved)
    # 0.0.25 Lane D (DK-CLUSTER-INERT, wired) — the domains-in-play, classified from the approved
    # approach's frozen blast radius + each touched file's declared framework, UNIONED into the
    # spec's own. In the one committer, so every emit surface (CLI / MCP / pipeline) binds it, and
    # the routing develop + review load from is a recorded fact of the approved spec.
    from ..domains import derive_spec_domains
    derive_spec_domains(spec, approved, root=_repo_root(store))


def spec_commit(store: Any, spec: Spec, *, tree: str, version: int = 0,
                archive_key: str = "", run_id: str = "", tests: Any = None,
                map_tests: Any = None) -> int:
    """THE durable spec write. Returns the corpus size after it.

    `tree` is the working tree the caller runs in (a surface's `root`): the opt-in committed spec
    lands in IT — a linked worktree's own `.mokata/specs/` — never in the main checkout the shared
    run state lives in (0.0.27 SEC-HARDEN). Required: a committer that guesses the tree is how the
    spec was written onto another branch.

    Two keys, one commit: this run's `emitted_spec` (session-scoped — the key the SI.1 hook reads)
    and the shared `spec_corpus` (cross-run — the corpus `spec-check` reads). Called ONLY from
    inside a WriteGate `commit=` closure; it does not gate itself (that would double-gate the
    engine pipeline, which brings its own gate).

    SI-DEV: `archive_key` supersedes the CURRENT spec before the new one lands — vN is copied to
    `spec_archive__<run>__v<N>` and left there forever. A superseded spec is never deleted: the
    ledger records that scope changed, and the archive is what that record points AT. `version` is
    written alongside the spec (not into `Spec` itself), so a scope-less spec's own bytes are
    untouched and `Spec.from_dict` simply ignores it.

    SPEC-REEMIT-CLOBBER — those two are now DERIVED (`reemit_verdict(store, run_id)`) when the
    caller passes NEITHER. That inversion is the fix: `archive_key=""` used to mean "overwrite and
    lose it", which is not a thing any caller ever wants, and the one caller that DID want history
    (`finish_amend`) had to remember to ask. Now the safe behaviour is what you get by saying
    nothing, and a caller can still pin both explicitly — which `finish_amend` does, so amend's
    ladder is byte-for-byte unchanged and keeps owning its own version arithmetic.

    `version=0` is that "say nothing" sentinel. It replaced a `1` default that did not merely fail
    to bump — it REWOUND, writing "v1" over a v3 spec and poisoning the next amendment's archive
    key."""
    require_stated(spec)                # R2 + G1 — the floors: no plan or no non-goals, no commit
    if not version and not archive_key:
        plan = reemit_verdict(store, run_id, spec)
        if plan.deferred_items:         # 0.0.31 S2 — the floor: a new page-item deferral is amend's
            raise ValueError(plan.reason)
        version, archive_key = plan.version, plan.archive
    version = version or 1
    carried = _page_union(store, spec)              # 0.0.31 S2 — the approved set, never shrunk
    if carried:
        spec.page_items = carried

    _derive_at_commit(store, spec)

    # R2 (0.0.26) — SEAL the plan: the SHA-256 of exactly the bytes being written, inside the
    # human-gated commit, so the hash IS the approval every later stage attests.
    from ..plan_tasks import seal
    data = dict(spec.to_dict())
    data["version"] = version
    data = seal(data)

    # 0.0.30 C (ST-8) — ONE door per key. The superseded spec is captured and ARCHIVED under the
    # `emitted_spec` lock, before the replace (lock order: state → archive, always); an unreadable
    # spec is refused by its policy, so no archive is written and nothing is replaced.
    def _supersede(previous: Any) -> Dict[str, Any]:
        if archive_key and isinstance(previous, dict):
            store.write(archive_key, previous)          # vN superseded — NEVER deleted
        return data
    store.update(SPEC_STATE_KEY, _supersede, default=None)
    corpus = store.update(SPEC_CORPUS_KEY, _corpus_with(store, spec, run_id), default=None)
    # L7b (0.0.26, D1) — OPT-IN committed spec. With `settings.specs.commit: true` the approved spec
    # (the exact sealed dict above) is also written to the TRACKED `.mokata/specs/<run>.json`, here
    # inside the same human-gated commit, so emit, MCP emit and amend all keep it current. Off (the
    # default) writes nothing outside temp_local/.
    root = _repo_root(store)
    if root:
        from ..committed_specs import commit_enabled, tree_root, write_committed
        root = tree_root(tree, root)
        if commit_enabled(root):
            # L9 r3 — the spec's OWN AC -> test map rides the same gated commit, so CI can grade
            # this spec's criteria by the tests it declared and not by an id every spec shares.
            declared = map_tests if map_tests is not None else tests
            committed = dict(data)
            if declared is not None:
                committed["tests"] = [{"name": t.name, "ac_ids": list(t.ac_ids)}
                                      for t in declared]
            write_committed(root, _reemit_run(store, run_id), committed)
    if tests is not None and run_id:
        # R1 (0.0.26) — the AC→test map the completeness gate checked becomes the run's PLANNED map
        # once the spec has LANDED (never on a refused emit), so the Stop evidence gate reads it
        # from the record instead of walking the repo.
        from ..test_runs import seed_ac_map
        seed_ac_map(_repo_root(store), run_id, tests)
    return len(corpus)


def _page_union(store: Any, spec: Spec) -> List[Dict[str, Any]]:
    from .spec_gate import load_emitted_spec
    try:
        previous = load_emitted_spec(store)
    except (OSError, TypeError, ValueError):
        previous = None
    page = getattr(_approved(store), "page", None) or {}
    merged: List[Dict[str, Any]] = []
    have: set = set()
    sources = [page.get("items"), getattr(spec, "page_items", None),
               getattr(previous, "page_items", None)]
    for i in [i for s in sources if isinstance(s, list) for i in s]:
        if isinstance(i, dict) and i.get("id") not in have:
            merged.append(i)
            have.add(i.get("id"))
    return merged


def spec_for_emit(payload: Dict[str, Any], root: str = "") -> "tuple[Spec, List[TestRef]]":
    """`spec_from_payload` + `require_plan`: what every EMIT surface (CLI emit/amend, MCP
    spec_emit/spec_amend) parses with, so a spec without a task plan is refused before any gate
    runs or any human is asked. Raises ValueError."""
    spec, tests = spec_from_payload(payload)
    require_plan(spec)
    from .spec_living import refuse_unresolved
    refuse_unresolved(spec, root)       # a modified/removed criterion names one on record
    # L9 r4 — a repo that commits its specs records each spec's tests as FULL `file::test` names:
    # a bare name is resolved to its one file (or the emit is refused, naming the candidates), and
    # every path is normalised, so CI compares the same spelling the emit recorded.
    if root:
        from ..committed_specs import canonical_test_refs, commit_enabled
        if commit_enabled(root):
            tests = canonical_test_refs(root, tests)
    return spec, tests


# R2 — the gate identity of a plan-less emit refusal, and its one sentence.
PLAN_GATE = "task-plan"
PLAN_REQUIRED = ("a spec needs a task plan: tasks: [{id, title, ac_ids: [...], scope: [globs]}] — "
                 "every acceptance criterion in >= 1 task; develop works task by task inside "
                 "each task's scope")


def require_plan(spec: Spec) -> None:
    """R2 — a spec without a task plan is not the 0.0.26 shape and is never committed. Checked by
    every emit surface up front (`spec_for_emit`), before the human gate (`commit_spec`), and in
    the committer itself (`spec_commit`) as the floor. Raises ValueError."""
    if not spec.tasks:
        raise ValueError(PLAN_REQUIRED)


# 0.0.32 G1 (`SPEC-NON-GOALS-KEY`, D37) — a spec states what it will NOT do, or it is not emitted.
NON_GOALS_REQUIRED = ("a spec states its non-goals: non_goals: [\"what this change will not do\", "
                      "...] — send [] to state there are none; an unstated non-goal is a deferral "
                      "nothing can enforce (put the enforceable ones in scope.deferred too)")


def require_non_goals(spec: Spec) -> None:
    """G1 — a spec with no `non_goals` (absent; `[]` is a stated "none") is never committed. Checked
    by every emit surface up front (`emit_door`) and in the committer (`spec_commit`, through
    `require_stated`) as the floor, so a `Spec` built in code cannot skip it. Raises ValueError."""
    if spec.non_goals is None:
        raise ValueError(NON_GOALS_REQUIRED)


def require_stated(spec: Spec) -> None:
    """The committer's floors, in order: the plan (R2), then the non-goals (G1)."""
    require_plan(spec)
    require_non_goals(spec)             # G1 — the floor


def emit_door(payload: Dict[str, Any], root: str = "") -> "tuple[Spec, List[TestRef]]":
    """THE emit surfaces' door (0.0.32 G1): the parse and its checks (`spec_for_emit`), then the
    emit's policy that a spec states its non-goals, before any gate runs or any human is asked.
    Every surface that turns a payload into a spec to propose calls THIS, never the parse alone.
    Raises ValueError."""
    spec, tests = spec_for_emit(payload, root)
    require_non_goals(spec)             # G1 — the policy, before any gate runs or human is asked
    return spec, tests


def note_plan_approved(ledger: Any, run_id: str, store: Any) -> None:
    """R2 — the SHA-tied ledger marker: which plan hash the human approved for this run. Read from
    the spec as written (the committer sealed it). Degrade-clean: the spec is already committed.

    0.0.31 X1 (D32, D36 b): a small spec adds its route, branch, base, files, criteria and the
    branch's small streak; a standard spec restarts its branch's streak (`small_route.note_standard`)."""
    root = _repo_root(store)
    try:
        data = store.read(SPEC_STATE_KEY)
    except (OSError, ValueError, MokataError):  # the spec is committed; bookkeeping reads what it can
        data = None
    from .. import small_route
    sealed = data.get(small_route.ROUTE_KEY) if isinstance(data, dict) else None
    small = isinstance(sealed, dict) and sealed.get("name") == small_route.SMALL
    if root and isinstance(data, dict) and not small:   # an unread spec resets nothing
        small_route.note_standard(root, run_id)
    if ledger is None:
        return
    try:
        route = small_route.ledger_fields(data, root) if root else {}   # reads every sealed spec
        from ..plan_tasks import PLAN_HASH_KEY
        ledger.record("plan_approved", run=run_id,
                      plan_hash=(data or {}).get(PLAN_HASH_KEY, ""),
                      version=(data or {}).get("version", 1),
                      tasks=len((data or {}).get("tasks") or []), **route)
    except Exception as exc:         # noqa: BLE001 — bookkeeping never undoes a committed spec
        swallowed()
        from ..session_flow import note_persist_failure
        note_persist_failure("ledger:plan_approved", error=exc)


def commit_spec(store: Any, spec: Spec, *, gate: WriteGate,
                assume_yes: bool = False,
                confirm: Optional[Callable[[str], bool]] = None,
                policy: Any = None,
                human_approved: bool = False,
                surface: str = CLI_SURFACE,
                run_id: str = "", tests: Any = None, tree: str) -> "tuple[bool, str, int]":
    """Run `spec_commit` through the human WriteGate. `(committed, reason, corpus_size)`.

    The caller owns the gate (so the engine pipeline keeps its own, and the MCP path can hand in
    one carrying a verified SI.3 approval). This function owns only the fact that a spec emit is a
    durable, previewable, ledgered write.

    `run_id` is the run the supersede is keyed to (SPEC-REEMIT-CLOBBER). A caller that has one
    passes it; `phases.py:_emit` has none and falls back to its own session, which is the identity
    the store it hands in is already scoped to (see `_reemit_run`)."""
    require_plan(spec)
    box: Dict[str, int] = {}
    out = gate.submit(
        WriteRequest(EMIT_KIND, EMIT_TARGET, content=preview_content(store, spec, tests),
                     tool=EMIT_TOOL, surface=surface),
        commit=lambda: box.update(size=spec_commit(store, spec, tree=tree, run_id=run_id,
                                                   tests=tests)),
        assume_yes=assume_yes, confirm=confirm, human_approved=human_approved)
    return bool(out.committed), out.reason, box.get("size", 0)


# ======================================================================================
# the use-case — the REAL gates, re-invoked
# ======================================================================================

def structural_backend_available(surface: Any) -> bool:
    """SPEC-ANCHOR S3 — can this repo answer structurally (an adopted graph, or the embedded AST
    floor)? Only then is an anchorless AC worth a warning. Never raises; unknown reads as False (no
    warning — the quiet direction for an advisory)."""
    try:
        from ..knowledge import KnowledgeLayer
        from ..knowledge.ast_backend import AstBackend
        layer = KnowledgeLayer.from_surface(surface)
        return bool(layer.uses_graph or isinstance(layer.primary, AstBackend))
    except Exception:  # noqa: BLE001
        swallowed()
        return False


def _new_warnings(gr: Any) -> tuple:
    """The gate advisories a surface SHOWS on emit: SPEC-ANCHOR's S3 lines. The AP-SD
    `WARN_NO_DECISIONS` keeps the disposition it shipped with (carried on the GateResult, not printed
    by an emit surface — `test_spec_standalone` pins the attached CLI output byte for byte), and the
    spec-quality advisories ride `EmitOutcome.quality` and the audit ledger, not the success text."""
    from .completeness import WARN_NO_DECISIONS
    return tuple(w for w in gr.warnings if w != WARN_NO_DECISIONS)


def run_quality_gate(surface: Any, spec: Spec, tests: List[TestRef], *, store: Any,
                     run_id: str = "", handoff: Any = None, ledger: Any = None) -> Any:
    """SQ.S1 — one cycle of the spec-quality loop with the repo's own inputs: the saved spec corpus
    and recorded decisions (rules), the approved approach (coherence + failure-mode), the repo root
    (anchor resolve). Shared by `emit_spec` and the MCP `spec_emit`, so both run ONE battery."""
    from .spec_awareness import load_decisions
    from .spec_living import corpus as living_corpus
    from .spec_quality import quality_gate
    try:
        corpus = living_corpus(store)
    except Exception:  # noqa: BLE001 — the rules member then says it could not run
        swallowed()
        corpus = []
    decisions: list = []
    try:
        from ..memory import MemoryStore
        decisions = load_decisions(  # read by key: no model loaded or fetched (0.0.29 C1 M2)
            MemoryStore.from_surface(surface, knowledge=False, load_model=False))
    except Exception:  # noqa: BLE001
        swallowed()
        decisions = []
    return quality_gate(spec, tests, store=store, run_id=run_id, handoff=handoff, corpus=corpus,
                        decisions=decisions, root=getattr(surface, "root", "") or "",
                        ledger=ledger)


def emit_spec(surface: Any, spec: Spec, tests: List[TestRef], *,
              handoff: Any = None, ledger: Any = None, store: Any = None,
              run_id: str = "", assume_yes: bool = False,
              confirm: Optional[Callable[[str], bool]] = None) -> EmitOutcome:
    """Emit `spec` — the whole path, as one call, for the CLI and any other in-process caller.

    The completeness gate runs FIRST and is the SAME `run_completeness_gate` the engine pipeline
    runs: an acceptance criterion with no test refuses the emit and writes NOTHING. Only a passing
    gate reaches the human WriteGate. (The MCP tool does not call this — it needs to interleave the
    SI.3 propose/redeem round-trip between the two gates — but it calls the same two pieces, in the
    same order, through `spec_commit`. `test_si_dev_0_*` pins both paths.)

    `store` overrides `surface.state` for callers that must write onto a run OTHER than their own
    process's session — which is every CLI caller: `mokata spec emit` runs in the human's shell, not
    the agent's session, so it resolves the run being gated and hands the matching store in (see
    `cli_commands/spec.py:_run_scoped_store`). Defaulting to `surface.state` keeps every in-session
    caller unchanged."""
    store = surface.state if store is None else store
    # R2 (0.0.26) — no task plan, no emit: refused before any gate runs or any human is asked.
    if not spec.tasks:
        return EmitOutcome(False, PLAN_REQUIRED, gate=PLAN_GATE, ac_count=len(spec.criteria))
    # SPEC-ANCHOR — derive the anchors BEFORE the gate, so its S3 advisories judge the anchors that
    # will actually land (the committer derives again; derivation is idempotent).
    from .spec_anchor import derive_anchors
    from ..domains import derive_spec_domains
    approved = handoff if handoff is not None else _approved(store)
    derive_anchors(spec, approved)
    # 0.0.25 Lane D — the routed domains, BEFORE the gate too, so its UI-criterion advisory judges
    # the domains that will land (the committer derives again; derivation is idempotent).
    derive_spec_domains(spec, approved, root=_repo_root(store))
    gr = run_completeness_gate(spec, tests, handoff=handoff, store=store,
                               root=getattr(surface, "root", "") or "",
                               graph_available=structural_backend_available(surface),
                               ledger=ledger)
    if run_id and gr.evidence is not None:
        # 0.0.23 D8 — the gate outcome's typed evidence, kept under .mokata/temp_local/evidence/
        # <run_id>/ (observability: append-only, ungated, never raises — None on failure).
        from ..govern.evidence import evidence_root_for_state, record_evidence
        record_evidence(evidence_root_for_state(store), run_id, gr.evidence)
    # SPEC-STANDALONE-SILENT — carried on EVERY outcome from here down, so the surface decides what
    # to SHOW and never has to re-derive WHETHER. Informational only: it is read off a verdict that
    # is already decided and changes none of the branches below.
    alone = standalone_note(gr)
    if not gr.passed:
        return EmitOutcome(False, gr.reason, gate="completeness",
                           ac_count=len(spec.criteria), unmapped=tuple(gr.unmapped_ids),
                           standalone_note=alone, warnings=_new_warnings(gr), completeness=gr)

    # SPEC-REEMIT-CLOBBER — may this REPLACE the spec already on the run? Refused when there is work
    # in flight (a RED on record, or an amendment open): that is `spec_amend`'s ladder, and a
    # re-emit must not be the way around it. Placed with the other pre-consent gates — a refusal
    # here writes nothing and proposes nothing, because no approval could make it the right tool.
    verdict = reemit_verdict(store, run_id, spec)
    if verdict.refused:
        return EmitOutcome(False, verdict.reason, gate=REEMIT_GATE, ac_count=len(spec.criteria),
                           standalone_note=alone)

    # SQ.S1 + SQ-REGRESS (0.0.23 D5) — RED-GREEN for the spec itself. Only a spec that passes the
    # battery reaches the human; a failing one gets structured findings (a bounded, ledgered loop),
    # and an approach-rooted one force-regresses the run to brainstorm. LAST of the pre-consent gates
    # (a refusal above it writes nothing; this one may count a cycle) — and nothing here is
    # something a human could approve their way past.
    quality = run_quality_gate(surface, spec, tests, store=store, run_id=run_id, handoff=handoff,
                               ledger=ledger)
    if not quality.passed:
        return EmitOutcome(False, quality.reason(), gate=SQ_GATE, ac_count=len(spec.criteria),
                           standalone_note=alone, warnings=_new_warnings(gr), quality=quality)

    committed, reason, size = commit_spec(
        store, spec, gate=WriteGate(ledger=ledger),
        assume_yes=assume_yes, confirm=confirm, run_id=run_id, tests=tests,
        tree=str(getattr(surface, "root", "") or ""))
    if committed and run_id:
        mark_emitted(store, run_id, ledger=ledger)      # the two gates this emit just earned (P17)
    if committed:
        note_supersede(ledger, run_id, verdict, spec.title)
        note_plan_approved(ledger, run_id, store)
    return EmitOutcome(committed, reason, gate="" if committed else "write-gate",
                       ac_count=len(spec.criteria), corpus_size=size,
                       version=verdict.version, superseded=verdict.archive if verdict.replaces
                       else "", standalone_note=alone, warnings=_new_warnings(gr),
                       quality=quality)


# ======================================================================================
# parsing the wire shape (shared by the CLI's --file and the MCP tool's args)
# ======================================================================================

def spec_from_payload(payload: Dict[str, Any]) -> "tuple[Spec, List[TestRef]]":
    """`(spec, tests)` out of the JSON shape both surfaces accept:

        {"title": str, "approach": str?, "domains": [str]?,
         "criteria": [{"id": str, "text": str, "anchors": [CodeAnchor]?,
                       "kind": "behaviour" | "ui"?, "states": {default, loading, empty, error,
                       disabled: str}?}],
         "tests":    [{"name": str, "ac_ids": [str]}],
         "tasks":    [{"id", "title", "ac_ids": [str], "scope": [glob], "files"?: [str],
                       "depends_on"?: [id], "consumes"?, "produces"?, "parallel"?: bool}],
         "clarifications"?: [{"id", "question", "recommended", "answer"?, "category"?}]  (<= 5),
         "assumptions"?:    [{"id", "text", "for"?: clarification id}], "non_goals"?: [str]}

    Raises `ValueError` with an actionable message on a shape the gates could not judge — an
    unparseable spec must fail LOUDLY at the surface, never reach a gate as an empty one (an
    empty spec would be refused by completeness for the wrong reason, and the human would be told
    "no acceptance criteria" when the truth is "your JSON was wrong")."""
    from .spec import AcceptanceCriterion, CodeAnchor, covers_of, non_goals_in

    if not isinstance(payload, dict):
        raise ValueError("a spec must be a JSON object")
    if payload.get("route") not in (None, "", "small", "standard"):
        # 0.0.31 X1 (A2) — the small route's base and branch are DERIVED at emit and copied by amend;
        # a payload that carries them is refused, so no amendment can move the base it is measured from.
        raise ValueError("route takes \"small\" or \"standard\" only; its base and branch come "
                         "from the run's tree")
    if "page_items" in payload:
        # 0.0.31 S2 — the approved change-page set is mokata's (the hand-off), never the model's:
        # a payload that could set it could shrink it. Map items with `covers` instead.
        raise ValueError("`page_items` is not a spec field you send — the approved change-page "
                         "set comes from the brainstorm hand-off; name items with `covers` on a "
                         "criterion or a deferral")
    title = payload.get("title") or ""
    if not isinstance(title, str) or not title.strip():
        raise ValueError("a spec needs a title")

    raw_criteria = payload.get("criteria")
    if not isinstance(raw_criteria, list) or not raw_criteria:
        raise ValueError("a spec needs at least one acceptance criterion "
                         "(criteria: [{id, text}])")
    criteria = []
    for c in raw_criteria:
        if not isinstance(c, dict) or not c.get("id"):
            raise ValueError("each acceptance criterion needs an `id` (and should carry `text`)")
        anchors = c.get("anchors", [])
        if not isinstance(anchors, list):
            raise ValueError(f"criterion {c['id']}: `anchors` must be a list of "
                             f"{{file, symbol?, kind, source, confidence}}")
        # 0.0.25 Lane D — a UI criterion's `kind` + state matrix ride the same strict parse the
        # persisted spec uses, so the wire and the disk reject the same malformed shapes.
        ui = AcceptanceCriterion.from_dict({"id": str(c["id"]), "kind": c.get("kind"),
                                            "states": c.get("states"),
                                            "change": c.get("change"),
                                            "supersedes": c.get("supersedes")})
        criteria.append(AcceptanceCriterion(id=str(c["id"]), text=str(c.get("text", "")),
                                            anchors=[CodeAnchor.from_dict(a) for a in anchors],
                                            kind=ui.kind, states=ui.states,
                                            covers=covers_of(c, f"criterion {c['id']}"),
                                            change=ui.change, supersedes=ui.supersedes))

    tests: List[TestRef] = []
    for t in payload.get("tests") or []:
        if not isinstance(t, dict) or not t.get("name"):
            raise ValueError("each test needs a `name` (and the `ac_ids` it covers)")
        ac_ids = t.get("ac_ids") or []
        if not isinstance(ac_ids, list):
            raise ValueError(f"test {t['name']}: `ac_ids` must be a list of criterion ids")
        tests.append(TestRef(name=str(t["name"]), ac_ids=[str(a) for a in ac_ids]))

    domains = payload.get("domains") or []
    if not isinstance(domains, list):
        raise ValueError("`domains` must be a list of domain ids")
    scope = scope_from_dict(payload.get(SCOPE_KEY))
    # R2 — the task plan (strict) and R3 — the capped clarify record (the cap holds HERE).
    # "every task has >= 1 test" FOLLOWS: each task names >= 1 AC (checked here) and the completeness
    # gate refuses any AC no test maps — so the plan rule needs no second check to drift from it.
    from ..plan_tasks import (ASSUMPTIONS_KEY, CLARIFICATIONS_KEY, TASKS_KEY,
                              clarify_from_payload, tasks_from_payload)
    # The PARSE validates a plan's shape strictly when one is sent; REQUIRING one is the emit's
    # policy (`spec_for_emit` / `require_plan`), so a caller that only parses (a preview, a lint)
    # is not made to invent a plan it is not committing.
    raw_tasks = payload.get(TASKS_KEY)
    tasks = (tasks_from_payload(raw_tasks, [c.id for c in criteria],
                                authorized=scope.authorized if scope is not None else ())
             if raw_tasks is not None else ())
    clarifications, assumptions = clarify_from_payload(payload.get(CLARIFICATIONS_KEY),
                                                       payload.get(ASSUMPTIONS_KEY))
    spec = Spec(
        title=title,
        criteria=criteria,
        approach=payload.get("approach") or None,
        domains=list(domains),
        # SI-DEV — the optional, additive scope section. Absent => the spec declares no scope and
        # the hook will not police it (the honest boundary; every pre-SI-DEV spec is in this case).
        scope=scope,
        tasks=list(tasks),
        clarifications=list(clarifications),
        assumptions=list(assumptions), non_goals=non_goals_in(payload),  # G1: emit_door needs it
    )
    return spec, tests


__all__ = [
    "EMIT_KIND", "EMIT_TARGET", "EMIT_TOOL", "MAX_CORPUS", "REEMIT_GATE",
    "EmitOutcome", "ReemitVerdict", "commit_spec", "note_plan_approved", "require_plan",
    "NON_GOALS_REQUIRED", "emit_door", "require_non_goals", "require_stated",
    "derive_scope", "spec_for_emit", "PLAN_GATE", "PLAN_REQUIRED", "emit_spec", "note_supersede",
    "preview_content", "reemit_verdict", "replacement_preview", "spec_commit",
    "spec_from_payload", "spec_version", "structural_backend_available", "run_quality_gate",
]
