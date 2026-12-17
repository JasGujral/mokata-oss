---
name: review-window
description: mokata · Open the review window for THIS session — live diff, any point in time, PRs.
group: sessions
---

# mokata · /review-window

mokata's prompt hook has ALREADY opened the review window — or, if it was already open, re-focused it on THIS session (its run, the files it wrote, its timeline). The line is in the context mokata added to this turn (`mokata ide opened: …` or `mokata ide re-focused: …`): it names the window's address and carries no link that pairs a browser. Give the user that one line and nothing else; do not open anything yourself, and never relay a pairing link. If no window appeared for them, tell them to run `mokata ide` in their own terminal — it prints a one-time link there.

If no such line is in this turn's context (the hook did not run — mokata's hooks are not wired, or this harness has none), run `mokata ide --no-browser` and give the user the line it prints (it carries no link from your shell). On the plugin route there is no `mokata` on PATH: run it through the plugin's pinned launcher instead — `sh "$(cat ~/.mokata/plugin-root)/src/mokata/hooks/mokata-launch" ide --no-browser` (the same `mokata[full]` version as the plugin's MCP server; its first run may take a minute while uv fetches it). If it prints an install line, pass that on instead.

The window shows the working tree against HEAD, what each session wrote, the diff between any two moments of a session's writes, branch-to-branch comparisons and GitHub PRs by URL (fetched with the user's own git login). It can start actions from a click (a worktree merge, setting up or updating mokata, rebuilding an index, a terminal). What leaves the machine is listed on the trust page: [What mokata enforces, and what it doesn't](https://mokata.ai/security/#what-mokata-enforces-and-what-it-doesnt). `mokata ide --demo` shows a clearly labelled SAMPLE dataset for reviewing the UI.

## Gate (check)
This command itself changes nothing: it opens or re-focuses the window.

## Standalone
This command runs on its own — no upstream pipeline phase is required. It applies only its own gate above, and never silently skips a gate of a phase you did run.
