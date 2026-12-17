---
mokata_command_route: both
---

# Install mokata (plugin / pipx / uv / brew / pip)

mokata is a pure-Python CLI whose **core has no required runtime dependencies**, so it installs
anywhere Python ≥ 3.12 runs. A plain `pip install mokata` also pulls the one default dependency —
the **MCP SDK** — so the in-harness **`mokata-mcp` server works out of the box**, no extra needed.
The SDK is still *lazily* imported, so the CLI runs fine even in a stripped env where it's absent.
Pick the path that fits how you work. This page covers the **CLI**.

> **The primary way — one install line, one setup:** in your repo run
> `uv tool install "mokata[full]"` (or `pipx install "mokata[full]"`), then
> `mokata setup claude --mode full` — it shows one plan, asks you to confirm it and ends with a tour of your
> own code — then restart Claude Code once. The installer fetches everything full mode uses
> (~360 MB); setup detects and wires it; a mode's packages come from the installer, not from setup (adoption_modes.py). Update later with
> `uv tool upgrade mokata` / `pipx upgrade mokata` — both keep the extra. `setup claude` runs
> `mokata init` for you on a new repo and only refreshes the wiring on an existing one. Uninstall:
> `mokata unsetup claude`, then `uv tool uninstall mokata` (or `pipx uninstall mokata`); unsetup
> lists what it leaves behind, with sizes and one removal command each.
>
> **Alternative inside Claude Code: the plugin** — you may not need the CLI at all: inside Claude
> Code run `/plugin marketplace add JasGujral/mokata-oss`, then `/plugin install mokata@mostack`,
> then `/mokata:setup full` (no restart; its MCP server starts through `uvx`, so
> [`uv`](https://docs.astral.sh/uv/) must be on PATH). See [Install the Claude Code plugin](#install-the-claude-code-plugin).
> Want the CLI too (for `mokata setup claude`, `mokata approve`, CI)? Install it **isolated** —
> pipx, `uv tool` or Homebrew below — then follow [Getting started](../getting-started.md).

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

## At a glance

| Method | Command | Status | Best for |
|---|---|---|---|
| uv tool (recommended) | `uv tool install "mokata[full]"` | **Live** (on PyPI) | An isolated `mokata` + everything full mode uses — then `mokata setup claude --mode full`; update with `uv tool upgrade mokata` |
| pipx (recommended) | `pipx install "mokata[full]"` | **Live** (on PyPI) | The same, for pipx users; update with `pipx upgrade mokata` |
| pip | `pip install mokata` | **Live** (on PyPI) | Last resort — inside a project venv this mixes mokata's deps into yours; prefer pipx / uv tool |
| uv (pip) | `uv pip install mokata` | **Live** (on PyPI) | Same caveat as pip — it installs into the active environment |
| uvx (zero-install run) | `uvx mokata --version` | **Live** (on PyPI) | Running mokata once without installing |
| pipx run (zero-install) | `pipx run mokata --version` | **Live** (on PyPI) | The pipx equivalent of `uvx` |
| Homebrew | `brew install JasGujral/mokata/mokata` | **Live** (tap `JasGujral/mokata`) | macOS/Linux users who manage tools with brew |
| npm / npx | — | **Not applicable** — mokata is a Python package, not an npm one | (use `uvx`/`pipx run` for zero-install) |

> **Honest status.** pip/pipx/uv/uvx are live because mokata is published on PyPI, and Homebrew
> is live from mokata's own tap, `JasGujral/mokata` — **not** homebrew-core, so the formula must
> be reached through the tap (`brew install JasGujral/mokata/mokata`) rather than by the bare
> name. There is **no npm package**, so `npx mokata` does not apply — use `uvx`/`pipx run` for a
> zero-install runner.

## Install the Claude Code plugin

Inside Claude Code, in your repo:

```text
/plugin marketplace add JasGujral/mokata-oss
/plugin install mokata@mostack
/mokata:setup full
```

The first two install the plugin; it is live as soon as `/plugin install` finishes — no restart.
The third sets this repo up: one plan, one approval, then a tour of your own code (below).

`/plugin marketplace add` reads `.claude-plugin/marketplace.json` from the GitHub repo and
registers it as a marketplace named `mostack`, and `@mostack` is that name. Nothing is installed into your project's Python environment and nothing
needs `pip`.

**One pinned version for everything.** The MCP server starts as
`uvx --python ">=3.12" --from "mokata[full]==<plugin version>" mokata-mcp`. On its first start it records that
environment's interpreter in the plugin's data directory (`~/.claude/plugins/data/mokata-mostack/`),
and the plugin's hooks and its CLI launcher (`src/mokata/hooks/mokata-launch`, used by
`/mokata:doctor` and `/mokata:review-window`) run that same interpreter — so the plugin, its MCP
server, its hooks and the IDE are always the same mokata, with every `full` package (semantic
memory model, code-review-graph, the TypeScript parser, the IDE's web stack). Before that first
start the hooks use any Python 3 with the plugin's own source (same version, core only), or
`uvx` when there is no Python at all.

**Requirement: [`uv`](https://docs.astral.sh/uv/)** (it provides `uvx`; it fetches a Python if you
have none). Without it the commands, skills and hooks load but the MCP server cannot start, and
the first session says how to get uv:

- macOS / Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh` (or `brew install uv`)
- Windows: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
  (or `winget install --id=astral-sh.uv -e`)

then restart Claude Code.

**First start costs one download.** uv fetches `mokata[full]` once: about 100 packages, ~400 MB in
uv's cache (13 s on a fast link when measured; minutes on a slow one). If `/mcp` shows mokata
failed during that first download, select Reconnect there. `/mokata:setup full` never starts the
download itself: while it is still under way, setup says so in one line and stops — run it again
when `/mcp` shows mokata connected.

**`/mokata:setup full` — one plan, one approval** (the code graph, search by meaning, lexical search — the
same end state as `uv tool install "mokata[full]"` + `mokata setup claude --mode full`). It runs
the plugin's pinned environment and:

1. shows ONE plan — the repo's init (when it has no `.mokata/` yet), Claude Code's session-worktree
   settings, the mode's settings, the semantic model download (~30 MB from huggingface.co), the
   tour, and the code graph's background build with its time and disk cost — and writes nothing;
2. asks you for ONE approval of exactly that plan;
3. applies it, runs the tour on your repo (a recently changed function and its real callers, read
   from your files, before any index exists), then starts the code graph's build in the
   background. The closing block says it is building; `/mokata:doctor` and the review window show
   its progress.

It writes no `.claude/` hooks, statusLine, MCP grant, `.mcp.json`, commands or skills, because
the plugin already is that wiring — only `worktree.baseRef` in `.claude/settings.json`,
`.worktreeinclude` and one `.gitignore` row. No restart.

**Uninstall (two steps).** In the repo, run `mokata unsetup claude` through the plugin's launcher
(`MOKATA_VIA_PLUGIN=1 sh "$(cat ~/.mokata/plugin-root)/src/mokata/hooks/mokata-launch" unsetup claude`):
it removes what setup wrote and lists what is left behind, with sizes and one removal command
each. Then `/plugin uninstall mokata@mostack`.

**Check it:** `/mokata:doctor` reports the plugin route — uv found · package resolved · plugin and
package versions match · MCP server running · hooks firing — and each failing check's fix.

**The IDE preview:** `/mokata:review-window` opens mokata's review window from the plugin route —
the same pinned `mokata[full]`, no extra install.

From a local clone (contributors), the same route works with a path:
`/plugin marketplace add ~/path/to/mokata-oss`. Claude Code caches one copy per plugin version,
so an edited copy under an unchanged version is served stale — use `claude --plugin-dir` while
developing.

> **Command form ↔ install route.** The namespaced `/mokata:<name>` form below is the **plugin**
> render. Via the `mokata setup claude` route the same commands appear **bare** in your `/` menu
> — `/<name>` (drop the `mokata:` prefix). Use one route per repo, not both: both wire the same
> hooks.

Either route makes the slash commands available — `/mokata:brainstorm`, `/mokata:spec`, `/mokata:test`, `/mokata:develop`,
`/mokata:review`, `/mokata:debug`, `/mokata:optimize`, `/mokata:bug` — and wires its hooks (declared in
`hooks/hooks.json`):

- **SessionStart** → `hooks/session_start.py` (async/observability) — injects the bootstrap
  briefing.
- **PreToolUse** → `hooks/secret_guard.py` (sync **security**, **exit code 2**, matcher
  `Write|Edit|MultiEdit|Bash`) — blocks a write or shell command carrying a secret. **Not
  overridable with `mokata gate override`**, which covers the run-state gates only.
- **PreToolUse** → `hooks/gate_guard.py` (sync **methodology / run-state**, **exit code 2**,
  matcher in `hooks/hooks.json`) — blocks a write that breaks the run's discipline.
  **Overridable** with `mokata gate override <gate> --reason "<why>"`, scoped to that session
  and written to the audit ledger; the override needs your approval passphrase (see
  [what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt)).
- **PostToolUse** → `hooks/dirty_track.py` (async/bookkeeping, matcher
  `Write|Edit|MultiEdit|NotebookEdit`) — records touched paths into the session graph dirty-set
  so the code graph is reconciled before the next query answers. It never blocks (always exits 0).

The two `PreToolUse` guards are *sync* blocks, and they differ in kind: no `gate override` lifts
a secret-guard block, while a run-state block can be overridden on the ledger. The gate-guard never blocks a test
file — you must be able to write the failing test.

Confirm the exact install handle in `.claude-plugin/marketplace.json`. To verify the
install: the `/` commands appear, the SessionStart hook injects the briefing, planting a secret
in a tool input is blocked by `secret_guard` (exit 2), and — mid-run, before a failing test —
an implementation write is blocked by `gate_guard` (exit 2).

Want the terminal CLI too (`mokata approve`, `mokata doctor`, CI)? Install it **isolated** with one
of the methods on this page (pipx, `uv tool`, Homebrew; plain pip last).

> **Heads up:** the CLI alone gives you the `mokata` command **in your terminal only** — it does
> **not** put mokata inside Claude Code (no slash commands, no hooks). The plugin above does that;
> so does **`mokata setup claude`** (see [Getting started](../getting-started.md)). Why two ways:
> [How mokata uses an LLM: harness vs CLI](../concepts/execution-model.md).

See the [CLI reference](../reference/cli.md). To get the full workflow (slash commands,
tools, hooks) inside Claude Code **without** installing the plugin — or to wire mokata into
another harness — see [Use mokata without the plugin](use-without-plugin.md).

## pipx (recommended)

[pipx](https://pipx.pypa.io) installs the CLI into its own isolated environment and puts `mokata`
on your PATH — no venv juggling, no dependency conflicts.

```bash
pipx install mokata
mokata --version
```

Upgrade with `pipx upgrade mokata`; uninstall with `pipx uninstall mokata`. `mokata update`
does the same in one step for any install — it shows the release notes and the command, and asks
first (`--yes` answers that question).

## uv tool

The uv equivalent of pipx — its own environment, `mokata` on your PATH:

```bash
uv tool install mokata
mokata --version
```

Upgrade with `uv tool upgrade mokata`; uninstall with `uv tool uninstall mokata`.

## pip / uv pip (last)

```bash
pip install mokata            # into the active environment
uv pip install mokata         # the uv equivalent
```

> **Inside a project venv this mixes mokata's deps into yours — prefer the above.** It also binds
> the hooks `mokata setup claude` wires to that venv's path, so they break when the venv is
> recreated. `mokata doctor` and `mokata setup claude` warn when they find mokata installed inside
> the repo's own environment, or an older copy on PATH shadowing the one you meant to run.

That already installs the MCP SDK, so `mokata-mcp` works with no extra step — you do **not** need
a `[mcp]` extra (it's a no-op alias kept only for backwards compatibility).

Optional extras (each is degrade-clean when absent — never required):

```bash
pip install "mokata[full]"      # everything `--mode full` wires: embeddings + graph-ts +
                                #   code-review-graph + the IDE companion's web stack
pip install "mokata[postgres]"  # optional shared-memory / session Postgres backend
pip install "mokata[schema]"    # richer manifest validation messages (jsonschema)
```

## Zero-install runners (uvx / pipx run)

Run mokata once without installing it — handy in CI or to try a command:

```bash
uvx mokata --version           # uv's runner
pipx run mokata stacks list    # pipx's runner
```

## Homebrew

mokata ships from its own tap, **`JasGujral/mokata`**. One command installs it — `brew` resolves
the tap from the fully-qualified name, so no separate `brew tap` step is required:

```bash
brew install JasGujral/mokata/mokata
mokata --version
```

Upgrade with `brew upgrade mokata`; uninstall with `brew uninstall mokata`.

mokata is **not in homebrew-core**, so a bare `brew install mokata` does not resolve — use the
fully-qualified name above, or tap first and then use the short name:

```bash
brew tap JasGujral/mokata
brew install mokata
```

> On Homebrew 6.0.15 and newer, third-party taps must be trusted before a formula loads. If brew
> reports *"Refusing to load formula … from untrusted tap"*, run `brew trust JasGujral/mokata`
> once and re-run the install.

Homebrew builds Python formulae from source with `--no-deps`, so the formula vendors mokata's
whole dependency tree — including the MCP SDK — into its own virtualenv. `mokata-mcp` therefore
works from a brew install exactly as it does from pip.

## "mokata needs Python 3.12 or newer"

mokata requires **Python 3.12+**. On an older Python, pip refuses the install
(`requires-python >=3.12`), and a checkout run without installing (the Claude Code plugin's hooks,
`mokata-launch`, a clone on `PYTHONPATH`) says so in one line, naming the Python it found — for
example *"found Python 3.10 (python3), but mokata needs Python 3.12+"*. Fix it either way:

- install uv — `uv tool install mokata` and the plugin route fetch a Python 3.12 themselves; or
- install Python 3.12+ (python.org, `brew install python@3.12`, `uv python install 3.12`, or your
  distro's package) and install mokata with it.

## Which setup command do I need?

`mokata init`, `mokata setup claude`, and installing the plugin are **three different things**,
and the most common mokata support question comes from treating them as one. They answer three
separate questions, and you may need one, two, or all three.

### The decision table

| You want… | Run | What it touches | What it does NOT do |
|---|---|---|---|
| **A governed config in this repo** — profile, capability chains, the constitution, the audit ledger | `mokata init` (interactive) | `.mokata/` in the current directory | Does **not** touch Claude Code. No slash commands, no Agent Skills, no MCP server, no hooks. Your agent is unchanged. ⚠ **`mokata init --yes` is the exception** — see below. |
| **mokata inside Claude Code** — slash commands, Agent Skills, the MCP server, the gate hooks, the status line | `mokata setup claude` | `.claude/` (commands, skills, `settings.json`) + the MCP registration. Runs `init` for you if `.mokata/` is missing | Does **not** install the mokata package (pipx / uv tool / brew / pip already did that), and does **not** replace the upgrade when a new version ships. |
| **The Claude Code plugin** (mokata's own marketplace) | `/plugin marketplace add JasGujral/mokata-oss` then `/plugin install mokata@mostack` | Claude Code's own plugin cache — a self-contained copy with its own hooks and MCP registration (the server starts through `uvx`, so `uv` must be on PATH) | Does **not** put the `mokata` CLI on your `PATH`, and is **not** rewired by `mokata setup claude`. Use it *or* `setup`, not both — both wire the same hooks. *(A community-marketplace listing is pending submission.)* |

### The one-line version

- **`init` = your repo.** It writes `.mokata/`.
- **`setup` = your agent.** It writes `.claude/`.
- **plugin = an alternative to `setup`,** not an alternative to `init`.

### Do I need both `init` and `setup`?

Run **`mokata setup claude`** and you are done — it initializes the repo as part of wiring the
harness. Run `mokata init` on its own only when you want mokata's engine from the terminal, from
CI, or from a non-Claude agent, with your Claude Code setup left alone (`mokata init --yes` is the exception: it also wires the run-state gate into Claude Code, see below).

`mokata init --mode seatbelt|memory|full` picks *how much of the engine* to configure. It is a
profile choice, not a wiring choice — no *mode* wires Claude Code.

### 🔴 `--yes` wires the harness (changed in 0.0.19)

The sentence above used to end *"after any `init`, the harness is wired by `mokata setup
claude` or not at all."* That is no longer true, and the difference matters most to the
people least likely to be watching a terminal.

**`mokata init --yes` now runs `setup claude` at project scope as part of the init.** `--yes`
is consent to the whole plan, and wiring the run-state gate is part of that plan, so
`--yes` answers that question for the wiring too. (An agent with a shell can pass `--yes` as well.)
Concretely, a non-interactive init writes:

- `.claude/commands/` (the slash commands) and `.claude/skills/` (the Agent Skills);
- `.claude/settings.json` — the SessionStart briefing, `secret-guard`, `gate-guard`, the MCP
  permission grant, and the status line (existing JSON is merged, never overwritten);
- `.mcp.json` — the `mokata` MCP server registration;

and it **spawns a short-lived `mokata-mcp` subprocess** to check the server answers and serves
the same version as the CLI. **CI and scripted callers that timed or sandboxed `mokata init`
should expect those writes and that subprocess.** Reverse it with
`mokata unsetup claude --scope project`.

This applies to `--mode` too: `mokata init --mode memory --yes` wires; `mokata init --mode
memory` on a terminal does not.

An init that wires *nothing* prints whether the run-state gate is
enforcing here, in three states: enforcing, not wired, or *could not be verified*.

`mokata init --preview` previews the whole write. On its own it shows the `.mokata/` plan and
states that harness wiring is not part of that run, naming `--yes`, the wizard's offer and
`mokata setup claude`. With `--yes` it also renders the harness plan — through the same
renderer the wiring uses.

## Upgrading mokata

Installing the new package is **not** the whole upgrade. Upgrading the package replaces the
code; it does not touch `.claude/settings.json`, which still carries the wiring the *previous*
version wrote. A hook added — or a tool matcher widened — since your last `mokata setup claude`
is simply not there. Nothing errors. The gate just never fires.

### Upgrade the package, then the same setup

```bash
uv tool upgrade mokata             # or: pipx upgrade mokata — both keep the [full] extra
mokata setup claude --mode full    # refresh the wiring (previews, asks first); keeps config + memory
# restart Claude Code, then:
mokata doctor
```

⚠ Not `uv tool install --upgrade mokata`: naming mokata WITHOUT `[full]` rebuilds the tool env
without the extra. The setup is the same one you set up with: `mokata setup claude` runs `mokata init` only on a
repo with no `.mokata/`, so on an existing repo it refreshes the wiring and nothing else — new
commands appear and stale mokata commands are removed. Never use `mokata init --force` to
update; it resets the repo's config to defaults.

### `mokata update` — one action, any install

```text
$ mokata update
mokata update

  installed  0.0.25  (uv-tool; keeps mokata[full])
  latest     0.0.26

What changed 0.0.25 → 0.0.26:
  0.0.26
    ...the release notes...

Will run:
  uv tool upgrade mokata

Then, automatically (`mokata update --finish` with the new mokata):
  mokata setup claude

Update now? [Y/n]
```

- The **command** is the installer's own and keeps your extras: `uv tool upgrade mokata`,
  `pipx upgrade mokata` (`--include-injected` when you injected packages), or
  `python -m pip install --upgrade "mokata[full]"` with the extras your environment has. A plain
  `pip install -U mokata` would never install a package a newer `[full]` adds.
- After it, the **new** mokata refreshes the vendored commands/skills and re-wires only if the
  wiring changed — you end up current with one yes.
- **Windows:** mokata's files are locked while it runs, so the update starts the moment the
  command exits; your next `mokata` command says how it went. Close Claude Code sessions using
  mokata first (their MCP server holds mokata's files).
- `mokata update --check` prints all of this and runs nothing. Offline, it says so and prints the
  command.
- A source checkout gets `git pull`; the plugin gets Claude Code's `/plugin` steps.

### Commands and skills only: `mokata setup claude --skills-only`

`mokata setup claude` copies mokata's slash commands and Agent Skills into `.claude/commands`
and `.claude/skills` — committed with the repo, they give a teammate the methodology on clone
with nothing installed. When those files differ from the installed mokata (you upgraded and
did not re-run setup, or someone edited them), `mokata update` says so and offers
`mokata setup claude --skills-only`: it rewrites only the commands and skills (and removes the
ones mokata no longer ships). No init, no MCP, no hooks, no `settings.json`, no dependency.

### How you find out the wiring went stale

You do not have to remember to check. The same verdict reaches you three ways:

- the **SessionStart briefing** carries one line when — and only when — your wiring is out of
  date;
- the **`status` MCP tool** reports it, which is what covers the case where the hooks are dead
  and therefore cannot tell you anything themselves;
- **`mokata doctor --wiring`** answers on demand and exits non-zero when the wiring is not both
  launchable and current.

If the wiring is current, none of them say anything.

## Then what?

```bash
mokata --version               # confirm the install
mokata init                    # scaffold a config (asks, or takes --yes)
mokata stacks list             # browse ready-made governed stacks for your framework
```

See [Community stacks](community-stacks.md) to adopt a ready-made governed stack, and
[Getting started](../getting-started.md) to wire mokata into Claude Code with
`mokata setup claude`.

## Related

- [`mokata-hook: command not found`](fix-mokata-hook-command-not-found.md) — the gates are wired
  but not launchable.
- [Use mokata without the plugin](use-without-plugin.md) — everything `mokata setup claude`
  wires, in detail.
- [How mokata uses an LLM: harness vs CLI](../concepts/execution-model.md) — why the CLI and the
  in-Claude experience are two different surfaces.
