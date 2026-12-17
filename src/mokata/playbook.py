"""Stage 9 — the full v1 integration playbook.

Drives ONE real story end-to-end through the actual pipeline, reusing every prior stage —
no new engine logic, only orchestration:

  brainstorm (approve an approach, persisted)        [D6/D7]
    -> spec emit BLOCKED by the completeness gate     [D2/D3]  (until ACs map to tests)
    -> tests recorded RED                             [E1]
    -> implement allowed only after RED               [E1]
    -> review (two-stage) via the chosen exec mode    [E3/E8]
  with the knowledge layer + memory active            [B/C]
  every step logged to the audit ledger               [I3]

Runs on any profile and in either execution mode; parallel degrades to sequential when no
subagent runner is supplied (degrade-safe).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from .brainstorm import Approach, BrainstormSession, ground, persist_approach
from .engine import AcceptanceCriterion, Spec, TestRef, run_completeness_gate
from .execmode import SEQUENTIAL, ExecutionChoice, Task, run_tasks, two_stage_review
from .govern import (
    AuditLedger,
    OutputDensity,
    RedBeforeGreenError,
    TddGuard,
    density_enabled,
)
from .knowledge import KnowledgeLayer
from .memory import DECISION, MemoryItem, MemoryStore

# The sample story the playbook proves the pipeline on.
STORY = {
    "topic": "add a slugify helper",
    "question": "Should slugify preserve unicode or be ASCII-only?",
    "answer": "ASCII-only, lowercased, hyphen-separated",
    "approaches": [
        {"name": "regex", "summary": "strip non-alphanumerics with a regex",
         "pros": ["tiny", "no dependency"], "cons": ["unicode edge cases"]},
        {"name": "library", "summary": "use a slug library",
         "pros": ["robust unicode"], "cons": ["adds a dependency"]},
    ],
    "chosen": "regex",
    "title": "slugify",
    "acs": [("AC-1", "lowercases and hyphenates words"),
            ("AC-2", "strips punctuation")],
    "tests": [{"name": "test_lowercase_hyphenate", "acs": ["AC-1"]},
              {"name": "test_strips_punctuation", "acs": ["AC-2"]}],
}

# The checks that must hold on every profile/mode for the run to pass.
_REQUIRED = ("brainstorm_approved", "gate_blocked_initially", "gate_passed_after_tests",
             "red_before_green", "review_passed", "knowledge_used", "within_budget")


@dataclass
class PlaybookResult:
    profile: str
    exec_mode: str
    checks: Dict[str, Any] = field(default_factory=dict)
    degraded: bool = False
    ledger_count: int = 0

    @property
    def ok(self) -> bool:
        for k in _REQUIRED:
            v = self.checks.get(k)
            if v is True:
                continue
            # B3-rider — an honestly-simulated exec (no runner) reports review_passed="simulated";
            # that is not a pipeline failure, so it does not fail the smoke.
            if k == "review_passed" and v == "simulated":
                continue
            return False
        if self.checks.get("memory_enabled"):
            return self.checks.get("memory_written") is True
        return True

    def render(self) -> str:
        head = (f"mokata v1 playbook — profile '{self.profile}', mode '{self.exec_mode}'"
                + (" (degraded -> sequential)" if self.degraded else ""))
        lines = [head]
        for key, val in self.checks.items():
            if isinstance(val, bool):
                lines.append(f"  [{'PASS' if val else 'FAIL'}] {key}")
            else:
                lines.append(f"  [info] {key} = {val}")
        lines.append(f"  ledger entries: {self.ledger_count}")
        lines.append("  RESULT: " + ("PASS" if self.ok else "FAIL"))
        return "\n".join(lines)


def _model_router(manifest: Any):
    """A ModelRouter when settings.execution.model_routing is enabled, else None (E4 is
    off by default — no routing on a normal run)."""
    execu = manifest.setting("execution", {}) or {}
    if not execu.get("model_routing", False):
        return None
    from .execmode.routing import ModelRouter
    return ModelRouter()


def _worktrees(surface: Any, ledger: Any):
    """A WorktreeManager when settings.execution.worktrees is enabled, else None (Stage 51
    is OFF by default; degrade-clean to in-place). Isolates parallel/fanout tasks."""
    execu = surface.manifest.setting("execution", {}) or {}
    if not execu.get("worktrees", False):
        return None
    from .worktree import WorktreeManager
    return WorktreeManager(surface.root, ledger=ledger)


def run_playbook(surface: Any, exec_choice: Optional[ExecutionChoice] = None,
                 runner: Any = None, dense: bool = False) -> PlaybookResult:
    # 0.0.31 X1 (SX-7) — the self-test makes a run of its own, so it finishes it (`discarded`)
    # whatever happens: an unfinished self-test run is debris every later briefing counts.
    try:
        exec_choice = exec_choice or ExecutionChoice(SEQUENTIAL)
        led = AuditLedger.from_mokata_dir(surface.mokata_dir)
        # F4: output-density on the handback path. Gated by the manifest toggle
        # (settings.governance.output_density, ON by default since 0.0.22 D3) OR forced on via --dense.
        # An OutputDensity(False) is a pass-through no-op, so this is degrade-clean.
        density = OutputDensity(dense or density_enabled(surface.manifest))
        # E4: per-task model routing on the isolated/parallel path. OFF by default — wired only
        # when settings.execution.model_routing is set, so a normal run is exactly as before
        # (no router => no routing, no escalation). Degrade-clean.
        router = _model_router(surface.manifest)
        # Stage 51: throwaway git-worktree isolation for parallel/fanout tasks. OFF by default
        # (settings.execution.worktrees); degrade-clean to in-place when off / not a git repo.
        worktrees = _worktrees(surface, led)
        checks: Dict[str, Any] = {}

        # 1) Brainstorm — explore, approve one approach, persist it (D6/D7).
        session = BrainstormSession(STORY["topic"], grounding=ground(surface.router))
        session.ask(STORY["question"])
        session.answer(STORY["answer"])
        session.propose_approaches([Approach(**a) for a in STORY["approaches"]])
        # TM.S11a — both pre-spec decision lenses BEFORE approval (the P21 hard-gate). Lens 1 (blast
        # radius) is computed over the wired knowledge layer + memory (degrade-clean when absent);
        # Lens 2 (architectural fit) is the golden-path's own honest verdict (this is a self-test).
        from .brainstorm_impact import DesignFitVerdict, FITS
        # D5 — the real raisers behind a knowledge/memory build + read: a half-installed package or a
        # missing optional extra (ImportError), the local files under `.mokata/` (OSError), and the
        # SQLite floor itself (sqlite3.Error — locked/corrupt DB). Both lenses are DEGRADE-CLEAN by
        # design (an absent layer contributes no blast-radius; an empty memory list contributes no
        # prior decisions), and this is the golden-path SELF-TEST, whose whole job is to run honestly
        # on a repo that may have neither wired.
        try:
            from .knowledge import KnowledgeLayer
            _layer = KnowledgeLayer.from_surface(surface)
        except (ImportError, OSError, sqlite3.Error):
            _layer = None
        try:
            from .memory import MemoryStore
            _mem_store = MemoryStore.from_surface(surface)
            _mem_items = _mem_store.peek_active()
        except (ImportError, OSError, sqlite3.Error):
            _mem_store = None
            _mem_items = []
        session.assess_impacts(layer=_layer, memory_items=_mem_items)
        for _a in session.approaches:
            session.record_design_fit(_a.name, DesignFitVerdict(_a.name, FITS, [],
                                      rationale="golden-path self-test approach"))
        # GR-PA — the prior-art bound step RUNS before approval (a step-RAN check, not a graph-quality
        # gate). The golden path performs the mandatory step honestly: since GR-PA-WIRE, the emit surface
        # refuses an approval whose prior-art step was skipped, so a playbook that skipped it would fail
        # its own spec-emit. Degrade-clean over the wired layer/memory (absent tier still records ran).
        session.assess_prior_art(layer=_layer, memory_store=_mem_store)
        session.approve("playbook", STORY["chosen"])
        # Stage 6p — approval ALSO saves the plan as a durable file under .mokata/plans/ (BEFORE the
        # spec). Degrade-clean: a plan-write failure never breaks this hand-off.
        persist_approach(session, surface.state, plans_dir=surface.plans_dir, root=surface.root)
        led.record("playbook", step="brainstorm", approved=session.can_emit_spec)
        checks["brainstorm_approved"] = session.can_emit_spec
        checks["knowledge_layer_on"] = surface.manifest.layer_enabled("knowledge")

        spec = Spec(STORY["title"],
                    [AcceptanceCriterion(i, t) for i, t in STORY["acs"]])

        # 2) Completeness gate with NO tests -> emit BLOCKED (D2/D3).
        blocked = run_completeness_gate(spec, [], store=surface.state)
        checks["gate_blocked_initially"] = not blocked.passed
        checks["approach_in_gate"] = blocked.approach_present
        led.record("playbook", step="gate_block", passed=blocked.passed,
                   unmapped=blocked.unmapped_ids)

        # 3) Tests written and recorded RED (E1).
        tests = [TestRef(t["name"], t["acs"]) for t in STORY["tests"]]
        guard = TddGuard(ledger=led, store=surface.state)   # SI.2 — RED/GREEN survives the process
        for t in tests:
            guard.record_red(t.name)

        # 4) Completeness gate now passes once every AC maps to a test.
        passed = run_completeness_gate(spec, tests, store=surface.state)
        checks["gate_passed_after_tests"] = passed.passed
        led.record("playbook", step="gate_pass", passed=passed.passed)

        # 5) RED-before-GREEN: implementing an unwritten test is blocked; a RED one is allowed.
        blocked_impl = False
        try:
            guard.guard_implementation("test_never_written")
        except RedBeforeGreenError:
            blocked_impl = True
        guard.guard_implementation(tests[0].name)
        checks["red_before_green"] = blocked_impl and guard.allow_implementation(tests[0].name)

        # 6) Implement + review through the chosen execution mode (E8); two-stage review (E3).
        # `checks["review_passed"]` below is a SELF-TEST result — this playbook's own smoke assertion
        # that the E3 review ran on the tasks it just simulated. It is NOT ship-gating evidence, it is
        # never persisted as a verdict, and no gate reads it. The single ship-gating review truth is
        # the persisted `review_verdict` progress event (REVIEW-FIX.R3) — written by
        # `progress_events.record_review_verdict`, read by `ship_review_gate`.
        tasks = [Task(t.name, f"implement {t.name}", context=STORY["title"]) for t in tests]
        run = run_tasks(tasks, exec_choice, runner=runner, ledger=led, budget=200_000,
                        density=density, router=router, worktrees=worktrees)
        # Informational (a toggle state, not a pass/fail gate): "on" only with --dense or the
        # manifest toggle; "off" is the frugal default.
        checks["output_density"] = "on" if density.enabled else "off"
        if run.simulated:
            # B3-rider — no runner executed these tasks, so there is nothing to review. Running the
            # two-stage review over simulated results (the default reviewer passes on `ok and output`)
            # would report a GREEN review for work nothing ran. Report the honest marker instead; a
            # simulated exec is not a pipeline failure (see PlaybookResult.ok).
            checks["review_passed"] = "simulated"
        else:
            reviews = [two_stage_review(tk, rs) for tk, rs in zip(tasks, run.results)]
            checks["review_passed"] = bool(reviews) and all(r.passed for r in reviews)
        checks["exec_mode"] = exec_choice.mode
        checks["within_budget"] = run.within_budget

        # 7) Knowledge layer active — a structural query runs (graph if present, else floor).
        layer = KnowledgeLayer.from_surface(surface)
        q = layer.callers("slugify")
        checks["knowledge_used"] = isinstance(q.count, int)
        checks["knowledge_backend"] = layer.backend_name

        # 8) Memory — record the decision (human-gated), when the memory layer is on.
        store = MemoryStore.from_surface(surface)
        checks["memory_enabled"] = bool(store.enabled_types)
        if store.enabled_types:
            wr = store.remember(
                MemoryItem.create(f"decision:{STORY['title']}", STORY["chosen"],
                                  mtype=DECISION),
                assume_yes=True)
            checks["memory_written"] = wr.committed
        else:
            checks["memory_written"] = None

        led.record("playbook", step="done", profile=surface.manifest.profile,
                   mode=exec_choice.mode, degraded=run.degraded)
        return PlaybookResult(profile=surface.manifest.profile, exec_mode=exec_choice.mode,
                              checks=checks, degraded=run.degraded,
                              ledger_count=len(led.entries()))
    finally:
        _finish_own_run(surface)


def _finish_own_run(surface: Any) -> None:
    from .errors import MokataError
    from .progress_events import record_run_finished
    from .session import current_run_id
    try:
        record_run_finished(surface, landing="discarded", run_id=current_run_id())
    except (OSError, ValueError, MokataError):
        pass  # a finish that cannot be written leaves the run listed, never hidden
