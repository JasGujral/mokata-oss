# Use mokata in Cowork

Cowork supports plugins, so mokata installs there the same way it does in Claude Code — as a
plugin from the `mostack` marketplace. The pipeline, the knowledge graph, and
the memory all work. One capability differs, and mokata is honest about it: **PreToolUse hook
enforcement is not guaranteed in Cowork**, so mokata declares `hooks` **absent** there. That
costs you *both* PreToolUse hooks — the **secret-guard** and the run-state **gate-guard** — so a
native edit is not scanned or blocked. This guide covers the install, the `/mokata:*` surface, and exactly what
degrades and why.

## Install

In Cowork, add the marketplace and install the plugin:

```text
/plugin marketplace add JasGujral/mokata-oss
/plugin install mokata@mostack
```

(That's the public mirror. From a local clone you can add the marketplace by directory path
instead.) After installing, restart the session so the commands load.

> **Honest about what this is.** `marketplace add` here registers **the mokata repo itself** as
> a local marketplace (it reads that repo's `.claude-plugin/marketplace.json`) — mokata is **not
> listed in any public plugin directory** yet; that listing is pending. This is the same
> manual route described in [Install the plugin](install-mokata.md#install-the-claude-code-plugin).

`mokata setup` is **not** used for Cowork — `setup` accepts `claude`, `codex`, `cursor`,
`copilot`, `windsurf`, `gemini`, and `aider`, i.e. harnesses with *no* plugin path. Cowork has
one, so the plugin install above is the route here.

## The `/mokata:*` surface

> **Command form ↔ install route.** This page uses the **plugin** render, `/mokata:<name>`. Via
> the pip-first `mokata setup claude` path the same commands appear **bare** — `/<name>` (drop the
> `mokata:` prefix).

Everything the plugin ships is harness-agnostic — the same `templates/commands/*.md` and the
bundled `mokata-mcp` server — so the slash commands work in Cowork:

- `/mokata:brainstorm`, `/mokata:spec`, `/mokata:test`, `/mokata:develop`, `/mokata:review`,
  `/mokata:ship` — the spec-driven TDD pipeline.
- `/mokata:refine`, `/mokata:debug`, `/mokata:bug`, `/mokata:optimize`, `/mokata:onboard`,
  `/mokata:version`.
- The MCP tools (init, memory, vault, spec-check, …). Which of them stage a proposal and which
  write directly is listed in
  [what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt).

Run `mokata harness cowork` any time to see Cowork's capability matrix.

## Capability differences vs Claude Code

mokata models Cowork honestly through its harness boundary — it declares a capability absent unless it can verify it. Cowork's profile:

| Capability | Cowork | Notes |
|---|---|---|
| commands | ✅ | the `/mokata:*` slash commands load from the plugin |
| context_injection | ✅ | the SessionStart briefing is injected |
| subagents | ✅ | parallel/fan-out execution is available |
| **hooks** | ❌ | **neither PreToolUse hook may run in Cowork** — not the secret-guard, not the run-state gate-guard |

**What this means in practice.** In Claude Code, mokata wires two PreToolUse hooks. Neither is
guaranteed to fire in Cowork, so **do not rely on either** — and they fail differently:

- **The secret-guard** (in Claude Code: blocks a secret on every `Write`/`Edit`/`MultiEdit`/`Bash`
  *before* the tool acts). If it doesn't fire, a secret written by a *raw* tool call that bypasses
  mokata is not caught the way the Claude Code hook would catch it. Writes that go through
  mokata's own commands and MCP tools take a different path, described on the trust page linked
  below.
- **The run-state gate-guard.** In Cowork
  there is **no fallback at all.** The gates live *only* in the hook, so there they
  **are not enforced**: the agent can write implementation code before an approach is approved,
  before the spec is emitted, before a failing test exists, or outside the spec's authorized
  surface, and nothing intercepts it. The
  `/mokata:*` pipeline still runs and `/mokata:review` still flags divergence after the fact —
  but that is a review, not a seatbelt. Say it plainly: **hard TDD enforcement is Claude-Code-only.**

What asks for approval, what writes directly and what can leave the machine are listed in
[what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt).

## Validate it loaded

- The commands appear under `/mokata:*` in the command list.
- `mokata harness` lists `cowork` with the matrix above.
- `mokata doctor` reports the resolved config/providers.

If a capability you need isn't available in your Cowork build, mokata's harness matrix
declares it absent, and the CLI and MCP tools remain available.
