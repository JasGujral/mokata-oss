"""READ tools — `decompose`, `spec_show` and the review loop (`review_status`, `review_record`).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.

Split out of `mcp/tools_read.py` (0.0.32 SPLIT).
"""

from __future__ import annotations
from ..swallow import swallowed

from typing import Annotated, Any, Dict, Literal, Optional
from ..knowledge import KnowledgeLayer
from .registry import _surface, _tool
from .response_format import LazyRender, apply_response_format
from .tool_annotations import Field
from .validation import ValidationError, validate_enum
from ..plugin_runtime import localize_commands
from ..errors import MokataError
from .tool_common import _Format, _Path
from . import tool_common

__all__ = [
    "decompose",
    "spec_show",
    "review_status",
    "review_record",
]

# Stage 54f. STATE-SCOPE — the RUN's spec, not the process's: reading it through this session's own
# scope handed a re-entered window "no emitted spec" for a run that plainly has one. Only PROPOSES the
# split; fan-out stays the human-gated `mokata decompose --run`. P22 response_format.
@_tool("decompose", "read")
def decompose(path: _Path = ".", response_format: _Format = "concise") -> Dict[str, Any]:
    """Propose an independent-subtask split of the emitted spec: one subtask per acceptance criterion, with dependency edges.

Read-only; nothing fans out (`mokata decompose --run` does that, after asking you). Without a code
graph the split stays unverified and sequential is recommended. `detailed` adds the rendered `block`.

Returns: `subtasks`, `available`, and if detailed `block`; `available: false` with a `note` if no spec.
Errors: refused (invalid_input) for an unknown `response_format`.
    """
    from ..engine import load_emitted_spec
    from ..execmode.decompose import decompose as _decompose
    from .consent import _evidence_store
    surface = _surface(path)
    # STATE-SCOPE — the RUN's spec, not the process's. The split is derived from the approved ACs,
    # so reading it through this session's own scope handed a re-entered window "no emitted spec"
    # for a run that plainly has one. Same resolved run `spec_show` and `spec_emit` answer about.
    spec = load_emitted_spec(_evidence_store(surface, path)[0])
    if spec is None or not spec.criteria:
        return {"available": False, "subtasks": [],
                "note": localize_commands("no emitted spec with acceptance criteria — run /mokata:spec first; "
                        "the split is derived from the approved ACs.", surface.root)}
    plan = _decompose(spec, layer=KnowledgeLayer.from_surface(surface))
    out = plan.to_dict()
    out["available"] = True
    out["block"] = LazyRender(plan.render)
    return apply_response_format(response_format, out)


# HANDOFF.G1 — resolves the run through the CLI's own `_run_scoped_store`, NOT a second path (a foreign
# spec handed to the reviewer is the failure G1 closes). SESSION-BIND-BY-ANCESTOR (0.0.23 F1) names the
# process's session run when `run` is omitted. D5: "no spec" and "unreadable spec" are different facts
# with different remedies. SPEC-HISTORY: every answer names `version`; `version=N` reads a superseded
# spec from its archive; `list_versions=true` returns the history instead. 0.0.25 Lane D adds
# `domain_skills`. Not `spec_check` (that is the SHARED-corpus regression guard).
@_tool("spec_show", "read", group="pipeline")
def spec_show(path: _Path = ".", run: tool_common._Run = "",
              version: Annotated[int, Field(description="Read this superseded spec version "
                                            "(default 0: the current one).")] = 0,
              list_versions: Annotated[bool, Field(description="List the run's spec versions "
                                                   "instead of a spec (default false).")] = False,
              response_format: _Format = "concise") -> Dict[str, Any]:
    """Fetch the run's approved spec: title, approach, domains, every acceptance criterion and scope.

Read it here, verbatim, instead of re-deriving it from conversation memory. One keyed read of the
run's state, not a corpus scan (that is `spec_check`). With `version=N` reads a superseded spec;
`list_versions=true` lists the history. No run, no spec or an unreadable spec each answer
`available: false` with the recovery.

Returns: `available`, `run`, `version`, `title`, `approach`, `criteria`, `domain_skills`, `scope`.
Errors: refused (invalid_input) for an unknown `response_format`.
    """
    from ..cli_commands.spec import (NO_SPEC_RECOVERY, NO_TRACKED_RUN_RECOVERY,
                                     _run_scoped_store)
    from ..engine.spec_gate import SPEC_MALFORMED_MESSAGE, read_emitted_spec

    surface = _surface(path)
    # Resolve the run the way `mokata spec show` does — the SAME `_run_scoped_store`, not a second
    # resolution path. A tool that answered "the spec" from a run other than the one the gates
    # enforce would hand the reviewer a foreign spec, which is the very failure G1 exists to close.
    # SESSION-BIND-BY-ANCESTOR (0.0.23 F1) — with no `run`, the run bound to the Claude session
    # this MCP serves (process ancestry) is named EXPLICITLY into the same seam; no ancestry match
    # leaves the argument None and the resolution byte-identical.
    from ..run_resolver import process_session_run
    named = (run or "").strip() or process_session_run(surface.root)
    store, run_id, err = _run_scoped_store(surface, named or None)
    if err:
        return {"available": False, "reason": "ambiguous-run", "run": None,
                "criteria": [], "note": err}
    if run_id is None:
        return {"available": False, "reason": "no-run", "run": None,
                "criteria": [],
                "note": localize_commands(NO_TRACKED_RUN_RECOVERY, surface.root)}
    # D5's distinction, carried onto this surface: "no spec" and "a spec that cannot be read" are
    # different facts with different remedies. Collapsing them would send a caller to rewrite a spec
    # they already have while the real fault (a torn write, a hand-edit) goes uninvestigated.
    from ..engine import spec_history as SH
    current = SH.current_version(store)
    if list_versions:
        rows = SH.spec_versions(store, run_id)
        return {"available": bool(rows), "run": run_id, "current_version": current,
                "versions": rows, "criteria": [],
                **({} if rows else {"reason": "no-spec", "note": localize_commands(NO_SPEC_RECOVERY, surface.root)})}
    if version and version != current:
        row = SH.spec_at_version(store, run_id, int(version))
        spec, malformed = row["spec"], row["malformed"]
        if spec is None and not malformed:
            return {"available": False, "reason": "no-such-version", "run": run_id,
                    "version": int(version), "current_version": current, "criteria": [],
                    "note": (f"this run has no spec v{version} (current is v{current}); call "
                             f"with list_versions=true to see what exists")}
        shown = int(version)
    else:
        spec, malformed = read_emitted_spec(store)
        shown = current
    if malformed:
        return {"available": False, "reason": "malformed", "run": run_id,
                "criteria": [],
                "note": localize_commands(SPEC_MALFORMED_MESSAGE, surface.root)}
    if spec is None:
        return {"available": False, "reason": "no-spec", "run": run_id,
                "criteria": [],
                "note": localize_commands(NO_SPEC_RECOVERY, surface.root)}
    out: Dict[str, Any] = {
        "available": True, "run": run_id, "version": shown or 1, "current_version": current,
        "superseded": bool(shown and shown != current), "title": spec.title,
        "approach": spec.approach, "domains": list(spec.domains),
        "criteria": [c.to_dict() for c in spec.criteria],     # SPEC-ANCHOR: anchors when set
    }
    # 0.0.25 Lane D — the domain skills each stage LOADS for this spec (the neutral twin of the
    # per-turn routing lines): a harness without hooks reads the same answer here.
    from ..domains import LOADING_STAGES, UnknownDomain, skills_for_stage
    try:
        out["domain_skills"] = {st: list(skills_for_stage(spec.domains, st)) for st in LOADING_STAGES}
    except UnknownDomain as exc:          # a stored spec's value is refused, the fix named (S0)
        out["domain_skills"] = {"refused": str(exc)}
    if spec.scope is not None:
        out["scope"] = spec.scope.to_dict()
    out["block"] = LazyRender(lambda: _render_spec_show(spec, shown, current))
    return apply_response_format(response_format, out)


def _render_spec_show(spec: Any, version: int = 0, current: int = 0) -> str:
    """The human view — the SAME lines `cmd_spec_show` prints, in the same order (title, version,
    approach, domains, then each AC). Built lazily, so `concise` never pays for the string it drops."""
    from ..cli_commands.spec import _version_line
    lines = [f"spec: {spec.title}", _version_line(version, current)]
    if spec.approach:
        lines.append(f"approach: {spec.approach}")
    if spec.domains:
        lines.append(f"domains: {', '.join(spec.domains)}")
        from ..domains import domain_routing_line
        routing = domain_routing_line(spec.domains)
        if routing:
            lines.append(routing)
    for c in spec.criteria:
        lines.append(f"  {c.id}: {c.text}")
    from ..engine.spec_anchor import ac_anchor_lines
    lines.extend(f"  → {ln}" for ln in ac_anchor_lines(spec))       # SPEC-ANCHOR S2
    return "\n".join(lines)


# --------------------------------------------------------------------------------------
# The 6r REVIEW LOOP, in-harness (REVIEW-FIX.R3) — the read AND the record halves.
#
# The loop's persisted truth is ONE record: the `review_verdict` progress event, written by
# `progress_events.record_review_verdict` and read by `latest_review_verdict` /
# `ship_review_gate` (run-keyed since R1, freshness-bounded since R2). Until this stage the ONLY
# way to reach either half was `mokata progress record-review` / `review-status` — so the harness
# had to shell out for the one piece of evidence that decides whether a change may ship. These
# two tools are that same seam, exposed in-harness: SAME resolution, SAME event on disk, SAME
# gate verdicts. Neither adds a store, and neither adds a second answer.
#
# TRUST POSTURE (grounded, deliberately UNCHANGED from the CLI): recording a verdict is
# OBSERVABILITY tier — append-only + UNGATED, the same tier as `mokata progress mark` and the
# audit ledger — so `review_record` is a registered READ-kind tool with NO `approve`/`proposal_id`
# and no WriteGate, exactly as `mokata progress record-review` has no TTY confirm. That is the
# `session_save` (SS.S0) precedent, and it is the honest one: the CLI half writes this event
# ungated today, and giving the harness half a stricter gate would make the SAME truth source
# reachable under two different postures — the very inconsistency R3 exists to kill. It stays
# safe because the record is not what a gate TRUSTS: `ship_review_gate` re-derives everything
# that matters (whose run, how old, passed or not), and a verdict it cannot key to a run
# satisfies nothing at all.
# --------------------------------------------------------------------------------------
# SHIP'S REVIEW GATE. The four blocking answers are the CLI's, verbatim, from the same
# `ship_review_gate`: no run resolved, STALE verdict (older than `settings.review.verdict_max_age_hours`,
# default 24), UNREADABLE log (`readable:false`), or no verdict (`readable:true, present:false`).
# REVIEW-FIX.R4: a read that RAISES is a different fact from "review hasn't run" and says so. The tool
# NEVER returns the verdict's `findings` text (it can quote project content). SL.S3 `caught`, D4 `observed`.
@_tool("review_status", "read", group="pipeline")
def review_status(path: _Path = ".", run: tool_common._Run = "",
                  response_format: _Format = "concise") -> Dict[str, Any]:
    """Read the persisted review verdict ship will check: did the closing review run, pass, and block shipping?

Evidence on disk, not conversation memory. Blocks when no run resolves, the verdict is stale (older
than `settings.review.verdict_max_age_hours`, default 24) or unreadable, or none was recorded. An
inline pass does not block but is flagged. Never returns the findings text. Read-only.

Returns: `run`, `present`, `readable`, `passed`, `independent`, `blocks`, `recorded_at`, `message`,
`unblock`, `caught`; `detailed` adds `block`.
Errors: refused (invalid_input) for an unknown `response_format`.
    """
    from ..progress_events import (FAULT_UNKNOWN, _resolve_verdict_run,
                                   latest_review_verdict_event, review_log_path,
                                   review_read_error_message, review_read_error_unblock,
                                   ship_review_gate)
    surface = _surface(path)
    try:
        # Resolution through the CLI's own seam — `_resolve_verdict_run` IS what
        # `ship_review_gate(run_id=None)` calls for itself, so this is not a second resolution
        # path, it is the same one made visible: the gate returns a verdict, not the key it used,
        # and this answer must be able to NAME the run it judged. (When nothing resolves, the gate
        # asks again and gets the same None — a deterministic, local repeat on the block path
        # only, which is cheaper than teaching the gate a second return shape.)
        run_id = (run or "").strip() or _resolve_verdict_run(surface)
        gate = ship_review_gate(surface, run_id=run_id)
        # The stamp, read only when there IS a verdict — a second bounded backward scan on the
        # present path only, never on the degrade paths (P11).
        event = latest_review_verdict_event(surface, run_id=run_id) if gate.present else None
    except Exception:                        # noqa: BLE001
        # Degrade-clean, and FAIL-CLOSED in the same direction the CLI degrades. REVIEW-FIX.R4 —
        # this no longer claims "review hasn't run": the read RAISED, which is a different fact
        # with a different remedy, and it now says so (`readable: false`) in the same sentence the
        # CLI's twin handler prints, from the same builder. The two surfaces moved together, which
        # is what R3 left this blurred FOR. `{exc}` stays out of the message — R3's secret-safety
        # bar, now the CLI's too.
        swallowed()
        err_path = review_log_path(surface)
        degraded: Dict[str, Any] = {
            "run": None, "present": False, "readable": False, "passed": False,
            "independent": False, "blocks": True, "recorded_at": None,
            "message": review_read_error_message(FAULT_UNKNOWN, err_path),
            "unblock": review_read_error_unblock(err_path),
        }
        degraded["block"] = LazyRender(
            lambda: _render_review_line(degraded["message"], degraded["unblock"]))
        return apply_response_format(response_format, degraded)
    ts = event.get("ts") if isinstance(event, dict) else None
    out: Dict[str, Any] = {
        "run": run_id, "present": gate.present, "readable": gate.readable,
        "passed": gate.passed, "independent": gate.independent, "blocks": gate.blocks,
        "recorded_at": ts if isinstance(ts, str) and ts else None,
        "message": gate.message, "unblock": gate.unblock,
    }
    # D4 — for an independent pass: was a subagent of this run SEEN to finish (True), only claimed
    # (False), or not recorded (None)? Informational: the gate's decision above does not read it.
    out["observed"] = gate.observed
    out["caught"] = _caught_figures(surface, run_id)
    out["whole_code"] = _whole_code(surface, run_id)
    out["block"] = LazyRender(lambda: _render_review_status(gate))
    return apply_response_format(response_format, out)


def _caught_figures(surface: Any, run_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """SL.S3 (0.0.22 C2) — what review caught vs what the loop caught: for this run, and summed over
    every MEASURED run. `rate` is None when unmeasured or when nothing was caught — never a 0 that
    nobody counted. None when the figures cannot be read (the verdict above still stands)."""
    try:
        from ..progress_events import review_yield, review_yield_all

        def _d(y: Any) -> Dict[str, Any]:
            return {"in_loop": y.in_loop, "at_review": y.at_review, "measured": y.measured,
                    "rate": y.rate, "line": y.line()}
        return {"run": _d(review_yield(surface, run_id)), "all_runs": _d(review_yield_all(surface))}
    except Exception:  # noqa: BLE001 — informational; never turns a status read into a failure
        swallowed()
        return None


def _whole_code(surface: Any, run_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """0.0.31 S3 — the whole-code pass: `brief` (spawn the reviewer with exactly this), `tier`,
    `note`, `references` (the pass texts the pack says to load), `record` and `line` (what ship
    prints beside its review line; never a block). None when it cannot be read."""
    try:
        from ..independent_pass import status, whole_code_mode
        return status(surface.root, run_id, whole_code_mode(surface))
    except (MokataError, OSError, ValueError):   # informational; the verdict beside it stands
        return None


def _render_review_status(gate: Any) -> str:
    """The human view — the SAME single line `mokata progress review-status` prints (the gate
    message, plus its unblock remedy when it blocks). Built lazily, so concise never pays for it."""
    return _render_review_line(gate.message, gate.unblock)


def _render_review_line(message: str, unblock: str) -> str:
    """The CLI's one-line composition, from message + remedy. Split out at REVIEW-FIX.R4 so the
    DEGRADE answer — which has no `ReviewGate` to render, because building one is what failed —
    renders identically to every other answer instead of losing its `detailed` view."""
    return message + (f"  → to unblock: {unblock}" if unblock else "")


# TRUST POSTURE (grounded, unchanged from the CLI): recording a verdict is observability tier —
# append-only and UNGATED like `mokata progress mark` and the audit ledger — so this is a READ-kind tool
# with no proposal and no WriteGate (the `session_save` precedent). It stays safe because the record is
# not what a gate TRUSTS: `ship_review_gate` re-derives whose run, how old, passed or not.
# 0.0.28 I2: the CLI's mutually-exclusive passed/failed pair is ONE required `outcome`. A caller fault
# (bad `blocking`, or a verdict contradicting its Blocking count) raises `ValidationError`; the
# `status:"error"` below is the genuine record-write failure. REVIEW-FIX.R4: a failed record is LOUD
# (`recorded:false`, `satisfies_gate:false`, the CLI's sentence); a run-less record satisfies nothing.
# SL.S3: omitted `blocking` keeps the caught-at-review rate "not measured", never zero.
@_tool("review_record", "read", group="pipeline")
def review_record(path: _Path = ".", *,
                  outcome: Annotated[Literal["passed", "failed"], Field(
                      description="The review's conclusion, e.g. `outcome=\"passed\"`.")],
                  independent: Annotated[bool, Field(description="True when the review ran as a "
                                                     "fresh-context subagent (default false: inline)."
                                                     )] = False,
                  findings: Annotated[str, Field(description="Optional count or summary stored with "
                                                 "the verdict (default: none).")] = "",
                  run: tool_common._Run = "",
                  blocking: Annotated[Optional[int], Field(
                      description="How many Blocking findings the review raised (0 if none); "
                                  "omit if not counted.")] = None) -> Dict[str, Any]:
    """Record the closing review's verdict; ship accepts only this as evidence the review ran.

Call once, at the end of /mokata:review: `review_record(outcome="passed")` or `outcome="failed"`.
Append-only and ungated. `independent` marks a fresh-context subagent review; `blocking` is the
count of Blocking findings and must agree with the outcome. A verdict with no resolvable run
satisfies nothing, and says so.

Returns: `recorded`, `run`, `passed`, `independent`, `recorded_at`, `message`; `satisfies_gate: false` if run-less.
Errors: refused (invalid_input) for a bad `outcome` or a `blocking` that contradicts it; `error` if the write failed.
    """
    from ..cli_commands.runviews import (review_record_failed_line, review_recorded_line,
                                         review_runless_line)
    from ..progress_events import _CURRENT_RUN, record_review_verdict
    validate_enum(outcome, ("passed", "failed"), "outcome")
    passed = outcome == "passed"
    if blocking is not None and (isinstance(blocking, bool) or not isinstance(blocking, int)
                                 or blocking < 0):
        raise ValidationError("blocking", "must be a whole number of Blocking findings (0 or more)")
    from ..progress_events import ReviewLoopCapped, ReviewPageFloor, verdict_contradiction
    if verdict_contradiction(passed, blocking):
        raise ValidationError(
            "blocking", "contradicts `outcome`: a passed review cannot have Blocking findings, "
                        "and a failed one must name at least one; nothing was recorded")
    surface = _surface(path)
    try:
        event = record_review_verdict(surface, passed=passed, independent=independent,
                                      findings=findings or None, blocking=blocking,
                                      run_id=(run or "").strip() or _CURRENT_RUN,
                                      tree_root=path)
    except ReviewPageFloor as exc:
        # 0.0.31 S3 — the whole-code page's kept High + Med is a FLOOR on `blocking`: a caller's
        # smaller count, or a pass beside it, is a caller fault, refused with nothing recorded.
        raise ValidationError("blocking", f"{exc}; nothing was recorded") from exc
    except ReviewLoopCapped as exc:
        # R4 — not a recording FAULT: the loop is over its cap and round six escalates. Nothing was
        # recorded, on purpose; the message is the escalation the review skill relays to the human.
        return {"recorded": False, "status": "escalate", "run": None, "satisfies_gate": False,
                "reason": str(exc), "message": str(exc),
                "hint": "stop the review/fix loop and hand it to the human."}
    except Exception as exc:                 # noqa: BLE001
        # Same posture as the CLI's record path: a recording failure is REPORTED, not raised — the
        # review skill must never break on the act of writing down its own verdict. REVIEW-FIX.R4
        # made that report LOUD on BOTH surfaces: the CLI now exits non-zero, and this answer now
        # carries the same sentence (one builder) plus the CONSEQUENCE the caller must act on —
        # `satisfies_gate: false`, the same key a run-less record uses to say "this proves nothing".
        swallowed()
        return {"recorded": False, "status": "error", "run": None, "satisfies_gate": False,
                "reason": f"could not record the verdict ({exc})",
                "message": review_record_failed_line(exc),
                "hint": "retry, or record it from the terminal with `mokata progress "
                        "record-review --passed|--failed --run <run id>`."}
    verdict = outcome
    kind = "independent" if independent else "inline"
    rid = event.get("run_id")
    out: Dict[str, Any] = {
        "recorded": True, "status": "recorded", "run": rid or None,
        "passed": bool(passed), "independent": bool(independent),
        "recorded_at": event.get("ts"),
        # The SAME sentence the CLI prints, from the same builder — one truth source, one wording.
        "message": (review_recorded_line(verdict, kind, rid) if rid
                    else review_runless_line(verdict, kind)),
    }
    if not rid:
        out["satisfies_gate"] = False
    return out
