---
name: setup
description: mokata · Guided first-run setup — detect your tools, show ONE plan of what to wire, ask one approval, then a tour on your own code. Asks once.
argument-hint: "[mode]   # seatbelt | standard | memory | full (default: full)"
allowed-tools: Bash, Read
group: setup
---

# mokata · setup (one plan, one approval, a real result on this repo)

You are setting mokata up in this repo. It is ONE step: show the whole plan, get ONE explicit
yes, apply exactly that plan. `mokata setup` takes `--yes`, so the ask is yours to make — do not
write without the yes, and do not ask a second time for the same run.

The mode comes from `$ARGUMENTS` (`seatbelt`, `standard`, `memory` or `full`). If `$ARGUMENTS` is
empty, use `full`.

## 1. Which route?

Read the cached plugin root: `cat ~/.mokata/plugin-root` → `ROOT`. The plugin's MCP server writes
it when it starts, and so does the SessionStart hook. If the file is missing or empty, search the
Claude Code plugins directory for a `mokata` plugin containing `src/mokata/__init__.py` and set
`ROOT` to it.

- `ROOT` found → **plugin route**, section 2.
- No plugin, and a `mokata` CLI on PATH → **CLI route**, section 3.

## 2. Plugin route

The plugin already wires the commands, skills, hooks and MCP server, so this step sets up this
repo only; the plan in 2b lists every file it would write.

**2a. Is the plugin's environment downloaded?** Check offline (this downloads nothing):

```bash
V="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$ROOT/src/mokata/__init__.py")"
uvx --offline --python ">=3.12" --from "mokata[full]==$V" python -c "" </dev/null >/dev/null 2>&1 && echo cached || echo downloading
```

If it printed `downloading`, tell the user exactly this one line and STOP — do not run anything
else, and never start the download yourself (the MCP server is the one thing that downloads it):

> mokata is still downloading — `/mokata:setup full` — costs: a one-time ~400 MB download (about 100 packages) into uv's cache, already under way: run it again when /mcp shows mokata connected, or select Reconnect there if it shows failed

**2b. Preview the whole plan (writes nothing).** Run it with the Bash tool's `timeout` set to
`600000`:

```bash
MOKATA_VIA_PLUGIN=1 sh "$ROOT/src/mokata/hooks/mokata-launch" setup claude --mode '<mode>' --plugin --preview --path .
```

Show the output **verbatim**. Its last line names the plan's digest.

**2c. One approval.** Ask the user for an explicit yes to that plan. If they decline, stop and do
not ask again.

**2d. Apply exactly that plan.** Same command, with `--yes --plan <digest>` instead of
`--preview`, and the Bash tool's `timeout` set to `600000`:

```bash
MOKATA_VIA_PLUGIN=1 sh "$ROOT/src/mokata/hooks/mokata-launch" setup claude --mode '<mode>' --plugin --yes --plan '<digest>' --path .
```

If it refuses because the plan changed, show the new plan and ask again — that is a new plan, not
the same run. Otherwise show the output verbatim: it ends with the tour on this repo and a closing
block. No restart is needed.

## 3. CLI route

```bash
mokata setup claude --mode '<mode>' --preview --path .
```

Show the plan verbatim, ask for ONE explicit yes, then run:

```bash
mokata setup claude --mode '<mode>' --yes --path .
```

Show the output verbatim. It ends with the tour on this repo. Then the user restarts Claude Code
once so the hooks load.

## 4. Next step

Point the user at `/mokata:brainstorm` to start their first governed change.
