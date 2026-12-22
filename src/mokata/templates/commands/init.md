---
name: init
description: mokata · Initialize mokata or switch profile (minimal/standard/full) — asks first, no pip needed.
argument-hint: "[profile]   # minimal | standard | full (default: ask)"
allowed-tools: Bash, Read
group: setup
---

# mokata · init (set up the project / choose a profile)

Before the first MCP call below, call `tools_load("setup")`: those tools are listed on request, not in the first listing.

You are setting up mokata in this project, or switching its profile, from inside Claude Code.
Writing `.mokata/manifest.json` changes the project,
so do it in order: preview → ask the user for an explicit yes → apply. Do not write before
that yes: `mokata init` takes `--yes`, so the ask is yours to make.

## 1. Which route?

Read the cached plugin root: `cat ~/.mokata/plugin-root` → `ROOT` (the plugin's MCP server and its
SessionStart hook write it). If that file is missing/empty, search the Claude Code plugins directory
for a `mokata` plugin that contains `src/mokata/__init__.py`, and set `ROOT` to it.

**Plugin route (`ROOT` found):** the plugin already carries the commands, skills, hooks and MCP
server, and setting a repo up there is ONE step with one plan and one yes. Do not run
`init` here: follow `/mokata:setup` instead (pass the profile as its mode — `full`, `standard`; a
`minimal` profile is mode `seatbelt`) and stop.

**CLI route (no plugin, a `mokata` CLI on PATH):** continue below, using `mokata` directly.

## 2. Resolve the profile

Take the profile from `$ARGUMENTS` (one of `minimal` / `standard` / `full`). If `$ARGUMENTS` is
empty, use the profile the user already named in the conversation; if they named none, ask
the user which they want, briefly explaining the trade-off:

- **minimal** — engine only; no external capabilities wired.
- **standard** (default) — engine + codebase graph + memory on lean, local, dependency-free
  defaults (grep + SQLite).
- **full** — wires every known graph and memory provider (each degrades to its floor if
  absent).

## 3. Preview (no write)

Preview **the run you are about to make** — the same command as step 5 with `--preview` added.
Show the user the output **verbatim**:

```bash
mokata init --profile '<profile>' --yes --preview --path .
```

⚠ The `--yes` is not a typo and must not be dropped. `--preview` describes the run it is
handed: without `--yes` it previews an init that wires nothing, and step 5 runs `--yes`, which
also writes the Claude Code commands, the Agent Skills, `.mcp.json` and `settings.json`. A
preview missing that flag shows the user a fraction of what they are approving.

It prints the detected tools, the capability chains this profile wires, every file it would
write — `.mokata/` **and** the harness wiring — and writes nothing. If `.mokata/manifest.json`
already exists, tell the user this will **overwrite** it (a profile switch, e.g.
`standard → full`) and that the constitution is preserved.

## 4. Ask

Ask the user to confirm explicitly. Do **not** proceed without a clear yes. If they decline,
stop — and don't ask again.

## 5. Apply

Only after that yes:

```bash
mokata init --profile '<profile>' --yes --path .
```

⚠ If a manifest already existed and the user confirmed the overwrite, add `--force` — **to the
step 3 preview as well, then re-show it**. Any flag that reaches this command and not that one
means the user approved a plan for a different run.

## 6. Verify + report

```bash
mokata status --path .
```

Show the resulting profile and how each capability resolved (present vs. degraded to its
floor). Remind the user to continue/restart Claude Code so the SessionStart briefing
reflects the new stack.
