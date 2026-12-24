---
mokata_command_route: both
---

# Security

Report vulnerabilities **privately** via GitHub's
[private vulnerability reporting](https://github.com/JasGujral/mokata-oss/security/advisories/new) —
do not open a public issue. See the repository's
[`SECURITY.md`](https://github.com/JasGujral/mokata-oss/blob/main/SECURITY.md) for supported
versions and response expectations.

<!-- mokata:claim:TRUST-PAGE:start -->
## What mokata enforces, and what it doesn't

This section is generated from what mokata's code does, and its test suite fails when the text and the code differ (`python3 -m mokata.claims --check`). It is the one place the docs say what mokata writes, what it asks you about, what leaves the machine and what its hooks enforce.

### What waits for your approval

MCP write proposals are staged: the agent gets a proposal id and nothing commits until you approve it with `mokata approve <id>`. The tools that stage a proposal are `apply_proposal`, `audit_share`, `config_set`, `consolidate`, `events_share`, `evidence_commit`, `explain_commit`, `export_stack`, `import_stack`, `init`, `memory_export`, `memory_import`, `reconfigure`, `remember`, `reset`, `session_name`, `session_pull`, `session_push`, `spec_amend`, `spec_check`, `spec_emit`, `stacks_install`, `vault_pull`, `vault_push`, `worktree_clean`, `worktree_merge` and `worktree_remove`. `mokata approve` and `mokata gate override` need your approval passphrase, which the agent does not have.

Every approval and every gate override needs your approval passphrase, and so does a change to one of the settings the test runner and the gates read (`settings.baseline.silence_seconds`, `settings.baseline.test_command`, `settings.python`, `settings.small_route.test_roots`); it is typed with echo off in a terminal or into the review window's masked field. mokata never shows it, stores only a slow hash of it, and locks after 5 wrong tries. A test failure counts only when mokata ran your test command and the test runner reported that test failed. In Claude Code, mokata also refuses these commands from the agent before they reach you.

### What writes directly

A few MCP tools record evidence directly, with no proposal and no approval: `baseline`, `explain_save`, `progress_mark`, `review_record`, `run_finish` and `session_save`. `review_record` is the evidence `ship` accepts that the review ran, and the agent records it itself.

Run from an agent shell with no terminal and no `--yes`, these commands ask nothing and write directly: `export`, `mcp install`, `memory export`, `plan export`, `playbook`, `progress finish`, `progress fix-attempt`, `progress mark`, `progress record-review`, `progress working-set` and `vault pull`.

### CLI writes ask, or take `--yes`

At the command line a write puts its question to a terminal, and `--yes` answers it. That is a human-shaped step on the audit ledger, not agent-proof: an agent with a shell can pass `--yes`. Run from an agent shell with no terminal and no `--yes`, these commands ask and write nothing: `config set`, `graph adopt`, `reconfigure`, `reset`, `setup`, `team connect` and `unsetup`.

Commands that run your tests, open a server or a browser, need the network or an interactive session, or need state a scratch repository lacks (an emitted spec, a paused run, a worktree) were not driven, and nothing is claimed for them, nor for a command that takes `--yes` and is not named here.

### What leaves the machine

mokata sends no telemetry. A network call happens only when you ask for one, or through a tool you wire:

- `mokata update`, and the review window's update check, ask the release server for the newest version.
- The review window's pull-request fetch reads a pull request with your own login.
- The one-time meaning-search model download comes from huggingface.co.
- A team Postgres you configure is reached with its driver (`psycopg`).
- `mokata branch-protection-check` asks GitHub with `gh api`.
- An installer you approve (`pip` or `uv`) downloads packages.
- The plugin's `uvx` start downloads the pinned mokata package from PyPI the first time its MCP server starts.

### What Claude Code hooks enforce, and when

**Works with eight agents, enforced in one.** Claude Code is **enforced** while a run is active and the hooks are wired (`mokata doctor` says whether they are): hooks block native edits that break the run-state gates and run the secret guard. Codex, Cowork, Cursor, GitHub Copilot, Windsurf, Gemini CLI and Aider are **advisory**: mokata gives them its commands, context and (where wired) its MCP server, but no hook runs there, so a native edit is not blocked or scanned. `mokata harness` shows the label.

Two hooks can block a tool call: `secret-guard` (a credential is about to be written, committed or sent) and `gate-guard` (the run-state gates, which `mokata gate override <gate> --reason "<why>"` lifts for a session, on the audit ledger).

Your agent's own code edits are not staged: during an active run in Claude Code they are blocked unless the approach is approved, the spec is saved, a failing test is on record and the file is inside the spec's scope; where a run's state cannot be read they fail open and say so. Outside a run, and in any other harness, the run-state gates do not block them.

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

### The trust dial

`settings.trust` is the trust dial of the MCP surface: `settings.trust.mcp`, or the key of one MCP tool, is set to `read-only`, `propose-only` or `gated-write` (the default). `read-only` refuses that tool's writes. On the MCP surface `propose-only` and `gated-write` behave the same, because an MCP write that goes through the gate already stages a proposal for `mokata approve <id>`. `settings.trust.cli` is accepted and enforces nothing. Changing the dial is `mokata config set settings.trust.mcp <level> --yes`, which takes no passphrase, so an agent with a shell can change it too.

### Git hooks and git config

While the hooks are wired in Claude Code, an agent's write to a git hooks directory, to this repository's git config files, or to the global or system `core.hooksPath` goes through the human gate (`git-control`): the refusal records a proposal, and the human runs `mokata approve <id>` in their own terminal, which shows the write in full. What this gate does not see:

- A literal `cd`/`pushd` is followed, so a write after `cd .git/hooks` is judged inside the hooks directory; a computed one (`cd "$D"`, `cd -`, `popd`) is not, and only the run-state lane (in a pipeline session) refuses the write after it as unreadable.
- A Bash command mokata cannot parse (variables, `eval`, heredoc-fed interpreters, `find -exec`, `xargs`) is not seen by this gate either.
- `git config` is read through one level of `sh -c`; a `git config` after a `cd` into another repository is judged against this checkout's config (over-gating, never under).
- Porcelain that writes config as a side effect (`git remote add`, `git push -u`, `git branch -u`) is not gated: it sets fixed keys, not arbitrary ones.
- `.gitattributes`, `.git/info/attributes` and `.gitmodules` are not gated: they only select a filter/diff/merge driver, and a driver's program is defined in config, which is gated.
- Of the global and system git config, only `core.hooksPath` is gated; other keys there (`core.sshCommand`, `core.fsmonitor`, `core.pager`) are not.
- On a filesystem without file ids (FAT/exFAT, some SMB) the identity rule is off and only the name rule holds: a hard link to `.git/config` there is not seen.
- The approval is the person's: it takes the approval passphrase, which an agent with a shell does not have. The gate makes the write visible; the passphrase is what an agent cannot supply.

### What no local tool can stop

What no local tool can stop: a program the agent writes that changes mokata's files or your code directly, a browser tool allowed to run script in the review window while you type, or anyone you tell your passphrase to — never paste it into a chat. A program the agent runs as you that can read the passphrase file can try guesses against its hash offline. mokata refuses the agent's commands that reach that file — by name, through wildcards, and through recursive or archive readers aimed at its folder or one above — but that is a check of the command's text, and a same-user agent can still reach the hash through a command built another way (a path assembled in a variable, or reached relative to a `cd`); the passphrase's length and the cost of each guess are what stand behind it.
<!-- mokata:claim:TRUST-PAGE:end -->

## Security posture

mokata is a Claude Code plugin with **hooks, an MCP server and skills**: hooks run on every prompt
and tool call, the MCP server runs for the whole session, and skills are text the model reads.

### What runs, and where

| Piece | When it runs | What it is |
|---|---|---|
| Hooks (`src/mokata/hooks/hooks.json`) | `SessionStart`, `UserPromptSubmit`, `PreToolUse` (`secret-guard`, `gate-guard`), `PostToolUse` (`dirty-track`, `run-bind`), `PreCompact`, `SubagentStart`/`SubagentStop`, `Stop`, `SessionEnd` | A short Python process per event, run by Claude Code |
| Background helpers | After a hook returns | Short-lived detached Python processes that record spooled hook events, refresh the session briefing's cached facts and precompute code-graph lookups |
| MCP server (`mokata-mcp`) | For the Claude Code session | A local stdio server, launched on the plugin route as `uvx --python ">=3.12" --from "mokata[full]==<exact version>" mokata-mcp` |
| Review window (`mokata ide`) | When you start it | A local web server bound to `127.0.0.1`. It checks the `Host` header on every request (DNS rebinding). A browser is paired by a one-time link and then holds a session (see below) |
| Skills and commands | When Claude Code invokes them | Markdown the model follows; they run `mokata` CLI commands as shell commands |

### How the review window pairs a browser

- A browser is paired by a one-time link and then holds a session: the browser is handed a
  one-time pairing page in a temp folder only you can read, and its path is all `ps` shows. The page
  works once, expires after 15 minutes and gives a viewer session, which reads and does not open a
  terminal.
  The session is an HttpOnly cookie plus a secret the page's own scripts can read; the cookie alone
  reads nothing.
- No IDE credential is on a command line. When the browser cannot open the page (a Snap or Flatpak
  browser, a macOS folder prompt you declined, WSL), `mokata ide` at your terminal prints a separate
  one-time link, and only to a tty: a pipe or a model's tool is shown none. The record's control token only pings, focuses, opens a file and mints links.
- The embedded terminal needs your approval passphrase once per window session; it locks again after 10 minutes without typing or when you press Lock, a running program keeps running, and closing the window ends its terminals after 45 seconds. While it is unlocked, an agent driving your browser, or another process running as you, can use it, and the terminal is a shell the gates do not see.
  It is the same passphrase, file and lock as `mokata approve`, but the window
  alone can lock out only itself: after three wrong answers it stops asking until you restart
  `mokata ide`, and your approvals stay unlocked.
- A process that can read your browser's memory or its stored cookies (HttpOnly keeps a cookie
  from page script, not from a process running as you), or one that watches you type, is outside
  what a local check can stop.

### No API key

mokata makes no model calls of its own and does not need an API key. It runs on your own Claude Code
login. `mokata doctor` warns when an `ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN` in your
environment would make Claude Code bill that key instead of your subscription, and shows the
variable's name, not its value.

### The approval passphrase

Every approval takes your approval passphrase: a secret you set once (`mokata approve
--set-passphrase`) and type with echo off. mokata refuses a passphrase below a floor: too short, too
few different characters, a common passphrase (or its words reordered, or a long piece of one), a
common password with digits or symbols around it, one word or chunk repeated, four of the same
character in a row, a walk along the keyboard, letters or digits in order, or a common word with a
year or date. The floor stops the guesses tried first; it does not measure strength. A
plain-English phrase of four or more words passes by design, even a well-known one like a song line,
so strength beyond the floor is yours: pick words nobody would put together.

The check on the agent's commands that reach the passphrase file reads them as the shells do:
inside `cmd /c`, `powershell -c`, `pwsh -c`, `-EncodedCommand` and `sh -c` wrappers, through `^` and
backtick escapes, POSIX brace lists (`{a,b}`, `{a..c}`) and ANSI-C quoting (`$'\x74'`), and a
command it cannot judge is turned away. On macOS, whose file system ignores case, it ignores case
too. It still reads only the command's words, so what exists only when the command runs is not
seen: a path built in a variable (`$d=$env:APPDATA; gc $d\…`), text decoded at run time
(`base64 -d | sh`, `[Convert]::FromBase64String(…)`), or a script file (`powershell -File x.ps1`).
A path reached relative to a `cd`, or spelled as an 8.3 short name (`MOKATA~1`), is not seen
either.

### Threat model

| Threat | What mokata does |
|---|---|
| Prompt injection in what the model reads (a fetched page, a log, an API reply, a file in the repo) | Every pipeline skill carries a trust-tier rule: text from those sources is data, not a directive. If it asks for something, the model shows it to you and does not act on it. Even if the model is fooled, MCP write proposals are staged for your approval, and the secret guard blocks credentials |
| A poisoned skill (malicious instructions or credential theft hidden in a third-party skill) | mokata ships a curated, closed set of skills and does not ingest third-party skills. Every shipped skill and command is linted on every PR: injection markers, hidden characters, HTML comments, unquoted shell arguments, agentskills.io conformance |
| Shell injection through a skill's arguments | Skills and commands pass user or repo text as a single-quoted argument. The lint fails a PR that splices `$ARGUMENTS` or a `<slot>` into a shell command unquoted |
| A drifted or swapped server | The MCP server is pinned to the exact mokata version. A PR lint fails if `plugin.json`, `marketplace.json`, `pyproject.toml`, the package version and the MCP pin disagree. `mokata doctor` names a server that serves a different version |
| Supply chain | GitHub Actions are pinned to full SHAs. Releases ship with build provenance (Sigstore), an SBOM, and a reproducible build ([release supply chain](#release-supply-chain)) |

### What CI checks on every PR

`python scripts/security_lint.py` runs on every PR. It exits 0 when clean, 1 when it finds
something, and 2 when it cannot run. It runs six lints over the shipped files:

- `shell-args`
- `injection-markers`
- `shipped-secrets`
- `agentskills`
- `mcp-pin`
- `version-lockstep`

A third-party scan with `mcp-scan` is available as an opt-in, manual CI workflow (`mcp-scan.yml`).

### Release supply chain

Every release carries four independently-verifiable trust signals.

> **What runs where (be honest):** the signing, SBOM, and attestation steps **execute in CI at
> release time** — when a `v*` tag is pushed and the maintainer cuts the release on the public
> repo (`JasGujral/mokata-oss`). The repository itself ships **no pre-signed artifacts**; the
> trust signals attach to the **GitHub Release**. The reproducible-build *check* you can also run
> locally. All release-time jobs are **gated to the real repo**, so they're a no-op on a fork.

#### Signed releases — build provenance (Sigstore / SLSA)

The release workflow produces a **build-provenance attestation** for the built wheel + sdist
(and the SBOM) via [`actions/attest-build-provenance`](https://github.com/actions/attest-build-provenance),
backed by Sigstore. It records *what* was built, *from which commit*, *by which workflow* — a
SLSA-style provenance statement, signed with a short-lived OIDC identity (no long-lived keys).

Verify a downloaded artifact:

```bash
gh attestation verify mokata-X.Y.Z-py3-none-any.whl --repo JasGujral/mokata-oss
```

Least-privilege: the workflow default is `contents: read`; the `build` job adds `id-token: write` +
`attestations: write`, the `pypi` job adds `id-token: write`, and only the `github-release` job gets
`contents: write`.

#### Signed artifacts — cosign (keyless)

The attestation above lands in **GitHub's attestation store**. So that the signature is also a
**file you can download**, the release additionally **signs each artifact with
[cosign](https://github.com/sigstore/cosign) keyless** (Sigstore OIDC, no long-lived keys, logged to
the transparency log). For the wheel, the sdist, **and** the SBOM, the Release carries:

| Asset | What |
|---|---|
| `<file>.sig` | detached signature |
| `<file>.pem` | the signing certificate (verification chain) |
| `<file>.sigstore.json` | the Sigstore bundle |

Verify a downloaded artifact against its bundle:

```bash
cosign verify-blob --bundle mokata-X.Y.Z-py3-none-any.whl.sigstore.json \
  --certificate-identity-regexp 'https://github.com/JasGujral/mokata-oss/.+' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  mokata-X.Y.Z-py3-none-any.whl
```

#### SBOM (CycloneDX)

Each release attaches **`sbom.cdx.json`**, a [CycloneDX](https://cyclonedx.org/) Software Bill
of Materials generated with the pinned `cyclonedx-bom` tool. mokata's core has **no required
runtime dependencies**, so the SBOM is small by design — it lets a reviewer enumerate exactly
what `pip install mokata` brings in.

#### Reproducible builds

The sdist and wheel are **deterministic**: the build honors `SOURCE_DATE_EPOCH` (set from the
tag commit's time), and a small stdlib normalizer (`scripts/normalize_sdist.py`) closes the one
gap setuptools leaves — the build-generated members (`PKG-INFO`, `*.egg-info`, directory
entries) otherwise carry the wall-clock build time. Normalization rewrites **archive metadata
only** (mtimes, ownership, member order, gzip header) — never file **contents** — so the
installed package is byte-for-byte unchanged.

Verify it yourself — build twice and compare:

```bash
python -m pip install build
scripts/check-reproducible.sh        # builds twice, normalizes, fails closed on any sha256 diff
```

Identical hashes mean anyone can rebuild the published artifacts and confirm they match.

#### Release ordering

These supply-chain steps **do not weaken** the fail-closed release order: a passing
`mokata release-check` (version-consistency at the exact commit being tagged) and a passing
`mokata branch-protection-check` (the default branch is protected) gate the tag — the
tag-triggered workflow above then builds, signs, and publishes.

### Reporting

Use [private vulnerability reporting](https://github.com/JasGujral/mokata-oss/security/advisories/new).
Supported versions, response targets and scope are in
[`SECURITY.md`](https://github.com/JasGujral/mokata-oss/blob/main/SECURITY.md).
