"""The run orchestrator: ties the selector, estimate, isolation, fan-out, two-stage
review, audit logging, and degradation together.

Sequential is the default/floor and needs no subagent runner. Parallel is opt-in: it
surfaces a cost estimate (F1), runs under the audit ledger (I3) and token governance,
logs every subagent decision, and degrades to sequential when subagents are unavailable
— never hard-failing.
"""

from __future__ import annotations
from ..swallow import swallowed

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any, List, Optional

from ..bootstrap import estimate_tokens
from ..govern import TokenTracker
from .estimate import RunEstimate, estimate_run
from .review import two_stage_review
from .selector import ExecutionChoice
from .tasks import SubagentUnavailable, Task, TaskResult


@dataclass
class RunResult:
    choice: ExecutionChoice
    estimate: RunEstimate
    results: List[TaskResult] = field(default_factory=list)
    degraded: bool = False
    actual_input: int = 0
    actual_output: int = 0
    actual_cost: float = 0.0
    budget: Optional[int] = None

    @property
    def actual_total(self) -> int:
        return self.actual_input + self.actual_output

    @property
    def accounting_is_partial(self) -> bool:
        """H-2(c) — the actuals cover the work that ran BEFORE the degrade, not the batch.

        DERIVED from the two fields that already say it rather than stored as a third: a batch
        that degraded with real spend on the clock has a partial accounting, and one that
        degraded having run nothing (no subagent runner at all) honestly has zero. §7f — a
        second stored flag agreeing with these two would be the redundant defence no test can
        separate from them."""
        return self.degraded and self.actual_total > 0

    @property
    def within_budget(self) -> bool:
        return self.budget is None or self.actual_total <= self.budget

    @property
    def all_reviews_passed(self) -> bool:
        reviewed = [r for r in self.results if r.review is not None]
        return all(r.review.passed for r in reviewed)

    @property
    def simulated(self) -> bool:
        """B3 — any task in this run was NOT executed (no runner): its `ok` is a placeholder."""
        return any(r.simulated for r in self.results)


def _simulated_result(task: Task, ctx: str) -> TaskResult:
    """B3 — the placeholder for a task NOTHING executed: no runner was available, so mokata has
    no verdict to report. It is labeled `simulated` all the way onto the ledger row, so `ok` can
    never be mistaken for a success mokata witnessed."""
    out = f"simulated:{task.id}"
    return TaskResult(
        task_id=task.id, ok=True, simulated=True,
        summary=f"sequential {task.id} (simulated — no runner executed this task)", output=out,
        input_tokens=estimate_tokens(ctx + task.description),
        output_tokens=estimate_tokens(out), isolated=False, seen_context=ctx,
    )


def _run_sequential(tasks: List[Task], ledger: Any, tracker: TokenTracker,
                    runner=None) -> List[TaskResult]:
    """The default gated flow — tasks run in-loop, no subagent needed. Context is SHARED (not
    isolated); this is the lowest-cost path.

    B3: when a runner is available it is the one that runs the task — the floor reports the
    runner's REAL verdict. With no runner (the bare floor, and every degrade path) nothing
    executed here, so the result and its ledger row are marked `simulated: true` rather than
    claiming a success no one performed. A runner that goes unavailable mid-batch degrades
    clean — the remainder is simulated, never a hard failure."""
    results: List[TaskResult] = []
    shared: List[str] = []
    for t in tasks:
        ctx = ("\n".join(shared) + ("\n" if shared else "")) + t.context
        res: Optional[TaskResult] = None
        if runner is not None:
            # the sequential unit carries the SHARED context (that is what makes it sequential).
            try:
                res = _invoke_runner(runner, Task(id=t.id, description=t.description,
                                                  context=ctx))
                res.isolated = False
                res.simulated = False
                res.seen_context = res.seen_context or ctx
            except SubagentUnavailable:
                runner = None                    # degrade once; the rest of the batch is simulated
        if res is None:
            res = _simulated_result(t, ctx)
        if not res.simulated:
            # B3-rider — a simulated task executed NOTHING; feeding estimate_tokens of its
            # PLACEHOLDER context/output into the tracker would report that fiction as `actual`
            # spend. Only real work contributes to actuals, so a fully-simulated batch reports zero.
            tracker.add(f"seq:{t.id}", input_tokens=res.input_tokens,
                        output_tokens=res.output_tokens)
        if ledger is not None:
            ledger.record("sequential", task=t.id, ok=res.ok, simulated=res.simulated)
        shared.append(res.output)
        results.append(res)
    return results


def _invoke_runner(runner, task: Task, model_name: Optional[str] = None,
                   cwd: Optional[str] = None):
    """Run the task, passing the routed model name (E4) and/or an isolated worktree `cwd`
    (Stage 51) to a runner that ACCEPTS them — while staying compatible with the existing
    model-agnostic `run(task)` contract (a runner that takes neither is called as today)."""
    import inspect
    kwargs = {}
    try:
        params = inspect.signature(runner.run).parameters
        if model_name is not None and "model" in params:
            kwargs["model"] = model_name
        if cwd is not None and "cwd" in params:
            kwargs["cwd"] = cwd
    except (TypeError, ValueError):
        kwargs = {}
    return runner.run(task, **kwargs)


def _run_routed(task: Task, iso_task: Task, runner, router, ledger,
                cwd: Optional[str] = None) -> TaskResult:
    """E4 — route the task to the cheapest capable model and escalate on BLOCKED. mokata
    governs the routing PLAN (which model, when to escalate) + audits it; the harness/runner
    executes. Returns the resolved attempt's TaskResult."""
    from .routing import BLOCKED
    box: dict = {}

    def attempt(model) -> str:
        res = _invoke_runner(runner, iso_task, model.name, cwd=cwd)
        box["res"] = res
        return BLOCKED if not res.ok else (res.summary or "ok")

    outcome = router.run_with_escalation(attempt, task_id=task.id)
    if ledger is not None:
        ledger.record("model_route", task=task.id, final_model=outcome.final_model,
                      escalated=any(d.escalated for d in outcome.decisions),
                      resolved=outcome.resolved, attempts=len(outcome.decisions))
    return box["res"]


def _execute(task: Task, iso_task: Task, runner, router, ledger,
             cwd: Optional[str] = None) -> TaskResult:
    """Run the (isolated) task once, optionally in a worktree `cwd`, optionally routed."""
    if router is None:
        return _invoke_runner(runner, iso_task, cwd=cwd)   # today's path (+ cwd if accepted)
    return _run_routed(task, iso_task, runner, router, ledger, cwd=cwd)   # E4 (opt-in)


def _run_one(task: Task, choice: ExecutionChoice, runner, reviewer, ledger,
             tracker: TokenTracker, handback_cap=None, density=None,
             router=None, worktrees=None) -> TaskResult:
    # Fresh-subagent isolation (E2): the subagent receives ONLY this task's context.
    iso_task = Task(id=task.id, description=task.description, context=task.context)
    if worktrees is not None:
        # Stage 51 — run this isolated unit in a throwaway git worktree so concurrent tasks
        # can't stomp the main tree. Degrade-clean: wt is None (not a git repo / disabled) ⇒
        # run in-place exactly as today. Auto-cleaned on exit (no orphan).
        with worktrees.isolated(f"task-{task.id}") as wt:
            res = _execute(task, iso_task, runner, router, ledger,
                           cwd=(wt.path if wt is not None else None))
    else:
        res = _execute(task, iso_task, runner, router, ledger)
    res.isolated = True
    if handback_cap is not None:
        # F3: the parent receives a capped SUMMARY, not the sub-agent's raw context. H-3 (0.0.22
        # D4): the HandbackReport when the subagent returned one; head+tail truncation otherwise.
        from ..govern import cap_summary
        from ..subagent_contract import parse_handback
        report, _why = parse_handback(res.output)
        text = report.line() if report is not None else (res.output or res.summary)
        res.summary = cap_summary(text, handback_cap).summary
    if density is not None:
        # F4: density-compress the handback the parent absorbs — collapses blank-line
        # runs / duplicate lines / trailing whitespace, never content. OFF by default;
        # an OutputDensity(False) (or None) is a pass-through no-op (degrade-clean).
        res.summary = density.compress(res.summary)
    if choice.isolation:
        res.review = two_stage_review(task, res, reviewer=reviewer)   # E3
    tracker.add(f"task:{task.id}", input_tokens=res.input_tokens,
                output_tokens=res.output_tokens)
    if ledger is not None:
        # `review_passed` here is the E3 two-stage review of ONE SUBAGENT'S task output, and it is
        # DISPLAY-ONLY: it feeds the lane view (`progress._subagent_state`) and nothing
        # else. It is NOT ship-gating evidence and no gate reads it. The single ship-gating review
        # truth is the persisted `review_verdict` progress event (REVIEW-FIX.R3) — written by
        # `progress_events.record_review_verdict`, read by `ship_review_gate`.
        ledger.record("subagent", task=task.id, ok=res.ok, isolated=res.isolated,
                      review_passed=(res.review.passed if res.review else None))
    return res


def _run_parallel(tasks: List[Task], choice: ExecutionChoice, runner, reviewer,
                  ledger, tracker: TokenTracker, handback_cap=None,
                  density=None, router=None, worktrees=None) -> List[TaskResult]:
    if choice.fanout and len(tasks) > 1:
        out: dict = {}
        with ThreadPoolExecutor(max_workers=len(tasks)) as ex:
            futures = {ex.submit(_run_one, t, choice, runner, reviewer, ledger,
                                 tracker, handback_cap, density, router, worktrees): t
                       for t in tasks}
            for fut in as_completed(futures):
                out[futures[fut].id] = fut.result()   # re-raises SubagentUnavailable
        return [out[t.id] for t in tasks]
    return [_run_one(t, choice, runner, reviewer, ledger, tracker, handback_cap,
                     density, router, worktrees) for t in tasks]


def run_tasks(tasks: List[Task], choice: ExecutionChoice, runner=None,
              reviewer=None, ledger: Any = None, tracker: Optional[TokenTracker] = None,
              budget: Optional[int] = None, handback_cap: Optional[int] = None,
              density: Any = None, router: Any = None,
              worktrees: Any = None) -> RunResult:
    tracker = tracker or TokenTracker()
    estimate = estimate_run(tasks, choice, tracker)
    if ledger is not None:
        ledger.record("exec_estimate", mode=choice.mode, tasks=len(tasks),
                      est_in=estimate.est_input_tokens,
                      est_out=estimate.est_output_tokens,
                      est_cost=round(estimate.est_cost, 6))

    degraded = False
    if choice.is_parallel and runner is not None:
        try:
            results = _run_parallel(tasks, choice, runner, reviewer, ledger, tracker,
                                    handback_cap, density, router, worktrees)
        except SubagentUnavailable as exc:
            degraded = True
            # H-2(c) — the partial accounting is MARKED, not discarded. `tracker.entries.clear()`
            # stood here and reported $0.0000 for a batch that had really spent tokens before the
            # runner went away; see `TokenTracker.mark_degraded` for why that was a wrong number
            # rather than a missing one. The fallback below is simulated and contributes nothing
            # (R-13F), so `actual_*` is now exactly the real work that ran — flagged partial by
            # `degraded`, which this line sets one statement up.
            kept = tracker.mark_degraded()
            if ledger is not None:
                ledger.record("exec_degrade", reason=str(exc), accounted_rows_kept=kept)
            # the runner just proved unavailable — the fallback batch is simulated (B3).
            results = _run_sequential(tasks, ledger, tracker)
    else:
        if choice.is_parallel and runner is None:
            degraded = True
            if ledger is not None:
                ledger.record("exec_degrade",
                              reason="no subagent runner available")
        # B3: the floor RUNS the runner when the caller supplied one (`runner=None` — the
        # common case — simulates, and says so on every row).
        results = _run_sequential(tasks, ledger, tracker, runner=runner)

    out = RunResult(
        choice=choice, estimate=estimate, results=results, degraded=degraded,
        actual_input=tracker.total_input, actual_output=tracker.total_output,
        actual_cost=tracker.cost(), budget=budget,
    )
    _emit_token_spend(ledger, out, choice)
    return out


def _emit_token_spend(ledger: Any, result: RunResult, choice: ExecutionChoice) -> None:
    """R1.S1c — one `TokenSpend` carrying the run's REAL totals. Never raises.

    ⭐ **WHAT THIS ADDS THAT THE LEDGER PROJECTION DOES NOT.** `exec_estimate` is already
    recorded and already projects, with `estimated=True` — it is the chars/4 guess taken BEFORE
    the run. Nothing recorded the ACTUAL afterwards, so the one place in this tree where an
    estimate and a real count could be compared had only the estimate in it. This is the other
    half of that pair.

    ⛔ **NOTHING IS EMITTED WHEN NOTHING REALLY RAN.** R-13F established that a simulated task
    contributes nothing to the tracker, so a fully-simulated batch has `actual_total == 0` — and
    a `TokenSpend` of zero would read as "this run cost nothing" rather than "nothing ran"
    (§7g). A degraded batch DOES emit: its spend is real, it is simply partial, and
    `RunResult.degraded` is the field that says so.

    ⚠ **IT NEEDS THE LEDGER ONLY FOR THE REPO ROOT**, which is the honest limitation: a
    `run_tasks` call with no ledger emits nothing, because this function has no other way to
    learn which repo it is in and inventing one would mean a second answer to a question
    `AuditLedger.root_of_path` already answers."""
    try:
        if result.actual_total <= 0:
            return
        path = getattr(ledger, "path", None)
        if not isinstance(path, str):
            return
        from ..events import TokenSpend, emit as emit_event
        from ..govern.ledger import AuditLedger
        root = AuditLedger.root_of_path(path)
        if not root:
            return
        emit_event(root, TokenSpend(label=f"exec:{choice.mode}",
                                    input_tokens=result.actual_input,
                                    output_tokens=result.actual_output,
                                    estimated=False))
    except Exception:  # noqa: BLE001 — observability never fails the run it describes
        swallowed()
        return
