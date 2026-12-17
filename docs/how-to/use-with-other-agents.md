# Use mokata with other AI agents

mokata is not Claude-Code-only. It runs behind a thin **harness boundary**, so the same
engine — the spec-driven pipeline, the completeness gate, the knowledge graph, self-healing
memory, governance — gives each agent its commands and context; only Claude Code also enforces
the gates (hooks). mokata wires its command
set into each agent's **native** command surface (as `/<name>` — e.g. `/brainstorm`, `/spec`) and
degrades **clearly** where an agent lacks a capability (it never pretends).

> One command per agent: `mokata setup <agent>` (asks, or takes `--yes`; idempotent; reversible with
> `mokata unsetup <agent>`). See the live matrix any time with `mokata harness`.

## What's wired, what degrades (per agent)

<!-- mokata:claim:HAR-2:start -->
| Agent | Label | Commands | Context | PreToolUse hooks | Subagents | MCP server | Where mokata writes |
|---|---|---|---|---|---|---|---|
| **Claude Code** (`claude`) | enforced | ✅ | ✅ | ✅ secret-guard + run-state gate-guard | ✅ | auto | Claude Code slash commands (.claude/commands/*.md) |
| **Codex** (`codex`) | advisory | ✅ | ✅ | ❌ *degrades* | ❌ *degrades* | manual | Codex prompts (.codex/prompts/*.md) |
| **Cowork** (`cowork`) | advisory | ✅ | ✅ | ❌ *degrades* | ✅ | — | its plugin host |
| **Cursor** (`cursor`) | advisory | ✅ | ✅ | ❌ *degrades* | ❌ *degrades* | auto | Cursor commands (.cursor/commands/*.md) + rules context; MCP via .cursor/mcp.json |
| **GitHub Copilot** (`copilot`) | advisory | ✅ | ✅ | ❌ *degrades* | ❌ *degrades* | manual | Copilot prompt files (.github/prompts/*.prompt.md) + instructions context |
| **Windsurf** (`windsurf`) | advisory | ✅ | ✅ | ❌ *degrades* | ❌ *degrades* | manual | Windsurf workflows (.windsurf/workflows/*.md) + rules context |
| **Gemini CLI** (`gemini`) | advisory | ✅ | ✅ | ❌ *degrades* | ❌ *degrades* | auto | Gemini CLI commands (.gemini/commands/*.toml) + MCP via .gemini/settings.json |
| **Aider** (`aider`) | advisory | ❌ | ✅ | ❌ *degrades* | ❌ *degrades* | manual | Aider reference prompts (.aider/mokata-commands/) + conventions context — Aider has NO native slash-command files |
<!-- mokata:claim:HAR-2:end -->

Aider has **no user-authored slash-command file system** (its `/commands` are built-in), so
mokata declares `commands` **absent** for it and ships the mokata prompts as **reference**
files (`.aider/mokata-commands/`) you `/read` or paste — never pretended to be native commands.

### What "degrades clearly" means

mokata declares a capability **absent** unless it can verify the agent really supports it
(the Stage-52 inviolable: *when unsure, declare absent*). When the engine needs an absent
capability the harness boundary returns a **clear** result that **names** the missing
capability:

- **No PreToolUse hooks** (every agent except Claude Code): **only Claude Code declares the
  `hooks` capability**, so on Codex, Cursor, Copilot, Windsurf, Gemini CLI, Aider and Cowork *neither*
  PreToolUse hook is wired. Two distinct consequences, and they are not equally recoverable:

    - **The secret-guard doesn't run on native writes**, so a native edit is not scanned for
      secrets. Writes that go through mokata's own commands and MCP tools are a different path;
      what asks, what writes directly and what is staged is listed in
      [what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt).
    - **The run-state gates.** <!-- mokata:claim:RUN-GATES:start -->The four run-state gates (`approach-approval`, `no-code-without-failing-test`, `spec-persisted` and `spec-scope`) block the agent's own code edits in Claude Code, while a run is active and the hooks are wired, and enforce nothing in any other harness. What Claude Code hooks enforce, and when: [mokata.ai/security](https://mokata.ai/security/#what-claude-code-hooks-enforce-and-when).<!-- mokata:claim:RUN-GATES:end --> With
      no hook there is no interception of a native `Write`/`Edit`, so on these agents the agent
      **can** write implementation code before an approach is approved, before the spec is emitted,
      before a failing test is on record, or outside the spec's authorized surface — and nothing
      will stop it. The mokata commands still run the pipeline, and `/review` still catches
      divergence after the fact, but the *hard* seatbelt is Claude-Code-only. Nothing mokata ships
      works around this; there is no non-hook substitute. If enforced TDD is why you're here, use
      Claude Code.

- **No native subagents**: parallel fan-out falls back to mokata's sequential gated flow
  (the cost estimate + two-stage review still apply).
- **MCP is a manual step**: register the `mokata-mcp` server with the agent per its docs
  (mokata states this in the setup plan rather than half-wiring a schema it can't be sure of).

## Quickstart

```bash
# wire mokata into your agent (shows the files it will write, then asks)
mokata setup cursor          # or: copilot · windsurf · gemini · aider · codex · claude
# … point the agent at the generated commands; register mokata-mcp if the table says "manual"
mokata harness               # see the full capability matrix any time
mokata unsetup cursor        # reverse it cleanly — no residue
```

Setup previews the files it will write or merge and waits for your `yes` (`--yes` answers it),
and is **idempotent** (re-running converges), and **merge-safe** (an existing `mcp.json` /
`settings.json` keeps its other entries). `unsetup` removes what setup wrote and
leaves your `.mokata/` config in place.

## Integrating a tool `setup` does not cover

mokata is **Claude-Code-first** — start with the two-command Claude Code plugin
(`/plugin marketplace add JasGujral/mokata-oss`, then `/plugin install mokata@mostack`), or an
isolated CLI install (`pipx install mokata` / `uv tool install mokata` / brew) →
[`mokata setup claude`](use-without-plugin.md); see [Using mokata in Claude Code](use-the-plugin.md).
For other harnesses, install the CLI the same isolated way — plain `pip install mokata` last, since
inside a project venv it mixes mokata's deps into yours. mokata never supplies the LLM — your
harness does.

What `setup` wires is just a bundle of three portable artifacts: the prompt templates
(`templates/commands/*.md`), the `mokata-mcp` MCP server, and the hook scripts. For an agent
`mokata setup` does not cover (for example OpenCode), point it at those three using that harness's
own command/MCP/hook conventions; the harness boundary (`mokata harness`) degrades with a clear
message where the host lacks a capability, so the same workflow runs with fewer features. The paths
below go from highest fidelity down to the lowest common denominator.

### The CLI works anywhere

The [`mokata` CLI](../reference/cli.md) is a dependency-light Python tool (no required
runtime deps; `jsonschema` optional). It runs in any terminal, script, or CI, independent
of Claude Code. Any AI tool that can run shell commands can therefore call mokata — e.g.
have your assistant run `mokata query callers foo`, `mokata preview`, or `mokata doctor`
and read the output. Use this when a full harness integration isn't available — the CLI is
the engine's mechanics (it has no LLM of its own).

### Orchestrate external MCP servers

mokata has an **MCP registry + discovery** layer: drop a `.mokata/mcp.json` listing the MCP
servers you use (`{name, provides, command}`), and `mokata mcp` enumerates them and maps
them to stack roles/capabilities. mokata then lists those servers next to its own tools. Discovery
is pluggable and **degrades cleanly** — with no config present, the registry is empty and nothing
errors. mokata ships **`mokata-mcp`** — its own operations as native Claude Code tools — **and**
orchestrates the external MCP servers it discovers and routes to.

### Share a stack across a team

A mokata stack — which tools are wired, the profile, toggles, trust dials — is a committed,
reviewable manifest: `mokata export team-stack.json` to publish it, `mokata import team-stack.json
--yes` to validate and apply it on another repo. See [community stacks](community-stacks.md).

## See also
- [Use mokata without the plugin](use-without-plugin.md)
- [How mokata uses an LLM (harness vs CLI)](../concepts/execution-model.md)
