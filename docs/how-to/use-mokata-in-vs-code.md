# Use mokata in VS Code

> **Planned — not yet available.** The VS Code extension (and its Copilot Chat integration)
> has not shipped in a release. It exists from source in the repo but is not published or
> supported as a released feature; treat everything below as roadmap. The supported way to run
> mokata today is the pip-first path — see [Getting started](../getting-started.md).

mokata's governance and memory can show up **where you already work** — inside VS Code. The
extension is a **thin client** over the mokata CLI: it renders what mokata already
knows, and the one file it writes itself is `.vscode/mcp.json`, after you confirm (the Governance view runs `mokata govern`, which refreshes its own page under `.mokata/temp_local/`); it defers changes to the mokata CLI, where most writes ask at a terminal or take an explicit `--yes` (human-shaped, not agent-proof).

> **Honest scope:** the editor extension is **VS Code only** today. JetBrains and Neovim are on
> the [roadmap](#roadmap-jetbrains-neovim) — not built yet, and intentionally not stubbed.

## Install

The extension lives in the mokata repo under [`editors/vscode/`](https://github.com/JasGujral/mokata-oss/tree/main/editors/vscode).
Until it's published to the Marketplace, build it from source:

```bash
cd editors/vscode
npm install
npm run compile          # tsc -> out/
npx vsce package         # produces mokata-vscode-*.vsix
```

Then in VS Code: **Extensions ▸ … ▸ Install from VSIX…** and pick the `.vsix`. (For
development, open `editors/vscode` in VS Code and press **F5** for an Extension Development
Host.) You need the mokata CLI installed too — `pipx install mokata`, `pip install mokata`, or
`brew install JasGujral/mokata/mokata`.

## What it shows

- A **status-bar badge** — the mokata stage badge / one-line `mokata status`, refreshed on a
  timer and whenever anything under `.mokata/` changes.
- A **“mokata: Governance & Memory” panel** in the activity bar, with four sections (the Governance one runs `mokata govern`, which also refreshes its own page, `.mokata/temp_local/govern.html`),
  each rendered straight from the CLI:
  - **Run progress & lanes** — `mokata progress --lanes`
  - **Governance & gate verdicts** — `mokata govern`
  - **Memory & health** — `mokata memory` (incl. the memory-health nudge)
  - **Status** — `mokata status`
- **Command Palette** commands (all prefixed `mokata:`) for each view, a **Refresh**, and
  **“Run a /mokata command in the terminal…”**.

## What it runs, and what it leaves to you

The extension runs a fixed list of view subcommands. Anything that changes
state — `init`, `spec`, `develop`, `ship`, `remember`, … — is **deferred to a terminal**: the
“Run a /mokata command…” action *types* the command into a VS Code terminal for **you** to
review and run. The extension stages it; you press Enter. The one file the extension itself writes is
`.vscode/mcp.json`, after you confirm.

## Use mokata in GitHub Copilot Chat

The same extension goes deeper than the Stage-63 Copilot prompt-files: it makes mokata reachable
**inside Copilot Chat** (which lives in VS Code) — reads (the governance read runs `mokata govern`, which refreshes its own page), and defers changes to the mokata CLI, where most writes ask at a terminal or take an explicit `--yes` (human-shaped, not agent-proof).

### The `@mokata` chat participant

Type **`@mokata`** in Copilot Chat to pull up mokata's state without leaving the chat:

- `@mokata /status` — the stack status
- `@mokata /progress` — run progress & parallel lanes
- `@mokata /memory` — memory + the health nudge
- `@mokata /why` — governance & gate verdicts (why a gate blocked)

These render the output of the **same CLI commands** the panel uses (via the Stage-64
thin client's `READ_COMMANDS` whitelist). When a request would **change** your project
(`spec`, `develop`, `ship`, `remember`, …), `@mokata` **proposes** the exact slash /
`mokata …` command and offers a button to **stage** it in a terminal — you press Enter.
The participant shows views and stages a command for you to run. It needs VS Code 1.90+ with
Copilot Chat; where the Chat API is absent it degrades cleanly (the badge and panel still work).

### Wire `mokata-mcp` into Copilot Chat (MCP)

So Copilot can call mokata's **MCP tools** directly (query / recall / govern …),
register the bundled `mokata-mcp` server. Run **“mokata: Register mokata-mcp with Copilot Chat
(MCP)…”** from the Command Palette — it merges (never clobbers) this into your workspace
`.vscode/mcp.json`:

```json
{
  "servers": {
    "mokata": { "command": "mokata-mcp", "args": [], "type": "stdio" }
  }
}
```

(The canonical snippet ships at `editors/vscode/mcp/mokata.mcp.json`.) **Honest about the user
step:** VS Code then shows a **Start / Trust** prompt for the server — that step is *yours*; the
extension can't auto-trust an MCP server. Which of the server's tools stage a proposal and which write directly (`review_record` and `progress_mark` append evidence) is listed on one page: [what mokata enforces, and what it doesn't](../security.md#what-mokata-enforces-and-what-it-doesnt).

## Opt-in & degrade-clean

- **Opt-in** — installing the extension is the opt-in; you can also flip `mokata.enable` off to
  hide it in a given editor. The `@mokata` participant and MCP wiring are likewise only active
  when you have Copilot Chat / start the server.
- **Degrade-clean** — if mokata isn't installed, or the folder isn't a mokata project, you get
  a short, friendly message (“mokata is not installed…”, “mokata is not initialized…”), never
  an error spew.

### Settings

| Setting | Default | Meaning |
|---|---|---|
| `mokata.enable` | `true` | Show the badge + panel (opt-out toggle). |
| `mokata.cliPath` | `mokata` | Path to the CLI if it isn't on your `PATH`. |
| `mokata.refreshIntervalSeconds` | `30` | Badge refresh cadence; `0` disables the timer. |

## Verifying it works (manual-verification leg)

A VS Code extension can't run inside mokata's Python test suite, so the **real editor run is a
manual-verification leg** (like the live-DB integration leg). What *is* auto-tested in CI: the
extension scaffold (`package.json` parses + declares its commands/contributions, `tsconfig`
present), that it spawns **only a fixed whitelist** of four subcommands (`govern` among them also refreshes its own page, `.mokata/temp_local/govern.html`;
no durable-write subcommand is wired), and that the degrade-clean copy is present. To verify the
live experience: open a mokata-initialized project, confirm the badge appears, expand the panel
sections, and run **“mokata: Run a /mokata command in the terminal…”** — it should open a
terminal with the command staged but **not executed**.

For the **Copilot Chat** pieces (Stage 64b), the same applies: auto-tested in CI are the
`chatParticipants` contribution, that the participant **runs only the fixed `READ_COMMANDS` whitelist, `govern` included, which refreshes its own page** (its
intent map targets only the `READ_COMMANDS` whitelist; write verbs resolve to a *propose* intent,
never a spawn), and that the `mokata-mcp` MCP snippet is valid JSON naming `mokata-mcp`. The
**live Copilot run** is the manual-verification leg: in a Copilot-enabled VS Code, type
`@mokata /status` (and `/why`, `/progress`, `/memory`), confirm a write ask like “@mokata ship
it” *proposes* the command with a **Stage in a terminal** button (not run), then run the
**Register mokata-mcp…** command and use VS Code's Start/Trust prompt to enable the server.

## Roadmap: JetBrains & Neovim

Editor presence beyond VS Code is planned but **not yet built**:

- **JetBrains** (IntelliJ/PyCharm) — a tool window mirroring the VS Code panel.
- **Neovim** — a statusline/sidebar integration.

Both will follow the same rule as the VS Code client: a **thin** surface that
leaves changes to the mokata CLI. They are deliberately **not stubbed** until they
actually work.
