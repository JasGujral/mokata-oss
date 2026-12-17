---
name: sync
description: mokata · Flush the crash-safe team write journal to the shared DB and reconcile any compare-and-set conflicts by asking you. Team mode only; each flush carries the ledger id of its original approval.
argument-hint: "[--yes]"
allowed-tools: Bash, Read
group: team
---

# mokata · sync (flush + reconcile the team journal)

Reconcile team mode's write journal with the shared database. Team writes land in a
**crash-safe local journal first** (so offline never blocks); `mokata sync`
is the **manual flush + reconcile**:

- **Flush** the journaled writes to Postgres in one batch. A flushed write carries the **ledger id of
  its original approval**, and a **per-publish secret-scan** still applies.
- **Reconcile** any **compare-and-set conflict** (a teammate changed the same memory row) by
  asking you: keep your local version (overwrite remote) or keep remote. A conflict you don't
  decide stays deferred for a later interactive run.
- **Recover** any rows the old fallback stranded in the local floor, flushing them the same way.

Team mode only — in **local** mode `sync` is a no-op (zero-config is untouched). When the
connection isn't healthy the flush is **skipped** (work-locally; nothing lost) and the state is
reported.

## 1. Resolve the engine

`${CLAUDE_PLUGIN_ROOT}` is NOT expanded inside command bodies, so discover the bundled engine:

- Read the cached plugin root: `cat ~/.mokata/plugin-root` → `ROOT`. If missing/empty, search the
  Claude Code plugins directory for a `mokata` plugin containing `src/mokata/__init__.py`. (If a
  `mokata` CLI is on PATH, use it directly.)
- Define the engine as a shell FUNCTION on the **absolute interpreter** — arguments then reach
  it as separate words, never re-parsed by `eval`:

  ```bash
  PY="$(command -v python3 || command -v python)"
  mokata() { PYTHONPATH="$ROOT/src" "$PY" -m mokata "$@"; }   # skip when a `mokata` CLI is on PATH
  ```

## 2. Flush + reconcile

```bash
# interactive: prompts per conflict (keep local / keep remote)
mokata sync
# --yes: non-interactive flush; conflicts are DEFERRED, not overwritten
mokata sync --yes
```

If `$ARGUMENTS` is empty, run the bare `sync` (interactive — it asks per conflict); pass `--yes`
only when the user asked for a non-interactive flush in the conversation.

Show the output **verbatim** — it leads with the connection **health** verdict (the SAME one the
badge / `mokata mode` / `mokata doctor` show), then the flush + reconcile summary. If a conflict is
**deferred**, tell the user to re-run `mokata sync` interactively to decide it — do **not**
hand-edit the shared database to force a winner.

## Notes

- **Offline never blocks:** writes are journaled locally and reconciled later.
- **Conflicts:** resolving one is a real decision, recorded on the audit ledger; `--yes` defers
  it rather than picking a winner.
- **Health everywhere:** a broken connection is highlighted in the statusline badge (⚠), `mokata
  mode`, `mokata doctor`, and the SessionStart briefing — all from the same probe.
