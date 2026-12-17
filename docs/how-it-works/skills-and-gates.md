# The skills layer & gate map

mokata's capabilities are **skills**. This page explains what a skill is under the hood, how its
Contract maps to a gate (a backed one, or an advisory protocol boundary where the page says so), how the
**gate-guard hook** enforces the run-state gates on your *native* edits in Claude Code, and how the one activation surface keeps every channel in agreement.
For the operational catalog, see [Skills reference](../reference/skills.md); for the phased flow,
see [Pipeline & gates](../concepts/pipeline.md).

## Two surfaces, one source

Claude Code exposes two ways to invoke a capability: a **slash command** (`/<name>`) and an
**Agent Skill** (a `SKILL.md` file Claude auto-engages from its `description`). mokata renders both
from the **same** `templates/commands/<name>.md` source — the skill's trigger text is the
template's own `description`, and its body is the template's protocol verbatim, behind a fixed
banner. Nothing is hand-copied; a drift-guard test re-renders and
compares.

Run `mokata skills` for the live list, `mokata skills <name>` to reveal a skill's full prompt and
gate, and `mokata run <name>` to run one standalone (each keeps only its own gate).

## The two groups — 25 skills

- **14 pipeline/capability skills** — the curated set Claude may engage on its own: the pipeline
  gates (`brainstorm`, `spec`, `test`, `develop`, `review`, `refine`, `debug`, `ship`; the
  `/bug` and `/optimize` commands are entries into `debug` and `performance`) plus the knowledge/governance/portability capabilities (`onboard`, `govern`, `session`,
  `playbook`), the docs↔code capability (`docsync`), and harness repair (`mcp-repair`).
- **11 domain skills** — API, security, performance, frontend-a11y, browser-testing, CI/CD, git,
  deprecation, docs/ADR, frontend-react, backend-nestjs — see [the domain-skills layer](domain-skills.md).

That's **25 skills in total**. The counts are read from the registry, not hand-kept — `mokata
skills` is the single source, and [docsync](docsync.md) fails the build if any doc claims a number
the registry doesn't report.

## What a mokata skill carries

A prompt tells the model what to do. A mokata skill also **binds** it:

### 1. A Contract mapped to a real gate

Each skill declares a **Contract** — what it CAN do, what it MUST NOT do, and what it DEPENDS ON.
Each hard boundary in a Contract is mapped to a gate in the engine. Some gates are backed by code
and some are advisory protocol boundaries (see below):

| Skill | Its gate | The real check behind it |
|---|---|---|
| `brainstorm` | `approach-approval` | the skill's protocol: no spec until one approach is explicitly approved |
| `spec` | `completeness` | every acceptance criterion maps to a test, or `emit` is refused. A second emit on a run that already has a spec **replaces** it as a new version — the old one is archived and superseded rather than edited in place, and the approval preview shows the diff first |
| `test` | `red-before-green` | a failing test must exist first |
| `develop` | `no-code-without-failing-test` + `spec-persisted` + `spec-scope` | a saved spec + a RED test precede implementation, and the write stays inside the scope the spec authorized |
| `review` | `spec-then-quality` | two passes — against the spec, then quality |
| `ship` | `finish-is-human-landed` | green tests + met ACs + a passed review, then a land you choose (the skill's protocol) |
| `govern` / memory / config edits | WriteGate | secret-scan → approval → audit ledger (see the trust page for which writes ask) |

If a skill's prose promised a boundary the engine didn't back, that would be a bug the skill-lint
catches — Contracts are grounded in a boundary→gate map, so a Contract cites enforcement only
for a backed gate. Only a *backed* gate may be cited as enforcement, and there are **17 backed
gates** — every one of them a row in the `skill_contracts.GATES` map carrying `backed=True`:

<!-- mokata:gates backed -->
`write-gate` · `secret-guard` · `spec-persisted` · `completeness` ·
`no-code-without-failing-test` · `deviation` · `hard-rule` · `approach-approval` · `self-protect` ·
`git-control` · `small-route` ·
`dep-cooldown` · `route-guarded` · `bundle-budget` · `react-lint` · `bundle-secret-scan` ·
`dep-vulnerability`
<!-- /mokata:gates -->

The last six are the **frontend/backend domain gates** (0.0.25). `mokata gate check <gate>` runs
one on a repo; the exit code is the verdict — `0` pass, `1` fail, `3` not configured. *Not
configured* (no budget declared, the tool not installed, no build output) is its own state and is
never reported as a pass. `dep-cooldown` and `route-guarded` are mokata's own checks; the other
four run the real tool (size-limit or `lhci assert`, eslint with eslint-plugin-react-hooks,
gitleaks, `npm audit --audit-level=high`) and pass its exit code through. `route-guarded` proves a
guard is *attached* to every NestJS route — whether that guard's policy is right is still a human
review. `render-regression` is **advisory**: no tool exits non-zero on a render regression, so no
Contract may cite it.

`self-protect` is the structurally unusual one — not because it sits outside that map, but because
of *what it keys on*. Every other entry asks where a run has got to; `self-protect` asks only about
the **target path**. So it runs ahead of every run-state gate and applies with no run registered at
all.

**`ship-readiness` is absent from that list on purpose — it used to be on it.** 0.0.17 demoted it
to advisory, and it now carries its own verdict in the registry: *"an agent-facing protocol
boundary, not a code gate"*. Nothing in the package executes it. The boundary it describes is
unchanged and still binds the `ship` skill, and promotion back would take a surface that actually
runs it. Until then it sits with the rest (`red-before-green`, `spec-then-quality`,
`measure-first`, `finish-is-human-landed`, …) as an **advisory protocol boundary**: a skill's
headline copy, not a claim that code stops you.

### 2. One activation surface (the `⛭` line)

Every skill renders a single-sourced activation line — for example, on `develop`:

> **⛭ mokata develop active** — gate: no implementation lands without a failing test that pins
> the change.

That line is constructed in exactly one place (`progress.active_skill_line`) and reused by the
statusline badge, the in-chat banner, and `mokata progress` — so all three always agree on which
skill is active and which gate it holds. You never have to guess whether mokata "stepped in": the
banner says so, and the boundary it will hold is stated up front.

### 3. Anti-rationalization + a verification gate

Each skill carries an **anti-rationalization** table (excuse → reality — e.g. develop's "I'll just
clean this up while I'm here") and a **verification** checkbox the skill must satisfy before it
claims done. This is the discipline that stops a skill from talking itself past its own gate: the
gate is the hard stop, the verification is the evidence, and the anti-rationalization is the
pre-empt.

## The gate-guard — the gates enforced on *native* edits

A Contract binds the skill. It cannot bind the **native `Write`/`Edit`** Claude Code reaches for
when no skill is active — and a gate that only fires inside mokata's own tools is a seatbelt with an
unlocked door. So mokata ships a **`PreToolUse` hook** that runs on the harness's own file-mutation
tools, decides from state on disk, and **blocks with exit code 2** while it is wired in Claude Code. There are two, and they are
different in kind:

| Hook | Runs on | Kind |
|---|---|---|
| `mokata-hook secret-guard` | `Write` · `Edit` · `MultiEdit` · **`Bash`** | **security** — not covered by `gate override` |
| `mokata-hook gate-guard` | `Write` · `Edit` · `MultiEdit` · `NotebookEdit` · **`Bash`** (see `hooks/hooks.json` for the full matcher) | **methodology** — overridable with `mokata gate override` (passphrase, ledgered) |

The gate-guard enforces the run-state gates (`gate_hook.GATES`) — the same ids the in-tool
gates use, at a new enforcement point (a net *under* them, never a second opinion):

<!-- mokata:claim:RUN-GATES:start -->The four run-state gates (`approach-approval`, `no-code-without-failing-test`, `spec-persisted` and `spec-scope`) block the agent's own code edits in Claude Code, while a run is active and the hooks are wired, and enforce nothing in any other harness. What Claude Code hooks enforce, and when: [mokata.ai/security](https://mokata.ai/security/#what-claude-code-hooks-enforce-and-when).<!-- mokata:claim:RUN-GATES:end -->


| Gate | Blocks a native write to an implementation file when… |
|---|---|
| `approach-approval` | a brainstorm is in progress and **no approach is approved yet** |
| `spec-persisted` | an approach is approved for this run but **no spec is emitted** |
| `no-code-without-failing-test` | the spec is emitted but **no failing test is on record** |
| `spec-scope` | the write is **outside the spec's authorized surface**, spells an item the spec explicitly **deferred**, or a **spec amend is in progress** |

A violation is one stderr line and exit 2 — it names the file, says what to do, and offers the
override:

```text
BLOCKED [no-code-without-failing-test] no failing test is on record for this run — auth.py is
implementation. Write the failing test first and watch it fail (/test), or override:
mokata gate override no-code-without-failing-test --reason "<why>"
```

### What `spec-scope` checks

When the model emits the spec, it records the **scope you approved**: the paths the change is
*authorized* to touch, and the items you explicitly agreed **not** to build — the **deferred** ones,
each carrying the literal **marker** it would spell in code (a token like `batch_update`). You never
hand-author that JSON; you agree to it in the spec.

The marker is why scope is checkable at all. A deferred feature usually lands *inside a perfectly
authorized file* — the batch endpoint goes in the same module as the single-item ones — so the path
alone can't see it. The content can: the hook matches the marker as a literal substring of the text
about to be written, and blocks. **A user's instruction to build something the spec deferred is
authorization to ASK, not to build.** Your three levers when it fires:

- `mokata spec amend` — re-gate the scope (the new criteria re-earn completeness and owe their own
  failing tests). An amend in progress blocks development writes until it lands.
- `mokata spec amend --abort` — abandon it; the run returns to its existing spec and writes unblock.
- `mokata gate override spec-scope --reason "<why>"` — take responsibility, on the ledger.

Every undeclared case fails **open**: a spec with no scope section, an unreadable one, or one that
draws no map is never a block.

### What it will *not* do (the honest limits)

- **Test files are always writable.** RED is the *permission* to implement, not the prohibition —
  a gate that blocked the failing test would block the fix.
- **Gates fire only inside an active mokata run** (an approach approved and/or a spec emitted).
  Hand-editing a repo outside a run is not policed: guardrails on the pipeline, not house arrest.
- **Another session's run does not police you.** A window that never started a pipeline is not
  gated by a run another session's registration owns; it is told so once. Runs started from the
  terminal (owned by no session) and `MOKATA_SESSION_ID` pins still apply.
- **Ambiguity fails OPEN.** If two runs have state in one repo and none is pinned (two Claude Code
  windows on one tree), mokata will not guess which run your edits belong to — every run-state gate
  turns **off** for that window, and says so once. Pin one with `MOKATA_SESSION_ID`, or give the
  window its own tree with `mokata worktree create` (see `mokata windows`).
- **Shell writes, and their limit:** the gate-guard also reads `Bash`, and a file a shell command writes that mokata can see (redirections, `sed -i`, `tee`, `cp`/`mv`, inline `python -c` writes, bare file names included) is judged the way a `Write` to that file is. During a run, a command whose writes mokata cannot read (`$VAR` or `$(…)` destinations, `eval`, `xargs`/`find -exec` running a writer, a heredoc into a shell, inline `node -e`-style code that writes) is refused with the reason; reads are not refused. What it does not police is a program it runs (`python -m unittest`, `make`): no command line says what those write.
- **Only Claude Code wires it.** It is the one harness that declares the `hooks` capability; on
  Cursor, Gemini, Windsurf, Codex, Aider and Cowork the gate-guard is not wired. `mokata setup claude` wires both hooks by default
  (`--no-hooks` opts out cleanly).

### Overriding a run-state gate

These are *methodology* gates, so they are overridable — under one discipline:

```bash
mokata gate status                                    # a read: what is enforced / overridden here
mokata gate override spec-scope --reason "hotfix"     # ONE gate, THIS session — needs your passphrase + ledgered
mokata gate clear                                     # drop this session's overrides
```

`--reason` is required, the override needs your approval passphrase, is scoped to the session (a
new session re-enables enforcement), and is appended to the audit ledger. For who can run
`gate override` and `approve`, see [what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt). The secret-guard is not on the override list.

## Standalone and composable

Skills don't require the full pipeline. Each runs on its own and applies **only its own gate**:

```bash
mokata skills                 # the live catalog
mokata skills review          # reveal review's full prompt + gate
mokata run review             # run one skill standalone
mokata chain spec test        # a manual chain — each step keeps its gate
mokata enter completeness_gate  # run just one pipeline phase's gate
```

Because the gate travels with the skill, running `develop` alone still stops short of implementing
without a failing test. The one door a Contract can't close — reaching for the harness's native
`Write`/`Edit` with no skill active — is covered in Claude Code by the
[gate-guard hook](#the-gate-guard-the-gates-enforced-on-native-edits) above, which applies the
run-state gates at the harness boundary.

## How skills auto-engage

Skills are **model-invocable**: Claude Code can activate one from its `description` when the moment
fits (weighing options → `brainstorm`; a contract change → the `api` domain skill), announcing
itself with the `⛭` banner. Auto-engagement only *starts* the capability — the skill's gate still applies,
and it won't hijack a direct command or mid-implementation work. Where a skill and a same-named
command collide, the **skill takes precedence**, which is why every body carries the full protocol
inline rather than telling Claude to "go run the command."

## See also

- [The domain-skills layer](domain-skills.md) — how technology knowledge attaches to phases + gates.
- [Skills reference](../reference/skills.md) — the operational catalog + gate kinds.
- [Pipeline & gates](../concepts/pipeline.md) — the phased flow the gates live in.
- [Governance & audit](../concepts/governance.md) — the WriteGate and what it governs.
