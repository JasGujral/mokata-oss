---
name: exec
description: mokata · Show or choose the execution mode for a run — sequential (default) or parallel subagents.
argument-hint: "[--parallel] [--isolation] [--fanout]"
allowed-tools: Bash, Read
group: pipeline
---

# mokata · exec (sequential or parallel?)

Choose how a run executes: the **sequential flow** (the default, lowest-cost path) or
**parallel subagents** (fresh-context isolation and/or concurrent fan-out). Parallel modes
surface a token/cost estimate **before** running and **degrade to sequential** if the harness
has no subagents. Do not fan out without an explicit choice.

## How to run

Resolve the bundled engine (read `~/.mokata/plugin-root` → `ROOT`, or a `mokata` CLI on PATH):

```bash
PY="$(command -v python3 || command -v python)"
mokata() { PYTHONPATH="$ROOT/src" "$PY" -m mokata "$@"; }   # skip when a `mokata` CLI is on PATH
mokata exec --path .                          # show the resolved mode (honors the saved default)
mokata exec --parallel --isolation --path .   # fresh-subagent isolation + two-stage review
mokata exec --parallel --fanout --path .      # concurrent fan-out
```

With no flags it reports the mode resolved from `settings.execution.default` (asking once if
that's `ask`). Watch a parallel run with `/mokata:progress --lanes`. This only *selects* the
mode for the run; the gates still apply to every step.

## What a subagent hands back

Every subagent of a parallel run ends with a HandbackReport whose status is exactly one of `done`, `done-with-concerns`, `needs-context` or `blocked`. Anything but `done` fills `open`: the concern, the missing context, or the blocker. A `done-with-concerns` that changed code names the test it ran, like `done`. Read `open` before you merge a lane: answer a `needs-context` and re-dispatch it, settle a `blocked` with the human, and carry each concern into review.
