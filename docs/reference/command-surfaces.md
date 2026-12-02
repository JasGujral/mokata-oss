# Reference: command surfaces (CLI ↔ slash ↔ MCP)

mokata's **hard rule** is that every user-facing capability is reachable from *inside* Claude
Code — as a `/mokata:…` slash command and/or a native MCP tool — not CLI-only. The CLI stays
the secondary "use-anywhere" surface; the harness is the primary one. Two commands —
[`approve` and `gate`](#deliberately-human-only-no-mcp-tool-no-slash-command) — are deliberately
exempt: a surface the *model* can call is not a gate the model is under.

> **Command form ↔ install route.** Installed as the Claude Code **plugin**, commands are
> namespaced — `/mokata:<name>`. Installed via the pip-first `mokata setup claude` path (the
> supported route today), they render **bare** — `/<name>` (drop the `mokata:` prefix). This
> reference uses the namespaced form throughout.

**Beyond Claude Code (Stage 63):** the same `/mokata:` command set is materialized into each
supported agent's **native** surface — Cursor `.cursor/commands/*.md`, Copilot
`.github/prompts/*.prompt.md`, Windsurf `.windsurf/workflows/*.md`, Gemini
`.gemini/commands/*.toml`, Codex `.codex/prompts/*.md`, and Aider reference prompts — via
`mokata setup <agent>`. The MCP tools register where the agent speaks MCP (`claude`, `cursor`,
`gemini`); otherwise a documented manual step. Where an agent lacks a capability the harness
boundary says so. See
[Use mokata with other AI agents](../how-to/use-with-other-agents.md).

This table is generated from the **coverage matrix** in `mokata.parity` (the single source of
truth). A CI parity test derives the command set from the live CLI parser and **fails** if any
command lacks a Claude Code surface *or* an explicit exemption — so a missing
surface is a failing test.

**The MCP surface today: 73 tools — 46 read and 27 write.** No MCP tool approves (the in-chat
`approve` tool was deleted at 0.0.30; approving takes your approval passphrase). The registry in `mokata.mcp.registry` is the single source of that
count.
Every tool's parameters, allowed values, refusals and an example call are in the generated
[MCP tool reference](mcp-tools.md).

**How surfaces are chosen:** inspection → an MCP **read** tool; a durable write → an MCP
**write** tool (it goes through the WriteGate, which secret-scans the content) or a slash that
drives the CLI path; a workflow/interactive phase → a `/mokata:…` **slash** command. What waits
for your approval and what writes directly is on
[the trust page](../security.md#what-mokata-enforces-and-what-it-doesnt).

## User-facing commands

| CLI command | Slash | MCP read | MCP write |
|---|---|---|---|
| `brainstorm` | `/mokata:brainstorm` | — | — |
| `onboard` | `/mokata:onboard` | — | — |
| `run <skill>` | `/mokata:<skill>` (each skill) | — | — |
| `enter` | `/mokata:enter` | — | — |
| `exec` | `/mokata:exec` | — | — |
| `chain` | `/mokata:chain` | — | — |
| `playbook` | `/mokata:playbook` | — | — |
| `resume` | `/mokata:resume` | — | — |
| `skill` (author) | `/mokata:skill-author` | — | — |
| `update` | `/mokata:update` | — | — |
| `version` | `/mokata:version` | — | — |
| `init` | `/mokata:init` | — | `init` |
| `setup` | `/mokata:setup` | — | — (the guided first-run wizard) |
| `tour` | `/mokata:tour` | `tour` | — |
| `menu` | `/mokata:menu` | — | — (the command palette: every command + skill with gate markers) |
| `docs` | `/mokata:docs` | — | — (a docs pointer — topics + their site URLs; no fetch, no bundled content) |
| `docsync` | `/mokata:docsync` | — | — (the audit is the surface; the reconcile fix rides the existing write path) |
| `mode` | `/mokata:mode` | — | — (local\|team + the fail-closed team-readiness preflight; `set` drives the same CLI path) |
| `sync` | `/mokata:sync` | — | — (team-mode only: flush the local write journal to the shared DB; conflicts are a human decision, not last-writer-wins) |
| `reconfigure` | `/mokata:reconfigure` | — | `reconfigure` (idempotent + reversible) |
| `query` | — | `query` | — |
| `status` | — | `status` | — |
| `doctor` | — | `doctor` | — |
| `coverage` | — | `coverage` | — |
| `budget` | — | `budget` | — |
| `audit` | — | `audit` (`team=true` → team-wide who-did-what over the **shared** log) | `audit_share` — publish your new local entries to the team's **own** shared log (Stage 71): append-only + per-actor + namespaced (conflict-free), secret-scanned egress; opt-in; the DSN secret is never stored |
| `preview` | — | `preview` | — |
| `progress` | `/mokata:progress` | `progress`, `lanes` | — |
| `watch` | `/mokata:watch` (runs `mokata watch --open`: the IDE's Sessions screen) | `lanes`, `ide_sessions` (the data; an MCP call starts no server) | — |
| `govern` | `/mokata:govern` | `govern` | — |
| `rules` | — | `rules` | — |
| `skills` | — | `skills` | — |
| `suggest` | — | `suggest` | — |
| `lat-check` | — | `lat_check` | — |
| `index` | — | `index_status` (a diff; the durable rebuild stays CLI) | — |
| `baseline` | — | `baseline` | — |
| `ci-check` | — | `ci_check` | — (a PR check; reuses the gates, posts nothing; Ctrl-C ends it with no verdict, exit 2. Its spec-awareness and spec-drift legs also run in `worktree test` as the merge's spec evidence) |
| `sessions` | — | `sessions` | — |
| `windows` | — | `session_windows` | — (the LIVE Claude Code windows on this repo — each is its own MCP process; transient registry upkeep) |
| `plan` | — | `plan_list`, `plan_show` | — (`plan export` is a user-run CLI copy into a committable `plans/`) |
| `decompose` | `/mokata:decompose` | `decompose` (proposes the split) | — (confirm and run via `decompose --run` / exec) |
| `mcp` | `/mokata:mcp-repair` | — | — (repair is CLI-driven; a self-repair *server* tool can't run when the server is what's down) |
| `config` | — | `config_get` | `config_set` |
| `memory` | — | `recall` | `remember`, `memory_export`, `memory_import`, `apply_proposal` |
| `vault` | `/mokata:vault` | `vault_list`, `vault_search` | `vault_push`, `vault_pull` |
| `session` | `/mokata:session` | `session_list` (spans local + remote transports), `session_save` (a local snapshot of your own in-flight session, recorded directly; pushing it is the proposal-staged step) | `session_push`, `session_pull`, `session_name` (secret-scanned on every transport — local/vault/postgres; hash-verified, with a cross-codebase mismatch surfaced on pull) |
| `export` | — | `export_preview` | `export_stack` |
| `import` | — | — | `import_stack` |
| `stacks` | `/mokata:stacks` | `stacks_list`, `stacks_search`, `stacks_show` (a curated, versioned `index.json`) | `stacks_install` — the secret-scanned adopt path (reuses `apply_manifest`). No hosted marketplace: publish over git/the vault; discover a curated index |
| `team` | `/mokata:team` | — | — (the slash drives the same CLI path: **join** — adopt→connect→vault→onboard→doctor, degrade-clean, idempotent, reversible — plus adopt / connect / disconnect, secret-scanned. Managed Postgres via an env-var DSN: mokata hosts nothing and the DSN is never stored) |
| `spec` | `/mokata:spec` | — | `spec_emit`, `spec_amend` (the completeness gate, then the write of the spec that `spec-persisted`, `spec-scope` and `spec-check` read; `mokata spec emit --file` is the use-anywhere CLI twin) |
| `spec-check` | — | — | `spec_check` (deviation gate on a conflict) |
| `reset` | — | — | `reset` |

An MCP **write** tool returns the staged change plus a `proposal_id`; to commit, *you* run
`mokata approve <proposal-id>` in your own terminal and the model then re-calls the tool
referencing that `proposal_id`. The approval is single-use and content-hashed (change an argument
and the id changes). What each approval covers, which tools stage and which write directly is on
[the trust page](../security.md#what-mokata-enforces-and-what-it-doesnt).

`approve=true` / `confirm=true` are not parameters of a write tool: a call that carries one is refused
as an invalid argument, and an approval is only ever a `proposal_id` the person minted. See [`mokata approve`](cli.md#mokata-approve-proposal-id-yes-actor-who).

**Project scoping of the shared backends (Stage 71a).** The `memory`, `session`, and `audit --team`
review surfaces are scoped by a stable **project key** (`settings.project.id`, else derived from the
git remote / repo path) so one shared Postgres DSN safely hosts many projects. Each defaults to the
**current project**, with `--all` / `--project <id>` / `--list-projects` escapes on the CLI; the MCP
reads (`recall`, `session_list`, `audit`) resolve the current project the same way. No new
commands/tools — the scoping is a filter on the existing surfaces, so parity is unchanged. See
[Multi-project on one shared backend](../how-to/multi-project-shared-backend.md).

## Deliberately human-only (no MCP tool, no slash command)

Two commands break the hard rule **on purpose**, and the asymmetry is the point: an in-harness
surface for either would hand the model the key to its own constraint. Both are exempted in the
matrix with exactly that rationale, and the parity test asserts the exemption stands.

| CLI command | Why it has no in-harness surface |
|---|---|
| `approve` | It mints the approval a staged MCP write waits for. The model may only *reference* the approval by id. The write tools' propose path **is** its in-harness surface: they hand back a `proposal_id` and tell the model to ask you to run the command. Since 0.0.30 an approval takes your **approval passphrase**, and the in-chat `approve` MCP tool is **deleted**. |
| `gate` | `gate status` / `gate override <gate> --reason "<why>"` / `gate clear` govern the run-state gates the [`gate-guard` hook](../how-it-works/skills-and-gates.md#the-gate-guard-the-gates-enforced-on-native-edits) enforces on native `Write`/`Edit`. A model-invocable override would make a structural gate advisory again — so the override is a command run at a terminal, session-scoped and ledgered. There is no env-var kill switch either. The hook itself needs no surface: `mokata setup` wires it. `gate check <gate>` is the exception: it runs one frontend/backend domain gate on the repo and overrides nothing — its exit code is the verdict. |

## Intentionally CLI-or-hook (install / diagnostic plumbing)

These are **not** gaps — they are explicitly classified as plumbing, each with a
rationale, and the parity test asserts they carry an exemption:

| CLI command | Why it stays CLI/hook-only |
|---|---|
| `unsetup` | Install plumbing — reverses `setup`; a harness-config + filesystem teardown run from the shell. |
| `worktree` | Git/filesystem plumbing — `worktree create` runs `git worktree add` to give a window its own working tree; a shell action that asks at a terminal (or takes `--yes`), outside the WriteGate's data model. Its in-harness **detect + offer** is surfaced by `session_windows` and the SessionStart briefing, which point you at this command. |
| `harness` | Diagnostic plumbing — prints the harness capability matrix (the boundary mokata runs inside); host introspection. |
| `route` | Diagnostic plumbing — resolves a capability to its concrete tool + fallback chain; internal routing introspection. |
| `detect` | Diagnostic plumbing — probes tool presence on the host; an environment scan. |
| `validate` | Diagnostic plumbing — parses + validates the committed manifest; a lint/CI check. |
| `bench` | Diagnostic plumbing — measures local wall-clock latency of the hot paths against their budget, with no in-harness workflow analogue. (Distinct from `budget`, which is *tokens* and has a read tool.) |
| `release-check` | Release plumbing — a pure/offline preflight asserting every version field equals the intended tag; run in CI during a release cut, the version mirror of `validate`. |
| `branch-protection-check` | Release plumbing — a preflight asserting the public mirror's default branch is protected before a cut; run from the shell by the release script. |
| `bootstrap` | Hook plumbing — prints the SessionStart briefing; invoked *by* the SessionStart hook, never typed by a user. |
| `graph` | Adoption plumbing — `graph adopt` is a durable manifest write (the same class as `reconfigure` / `config set`) that asks at a terminal or takes `--yes`; the detect-and-**offer** path already surfaces it in-flow at setup. `graph status` is diagnostic and overlaps `index` / `doctor`'s backend line. The embedded AST floor answers without adoption, so no in-harness surface is a gap. |
| `migrate` | Migration plumbing — a **one-time** move of a **deprecated** channel (`vault`) into the canonical store, run from the shell. The detect-and-offer **is** in-harness: the once-per-repo deprecation warning a read emits names this command (the `worktree` pattern), so the gap is disclosed. It retires with the channels at 0.0.18. |
