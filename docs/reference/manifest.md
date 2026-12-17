# Reference: manifest & configuration

mokata's configuration is a committed, reviewable artifact under `.mokata/`. The manifest
is validated by a built-in structural validator; when `jsonschema` is installed it adds a
richer pass, and its absence is degraded over (never fatal).

## `.mokata/` layout

Everything mokata creates as its own data lives under `.mokata/`, with a clear
**committed vs. transient** split inside it:

| Path | What | Tracked? |
|---|---|---|
| `manifest.json` | the stack manifest (below) | **committed** |
| `constitution.md` | governing articles, read before non-trivial work | **committed** |
| `.gitignore` | ignores `temp_local/` (shipped by `mokata init`) | **committed** |
| `mokata-stack.json` | a stack you chose to export here (optional) | **committed** |
| `mcp.json` | external MCP servers for mokata to discover and route to (optional) | **committed** |
| `steering.md` | free-form steering notes, a rules tier read with the constitution (optional) | **committed** |
| `backups/` | `mokata memory export` backups — `memory-<UTC>.json`, UTC-stamped so a new backup never clobbers a prior one | **committed** (your choice) |
| `vault/` | the design-artifact vault (`mokata vault push`) + `vault/sessions/` for vault-transport session bundles | **committed** |
| `session-bundles/` | `mokata session push --to local` bundles | **committed** (your choice) |
| `skills/` | skills you authored with `mokata skill author` | **committed** |
| `secret-ignores.json` | secret-scan ignores recorded by `mokata secret ignore` (hash + file + reason) | **committed** (on purpose — a teammate inherits the same exemptions) |
| `temp_local/` | all transient/runtime data (below) | **gitignored** |

Everything above `temp_local/` sits at the `.mokata/` root **on purpose**: a backup, a shared
design artifact, a session bundle and an authored skill are things you may want to commit and
travel with the repo, so they are deliberately outside the gitignored transient tree.

`temp_local/` (transient, regenerated as you work — safe to delete) holds:

| Path | What |
|---|---|
| `temp_local/state/` | pipeline state (JSON) — see below |
| `temp_local/audit/ledger.jsonl` | the append-only audit ledger |
| `temp_local/memory/memory.db` | SQLite memory backend |

State files include `approved_approach__<run_id>.json` (brainstorm handoff), `emitted_spec__<run_id>.json`,
`tdd_phase__<run_id>.json` (the run's RED/GREEN record), `gate_override__<run_id>.json` (a session's
`mokata gate override`), `write_proposal__<id>.json` (a write awaiting a human-minted approval),
`spec_corpus.json` (the saved-spec corpus the regression guard checks a change against), `memory_stats.json`, `knowledge_index.json`, `story_analysis__<id>.json`, `undo_log.json`,
and `pipeline_run__<id>.json` (resume checkpoints). They're runtime artifacts, not config —
hence `temp_local/`. (A user-set `tools.<id>.config.path` can point a backend
elsewhere; that's the user's explicit choice, overriding the default location.)

> **Harness wiring is *not* mokata data.** `mokata setup claude` writes `.claude/commands/`,
> `.mcp.json`, and `.claude/settings.json` — these are **Claude Code's** config and must live
> at those exact paths, so they stay there by necessity (not a violation of the `.mokata/`
> invariant). `.mokata/` holds mokata's own data; the harness owns its wiring.

## Manifest schema

```json
{
  "manifest_version": 1,
  "mokata": { "version": "0.0.14" },
  "profile": "full",
  "layers": {
    "engine":     { "enabled": true },
    "knowledge":  { "enabled": true },
    "memory":     { "enabled": true },
    "governance": { "enabled": true }
  },
  "capabilities": {
    "code_graph": {
      "description": "…",
      "layer": "knowledge",
      "fallback": ["code-review-graph", "serena", "ast", "ripgrep", "grep"]
    },
    "memory_store": {
      "description": "…",
      "layer": "memory",
      "fallback": ["sqlite"]
    }
  },
  "tools": {
    "grep": {
      "provides": "code_graph",
      "kind": "builtin",
      "version": null,
      "enabled": true,
      "detect": { "type": "always" }
    }
  },
  "settings": { }
}
```

### Top-level fields

| Field | Type | Notes |
|---|---|---|
| `manifest_version` | int | currently `1`. **An exact-equality check** — this build reads manifest v1 and refuses any other value (it is not a range; the shared *team-DB* schema is the only thing versioned as a range) |
| `mokata.version` | string | the mokata version that wrote it |
| `profile` | string | `minimal` / `standard` / `full` / `custom` |
| `layers.<name>.enabled` | bool | one of `engine`, `knowledge`, `memory`, `governance` |
| `capabilities.<need>` | object | `description`, optional `layer`, required `fallback[]` |
| `tools.<id>` | object | `provides`, `kind`, `version`, optional `enabled`, `detect` |
| `settings` | object | the generic toggle store (below) |

### Capability fields

- `fallback` — ordered provider ids (most-preferred first); this **is** the precedence the
  router honors (H6).
- `layer` — the owning layer; the capability is routable only while that layer is enabled
  (K1). If a layer is declared on a capability it must exist in `layers`.

### Tool fields

- `provides` — the capability id this tool serves.
- `kind` — one of `mcp`, `cli`, `library`, `builtin`, `external`.
- `enabled` — per-tool toggle (default `true`); a disabled tool is treated as absent and
  the router degrades to the next provider (K1).
- `detect` — `{ "type": "command"|"python_module"|"path"|"python_files"|"always", "name": "…" }`
  (`name` required for `command`/`python_module`/`path`; not used by `python_files`/`always`).
  ⚠ The `obsidian` strategy was **removed in 0.0.18** with the backend it detected. A manifest
  written by an older mokata may still declare it; such a manifest **still parses** (so the
  repair commands stay runnable) and the strategy simply detects nothing.
- `config` — optional per-tool block read by the backend builders (Stage 24A). Defaults are
  unchanged when it's absent:
  | Tool | Key | Effect |
  |---|---|---|
  | `sqlite` | `config.path` | custom SQLite database path (`~` is expanded) |
  | `postgres` | `config.dsn_env` | **name of an env var** holding the DSN for the hosted Postgres backend |
  | `pgvector` | `config.dsn_env`, `config.embedder` | the vector-backed Postgres store: the env-var **name** for the DSN, plus the embedder to index with (default `auto` — `model2vec` when the `mokata[embeddings]` extra is present, else the hashing floor) |

  **Never put a secret (an inline DSN, password, or token) in the manifest** — it's a
  committed artifact, and `mokata config set` refuses a change whose new manifest contains
  one. A remote store (Postgres) is opt-in `external` and degrades to the SQLite floor if `dsn_env` is unset, `psycopg` (the optional
  `mokata[postgres]` extra) is absent, or the database is unreachable.

## Settings (the generic toggle store)

`settings` is an open-ended key/value block. The user-facing keys mokata reads:

| Key | Shape | Default | Feature |
|---|---|---|---|
| `memory` | `{persistent: bool, decision: bool, episodic: bool}` | all on | per-type memory toggles (C9) |
| `ux.progress` | `"terminal"`/`"ide"`/`"both"` | `terminal` | where `mokata watch` shows the run: terminal lanes, the IDE's Sessions screen, or both. Any other value is refused (`config set` rejects it; a stored one makes `mokata watch` refuse with the fix) |
| `ux.statusline` | bool | `true` | the always-on pipeline-stage badge (Stage 54b) — opt-out |
| `ux.badge_verbosity` | `"full"`/`"minimal"` | `full` | badge detail: `full` (everything on) or `minimal` (just the current stage) — opt-DOWN; any other value reads as `full` |
| `ux.notify` | bool | `true` | notify you when it is YOUR move (a write waiting for your approval, or a CLI prompt) — opt-out. **The desktop notification itself is macOS and Linux only**: mokata raises it with `osascript` (macOS) or `notify-send` (Linux). **Windows ships no visual arm** — a toast would require handing PowerShell a script string, which mokata's notifier forbids, or a third-party dependency. On Windows this setting still gates the *sound* below |
| `ux.notify_audio` | bool | `true` | play a sound with the notification; `false` keeps the notification, silent — opt-out. macOS `afplay`, Linux `canberra-gtk-play`/`paplay` (else the terminal bell), **Windows `winsound.MessageBeep`** — stdlib, so no dependency is added. ⚠ On Windows the sound is **the whole channel** (there is no banner), and a successful call means the sound was *queued with the OS*, not that anything was audible — a muted device or a session with no audio endpoint reports nothing back |
| `ux.notify_level` | `"harness-silent"`/`"all-waits"`/`"all-prompts"` | `all-prompts` | what notifies: only waits the harness leaves silent, every wait, or waits + prompts; any other value reads as `all-prompts` |
| `review.independent` | `"on"`/`"off"` | `on` | run the closing `/review` as a fresh-context subagent (`on`) or the inline two-pass (`off`); any other value reads as `on` |
| `review.whole_code` | `"on"`/`"off"` | `on` | run the whole-code pass after the two review passes: a read-only reviewer reads the change against facts from the whole code, and its High and Med findings fail the review (`on`), or skip it (`off`); any other value reads as `on` |
| `review.verdict_max_age_hours` | hours, or `0`/`"off"` | `24` | how old a recorded review PASS may be and still satisfy the ship gate. Past the bound it blocks as stale and names when it was recorded. `0`/`"off"` disables the bound; an unreadable or nonsense value falls back to the default, so a broken setting can never silently switch the freshness check off |
| `brainstorm.auto` | `"on"`/`"off"`/`"ask"` | `on` | auto-engage brainstorm when exploring: `on` (dive in), `ask` (offer first), `off` (never) |
| `route.hint` | `"on"`/`"off"` | `on` | one line naming the mokata command a prompt looks like, at a session's first prompt or a stage change — at most once per command per session, never on a `/` command, silent when no command is a confident match; `off` silences it |
| `governance.output_density` | bool | `false` | output-density compression (F4) |
| `graph.required` | bool | `true` | REFUSE a degraded (grep-floor) blast radius as decision input in brainstorm Lens-1 / spec-check / domain classification (GR.S3) — opt-out; the escape is a ledgered `--allow-degraded` |
| `specs.commit` | bool | `false` | opt-in (L7b): on approval, the APPROVED spec (criteria, `tasks[]`, `clarifications[]`, plan hash) is also written to the tracked `.mokata/specs/<run>.json` in the same commit, and amendments update it. `mokata docsync` and `mokata ci-check` read `.mokata/specs/` when present; without it they print "no committed specs — spec drift not checked" (exit 0, never silent). Off by default: specs stay in `.mokata/temp_local/` |
| `governance.karpathy.<id>` | bool per gate id | all on | Karpathy gate toggles (G3) — ids: `think-first`, `simplicity`, `surgical-scope`, `verify` |
| `trust.<surface>` | `"read-only"`/`"propose-only"`/`"gated-write"` | `gated-write` | trust dial for a whole write **surface** — `mcp` or `cli` (K3/SI.4) |
| `trust.<tool>` | `"read-only"`/`"propose-only"`/`"gated-write"` | the surface's level | trust dial for ONE tool (e.g. `remember`, `session_push`) — **overrides** the surface default |

`trust` is one flat map; a key is either a surface or a tool name, and the tool wins:

```json
"trust": { "mcp": "propose-only", "remember": "read-only" }
```

Resolution is **the tool's own level → the surface's → `gated-write`**. It is enforced by the
`WriteGate`, so a `read-only` tool cannot write even with a valid approval. A **secret** in the
content is a hard block at every level.

**What the levels do on the `mcp` surface** is on [the trust page](../security.md#the-trust-dial). On **`cli`**, the dial is **not yet
enforced**: `trust.cli` is accepted and validated, and writes carry their tool identity, but no
CLI command builds a policy from it today. And the harness's **native `Write`/`Edit`** are outside
the dial **entirely** — those are policed by the PreToolUse hooks (the
[`secret-guard` and the `gate-guard`](../security.md)), not by `trust`. `mokata doctor` prints this
same surface truth as an `info` finding whenever `settings.trust` is set.

The store is intentionally open-ended so future settings (e.g. an execution-mode default)
read from it the same way.

## Settings owned by their own commands

These live in the same `settings` block, but they are **not** part of the `mokata config wizard`
walk — each is written by the command that owns it, because setting it by hand is either unsafe
(a mode switch has a fail-closed preflight) or meaningless (a project identity a joiner must
inherit, not invent). They are listed here so the block above is a complete picture, not so you
edit them directly.

| Key | Shape | Default | Written by |
|---|---|---|---|
| `mode` | `"local"`/`"team"` | `local` | `mokata mode set local\|team` — a team switch is **fail-closed** behind its preflight |
| `project.id` | string | derived | `mokata team init` — a joiner **inherits** it (see [multi-project](../how-to/multi-project-shared-backend.md)) |
| `audit.shared` | bool | `false` | `mokata audit --consent grant` — opt in to publishing your audit entries to the team's own Postgres |
| `audit.dsn_env` | string | — | team setup — the **name of an env var** holding the shared-audit DSN, never the DSN itself |
| `audit.standing_consent` | bool | `false` | `mokata audit --consent grant\|revoke` — the standing audit-publish consent: a batched publish inherits it instead of asking each time (the per-publish secret scan still runs); revocable any time |
| `team.dsn_env` | string | — | `mokata team connect` — the canonical **name of the env var** holding the team DSN, never the DSN itself (`tools.postgres.config.dsn_env` is read after it) |
| `access.grants` | map: scope (or `scope:category`) → role → identities | unset | the team's config — scoped access, CODEOWNERS-style; roles `viewer` ⊂ `editor` ⊂ `approver` ⊂ `promotion-approver`; fail-closed in team mode (no grant means deny) |
| `baseline.test_command` | string | — | `mokata config set` (a **trusted key**: it decides what mokata records as RED or GREEN, so changing it needs your approval passphrase, or an approved MCP `config_set` proposal; `settings.python` and `baseline.silence_seconds` are trusted the same way) — the test command `mokata baseline` runs (mokata never guesses a framework); on Windows every program in it is resolved from PATH or the line is refused — see [Platform support](platform-support.md) |
| `memory.embedder` | string | unset (`off`) | `mokata setup claude --mode memory\|full` (sets `auto` when the extra is installed), the onboarding wizard's offer, or `mokata config set`. The **opt-in** semantic retrieval tier — `model2vec:<model>` (real meaning, needs the `mokata[embeddings]` extra) or `hashing` (the zero-dep token-hash floor, **not** semantic). Unset means recall ranks lexically only; `mokata doctor` prints the resolved tier, and changing it is done with [`mokata memory reembed`](cli.md#mokata-memory-reembed-yes) |
| `execution.default` | string | `sequential` | `mokata config set` — the default execution mode a run uses (`mokata exec`) |
| `execution.model_routing` | bool | `false` | `mokata config set` — per-task model routing for a run; opt-in, off means no routing |
| `execution.worktrees` | bool | `false` | `mokata config set` — opt-in worktree isolation for parallel / fan-out tasks; off runs them in place |

## Profiles (deterministic enabled sets)

| Profile | Layers | `code_graph` chain | `memory_store` chain |
|---|---|---|---|
| `minimal` | engine, governance | — | — |
| `standard` *(default)* | all | ast → ripgrep → grep | sqlite |
| `full` | all | code-review-graph → serena → ast → ripgrep → grep | sqlite |
| `custom` | all | full chains (hand-tune) | full chains (hand-tune) |

grep is the universal floor for `code_graph` — with the embedded stdlib-**AST** backend one step
above it, answering structural queries on Python repos without any external graph tool. SQLite
(stdlib) is the guaranteed floor for `memory_store`. See [how-to: configure a profile](../how-to/configure-a-profile.md).

## Reading & setting config

`mokata config get <dotted.key>` prints a value; `mokata config set <dotted.key> <value>`
updates it. `set` previews the old→new change and asks (`--yes` answers it on the command
line), validates the result, and refuses a secret. For
example:

```bash
mokata config set tools.sqlite.config.path ~/data/mokata.db
mokata config set tools.postgres.config.dsn_env MOKATA_PG_DSN   # env-var name, not a DSN
```

See [how-to: configure storage backends & paths](../how-to/configure-storage-backends.md).

## Sharing a stack

`mokata export [file]` writes the current manifest as a shareable artifact;
`mokata import <file>` validates it and applies it as this repo's config (it asks, or takes
`--yes`; it rejects an invalid manifest). See [Community stacks](../how-to/community-stacks.md).
