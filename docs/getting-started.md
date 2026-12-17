---
mokata_command_route: both
---

# Getting started with mokata

No clone required. **One install line, one setup**: `uv tool install "mokata[full]"` installs the
isolated `mokata` CLI and everything full mode uses in one go, then `mokata setup claude --mode
full` detects and wires it. To update later: `uv tool upgrade mokata` (it keeps the extra), then
the same setup. The Claude Code plugin is the
alternative. Pick the path that matches how you work.

## Path A — In Claude Code (recommended)

You get the full spec-driven TDD workflow (brainstorm → spec → develop → review → ship) as slash
commands and Agent Skills inside Claude Code, plus the bundled MCP server.

**A1 · Set up — one install line, one setup**, in your repo (update later with
`uv tool upgrade mokata` / `pipx upgrade mokata`, then the same setup):

```bash
uv tool install "mokata[full]"     # mokata + everything full mode uses (or: pipx install "mokata[full]")
mokata setup claude --mode full    # shows one plan, asks once, wires everything — runs `mokata init` too if needed
```

Setup ends with a tour of your own code (a recently changed function and its real callers, read
from your files before any index exists), then starts the code graph's build in the background.
Restart Claude Code once so the hooks load. `mokata doctor` checks the install at any time.

`mokata setup claude` runs `mokata init` for you on a repo with no `.mokata/`; on a repo that has
one it keeps your config, memory and ledger and refreshes only the wiring (new commands appear,
stale ones are removed). Re-run it after every upgrade. You don't need `mokata init` separately
unless you want mokata's config in a repo **without** wiring Claude Code (another AI tool, CI —
Path B), and you never need `init --force` to update: it resets the repo's config to defaults.
(macOS/Linux can also install with `brew install JasGujral/mokata/mokata`, then
`mokata setup claude`.)

**A2 · Alternative — the plugin, inside Claude Code**, nothing installed into your project. Use
A1 *or* A2 in a repo, not both: both wire the same hooks.

```text
/plugin marketplace add JasGujral/mokata-oss
/plugin install mokata@mostack
/mokata:setup full
```

No restart: the plugin is live as soon as `/plugin install` finishes, and `/mokata:setup full`
shows one plan, asks one approval and ends with the same tour. Its first start downloads ~400 MB
into uv's cache once; if `/mcp` shows mokata failed during that download, select Reconnect there.
The plugin's commands are namespaced (`/mokata:<name>`). Its MCP server starts through `uvx`, so
[`uv`](https://docs.astral.sh/uv/) must be on your PATH. Details:
[Install the plugin](how-to/install-mokata.md#install-the-claude-code-plugin).

**Uninstall.** A1: `mokata unsetup claude`, then `uv tool uninstall mokata`. A2 (two steps):
`mokata unsetup claude` through the plugin's launcher, then `/plugin uninstall mokata@mostack` —
[details](how-to/install-mokata.md#install-the-claude-code-plugin). Unsetup lists what it leaves behind, with sizes and one
removal command each.

> **Plain pip, last.** `pip install mokata` (Python 3.12+) installs the same CLI — but inside a
> project venv this mixes mokata's deps into yours — prefer the above. `mokata doctor` warns when
> mokata is installed inside the repo's own environment. All routes:
> [Install mokata](how-to/install-mokata.md).

Verify it worked:

```bash
mokata mcp status           # expect: mokata-mcp: REGISTERED ✓ … connected ✓
```

Then, inside Claude Code, start with `/brainstorm` (a new problem) or `/refine`
(existing code). If the MCP tools ever stop showing up, just tell Claude "mokata mcp isn't working"
and the `/mcp-repair` repair skill will re-register it (you'll need to restart Claude Code after).

mokata runs on your existing Claude Code sign-in — **no API key** — and gets its own
environment, never your project's. `mokata setup claude` takes `--profile` and `--scope`;
reverse it with `mokata unsetup claude`.

You now have the workflow commands — `/brainstorm`, `/refine`, `/spec`, `/test`, `/develop`,
`/review`, `/debug`, `/optimize`, `/bug` — plus the SessionStart briefing and the two guards
below. A typical run: `/brainstorm` → approve an approach → `/spec` (blocked until acceptance
criteria map to tests) → `/test` → `/develop` (RED-before-GREEN) → `/review`. Working on code you
already have? Start with [`/refine`](how-to/refine-existing-code.md) instead of `/brainstorm` —
review → approve a scoped set → the same flow. Wiring in detail:
[Use mokata without the plugin](how-to/use-without-plugin.md).

> **Python version.** mokata requires **Python ≥ 3.12**; the MCP server ships and runs out of the
> box on a plain `pip install mokata`.

### Approving a write

Some MCP tools stage a write as a proposal. When the agent calls one (to change memory, config or a
session bundle, for example) nothing is committed: it gets back a *proposal id*. You run
`mokata approve <id>` in your own terminal, and the agent re-tries the same write, which then
commits **once**. The approval is single-use, content-hashed (change an argument and the id no
longer matches), and expires after 15 minutes. Bare `mokata approve` lists what's waiting.

Approving takes your **approval passphrase** (set once with `mokata approve --set-passphrase`),
typed at your own terminal, and there is no approve tool or slash command. Which tools stage a
proposal, which write directly and what can leave the machine is on one page:
[what mokata enforces, and what it doesn't](security.md#what-mokata-enforces-and-what-it-doesnt).

### The two guards on Claude's file writes

`mokata setup claude` also wires two blocking hooks (on by default; `--no-hooks` opts out):

- **secret-guard** — a write carrying a secret is blocked. `mokata gate override` does not lift
  it, and it still blocks a write you *did* approve: approval is a methodology gate, not a security
  override.
- **gate-guard** — <!-- mokata:claim:RUN-GATES:start -->The four run-state gates (`approach-approval`, `no-code-without-failing-test`, `spec-persisted` and `spec-scope`) block the agent's own code edits in Claude Code, while a run is active and the hooks are wired, and enforce nothing in any other harness. What Claude Code hooks enforce, and when: [mokata.ai/security](https://mokata.ai/security/#what-claude-code-hooks-enforce-and-when).<!-- mokata:claim:RUN-GATES:end -->
  `mokata gate status` shows what's enforced here; `mokata gate override <gate> --reason "…"`
  lifts one gate for the session — explicit, re-confirmed, and on the audit ledger.

## Pick how much you want on — `--mode`

You don't have to take everything at once. `mokata init --mode` is a graduated on-ramp: three
named starting points, each of which **configures the engine** in this repo and prints the one
command that proves it.

> `--mode` chooses *how much of the engine* to configure — it is a profile choice, not a wiring
> choice. Interactively, **no mode wires Claude Code**; that is `mokata setup claude` (Path A
> above), which you only need once. ⚠ **With `--yes` it is different:** since 0.0.19 a
> non-interactive `init` (with or without `--mode`) *does* wire the harness — see the note
> under Path B. See [Which setup command do I need?](how-to/install-mokata.md#which-setup-command-do-i-need).

```bash
mokata init --mode seatbelt    # just the gates (and the code graph they need to be real)
mokata init --mode memory      # the gates + typed project memory kept across sessions
mokata init --mode full        # everything the spine can wire
```

A mode is an **alias for a profile plus an onboarding flavour**, never a second thing to
configure. It resolves to an existing profile, and the profile is the only thing persisted — a
manifest written by `--mode memory` matches one written by `--profile standard`, apart from the settings the mode switches on (`memory.embedder`).
`--mode` and `--profile` are mutually exclusive; pass whichever you think in.

| Mode | Profile it aliases | What you get |
|---|---|---|
| `seatbelt` | `standard` | The spec-driven TDD engine, the governance gates, and the built-in AST code graph the blast-radius gate needs to answer structurally instead of by grep. |
| `memory` | `standard` | Everything seatbelt gives you, plus typed project memory on the local SQLite store — rules, decisions and context that outlive the session. |
| `full` | `full` | The gates, persistent memory, and every graph and memory provider the spine knows about (each degrades to its floor when absent). |

`memory` and `full` additionally **offer** the optional local embeddings model for semantic
recall — an interactive, one-time ask you can decline; `seatbelt` does not offer it.

Not sure? Plain `mokata init` (profile `standard`) is the same configuration as `seatbelt`.

## Path B — Terminal CLI (any AI tool, CI, scripting)

You get the engine — gates, memory, structural queries, the audit ledger — driven from the terminal.

```bash
pipx install mokata         # or: uv tool install mokata · brew · plain pip last (see Path A)
mokata init                 # scaffold a governed config in THIS repo (.mokata/) — not Claude Code
mokata brainstorm           # or: mokata --help to see every command
```

Run **interactively**, `mokata init` writes `.mokata/` and stops there: it does not add slash
commands, Agent Skills, the MCP server, or the gate hooks to Claude Code. Path A's
`mokata setup claude` is what does that (and runs `init` for you). Unsure which you need — or
upgrading an existing install? See
[Which setup command do I need?](how-to/install-mokata.md#which-setup-command-do-i-need).

The CLI is the engine's mechanics (gates, queries, state) — it doesn't supply an LLM, so it's for
scripting, inspection, and wiring into other harnesses rather than writing code on its own. See
[Use mokata with other agents](how-to/use-with-other-agents.md). A CLI-only install is
terminal-only: it does **not** put mokata inside Claude Code — why there are two ways:
[How mokata uses an LLM: harness vs CLI](concepts/execution-model.md).

`init` shows exactly what it will create (`.mokata/manifest.json` + `.mokata/constitution.md`)
and which tools it detected, then asks for confirmation at a terminal; `--yes` skips the ask
(see below) and `--force` overwrites an existing config. `mokata init --profile full` wires every
graph and memory provider (each degrades to its floor). Verify the stack:

```bash
mokata validate     # the committed manifest parses + validates
mokata status       # profile + which capability each need resolves to right now
mokata bootstrap    # the compact SessionStart briefing (under a 2k-token budget)
```

> 🔴 **`mokata init --yes` behaves differently, and this changed in 0.0.19.** `--yes` is read
> as consent to the whole init plan, and wiring the run-state gate is now part of that plan —
> so a non-interactive init **also runs `setup claude` at project scope**. It writes
> `.claude/commands/`, `.claude/skills/`, `.claude/settings.json` (hooks, the MCP permission
> grant and the status line) and `.mcp.json`, and it spawns a short-lived `mokata-mcp`
> subprocess to verify the server answers. **If you call `mokata init --yes` from a script or
> CI, expect those files and that subprocess.** An init that wires nothing instead prints, unless the gate is already enforcing (the plugin route), a
> line saying the gate is not enforcing, so either way you can tell.
>
> `--preview` previews the whole write. On its own it shows the `.mokata/` plan and says
> plainly that harness wiring is **not** part of that run; with `--yes` it also shows the
> harness plan the wiring itself renders — the commands, the Agent Skills, `.mcp.json` and
> `.claude/settings.json`.

## A first run

Every capability is a standalone command — no full-pipeline prerequisite. Inside Claude Code the
slash commands above do the same things.

```bash
mokata brainstorm              # explore the problem; no spec until you approve ONE approach
mokata brainstorm --status     # whether an approach has been approved
mokata skills                  # browse the catalog; `mokata skills test` reveals one skill
mokata run review              # run a skill standalone
mokata enter completeness_gate # enter the pipeline at a phase
mokata playbook                # drive the full v1 story through the real pipeline (PASS/FAIL per checkpoint)
```

Brainstorm is a hard gate: the approved approach is persisted under `.mokata/temp_local/state/`
and the completeness gate checks the spec against it later. The phases are in
[The pipeline](concepts/pipeline.md).

```bash
mokata query callers myFunction   # structural query (graph if present, else grep floor)
mokata memory                     # active memory + self-healing proposals
mokata rules                      # 4-tier rules and their line budgets
mokata audit                      # the append-only audit ledger
mokata gate status                # what the run-state gates enforce here
mokata exec                       # execution mode: sequential (default); `--parallel` for subagents
```

Memory is on by default (standard/full) and heals by *surfacing* contradictions and stale facts
as an old → new diff for you to approve, edit, or reject — see [Memory](concepts/memory.md) and
[Governance](concepts/governance.md). Execution modes, including how parallel degrades to
sequential when no subagent harness is available: [Execution modes](concepts/execution-modes.md).

What you get:

- A committed, reviewable `.mokata/` config (manifest + constitution).
- A spec whose acceptance criteria are each mapped to a test before it is emitted.
- An audit ledger of gate decisions (`mokata audit`).
- No telemetry; what can reach the network is listed on [one page](security.md#what-leaves-the-machine).

## Working as a team

Everything above is **local mode** — the zero-config default. When you're ready to share memory,
sessions, and a governed audit trail across a team, one person runs `mokata team init` and everyone
else reaches **CONNECTED** with a single guided `mokata team join`. See
[Team mode — setup & operations](how-to/team-setup.md) for the full path (and its security model).

## Path C — Contribute to mokata (developers only)

Only clone if you're working on mokata itself; end users never need to.

```bash
git clone https://github.com/JasGujral/mokata-oss.git
cd mokata-oss
pip install -e .            # editable install (also pulls the MCP SDK)
python -m unittest discover -s tests -t tests
```

## Installing in an isolated environment

`pipx` keeps mokata off your global Python:

```bash
pipx install mokata
pipx upgrade mokata         # when a new version ships
```

Homebrew is isolated the same way — the formula builds mokata its own virtualenv:

```bash
brew install JasGujral/mokata/mokata
brew upgrade mokata         # when a new version ships
```

Zero-install runners also work: `uvx mokata --version`.

## Trying a pre-release

Release candidates are published to PyPI but **not** installed by default — plain `pip install
mokata` always gives you the latest stable. To test a candidate:

```bash
pip install --pre mokata            # newest pre-release
# or pin an exact candidate (see the PyPI release history for the tag):
pip install "mokata==<version>rc1"
```

Once you've validated it, move back to the stable line with `pip install -U mokata`.

## Editors

The VS Code extension is not shipped yet: it exists from source in the repo but is not published
or supported as a released feature. To build it yourself, see
[`editors/vscode/README.md`](https://github.com/JasGujral/mokata-oss/blob/main/editors/vscode/README.md). Today, use Path A or B above.

## What's next

- New to the workflow? Run `mokata tour` for a 60-second read-only walkthrough.
- See the full command list in the [CLI reference](reference/cli.md).
- Go deeper: how each layer works, starting with [the pipeline](concepts/pipeline.md).

> The mokata Claude Code **plugin** installs today from mokata's own marketplace (Path A1). A
> listing in Claude's community plugin marketplace is pending submission — until it exists, use the
> two `/plugin` commands above.
