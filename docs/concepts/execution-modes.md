# Concept: execution modes

At the start of **every** pipeline run — and every implementation (`develop`, `playbook`,
`exec`) — mokata asks which execution mode to use. The default is the sequential gated flow;
parallel is an opt-in.

## The choice is offered up front

The choice — **parallel subagents vs. sequential flow** — is offered up front,
and a saved `ask` default means the run does not fan out until you choose. It's kept light (progressive disclosure):
asked **once per run**, not per sub-task, with a sensible default (sequential = lowest
cost). A saved `settings.execution.default` (`ask` | `sequential` | `parallel`, default
`ask`) lets you skip the prompt; the default is never parallel. The
chosen fan-out maps to the harness's real subagents (Claude Code's Task mechanism); a
harness without subagents degrades to sequential with a clear message.

## The selector (E8)

```bash
mokata exec                        # sequential gated flow (default, lowest cost)
mokata exec --parallel             # parallel subagents (fresh-context isolation + review)
mokata exec --parallel --isolation # explicit isolation + two-stage review (E2/E3)
mokata exec --parallel --fanout    # + concurrent fan-out
```

With no choice (non-interactive), the default is **sequential**. For parallel you further
choose **fresh-subagent isolation** and/or **concurrent fan-out** — both selectable.

Run the whole pipeline in a mode:

```bash
mokata playbook              # sequential
mokata playbook --parallel   # parallel (degrades to sequential without a harness)
mokata playbook --parallel --fanout
```

### Save a preference (skip the prompt)

You can skip the per-run prompt with a saved default in the manifest:

```bash
mokata config set settings.execution.default sequential   # always sequential, no prompt
mokata config set settings.execution.default parallel      # always parallel (isolation)
mokata config set settings.execution.default ask           # the default — ask each run
```

`ask` is the default. A saved `sequential` or `parallel` is used without asking again.

## Sequential gated flow

The default and lowest-cost path: mokata processes tasks in-loop, no subagent runner
required. This is the floor that always works.

## Parallel subagents (E2/E3)

- **Fresh-subagent-per-task isolation (E2)** — each task is given *only* its own context
  (clean per task); the handback is a summary, not raw context.
- **Two-stage review (E3)** — when isolation is on, each task result is reviewed in two
  passes: **spec-compliance** then **code-quality**.
- **Concurrent fan-out** — tasks run at once (a thread pool).

Parallel runs **surface a token/cost estimate before running**, stay inside the token budget, **log each subagent decision** to the audit ledger, and **degrade to the
sequential flow** when subagent execution is unavailable.

## Assisted task decomposition (Stage 54f)

The selector and orchestrator answer *how* to run a set of tasks — but where do the tasks
come from? `mokata decompose` (and the `decompose` MCP tool / `/decompose`) **splits
the approved work into the tasks it runs**, then hands them straight to the flow above. It
adds **no** fan-out logic of its own — it reuses the selector and `run_tasks`.

**decompose → confirm → parallel/sequential:**

1. **Decompose (a derived proposal; it changes nothing).** From the emitted spec's acceptance criteria it
   proposes **one independent subtask per AC** and infers **dependencies**: two subtasks that
   touch the **same symbol or file** are kept ordered (a `depends_on` edge). The **code
   graph** verifies independence when one is wired (it expands each symbol's blast-radius
   neighbourhood, catching links the text alone would miss); otherwise the **lexical floor**
   is used and independence is flagged **unverified**.
2. **Confirm (logged).** The proposed split + dependency plan is presented
   compactly, and the confirmed tasks are what flow into the run (`confirm_decomposition`). You can approve as-is, **edit** (name
   the subtasks to keep), or reject. The decision is recorded in the audit ledger.
3. **Run (the existing flow).** Confirmed tasks flow into `resolve_execution_choice` (shows
   the cost estimate, asks parallel-vs-sequential, default **sequential**) → `run_tasks`
   (isolation + two-stage review + degrade-clean).

**Conservative by construction.** It does not parallelize work that might be
dependent: when dependencies exist — or independence is unverified because no graph is wired
— concurrent **fan-out is withheld** and isolated tasks run in **declared order** (you're told
why). Degrade-clean: no spec/ACs → a friendly "nothing to split"; subagents unavailable →
sequential.

## Per-task model routing (E4)

`ModelRouter` picks the **cheapest capable** model for a task and **escalates on a BLOCKED
signal** to the next stronger tier. The model set is a pluggable policy (generic
`fast`/`balanced`/`deep` tiers by default — override with your own); cost is computed
through the same `TokenTracker`.

## Depth engines (E5/E6)

- **`/bug` (E5)** — capture a reproducer **first**, then fix; labels progress
  `reported → reproduced → fixing → verified`; reproducer-before-fix is gated.
- **`/debug` (E6)** — **root-cause-before-fix** with **N-strikes escalation** (after N
  ruled-out hypotheses, escalate the model).
- **`/optimize` (E6)** — **measure-first**: no change before a baseline; an optimization is
  kept only when a before/after measurement shows it faster with behavior preserved.
