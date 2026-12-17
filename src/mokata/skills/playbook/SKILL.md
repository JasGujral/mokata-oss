---
name: playbook
description: mokata · Run the full v1 story end-to-end on this repo (integration check).
when_to_use: Engage when the user EXPLICITLY asks to run mokata's full pipeline end-to-end as an integration check, when they want to smoke-test the whole brainstorm-to-ship story on a repo, or when validating a fresh install performs a complete run. Do NOT engage implicitly or on your own initiative — it is a long, multi-write flow — and do NOT run it on a dirty working tree without confirmation.
group: pipeline
---

> **mokata Agent Skill.** This is mokata's `playbook` capability, surfaced so Claude can engage it
> automatically when the moment fits. It runs the SAME protocol as the `/mokata:playbook` command,
> from one shared source — follow that protocol directly here; do not hand off to a parallel
> flow. mokata's non-negotiables still hold: MCP write proposals are staged for your approval (record tools and CLI writes are not); follow this capability's own gate.

⛭ mokata playbook active — gate: a long flow that writes directly — run on explicit request only; confirm on a dirty tree

# mokata · playbook (the whole story, end-to-end)

Drive mokata's full v1 pipeline end-to-end on this repo as an **integration check** — every
phase and gate in sequence. `--parallel` runs it with subagents (degrading to sequential when
the harness has none); `--dense` compresses sub-agent hand-backs (F4 output density).
`mokata playbook` neither asks nor takes `--yes`: it writes directly, so run it only on the
user's explicit request.

## How to run

Resolve the bundled engine (read `~/.mokata/plugin-root` → `ROOT`, or a `mokata` CLI on PATH):

```bash
PY="$(command -v python3 || command -v python)"
mokata() { PYTHONPATH="$ROOT/src" "$PY" -m mokata "$@"; }   # skip when a `mokata` CLI is on PATH
mokata playbook --path .                       # sequential (default)
mokata playbook --parallel --path .            # parallel subagents (degrades clean)
mokata playbook --parallel --fanout --dense --path .
```

It announces the active stage (banner) at the start and on completion, and reports each
phase's result. Watch a parallel run live with `/mokata:progress --lanes` or `/mokata:watch`.

## If this appears stuck

If a step appears stuck, or the harness stops it mid-run: run `mokata resume` (where the run stands and the gate that still applies) and `mokata approve --list` (anything waiting on a human). Run state, approvals and the audit ledger are kept on disk, so re-invoke `/mokata:playbook` to continue. Where the harness limits foreground time, start a long test run in the background; `mokata doctor` names a hung MCP server or a hook that is not firing.

## Rationalizations — stop if you catch yourself thinking any of these

| Excuse | Reality |
|---|---|
| "This seems like a good moment to run the whole flow." | Run only on an EXPLICIT request — never implicitly, it's a long flow that writes directly. |
| "The tree's a bit dirty but it'll be fine." | Confirm on a dirty tree before running — uncommitted work is at risk. |
| "It's just an integration check — writes don't need gating." | An MCP write proposal it makes is still staged, and only your `mokata approve` commits it. |

## Verification — confirm each before you claim this skill is done

Evidence, not "seems right" — check every box or say which is unmet and why:

- [ ] the run was EXPLICITLY requested by the human
- [ ] a dirty working tree was confirmed before starting
- [ ] no MCP write proposal it made was approved by the agent
- [ ] it ran on a repo the user accepts test writes in

## Contract

**CAN**
- run the full v1 story end-to-end as an integration check

**MUST NOT**
- run implicitly — explicit user request only; or run on a dirty tree without confirmation (advisory)
- approve an MCP write proposal it makes — only your `mokata approve` does (advisory: `mokata playbook` itself commits its own test memory directly, with no proposal) (advisory)

**DEPENDS ON**
- the full toolchain and a repo the user accepts test writes in (advisory)

> Grounding: `(gate: …)` boundaries name the gate that backs them; `(advisory)` ones are protocol discipline this skill follows, not a hard block. What mokata enforces, and what it doesn't: [mokata.ai/security](https://mokata.ai/security/#what-mokata-enforces-and-what-it-doesnt)
