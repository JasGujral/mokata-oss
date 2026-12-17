---
name: govern
description: mokata · See the governed state — rules, memory-by-kind, read/write ratio, pending proposals. Edits no rule or memory.
when_to_use: Engage when the user wants to see the governed state (active rules, memory by kind, the read/write ratio, or pending self-healing proposals), when they ask what mokata is currently enforcing or remembering, or when reviewing governance before a decision. Do NOT engage to change a rule or memory from the view — it edits nothing, and a change goes through `mokata memory edit` — or to run a pipeline phase.
argument-hint: ""
allowed-tools: mcp__mokata__govern, Bash, Read
group: governance
---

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
