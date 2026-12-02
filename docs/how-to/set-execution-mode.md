# How-to: set the execution mode

At the start of an implementation run (the `develop` skill, `playbook`, `exec`) you choose
between **parallel subagents** and the **sequential gated flow**. The default is the
sequential gated flow (lowest cost), and the choice is made **once per run**, not per sub-task.

```bash
mokata exec                        # sequential gated flow (default, lowest cost)
mokata exec --parallel             # parallel subagents (fresh-context isolation + review)
mokata exec --parallel --isolation # explicit isolation + two-stage review (E2/E3)
mokata exec --parallel --fanout    # concurrent fan-out (tasks at once)
```

Run the pipeline in a mode:

```bash
mokata playbook              # sequential
mokata playbook --parallel   # parallel (degrades to sequential without a harness)
mokata playbook --parallel --fanout
```

## Save a preference (skip the prompt)

You can skip the per-run prompt with a saved default in the manifest:

```bash
mokata config set settings.execution.default sequential   # always sequential, no prompt
mokata config set settings.execution.default parallel      # always parallel (isolation)
mokata config set settings.execution.default ask           # the default — ask each run
```

`ask` is the default. A saved `sequential` or `parallel` is used without asking again.

Parallel mode shows a **token/cost estimate before running** (when the choice is offered),
logs each subagent decision to the audit ledger, and **degrades to sequential** with a
message when the harness has no subagents. See
[execution modes](../concepts/execution-modes.md).
