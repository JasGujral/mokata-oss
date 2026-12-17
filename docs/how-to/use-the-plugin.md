# Using mokata in Claude Code (the plugin)

mokata runs the whole spec-driven TDD workflow **inside Claude Code** — slash commands for the
workflow and hooks that run automatically. Install it as a Claude Code **plugin** (two in-app
commands), or wire it in from an isolated CLI install with
[`mokata setup claude`](use-without-plugin.md). The [CLI](../reference/cli.md) comes last: it's the engine's
mechanics for scripting and inspection outside any harness, not the primary way to build.
(Inside Claude Code, **Claude is the brain**; mokata's own commands do not call a model — see
[How mokata uses an LLM](../concepts/execution-model.md).)

## Install

<!-- mokata:directory-listing:start -->
> **Installs today as a Claude Code plugin** from mokata's own marketplace — inside Claude
> Code run `/plugin marketplace add JasGujral/mokata-oss`, then `/plugin install mokata@mostack`
> (the plugin starts its MCP server through `uvx`, so [`uv`](https://docs.astral.sh/uv/) must be
> on PATH).
> ⏳ **Pending: the community-marketplace listing** (pending submission) — mokata is not yet
> listed in Claude's community plugin marketplace; until it is, use the two commands above.
> _(This notice auto-flips once the listing exists — single source:
> `scripts/directory_listing.py`.)_
<!-- mokata:directory-listing:end -->

Details: [Install the plugin](install-mokata.md#install-the-claude-code-plugin). **Or**, from the CLI — installed isolated, never
into your project's venv:

```bash
pipx install mokata              # or: uv tool install mokata
                                 # (or on macOS/Linux: brew install JasGujral/mokata/mokata)
                                 # plain `pip install mokata` last: inside a project venv it mixes
                                 # mokata's deps into yours
mokata setup claude              # wires commands + skills + MCP + statusline — asks, or takes --yes
# restart Claude Code, then:
mokata mcp status                # expect: mokata-mcp: REGISTERED ✓ … connected ✓
```

This wires the *same* slash commands, Agent Skills, MCP tools, and hooks the plugin does — use one
route per repo, not both. Full
narrative: **[Getting started](../getting-started.md)** · full detail:
[Use mokata without the plugin](use-without-plugin.md).

> **Skills stay fresh on update.** Re-running `mokata setup claude` after upgrading mokata is a
> **sync**: it (over)writes the current mokata Agent Skills **and prunes any old/removed mokata
> skills** so you don't keep seeing stale ones. The prune is **marker-based** — only
> mokata-authored skills are touched, so **your own skills are left alone** — and the
> removal is shown with the rest of the setup plan before you confirm it. Note: Claude Code
> **caches the skill list**, so **restart Claude Code** after the sync to see the change.

> **Command form ↔ install route.** The tables below use the **plugin** render, `/mokata:<name>`.
> Installed as the plugin, that is what your `/` menu shows. Via the `mokata setup claude` route
> the commands appear **bare** — `/<name>` (drop the `mokata:` prefix).

## What you get

### 1. Slash commands (the workflow)

Each runs standalone — no full-pipeline prerequisite, and each applies its own gate:

| Command | What it does | Gate id |
|---|---|---|
| `/mokata:brainstorm` | Socratic, one-question-at-a-time exploration; proposes 2–3 approaches | `approach-approval` (HARD-GATE) |
| `/mokata:spec` | Draft the spec from the approved approach | `completeness` |
| `/mokata:test` | Generate/define tests for the acceptance criteria | `red-before-green` |
| `/mokata:develop` | Implement against the failing tests | `no-code-without-failing-test` |
| `/mokata:review` | Review a diff in two passes: spec-compliance, then quality | `spec-then-quality` |
| `/mokata:debug` | Root-cause-before-fix with N-strikes escalation | `repro-first` |
| `/mokata:optimize` | Measure-first optimization (keep only if faster + behavior preserved) | `measure-first` |
| `/mokata:bug` | Reproduce-first bug fix with label progression | `reproducer-required` |

**Observability (reads, no gate):**

| Command | What it does |
|---|---|
| `/mokata:progress` | The 7-phase tracker **and** the parallel-agent lanes (running / done / blocked) |
| `/mokata:watch` | Open the `mokata ide` window on its Sessions screen for the run (re-uses the open window) |
| `/mokata:govern` | The governed-state view — rules, memory-by-kind, read/write ratio, pending proposals |

`/mokata:progress` and `/mokata:govern` call mokata's MCP tools (`govern` also writes its own dashboard page under `.mokata/temp_local/`) (`progress`/`lanes`/
`govern`) so you watch the governed fan-out **without leaving Claude Code**; `/mokata:watch` runs
`mokata watch --open`. These views only read run state.

**Workflow & utilities (slash commands):**

| Command | What it does |
|---|---|
| `/mokata:enter` | Enter the pipeline at a phase (only that phase's gates apply) |
| `/mokata:exec` | Show or choose the execution mode — sequential (default) or parallel subagents |
| `/mokata:decompose` | Split the approved spec into independent subtasks + a dependency plan, then confirm to run |
| `/mokata:chain` | Plan a manual chain of skills; each step keeps its own gate |
| `/mokata:playbook` | Run the full v1 story end-to-end (integration check) |
| `/mokata:resume` | Preview where a run resumes — the phase + the gate that still applies |
| `/mokata:skill-author` | Author a new skill test-first (RED-GREEN-for-docs); the write asks you to confirm (or takes `--yes`) |
| `/mokata:update` | Update mokata — the plan and release notes, one confirm, the command that keeps your extras, then skills + wiring |

Everything else is reachable too: inspection (`rules`, `skills`, `suggest`,
`lat_check`, `index_status`, `sessions`, `config_get`, `export_preview`) as MCP
read tools, and writes such as `config_set` and `export_stack` as MCP tools that stage a proposal. The complete map — and the install/diagnostic plumbing that stays CLI-or-hook by design
— is the [command-surface reference](../reference/command-surfaces.md), kept honest by a CI
parity test.

You can also **enter the pipeline at any phase** — run just the completeness gate on a
hand-written spec, or jump straight to `/mokata:test` for existing code. Upstream phases aren't
forced, but every phase you run applies its own gate.

**You'll see a progress tracker as you go.** Each phase prints where the run is —
done / current / pending with a `[3/7]` count and what's next — plus a one-line banner
naming what's running (`mokata · develop (running)`), so you always know whether mokata is
working and which part. Ask anytime with `mokata progress` (a read of the run-state). See [the pipeline](../concepts/pipeline.md#run-progress-tracker).

**mokata offers to brainstorm when you're exploring.** You don't have to type
`/mokata:brainstorm` — when you're weighing options or describing a new problem before any code,
Claude Code can auto-engage mokata's brainstorm (you'll see `mokata · brainstorm (engaged)`).
It only *starts* the exploration; the brainstorm skill's protocol still stops at your approval of an approach before a spec, and it won't interrupt a direct command. Don't want it? `mokata config set
settings.brainstorm.auto off` (or `ask` to be offered first; default `on`).

**The implementation skills are written to stay inside the approved plan.** During
implementation they follow what you approved — the approach/refinements, the spec, and its
acceptance criteria. If a change becomes necessary, the protocol is to stop and ask first
(surfacing *what · why · options*); an approved change goes back through approval (re-approve the
approach/refinements, or amend the spec). The two-pass `/mokata:review` flags divergence from the
spec as a backstop. That protocol is a skill instruction, not a hook.

### 2. Hooks (automatic)

All three hooks are declared in `hooks/hooks.json`:

- **SessionStart** (`session_start.py`, async/observability) — injects a sub-2k-token
  briefing at the start of each session: which stack you're in, which capabilities are
  live, and the inviolable gates. Nothing to run.
- **Secret guard** (`secret_guard.py`, **PreToolUse, sync security, exit code 2** — matches
  `Write|Edit|MultiEdit|Bash`) — blocks a write, edit, or shell command that would commit or
  send a secret. **Not overridable with `mokata gate override`:** that command lifts run-state gates only.
- **Gate guard** (`gate_guard.py`, **PreToolUse, sync run-state, exit code 2** — matches
  the matcher in `hooks/hooks.json`) — blocks a *native* write that breaks the run's
  methodology.
  <!-- mokata:claim:RUN-GATES:start -->The four run-state gates (`approach-approval`, `no-code-without-failing-test`, `spec-persisted` and `spec-scope`) block the agent's own code edits in Claude Code, while a run is active and the hooks are wired, and enforce nothing in any other harness. What Claude Code hooks enforce, and when: [mokata.ai/security](https://mokata.ai/security/#what-claude-code-hooks-enforce-and-when).<!-- mokata:claim:RUN-GATES:end -->

- **Stop evidence gate** (`stop_gate.py`, **Stop, sync, a JSON `decision: block`**). When a
  session in a run ends its turn **claiming the work is done** but the run's recorded evidence
  does not back it, the stop is sent back with the missing evidence named. Examples: a test still
  RED, an acceptance criterion with no test recorded passing, a last test run that failed or is
  older than the last write, or a run in review with no verdict. It reads recorded state only and
  does not walk the repo. It fails closed. After three blocks in a row the stop is
  let through with a message you see, and the release is written to the audit ledger. The
  `SubagentStop` hook applies the same rule to a subagent's `status: done` handback. Override
  with `mokata gate override stop-evidence`. See
  [loop gates](../concepts/governance.md#loop-gates-a-done-must-be-backed-three-fixes-then-stop-five-reviews-then-you).

The two PreToolUse blocks are **different in kind**, and mokata treats them differently:

| | secret-guard | gate-guard |
|---|---|---|
| class | **security** | **methodology / run-state** |
| overridable | **no** (`gate override` does not cover it) | **yes, with `mokata gate override`** |
| how | — | `mokata gate override <gate> --reason "<why>"` — the reason is required, it needs your approval passphrase, the override is **session-scoped**, and it is **written to the audit ledger**. `mokata gate status` shows what's enforced; `mokata gate clear` drops the session's overrides. |

For who can run `gate override` and `approve`, see [what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt).

**What it does *not* police, plainly.** **Test files are always writable** (RED is the *permission* to implement, not a
prohibition). A shell command is judged only where mokata can parse the file it writes (`sed -i` and
redirections yes; `eval` or a computed path no — the trust page lists the shapes). And
if two runs have state in one repo with none pinned, it **fails open** — the gates turn off for
that window and say so once, rather than guess which run your edits belong to
(`mokata windows` shows you when you're in that situation; `MOKATA_SESSION_ID` pins it).

### 3. The CLI alongside the plugin

Everything the slash commands don't surface is available from the same engine via the
[`mokata` CLI](../reference/cli.md) — e.g. `mokata audit`, `mokata budget`, `mokata doctor`,
`mokata coverage`, `mokata query`, `mokata memory`. Any AI tool that can run shell commands
can call these too (see [Use mokata with other AI agents](use-with-other-agents.md)).

> mokata **ships its own MCP server** (`mokata-mcp`) — the plugin registers it so mokata's
> operations are callable as native tools. Read tools (query, recall, doctor, coverage, budget,
> audit, status, preview, progress, **lanes / govern**, rules, skills, suggest,
> lat_check, index_status, baseline, sessions, config_get, export_preview, vault_*) expose
> data directly. Write tools such as remember, init, config_set, export_stack, vault_push,
> import_stack, spec_check and reset return a **proposal id** and commit nothing until
> you approve it in your own terminal (`mokata approve <id>`), which asks for your approval
> passphrase (set once with `mokata approve --set-passphrase`). A few record tools write
> directly; the exact lists are in [what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt). mokata also lists external MCP servers
> it discovers (H4, `mokata mcp`) and maps them to capabilities.
>
> **Full command parity:** every user-facing CLI command is reachable from inside Claude Code
> (a slash command and/or an MCP tool); the install/diagnostic plumbing is explicitly exempted.
> See the [command-surface reference](../reference/command-surfaces.md), enforced by a CI
> parity test.

## A typical session

1. `/mokata:brainstorm` your change — answer the questions, pick an approach, approve it.
2. Let mokata draft the spec; the **completeness gate** blocks the emit until every
   acceptance criterion maps to a test.
3. `/mokata:test` then `/mokata:develop` — RED-before-GREEN is checked by the gate-guard hook in Claude Code (a failing test must be on
   record before implementation is allowed). (`mokata baseline` first confirms a green starting point.)
4. `/mokata:review` the diff — spec-compliance first, then quality.
5. `/mokata:ship` to finish — mokata verifies it's *truly* green (tests + ACs + review) and
   lets **you** choose how to land it (merge / PR / keep / discard). The ship skill's protocol is to merge, open a
   PR or delete only on your explicit confirmation. Work in a session worktree
   lands through `mokata worktree merge`: `mokata worktree test <worktree>` runs the full suite and then
   the spec legs (spec-awareness, spec-drift) there (Ctrl-C stops it with nothing recorded), then `mokata worktree merge <worktree>` shows the evidence and proposes the merge for you to
   approve (`mokata approve <id>`).
6. Memory captures the decisions you approve; the next session inherits them.

## Configuration

mokata is fully configurable from `.mokata/` — and you can set it up **without the
terminal**: type **`/mokata:init`** (optionally `/mokata:init full`) and approve the
preview. On a fresh project mokata also offers to initialize it for you at session start
(once). Toggle layers/tools, pick a profile, or set per-tool trust — see
[Configure a profile](configure-a-profile.md) and [Manifest & config](../reference/manifest.md).
For what asks, what writes directly and what can leave your machine, see [what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt).
