---
name: session
description: mokata · Portable / shareable tagged sessions — package this session and resume it on another machine or hand it to a teammate. Asks first.
when_to_use: Engage when the user wants to package this session to continue on another machine, when they ask to share or hand off their session state to a teammate, or when resuming work from a session bundle pulled from another machine. Do NOT engage to push or commit anywhere without explicit approval, or to overwrite another machine's state without confirming the content hash.
group: sessions
---

> **mokata Agent Skill.** This is mokata's `session` capability, surfaced so Claude can engage it
> automatically when the moment fits. It runs the SAME protocol as the `/mokata:session` command,
> from one shared source — follow that protocol directly here; do not hand off to a parallel
> flow. mokata's non-negotiables still hold: MCP write proposals are staged for your approval (record tools and CLI writes are not); follow this capability's own gate.

⛭ mokata session active — gate: the whole bundle is secret-scanned on push; `session_push` and `session_pull` stage a proposal and `mokata session` asks or takes `--yes`

# mokata · session (carry your work to another machine — or a teammate)

Your session state (the resumable run checkpoint(s), the approved approach, the emitted spec,
and any in-progress brainstorm) lives under `.mokata/temp_local/` — local and gitignored, so it
doesn't travel. `session` packages it into a **machine-path-free, versioned, content-hashed,
provenance-stamped** bundle and shares it under a tag, so another machine (or a teammate) can
**pull** it and `mokata resume` continues exactly where you left off.


**Transports (where the bundle travels) — `--to` on push, `--from` on pull:**

- **`local`** (default) — a file under `.mokata/session-bundles/` on this machine.
- **`postgres`** — a **shared DB table** reached by a DSN env var (`MOKATA_SESSION_PG_DSN`, or the
  shared `MOKATA_PG_DSN`) so a whole team pushes/pulls one store. **Opt-in & local-first:** with
  no `psycopg`/DSN it **degrades clean** (a clear message, no crash) and **never** silently falls
  back to a less-secure store.

Both **push** and **pull** go through the write gate on every transport (`session_bundle`): the
bundle is secret-scanned, a secret blocks the write and approving it does not lift the block, and
`mokata session` asks at a terminal or takes `--yes`. On **pull** the bundle is untrusted: the
content-hash is verified (corruption is caught from any source), it's re-scanned and goes through
the gate again, and a **cross-codebase mismatch** (the bundle came from a different repo) is
refused unless `--force`. The HARD-GATE survives the trip: a not-yet-approved brainstorm stays **not** approved
after pull.

## 1. Resolve the engine

`${CLAUDE_PLUGIN_ROOT}` is NOT expanded inside command bodies, so discover the bundled engine:

- Read the cached plugin root: `cat ~/.mokata/plugin-root` → `ROOT`.
- If that file is missing/empty, find the plugin directory another way: search the Claude Code
  plugins directory for a `mokata` plugin that contains `src/mokata/__init__.py`, and set `ROOT`
  to it. (If a `mokata` CLI happens to be on PATH, you may use it directly.)
- Build the engine command using the **absolute interpreter**:

  ```bash
  PY="$(command -v python3 || command -v python)"
  mokata() { PYTHONPATH="$ROOT/src" "$PY" -m mokata "$@"; }   # skip when a `mokata` CLI is on PATH
  ```

## 2. Pick the sub-action from `$ARGUMENTS`

If `$ARGUMENTS` is empty, infer the sub-action from the conversation (save/share what was just worked on, or pick up a teammate's bundle); if it is still unclear, run `list` (read-only) and ask.

- **`list`** — show the tagged bundles + their resume point, **spanning local (+ shared Postgres
  when a DSN is set)**, read-only. If this repo still holds bundles in the REMOVED `vault`
  transport's store, `list` says so and names them rather than quietly listing short:

  ```bash
  mokata session list --path .
  ```

- **`push <tag> [--to local|postgres]`** — package THIS session under a tag on the chosen
  transport. A write — follow step 3.

- **`pull <tag> [--from …] [--into <repo>]`** — re-hydrate a bundle so `mokata resume` continues.
  A write on the target — follow step 3.

- **`name <tag> <new>`** — give a tagged session a human-friendly name (rename). A write
  — follow step 3. Idempotent; a name collision is **refused unless `--force`**; provenance is preserved and the content-hash is untouched. The name is what `push` /
  `pull` / `resume` and the status badge read, so you refer to work as `auth-refactor`, not a hash.

## 3. Push / pull / name (ask first)

1. **Preview first.** Show the user what would happen without writing — for a push, the tag,
   transport, and resume point; for a pull, the target repo and whether the codebase fingerprints
   match; for a name, the old → new tags. A **changed** re-push is refused unless `--force`; a
   **fingerprint mismatch** on pull is refused unless `--force`; a **name collision** is refused
   unless `--force` (each needs an explicit `--force`).
2. Ask the user to confirm explicitly. Do **not** proceed without a clear yes.
3. Only after that yes, apply (add `--to` / `--from` to choose the transport — default `local`):

   ```bash
   # push the current session (postgres is the shared team store):
   mokata session push '<tag>' --to local --yes --path .
   # add --force ONLY to overwrite a changed bundle; --author <name> for provenance.

   # pull + re-hydrate (default target = this repo; --into to target another):
   mokata session pull '<tag>' --from local --yes --path .
   # add --force ONLY to apply across a cross-codebase mismatch, after the user confirms.

   # rename a tagged session:
   mokata session name '<tag>' '<new>' --yes --path .
   # add --force ONLY to overwrite a colliding name, after the user confirms.
   ```

   A secret detected in the session blocks the write and approving it does not lift the block —
   if that happens, tell the user to remove it and try again. The Postgres transport
   needs a DSN in `$MOKATA_SESSION_PG_DSN` (or `$MOKATA_PG_DSN`); without it the command degrades
   clean — it does **not** fall back to local.

## 4. Report + continue

After a pull, tell the user that `mokata resume` (or `/mokata:resume`) now continues from the
bundle's resume point. After a push, remind them where the bundle lives for the other side to pull:
`local` → `.mokata/session-bundles/<tag>.json`; `postgres` → the shared DB (the teammate runs
`session pull <tag> --from postgres`).

## If this appears stuck

If a step appears stuck, or the harness stops it mid-run: run `mokata resume` (where the run stands and the gate that still applies) and `mokata approve --list` (anything waiting on a human). Run state, approvals and the audit ledger are kept on disk, so re-invoke `/mokata:session` to continue. Where the harness limits foreground time, start a long test run in the background; `mokata doctor` names a hung MCP server or a hook that is not firing.

## Rationalizations — stop if you catch yourself thinking any of these

| Excuse | Reality |
|---|---|
| "I'll push the bundle to sync quickly." | Push through `session_push`, which stages a proposal, or `mokata session push`, which asks or takes `--yes`. |
| "It's just my own state — secrets are fine in it." | The whole bundle is secret-scanned on push; a secret blocks the push and approving it does not lift the block. |
| "The other machine's state is stale — overwrite it." | Surface the content hash and CONFIRM before overwriting another machine. |

## Verification — confirm each before you claim this skill is done

Evidence, not "seems right" — check every box or say which is unmet and why:

- [ ] the bundle is path-free and content-hashed
- [ ] the secret scan passed (no secret in the bundle)
- [ ] each push/pull went through `session_push` / `session_pull` or `mokata session`
- [ ] an overwrite was confirmed against the content hash

## Contract

**CAN**
- package session state into a path-free, hashed bundle
- push/pull via the local/postgres transports (`session_push` and `session_pull` stage a proposal), and resume

**MUST NOT**
- push a bundle other than through `session_push`, which stages a proposal, or `mokata session push`, which asks or takes `--yes` (gate: write-gate)
- include a secret in a bundle (gate: secret-guard)
- overwrite another machine's state unconfirmed (advisory)

**DEPENDS ON**
- .mokata/temp_local/ state **(hard)** (advisory)
- transport availability (postgres DSN) — degrade to local with a note (advisory)

> Grounding: `(gate: …)` boundaries name the gate that backs them; `(advisory)` ones are protocol discipline this skill follows, not a hard block. What mokata enforces, and what it doesn't: [mokata.ai/security](https://mokata.ai/security/#what-mokata-enforces-and-what-it-doesnt). Gates cited above: `write-gate` — MCP write proposals are staged for your approval (record tools and CLI writes are not); `secret-guard` — a write that reaches mokata's write gate or the Claude Code `secret-guard` hook with a credential in it is blocked, and approving it does not lift the block.
