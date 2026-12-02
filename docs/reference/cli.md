# Reference: CLI

> The CLI is the engine's mechanics — best for scripting, CI, and inspection. It runs the
> deterministic engine with **no LLM attached**: `pip install mokata` gives you the `mokata`
> command **in your terminal only**. It does **not** put mokata inside Claude Code — to drive
> the workflow with Claude as the brain, install the
> [Claude Code plugin](../how-to/use-the-plugin.md) or run
> [`mokata setup claude`](../how-to/use-without-plugin.md). (`mokata setup` itself is
> documented below.) Why two ways:
> [How mokata uses an LLM: harness vs CLI](../concepts/execution-model.md).

> **Slash-command form ↔ install route.** Where this page cross-references a `/mokata:<name>`
> slash command, that is the **plugin** render; via the pip-first `mokata setup claude` path (the
> supported route today) the same command is **bare** — `/<name>` (drop the `mokata:` prefix).

Invoke as `mokata <command>` (console script) or `python -m mokata <command>`.
`mokata --version` prints the version. Most commands accept a shared **`--path PATH`**
(repo root to operate on; default the current directory). Commands that need an
initialized repo load the `Surface` and exit non-zero with a clear error if `.mokata/`
is missing.

## Spine (Part A)

### `mokata init`
Scaffold a valid config: detect installed tools, pick a profile, write
`.mokata/manifest.json` + `.mokata/constitution.md`. It shows a preview and asks before it
writes (or takes `--yes`).

**Magical first run (Stage 56):** run interactively on a fresh repo (or `mokata init --wizard`)
and `init` becomes a guided **Q&A wizard** — it **asks** the profile, **detects** your
integrations (graph backend, memory backend, Postgres / vector), **asks which to
wire**, then wires them (orchestrating `init` + `config` + `setup`). mokata asks before it
installs an extra: an absent third-party tool is recommended, not installed. It finishes with a 30-second
"here's what I just did" recap + the next step.

🔴 **`--yes` also wires the harness (changed in 0.0.19) — a behaviour change for scripted
callers.** A non-interactive `init` now runs `setup claude` at **project** scope as part of the
init: `--yes` is consent to the whole init plan and wiring the run-state gate is part of it. It
writes `.claude/commands/`, `.claude/skills/`, `.claude/settings.json` (briefing hook,
`secret-guard`, `gate-guard`, the MCP permission grant, the status line) and `.mcp.json`, and it
**spawns a short-lived `mokata-mcp` subprocess** to verify the server answers and serves the
same version as the CLI. Existing JSON is merged, not overwritten; reverse with
`mokata unsetup claude --scope project`. A wiring failure never fails an init that already
succeeded. **If you time, sandbox or diff a scripted `mokata init`, expect those files and that
subprocess.**

Every init that does **not** wire prints one line saying whether the run-state gate is
enforcing here — in three states: enforcing, **not wired**, or **could not be verified** (which
is not a verdict either way; treat it as not enforcing until you have checked with
`mokata doctor --wiring`).

| Flag | Meaning |
|---|---|
| `--profile {minimal,standard,full,custom}` | starting profile (default: `standard`) |
| `--mode {seatbelt,memory,full}` | graduated adoption on-ramp (mutually exclusive with `--profile`) |
| `--yes` | non-interactive; skip the write prompt (no wizard) |
| `--force` | overwrite an existing manifest |
| `--preview` | print the plan and exit **without writing** (dry-run) |
| `--wizard` | force the guided interactive first-run wizard |
| `--setup-harness` | in the wizard, also wire mokata into the harness (commands + MCP + hooks) |

**Graduated adoption (`--mode`):** three named on-ramps, each landing a visible win in under
five minutes and finishing with a printed quickstart naming the ONE command that proves it.

| Mode | Wires | Quickstart proves it with |
|---|---|---|
| `seatbelt` | the `standard` profile — the engine, the governance gates, and the built-in AST code graph the blast-radius gate needs to answer structurally | `/brainstorm` |
| `memory` | the `standard` profile, plus the offer of the local embeddings model | `/onboard` then `mokata memory` |
| `full` | the `full` profile, plus the embeddings and code-graph offers | `mokata query blast_radius <symbol>` |

A mode is an **alias for a profile plus an onboarding flavour** — the manifest it writes is
identical to the same init via `--profile`, and nothing named "mode" is persisted. `seatbelt`
never offers the embeddings model; `memory` and `full` offer it through the same
interactive-only offer as setup (a `--yes` or non-TTY init never asks and never installs).

`--preview` is the side-effect-free dry-run the `/mokata:init` plugin command runs before
asking you to confirm the real write, and it covers **the whole write**. Alone it renders the
`.mokata/` plan and states that harness wiring is not part of that run; with `--yes` it also
renders the harness plan — the commands, the Agent Skills, `.mcp.json` and
`.claude/settings.json` — through the same renderer the wiring itself uses. A harness half that
cannot be planned says so and names the reason rather than being omitted.

### `mokata tour`
A 60-second demo of mokata on a tiny sample — a structural **graph query**, a
**memory recall** (in an in-memory store), and a **gate catch** (a real secret scan that refuses
the sample secret). It writes **nothing** to your repo. `--ascii` for ASCII-only glyphs.
Also available as the `tour` MCP tool and the `/mokata:tour` slash command.

### `mokata reconfigure`
The re-runnable reconfigure wizard (Stage 56b): the **same guided Q&A** as first-run setup, run
any time on an **already-initialized** repo to **change what's wired** — add/remove an
integration, switch a backend, change profile, or pick up a newly-installed tool. Composes
`init` / `config` / `setup` / `unsetup` (nothing rebuilt). It **re-detects** your tools, shows a
**current→proposed diff**, then asks once before it applies the change.

- **Idempotent** — re-running with no changes is a **no-op** (nothing written).
- **Asks first** — decline and nothing changes.
- **Reversible** — `--remove` cleanly unwinds an integration with **no residue** (gone from the
  capability chain *and* the tools table; ties to `unsetup`/`reset`).
- **Does not install tools** — an absent `--add` tool is **recommended** (e.g.
  `pip install 'mokata[postgres]'`), not installed.

| Flag | Meaning |
|---|---|
| `--profile {minimal,standard,full,custom}` | switch the profile (default: keep current) |
| `--add TOOL` | wire a **detected** integration (repeatable; absent → recommended) |
| `--remove TOOL` | cleanly unwire an integration (repeatable; no residue) |
| `--set KEY=VALUE` | switch a backend setting in the manifest (repeatable) |
| `--wire-harness` / `--unwire-harness` | add/remove the harness wiring (commands + MCP + hooks) |
| `--scope {project,user}` | harness scope for the harness flags |
| `--yes` | non-interactive; apply the explicit changes without prompting |

Inside Claude Code this is the **`/mokata:reconfigure`** slash command and the `reconfigure`
MCP tool — which returns the diff plus a `proposal_id` and writes nothing until you approve it with
[`mokata approve <id>`](#mokata-approve-proposal-id-yes-actor-who).

### `mokata setup <harness>`
One command to use mokata in a harness **without the plugin**: runs `init` (if needed),
materializes the `/mokata:` command set into the harness's NATIVE surface, registers the
`mokata-mcp` server where the agent's MCP schema matches, and wires the hooks where supported — the
SessionStart briefing plus **both** PreToolUse blocks, the `secret-guard` and the
[`gate-guard`](#mokata-gate-statusoverrideclear) (`--no-hooks` opts out). Only the `claude` harness
declares the `hooks` capability. It asks before it writes (or takes `--yes`); JSON files are
merged, not overwritten; it is idempotent and reversible (`unsetup` prints what it leaves behind). Setup is
**capability-aware**: it wires only what a harness actually supports and says so for the rest.

Supported harnesses (Stage 52 + Stage 63): `claude`, `codex`, `cursor`, `copilot`,
`windsurf`, `gemini`, `aider`. Each maps to its native command surface — e.g. Cursor
`.cursor/commands/*.md`, Copilot `.github/prompts/*.prompt.md`, Windsurf
`.windsurf/workflows/*.md`, Gemini `.gemini/commands/*.toml`, Aider reference prompts
(Aider has no native slash-command files). MCP is auto-registered for `claude`, `cursor`, and
`gemini` (`mcpServers` schema); a documented manual step for `codex`/`copilot`/`windsurf`.
See [Use mokata with other AI agents](../how-to/use-with-other-agents.md). Inside Claude Code,
the **`/mokata:setup`** guided wizard (Stage 56) drives the same detect → ask → wire flow.

| Flag | Meaning |
|---|---|
| `--scope {project,user}` | install into this repo (default) or `~/.claude` (every project) |
| `--profile {minimal,standard,full,custom}` | profile to init with if not already set up |
| `--no-hooks` | wire only commands + MCP; skip the hooks |
| `--skills-only` | rewrite ONLY the vendored commands + Agent Skills from this mokata (and remove the ones it no longer ships) — no init, MCP, hooks or `settings.json`. `mokata update` offers it when they differ |
| `--yes` | non-interactive; skip the confirmation prompt |
| `--force` | re-init even if a manifest already exists |

### `mokata unsetup <harness>`
Reverse `mokata setup`: remove the copied commands, the `mokata` MCP entry, and the mokata
hook entries (other entries are preserved). Leaves `.mokata/` config intact. Flags:
`--scope {project,user}`, `--yes`.

### `mokata bootstrap`
Print the SessionStart briefing (which stack you're in, live capabilities, the
run-state gates), capped at a 2,000-token budget. `--show-tokens` prints the token estimate + budget
check to stderr; exit is non-zero if over budget.

### `mokata validate`
Parse + validate the committed manifest; prints a one-line summary. Exit non-zero on an
invalid manifest.

### `mokata release-check [version] [--root <checkout>]`
Release plumbing (pure/offline). Assert every version field — `pyproject.toml`,
`.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` (metadata + `plugins[0]`),
`src/mokata/__init__.py` `__version__`, and the published `mokata-check@vX.Y.Z` action pins —
equals the intended tag (default: this package's version; `--root` checks another checkout
before you tag it).
Exits non-zero **naming each offender** — the release preflight that refuses to tag a commit
whose versions lag the tag (the 0.0.4 lesson).

**It tells you which mokata answered, and refuses if it is the wrong one.** The first line names
the package that produced the result, where it was imported from, and how many fields that code
knows to guard:

```
answered by mokata 0.0.18 from /path/to/checkout/src/mokata — 7 guarded fields; checking /path/to/checkout
```

Run bare from a checkout with an older mokata installed, the command used to import the INSTALLED
package, read this checkout's files, and print PASS against **its own, smaller** field set — a
green computed by code that predates the fields it was not checking. So when the answering package
lives outside `--root` it now **refuses** (exit `3`) and prints the remedy, and a package with no
importable location refuses too (exit `4`). Exit `1` still means, and only means, that the version
fields disagree.

```bash
PYTHONPATH=/path/to/checkout/src python3 -m mokata release-check 0.0.18 --root /path/to/checkout
```

### `mokata release-notes-check [version] [--root <checkout>]`
Release plumbing (pure/offline). The disclosure half of `release-check`: assert that
`RELEASE_NOTES.md` announces the intended tag, that [`docs/releases.md`](../releases.md) is
well-formed with the tag as its newest entry (see below), **and** carries every fact `CHANGELOG.md`
records under `### Known limitations` for that version — the measurements, the code
identifiers and the versions it names. The wording is deliberately **not** matched, so the
notes can be written in their own voice; what may not happen is a number quietly going
missing. Run it before you tag:

```bash
mokata release-notes-check 0.0.16
```

**Since 0.0.19 it grades a second axis: does every published schedule still *resolve*?** A
disclosure that says *"scheduled for 0.0.19"* can go on being printed long after 0.0.19 stopped
containing it — presence is not truth — so each scheduling claim in the shipped surfaces is
looked up against the planning corpus and reported as resolving, unresolved, **spent** (the
release it names is at or before the one being cut), or **accounted** (it slipped and the slip
was published, or a ruling holds it where it is).

**Since 0.0.30 it grades a third axis: the Releases page** (`docs/releases.md`). The newest entry
must be the tag being cut. Every entry must keep the fixed shape: a bold headline of ten words or
fewer, a one- or two-sentence purpose, then the labels **New** (at most five items), **Fixed**
(each item starts with a bold class: Crash, Hang, Data loss, Wrong result, Security or Blocked) and
**Before you upgrade**, in that order with an empty section left out, and a last line `[Full changelog
and N known limitations](…)`. An entry is at most 15 lines and each item is one line of at most 160
characters; blank lines are free but required between blocks, so the entry renders as a list. `N` is **derived** from the `### Known limitations` of that version in `CHANGELOG.md`,
never typed, and the link must point at that CHANGELOG entry. Section signs, `doc 84`, `stage 7`, row
ids such as `REL-3`, lane codes such as `H6`, internal paths and raw HTML are named as failures
(text inside backticks is exempt). A missing page, a missing entry or a missing CHANGELOG section is
a named failure, never a pass, and a page failure exits `1`. The GitHub release body is the newest
entry, extracted by the same parser.

**Three exit codes, and `2` is the one to read carefully:**

| Exit | Meaning |
|:--:|---|
| `0` | the notes are right **and** every schedule resolved, was accounted for, or is spent |
| `1` | the notes are wrong (a limitation went undisclosed), the Releases page is wrong, **or** a published schedule no longer resolves — each offender is named |
| `2` | **NOT CHECKABLE HERE** — neither a pass nor a failure. A schedule could not be resolved from this artefact at all |

Exit `2` is the **normal** answer when you run this command yourself: the planning corpus it
would resolve against is maintainer-internal and does not ship, so the released package cannot
read it. It is deliberately non-zero — a caller that has not been taught what it means reads it
as a refusal, which is the safe way round — and nothing treats it as green. The resolving verdict
is made by the release gate that runs where the planning corpus exists.

### `mokata branch-protection-check [--repo <owner/repo>] [--branch <name>]`
Release plumbing (**fail-closed**). Verify the public mirror's default branch is protected —
no force-push, no deletion, required status checks — by reading protection via the `gh` CLI
(which supplies its own auth: your login locally, `GH_TOKEN` in CI). The release preflight runs
this so no release proceeds onto an unprotected `main`.
Defaults: `--repo JasGujral/mokata-oss --branch main`. No token is hard-coded or accepted.

**"I could not read it" and "it is not protected" are different answers, and there is an exit
code for each.** Exit `0` is protected. Exit `1` means, and only means, that a read **succeeded**
and showed protection absent or too weak — the one state that prints the apply-protection remedy,
because it is the one state where applying it destroys nothing. Exit `2` means the protection
detail could not be **obtained** at all (`gh` missing or unauthed, a `5xx`, an unparseable body)
**and** could not be corroborated — a read failure, so its remedy is retry, never a write. Exit
`3` is a **degraded pass**: the detail was unreadable live, but it was corroborated by reads that
succeeded (`repos/<repo>/branches/<branch>` says `protected: true` and `repos/<repo>/rulesets`
parses with every ruleset actively enforced) **and** by the last protection document this machine
read in full, which must be at most 24 hours old and itself safe. It is deliberately
**non-zero** — a caller that has not been taught what `3` means reads it as a refusal, which is the
safe way round — and it prints a dated notice naming the read time of that document and the four
assurances it did **not** obtain live. A failed corroborating read does not buy a pass; it refuses.

**The last-read cache.** Every successful full read of the protection document is written, with
its read time, under `$XDG_CACHE_HOME/mokata/branch-protection/` (default
`~/.cache/mokata/branch-protection/`); a read that answers *no protection at all* clears it, and a
read that fails never writes it. When the detail is unreadable and the live reads corroborate, the
cache decides, and the four ways it cannot corroborate are four refusals with four exit codes:
`4` nothing has been read in full on this machine (**miss**), `5` the last document read was **not**
safe (**disagrees**), `6` it is older than 24 hours (**too old**), `7` a cache file is there but
cannot be trusted — unparseable, for another repository, or dated in the future (**unusable**).
None of them suggests applying protection: each is a read failure, and its remedy is to retry once
GitHub answers.

⚠ Before 0.0.22 exit `3` needed no cached document — the live boolean alone could pass. A caller
that proceeds on `3` keeps working; one that dispatches on the code must add `4`–`7`, all refusals.

⚠ Before 0.0.18 this command had two codes and exit `1` covered *unprotected or unverifiable*.
**A caller that special-cases exit `1` must be updated:** what `1` used to catch is now split
across `1` and `2`, and a caller that treats every non-zero alike will refuse a cut this check
passed.

### `mokata route [need]`
Resolve a capability to its tool, showing the attempted fallback chain and the reason.
With no `need`, resolves every declared capability.

### `mokata detect`
Show tool-presence for the whole catalog (present/absent) — no manifest required.

### `mokata status`
One-line stack summary: version, profile, and what each capability resolves to right now.

## Engine & pipeline (Parts D, L)

### `mokata brainstorm [--status]`
Launch the Socratic pre-spec brainstorm (the clean-room protocol + live grounding).
`--status` instead reports whether an approved approach is persisted.

### `mokata spec emit --file <spec.json> [--yes]` · `mokata spec show`
**Emit the spec.** In normal use you never hand-write the JSON:
the **model** composes the spec during `/mokata:spec` and emits it for you. `emit --file` is the
**advanced / CI escape hatch** for a scripted flow (`--file -` reads stdin).

`emit` runs the **completeness gate** first — every acceptance criterion must map to a test, or the
emit is refused and **nothing is written** — then asks before it writes (off a terminal it declines
unless you pass `--yes`). A committed emit writes **both** this run's `emitted_spec` *and* the shared
`spec_corpus` in one commit, so a spec on
record is always a spec `spec-check` can see.

This is what unblocks implementation: the `spec-persisted` run-state gate reads exactly the key this
writes. `show` prints the run's persisted spec and names its version; `show --versions`
lists every version of the run's spec with its archive key, and `show --version N` reads a superseded
spec back from its archive (a re-emit or an amend archives the prior spec — it is never overwritten).
(MCP: `spec_emit` stages a proposal: propose → `mokata approve <id>` → commit. `spec_show` takes the
same `version` / `list_versions` read selectors.)

**The spec-quality battery (0.0.23).** Before it asks, `emit` runs a battery — structural, rules,
coherence, failure-mode. A failing battery refuses with its findings (revise and emit again; after 3
failing cycles it escalates to a human), and a finding whose root cause is the approved APPROACH
regresses the run back to brainstorm. Each cycle is on the audit ledger (`spec_quality`).

**A spec with no approved approach behind it is SUPPORTED, and says so.** Emitting without a prior
brainstorm approval or refinement set is a legitimate path, not an error — so the completeness gate
reports it rather than failing or staying silent: *"STANDALONE: no approved brainstorm approach or
refinement set is on record for this spec — it stands alone. That is a SUPPORTED path, not an error
and not a failure."* It then names the road to an approved direction (`/mokata:brainstorm` or
`/mokata:refine`, approve an approach, then emit). The note is informational only and never blocks
the emit.

**Emitting twice on one run REPLACES, and the old spec is superseded — never overwritten.** A second
`emit` on a run that already has a spec is a versioned replace: the previous spec is archived as
`v<N>` and the new one lands as `v<N+1>`, with the archive kept on the record. The approval preview
says so before you approve it — it heads the diff with `REPLACES v<N> -> v<N+1>` and shows what
changes (title, criteria counts, and the per-criterion delta), in the same vocabulary an
`amend` preview uses, so a replace can never look like a first emit. If the existing spec is present
but unreadable, the preview says *that* instead of pretending to diff it. Use `spec amend` rather
than a re-emit when you are widening scope on work already under way: amend forces the phase
regression and re-earns the gates, whereas a re-emit is the spec being rewritten before that point.

**Scope (what the `spec-scope` gate reads).** A spec can carry a machine-checkable **scope**: the
**authorized surface** (where this change is allowed to land) and the **deferred items** — the things
you and the model explicitly agreed *not* to build, each with the paths they'd live in and the
literal **markers** they'd spell in code (e.g. `batch_update`, matched case-insensitively as a
substring of the content being written). Both are **authored by the model** as it emits the spec,
from what you agreed in brainstorm. The `gate-guard` hook then enforces it: a write outside the
authorized surface, or one whose **content spells a deferred marker** — even inside an otherwise
authorized file — is an **exit-2 block** naming the deferred item. Your levers when it fires:
`mokata spec amend` (re-approve the wider scope — see below), `mokata spec amend --abort`, or
`mokata gate override spec-scope --reason "<why>"`. A spec with no scope section is **not policed**
(fail-open) — every spec written before this feature is in that case.

**The task plan and the plan hash (0.0.26).** Every spec carries its **task plan**:
`tasks: [{id, title, ac_ids, scope, files?, depends_on?, consumes?, produces?, parallel?}]`. Every
acceptance criterion must be in at least one task, every task names its criteria and the globs it
may write (`scope` — a subset of `scope.authorized` when the spec declares one), and dependencies
must exist and not cycle. A spec without a plan is refused before any gate runs. The plan is
approved **with** the criteria in the same `mokata approve` (no extra phase), and the committer
seals it with a **SHA-256 plan hash** (shown by `spec show`, and recorded on the audit ledger as
`plan_approved`). Every later stage attests that hash: implementation writes, `progress mark
develop|review|ship`, the review verdict (stamped with the plan it reviewed) and ship. If the
spec on record no longer hashes to its approved value, each of them **refuses** until a human
re-approves the plan (re-emit, or `spec amend` once work is under way). This refusal is not
overridable. A spec approved by an earlier mokata (no plan, no hash) is refused the same way: run
`mokata spec migrate <run>` to give it a one-task plan.

**Capped clarify (0.0.26).** The spec records the clarifying questions asked before it was written:
`clarifications: [{id, question, recommended, answer, category?}]`, **at most 5**, each with the
answer the model recommended. A sixth is refused. A question left unanswered must be covered by a
stated assumption, `assumptions: [{id, text, for?}]`. Both are approved and hashed with the spec. The
brainstorm's question list holds the same cap of 5.

### `mokata spec migrate <run> [--yes]`
**Bring a spec approved before 0.0.26 forward.** 0.0.26 blocks a run whose spec has no task plan
(`mokata doctor` names each one). `migrate` proposes a one-task plan: task `T1` covers every
acceptance criterion and is scoped to the spec's existing `scope.authorized` (or the whole repo if
it declared none). The criteria and scope do not change. It prints the plan, then asks for the usual
approval: a yes at the terminal, your own `--yes`, or off a TTY a proposal you approve with
`mokata approve <id>` before re-running the command. Approving seals the plan hash, and the run's
implementation writes are allowed again. It refuses a run that already has a task plan; change a
plan with `mokata spec amend`.

### `mokata spec task status | start <id> | done <id> [--run <id>]`
**Develop works task by task.** The **active task** is the one you started, or else the first open
task whose dependencies are done. An implementation write outside the active task's `scope` is
blocked by the `spec-scope` gate, and the block names the task that owns the file. `start <id>`
switches to a task (its dependencies must be done). `done <id>` closes one. Once every task is done,
writes inside any task's scope stay allowed (review fixes) and nothing outside them is. Each move
first attests the plan hash and exits **3** on a plan that is not the approved one. The cursor is
run-state (like the TDD record), so moving it needs no approval.

### `mokata spec amend --file <spec.json> --reason <why> [--item <id>] [--yes]` · `mokata spec amend --abort`
**A FORCED PHASE REGRESSION — not a text edit.** The only road back when a write is out of scope.
Calling it regresses the run `develop → SPEC` **immediately**: development writes are blocked
until the amendment lands. The amended spec (send the WHOLE spec, not a patch) must then re-earn
every gate — **completeness** (each criterion, old and new, maps to a test), the **blast-radius
lens** (re-run only when the scope *widens*), and your approval. It persists as **vN+1**
with **vN superseded (never deleted)** and the diff on the audit ledger; the run then resumes from
the last passed gate (P17), and the new criteria **owe a failing test** before implementation of
them proceeds. `--abort` abandons an amendment in progress and unblocks writes (changes no spec;
ledgered). (MCP: `spec_amend` stages a proposal you approve with `mokata approve <id>`.)

### `mokata plan [list | show [<slug>] | export [<slug>] [--to <dir>] [--force]]`
Browse the brainstorm **plan files**. On approach approval mokata saves the design write-up to
an internal `.mokata/temp_local/plans/<slug>.md` (before any spec). `list` shows the saved plans;
`show` prints one (defaults to the sole plan); `export` copies it to a project-visible
`plans/<slug>.md` you can commit (default dir `plans/`, override with `--to`). Export is
user-initiated; it leaves an existing copy untouched and says so, and `--force` overwrites it.

### `mokata enter <phase> [--to <phase>]`
Enter the pipeline at `<phase>` (one of the 7 `PIPELINE_PHASES`); `--to` extends to a
slice. Applies only the run phases' gates; upstream phases are skipped explicitly.

### `mokata preview [--start <phase>] [--to <phase>]`
Dry-run: list planned actions, gates, and file touches with **zero side effects**.

### `mokata playbook [--parallel] [--fanout] [--dense]`
Run the full story end-to-end on this repo (brainstorm → completeness gate → tests →
implement → review). Prints PASS/FAIL per checkpoint; exit non-zero on failure. `--parallel`
uses subagents (degrades to sequential without a harness); `--fanout` runs concurrently.
**`--dense`** turns on output-density compression of sub-agent handbacks (whitespace/dupe-only,
content-preserving) — frugal, OFF by default; also settable via `settings.governance.output_density`.

### `mokata progress [--lanes] [--run <id>] [--ascii]`
Run-progress tracker (done/current/pending + `[done/total]`). **`--lanes`** renders
the **parallel-aware** multi-lane view (one line per concurrent subagent lane; sequential → one
lane), derived from run-state + the execmode ledger records. Degrades cleanly with no active run.

### `mokata progress test-run <full test id>… [--ac <AC>=<id>]… [--run <id>]`
Runs the named tests through the project's configured test command
(`settings.baseline.test_command`), one at a time as `<command> <id>`, and records what **the test
runner reports** for each — the evidence the TDD gate and the `stop-evidence` loop gate read:

- a test is **RED** only when the runner exited non-zero by itself and its own report names that
  test failed (pytest, unittest, jest, vitest, `go test` and `cargo test` reports are read); a
  killed run, a test that does not exist or does not collect, or pytest's "nothing was tested"
  codes are **not-run**, never RED. A runner mokata has no report reader for is recorded by exit
  code only, and that never opens the TDD gate;
- **GREEN** when the runner exited 0 and reports the test passed;
- each `--ac AC=test` pair is added to the run's AC→test map (the test is run too).

Nothing is recorded from anyone's say-so: there is no `--passed`/`--failed`, no `--command` and no
`--runner-report`. It is a **human act** (0.0.30): it asks for your **approval passphrase**, typed
at a terminal. The agent's route is the MCP `baseline` tool with `tests=[…]`, which records the
same way when the run ends. Exit **0** means recorded. Exit **1** means nothing was recorded.

### `mokata progress fix-attempt --failure "<signature>" --failed|--passed [--run <id>]`
Records one fix attempt at a failure for the `fix-breaker` loop gate. The signature is the failing
test id or the error line. Whitespace, case and memory addresses are normalised, so the same failure
re-run still counts as the same failure.

- The third `--failed` at one signature **trips the breaker**, and the trip is written to the audit
  ledger. The command exits **3**, and the `gate-guard` hook blocks implementation writes for the
  run.
- The block clears when a **new approach is approved** through the approach-approval gate, or when
  a human runs `mokata gate override fix-breaker`.
- `--passed` clears a count that has not tripped yet.

Exit **0** means recorded. Exit **1** means nothing was recorded.

`mokata progress record-review` exits **3** (`ESCALATE`) when the run already has five failed
review rounds in a row (the `review-loop` gate). The sixth round is not recorded, and the human
decides how to continue.

### `mokata progress models [--run <id>]`
Shows the model tier each mokata role uses in this repo (the default, this repo's
`settings.models` override, and any floor). For the run, it also shows the tier each role's
subagent was spawned with and what those subagents actually used (models, input and output tokens,
read from their own transcripts).

Tiers are Claude Code aliases (`haiku`, `sonnet`, `opus`). Set one with
`mokata config set settings.models.<role> <tier>`; a tier below a role's floor is refused
(`reviewer` ≥ sonnet, `final-reviewer` = opus).

### `mokata sessions`
List past + active runs — for each: the run id, `[done/total]` phases, the last passed gate,
and the resume point (or `complete ✓`), with the active run flagged. Bounded
(one row per recorded run), friendly empty state when there are none.

### `mokata windows`
List the **live Claude Code windows** on this repo — each open window is its own MCP process,
otherwise invisible to the others. For each: the short session id, when it started, `live`/`stale`
(a `stale` window's process has exited), and its current pipeline phase. The calling
window self-registers and dead-pid windows are pruned lazily; the registry is transient state under
`.mokata/temp_local/`. Distinct from `mokata sessions`, which lists
pipeline *runs* (and from `mokata session`, which manages shareable session *bundles*).

Each window row also shows its **worktree** (`main` for the primary checkout, or the worktree's
relative path) and its **scope** (what that session is working on, if recorded). When another
mokata window is live on the same repo, `windows` also surfaces a one-time **worktree
offer** — a suggestion to isolate your working tree; it never creates anything.

The **session-worktree policy** is `settings.sessions.worktree`, `always` or `off`, and the
default is **`always`**: a session's first write to the repo is refused until the session is in its
own linked worktree (outside a git repo the policy is off). Turn it off with
`mokata config set settings.sessions.worktree off --yes`.

### `mokata worktree create [<topic>] [--yes]`
Create a **git worktree** to isolate this session's working tree, so two Claude Code windows on one
repo stop colliding on the files themselves. mokata asks what this session is working on (the
*scope*), recommends a topic-aware branch/dir name (derived from the topic and the other live
sessions' phases/scopes), and asks before it runs `git worktree add` (a non-interactive session
declines unless `--yes`). Refuses
politely outside a git repo. Two worktrees of one repo keep **one** team project identity, so team
memory/journal/audit never fork across them.

### `mokata worktree merge [<worktree>] [--proposal <id>] [--recover <merge-id>]`
Land a worktree's branch (the `<worktree>` path or branch is optional with `--proposal`/`--recover`) through the **merge gate**: with no flag it prints the plan and the
evidence and, when nothing blocks, proposes the merge; `--proposal` runs the one you approved;
`--recover` decides from git what an interrupted merge left, and finishes or reports it.

**Recover after a hard crash.** While a merge finishes the main checkout, mokata holds git's
`.git/index.lock`. If the machine dies mid-commit, that lock holds index bytes and mokata will not
touch it. If you delete it by hand, the branch is already at the merged commit but the index still
reads the old one, so a plain `git commit` would **revert the merge**. Do not commit. Run
`mokata worktree merge --recover <merge-id>`: it reads git and finishes the index and the files
from the merged commit.

### `mokata resume [<id>]`
Preview where a run continues: the phase to resume at (the first phase after the last passed
gate) and the gate that **still applies** there. `resume` only previews; it runs nothing. Defaults to the active/most-recent run; pass an `<id>` to target one.
It degrades cleanly with no run (and reports a complete run as nothing to resume).
Continue the run with `mokata enter <phase>` (or the `/mokata:<phase>` command).
A **mid-brainstorm** checkpoint is also resumable: an in-progress `/mokata:brainstorm` (answered
questions + the approaches being weighed) can be left at any step and resumed later — the
HARD-GATE still holds (no spec until an approach is explicitly approved).

### `mokata watch [--open] [--no-browser] [--run <id>]`
Watch the run. On the default `terminal` tier it prints the run's parallel-aware **terminal
lanes** (the `mokata progress --lanes` view). `--open` opens the `mokata ide` window on its
**Sessions** screen for the run (its session focused) — re-using the window already serving this
repository, never starting a second server. `--no-browser` prints the link instead of launching a
browser; with no display (headless POSIX, no `BROWSER`) the link is printed too, and the command
never waits on a browser. `settings.ux.progress` picks what plain `mokata watch` does: `terminal`
(lanes) | `ide` (the Sessions screen) | `both` — set it with
`mokata config set settings.ux.progress {terminal|ide|both}` (any other value is refused). A
manifest holding a value outside that set — e.g. the removed `dashboard` — makes `mokata watch`
refuse with exit 2 and the command that fixes it.

## Composability (Part L)

### `mokata skills [name]` · `mokata skills search <query>`
List the skill/command catalog (cheap — names + summaries). With a `name`, reveal that
skill's gate, phase, and full prompt (progressive disclosure). `search <query>` filters the
catalog by keyword — a discoverable skill catalog (Stage 70).

### `mokata skill author <name> --content-file <f> [--require DOC:MUST-CONTAIN …] [--summary …] [--gate-desc …] [--out …] [--yes]`
Author a new skill via **RED-GREEN-for-docs**: declare doc requirements (`--require`, RED), the
`--content-file` content must satisfy them (GREEN), then the rendered command template is written
through the WriteGate, which asks (or takes `--yes`). A RED draft
(unmet requirements) writes nothing; once written it lands at `.mokata/skills/<name>.md`.

### `mokata run <name>`
Run a skill standalone (no pipeline prerequisite). `name` is any skill listed by `mokata skills`.
Works with no init (grounding degrades cleanly).

### `mokata chain <skill> [<skill> …]`
Plan a manual chain of skills; each step keeps its own gate.

### `mokata suggest [--run <id>] [flags] ["<intent>"]`
Suggest a relevant command. It **only suggests and never runs anything**.

**With no flags and no intent**, it tells you the run's next step, worked out from what mokata
recorded: the approved approach, the spec, the test record, gate decisions, the review verdict and
whether the run finished. Each hint names the recorded fact it came from, and the command it offers
asks its own question when you run it. If a store cannot be read, the answer says **unknown** and
names that store. It never says "nothing to do" in that case. "Nothing owed" appears only for a run
recorded as finished. `--run` picks the run; by default it is resolved the same way as
`mokata progress`. Bare `mokata`, the MCP `suggest` tool (called with no arguments) and the next-step
line on each IDE Activity card give the same answer.

**With flags** you describe the context yourself. The flags are all boolean: `--fresh`, `--spec`,
`--failing-test`, `--implementation`, `--diff`, `--bug`, `--stacktrace`, `--perf`.

You can also describe what you want in plain words, for example
`mokata suggest "flaky bug"` → `/debug`. The match is a fixed keyword table, not a model call, so
the same words always give the same answer, and each suggestion shows the words that triggered it.
If nothing matches, you get no suggestion. Any flags you pass are counted too. The MCP `suggest`
tool takes the same text as its `intent` parameter.

In Claude Code, a skill can also start on its own when the conversation matches the `when_to_use`
line in its `SKILL.md`. `suggest` is the version you call yourself, and it works the same on every
harness and before a session starts.

## Knowledge (Part B)

### `mokata query <kind> <target> [--depth N] [--full] [--json]`
Run a structural query. Navigation kinds — `defs` (where a symbol is defined) / `refs`
(everywhere it is referenced) / `callers` / `callees` / `implementers` / `imports`; impact kind —
`blast_radius`, to which `--depth` (default 2) applies. Uses the graph if present, else the AST
floor, else the grep floor; the answer always names the backend that produced it. `--json` prints
the answer as one JSON line (backend, `basis`, references) — the same bytes `mokata ide` shows.
A blast radius is bounded (20,000 references / 2 s) and says `truncated` when the bound cuts it;
`--full` walks that radius again with the full budget (hard ceiling 60 s, Ctrl-C cancels) — only
when you ask. `--full` applies to `blast_radius` only. In `mokata ide`, a cut radius on the Review
page offers the same walk as **Calculate the full blast radius**.

### `mokata index`
Build/refresh the per-file freshness index (incremental); report added/changed/removed and
current stale files. The index covers **Python files only**: the output names the languages
indexed and how many source files in other languages were skipped as unsupported
(`index: languages indexed: python; 40 file(s) skipped as unsupported (3 go, 12 javascript, 25 typescript). Skipped files are counted only for go, java, javascript, rust, typescript; ...`). Files in languages outside that set (C, Ruby, Kotlin, ...) are neither indexed nor counted, and the line says so.
The MCP `index_status` tool reports the same counts.

### `mokata lat-check`
Scan `@lat` anchors and flag concept drift. Exit 1 on drift (gate-usable), exit 0 when
clean or inactive (degrades when no anchors/registry).

### `mokata graph`
Adopt or inspect the code graph. `mokata graph adopt [code-review-graph|serena]` (default
`code-review-graph`) pins a real structural graph into the manifest (it asks first, or takes `--yes`; the
embedded AST floor stays the fallback, so adoption is recommended, never required). `mokata graph
status` reports which backend actually answers today (graph or floor), and whether semantic
search is available. It says **active** only when code-review-graph's index for this repo is
built; otherwise it names the state — *detected, unbuilt*, *building* (with its start time), or
*index build FAILED* (with the error). `mokata graph build` builds that index now (or, when it exists,
brings it up to date incrementally; `--full` rebuilds from scratch), in the foreground with
progress and no time limit; Ctrl+C stops it and removes a partial index. You rarely need it:
`setup --mode full` builds the index, and on a repo where it was never built the first structural
query starts ONE background build and is answered by the AST floor meanwhile.

### `mokata spec-check --symbols <a,b> [--files <x,y>] [--text <desc>] [--phase <p>] [--allow-degraded] [--reason <why>] [--yes]`
**Regression guard (Stage 37).** Cross-check a change's touch-set against the **saved specs**
(emitted spec + archive) and **decision memory**; the touch-set is **graph-expanded** so a spec
about an impacted caller is caught. On a hit it surfaces the conflict and routes it through the
**deviation gate**: exit 1 (BLOCKED) until you pass `--yes` (amend/supersede) or re-plan;
the conflict **and** resolution are logged. Exit 0 with no conflict. **Degrade-clean:** no saved
specs ⇒ a no-op (no false alarm); no code graph ⇒ a lexical/file-overlap check that says so. Only
the touch-set is checked (frugal). **`--allow-degraded` (GR.S3):** with `graph.required` on (the
default), a touch-set that fell to the grep floor is refused as decision input; `--allow-degraded`
explicitly accepts the degraded evidence for the session — ledgered, and the
result stays marked degraded — with `--reason <why>` recording why. (MCP: `spec_check` stages a proposal
when it blocks.)

### `mokata ci-check [--files <a,b>] [--base <ref>] [--symbols <s,…>] [--comment-file <p>] [--evidence-file <p>] [--link-base <url>] [--link-sha <sha>] [--no-fail] [--ascii]`
**mokata as a CI / PR check (Stage 58).** Runs two gates over a pull request's **changed files**
and reports PASS/BLOCK (exit non-zero on a real block): the **completeness gate** (does the saved
spec still map every acceptance criterion to a test?) and the **spec-awareness** regression guard
(does the change touch a previously saved spec/decision?). Changed files come from `--files`
(comma-separated) or `--base <ref>` (via `git diff`); `--symbols` default to the symbols defined in
those files. `--comment-file` writes the **PR review-comment body** (markdown); `--no-fail` makes
it report-only (exits 0 unless the check could not run, which exits 2 — an unresolvable `--base` is a refusal that names the ref and the fix, never a pass). It *surfaces* blocks and *produces* the comment; it
never posts to GitHub (the workflow's own `GITHUB_TOKEN` does). **DEGRADE-CLEAN — it never
false-blocks:** an uninitialized repo, no saved spec, no spec corpus, or a repo that doesn't tag
tests with AC ids exits 0 — and each such leg is **absent** (`NOT CHECKED`), never a pass. A third leg, **spec-drift**, checks the **committed specs**
(`.mokata/specs/`, opt-in `settings.specs.commit`) against the code. With none committed it prints
"no committed specs — spec drift not checked" (absent: exit 0, never counted as a pass). The MCP
result carries `checked`, `absent` and `exit_code` beside each leg's `pass` / `block` / `absent` status. Used by the reusable [`mokata-check` GitHub Action](../how-to/mokata-as-a-pr-check.md). (MCP: `ci_check`.)

**Evidence (G3-EVIDENCE).** Under the verdicts the comment renders the gate **evidence**: this
check's own (the AC → test checks it ran, with each test file linked when it is a safe path present in the checkout) and any **run record the PR
committed** (`.mokata/runs/<run>/`, written by `mokata evidence commit`). A committed record is the
PR author's claim: every line of it is marked `[committed, unverified]` and it never changes the
verdict or the exit code. Its state is always stated — *not opted in*, *none in this PR*, *not
attributable* (no changed-file list), or per record *unreadable* / *inconsistent* (which marks the
check DEGRADED). Untrusted text is rendered inert (code spans, a static `<summary>`), secrets are
redacted, a URL is never an active link, and a path is linked only when it is a safe repo-relative
path present in the checkout (`--link-base`, else `GITHUB_SERVER_URL` + `GITHUB_REPOSITORY`, https
only, at `--link-sha` / `GITHUB_SHA`). **Size:** the comment stays under GitHub's 65,536-character
limit and `--evidence-file` (for the job's step summary) under its 1 MiB limit; sections are ordered
failing-first and kept or left out **whole**, the verdict section is never dropped (it falls back to
counts), and what was left out is disclosed by counts with a pointer to where it is.

### `mokata evidence commit [--run <id>] [--yes]`
**Commit a run's ledger + gate evidence for the PR check (G3-EVIDENCE).** A CI checkout has no
`.mokata/temp_local/`, so the ledger and the evidence log never reach it; this writes the run's
record to the tracked `.mokata/runs/<run>/` (`ledger.jsonl`, `evidence.jsonl`, `meta.json`). Only
the run's rows of the gate/approval/write/enforcement kinds are exported, each **projected onto a
per-kind field allowlist** (no prompts, no free-text reasons, no test output), **redacted**, with
home paths folded to `~`; rows that carry no run id are only counted. It prints **every byte** it
would write, then asks (or takes `--yes`); a secret **blocks** and names the
row, the field and the way out. `--run` names the run (default: the resolved run). In-harness
equivalent: the `evidence_commit` MCP write tool (propose → `mokata approve <id>` → commit).

## Memory (Part C)

### `mokata memory [--kind <k>] [--all] [--project <id>] [--list-projects]`
Surface the project "brain" **grouped by kind** (rule / guardrail / best-practice /
context / reference / decision / episodic), the read/write ratio, and any pending self-healing
proposals. `--kind` filters to one category.

**Project scoping (Stage 71a).** On a **shared** backend (a team Postgres DSN that can host many
projects), review **defaults to the current project** — no cross-project bleed. `--all` reviews
across every project; `--project <id>` reviews a specific one; `--list-projects` prints the projects
present on the shared backend and exits. The local SQLite store is already per-repo and ignores these.
See [Multi-project on one shared backend](../how-to/multi-project-shared-backend.md).

### `mokata memory edit <subject> --value <new> [--kind <k>] [--yes]`
Update an entry (a formula changes, a guardrail is revised). It asks (or takes `--yes`) and is
routed through **self-healing**: the old value is **superseded** (kept in the record), the new
becomes active. `--kind` optionally retypes the entry.

### `mokata onboard`
Launch the guided, LLM-driven capture of typed project knowledge (rules, guardrails,
conventions, domain context, reference docs) — the same protocol as `/mokata:onboard`. Inputs
are distilled, typed and deduped before they are stored. Re-runnable any time.

### `mokata memory export [file]` · `mokata memory import <file> [--yes]`
**Back up and restore memory.** **export** writes a readable, committable backup — default
`<path>/.mokata/backups/memory-<UTC>.json` (at the `.mokata/` root, *not* `temp_local/`, and
UTC-stamped so a new backup does not replace a prior one) — carrying the active items **with
provenance**. **import** is the restore/merge: it asks (or takes `--yes`), dedups, adds new
items, and routes a same-subject-different-value conflict through the self-healing old→new
surface; provenance is preserved. (MCP: `memory_export` / `memory_import` stage a proposal.)

The older `.mokata/memory-share.json` file-share **channel** was **removed in 0.0.18**. Nothing
was deleted: that file is a mokata memory backup, so `mokata memory import --file
.mokata/memory-share.json` restores it — previewed and secret-scanned, with no downgrade.

### `mokata memory reembed [--yes]`
Re-compute the **vector index** with the configured embedder (`settings.memory.embedder`) and
re-stamp it. This is the way out of a **stamp mismatch** — the runtime refuses to rank a query
against another embedder's vectors (the semantic tier simply turns off), and `reembed` rebuilds
them. It previews with a count first and asks (or takes `--yes`); a decline writes nothing. It builds
the vector store **non-degrading** (a fall to the SQLite floor would report a successful
re-embed of a store with no vectors at all). See the `retrieval stack` lines in
[`mokata doctor`](#mokata-doctor-wiring-matrix) for which tiers are actually ranking your recall.

### `mokata memory promote <id> --to advisory|soft|hard [--yes]`
Change a **rule's enforcement binding** — the command that moves a remembered rule
between advisory, soft, and hard. **Binding only**: the rule text is untouched. It asks (or takes
`--yes`) and is **ledgered**; a lower `--to` is a demotion, reported as one.

### `mokata memory review [--submit ID | --approve ID | --reject ID | --publish ID | --rollback ID]`
Walk a memory proposal through its review states — `Draft → In-Review → Approved → Published`
(`--submit` / `--approve` / `--publish`), with `--reject` terminal and `--rollback` restoring the
prior published value. Approval requires **proposer ≠ approver**. With no flag it lists the
pending proposals.

### `mokata memory harvest [--approve ID | --reject ID] [--yes]`
The **session notes** mokata drafts when a session in a run stops, compacts or ends: the stage it
reached, the files it touched, what the gates caught, its subagents' handbacks, the review verdict
and its notes — built from mokata's record, one note per session, bounded. **A draft is not a
memory.** With no flag it lists the pending notes; `--approve <id>` saves one as an `episodic`
memory through the normal write (it asks, unless `--yes`); `--reject <id>` drops it. A
decided note is not proposed again unless the session did more work. The session briefing says
when notes are waiting.

### `mokata memory consolidate`
Surface consolidations of the memory store — merges of duplicate facts,
summaries, and prunes — one bounded line each (nothing is printed when there is nothing to
propose). This command only shows what *could* be consolidated; applying a proposal is the
existing `apply_consolidation` path.

### `mokata memory migrate --to <backend> [--from <backend>] [--drop-source] [--yes]`
Port the **live store** between backends (`sqlite` / `postgres` / `pgvector`) via the
`MemoryBackend` contract — e.g. local SQLite → a shared Postgres, and back. Reads all items and
writes them **with provenance** into the destination (resolved from
the manifest's `tools.<backend>.config`). It previews the count and destination and asks (or
takes `--yes`), is **idempotent** (re-run upserts by id — no duplicates), and leaves the source
intact unless you pass `--drop-source`. **Degrade-clean** — if the
destination can't be built (e.g. Postgres unreachable) it reports and writes nothing. `export/import` shares content as a *file*; `migrate` moves
the *store* between databases.

### `mokata migrate <channel>`
**It no longer migrates anything, and it is still here on purpose.** Every deprecated channel that
had a migration has now been removed (`obsidian`, `native-memory`, `memory-share` and `vault`), so
this command exists to **answer** the command a year of deprecation notices told you to run: it
names what was removed, in which release, **where your data still is**, and the one way to bring
it across. It writes nothing and always exits 1.

Deleting the command instead would answer those users with `invalid choice: 'migrate'` — which is
what a parser says about a **typo** — so a removed channel is answered by name here rather than
refused. A channel removed in a *later* release is answered automatically; the list is derived
from the removal registry, not typed.

Each channel's answer differs because the remedies differ: a removed **backend** points at the
last release that shipped it, while a removed **file channel** points at the command in *this*
release that reads your file. See
[configure storage backends](../how-to/configure-storage-backends.md#obsidian-and-native-memory-removed-in-0018)
and [portable sessions](../how-to/portable-sessions.md).

## Design vault (Part 35d)

### `mokata vault push <name> <file> [--kind brainstorm|spec] [--author NAME] [--force] [--yes]`
Share a brainstorm-plan or spec markdown under `<name>` in the committed/synced vault at
`.mokata/vault/` (the `.mokata/` root, *not* `temp_local/`), carrying provenance (author,
source, kind, timestamps) + a content hash. It secret-scans, asks (or takes `--yes`) and is
audit-logged. An identical re-push is a no-op; a *changed* re-push is
refused unless `--force`, which **versions** it (keeping prior-version metadata).

### `mokata vault list`
List entries (name · kind · version · author · date).

### `mokata vault search <query>`
Rank entries by name/title/body overlap (quote a multi-word query).

### `mokata vault pull <name> [--dest FILE]`
Write the named artifact to a file for review (default `<name>.md`); verifies the content hash.
Provenance is preserved. The file is a write: it is refused when `--dest` is
inside the project's `.mokata/` or `.claude/` folder (or your `~/.claude/`), or is another name — a
hard link — for an existing file; it replaces the name, never writes through it, and is recorded in
the audit ledger. (MCP: `vault_list` /
`vault_search` read; `vault_pull` and `vault_push` stage a proposal.)

### `mokata session save`
Snapshot this session's **in-flight** state — the brainstorm progress, the approved approach (if one
is approved), and the pipeline resume checkpoints — so [`mokata resume`](#mokata-resume-id) can
continue it after an interruption. A local save is your own transient
state, written under `.mokata/temp_local/` with no proposal and no approval; sharing is
`session push`. It reports the keys + counts it saved (never the content), and
is idempotent. A session with nothing to save is an honest empty result, not an error. mokata also
**autosaves** as you work — that is model-driven and surfaces only on failure;
you never have to call it.

### `mokata session push <tag> [--to local|postgres] [--file] [--run ID] [--author NAME] [--save-first] [--allow-in-progress] [--requirements-only] [--force] [--yes]`
Package the **current session** (the resumable run checkpoint(s) + approved approach + emitted
spec + in-progress brainstorm) into a **machine-path-free, versioned** bundle carrying provenance
(author, source, created) + a content hash + a repo fingerprint, shared over a **transport**:
`local` (`.mokata/session-bundles/<tag>.json`) or `postgres` (a shared, owned DB table reached by
`$MOKATA_SESSION_PG_DSN` / `$MOKATA_PG_DSN`). ⚠ The `vault` transport was **removed in 0.0.18**;
passing it prints where your bundles are and how to reach them rather than `invalid choice`.

**The transport is DERIVED from the repo's mode by default** — a team-connected repo pushes to
`postgres`, a solo repo to `local` — so you don't have to remember which one this repo is on. An
explicit `--to` is honoured verbatim, and **`--file`** forces the local file transport regardless
of mode (the explicit escape hatch on a team-connected repo). It secret-scans on every
transport (a secret is a hard block) and is audit-logged. An identical re-push is a no-op; a *changed* re-push is refused unless `--force`. No
session in progress → a friendly no-op. `--run` scopes to one run id (default: every recorded run).
The Postgres leg is opt-in — with no psycopg or DSN it says so and stops; it does not fall back
to another store.

| Flag | Meaning |
|---|---|
| `--save-first` | run `session save` **first**, then bundle — one atomic action, no gap between what you see and what you share |
| `--allow-in-progress` | share **unfinished thinking** (a brainstorm with no approved approach). **Required**: without it, such a push is **refused** and nothing is written |
| `--requirements-only` | bundle **only the distilled requirements** (anchor + goal + constraints + requirement lines) as a **cross-repo handoff** — no approaches, no approval, no transcript; the repo-fingerprint check is replaced by an origin label. An *alternative* to `--allow-in-progress` |

### `mokata session pull <tag> [--from local|postgres] [--file] [--into REPO] [--force] [--yes]`
Read the tagged bundle over the chosen transport (`--from`, **derived from the repo mode** by
default, same as `push`; `--file` forces local), **verify its content
hash** (corruption caught from any source, not served), then **re-hydrate** it into the target repo
(`--into`, default this repo) so `mokata resume` continues. The bundle is **untrusted**, so it is
secret-scanned on pull, on every transport (a secret is a hard block), and the pull asks (or
takes `--yes`). A **cross-codebase fingerprint mismatch** is **surfaced** and *not* applied unless
`--force`.

Bundles are **schema v2**; a v1 bundle still pulls fine, and a bundle **newer** than this reader is
**refused**. **The approach approval never crosses machines**: on pull the
`approved_approach` record is dropped and the brainstorm's approved flag is cleared, with
`imported: approval not transferred — re-approve on this machine (HARD-GATE)` appended to the record.
Be precise about the boundary — the **emitted spec does cross intact** (it is not de-approved), and
write proposals, gate overrides, and TDD red/green state are **never bundled at all**.

### `mokata session name <tag> <new> [--to local|postgres] [--force] [--yes]`
Rename a tagged session to a human-friendly name (what `push`/`pull`/`resume` and the status badge
read). It asks (or takes `--yes`); it is **idempotent** (renaming to the current name is a
no-op); a name **collision is refused unless `--force`** (it does not replace an existing name). **Provenance is
preserved** (original author/source/created + a `prior_names` trail) and the content-hash is
untouched.

### `mokata session list [--all] [--project <id>] [--list-projects]`
List the tagged bundles, **spanning local + the committed vault (+ shared Postgres when a DSN is
set)** — each row tagged with its transport (tag @transport · resume point · author · date).
Degrade-clean (an unavailable remote is skipped). (MCP: `session_list` is a read and
transport-spanning; `session_push` / `session_pull` / `session_name` stage a proposal.)

**Project scoping (Stage 71a).** On a shared Postgres backend the listing **defaults to the current
project** (a tag like `auth` never collides across projects). `--all` spans every project;
`--project <id>` selects one; `--list-projects` enumerates the projects present. Run from **outside**
a project (a bare directory) against a shared DSN, mokata **refuses to dump every project's
sessions** — it asks you to choose `--all` / `--project` or run `--list-projects`.

## Governance & token (Parts F, G, I)

### `mokata gate status|override|clear`
The **run-state gates** — the ones the `gate-guard` PreToolUse hook enforces on *native*
`Write`/`Edit`, so writing code before the spec, before a failing test, or **outside the spec's
approved scope** is blocked by an exit code rather than a sentence the model can ignore.

- `mokata gate status` — what is enforced here, and what is overridden.
- `mokata gate override <gate> --reason "<why>"` — stop enforcing **one** gate for **this session**.
- `mokata gate clear` — drop this session's overrides and enforce again.

<!-- mokata:claim:RUN-GATES:start -->The four run-state gates (`approach-approval`, `no-code-without-failing-test`, `spec-persisted` and `spec-scope`) block the agent's own code edits in Claude Code, while a run is active and the hooks are wired, and enforce nothing in any other harness. What Claude Code hooks enforce, and when: [mokata.ai/security](https://mokata.ai/security/#what-claude-code-hooks-enforce-and-when).<!-- mokata:claim:RUN-GATES:end -->

What each gate blocks:

| gate | blocks a native write to an implementation file when… |
|---|---|
| `approach-approval` | the run is **registered but still in brainstorm** — no approach approved and no spec emitted — so an implementation write is running ahead of the design decision |
| `spec-persisted` | an approach is approved for this run but **no spec is emitted** |
| `no-code-without-failing-test` | the spec is emitted but **no failing test is on record** |
| `spec-scope` | the write falls **outside the spec's authorized surface** or **outside the active task's scope**, its content **spells a deferred marker** (even inside an authorized file), a **`mokata spec amend` is in progress** (the run has regressed to SPEC — every development write is blocked until the amendment lands or is aborted), or the **plan on record no longer matches its approved hash** (not overridable — re-approve the plan) |

A **test file is always writable** — you must be able to write the failing test. RED is the
*permission* to implement, not the prohibition.

A block is a single stderr line and **exit code 2** — `BLOCKED [<gate>] <reason>` — naming the file,
what to do, and the override. Shell writes are policed too: the gate-guard also reads `Bash`, and a file a shell command writes that mokata can see (redirections, `sed -i`, `tee`, `cp`/`mv`, inline `python -c` writes, bare file names included) is judged the way a `Write` to that file is. During a run, a command whose writes mokata cannot read (`$VAR` or `$(…)` destinations, `eval`, `xargs`/`find -exec` running a writer, a heredoc into a shell, inline `node -e`-style code that writes) is refused with the reason; reads are never refused. What it does not police is a program it runs (`python -m unittest`, `make`): no command line says what those write. One honest
limit: only the **`claude`** harness declares
the `hooks` capability, so on `cursor`/`gemini`/`cowork`/`windsurf` the gate-guard is never wired
(`mokata harness` shows the matrix).

Three **loop gates** take the same override: `stop-evidence` (the `Stop`/`SubagentStop` hooks
send back a "done" the run's recorded evidence does not back), `fix-breaker` (three
failed fix attempts at one failure block implementation writes until a new approach is approved) and `review-loop` (a sixth review
round after five failed ones is refused). `mokata gate status` lists them under their own heading.
See [governance: loop gates](../concepts/governance.md#loop-gates-a-done-must-be-backed-three-fixes-then-stop-five-reviews-then-you).

Overrides follow P14 exactly: **explicit** (you name the gate and give a `--reason`),
**re-confirmed** (an interactive y/N), **session-scoped** (it expires with the session — nothing to
remember to turn off), and **ledgered** (`mokata audit` shows who/when/which gate/why, forever).
There is deliberately **no env-var kill switch**: an env var is a side door any process can open.
The **secret-guard is never overridable** — a security block is not a methodology gate.

Ambiguity **fails open**. If two mokata runs have state in one repo and none is pinned, the gates turn
**off** for that window and say so once: mokata will not guess which run your edits belong to, because
guessing could block on another window's state. Two ways out — give each window its own working tree
([`mokata worktree create`](#mokata-worktree-create-topic-yes)), or **pin** the run by exporting
`MOKATA_SESSION_ID`, which restores enforcement when you *do* want two windows on one tree.
[`mokata windows`](#mokata-windows) lets you *see* you're in that situation; it is a visibility tool,
not the disambiguator.

### `mokata gate check <gate>`
Runs one **frontend/backend domain gate** on the repo at `--path` (no mokata project or
run needed). The exit code is the verdict: `0` pass, `1` fail, `3` **not configured** — no budget
declared, the tool not installed, no build output. Not configured is never reported as a pass.

| gate | backed by | fails when… |
|---|---|---|
| `dep-cooldown` | mokata's own check of `.npmrc` `min-release-age` (days), pnpm `minimumReleaseAge` (minutes), Yarn `npmMinimalAgeGate` | the cooldown is unset or below `--min-days` (default 3), or a dependency is a git / `github:` / URL spec that bypasses it |
| `route-guarded` | mokata's own static scan of NestJS controllers | a `@Get`/`@Post`/… handler has no `@UseGuards` (handler, class, or a decorator wrapping it), no global guard, and no `@Public()`. It proves a guard is attached — whether the guard's policy is right stays a human review |
| `bundle-budget` | `size-limit`, else `lhci assert` | an asset is over budget (`lhci assert` reads results a prior `lhci collect` wrote; mokata runs no browser) |
| `react-lint` | `eslint --max-warnings 0` with eslint-plugin-react-hooks | any error or warning |
| `bundle-secret-scan` | `gitleaks dir` over `dist/`, `build/`, `out/`, `.next/static/` | a credential is in built output |
| `dep-vulnerability` | `npm audit --audit-level=high` (npm lockfile) | a high/critical advisory. For pnpm/Yarn lockfiles the `osv-scanner` route runs **advisory** — it reports what it would have blocked and exits 0 |

`mokata gate check render-regression` explains why that one is advisory: no tool exits non-zero on
a render regression, so no skill Contract may cite it.

### `mokata approve [<proposal-id>] [--reject] [--list] [--set-passphrase]`
Approve **one** proposed durable write — the act an MCP tool **cannot perform**.

The MCP write tools that stage a proposal (`remember`, `config_set`, `session_push`, `init`, … — the
full list is on [the trust page](../security.md#what-mokata-enforces-and-what-it-doesnt)) return a
`proposal_id` and write nothing when called. Only an approval *you*
mint here — in your own terminal, in a process the model is not driving — lets that write land.

```
mokata approve                    # list what is waiting on you
mokata approve p-3f9a2c11b4de     # see the write in full, then approve it
```

The model can only **reference** an approval by id; it can never mint one. `approve=true` on a tool
call is refused as an unknown argument — it never was consent, it was a flag
the model typed itself.

An approval is **single-use** (it licenses exactly one commit, then it is burned),
**content-hashed** (change an argument and the id changes, so "get X approved, then commit Y" is
arithmetically impossible), **session-scoped**, and **expires** (15 minutes). It is **ledgered** —
`mokata audit` shows the proposal hash, who approved it, and the write it licensed, forever.

**Your approval passphrase** (0.0.30) is what approves: set it once with
`mokata approve --set-passphrase` (typed twice, echo off; at least 16 characters or 4 or more words, with at least 12 non-space and 6 different characters; not a common passphrase or a common password padded with digits or symbols; not one word repeated),
then type it at each approval. mokata stores only a slow hash of it (scrypt) in a file only you can read (mode 0600)
in your user config directory, never shows it, and locks it for 15 minutes (doubling, up to a day)
after 5 wrong answers from the terminal and the review window together. Changing it needs the old
one; if you forget it, delete the file and set a new one — every prompt shows when it was set.
There is no `--yes` and no `--actor`: no flag, environment variable, piped input or tool call
stands in for it, and off a terminal it **fails closed**. In Claude Code, the gate-guard hook and
the deny rules `mokata setup` writes also refuse `mokata approve` from the agent before it reaches
the prompt. A secret in an approved write still blocks it: approval does not override a security block.

`mokata approve <id> --reject` is the **no**, on the same bar: shown in full (off a terminal it
fails, and it needs the passphrase), ledgered (`decision: rejected`). A rejected proposal licenses nothing; an
approval the model has not redeemed yet can be taken back the same way.

**From the IDE.** The window shows every waiting write as a card — the write in full, and this
command with a Copy button — and updates live when you approve it here. Approve / Reject *in the
window* asks for your approval passphrase in a masked field (never displayed, never kept); the same
5-wrong lock applies. See [Approving from the IDE](../security.md#approving-from-the-ide).

### `mokata rules`
Show the 4-tier rules and their line budgets; exit non-zero if a tier is over cap.

### `mokata events [--share] [--yes]`
The typed event stream's one human surface (CM.S5). With no flags it reports **status**: how many
events the local store holds, whether publishing to the team's store is on, how many are not yet
published — and **whether a live notification could be received at all over the configured DSN.**
That last line matters because LISTEN/NOTIFY does not survive a transaction-mode pooler: the
publisher cannot tell *"nobody is listening"* from *"nothing can listen"*, so mokata says which.

`--share` publishes new local events to the team's **own** managed Postgres (an env-var DSN). It
is **opt-in** (`mokata config set settings.events.shared true`); until you set that, `--share`
publishes nothing. It goes through the WriteGate as an egress `send`, which secret-scans the rows
(a secret is a hard block an approval cannot override). Rows are append-only, per-actor, namespaced per project, and idempotent by
`(namespace, event_id)`, so a re-publish adds nothing rather than duplicating. Events carry
**counts and identifiers only** — never the content of a memory item, a file or a conversation.
The DSN secret is never stored; only the env-var name is recorded.

In-harness equivalent: the `events_share` MCP write tool (propose → `mokata approve <id>` →
publish). ⚠ The status view has no MCP read tool on purpose — it is a terminal convenience, and
the in-harness read of the stream is the IDE's own event surface, not a second tool shipped ahead
of it.

### `mokata audit [--why] [--team] [--share] [--consent show|grant|revoke] [--tail N] [--yes]`
Show the append-only audit ledger (every gate decision, tool call, write, …). Add `--why`
for a readable **what + decision + why** timeline of the run — for each entry, what happened,
the decision, and the reason (the deviation's why, the spec-conflict's affected spec/decision,
the self-healing rationale, the gate's message). It is **bounded** (`--tail`,
default 50 — a tail, not the whole history) and degrades clean when there's no
ledger yet.

**Team audit / shared activity log (Stage 71) — shared OR local, conflict-free.**
By default your audit log is **local** (the JSONL above). A team can *optionally* publish those
same entries to the team's **own** managed Postgres (Stage 69's BYO DB — an env-var DSN) so
everyone can see **who did what** across the governed brain. The data is the team's, on the
team's storage.

- `mokata audit --team` — the team-wide **who-did-what / why** over the **shared** log (spans all
  actors). Degrades clean (sharing off / backend absent → a clear message, your local
  log unaffected).
- `mokata audit --share [--yes]` — publish **your new** local entries to the team's shared log.
  **Opt-in** (`mokata config set settings.audit.shared true`, plus `settings.audit.dsn_env` for
  the env-var name). The publish is secret-scanned (a secret is a hard block) and goes through the WriteGate. Entries are **append-only +
  per-actor + namespaced**, so concurrent teammates never clobber each other. The **DSN secret is
  never stored** (only the env-var name). No driver/DSN → it stays **LOCAL** (degrade-clean, no
  crash). See [Team audit / shared activity log](../how-to/team-audit.md).

**Project scoping of the shared read (Stage 71a).** The team read is namespaced by the same stable
project key every shared backend uses, so `mokata audit --team` **defaults to the current project**.
Add `--all` to span every project, `--project <id>` for a specific one, or `--list-projects` to see
the projects present on the shared log.

**Standing audit-publish consent (TM.S4).** `mokata audit --consent show|grant|revoke` manages the
**revocable standing consent** for the batched publish. Granting it once (it asks, is ledgered, and is
captured during `mokata team join`) lets the batched publish proceed **without re-prompting per
batch**; the per-publish secret-scan still blocks. Revoke
any time to return to a prompt per batch. See
[Team mode — setup & operations](../how-to/team-setup.md#security).

### `mokata budget`
Show token savings — a live budget readout (aggregated from the ledger) + a statusline.

### `mokata bench`
Measure **wall-clock latency** of the hot paths (statusline, briefing, secret scan, grep query,
recall, status) against their budget — dependency-free (median of N). Distinct from
`mokata budget` (tokens). `--repeat N` sets the sample count. See
[performance / latency budget](performance-budget.md).

## Adapters & distribution (Parts A6/H, J)

### `mokata coverage`
Report capability coverage + unmet gaps + role overlaps (resolved by precedence).

### `mokata mcp`
Discover MCP servers (from `.mokata/mcp.json`) and map them to roles; degrades cleanly
("no servers discovered") when none are present.

### `mokata harness [<name>]`
List the available harnesses and their **capability matrix** (commands / hooks /
context_injection / subagents) — the reference `claude` (all four), the portable `codex`
(commands + context_injection), `cowork` (commands + context_injection + subagents, but
**not** the PreToolUse hook — see [Use mokata in Cowork](../how-to/use-mokata-in-cowork.md)),
and the Stage-63 agents `cursor` / `copilot` / `windsurf` / `gemini` (commands +
context_injection) and `aider` (context_injection only — no native slash commands). Add a
`<name>` to show just one. The engine is harness-agnostic: a harness lacking a capability
degrades with a clear message. Each harness is labelled `enforced` (it declares
`hooks`) or `advisory` (it does not, so no gate runs on its native edits). See
[Use mokata with other AI agents](../how-to/use-with-other-agents.md).

### `mokata export [file]`
Export the current manifest as a shareable stack file (default `<path>/mokata-stack.json`).

### `mokata import <file> [--yes] [--force]`
Validate + apply a shared stack manifest as this repo's config (it asks, or takes `--yes`; it rejects an
invalid manifest with exit 1; `--force` overwrites an existing config).

### `mokata stacks <list|search|show|install> [target] [--source <dir>] [--yes] [--force]`
Community stacks & skill marketplace (Stage 70) — **no hosted marketplace**; publish over
git/the vault, discover a versioned `index.json`, install via the adopt path.
`list` (default) / `search <query>` / `show <name>` **read** the curated catalog (bundled, or a
git-org/vault one via `--source`); degrade-clean (no index/source → a clear message).
`install <name>` is the **secret-scanned adopt** path: it secret-scans the stack
manifest (a secret is a hard block), then asks and applies it as your config (`--yes` answers
the question; declining writes nothing; `--force` overwrites an existing config). The curated guardrails +
recommended skills land in your manifest's `settings.stack`. See
[community stacks](../how-to/community-stacks.md) and [install mokata](../how-to/install-mokata.md).

### `mokata team <init|join|status|adopt|connect|disconnect>`
**`init`** (TM.S3) is first-time team setup — the **sole owner of DDL**. It guides a backend pick
(`--backend managed|compose|local`; managed DSN is the golden path), **fails** with a named
fix when `$MOKATA_PG_DSN` is unset (writing nothing), runs **one idempotent provision pass** that
creates the shared tables (`mokata_memory`, `mokata_session_bundle`, `mokata_audit_log`,
`mokata_events`) + the `mokata_schema_version` row on **vanilla Postgres ≥15, no extensions**
(the ≥15 floor is **enforced** from 0.0.19 — a below-floor server warns today and is **refused**
from **2026-11-12**, PostgreSQL 14's upstream end-of-life, falling back to the local store; see
[the PostgreSQL floor](../how-to/team-setup.md#the-postgresql-floor-enforced-from-this-release)),
**pins** the team project identity (`settings.project.id`) so clients don't split by
path-hash, and runs the **live CONNECTED test** (the same probe `mode set team` uses). The DSN
value is **never persisted** (env-var only, secret-scanned). Re-running is safe (idempotent). After
a green init, `mokata mode set team` activates team mode. Zero-setup team sync.

**DDL is `team init`'s alone.** Runtime connects run **zero DDL** (the schema check is a cached,
SELECT-only probe), so a least-privilege **DML-only** runtime role is *sufficient* — and revoking
`UPDATE, DELETE` on `mokata_audit_log` makes the audit log append-only **by grant**, not by
convention. (mokata does not create or manage roles or grants; `team init` prints the guidance.) The
shared schema is compatible over a **range**, not an exact match: this build speaks **v3** and serves
schemas back to **v2**, and a difference in either direction only **warns** and keeps working — a
version bump must not partition a team mid-upgrade. Only two states are hard refusals, each with its
named fix: a schema **below** the floor (`mokata team init` to upgrade it) and one **ahead** of this
build (`pip install -U mokata`). `team init` likewise refuses to rewrite a schema newer than itself. **`join <source>`**
(the **new-member onboarding** path — a joiner never runs `init`/DDL) takes a teammate from a DSN to
**CONNECTED without reading source**: it runs `adopt` → `connect` → **activate** → vault `pull` →
`onboard` → **consent** → `doctor` **in order**, each step asking first, and prints a "here's what
you're now wired to" summary. The joiner **INHERITS** the pinned team project id from the adopted
stack (**never re-pins/forks it**); the **activate** step (skipped when no DSN is exported) runs the TM.S2 preflight and reaches
**CONNECTED** or **fails** with the S2 named fix (unreachable/pooler-trap, schema-absent → ask
whoever ran `team init`, incompatible version), writing nothing on failure; and the **consent** step
records the revocable standing audit-publish consent. The **`--dsn-env`** value must be the env-var
**NAME** (e.g. `MOKATA_PG_DSN`), **never an inline DSN** — an inline DSN is refused.
Options: `--dsn-env <ENV>` (shared memory), `--vault <repo-or-dir>` (pull the shared design/spec
vault), `--yes` (non-interactive), `--force` (overwrite config on adopt). Every writing step asks first (or takes `--yes`), the untrusted pulls are **secret-scanned**, and a step whose source/backend/driver
is absent is **skipped with a note** (never a blocker); it is **idempotent** and **reversible**. Every
team-mode error links [Team mode — setup & operations](../how-to/team-setup.md). The individual steps still
exist: `status` shows whether shared memory/sessions are local-only or pointed at a
managed Postgres; `adopt <source>` pulls a teammate's governed stack (shared manifest + vault +
shared-memory pointer) in one secret-scanned step (`--force` to overwrite);
`connect --dsn-env <ENV>` points shared memory + sessions at your **own managed Postgres** via an
env-var DSN (the DSN value is **never stored** — only the env-var name); `disconnect` reverses it.
**mokata hosts nothing**; with no driver/DSN it degrades to the local store. See
[team setup](../how-to/team-setup.md).

### `mokata mode` · `mokata mode set <local|team> [--yes]`
Show or set the **run mode** — a first-class, visible property of every session. **`mokata mode`**
(no argument) prints the current mode line + the **team-readiness preflight** (every prerequisite,
each blocker with its actionable fix). **`mokata mode set local`** is the zero-config default: on an
already-local repo it is a **no-op that writes nothing**; it
only writes — through the same `config set` WriteGate — when switching back from a
non-local setting. **`mokata mode set team`** runs the preflight — a usable run
identity, `$MOKATA_PG_DSN` present, the shared DB reachable within a ≤500ms probe, and a compatible
`mokata_schema_version` — and only then asks and writes the mode. Any failure stops with its own **named fix** (unreachable/pooler-trap, schema absent → `mokata team
init`, incompatible version), links [Team mode — setup & operations](../how-to/team-setup.md), and
writes nothing, so team mode is not left half-activated. The mode is also surfaced in the
statusline badge, the SessionStart briefing, and `mokata doctor` — a session is never ambiguous
about which mode it's in.

### `mokata sync [--yes]`
**Flush + reconcile** the team write journal (team mode only; a no-op in local). A durable team
write lands in a **crash-safe local journal first**, so being offline does not block it — `mokata sync` is the manual flush that pushes those writes to the shared database and
reconciles conflicts. Three guarantees ride it: **(1)** a flushed write carries the **ledger id
of its original human approval**, so the flush *inherits* that approval
and a **per-publish secret-scan** still applies; **(2)** each memory write is **compare-and-set** on
a `revision` column — a concurrent-writer conflict **surfaces** and is resolved by you
(keep-local overwrites remote, keep-remote drops the local write), not by last-writer-wins (a
conflict you don't decide stays *deferred* for a later interactive run); and
**(3)** rows the old fallback stranded in the local floor are **recovered** through the same
path. It leads with the **connection health** verdict — the SAME one shown in the statusline badge
(⚠), `mokata mode`, `mokata doctor`, and the SessionStart briefing (one probe, cached). When the
connection isn't healthy the flush is **skipped** (work-locally; nothing lost) and the state is
reported. `--yes` is non-interactive (flush without prompting; conflicts are **deferred**, not
overwritten). See [Team mode — setup & operations](../how-to/team-setup.md).

## Lifecycle (Part K)

### `mokata menu`
The **command palette** — every shipped `/mokata:` command and every bundled skill on one
screen, each with a one-line description and a `✓` marker for the ones that carry a gate.
It is enumerated from the installed command/skill files (single source, not a
hand-maintained list). Colour + a Unicode box on a real terminal; plain-ASCII with zero
escape codes when piped, redirected, or `NO_COLOR` is set. Backs `/mokata:menu`.

### `mokata docs [topic]`
A **pointer to the published docs site** (<https://mokata.ai/>). With no
topic it lists the top-level topics with their site URLs; with a topic (e.g. `getting-started`,
`concepts/execution-model`) it prints that page's URL and title. It
resolves and prints URLs, it **never fetches** the page, and **no doc content ships in the
package** (the docs live at the repo-root `docs/` tree that mkdocs builds into the site). An
unknown topic re-lists the topics with a hint and exits non-zero. Colour + a Unicode box on a
real terminal; plain-ASCII with zero escape codes when piped, redirected, or `NO_COLOR` is set.
Backs `/mokata:docs`.

### `mokata docsync [path] [--reconcile] [--yes]`
Keep the docs **true to the code**. With no target it **sweeps** the public doc tree and
drift-detects; with a `path` it **audits** exactly that doc. The audit
cross-references each claim against the code (skill counts, command names, install/getting-started
path, version examples, and — with a code graph wired — symbols) and reports every discrepancy with
a severity (**Blocking / Minor / Info**), highlighting the stale section. With no target it then
checks every **saved spec** against the code too: an acceptance criterion whose code anchor no
longer resolves (file or symbol gone) and — in a repo that tags tests with AC ids — an AC whose test
is gone are Blocking; no saved spec is reported as *skipped*, never as clean. The saved specs include
the **committed** ones in `.mokata/specs/` (opt-in `settings.specs.commit`), which is what a CI
checkout has; without them it says "no committed specs — spec drift not checked". A Blocking finding exits
non-zero, so CI (mokata's own `spec-drift` job) and a release doc gate can act on it. With `--reconcile` it proposes the fixes, **previews
the diff, and asks** before it writes (`--yes` answers it); a decline writes nothing, and it
reconciles the **doc** to match the code, never the reverse. Backs `/mokata:docsync`.

### `mokata ide [path[:line[:col]]] [--session ID] [--demo] [--no-browser] [--foreground] [--port N] [--trust | --untrust]`
Open the **review window** — a page on `127.0.0.1` that shows
the code difference at any point in time:

- **Live** — the working tree against HEAD, uncommitted and untracked files included, updating as
  sessions write.
- **What a session wrote** — each file's content before the session first touched it against its
  latest write. Parallel sessions are separate rows, each with its own run.
- **Timeline** — every write a session made, with the content before and after it. Pick one to see
  that write, or two to diff any two moments.
- **Compare branches** (`base...head`) and **pull requests** by GitHub URL, fetched with *your* git
  login (mokata stores no token).

A `path`, `path:line` or `path:line:col` argument (`mokata ide src/a.py:42:7`) opens the window at that file, line and column; a path outside the workspace, or that is not a file, is refused (exit 2) and nothing is started. Windows drive letters (`C:\x\y.py:3:1`) parse as part of the path.

If a window is already open for the repo, `mokata ide` **re-focuses** it instead of starting a
second one. Inside a Claude Code session, type **`/mokata:review-window`**: mokata's prompt hook opens the
window, or points the open one at *that* session — its run, its worktree, its timeline. `--demo`
shows a clearly labelled **SAMPLE** dataset so you can review the UI before any real data exists;
every section shows what will appear there when it is empty. Security: loopback only, a one-time
pairing link (handed to the browser as a private temp page, or printed at your own terminal when the
browser cannot open it) that becomes an HttpOnly cookie plus a page-held secret, Host and Origin
checks; the embedded terminal also needs your approval passphrase. Started from a session it exits after 30 idle minutes; `--foreground` serves until Ctrl-C.
Needs the `[ide]` extra (`pip install "mokata[ide]"`) — normally already present with mokata's MCP
SDK. Requires Claude Code 2.1.295+ for the per-session features (`mokata doctor` checks).

**Code intelligence (LSP).** Hover, go-to-definition, references, document symbols and
diagnostics come from the **project's own language servers** (`pyright`/`basedpyright`/`pylsp`,
`typescript-language-server`, `gopls`, `rust-analyzer`, plus your own `~/.mokata/lsp.json` for
others — a repo never chooses a server you configured, its arguments or `node`; it may supply its
own copy of a built-in server, which the trust prompt shows), found in the project's venv, its
`node_modules/<pkg>/package.json` `bin` (run as `node <script>`; `node_modules` must resolve inside
the repo and the script inside `node_modules`), or on your PATH (absolute entries only — never the current directory, and never a
copy inside the repo for a server you configured or for `node`) — never installed by mokata, and
never through a shell (a `.cmd`/`.bat` file is never run; a yarn v1 global `.cmd` shim is read to
find its script, used only when that script lies inside `yarn global dir` and you own that directory). The trust prompt lists the exact command lines trusting allows. The bridge sends only read methods (`mokata.ide.lsp` lists the allowed ones); a rename, code
action, formatting or command is refused before it reaches the server. A language server **executes project code**
(`build.rs`, Go modules, tsconfig plugins), so none starts until you mark the workspace **trusted**:
`mokata ide --trust` (a human at a TTY, never inside a Claude Code session; `--untrust` revokes and
stops the servers), or the *Trust* button in the window, which — like Approve — needs the one-time
code printed to the terminal running `mokata ide --foreground`. The decision is a `workspace_trust`
row on the audit ledger; the record lives in your profile (`~/.mokata/ide-repos/…/trust.json`),
never in the repo. Untrusted, the window navigates from the code graph and says so.

### `mokata explain [session <id> | run <id> | range <base> <head> | live]`
Print the Claude Code command that explains a change set as a **cited review page** — flow,
flowchart, architecture, blast radius, edge cases, discrepancies with the codebase's own patterns,
and tests. It **never runs it**: mokata calls no model and needs no API key. Paste the printed line
into Claude Code's terminal (it runs on your own Claude login), or type **`/mokata:explain`** inside a
session. With no target it explains `live` (the working tree against HEAD). A pull-request target is
refused with a plain sentence until PR review lands. Claude reads mokata's fact bundle, writes the
explanation, and mokata keeps only the claims that cite a fact or a line range; the page is saved
under the gitignored `.mokata/temp_local/reviews/` and shown in the IDE's **Review** tab
(`mokata ide`). Committing a page into the repository is a separate step
(`explain_commit`, which stages a proposal). An explainer never blocks a merge or a ship. Exit 2 on a refused target.

### `mokata doctor [--wiring] [--matrix]`
Diagnose the manifest/config: missing providers, broken adapters, role conflicts, bad
trust levels, oversized rule tiers, and a broken audit-ledger hash-chain. Exit non-zero if any
error.

**`--wiring`** narrows it to one question — *are mokata's gates wired, launchable, and current?*
— and answers only that:

```text
✓ hooks: wired, launchable, and current.
```

It checks that every wired hook command **resolves** (a hook Claude Code cannot launch is
dropped silently, so wired has never implied firing) and that the wiring is the wiring **this
version of mokata writes** (a `pip install -U` leaves `settings.json` as the previous version
wrote it, so a hook added or a matcher widened since your last `mokata setup claude` is simply
absent). Exits non-zero if either answer is no. Unlike the full `doctor` it needs **no
initialized repo**, so it is runnable the moment an upgrade finishes. See
[`mokata-hook: command not found`](../how-to/fix-mokata-hook-command-not-found.md).

It is also where **a degrade stops being invisible**. Seven honesty surfaces ride it:

- **What degraded this session.** Degrade notices are *remembered*, not just printed once into a
  scrollback, so doctor can report them:
  ```text
  ⚠ degraded this session (2) — a capability fell back to a floor:
  ```
  A team read served from the local floor, a code graph that fell to grep, a secret-scanner that
  could not import. Each names its **failure class** and — for team — the resolved env-var **NAME**,
  never its value. It is **process-lifetime**: it reports what degraded in *this* process (a notice
  emitted inside a short-lived hook process isn't in it), and an empty registry prints **nothing at
  all** (no "0 degrades" line to train you to skip the section that matters).
- **Run mode + the team preflight** — the mode line plus every team prerequisite, each blocker with
  its named fix. Its `team-schema` check reports the **range**: `schema v3 in range (this mokata
  speaks v3)`. A version *difference* in either direction is a **warning that keeps working** (a
  bump must not partition a team mid-upgrade); only a schema below the floor (`mokata team init`) or
  one that no longer serves this build (`pip install -U mokata`) is a refusal.
- **The team write-flush backlog** (team mode only) — approved team writes land in a crash-safe
  local journal first, so doctor says when they haven't reached the shared DB yet:
  ```text
  team pending: ⚠ 3 approved write(s) journaled locally and NOT yet flushed to the team DB;
  oldest waiting 12m; last failure: <class>; auto-retry paused (cap reached) — run `mokata sync` to flush.
  ```
  (This is **not** a count of pending *approvals* — those are listed only by bare
  [`mokata approve`](#mokata-approve-proposal-id-yes-actor-who).)
- **The DSN deep-check** (team-connected repos only; a local / no-DSN repo is **silent**) — the
  full `database (team DSN)` section, classifying the shared-DB connection into **named,
  secret-free** findings (driver · network · auth · **pooler** · schema-version), each with its
  concrete fix and the env-var **NAME**, never the DSN value. The pooler axis is the one that
  catches the #1 silent team-DB failure: a **transaction-mode pooler** connection string (a
  Supabase `*.pooler.supabase.com:6543`, a Neon `-pooler` host, a PgBouncer endpoint) breaks
  `LISTEN/NOTIFY` and session state, so doctor names it and tells you to use the provider's
  **direct/session** string instead. A pooler finding is a **warning** (it keeps working); a
  driver/network/auth failure is an **error** that exits non-zero.
- **Are mokata's skills actually visible here?** — a new session on a git **worktree**, a second
  checkout, or a root that was never set up shows an empty `/` menu, and this says why:
  ```text
  mokata skills: NOT VISIBLE ✗ — no mokata skills or commands are wired in this root
    expected 30 skills at <root>/.claude/skills and 37 commands at <root>/.claude/commands — none found.
    Fix: run `mokata setup claude` in this repo, then restart Claude Code.
  ```
  The restart hint rides every state, because Claude Code reads the skill/command list **once per
  session**. Informational — it does not change doctor's exit code.
- **The retrieval stack** — which engines actually rank a recall in *this* repo, reported on two
  axes because they degrade independently:
  ```text
  retrieval stack
    - semantic: off  (no embedder configured — ranking is lexical only)
    - lexical:  fts5  (SQLite FTS5 + bm25, ranked in the database)
  ```
  **Semantic** is `model2vec:<model>` (the `mokata[embeddings]` extra — real meaning), `hashing`
  (the zero-dep floor, honestly labelled *token-hash overlap, NOT meaning*), or `off`. **Lexical**
  is `fts5` (SQLite) / `tsvector` (Postgres) — ranked **in the database** — or `jaccard`, the
  Python keyword-overlap floor. Every state it prints is a supported configuration (`hashing` +
  `jaccard` is a working zero-dependency install), so it emits no finding and never touches the
  exit code; saying which one you have **is** the deliverable.
- **The trust surface truth** (an `info` line, only when `settings.trust` is set) — what the dial does
  on the **`mcp` write surface** is on [the trust page](../security.md#the-trust-dial). CLI writes carry their tool identity but are **not yet governed by the dial**. See
  [manifest → settings](manifest.md#settings-the-generic-toggle-store).

`--matrix` additionally prints the full **capability coverage matrix** — every harness
wiring point and every declared capability classified **pass / degraded / fail** (degraded =
resolved via a fallback; fail = no present provider). It reuses the same resolver the diagnosis
does (one source of truth), and does **not** change the exit code.

### `mokata baseline [--cmd <test command>]`
Report whether the test suite is **green or red at baseline** before you start — so any new
failure is attributable to your change. It uses `settings.baseline.test_command` (or
`--cmd`). Degrades clean if no test command is known (mokata never guesses a framework);
exit non-zero only on a red baseline.

### `mokata config get <key>` · `mokata config set <key> <value> [--yes]`
Read or update a dotted manifest key — e.g. backend paths (`tools.sqlite.config.path`,
`tools.postgres.config.dsn_env`). `set` previews the change
and asks (`--yes` answers it), validates the result, and refuses a secret
(an inline DSN/credential is refused — use an env-var reference). `get` exits non-zero if
the key is unset. See [configure storage backends & paths](../how-to/configure-storage-backends.md).

### `mokata config wizard`
An **interactive walk** through mokata's user-facing settings. For each setting it shows
the current value, a one-line description, the allowed values, and the default; you can keep,
skip, or edit it. Every change is routed through the **same write path** as `config
set` (preview → confirm → secret-scan → schema-validate → ledger) — the wizard is a front-end,
not a second write path. On a non-TTY / unreadable stdin it makes no
change and says so. Reject leaves the manifest byte-unchanged;
each committed change is recorded in the audit ledger.

### `mokata secret ignore --token <string> --file <path> --reason <why>` · `mokata secret ignores`
Record that a secret-scan finding is a **false positive**, for one exact string in one exact
file. `--reason` is **required**.

Only the **entropy backstop** — the layer that *guesses* a string looks generated — is
negotiable. A finding from the **signature layer** or the **known-shape floor**
(AWS / GitHub / GitLab / Slack / GCP / Stripe / PEM / JWT / connection strings) is refused **by
name** and can never be ignored; those are documented credential formats, not a guess.

The ignore list is `.mokata/secret-ignores.json` — **version-controlled on purpose**, so a
suppressed secret finding shows up in your PR diff with the reason you gave. It stores a
**sha256 of the flagged string, never the string itself**. It carries an integrity checksum: a
hand-edit is refused with *"re-add it via the CLI"* — a speed bump and an audit trail, **not** a
security boundary. Entries **do not expire on a clock**; they expire on **content** — rename the
identifier or delete the line and the entry stops matching anything and is reported **inert**.

`mokata secret ignores` lists what is recorded (hash, file, reason, age, and whether it is inert).
`mokata secret ignore --remove --token <string>|--hash <h> --file <path>` revokes one. Both add
and remove are written through the WriteGate (they ask, or take `--yes`) and recorded in the audit ledger, and
`mokata doctor` names the active count so ignores cannot accumulate unseen.

When the entropy backstop blocks a write, the block message prints the exact command for that
finding — the same wording on the CLI hook and the MCP write gate.

### `mokata reset [--keep-config] [--backup DIR] [--yes]`
Remove mokata state (`.mokata/`). `--keep-config` keeps `manifest.json` + `constitution.md`
and removes only `memory/`, `state/`, `audit/`. `--backup DIR` moves state there instead of
deleting (reversible). It asks unless you pass `--yes`.

### `mokata exec [--parallel] [--isolation] [--fanout]`
Show/select the execution mode for a run (default: sequential).

### `mokata decompose [--run] [--ascii] [--yes]`
Propose an **independent-subtask split** of the emitted spec's acceptance criteria (one
subtask per AC) plus a **dependency plan** — subtasks that touch the same symbol/file are
kept ordered (`depends_on`), using the code graph to verify independence when one is wired,
the lexical floor otherwise. With no flags it prints the split. `--run`
asks you to confirm, then feeds the confirmed tasks into the *existing* flow
(`resolve_execution_choice` → `run_tasks`): the cost estimate is shown, parallel-vs-sequential
is asked (default sequential), isolation + two-stage review apply, and it degrades to
sequential when subagents are unavailable. **Conservative:** it does not parallelize
work that might be dependent — when independence is unverified (no graph) or dependencies
exist, concurrent fan-out is withheld and isolated tasks run in declared order. Inside Claude
Code: the `decompose` MCP read tool (proposes the split) and `/mokata:decompose`. Degrades
clean with no spec/ACs.

### `mokata version [--check]`
Print the installed version, the project profile, the install method (pip / plugin /
source), and the Python version. **Offline by default.** Add
`--check` to **opt in** to a single outbound call that compares your version to the latest
published release; it is accounted in the audit ledger and **degrades clean** offline (a
blocked/failed check just says it couldn't check — it never errors the command).

### `mokata update [--check] [--offline] [--yes] [--method auto|plugin]`
Update mokata **in one action**. It shows the plan, asks `Update now? [Y/n]` once, runs it, and
finishes the job:

- the **installer** (uv tool / pipx / pip / uv pip / the plugin / a source checkout) and the
  **installed** version;
- the **latest** release — ONE outbound call to the release feed, accounted in the audit ledger;
- **what changed** — the release notes of every version in between;
- the **command** that upgrades AND keeps your extras: `uv tool upgrade mokata`; `pipx upgrade
  mokata` (`--include-injected` when packages were injected); `python -m pip install --upgrade
  "mokata[<extras you have>]"`; `uv pip install --python <py> --upgrade "mokata[...]"`. A pinned
  uv tool install is said, and the command reinstalls without the pin;
- after a successful run, **`mokata update --finish` with the new mokata**: it refreshes the
  commands and skills vendored into `.claude/` and re-wires (`setup claude`) only if the wiring
  is not what the new version writes.

Your yes (or `--yes`) answers that one question. On **Windows** mokata's files are locked
while it runs, so the command runs from a small detached updater (no console window) the moment
this command exits; the next `mokata` command (or `mokata ide`) reports "updated to X" or the
error and the command to run by hand. If a Claude Code session is using mokata's MCP server,
close it first — it holds mokata's files too.

`--check` prints the plan and runs nothing; `--offline` does the same without asking the release
feed. When the feed is unreachable it says so and prints the command instead of running it. A
source checkout gets `git pull`; the plugin gets Claude Code's `/plugin` steps. With nothing
newer but vendored commands/skills that differ from this mokata, it offers to refresh just those.
The IDE health panel's "Update now" runs the same plan. Full runbook:
[Which setup command do I need?](../how-to/which-setup-command.md#upgrading-mokata)

### `mokata govern [--open] [--live] [--once]`
Write a **self-contained, clickable local HTML view of the governed state** — the same
engine/constraints as `mokata watch` (inline CSS, no network/server/assets, under
gitignored `.mokata/temp_local/`). It shows: the **"what changed since last session" diff**
(new/changed memory, new rules, and the gate decisions made since the last session baseline),
the **always-on rules & guardrails** (with line-budget usage), **memory grouped by kind** (rule
/ guardrail / best-practice / context / reference / decision — each item with subject, value,
and provenance), the **read/write ratio + memory-health nudge**, and any **pending self-healing
proposals**. Each item shows its manage command (`mokata memory edit "<subject>"`) —
the dashboard itself performs no write. `--open` opens it in your browser. `--live` auto-refreshes
(re-writes on a 2s interval + a self meta-refresh; Ctrl-C to stop); `--once` forces a single static snapshot. Degrades clean (no
memory → a friendly empty state; first session → "no prior snapshot to compare yet").
