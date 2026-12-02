"""mokata spec & correctness engine (Part D, completion) — D2/D3/D4.

Finishes the 7-phase pipeline so a spec cannot ship incomplete:
  - D3 AC-mapper: statically map each acceptance criterion to a test (traceability).
  - D4 pre-mortem + probes: derive adversarial risk probes from the approved approach.
  - D2 completeness gate: block emit until every AC maps to a test; reads the brainstorm
    handoff; wired as the existing `completeness_gate` phase's executable check.

LAZY BY DESIGN (0.0.30 G3, `HOOK-PROMPT-DARWIN-CI-NO-HEADROOM`) — the `mokata.knowledge` door. Every
name below is importable from ``mokata.engine`` exactly as before; the submodule that defines it is
imported on FIRST USE (PEP 562 ``__getattr__``) instead of when the package loads. The per-turn prompt
hook in a session bound to a run needs ``engine.live_evidence`` and ``engine.spec_anchor``; importing
either ran this file, which imported every engine submodule (131 dataclasses): 16.3 ms of the bound
hook's ~68 ms on a Mac, measured (``0030-evidence/G/engine_lazy_probe.out.txt``). The eager import list
stays VERBATIM under ``TYPE_CHECKING`` for type checkers and the repo's AST walkers;
``tests/test_hb_hook_budget.py`` pins that list, ``_EXPORTS`` and ``__all__`` together, and
``tests/test_g_prompt_hook_imports.py`` pins what the prompt hook loads. Nothing here has an import-time
side effect (no registration): the eager form only imported.
"""

from typing import TYPE_CHECKING, Any, Dict, Tuple

if TYPE_CHECKING:  # the eager list, for static readers only — see the module docstring
    from .acmapper import ACMapping, MapResult, map_acceptance_criteria, scan_tests
    from .compliance import ComplianceFinding, ComplianceResult, FeatureRef, spec_compliance_review
    from .completeness import (
        COMPLETENESS_PHASE,
        PHASE_GATE_CHECKS,
        GateResult,
        run_completeness_gate,
    )
    from .phases import (
        Analysis,
        PhaseContext,
        PhaseRecord,
        PipelineRun,
        Strawman,
        run_pipeline,
    )
    from .premortem import PreMortemResult, Probe, derive_probes, pre_mortem
    from .preview import Preview, PreviewItem, preview_pipeline
    from .spec import AcceptanceCriterion, Spec, TestRef
    from .ship import (
        LANDING_OPTIONS,
        FinishDecision,
        build_finish_summary,
        record_finish_decision,
    )
    from .spec_gate import (
        SPEC_PERSISTED_GATE_ID,
        SPEC_PERSISTED_MESSAGE,
        SPEC_STATE_KEY,
        SpecGateResult,
        check_spec_persisted,
        load_emitted_spec,
    )
    from .spec_awareness import (
        SPEC_CONFLICT_KIND,
        SPEC_CORPUS_KEY,
        ChangeSet,
        GuardOutcome,
        SpecAwarenessReport,
        SpecConflict,
        check_change,
        expand_touch_set,
        guard_change,
        load_decisions,
        load_spec_corpus,
    )

#: public name -> (submodule, attribute). Resolved on first access by `__getattr__` below.
_EXPORTS: Dict[str, Tuple[str, str]] = {
    "ACMapping": ("acmapper", "ACMapping"),
    "MapResult": ("acmapper", "MapResult"),
    "map_acceptance_criteria": ("acmapper", "map_acceptance_criteria"),
    "scan_tests": ("acmapper", "scan_tests"),
    "ComplianceFinding": ("compliance", "ComplianceFinding"),
    "ComplianceResult": ("compliance", "ComplianceResult"),
    "FeatureRef": ("compliance", "FeatureRef"),
    "spec_compliance_review": ("compliance", "spec_compliance_review"),
    "COMPLETENESS_PHASE": ("completeness", "COMPLETENESS_PHASE"),
    "PHASE_GATE_CHECKS": ("completeness", "PHASE_GATE_CHECKS"),
    "GateResult": ("completeness", "GateResult"),
    "run_completeness_gate": ("completeness", "run_completeness_gate"),
    "Analysis": ("phases", "Analysis"),
    "PhaseContext": ("phases", "PhaseContext"),
    "PhaseRecord": ("phases", "PhaseRecord"),
    "PipelineRun": ("phases", "PipelineRun"),
    "Strawman": ("phases", "Strawman"),
    "run_pipeline": ("phases", "run_pipeline"),
    "PreMortemResult": ("premortem", "PreMortemResult"),
    "Probe": ("premortem", "Probe"),
    "derive_probes": ("premortem", "derive_probes"),
    "pre_mortem": ("premortem", "pre_mortem"),
    "Preview": ("preview", "Preview"),
    "PreviewItem": ("preview", "PreviewItem"),
    "preview_pipeline": ("preview", "preview_pipeline"),
    "AcceptanceCriterion": ("spec", "AcceptanceCriterion"),
    "Spec": ("spec", "Spec"),
    "TestRef": ("spec", "TestRef"),
    "LANDING_OPTIONS": ("ship", "LANDING_OPTIONS"),
    "FinishDecision": ("ship", "FinishDecision"),
    "build_finish_summary": ("ship", "build_finish_summary"),
    "record_finish_decision": ("ship", "record_finish_decision"),
    "SPEC_PERSISTED_GATE_ID": ("spec_gate", "SPEC_PERSISTED_GATE_ID"),
    "SPEC_PERSISTED_MESSAGE": ("spec_gate", "SPEC_PERSISTED_MESSAGE"),
    "SPEC_STATE_KEY": ("spec_gate", "SPEC_STATE_KEY"),
    "SpecGateResult": ("spec_gate", "SpecGateResult"),
    "check_spec_persisted": ("spec_gate", "check_spec_persisted"),
    "load_emitted_spec": ("spec_gate", "load_emitted_spec"),
    "SPEC_CONFLICT_KIND": ("spec_awareness", "SPEC_CONFLICT_KIND"),
    "SPEC_CORPUS_KEY": ("spec_awareness", "SPEC_CORPUS_KEY"),
    "ChangeSet": ("spec_awareness", "ChangeSet"),
    "GuardOutcome": ("spec_awareness", "GuardOutcome"),
    "SpecAwarenessReport": ("spec_awareness", "SpecAwarenessReport"),
    "SpecConflict": ("spec_awareness", "SpecConflict"),
    "check_change": ("spec_awareness", "check_change"),
    "expand_touch_set": ("spec_awareness", "expand_touch_set"),
    "guard_change": ("spec_awareness", "guard_change"),
    "load_decisions": ("spec_awareness", "load_decisions"),
    "load_spec_corpus": ("spec_awareness", "load_spec_corpus"),
}


def __getattr__(name: str) -> Any:
    """PEP 562: import the defining submodule on first use and cache the name on the package."""
    from importlib import import_module
    if name not in _EXPORTS and not name.startswith("__"):
        # a SUBMODULE reached as an attribute (`pkg.sub` after `import pkg`): the eager form
        # imported it as a side effect, so it is imported here — anything else is a real miss
        try:
            return import_module(f".{name}", __name__)
        except ModuleNotFoundError as exc:
            if exc.name != f"{__name__}.{name}":
                raise
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    sub, attr = _EXPORTS[name]
    value = getattr(import_module(f".{sub}", __name__), attr)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(_EXPORTS))


__all__ = [
    "AcceptanceCriterion",
    "Spec",
    "TestRef",
    "ACMapping",
    "MapResult",
    "map_acceptance_criteria",
    "scan_tests",
    "Probe",
    "PreMortemResult",
    "derive_probes",
    "pre_mortem",
    "GateResult",
    "run_completeness_gate",
    "PHASE_GATE_CHECKS",
    "COMPLETENESS_PHASE",
    # D1 — full pipeline
    "Analysis",
    "Strawman",
    "PhaseContext",
    "PhaseRecord",
    "PipelineRun",
    "run_pipeline",
    # D5 — spec compliance
    "FeatureRef",
    "ComplianceFinding",
    "ComplianceResult",
    "spec_compliance_review",
    # E7 — dry-run preview
    "Preview",
    "PreviewItem",
    "preview_pipeline",
    # Stage 32 — spec-persisted precondition
    "check_spec_persisted",
    "load_emitted_spec",
    "SpecGateResult",
    "SPEC_PERSISTED_GATE_ID",
    "SPEC_PERSISTED_MESSAGE",
    "SPEC_STATE_KEY",
    # Stage 34 — the ship landing decision. REVIEW-FIX.R3 deleted `check_ship_readiness` +
    # `ShipReadiness`: the ONE ship-gating review truth is the persisted `review_verdict`
    # progress event (`progress_events.ship_review_gate`), never a caller-supplied boolean.
    "record_finish_decision",
    "build_finish_summary",
    "FinishDecision",
    "LANDING_OPTIONS",
    # Stage 37 — spec-awareness / regression guard
    "ChangeSet",
    "SpecConflict",
    "SpecAwarenessReport",
    "GuardOutcome",
    "check_change",
    "guard_change",
    "expand_touch_set",
    "load_spec_corpus",
    "load_decisions",
    "SPEC_CORPUS_KEY",
    "SPEC_CONFLICT_KIND",
]
