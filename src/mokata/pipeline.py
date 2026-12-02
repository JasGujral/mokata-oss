"""L2 — mid-pipeline entry/exit ("from between").

You can enter the spine's pipeline at any phase and stop after it. The gates of the
phases you actually run all apply (never silently skipped); the phases upstream of your
entry are NOT forced, and their gates are NOT applied — but the skip is reported
explicitly, so nothing is hidden.

Built on the existing `PIPELINE_PHASES` (from the brainstorm/engine layer) — there is no
parallel phase list. Each gated phase reuses the same `Gate` type as the skills registry.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from .brainstorm import PIPELINE_PHASES
from .skills import Gate
from .errors import MokataError

# Which phases carry a gate (the others are UNGATED). Reuses the same Gate type as the skill
# registry so a phase-gate and a command-gate are one concept.
#
# NAMING (0.0.23 D3, GATE-HAS-NO-ENFORCEMENT-LADDER): this comment used to call these "advisory",
# i.e. *advisory* meaning UNGATED. Once `Gate` carries an enforcement ladder, *advisory* is a LEVEL
# a gate is evaluated at (it runs and ledgers what it would have blocked) — the opposite of a phase
# with no gate at all. The ruled resolution: the enforcement meaning wins; a phase with no gate is
# *ungated*. Every gate below declares its level; all four were walls before the ladder and stay
# HARD (pinned by test_d3_*).
PHASE_GATES: Dict[str, Gate] = {
    "brainstorm": Gate(
        "approach-approval",
        "HARD-GATE: no spec until exactly one approach is explicitly approved.",
        "human", enforcement="hard"),
    "refine": Gate(
        "refinement-approval",
        "HARD-GATE: no spec until the user explicitly approves a scoped set of "
        "refinements; the approved set hands off to the existing spec skill.",
        "human", enforcement="hard"),
    "completeness_gate": Gate(
        "completeness",
        "Provable-completeness blocker: every acceptance criterion maps to a test "
        "before anything is emitted.",
        "check", enforcement="hard"),
    "emit": Gate(
        "emit-approval",
        "Emitting a spec waits for your confirmation or approval.",
        "human", enforcement="hard"),
}

# Front-end phases are alternative entry points that GATE and then hand off into the linear
# pipeline (they are not members of the linear 7-phase sequence). `brainstorm` is in the
# sequence; `refine` (Stage 26) runs standalone and hands to `spec`. ENTRY_PHASES is the
# set of valid `mokata enter` start phases.
FRONT_END_PHASES = ("brainstorm", "refine")
ENTRY_PHASES = ("refine",) + tuple(PIPELINE_PHASES)


class PhaseError(MokataError):
    pass


def decide_phase_gate(phase: str, check_passed: bool, *, reason: str = "", ledger: Any = None,
                      override: Optional[Callable[[Any], bool]] = None, actor: str = "agent",
                      artifacts: Any = None, tested: Any = None):
    """0.0.23 D3 — the ONE way a phase-gate's raw check result becomes a verdict: the phase's
    `Gate` is decided by `govern/enforce.py:decide_gate` (the rule Sentinel — most-restrictive-wins,
    fail-closed), never by a parallel evaluator here. Returns a `GateDecision`. A phase with no gate
    is a `PhaseError` — an ungated phase has no verdict to decide."""
    gate = PHASE_GATES.get(phase)
    if gate is None:
        raise PhaseError(f"phase '{phase}' is ungated — there is no gate verdict to decide")
    from .govern.enforce import decide_gate      # lazy: keep `pipeline`'s import surface cheap
    return decide_gate(gate, check_passed, reason=reason, ledger=ledger, override=override,
                       actor=actor, artifacts=artifacts, tested=tested)


@dataclass
class PipelinePlan:
    start: str
    stop: str
    phases_run: List[str] = field(default_factory=list)
    gates_applied: List[Gate] = field(default_factory=list)
    skipped_upstream: List[str] = field(default_factory=list)
    skipped_downstream: List[str] = field(default_factory=list)


def plan_entry(start: str, stop: Optional[str] = None) -> PipelinePlan:
    """Plan entering the pipeline at `start`, stopping after `stop` (default: just
    `start`). Applies only the run phases' gates; reports skipped phases explicitly."""
    phases = list(PIPELINE_PHASES)

    # A standalone front-end (refine) isn't a member of the linear sequence: it runs alone,
    # applies its own HARD-GATE, then hands off to the pipeline (which is all "downstream").
    if start in FRONT_END_PHASES and start not in phases:
        if stop is not None and stop != start:
            raise PhaseError(
                f"'{start}' is a front-end phase that runs standalone and hands off to "
                f"`spec`; it takes no --to target")
        return PipelinePlan(
            start=start, stop=start, phases_run=[start],
            gates_applied=[PHASE_GATES[start]] if start in PHASE_GATES else [],
            skipped_upstream=[], skipped_downstream=phases)

    if start not in phases:
        raise PhaseError(f"unknown phase '{start}'; one of {phases}")
    stop = stop if stop is not None else start
    if stop not in phases:
        raise PhaseError(f"unknown phase '{stop}'; one of {phases}")
    i, j = phases.index(start), phases.index(stop)
    if j < i:
        raise PhaseError(
            f"stop phase '{stop}' comes before start phase '{start}'"
        )

    run = phases[i:j + 1]
    return PipelinePlan(
        start=start,
        stop=stop,
        phases_run=run,
        gates_applied=[PHASE_GATES[p] for p in run if p in PHASE_GATES],
        skipped_upstream=phases[:i],
        skipped_downstream=phases[j + 1:],
    )


def render_entry(plan: PipelinePlan) -> str:
    lines = [
        f"# mokata · pipeline entry: {plan.start}"
        + (f" → {plan.stop}" if plan.stop != plan.start else ""),
        "",
        "Phases to run (each applies its own gate):",
    ]
    for p in plan.phases_run:
        gate = PHASE_GATES.get(p)
        if gate:
            lines.append(f"  - {p}  [gate: {gate.id} ({gate.kind}, {gate.enforcement})] — "
                         f"{gate.description}")
        else:
            lines.append(f"  - {p}  (ungated)")
    if plan.skipped_upstream:
        lines += [
            "",
            "Skipped upstream (NOT run, NOT forced — their gates do not apply):",
            "  " + ", ".join(plan.skipped_upstream),
        ]
    if plan.skipped_downstream:
        lines += ["", "Not reached (after your stop):",
                  "  " + ", ".join(plan.skipped_downstream)]
    return "\n".join(lines) + "\n"
