---
name: reconfigure
description: mokata · Change what's wired later — add/remove an integration, switch a backend, change profile. Idempotent, confirms before it writes, reversible.
argument-hint: "[--add TOOL] [--remove TOOL] [--profile minimal|standard|full]"
allowed-tools: Bash, Read
group: setup
---

# mokata · reconfigure (update your setup any time — you're never locked in)

Before the first MCP call below, call `tools_load("setup")`: those tools are listed on request, not in the first listing.

You are changing what mokata has wired in an **already-initialized** repo: add or remove an
integration, switch a backend, change the profile, or pick up a newly-installed tool. It's the
same guided Q&A as first-run setup, re-runnable any time — **idempotent** (no changes → nothing
written), **asks first** (`mokata reconfigure` shows the current→proposed diff and asks at a
terminal, or takes `--yes`), and **reversible** (removing an integration leaves no residue).
mokata **detects → recommends → applies what you confirm**; it does not install a third-party tool for you.

## 1. Resolve the engine

`${CLAUDE_PLUGIN_ROOT}` is NOT expanded inside command bodies, so discover the bundled engine:

- Read the cached plugin root: `cat ~/.mokata/plugin-root` → `ROOT`. If missing/empty, search the
  Claude Code plugins directory for a `mokata` plugin containing `src/mokata/__init__.py`. (If a
  `mokata` CLI is on PATH, use it directly.)
- Define the engine as a shell FUNCTION on the **absolute interpreter** — arguments then reach
  it as separate words, never re-parsed by `eval` (pass user or repo text single-quoted):

  ```bash
  PY="$(command -v python3 || command -v python)"
  mokata() { PYTHONPATH="$ROOT/src" "$PY" -m mokata "$@"; }   # skip when a `mokata` CLI is on PATH
  ```

## 2. Show the current setup + re-detect (read-only)

```bash
mokata status --path .
mokata detect --path .     # re-detect — catches anything newly installed
```

## 3. Ask what to change

Ask the user what they want to change — add/remove an integration (e.g. wire a now-installed
Postgres or a graph backend, or unwire one), switch a backend setting, or change the profile. For
anything detected-but-not-installed, **recommend** the install command (e.g.
`pip install 'mokata[postgres]'`) and let them run it — **never install it for them**.

## 4. Preview the diff and ask

Show the current→proposed diff and ask for an explicit yes. Re-running with no changes is a
**no-op** — say so and stop. Do **not** write before that yes.

## 5. Apply (only after that yes)

```bash
# switch the profile:
mokata reconfigure --profile full --yes --path .
# add a now-installed integration (only wired if detected; absent → recommended):
mokata reconfigure --add postgres --yes --path .
# cleanly remove one (reversible — no residue):
mokata reconfigure --remove serena --yes --path .
# switch a backend setting:
mokata reconfigure --set tools.sqlite.config.path=mem/custom.db --yes --path .
```

(The `reconfigure` MCP tool does the same from inside Claude Code, but it is PROPOSE-ONLY: it
returns the diff plus a `proposal_id` and writes nothing. `approve=true` does **not** apply it —
consent is not something you can type. Ask the user to run `mokata approve <proposal-id>` in their
terminal, then re-call `reconfigure` with that `proposal_id` to apply it once.)

## 6. Report

Tell the user what changed (or that nothing did), and remind them to restart Claude Code if the
harness wiring changed so the SessionStart briefing reflects the new stack.
