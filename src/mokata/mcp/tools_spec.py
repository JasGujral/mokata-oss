"""SPEC write tools — human-gated (SI.3) spec emit/amend/check: the in-harness half of /mokata:spec.

Domain split out of `mcp/tools_write.py` (PRE-SIMP, release 0.0.15): `spec_emit`, `spec_amend`,
`spec_check`, with the GR.S3 / GR-PA-WIRE emit backstops and the preview/impact helpers they own.
Every tool routes through the one consent boundary in `mcp/consent.py`; registration order + tool
names are preserved by the `tools_write.py` aggregator.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations
from ..swallow import swallowed

from typing import Annotated, Any, Dict, List, Literal, Optional

from .. import approval
from ..awaiting import AMEND_ABORT_CMD, AMEND_REGRESSED_NOTE
from ..govern import AuditLedger, WriteGate
from ..govern.trust import MCP_SURFACE
from ..knowledge import KnowledgeLayer
from ..memory import MemoryStore
from .consent import (_consent, _evidence_store, _gated_write, _policy, _propose,
                      _refused, _require, _trust)
from .registry import _mokata_dir, _surface
from .tool_annotations import Field, NotRequired, TypedDict
from .validation import ValidationError, validate_comma_list
from ..plugin_runtime import localize_commands

_PATH = "Repo root the tool operates on (default: the server's working directory)."
_PROPOSAL = ("Id of a proposal a human approved with `mokata approve <id>`; leave empty on the "
             "first call.")


# ---- the typed shapes of a spec payload: exactly the keys `engine.emit.spec_from_payload`,
# `plan_tasks` and `spec_scope.scope_from_dict` read. NotRequired = the engine defaults it.
class Anchor(TypedDict):
    file: Annotated[str, Field(description="Repo-relative file the criterion changes.")]
    symbol: NotRequired[str]
    kind: NotRequired[Literal["impl", "test-target", "reference"]]
    source: NotRequired[Literal["approach", "blast-radius", "graph", "scope", "spec"]]
    confidence: NotRequired[Literal["high", "medium", "low"]]


class UiStates(TypedDict, total=False):
    default: str
    loading: str
    empty: str
    error: str
    disabled: str


class Criterion(TypedDict):
    id: Annotated[str, Field(description="Criterion id, e.g. AC1.")]
    text: Annotated[str, Field(description="What must be true, testable.")]
    kind: NotRequired[Annotated[Literal["behaviour", "ui"], Field(
        description="`ui` criteria must also give all five `states` (or `n/a - why`).")]]
    states: NotRequired[UiStates]
    anchors: NotRequired[List[Anchor]]
    covers: NotRequired[Annotated[List[str], Field(
        description="Approved change-page item ids (u:/x:/p:/e:) this criterion covers.")]]


class TestRef(TypedDict):
    name: Annotated[str, Field(description="Test name, or `tests/test_x.py::test_x`.")]
    ac_ids: Annotated[List[str], Field(description="Criterion ids this test proves.")]


class Task(TypedDict):
    id: Annotated[str, Field(description="Task id, e.g. T1.")]
    title: str
    ac_ids: Annotated[List[str], Field(description="Criterion ids this task delivers.")]
    scope: Annotated[List[str], Field(
        description="Globs this task may write; inside `scope.authorized` when that is set.")]
    files: NotRequired[List[str]]
    depends_on: NotRequired[List[str]]
    consumes: NotRequired[str]
    produces: NotRequired[str]
    parallel: NotRequired[bool]


class DeferredItem(TypedDict):
    id: str
    item: NotRequired[str]
    paths: NotRequired[List[str]]
    markers: NotRequired[List[str]]
    covers: NotRequired[List[str]]


class Scope(TypedDict):
    authorized: NotRequired[Annotated[List[str], Field(
        description="Globs writes may touch; anything else is blocked until the spec is amended.")]]
    deferred: NotRequired[Annotated[List[DeferredItem], Field(
        description="Work deliberately not being built, with the paths/markers that would be it.")]]


class Clarification(TypedDict):
    id: str
    question: str
    recommended: str
    answer: NotRequired[str]
    category: NotRequired[str]


Assumption = TypedDict("Assumption", {"id": str, "text": str, "for": NotRequired[str]})


def _graph_required_emit_refusal(surface: Any, store: Any, run_id: str,
                                 approach: str) -> Optional[Dict[str, Any]]:
    """GR.S3 MCP parity — refuse `spec_emit` when the persisted brainstorm's CHOSEN approach has a
    DEGRADED blast radius and `graph.required` is on with no ledgered override. Returns a blocked
    result, or None when there is nothing to refuse on (no brainstorm / no degraded chosen impact).
    Best-effort + fail-open on any read fault: this is a parity guard, never a new failure mode.

    STATE-SCOPE — `store`/`run_id` are the RUN-SCOPED pair (`consent._evidence_store`), not
    `surface.state` + `current_run_id()`. Both reads here are run-scoped evidence: the persisted
    brainstorm is a `SESSION_SCOPED_KEYS` member, and the `--allow-degraded` override is keyed by
    run. Read through the process's own scope, this gate went SILENT the moment a second session
    touched the pipeline — it did not mis-fire, it stopped firing, which is strictly worse. Reading
    both through the resolved run makes the verdict the SAME same-session and cross-session; the
    run did not change, only the process did."""
    from ..govern import graph_required as GR
    try:
        if not GR.graph_required_enabled(surface):
            return None
        from ..brainstorm import restore_brainstorm_progress
        session = restore_brainstorm_progress(store)
        if session is None:
            return None
        chosen = getattr(session, "chosen", None)
        name = approach or (chosen.name if chosen is not None else None)
        if not name:
            return None
        imp = (getattr(session, "impacts", {}) or {}).get(name)
        # 🔴 THE TARGETS ARE THE MODEL'S TO STATE; THE EVIDENCE ABOUT THEM IS NOT.
        # `GRAPH-REQUIRED-GATE-TURNS-ON-A-BOOLEAN-THE-MODEL-WROTE` (doc 84): this read
        # `imp.graph_degraded` — a field arriving through `session_save`, an MCP tool — and nothing
        # ever computed it. Measured: omitted → ALLOWED, `False` → ALLOWED. The gate was as strong
        # as the model's willingness to report against itself. It now runs the lens ITSELF; the
        # reported value is kept only to say when the two disagree.
        targets = list(getattr(imp, "targets", []) or []) if imp is not None else []
        if not targets:
            chosen_approach = next((a for a in getattr(session, "approaches", []) or []
                                    if getattr(a, "name", None) == name), None)
            targets = list(getattr(chosen_approach, "targets", []) or [])
        # Fix D (0.0.21 stage 14) — the DETAIL sibling, so the refusal can say WHICH degradation
        # this is. Same derivation, same verdict; it just keeps the reasons the 2-tuple discards.
        basis, degraded, reasons = GR.derive_graph_degraded_detail(surface, targets)
        if not degraded:
            return None
        if GR.read_degraded_override(surface.root, run_id):
            return None
        reported = bool(getattr(imp, "graph_degraded", False)) if imp is not None else False
        notice = GR.fire_upgrade_notice_once(surface.root)
        consumer = ("blast radius (Lens 1)" if basis != GR.UNDERIVABLE else
                    "blast radius (Lens 1) — MOKATA COULD NOT RUN THE LENS AT ALL")
        gate = GR.check_graph_required(
            degraded=True, required=True, overridden=False,
            consumer=consumer, mentions=int(getattr(imp, "caller_count", 0) or 0),
            files=int(getattr(imp, "file_count", 0) or 0),
            targets=list(targets), notice=notice, reasons=reasons)
        if not gate.refused:
            return None
        disagreement = ("" if reported else
                        " ⚠ the persisted brainstorm reported this blast radius as NON-degraded; "
                        "mokata re-ran the lens and it is. The gate uses what it measured.")
        return {"status": "blocked", "committed": False, "gate": "graph-required",
                "basis": basis, "reported_degraded": reported,
                "reason": gate.render() + disagreement,
                "reasons": list(reasons),
                # 🔴 REVIEW FINDING B-F1 (independent review, 0.0.21 stage 14). This `hint` was NOT
                # touched by fix D, and it is the one refusal that actually fires in the shipped
                # product — so the MCP client received "ADOPTING AGAIN WILL NOT FIX THIS" in `reason`
                # and "adopt a code graph" in `hint`, IN THE SAME PAYLOAD. Fix D's whole purpose was
                # to stop telling a user whose graph is adopted and broken to adopt one, and it was
                # defeated on the only live path. It was also unconditional, so an UNDERIVABLE
                # refusal called itself "a degraded lexical estimate" and a `floor-empty` refusal was
                # told to adopt. `GR.hint_for` derives it from the SAME reasons `reason` renders, so
                # the two cannot disagree again (§7f — one rule, one implementation).
                "hint": GR.hint_for(reasons)}
    except Exception:                                     # noqa: BLE001 — a parity guard never crashes emit
        swallowed()
        return None


def _code_anchor_emit_refusal(surface: Any, store: Any) -> Optional[Dict[str, Any]]:
    """H-6 S4 MCP parity — refuse `spec_emit` when the persisted CHOSEN approach's prior-art
    CITATIONS are anchored to code that has moved since those decisions were recorded.

    **CONTRACT CHANGE, stated rather than slipped in:** `spec_emit` gains a failure mode it did not
    previously have. It sits beside `_prior_art_emit_refusal` and reads the same durable
    `approved_approach` Handoff, but asks a different question — that one asks whether the prior-art
    step RAN, this one whether what it found is still true of the code.

    FAIL-OPEN on every read fault AND on absent evidence, unlike its prior-art sibling: an absent
    record here means "no baseline", which is no opinion rather than staleness (H-6 decision #6).
    A backstop never crashes emit, and never refuses on evidence it does not have."""
    try:
        from ..brainstorm import load_approved_approach
        from ..govern.code_anchor_gate import handoff_code_anchor_gate
        handoff = load_approved_approach(store)
        if handoff is None:
            return None
        gate = handoff_code_anchor_gate(handoff, root=surface.root,
                                        layer=_knowledge_layer(surface))
        if not gate.refused:
            return None
        return {"status": "blocked", "committed": False, "gate": "code-anchor-ref",
                "reason": gate.render(),
                "hint": ("the code these decisions are anchored to has changed since they were "
                         "recorded — re-read it, decide whether they still hold, then re-approve "
                         "and emit. Nothing was written and there is nothing to approve.")}
    except Exception:                                     # noqa: BLE001 — a backstop never crashes emit
        swallowed()
        return None


def _knowledge_layer(surface: Any) -> Any:
    """The adopted code graph, or None. Built the SAME way `MemoryStore.from_surface` builds it
    (`store.py:267`), because P4 is an equality: the refusal must see exactly the evidence the
    proposal arm sees, and a gate that silently passed `layer=None` would decline symbol anchors the
    arm fires on."""
    try:
        from ..knowledge.layer import KnowledgeLayer
        return KnowledgeLayer.from_surface(surface)
    except Exception:                                     # noqa: BLE001 — no graph is a valid answer
        swallowed()
        return None


def _prior_art_emit_refusal(store: Any) -> Optional[Dict[str, Any]]:
    """GR-PA-WIRE MCP parity — refuse `spec_emit` when the persisted CHOSEN approach's prior-art
    step did not run. Returns a blocked result, or None when there is nothing to refuse on (no
    approved approach persisted → a standalone spec).

    DELIBERATE seam difference from `_graph_required_emit_refusal` (documented, one shared verdict):
    that reads the resume-state `brainstorm_progress`; THIS reads the DURABLE `approved_approach`
    Handoff (`handoff.prior_art`, stamped at approval). The Handoff is guaranteed present exactly
    when there is an approved approach to gate, whereas `brainstorm_progress` survives to emit only
    because `clear_brainstorm_progress` has no production caller today (GR.S3-HOLE, filed for
    grooming) — gating on the absence of a cleanup call would be a time bomb. Both surfaces
    (this + the CLI `mokata spec emit`) read the SAME key and the SAME `check_prior_art_ran` verdict.
    Fail-CLOSED: a legacy/missing `handoff.prior_art` refuses, naming the road back.

    STATE-SCOPE — `store` is the RUN-SCOPED store (`consent._evidence_store`), not `surface.state`.
    The Handoff IS the seam difference above, and it is a `SESSION_SCOPED_KEYS` member: read through
    the process's own scope, a re-entered session saw no Handoff at all, read that as "a standalone
    spec", and skipped the gate entirely. The gate did not mis-fire — it went SILENT, which is the
    one outcome worse than blocking. The seam difference itself is UNCHANGED: this still reads the
    durable Handoff and GR.S3 still reads `brainstorm_progress`; only the run they are read from is
    corrected, so each keeps firing on its own evidence.

    Best-effort + fail-open on any read fault: like its GR.S3 sibling, a fault reading persisted
    state must never turn this backstop into a NEW failure mode for a write the user asked for."""
    try:
        from ..brainstorm import load_approved_approach
        from ..govern.prior_art_gate import handoff_prior_art_gate
        handoff = load_approved_approach(store)
        if handoff is None:
            return None
        gate = handoff_prior_art_gate(handoff)
        if not gate.refused:
            return None
        return {"status": "blocked", "committed": False, "gate": "prior-art",
                "reason": gate.render(),
                "hint": ("this approach's prior-art step never ran — re-run the prior-art pass for "
                         "the chosen approach and re-approve, then emit. Nothing was written and "
                         "there is nothing to approve.")}
    except Exception:                                     # noqa: BLE001 — a backstop never crashes emit
        swallowed()
        return None


#: 0.0.24 (OSS #82, item 4), kept by the 0.0.28 round-3 ruling: where a spec_emit proposal keeps the
#: exact args it hashed, so the redeeming call may send `proposal_id` alone. Transient run-state, never
#: the spec itself; nothing in it is trusted — `_consent` re-hashes it against what the human approved.
EMIT_ARGS_PREFIX = "spec_emit_args__"

#: The four spec fields a call needs unless it redeems a saved proposal by id.
EMIT_REQUIRED = ("title", "criteria", "tests", "tasks", "non_goals")
_EMIT_SAVED = EMIT_REQUIRED + ("approach", "domains", "scope", "clarifications", "assumptions")
#: 0.0.32 G1 — the `non_goals` argument, shared by emit and amend.
_NON_GOALS = ("What this change will NOT do, one item each; [] states there are none. Required. "
              "Put the enforceable ones in `scope.deferred` too.")


def _save_emit_args(surface: Any, proposal_id: Any, args: Dict[str, Any]) -> None:
    """Keep the args a proposal hashed. A failed save only means the redeem must re-send them."""
    if not isinstance(proposal_id, str) or not proposal_id:
        return
    try:
        surface.state.write(EMIT_ARGS_PREFIX + proposal_id, {k: args.get(k) for k in _EMIT_SAVED})
    except (OSError, TypeError, ValueError):
        pass


def _saved_emit_args(surface: Any, proposal_id: str) -> Optional[Dict[str, Any]]:
    """The args a spec_emit proposal saved, or None (unknown id, or nothing readable)."""
    try:
        data = surface.state.read(EMIT_ARGS_PREFIX + proposal_id)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("title"):
        return None
    return data


def _emit_fields_missing(proposal_id: str) -> ValidationError:
    """A bare `proposal_id` with no saved payload: say what to send instead."""
    return ValidationError(
        "proposal_id", "has no saved payload (unknown or expired id): send title, criteria, tests "
        "and tasks with it, or call without proposal_id for a fresh proposal",
        retry_with={"title": "string", "criteria": "array", "tests": "array", "tasks": "array"})


def _same_spec(landed: Any, spec: Any) -> bool:
    """The spec on record says what `spec` says: title, criteria (id + text), authorized scope and
    the R2 task plan. Derived fields (anchors, domains, the plan-hash seal) are added at commit and
    are not part of the comparison."""
    def shape(sp: Any) -> Any:
        scope = getattr(sp, "scope", None)
        return (sp.title, sorted((c.id, c.text) for c in sp.criteria),
                sorted(getattr(scope, "authorized", ()) or ()) if scope is not None else None,
                [t.to_dict() for t in getattr(sp, "tasks", ()) or ()])
    return landed is not None and shape(landed) == shape(spec)


def _retry_of_redeemed(path: str, tool: str, args: Dict[str, Any], proposal_id: str,
                       store: Any, spec: Any) -> Optional[Dict[str, Any]]:
    """O14 — a RE-CALL of a spec write whose approval this exact call already redeemed: the client's
    retry after a lost or late reply. Answered from the record, with NO side effect — before this a
    retried `spec_amend` redeem re-ran its regression (re-opening the amendment that had just landed,
    v2 -> v3, and wiping the passed checkpoints) and then refused the burnt approval: the run was
    left regressed with nothing to approve. None when this is not such a retry."""
    from .consent import _redeemed_retry
    used = _redeemed_retry(path, tool, args, proposal_id)
    if used is None:
        return None
    from ..engine.emit import spec_version
    from ..engine.spec_gate import load_emitted_spec
    if _same_spec(load_emitted_spec(store), spec):
        # `committed` is about THIS call, which wrote nothing: one approval, one write.
        return {"status": "unchanged", "committed": False, "already_applied": True,
                "reason_code": approval.REFUSED_USED,
                "proposal_id": used.proposal_id, "version": spec_version(store),
                "reason": ("this approval's write already landed — this call is a retry of a "
                           "completed write; nothing was changed now"),
                "next": "carry on from the spec on record (`spec_show`)."}
    return {"status": "refused", "committed": False, "reason_code": approval.REFUSED_USED,
            "proposal_id": used.proposal_id,
            "reason": ("that approval was already used, and the spec on record is NOT the one it "
                       "licensed — its write did not land (it was refused or failed). Nothing was "
                       "changed now."),
            "hint": ("re-call with no proposal_id for a fresh proposal, then ask the human to run "
                     "`mokata approve <id>`.")}


# Provenance (developers): the in-harness half of `/mokata:spec` (SI-DEV.0) and the only way a spec
# reaches disk: `emitted_spec` + the shared `spec_corpus` in ONE human-gated commit (SI.3). Gates run
# BEFORE the consent boundary, in order: completeness, GR.S3 graph.required, GR-PA-WIRE prior-art,
# code-anchor freshness, SPEC-REEMIT-CLOBBER (work in flight -> route to `spec_amend`), SQ.S1 quality.
# OSS #82 item 4 (kept by the 0.0.28 round-3 ruling): `proposal_id` ALONE reloads the payload the
# proposal saved; the four spec fields are required only when no `proposal_id` is given (in-body).
# R2 (0.0.26) tasks are the plan, sealed by a SHA-256 plan hash; R3 clarifications <= 5. SI-DEV scope
# is the machine-checkable boundary the gate hook enforces. The description was 5107 chars and Claude
# Code truncates at 4096 (0.0.28 I2), hence the short contract below.
_ROUTE = ("\"small\" for a change of at most 3 existing files, 3 criteria, 1 task and 40 lines "
          "(no brainstorm; re-measured at review, ship and merge); omit for the standard route.")


def _small_route_gate(surface: Any, run_id: Any, spec: Any, route: str) -> Any:
    """0.0.31 X1 (SX-6) — the small route's refusals at emit; `(blocked or None, preview lead)`."""
    if route not in ("", "small", "standard"):
        raise ValidationError("route", "must be \"small\" or \"standard\"")
    from ..small_route import at_emit
    return at_emit(surface.root, run_id, spec, route)


_AMEND_ROUTE = ("\"standard\" to leave the small route (a person approves it); omit to keep the "
                "run's route.")


def _small_route_amend(surface: Any, run_id: Any, spec: Any, route: str) -> Any:
    """0.0.31 X1 (SX-6) — an amend copies the small route's base and branch and re-checks it."""
    if route not in ("", "standard"):
        raise ValidationError("route", "an amendment's route is \"standard\" (to leave the small "
                              "route) or empty")
    from ..plan_tasks import read_run_spec
    from ..small_route import at_amend
    return at_amend(surface.root, run_id, spec, route, read_run_spec(surface.root, run_id or ""))


def spec_emit(
        path: Annotated[str, Field(description=_PATH)] = ".", *,
        title: Annotated[str, Field(description=(
            "Short spec title. Required unless `proposal_id` alone redeems an approved proposal."))] = "",
        criteria: Annotated[Optional[List[Criterion]], Field(description=(
            "Acceptance criteria, each {id, text}; every one needs a test and a task. Required "
            "unless `proposal_id` alone redeems an approved proposal."))] = None,
        tests: Annotated[Optional[List[TestRef]], Field(description=(
            "Tests, each {name, ac_ids}; together they must cover every criterion. Required "
            "unless `proposal_id` alone redeems an approved proposal."))] = None,
        tasks: Annotated[Optional[List[Task]], Field(description=(
            "The plan: tasks {id, title, ac_ids, scope}; every criterion in >= 1 task. Required "
            "unless `proposal_id` alone redeems an approved proposal."))] = None,
        approach: Annotated[str, Field(
            description="Name of the approved approach this spec implements; empty if standalone.")] = "",
        domains: Annotated[Optional[List[str]], Field(
            description="Routing domains for the spec; usually derived, so omit.")] = None,
        scope: Annotated[Optional[Scope], Field(
            description="Machine-checkable boundary; omit and the spec is not policed.")] = None,
        clarifications: Annotated[Optional[List[Clarification]], Field(
            description="At most 5 recorded clarifying questions with their answers.")] = None,
        assumptions: Annotated[Optional[List[Assumption]], Field(
            description="Assumptions covering any unanswered clarification.")] = None,
        non_goals: Annotated[Optional[List[str]], Field(description=_NON_GOALS)] = None,
        route: Annotated[str, Field(description=_ROUTE)] = "",
        proposal_id: Annotated[str, Field(description=_PROPOSAL)] = "") -> Dict[str, Any]:
    """Emit the spec for this run: record acceptance criteria, their tests and the task plan as one human-approved write.

    Call it once the approach is agreed and before any implementation. State `non_goals` (what this change will not do; [] for none). Every criterion needs a test (`tests[].ac_ids`) and a task (`tasks[].ac_ids`); each task scope must sit inside `scope.authorized`. A `ui` criterion also needs all five `states`. Re-emitting supersedes the earlier version, unless work is already in flight; then use `spec_amend`. To commit after a human approves, call again with `proposal_id` ALONE: the approved payload is committed exactly as approved (re-sending it is optional; a payload that differs is refused as `content-changed`).

    Returns: `proposed` with a `proposal_id` (the spec itself is not written yet), then `committed` with `version` and `ac_count`; or `blocked` naming the gate that refused.
    Errors: refused (invalid_input) when the payload is malformed, a required field is missing with no `proposal_id`, or a bare `proposal_id` has no saved payload.
    """
    from ..engine.emit import (EMIT_KIND, EMIT_TARGET, EMIT_TOOL, REEMIT_GATE, emit_door,
                               note_supersede, preview_content, reemit_verdict, replacement_preview,
                               spec_commit)
    from ..engine.completeness import run_completeness_gate, standalone_note

    surface = _surface(path)
    given: Dict[str, Any] = {"title": title, "criteria": criteria, "tests": tests, "tasks": tasks,
                             "non_goals": non_goals}
    absent = [k for k in EMIT_REQUIRED if given[k] is None or given[k] == ""]
    if proposal_id and len(absent) == len(EMIT_REQUIRED):
        # OSS #82 item 4 — the bare id redeems: reload exactly the args that proposal hashed.
        # Nothing is trusted from the reload — `_consent` below re-hashes them against the approval.
        saved = _saved_emit_args(surface, proposal_id)
        if saved is None:
            raise _emit_fields_missing(proposal_id)
        title, criteria, tests, tasks = (saved.get("title") or "", saved.get("criteria") or [],
                                         saved.get("tests") or [], saved.get("tasks") or [])
        approach, domains = saved.get("approach") or "", saved.get("domains") or []
        scope = saved.get("scope") or None
        clarifications, assumptions = saved.get("clarifications"), saved.get("assumptions")
        non_goals = saved.get("non_goals")      # as saved: a stated [] stays [] (G1)
        route = saved.get("route") or ""
    else:
        # Absent, not empty: an explicit `tests=[]` is a GIVEN (wrong) answer, and the completeness
        # gate below refuses it with the criteria it leaves uncovered — more than "missing" says.
        missing = absent
        if missing:
            raise ValidationError(
                missing[0], "is required unless `proposal_id` alone redeems an approved proposal "
                "(missing: " + ", ".join(missing) + ")",
                retry_with={k: ("string" if k == "title" else "array") for k in missing})
    payload = {"title": title, "criteria": criteria or [], "tests": tests or [],
               "approach": approach, "domains": domains or [], "scope": scope,
               "tasks": tasks, "clarifications": clarifications, "assumptions": assumptions}
    if non_goals is not None:
        payload["non_goals"] = non_goals
    try:
        spec, test_refs = emit_door(payload, surface.root)
    except ValueError as exc:
        # A spec the engine cannot parse is the caller's fault; its message says which part.
        raise ValidationError("spec", str(exc)) from exc

    # STATE-SCOPE — resolve the PIPELINE's run ONCE, here, and use its store for every run-scoped
    # read and for the write. This is the same run `_consent`/`_propose` file the proposal under
    # (both go through `_approval_run`), so the gates below judge the evidence of exactly the run
    # whose approval licenses the commit — and the commit lands back on that run rather than
    # minting a second evidence run out of the writing session. See `consent._evidence_store` for
    # why the read and the write must move together.
    store, run_id = _evidence_store(surface, path)
    args = {"path": path, "title": title, "criteria": criteria or [], "tests": tests or [],
            "approach": approach, "domains": domains or [], "scope": scope or {},
            "tasks": tasks or [], "clarifications": clarifications or [],
            "assumptions": assumptions or [], "non_goals": list(spec.non_goals or [])}
    if route:
        args["route"] = route            # 0.0.31 X1 — only when sent: every other hash is unchanged
    # O14 — a retried redeem is answered from the record, before any gate runs or counts a cycle.
    retry = _retry_of_redeemed(path, EMIT_TOOL, args, proposal_id, store, spec)
    if retry is not None:
        return retry
    small, small_lead = _small_route_gate(surface, run_id, spec, route)
    if small is not None:
        return small

    # Gate 1 — completeness. The SAME gate the engine pipeline runs. It fires BEFORE the consent
    # boundary on purpose: an incomplete spec is not a write awaiting permission, it is a spec that
    # is wrong, and proposing it would walk a human to a terminal to approve something no approval
    # could fix. (It reads the approved approach + refinements — run-scoped evidence, hence `store`.)
    # SPEC-ANCHOR (0.0.23 D4) — derive the per-AC anchors BEFORE the gate so its S3 advisories
    # judge the anchors that will land (the committer derives again; derivation is idempotent).
    from ..brainstorm import load_approved_approach
    from ..engine.emit import structural_backend_available
    from ..engine.spec_anchor import derive_anchors
    try:
        derive_anchors(spec, load_approved_approach(store))
    except Exception:  # noqa: BLE001 — anchors are advisory; they never fail an emit
        swallowed()
        pass
    # 0.0.25 Lane D — the routed domains before the gate (idempotent; `spec_commit` derives again).
    from ..domains import derive_spec_domains
    from ..engine.emit import _approved, _repo_root
    derive_spec_domains(spec, _approved(store), root=_repo_root(store))
    gr = run_completeness_gate(spec, test_refs, store=store, root=surface.root,
                               graph_available=structural_backend_available(surface))
    if not gr.passed:
        return {"status": "blocked", "committed": False, "gate": "completeness",
                "reason": gr.reason, "unmapped": list(gr.unmapped_ids),
                "ac_count": len(spec.criteria),
                "hint": ("map every acceptance criterion to a test, then re-call. Nothing was "
                         "written and there is nothing to approve — this is a completeness "
                         "failure, not a missing approval.")}

    # SPEC-STANDALONE-SILENT — is there an approved DIRECTION behind this spec? The gate already
    # answered (`approach_present` / `refinements_present`); this reads its verdict and never
    # re-derives it. Informational, NOT a gate: a standalone spec is a supported path, so it flows
    # straight on to the same consent boundary and the same commit, and no branch below changes.
    # "" when a direction IS on record, which is what keeps the attached result byte-identical.
    alone = standalone_note(gr)

    # Gate 1b — GR.S3 `graph.required`. A spec emitted from a brainstorm whose CHOSEN approach's
    # blast radius fell to the lexical floor is refused as a decision input. ⚠ This is the ONLY
    # place that refusal fires today: `BrainstormSession.approve` takes a `graph_gate=` and would
    # refuse at phase 1, but NO production path anywhere in `src/` originates a `graph_gate` value,
    # so the approve-path twin is inert (`GATE-UNREACHABLE-BRAINSTORM`, doc 84). Wiring it is
    # deferred to 0.0.20 by ruling F2(b), which supersedes D14 — it may only land once a
    # TypeScript repo can get a non-degraded graph, or it moves the refusal earlier for users who
    # have no floor that can answer it. Until then the refusal lands HERE, at emit (phase 7), and
    # nowhere earlier. Read the persisted brainstorm's chosen-approach radius; degrade-clean — no persisted brainstorm / no chosen impact → skip (we
    # only refuse when we can positively see a degraded radius). The escape is the session-scoped
    # `--allow-degraded` override the same human-consent flow writes.
    grr = _graph_required_emit_refusal(surface, store, run_id, approach)
    if grr is not None:
        return grr

    # Gate 1c — GR-PA-WIRE prior-art step-ran. The bound prior-art pass must have RUN for the
    # approved approach before it can be turned into a spec: a spec emitted from a brainstorm whose
    # chosen approach never ran the pass is refused, exactly as the CLI `mokata spec emit` refuses.
    # Reads the DURABLE `approved_approach` Handoff (the one both surfaces read); degrade-clean — no
    # persisted approach → skip (a standalone spec is never gated). Fail-CLOSED on a missing record.
    par = _prior_art_emit_refusal(store)
    if par is not None:
        return par

    # Gate 1c-ii — H-6 S4 code-anchor freshness. A NEW failure mode for this tool (contract change,
    # 0.0.16): the prior-art citations behind the approved approach must not be anchored to code
    # that has MOVED since those decisions were recorded. Sibling of 1c and read from the same
    # Handoff — that one asks whether the step ran, this one whether what it found is still true.
    # Fail-OPEN on absent evidence (no baseline is no opinion), unlike 1c's fail-closed posture.
    car = _code_anchor_emit_refusal(surface, store)
    if car is not None:
        return car

    # Gate 1d — SPEC-REEMIT-CLOBBER. A spec already on this run is SUPERSEDED, never overwritten —
    # and whether it may be superseded by an EMIT at all is a gate question, not a write question.
    # Refused when the run has work in flight (a RED on record, or an amendment open): that is
    # `spec_amend`'s ladder (completeness · blast-radius-on-widen · the ledgered diff · red_owed),
    # and a second emit must not be the cheap way around it. Like its three siblings above it fires
    # BEFORE the consent boundary: proposing would walk a human to a terminal to approve the wrong
    # tool. Run-scoped `store`/`run_id` (STATE-SCOPE) — the spec, the RED and the archive are all
    # the PIPELINE's, so the verdict is the same same-session and cross-session.
    #
    # This verdict answers the CONSENT question and supplies what the human/model are TOLD. The
    # supersede that actually lands is re-derived inside `spec_commit` from the same store — the
    # committer is deliberately self-sufficient, so a surface can get the messaging wrong but not
    # the history.
    verdict = reemit_verdict(store, run_id, spec)
    if verdict.refused:
        return {"status": "blocked", "committed": False, "gate": REEMIT_GATE,
                "reason": verdict.reason, "from_version": verdict.from_version,
                "red": list(verdict.red), "amend_open": verdict.amend_open,
                "hint": (("finish or abandon the open amendment (`mokata approve <id>`, or "
                          "`mokata spec amend --abort`), then emit. ")
                         if verdict.amend_open else
                         ("send this same payload to `spec_amend` with a `reason` — it is the "
                          "SAME change, taken through the gates a live spec is owed. ")) +
                        "Nothing was written and this call proposed nothing — this is the wrong "
                        "tool for this moment, not a missing approval."}

    # Gate 1e — SQ.S1 + SQ-REGRESS (0.0.23 D5). The SAME battery `mokata spec emit` runs
    # (`engine/emit.run_quality_gate`): structural · rules · coherence · failure-mode, one ledgered
    # cycle per call, ≤3 before it escalates to the human, and an approach-rooted finding force-
    # regresses the run spec → brainstorm. LAST pre-consent gate (a refusal above writes nothing; this
    # one may count a cycle). Only a PASSING spec reaches a human.
    from ..engine.emit import run_quality_gate
    quality = run_quality_gate(surface, spec, test_refs, store=store, run_id=run_id,
                               ledger=AuditLedger.from_mokata_dir(surface.mokata_dir))
    if not quality.passed:
        hint = {"regress": ("the root cause is the APPROACH — the run is back at brainstorm: "
                            "re-open the approach, update the plan, re-approve it, then emit."),
                "escalate": ("the revise loop is exhausted — STOP and put these findings to the "
                             "human; do not revise again on your own.")
                }.get(quality.status, "revise the spec to answer each finding, then re-call.")
        return {"status": "blocked", "committed": False, "gate": "spec-quality",
                "reason": quality.reason(), "quality": quality.to_dict(),
                "ac_count": len(spec.criteria),
                "hint": hint + (" No spec was written and there is nothing to approve (this "
                                "cycle is on the audit ledger).")}

    # Gate 2 — the human. Same consent boundary as every other durable write (SI.3/SI.4).
    gate = _consent(path, EMIT_TOOL, args, proposal_id, surface=surface)
    if gate.refused:
        return _refused(gate)
    if not gate.granted:
        # A REPLACEMENT is a bigger act than a first emit, so the human is shown which one they are
        # approving: the preview leads with the version, title and AC/scope delta being superseded
        # (P2 — consent you cannot see is not consent). The write itself stays ONE gated commit;
        # what changes is what the human is told about it.
        replaces = replacement_preview(store, spec, verdict)
        # SPEC-STANDALONE-SILENT — the standalone fact LEADS the payload, for the same reason
        # MCP-R.D2's awaiting head leads the result: data that arrives buried is data a model reads
        # as absent. Absent entirely (not `false`) on the attached path — no new noise there.
        payload: Dict[str, Any] = {"standalone": alone} if alone else {}
        if small_lead:
            payload["small_route"] = small_lead          # 0.0.31 X1 — the route leads, as data too
        from ..committed_specs import resolution_lines
        resolved = resolution_lines(test_refs)
        if resolved:                      # L9 r4 — a bare name resolved to a file is NAMED
            payload["test_resolutions"] = resolved
        payload.update({"ac_count": len(spec.criteria), "test_count": len(test_refs),
                        "gate": "completeness", "completeness": gr.reason})
        from ..engine.emit import _new_warnings
        warns = list(_new_warnings(gr))
        if warns:
            payload["warnings"] = warns                  # SPEC-ANCHOR S3 — advisories, never a block
        if verdict.replaces:
            payload.update({"replaces_version": verdict.from_version,
                            "to_version": verdict.version, "superseded": verdict.archive})
            summary = (f"RE-EMIT the spec '{spec.title}' as v{verdict.version}, replacing "
                       f"v{verdict.from_version} ({len(spec.criteria)} AC(s), all mapped)")
        else:
            summary = f"emit the spec '{spec.title}' ({len(spec.criteria)} AC(s), all mapped)"
        # SPEC-STANDALONE-SILENT — the preview is what `mokata approve <id>` prints at the HUMAN's
        # own terminal (truncated to its first 20 lines), so the standalone note leads it. That is
        # the whole of Jas's "it should ASK the user", answered by the gate emit ALREADY has: a
        # human cannot approve a standalone spec without reading that it is one. Deliberately NOT a
        # second confirmation — one write, one approval; a second trip to the same human for the
        # same write is consent theatre, and P16 fatigue is a weakening of the gate, not a
        # hardening of it. Empty blocks drop out, so a first, attached emit's preview is byte-
        # identical to what it was.
        from ..engine.emit import page_lines
        preview = "\n\n".join(b for b in (small_lead, alone, replaces, _spec_preview(spec, test_refs),
                                           page_lines(store, spec),
                                           _committed_line(store, run_id, surface.root)) if b)
        proposed = _propose(
            path, EMIT_TOOL, args, payload,
            target="state/emitted_spec.json", summary=summary, preview=preview)
        _save_emit_args(surface, proposed.get("proposal_id"), args)
        return proposed

    out = _gated_write(_mokata_dir(path), EMIT_KIND, EMIT_TARGET,
                       preview_content(store, spec, test_refs),
                       lambda: spec_commit(store, spec, tree=surface.root, run_id=run_id,
                                           tests=test_refs),
                       gate, _policy(path, EMIT_TOOL, human_approved=True, surface=surface))
    out["ac_count"] = len(spec.criteria)
    out["corpus_size"] = out.pop("result", None)
    # SPEC-STANDALONE-SILENT — on the COMMITTED result too, not only the proposal. The agent that
    # redeems the approval may not be the one that read the proposal (a re-call, a re-entered
    # session), and "what did I just emit" must not depend on having seen an earlier reply.
    if alone:
        out["standalone"] = alone
    if out.get("committed"):
        from ..engine.emit import mark_emitted
        # The checkpoint rides the SAME run as the spec it records — marking `completeness_gate` /
        # `emit` passed on the writing PROCESS while the spec landed on the pipeline would leave
        # the run resumable from a gate it has no record of passing.
        ledger = AuditLedger.from_mokata_dir(surface.mokata_dir)
        mark_emitted(store, run_id, ledger=ledger)
        # The supersede goes on the ledger, as `spec_amend`'s already does: no archive-READ tool
        # ships in this stage, so `mokata audit` is what makes the superseded spec reachable.
        note_supersede(ledger, run_id, verdict, spec.title)
        # R2 — the SHA-tied ledger marker of the plan the human just approved.
        from ..engine.emit import note_plan_approved
        note_plan_approved(ledger, run_id, store)
        out["version"] = verdict.version
        out["tasks"] = len(spec.tasks)
        if verdict.replaces:
            out["superseded"] = verdict.archive
            out["replaces_version"] = verdict.from_version
        out["next"] = (localize_commands("the spec is on record — implementation is unblocked once a failing test "
                       "is too (/mokata:test).", surface.root))
        if spec.scope is not None:
            out["scope"] = ("enforced: a write outside the authorized surface, or spelling a "
                            "deferred marker, is now blocked until the spec is amended.")
    return out


# Provenance (developers): SI-DEV. The ONE road back when a write is out of scope: a FORCED PHASE
# REGRESSION (`develop -> SPEC`) that blocks development writes from the moment it is called until
# the amendment is approved or aborted (`mokata spec amend --abort`). Lands as vN+1 with vN archived
# and the diff on the audit ledger; new criteria owe a RED test. MCP-R.D2 B-AMEND-STUCK: the
# regression note rides the shared awaiting head (`blocked_note`), not a trailing `note`.
def spec_amend(
        path: Annotated[str, Field(description=_PATH)] = ".", *,
        reason: Annotated[str, Field(description="Why the spec or its scope must change.")],
        title: Annotated[str, Field(description="Spec title (send the whole amended spec).")] = "",
        criteria: Annotated[Optional[List[Criterion]], Field(
            description="All acceptance criteria after the amendment, old and new.")] = None,
        tests: Annotated[Optional[List[TestRef]], Field(
            description="All tests after the amendment; every criterion must map to one.")] = None,
        tasks: Annotated[Optional[List[Task]], Field(
            description="The task plan after the amendment; every criterion in >= 1 task.")] = None,
        approach: Annotated[str, Field(description="Approved approach name; empty if standalone.")] = "",
        domains: Annotated[Optional[List[str]], Field(
            description="Routing domains for the spec; usually derived, so omit.")] = None,
        scope: Annotated[Optional[Scope], Field(
            description="The amended scope: authorized globs and deferred items.")] = None,
        item: Annotated[str, Field(
            description="Id of the deferred item this amendment releases, if any.")] = "",
        clarifications: Annotated[Optional[List[Clarification]], Field(
            description="At most 5 recorded clarifying questions with their answers.")] = None,
        assumptions: Annotated[Optional[List[Assumption]], Field(
            description="Assumptions covering any unanswered clarification.")] = None,
        non_goals: Annotated[Optional[List[str]], Field(description=_NON_GOALS)] = None,
        route: Annotated[str, Field(description=_AMEND_ROUTE)] = "",
        proposal_id: Annotated[str, Field(description=_PROPOSAL)] = "") -> Dict[str, Any]:
    """Amend the emitted spec when work needs to change what was approved; the run drops back to the spec phase until a human approves.

    Calling it blocks development writes at once. Send the WHOLE amended spec (title, criteria, tests, tasks, scope, non_goals) plus `reason`; `item` names a deferred item being released. The amendment must re-pass completeness and, if scope widens, the blast radius. It lands as the next version with the diff recorded; new criteria then owe a failing test. A request for deferred work is permission to ask, never to build.

    Returns: `proposed` with a `proposal_id` and the diff, then `committed` with `version`; or `blocked` naming the gate and how to abort.
    Errors: refused (invalid_input) when the amended spec is malformed.
    """
    from ..committed_specs import resolution_lines
    from ..engine.amend import AMEND_TOOL, begin_amend, finish_amend
    from ..engine.emit import emit_door

    surface = _surface(path)
    payload = {"title": title, "criteria": criteria or [], "tests": tests or [],
               "approach": approach, "domains": domains or [], "scope": scope,
               "tasks": tasks, "clarifications": clarifications, "assumptions": assumptions}
    if non_goals is not None:
        payload["non_goals"] = non_goals
    try:
        spec, test_refs = emit_door(payload, surface.root)
    except ValueError as exc:
        raise ValidationError("spec", str(exc)) from exc

    # STATE-SCOPE — the PIPELINE's run and its store (see `consent._evidence_store`). This was
    # `current_run_id()` + `surface.state`, and that is the live wedge this stage closes: the spec
    # an amendment amends is filed under the session that emitted it, so an amendment raised from
    # any other session blocked at `spec-persisted` ("no spec is emitted for this run") and never
    # reached the consent boundary at all — no proposal, nothing for the human to approve. The run
    # also keys the amendment record itself (`spec_amend__<run>`), which is what the phase gate
    # reads: a regression opened on the writing process would block nothing and could never be
    # closed by the `--abort` the answer names.
    store, run_id = _evidence_store(surface, path)
    args = {"path": path, "title": title, "criteria": criteria or [], "tests": tests or [],
            "approach": approach, "domains": domains or [], "scope": scope or {},
            "tasks": tasks or [], "clarifications": clarifications or [],
            "assumptions": assumptions or [], "non_goals": list(spec.non_goals or []),
            "reason": reason, "item": item}
    if route:
        args["route"] = route            # 0.0.31 X1 — only when sent: every other hash is unchanged
    # O14 — a retried redeem is answered BEFORE the regression below, never re-run through it.
    retry = _retry_of_redeemed(path, AMEND_TOOL, args, proposal_id, store, spec)
    if retry is not None:
        return retry
    small, small_lead = _small_route_amend(surface, run_id, spec, route)
    if small is not None:
        return small
    ledger = AuditLedger.from_mokata_dir(surface.mokata_dir)
    layer = KnowledgeLayer.from_surface(surface)

    # Gates 1 + 2 (and THE REGRESSION, which happens before either of them — an amendment in flight
    # blocks development writes even if it later turns out to be incomplete).
    plan = begin_amend(surface, spec, test_refs, run_id=run_id, store=store, reason=reason,
                       item=item, ledger=ledger, layer=layer)
    if not plan.ok:
        out = plan.outcome()
        return {"status": "blocked", "committed": False, "gate": out.gate, "reason": out.reason,
                "unmapped": list(out.unmapped),
                # MCP-R.D2: the gate-blocked path is the OTHER way a user lands mid-amend with the
                # run regressed and no proposal to approve — so it must name the road back just as
                # loudly. There is no proposal_id here (nothing was staged), which makes `--abort`
                # the operative escape hatch, not `approve`.
                "blocked_recovery": (f"the run is REGRESSED and development writes are BLOCKED. "
                                     f"Two ways out: fix the amendment and re-call spec_amend, or "
                                     f"abandon it with `{AMEND_ABORT_CMD}`. Nothing is stuck — "
                                     f"mokata is refusing to build against a spec it knows is "
                                     f"wrong."),
                "abort_command": AMEND_ABORT_CMD,
                "hint": ("map every acceptance criterion to a test and re-call. The run stays "
                         "regressed to SPEC (development writes are blocked) until a correct "
                         "amendment lands or you abort it — mokata will not let you build against "
                         "a spec it knows is wrong.")}

    # Gate 3 — the HUMAN (SI.3). While this is pending, the run is REGRESSED and writes are blocked:
    # that is not a gap in the enforcement, it IS the enforcement.
    gate = _consent(path, AMEND_TOOL, args, proposal_id, surface=surface)
    if gate.refused:
        return _refused(gate)
    if not gate.granted:
        out = _propose(
            path, AMEND_TOOL, args,
            {"gate": "scope", "from_version": plan.from_version, "to_version": plan.to_version,
             "diff": plan.diff.to_dict(), "scope_widened": plan.scope_widened,
             **({"lens_basis": plan.lens_basis} if plan.lens_basis else {}),
             "red_owed": list(plan.red_owed),
             **({"small_route": small_lead} if small_lead else {}),
             "regressed": True},
            target="state/emitted_spec.json",
            summary=(f"amend the spec v{plan.from_version} -> v{plan.to_version}"
                     f"{' — releases: ' + item if item else ''}"),
            preview=("\n\n".join(b for b in (small_lead, plan.diff.render(),
                                              f"why: {reason or '(none given)'}",
                                              "\n".join(f"test resolved to its file: {x}"
                                                        for x in resolution_lines(test_refs)),
                                              _committed_line(store, run_id, surface.root)) if b)),
            # MCP-R.D2 (B-AMEND-STUCK): the regression rides the SHARED awaiting head, as
            # `awaiting_blocks`, instead of being appended afterwards as `note`: it landed LAST,
            # under the payload, which is how the headline flow came to read as wedged.
            blocked_note=AMEND_REGRESSED_NOTE)
        return out

    wgate = WriteGate(ledger=ledger, trust=_trust(path, surface))
    outcome = finish_amend(plan, store=store, gate=wgate, ledger=ledger,
                           human_approved=True, surface_name=MCP_SURFACE)
    approval.record_redemption(ledger, _require(gate), committed=outcome.committed)
    if outcome.committed and small_lead:
        ledger.record("route_left", run=run_id, route="small", reason=reason)

    if not outcome.committed:
        return {"status": "blocked", "committed": False, "gate": outcome.gate,
                "reason": outcome.reason}
    return {"status": "committed", "committed": True, "reason": outcome.reason,
            "version": outcome.version, "diff": outcome.diff.to_dict() if outcome.diff else {},
            "scope_widened": outcome.scope_widened,
            "impact": _impact_summary(outcome.impact),
            **({"lens_basis": plan.lens_basis} if plan.lens_basis else {}),
            "red_owed": list(outcome.red_owed),
            "next": (localize_commands(f"spec v{outcome.version} is on record (v{outcome.version - 1} superseded, "
                     f"the diff ledgered). Implementation of the NEW criteria is blocked until "
                     f"{', '.join(outcome.red_owed) or 'their tests'} "
                     f"{'is' if len(outcome.red_owed) == 1 else 'are'} RED (/mokata:test).", surface.root))}


def _impact_summary(impact: Any) -> Optional[Dict[str, Any]]:
    """The re-run blast radius, as data. `degraded` is reported, not hidden: an impact computed
    without a code graph is a weaker claim, and the model must be able to see that it is."""
    if impact is None:
        return None
    return {"magnitude": impact.magnitude, "files": list(impact.impacted_files)[:20],
            "symbols": list(impact.impacted_symbols)[:20], "callers": impact.caller_count,
            "decisions": [d.subject for d in impact.affected_decisions],
            "degraded": impact.degraded, "note": impact.note}


def _committed_line(store: Any, run_id: Any, tree: str) -> str:
    """L7b — the TRACKED write an approval also makes when `settings.specs.commit` is on, named in
    the preview so the human approves it knowingly. "" when the setting is off (byte-identical).
    Judged in the tree the spec will be written into (`tree`, 0.0.27 SEC-HARDEN)."""
    from ..committed_specs import committed_path_for, tree_root
    from ..engine.emit import _repo_root, _reemit_run
    root = _repo_root(store)
    root = tree_root(tree, root) if root else ""
    where = committed_path_for(root, _reemit_run(store, run_id or "")) if root else None
    return (f"also commits the approved spec to {where} (settings.specs.commit — tracked in git)"
            if where else "")


def _spec_preview(spec: Any, tests: List[Any]) -> str:
    """What the human sees in their own terminal before approving the emit."""
    by_ac = {}
    for t in tests:
        for ac in t.ac_ids:
            by_ac.setdefault(ac, []).append(t.name)
    lines = [f"spec: {spec.title}"]
    if spec.approach:
        lines.append(f"approach: {spec.approach}")
    if spec.domains:
        lines.append(f"domains: {', '.join(spec.domains)}")
    for c in spec.criteria:
        lines.append(f"  {c.id}: {c.text}")
        lines.append(f"      -> {', '.join(by_ac.get(c.id, [])) or '(unmapped)'}")
    # R2 + R3 — the plan and the clarify record are approved WITH the criteria, so the human sees
    # them here, before `mokata approve`.
    for t in getattr(spec, "tasks", None) or []:
        deps = f" after {', '.join(t.depends_on)}" if t.depends_on else ""
        lines.append(f"  task {t.id}: {t.title} [{', '.join(t.ac_ids)}] scope "
                     f"{', '.join(t.scope)}{deps}")
    for q in getattr(spec, "clarifications", None) or []:
        lines.append(f"  {q.id}: {q.question} -> {q.answer or '(unanswered)'}")
    for a in getattr(spec, "assumptions", None) or []:
        lines.append(f"  assumption {a.id}: {a.text}")
    from ..committed_specs import resolution_lines
    for line in resolution_lines(tests):
        lines.append(f"  test resolved to its file: {line}")
    return "\n".join(lines)


# Provenance (developers): Stage 37 regression guard. Human-gated (SI.3): a conflict records only the
# surfaced-deviation entry (status "blocked") and a proposal; re-calling with the approved
# `proposal_id` records the amend/supersede through the deviation gate. No saved corpus -> "skipped".
# D1d: the two comma-lists are validated BEFORE any corpus/graph work. `phase` is descriptive (it is
# written to the ledger and the deviation text), not a closed set, so it stays a free string.
def spec_check(
        path: Annotated[str, Field(description=_PATH)] = ".",
        symbols: Annotated[str, Field(
            description="Comma-separated symbols the change touches, e.g. `parse,load`.")] = "",
        files: Annotated[str, Field(
            description="Comma-separated repo-relative files the change touches.")] = "",
        text: Annotated[str, Field(
            description="Free-text description of the change, matched against saved specs.")] = "",
        phase: Annotated[str, Field(
            description="Pipeline phase the change is made in, recorded on the ledger.")] = "develop",
        proposal_id: Annotated[str, Field(description=_PROPOSAL)] = "") -> Dict[str, Any]:
    """Check a change's touched symbols and files against saved specs and decisions before making it.

    Give `symbols`, `files` and/or `text`. If the change would affect a saved spec or decision, the conflict is surfaced as a proposal that a human confirms with `mokata approve <id>`; re-call with that `proposal_id` to record the amend or supersede. The result is `skipped` when no spec is on file; if the code graph is missing the check falls back to file overlap and says so.

    Returns: `ok`, `skipped`, or `blocked` with the `conflicts` and a `proposal_id`; `confirmed` once approved.
    Errors: refused (invalid_input) when a comma-list holds only separators.
    """
    from ..engine import ChangeSet, check_change, load_decisions
    from ..engine.spec_living import corpus as living_corpus
    from ..govern.deviation import ACCEPTANCE_CRITERIA, DeviationGate, DeviationRequest
    # D1d — validate the two comma-lists BEFORE the surface load and the corpus/graph work: a list
    # of nothing-but-separators used to parse to an empty touch-set, so the guard checked NOTHING
    # and reported 'skipped'/'ok' while the caller believed they had scoped it.
    change = ChangeSet(symbols=validate_comma_list(symbols, "symbols"),
                       files=validate_comma_list(files, "files"), text=text)
    surface = _surface(path)
    specs = living_corpus(surface.state)
    # decisions are read by key: no model is loaded or fetched (0.0.29 C1 verify M2)
    decisions = load_decisions(MemoryStore.from_surface(surface, knowledge=False, load_model=False))
    layer = KnowledgeLayer.from_surface(surface)
    report = check_change(change, specs, decisions, layer=layer)
    if not report.checked:
        return {"status": "skipped", "message": report.note, "conflicts": []}
    if not report.has_conflicts:
        return {"status": "ok", "conflicts": [], "degraded": report.degraded,
                "note": report.note}

    ledger = AuditLedger.from_mokata_dir(surface.mokata_dir)
    refs = ", ".join(f"{c.source_kind} '{c.ref}'" for c in report.conflicts)
    req = DeviationRequest(
        what=f"this change affects saved {refs}",
        why="the touched surface is already specified/decided",
        options=["confirm + amend/supersede the affected spec(s)/decision(s)",
                 "re-plan so the change does not break them"],
        target=ACCEPTANCE_CRITERIA, phase=phase)
    dgate = DeviationGate(ledger)

    args = {"path": path, "symbols": symbols, "files": files, "text": text, "phase": phase,
            "conflicts": [c.to_dict() for c in report.conflicts]}
    gate = _consent(path, "spec_check", args, proposal_id, surface=surface)
    if gate.refused:
        return _refused(gate)
    if not gate.granted:
        ledger.record("spec_conflict", phase=phase, degraded=report.degraded,
                      conflicts=[c.to_dict() for c in report.conflicts],
                      touch_set=report.touch_set)
        dgate.request(req)      # log that it was surfaced (proposed); resolve nothing yet
        out = _propose(path, "spec_check", args,
                       {"conflicts": [c.to_dict() for c in report.conflicts],
                        "degraded": report.degraded, "render": report.render()},
                       target="spec:acceptance-criteria",
                       summary=f"confirm a change that affects saved {refs}",
                       preview=report.render())
        out["status"] = "blocked"       # the conflict IS the headline; the proposal rides along
        return out
    outcome = dgate.submit(req, assume_yes=True)             # human-approved (SI.3)
    approval.record_redemption(ledger, _require(gate), committed=True)
    return {"status": "confirmed", "committed": True, "reason": outcome.reason,
            "conflicts": [c.to_dict() for c in report.conflicts]}
