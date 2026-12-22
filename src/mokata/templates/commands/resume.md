---
name: resume
description: mokata · Pick up where you left off — preview where a run resumes and the gate that applies. Prints only.
argument-hint: "[run-id]"
allowed-tools: mcp__mokata__sessions, Bash, Read
group: sessions
---

# mokata · resume (continue a run — gates hold)

Before the first MCP call below, call `tools_load("sessions")`: those tools are listed on request, not in the first listing.

A **read-only** preview of where a run resumes: the phase it stopped at and the gate that
still applies. `mokata resume` only prints the resume point and does not run the pipeline;
each phase you run applies its own gate. Use this when reopening a repo with work in progress.

## How to run

**See the runs first** — call the **`sessions`** MCP tool (server `mokata`) to list past +
active runs (id, phases passed, resume point). Pick the one to continue (default: the
active/most-recent).

**Then preview the resume point** — resolve the bundled engine (read `~/.mokata/plugin-root`
→ `ROOT`, or a `mokata` CLI on PATH), then:

```bash
PY="$(command -v python3 || command -v python)"
mokata() { PYTHONPATH="$ROOT/src" "$PY" -m mokata "$@"; }   # skip when a `mokata` CLI is on PATH
mokata resume --path .            # the active/most-recent run
mokata resume '<run-id>' --path .   # a specific run from `sessions`
```

It prints the resume phase and the gate that applies. To continue, run that phase
(`/mokata:<phase>` or `mokata enter <phase>`), which applies its own gate. Degrades clean: with no run
to resume it says so. Read-only; it never mutates a run.
