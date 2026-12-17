---
name: govern
description: mokata · See the governed state — rules, memory-by-kind, read/write ratio, pending proposals. Edits no rule or memory.
when_to_use: Engage when the user wants to see the governed state (active rules, memory by kind, the read/write ratio, or pending self-healing proposals), when they ask what mokata is currently enforcing or remembering, or when reviewing governance before a decision. Do NOT engage to change a rule or memory from the view — it edits nothing, and a change goes through `mokata memory edit` — or to run a pipeline phase.
group: governance
---

> **mokata Agent Skill.** This is mokata's `govern` capability, surfaced so Claude can engage it
> automatically when the moment fits. It runs the SAME protocol as the `/mokata:govern` command,
> from one shared source — follow that protocol directly here; do not hand off to a parallel
> flow. mokata's non-negotiables still hold: MCP write proposals are staged for your approval (record tools and CLI writes are not); follow this capability's own gate.

⛭ mokata govern active — gate: the governed-state view renders what is stored and edits nothing; a change goes through `mokata memory edit`

# mokata · govern (a clickable view of the governed state)

A **self-contained** view of what mokata is governing: the always-on **rules**
tier (rules + guardrails, budget-capped), **memory grouped by kind**, the **read/write
ratio**, and any **pending self-healing proposals**. It is built as one self-contained page
(inline CSS, no network/server/assets, one HTML file under gitignored `.mokata/temp_local/`). It
**names** the `mokata memory edit` manage path for each item — it edits no rule or memory from the view.

## How to run

**Prefer the MCP tool** (server `mokata`):

- Call the **`govern`** tool. It writes the governance HTML and returns its `path` plus a
  structured summary (`version`, `profile`, `rules`, `reads`/`writes`/`ratio`, `proposals`).
  Tell the user the dashboard was written, give the path to open, and summarize the counts —
  especially any **pending proposals** that need a decision.

**CLI fallback** — resolve the bundled engine (read `~/.mokata/plugin-root` → `ROOT`, or a
`mokata` CLI on PATH), then:

```bash
PY="$(command -v python3 || command -v python)"
mokata() { PYTHONPATH="$ROOT/src" "$PY" -m mokata "$@"; }   # skip when a `mokata` CLI is on PATH
mokata govern --path .                 # write the governance dashboard (add --open)
```

It edits no rule or memory and degrades clean (no/empty memory → an empty view). To act on a
proposal, use `mokata memory edit` (or `/mokata:onboard`) — never from the dashboard.

## If this appears stuck

If a step appears stuck, or the harness stops it mid-run: run `mokata resume` (where the run stands and the gate that still applies) and `mokata approve --list` (anything waiting on a human). Run state, approvals and the audit ledger are kept on disk, so re-invoke `/mokata:govern` to continue. Where the harness limits foreground time, start a long test run in the background; `mokata doctor` names a hung MCP server or a hook that is not firing.

## Rationalizations — stop if you catch yourself thinking any of these

| Excuse | Reality |
|---|---|
| "I'll fix this memory item straight from the view." | The view edits no rule or memory; use `mokata memory edit`, which the view names. |
| "I'll trigger a heal to tidy things up." | Self-healing writes are not driven from this view. |
| "No MCP tool available — I'll skip it." | Degrade to the CLI; the view still renders. |

## Verification — confirm each before you claim this skill is done

Evidence, not "seems right" — check every box or say which is unmet and why:

- [ ] the view was rendered without editing any rule or memory
- [ ] any edit was made with `mokata memory edit`, not from the view
- [ ] pending self-healing proposals are surfaced for a human decision
- [ ] it degraded cleanly when the MCP tool was absent

## Contract

**CAN**
- render the governed-state view (rules, memory by kind, read/write ratio, pending proposals)
- name the `mokata memory edit` path for a change

**MUST NOT**
- write anything from the view — a change goes through `mokata memory edit` (advisory)
- trigger self-healing writes (advisory)

**DEPENDS ON**
- the govern MCP tool (degrades to the CLI) (advisory)

> Grounding: `(gate: …)` boundaries name the gate that backs them; `(advisory)` ones are protocol discipline this skill follows, not a hard block. What mokata enforces, and what it doesn't: [mokata.ai/security](https://mokata.ai/security/#what-mokata-enforces-and-what-it-doesnt)
