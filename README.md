<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/mokata-wordmark-dark.svg">
    <img src="assets/brand/mokata-wordmark-light.svg" alt="mokata" width="340">
  </picture>
</p>

**The memory + seatbelt for your AI coding agent.** Spec-driven TDD for Claude Code: it remembers
your project, answers from your own code, and writes the spec and the failing test before the code.

<p align="center">
  <!-- recording slot: docs/assets/first-run.gif (about 20 seconds, recorded once by hand). Until
       that file exists the still below stands in; when it lands, point the src at it. -->
  <img src="docs/assets/first-run.svg" alt="Installing the mokata plugin inside Claude Code, then /mokata:setup full ending with a tour of the repo's own code" width="720">
</p>

## Install

Inside Claude Code, in your repo:

```text
/plugin marketplace add JasGujral/mokata-oss
/plugin install mokata@mostack
/mokata:setup full
```

No restart: the plugin is live as soon as `/plugin install` finishes. Its first start downloads
mokata's environment once, ~400 MB (≈2 min at 25 Mbps) into uv's cache; the five minutes do not
count that transfer. If `/mcp` shows mokata failed during that first download, select Reconnect
there. `/mokata:setup full` then shows one plan, asks for one approval, and ends with a tour of your
own code. It needs [`uv`](https://docs.astral.sh/uv/); every other way to install is
[below](#install-options).

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![CI](https://github.com/JasGujral/mokata-oss/actions/workflows/ci.yml/badge.svg)](https://github.com/JasGujral/mokata-oss/actions/workflows/ci.yml)
[![Version](https://img.shields.io/github/v/release/JasGujral/mokata-oss?label=version)](https://github.com/JasGujral/mokata-oss/releases/latest)
[![Python](https://img.shields.io/badge/python-3.12%2B-blue.svg)](pyproject.toml)
[![Docs](https://img.shields.io/badge/docs-mkdocs-blue.svg)](https://mokata.ai/)
[![local-first](https://img.shields.io/badge/local--first-no%20telemetry-success.svg)](docs/concepts/governance.md)
[![OpenSSF Scorecard](https://api.securityscorecards.dev/projects/github.com/JasGujral/mokata-oss/badge)](https://securityscorecards.dev/viewer/?uri=github.com/JasGujral/mokata-oss)

📖 **Full documentation:** **<https://mokata.ai/>** — quickstart, tutorials, concepts, and the complete CLI + plugin reference.
▶ **See it moving:** [the skills tour video](https://mokata.ai/assets/mokata-skills.mp4) · [the 60-second seatbelt demo](https://mokata.ai/tutorials/catches-a-bad-change/)

## What you get in five minutes

Setup ends with a tour of YOUR repository, read-only and offline, before any index is built: a
function you changed recently and its real callers, the newest decision mokata remembers, and the
secret gate run on your own file. This is its real output on a 12-file Python + TypeScript + Go
repository; on yours it names your code. The code graph then builds in the background, and the
tour never waits for it.

```console
> /mokata:setup full        # after the plan and your one approval, it ends with:

mokata · tour — on this repository (read-only; nothing is written)

1) Callers — `apply_discount` (src/pricing.py:1), changed recently, is called 3 time(s) from 3 other file(s):
    src/orders_001.py:5  return apply_discount(sum(items), 0.1)
    src/orders_002.py:5  return apply_discount(sum(items), 0.1)
    src/orders_003.py:5  return apply_discount(sum(items), 0.1)
    [lexical floor — setup starts the code graph's build in the background right after this tour; the closing block shows it]

2) Recall — nothing remembered yet; the five starter guardrails are in force
```

Its third part runs the real secret scan over a planted example key, as if the agent had written it
to that file, and shows the block. Nothing is written.

---

## See it catch a bad change (30 seconds)

An AI agent, mid-task, tries to ship code with no spec. mokata blocks it and records the block.
(Real output; run it yourself with `mokata init --profile standard --yes` in a scratch repo.)

```console
$ mokata run develop          # the agent tries to write code with no spec...
[BLOCKED] spec-persisted — no saved spec — draft and emit it first (/spec); the completeness gate must pass before implementation.

$ mokata audit                # the gate decision is on the ledger
audit ledger — 3 entries:
  #1   setup       action=init profile=standard ...
  #2   setup       action=setup harness=claude scope=project ...
  #3   gate        gate=spec-persisted phase=develop decision=blocked reason=no saved spec ...
```

<!-- mokata:claim:TRUST-SUMMARY:start -->MCP write proposals are staged for your approval (record tools and CLI writes are not). What mokata enforces, and what it doesn't: [mokata.ai/security](https://mokata.ai/security/#what-mokata-enforces-and-what-it-doesnt).<!-- mokata:claim:TRUST-SUMMARY:end --> An approval is single-use, content-hashed, and expires. And if you *do* approve
a write that carries a secret, the secret-guard still refuses it: approval is a methodology gate, not a security override.

There is a second block: during an active run in Claude Code, reaching past mokata's tools for the
editor's own `Write` trips a `PreToolUse` hook (exit 2) before the file is touched. It's in the
full demo.

**The full copy-paste demo + a 60-second screencast script:** [mokata catches a bad change](docs/tutorials/catches-a-bad-change.md). See *every* differentiator run in [differentiators in action](docs/tutorials/differentiators-in-action.md).

---

## Why mokata

How it compares with px0 and the most-starred Claude Code workflow libraries, cell by cell with sources and dates: [How mokata compares](docs/index.md#how-mokata-compares).

- **Spec-driven, provable completeness.** RED before GREEN: mokata runs your test command and records the failure itself; the agent's own report is not RED. The completeness gate *blocks* `spec emit` until every acceptance criterion maps to a test.
- **Knowledge + memory built in.** A codebase knowledge graph (adopted, with an embedded stdlib-AST floor beneath it and grep below that) and persistent, self-healing memory (on by default) — the agent navigates by structure and remembers decisions across sessions.
- **Governed by default.** Two sync PreToolUse hooks block (exit 2): the **secret-guard** (security; not overridable) and the **gate-guard** (its four run-state gates are overridable with a reason, on the ledger; a changed approved plan and writes to installed code are not). The Stop hooks can send a claimed done back once, and the other hooks only observe or add context. Gate decisions land in an append-only, hash-chained audit ledger (`mokata audit`). What each gate does and does not cover is on one page: [what mokata enforces, and what it doesn't](https://mokata.ai/security/#what-mokata-enforces-and-what-it-doesnt).
- **Local-first, no telemetry.** mokata sends no telemetry. What does reach the network, and when, is listed in [what leaves the machine](https://mokata.ai/security/#what-leaves-the-machine).
- **Configurable & composable.** Toggle any layer/tool, pick a profile, run any capability standalone, and enter the pipeline from any phase.
- **Meets you where you work.** Enforced while a run is active and the hooks are wired in Claude Code; advisory (commands and context, no hook) in Codex, Cowork, Cursor, GitHub Copilot, Windsurf, Gemini CLI and Aider — `mokata harness` shows each label (a VS Code extension is planned, not yet available); sessions travel between machines; teams can share one backend; and releases carry an SBOM + Sigstore provenance.

---

## Install options

**The CLI route** — the `mokata` command in your terminal as well (CI, scripts, `mokata ide` from a
shell, other AI tools). Two commands, in your repo:

```bash
uv tool install "mokata[full]"
mokata setup claude --mode full
```

Setup shows one plan, asks once, and ends with the same tour; then restart Claude Code once so the
hooks load. Same with pipx: `pipx install "mokata[full]"` · with pip (inside a dedicated venv):
`pip install "mokata[full]"`.

`mokata[full]` bundles the local semantic-memory model runtime, the code-review-graph structural
graph, the TypeScript parser and the IDE companion's web stack (~360 MB, all local, no API key).
`--mode full` never rebuilds its own environment: it switches the semantic tier on, warms the model
(a ~30 MB one-time download from huggingface.co — if that is blocked, it says why), pins
code-review-graph as the code graph and starts its build in the background. It ends with a table of
what is active and, for anything that is not, the cause and the ONE line that fixes it for the
installer you used. Prefer less? `--mode seatbelt` (just the gates) or `--mode memory` (gates +
persistent memory, with `mokata[embeddings]`).

`mokata setup claude` runs `mokata init` for you on a repo that has no `.mokata/` yet, and on a
repo that has one it does not re-run init or touch your existing memory, and refreshes the wiring (it appends a setup record to the ledger, and with `--mode` it also sets the embedder and code-graph settings) —
new commands (e.g. `/review-window`) appear and stale ones are removed. Re-run it after every
upgrade. mokata gets its own environment, never your project's, and works on your existing Claude
Code sign-in — no API key.

**Which to choose.** Live in Claude Code and want nothing on your PATH → **the plugin** (above). Want
the `mokata` command in your terminal too → **`uv tool install "mokata[full]"`**. Both end in the
same full mode — code graph, search by meaning, lexical search, the gates. Use one route per repo;
if both are wired, the CLI route's hooks take over and the plugin's stand down. Plain
`pip install mokata` also works, but inside a project venv this mixes mokata's deps into yours;
`mokata doctor` warns when it finds that, or an older copy shadowing it on PATH.

**Requirements.** The plugin needs [`uv`](https://docs.astral.sh/uv/) (not Python: uv fetches one
if you have none); without it, the first session tells you the one install line for your OS. The
CLI route needs `uv` (or `pipx`) and **Python ≥ 3.12**. Both run their hooks through bash, which on
Windows is Git Bash (Claude Code requires it there). **Requires Claude Code ≥ 2.1.295** —
`mokata doctor` (`/mokata:doctor` on the plugin) names any feature an older one lacks.

**Upgrade.** Plugin: `/plugin update mokata@mostack`, then `/mokata:setup full`. CLI: `mokata update`
— it shows the release notes and the command (`uv tool upgrade mokata`, or `pipx upgrade mokata`,
which keep the extra, then `mokata setup claude --mode full`), asks once, and does both.

**Uninstall** — one line per route; the last block lists what is left behind, with sizes and one
removal command each.

- Plugin route (two steps): `mokata unsetup claude` through the plugin's launcher (`MOKATA_VIA_PLUGIN=1 sh "$(cat ~/.mokata/plugin-root)/src/mokata/hooks/mokata-launch" unsetup claude`), then `/plugin uninstall mokata@mostack`.
- CLI route: `mokata unsetup claude`, then `uv tool uninstall mokata` (or `pipx uninstall mokata`).

Every route, step by step: [Getting started](docs/getting-started.md) ·
[Install mokata](docs/how-to/install-mokata.md) ·
[Install the Claude plugin](docs/how-to/install-plugin.md) ·
[Integrate with other AI tools](docs/how-to/integrate-other-ai-tools.md).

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

> **Contributing (developers).** Only clone if you're working on mokata itself — end users never
> need to: `git clone https://github.com/JasGujral/mokata-oss.git && cd mokata-oss && pip install -e .`
> (this also pulls the MCP SDK). See [CONTRIBUTING.md](CONTRIBUTING.md).

---

## See mokata in action

A quick tour of the workflow and skills — brainstorm → spec → test → develop → review → ship, with governance, memory, and the always-on status badge.

https://github.com/user-attachments/assets/a6940119-1edb-4017-b935-cd48b80b4ea9

> ▶ Video not playing inline? [Watch it here](https://github.com/user-attachments/assets/a6940119-1edb-4017-b935-cd48b80b4ea9).

---

**mokata** is an open-source framework for Claude Code that brings the best ideas in AI-assisted coding into one governed, knowledge-aware engine. At its core is a spec-driven TDD engine that starts by **brainstorming the problem with you** — one question at a time, weighing two or three real approaches grounded in your actual codebase before committing to anything. Only then does it draft a spec; the spec must pass a *provable completeness gate*, every acceptance criterion is statically mapped to a test (RED before GREEN), and the finished code is reviewed back against the spec. Around that engine, mokata builds in the layers a single tool usually leaves out — a **persistent codebase knowledge graph** so the agent navigates by structure instead of guessing, **persistent, self-healing memory** (decisions, conventions, and past conversations that survive across sessions and surface their own contradictions instead of silently rotting), and **active token-and-cost governance** that retrieves just what's needed rather than dumping files into context. **Memory and its self-healing ship as part of the framework, on by default — not an add-on you wire up.** It can also orchestrate the external tools you already trust — like code graphs — and keeps an audit ledger of gate decisions. What it enforces and what it doesn't is stated once, on [one page](https://mokata.ai/security/#what-mokata-enforces-and-what-it-doesnt). And it's **fully configurable and composable** — switch any layer or tool on or off, pick a profile, or reach for a single capability on its own: generate tests, debug a failure, or review a diff as a standalone command or directly-invoked skill, entering the pipeline wherever you need rather than running the whole thing. mokata is Apache-2.0 licensed.

> **Naming:** **mokata** = the framework · **MoStack** = the brand it ships under.

## Quickstart

**In Claude Code (primary)** — after `mokata setup claude`, drive the workflow with slash commands
(installed as the plugin, the same commands are namespaced: `/mokata:<name>`):

```text
/brainstorm        # Socratic pre-spec exploration
/spec              # draft the spec (blocked until every acceptance criterion maps to a test)
/test  /develop    # RED-before-GREEN
/review            # spec-compliance, then quality
```

**Or via the CLI** (outside Claude Code):

```bash
mokata init                         # scaffold .mokata/ (default profile: standard)
mokata init --mode seatbelt         # or start graduated: seatbelt | memory | full
mokata brainstorm                   # Socratic pre-spec exploration (HARD-GATE before spec)
mokata playbook                     # drive the full story end-to-end through the pipeline
```

`--mode {seatbelt,memory,full}` is a **graduated adoption on-ramp** — a named alias for a profile
plus a printed 5-minute quickstart, mutually exclusive with `--profile`. `seatbelt` gets you the
gates (and the AST code graph they need), `memory` adds typed persistent project memory, `full`
wires everything; `memory`/`full` additionally switch on the optional local embeddings model (`setup --mode` fetches it after you approve its plan; `init --mode` fetches nothing), and the approval prompt appears when
run interactively. The mode itself is not recorded, and it is an on-ramp (it persists the profile, plus the settings it switches on, such as `memory.embedder`), not a second config
axis. See [Getting started](docs/getting-started.md).

> A `pip` CLI install is **terminal-only** — it runs the deterministic engine with no LLM
> attached. It does **not** put mokata inside Claude Code; for that, install the plugin or run
> `mokata setup claude`. ([Why two ways](https://mokata.ai/concepts/execution-model/).)
>
> `mokata init` = **your repo** (`.mokata/`). `mokata setup claude` = **your agent** (`.claude/`,
> and it runs `init` for you). ⚠ Since 0.0.19 the non-interactive **`mokata init --yes`** does
> both — it wires the harness too, which matters if you call it from CI. Upgrading? The same instruction as setup —
> `mokata update` (or `uv tool upgrade mokata`, then
> `mokata setup claude`), which refreshes the wiring and
> keeps your config; a package upgrade alone leaves the old wiring in place.
> Decision table + upgrade runbook:
> [Which setup command do I need?](https://mokata.ai/how-to/which-setup-command/)

Full walkthrough: [`docs/quickstart.md`](docs/quickstart.md) · full hands-on guide → [the Complete Guide](https://mokata.ai/tutorials/mokata-complete-guide/) (with a downloadable PDF) · published docs: <https://mokata.ai/>

## Core concepts

- **7-phase pipeline + gates** — brainstorm → analysis → strawman → pre-mortem → probes → completeness gate → emit; enter at any phase, each phase's gates still apply.
- **Knowledge layer** — structural queries (callers/callees/imports/blast-radius) via an adopted graph, with an embedded stdlib-AST floor when none is adopted (grep beneath that); staleness is surfaced in the answer.
- **Memory** — persistent / decision / episodic, on by default, self-healing by *surfacing* old→new diffs for you to decide.
- **Execution modes** — sequential gated flow (default, lowest-cost) or parallel subagents (fresh-context isolation + two-stage review, concurrent fan-out), chosen per run, degrade-safe; optional git-worktree isolation keeps concurrent/paused work off the main tree.
- **Governance & audit** — 4-tier rules, Karpathy gates, a secret guard, per-task model routing, an audit ledger. <!-- mokata:claim:RUN-GATES:start -->The four run-state gates (`approach-approval`, `no-code-without-failing-test`, `spec-persisted` and `spec-scope`) block the agent's own code edits in Claude Code, while a run is active and the hooks are wired, and enforce nothing in any other harness. What Claude Code hooks enforce, and when: [mokata.ai/security](https://mokata.ai/security/#what-claude-code-hooks-enforce-and-when).<!-- mokata:claim:RUN-GATES:end --> `mokata gate status` shows what's enforced and `mokata gate override <gate> --reason "…"` lifts one, on the ledger. See the governed state at a glance with `mokata govern` (a dashboard) and the *what-it-did-and-why* timeline with `mokata audit --why`.
- **Session lifecycle & portable sessions** — list runs (`mokata sessions`), resume from the last passed gate (`mokata resume`), pause/resume a mid-brainstorm (the HARD-GATE still holds), snapshot the in-flight session with `mokata session save` (local, ungated), and **carry it across machines or hand it to a teammate**: `mokata session push <tag>` / `pull <tag>` packages checkpoints + approach + in-progress brainstorm + relevant memory into a machine-path-free, versioned, **secret-scanned** bundle (`--save-first` to snapshot and bundle in one step; sharing unfinished thinking needs an explicit `--allow-in-progress`, or `--requirements-only` to hand over just the distilled requirements). **An approach approval does not cross machines** — `pull` strips it, so you re-approve here (the emitted spec travels intact). Sessions carry a human-friendly name you can `session name`.
- **Progress & visibility, one model** — one `RunProgress` drives every surface: an always-on **stage badge** (statusline, on by default, merge-safe), the native **to-do widget** where the harness has one, the printed run-progress block, and the per-subagent **lanes** in `mokata watch` / `progress --lanes`. No duplicated progress logic — channel-specific renderers over one source of truth.
- **Works with eight agents, enforced in one.** Claude Code is **enforced** while a run is active and the hooks are wired (`mokata doctor` says whether they are). Codex, Cowork, Cursor, GitHub Copilot, Windsurf, Gemini CLI and Aider are **advisory**: mokata gives them its commands, context and (where wired) its MCP server, but no hook runs there, so a native edit is not blocked or scanned. `mokata harness` shows the label. The engine runs behind a thin boundary (`mokata harness` shows the capability matrix) and degrades clearly where an agent lacks a capability. A **VS Code extension** (`editors/vscode`) with a Copilot Chat `@mokata` participant — governance, memory, and run-progress in your editor — is **planned (not yet available)**.
- **Team & sharing** — one guided `mokata team join` chains adopt → shared memory (BYO Postgres) → vault pull → onboard → doctor; publish/adopt governed per-framework **community stacks** (`mokata stacks`); and the team's **audit/activity logs** can live shared or local, conflict-free. One shared backend can host **many projects**: every shared row is scoped by a stable project key, so review defaults to your project (`--all` / `--project` to span or pick).
- **Supply-chain trust** — releases ship a reproducible sdist+wheel, a **CycloneDX SBOM**, and a **Sigstore build-provenance attestation** generated at tag-time in CI (the repo ships no pre-signed artifacts); all five CI workflows are least-privilege and SHA-pinned.

What each harness gets, from `mokata harness`:

<!-- mokata:claim:HAR-TABLE:start -->
| Harness | Label | What runs |
|---|---|---|
| Claude Code | enforced | commands, hooks (secret guard + run-state gates), context, subagents. MCP auto-wired |
| Codex | advisory | commands, context. No hook: native edits are not blocked or scanned. MCP: add it yourself |
| Cowork | advisory | commands, context, subagents. No hook: native edits are not blocked or scanned |
| Cursor | advisory | commands, context. No hook: native edits are not blocked or scanned. MCP auto-wired |
| GitHub Copilot | advisory | commands, context. No hook: native edits are not blocked or scanned. MCP: add it yourself |
| Windsurf | advisory | commands, context. No hook: native edits are not blocked or scanned. MCP: add it yourself |
| Gemini CLI | advisory | commands, context. No hook: native edits are not blocked or scanned. MCP auto-wired |
| Aider | advisory | context. No hook: native edits are not blocked or scanned. MCP: add it yourself |
<!-- mokata:claim:HAR-TABLE:end -->

## Profiles & configuration

| Profile | Layers | Capabilities |
|---|---|---|
| `minimal` | engine, governance | none (engine only) |
| `standard` **(default)** | + knowledge, memory | code graph (ast→ripgrep→grep) + memory (SQLite) |
| `full` | all | every known graph + memory provider (degrade to floors) |

Per-layer / per-tool toggles, the trust dial (per write surface or per tool), and profiles are all in the committed manifest. See [`docs/profiles.md`](docs/profiles.md).

## Commands & skills

`mokata skills` lists the catalog — **16 curated skills** Claude can auto-engage (each also a slash command — bare `/<name>` on the pip + `mokata setup claude` route): the pipeline (`brainstorm`, `refine`, `onboard`, `spec`, `test`, `develop`, `review`, `debug`, `optimize`, `bug`, `ship`) plus standalone/auto-firing `govern`, `session`, `playbook`, `docsync` (docs↔code reconciler), and `mcp-repair` — and **14 domain-knowledge skills** (API design, security, performance, frontend/accessibility, browser testing, CI/CD, git workflow, deprecation, docs/ADRs, shipping, plus React, NestJS, frontend performance and frontend security) that attach to the pipeline phase where they apply. Utilities like `version` stay CLI-only.

The CLI exposes 69 subcommands, including:

- **Pipeline & skills** — `brainstorm`, `spec` (`show`/`amend`), `test`, `develop`, `review`, `ship`, `refine`, `debug`, `bug`, `optimize`, `onboard`, plus `run`/`enter`/`exec`/`playbook` (`--dense`)/`preview`/`chain` and `skill author`.
- **Approvals & gates (the seatbelt)** — `approve [<id>]` (mint the approval for a proposed write; bare `approve` lists what's pending. Approving takes **your approval passphrase** — typed at your own terminal, or into the review window's masked field — which the model never sees. There is no approve MCP tool and no approve slash command) and `gate` (`status`/`override`/`clear` — the run-state gates; an override needs a reason and is ledgered).
- **Inspection & status** — `status`, `query`, `rules`, `audit` (`--why`), `budget`, `coverage`, `lat-check`, `index`, `doctor`, `baseline`, `harness`, `progress` (`--lanes`), `watch`, `govern`, `sessions`, `windows` (concurrent Claude Code windows on one repo).
- **Memory & knowledge** — `memory` (`edit`/`export`/`import`/`migrate`/`reembed`/`consolidate`/`promote`/`review`), `govern`.
- **Session lifecycle & portability** — `sessions`, `resume`, `enter`, `session` (`save`/`push`/`pull`/`list`/`name`), `worktree create` (give a window its own working tree).
- **Team, stacks & sharing** — `team` (`init`/`join`/`adopt`/`connect`/`disconnect`), `mode`, `sync`, `stacks` (`list`/`search`/`show`/`install`), `vault`.
- **Setup, config & distribution** — `init`, `setup`/`unsetup`, `reconfigure`, `tour`, `config`, `bootstrap`, `validate`, `route`, `detect`, `reset`, `suggest`, `mcp`, `ci-check`, `export`/`import`, `version`/`update`, `release-check`.

Full list with flags: the [CLI reference](https://mokata.ai/reference/cli/).

## Contributing · Security · License

- [`CONTRIBUTING.md`](CONTRIBUTING.md) — dev setup, the clean-room rule, tests in both jsonschema states.
- [`SECURITY.md`](SECURITY.md) — how to report a vulnerability (privately).
- [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md) — Contributor Covenant.
- [`LICENSE`](LICENSE) — Apache-2.0, © MoStack. mokata is built clean-room (no dependency on any other framework).

## Links

- **Documentation: <https://mokata.ai/>** (the published docs site; source in `docs/`, built with MkDocs)
- Releases: <https://mokata.ai/releases/>
- Full changelog: [`CHANGELOG.md`](CHANGELOG.md)
- Issues & discussions: the repository's Issues / Discussions tabs
