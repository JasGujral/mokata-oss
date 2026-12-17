---
name: version
description: mokata · Show the installed version + how to update (offline; opt-in check).
group: maintainer
---

# mokata · /version

Tell the user which mokata version is installed and how to update it. Run `mokata version` — it prints the version, profile, install method, and Python OFFLINE (no network). If they want to know whether a newer release exists, run `mokata version --check`: it asks the release server for the newest version, and only when you run it; it degrades clean offline (a blocked or failed check just says it couldn't check; it never errors). To update, run `mokata update --check` and show the plan (installer, latest version, release notes, the ONE command that keeps the extras); only when the user says to update, run `mokata update --yes` — it runs that command and then refreshes the vendored commands/skills and the wiring. Never check for updates or update unless the user asks.

## Gate (check)
`mokata version` prints the version offline; `--check` asks the release server, and `mokata update` asks before it installs, or takes `--yes`.

## Standalone
This command runs on its own — no upstream pipeline phase is required. It applies only its own gate above, and never silently skips a gate of a phase you did run.
