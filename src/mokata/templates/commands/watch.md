---
name: watch
description: mokata · Open the live, clickable dashboard of the run — the IDE's Sessions view of its gate feed and changes (pipeline on Plan), re-using the open IDE; plain `mokata watch` prints the parallel lanes (read-only).
argument-hint: "[--run <id>]"
allowed-tools: Bash, Read
group: sessions
---

# mokata · watch (the run, live, in the IDE)

Before the first MCP call below, call `tools_load("sessions")`: those tools are listed on request, not in the first listing.

Watching a run in a browser IS the `mokata ide` window's **Sessions** screen: the run's session
with its changed files and diffs, the gates it fired or that blocked it, its spend, and the
needs-you queue. There is one browser window, not two — if a `mokata ide` window is already
serving this repository it is **re-used** (re-focused on this run's session), never a second
server.

## How to run

Run it through Bash (pass `--run <id>` when the user named a run):

```bash
mokata watch --open --path .
```

It prints the run and session it focused and `mokata ide opened: <address>` (a new window) or
`mokata ide re-focused: <address>` (the open one), and opens the user's browser on **Sessions**.
Give the user those lines. They carry no link that pairs a browser, and you never relay one: if no
window appeared, tell the user to run `mokata watch --open` in their own terminal — it prints a
one-time link there. Do not open anything yourself.

On the plugin route there is no `mokata` on PATH: run it through the plugin's pinned launcher —
`sh "$(cat ~/.mokata/plugin-root)/src/mokata/hooks/mokata-launch" watch --open --path .`
(the same `mokata[full]` version as the plugin's MCP server). If it prints an install line, pass
that on instead.

Without `--open`, `mokata watch` prints the run's **terminal lanes** (one line per parallel
subagent) — the same view as `/mokata:progress --lanes`; `settings.ux.progress` (`terminal` |
`ide` | `both`) picks what plain `mokata watch` shows. For the lanes as data, call the
**`lanes`** MCP tool; for the session list as data, **`ide_sessions`**.

## Gate (check)
`mokata watch` writes nothing to the repository. It starts the local IDE
server (loopback only, exits when idle) when none is running.

## Standalone
This command runs on its own — no upstream pipeline phase is required. It applies only its own
gate above, and never silently skips a gate of a phase you did run.
