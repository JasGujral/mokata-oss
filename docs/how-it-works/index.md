# How mokata works (architecture)

This is the developer's map of mokata: what the moving parts are, how they fit together, and
where the guarantees come from. If the [concepts](../concepts/pipeline.md) section explains each
subsystem on its own, this section explains the **whole machine** — and it goes deep on the two
layers that make mokata more than a prompt pack: the [skills layer](skills-and-gates.md) and the
[domain-skills layer](domain-skills.md) that attaches technology knowledge to the pipeline.

Everything here describes what actually ships and runs today. Nothing on this page is roadmap.

## The one idea

A code assistant *advises*. mokata **governs, remembers, and audits** — it wraps the advice in a
pipeline with its own gates, a memory that outlives the session, and a ledger that
records gate decisions.

That single idea shows up in every subsystem below: the pipeline's skills are written not to emit a spec without an
approved approach, implement without a failing test, or land without a passing review (the hooks enforce the middle one in Claude Code);
memory surfaces a stale or conflicting fact as a proposal instead of rewriting it; and the MCP tools that
write stage a proposal for your approval (your agent's own code edits are blocked by the run-state
gates instead, during a run in Claude Code). [what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt) has the exact lists.

## The layers

<!-- mokata:gates backed -->
<!-- The diagram's gate row is a backed-gates roster, so the guard grades this whole block:
     no gate id may appear anywhere in the layer diagram unless it is backed in the registry.
     See tests/test_public_counts_guard.py. -->
```
        you  +  Claude Code (the harness)
        │
        ▼
┌───────────────────────────────────────────────────────────────┐
│  SKILLS  — 14 pipeline/capability skills + 11 domain skills    │
│  each carries a Contract and a ⛭ activation line; each maps    │
│  to a REAL gate below (not prose)                              │
├───────────────────────────────────────────────────────────────┤
│  PIPELINE — brainstorm → spec → test → develop → review → ship │
│  backed gates: approach-approval · completeness · spec-persisted│
│  · no-code-without-failing-test · deviation · hard-rule ·      │
│  self-protect · write-gate · secret-guard · git-control ·      │
│  small-route                                                   │
│  domain (mokata gate check): dep-cooldown · route-guarded ·    │
│  bundle-budget · react-lint · bundle-secret-scan ·             │
│  dep-vulnerability                                             │
├───────────────────────────────────────────────────────────────┤
│  KNOWLEDGE graph   │  MEMORY engine (local + team scopes)      │
│  structural facts  │  typed, precedence-resolved  │
├───────────────────────────────────────────────────────────────┤
│  GOVERN — WriteGate (secret-scan → approval → audit ledger)     │
├───────────────────────────────────────────────────────────────┤
│  HOOKS — SessionStart briefing · secret-guard (security, hard) │
│  · gate-guard (run-state gates, P14-overridable) + MCP tools   │
└───────────────────────────────────────────────────────────────┘
```
<!-- /mokata:gates -->

Each box is a link into the deep-dive. The rest of this page walks them in order.

## 1. The pipeline & its gates

mokata's engine is a phased pipeline with **gates that must hold before a run proceeds**. The
developer-facing arc is `brainstorm → spec → test → develop → review → ship`; under `spec`, a
7-phase spec engine (`brainstorm → analysis → strawman → pre_mortem → probes → completeness_gate
→ emit`) turns an approved approach into testable acceptance criteria.

The backed gates are code. There are **17 backed gates** — each names the module that
enforces it, and each is a `skill_contracts.GATES` row carrying `backed=True`:

<!-- mokata:gates backed -->

| Gate | Where | Blocks on |
|---|---|---|
| `approach-approval` | brainstorm | no approach explicitly approved |
| `completeness` | spec | any acceptance criterion with no mapped test (or an empty spec) |
| `spec-persisted` | before develop/test | no saved spec with ≥1 acceptance criterion |
| `no-code-without-failing-test` | test → develop | implementing before a recorded RED test exists |
| `deviation` | spec/refine/develop | a change that would break a saved spec or recorded decision |
| `small-route` | spec emit/amend, ship | a spec sent on the small route whose whole change is not within 3 existing files and 40 lines, or a ship whose diff is not the one the review measured |
| `hard-rule` | any phase | an in-scope hard governance rule (fail-closed, no runtime override) |
| `write-gate` | emit, ship, memory, config | an un-approved durable write |
| `dep-cooldown` | `mokata gate check` (JS/TS repos) | no package-manager release-age cooldown, or a git/URL dependency that bypasses it |
| `route-guarded` | `mokata gate check` (NestJS) | a route handler with no guard attached and no explicit `@Public()` — attachment only; the guard's policy stays a human review |
| `bundle-budget` | `mokata gate check` (size-limit / `lhci assert`) | an asset over its declared budget |
| `react-lint` | `mokata gate check` (eslint + react-hooks) | any eslint error or warning |
| `bundle-secret-scan` | `mokata gate check` (gitleaks) | a credential in built output |
| `dep-vulnerability` | `mokata gate check` (`npm audit`) | a high/critical advisory against the npm lockfile |
| `secret-guard` | emit, ship, memory, config | a secret in the payload |
| `self-protect` | any write, before every other gate | a write to an installed package tree, to mokata's own install, or outside your workspace |
| `git-control` | any agent write (the gate-guard hook) | a write to a git hooks directory or a git config file that you have not approved (`mokata approve <id>`) |

<!-- /mokata:gates -->

The [gate-guard hook](skills-and-gates.md#the-gate-guard-the-gates-enforced-on-native-edits) (§7)
holds the run-state gates *outside* mokata's own tools, on the harness's native `Write`/`Edit`:

<!-- mokata:claim:RUN-GATES:start -->The four run-state gates (`approach-approval`, `no-code-without-failing-test`, `spec-persisted` and `spec-scope`) block the agent's own code edits in Claude Code, while a run is active and the hooks are wired, and enforce nothing in any other harness. What Claude Code hooks enforce, and when: [mokata.ai/security](https://mokata.ai/security/#what-claude-code-hooks-enforce-and-when).<!-- mokata:claim:RUN-GATES:end -->

That is what makes them structural rather than advisory. Note that this is **not** "four of the
nine": three of them are in the table above, and `spec-scope` is a run-state gate the hook
enforces without being a Contract-citable one. The hook lane and the backed set are two
overlapping sets, so the honest phrasing is *the hook stops 6 things* — those four, the
`fix-breaker` loop gate (three failed fixes at one failure block the fourth), plus `self-protect`,
which runs ahead of all of them — never *6 of the 9*.

Everything else a skill states as its headline (`ship-readiness`, demoted to advisory in 0.0.17
because nothing in the package executes it, `red-before-green`, `spec-then-quality`,
`measure-first`, …) is an **advisory protocol boundary**, labelled as such in the code rather than
dressed up as enforcement. The boundary still binds the skill; it is just not a claim that code
stops you.

You can run the whole thing (`mokata playbook`), enter a slice (`mokata enter <phase>`), or run
one skill standalone (`mokata run <skill>`) — the gates apply either way. Full detail:
[Pipeline & gates](../concepts/pipeline.md).

## 2. The skills layer

Every mokata capability is a **skill**: a `SKILL.md` Claude Code can auto-engage from its
description, backed by the identical protocol the `/<name>` command runs. There are two
groups — the **14 pipeline/capability skills** (the registry `mokata skills` prints) and the
**11 domain skills** below, for **25 in total**.

What makes a mokata skill more than a prompt:

- a **Contract** (CAN / MUST NOT / DEPENDS ON) whose boundaries map to a real gate in the table
  above — a Contract cites enforcement only for a backed gate;
- a single-sourced **`⛭ mokata <skill> active — gate: …`** activation line, so the statusline,
  the in-chat banner, and `mokata progress` agree on which skill is running;
- **anti-rationalization** and a **verification** checkbox gate, so a skill can't talk itself past
  its own discipline.

Deep-dive: [The skills layer & gate map](skills-and-gates.md).

## 3. The domain-skills layer

The **11 domain skills** — API, security, performance, frontend-a11y, browser-testing, CI/CD, git,
deprecation, docs/ADR, and the React / NestJS packs — carry the technology knowledge the pipeline skills don't; the shipping, frontend-perf and frontend-security domains load as references of `ship`, `performance` and `security`.
The point is *native integration*: each domain **attaches to the phase where it applies and feeds
the gate that already runs there**, rather than sitting beside the pipeline as advice.

A domain is selected from the **graph surface an approach touches** (not keyword-matched from the
prompt), persisted into the spec as a first-class constraint, and then engaged by exactly the
phases that constraint names. This is the layer that turns "the repo advises" into "mokata
governs + remembers + audits."

Deep-dive: [The domain-skills layer](domain-skills.md).

## 4. The knowledge graph

The knowledge layer gives every phase **structural facts about the codebase** — what calls what,
what a change's blast-radius is, where a symbol is defined. Brainstorm grounds an approach in it,
develop pulls it JIT for the symbols in play, review reads it for the architecture axis, and the
domain classifier derives the domains-in-play from it. The layer answers structurally from an
**embedded, zero-dependency stdlib-AST floor** out of the box, and lets you adopt an external
graph (`code-review-graph` / `serena`) for cross-language precision. `graph.required` is on
by default: mokata refuses to present a *degraded* (grep-floor) blast radius as decision input
unless you accept it (`--allow-degraded`, ledgered). See
[Knowledge layer](../concepts/knowledge.md).

## 5. The memory engine & scopes

Memory is mokata's **persistent, typed store** of decisions, guardrails, conventions, and context
— captured through the guided `mokata onboard`; its writes are listed in [what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt). It has two scopes:

- **local** (the default): byte-identical, uncached, no scope filtering — everything stays on your
  machine;
- **team**: point a whole team's mokata at one Postgres DSN and everyone reads/writes the same
  store live, with an access policy derived from `settings.access.grants` and a **precedence engine** that resolves conflicting
  scoped items to a single winner per subject (so two teammates' contradictory rules never both
  inject).

Local mode is untouched by any team feature. See [Memory](../concepts/memory.md) and
[Team mode](#8-team-mode).

## 6. Govern — the write gate

An emitted spec, a memory item, a config change and a docsync reconcile go through the
**WriteGate**: secret-scan → approval → append to the **audit ledger**. For a write driven from
inside the harness through a staging MCP tool, that approval is **minted by you out-of-band**
(`mokata approve <proposal-id>`, in your own terminal, with your approval passphrase). A few record
tools write directly, and a CLI write asks at a terminal or takes `--yes`: the exact lists are in
[what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt). `mokata govern` and `mokata audit` replay what was recorded. See
[Governance & audit](../concepts/governance.md).

## 7. Hooks & MCP — the harness surface

mokata integrates with Claude Code through two harness surfaces:

- **Hooks.** A **SessionStart** hook injects a sub-2k-token briefing (the always-on rules + a
  one-line resume pointer) when you open a repo. Two **PreToolUse** hooks then run synchronously on
  the harness's own file-mutation tools and **block on exit code 2**: the **secret-guard** (a
  *security* block — `Write`/`Edit`/`MultiEdit`/`Bash`, not covered by `gate override`) and the **gate-guard**
  (a *methodology* block — `Write`/`Edit`/`MultiEdit`/`NotebookEdit`/`Bash` and others, holding the run-state gates,
  overridable with `mokata gate override` (except a changed approved plan and writes to installed code), which needs your approval passphrase and is ledgered). Sync hooks block; async hooks only
  observe. `mokata setup` writes the hook wiring with an absolute entry-point path so it resolves
  even under a GUI-launched minimal PATH, and `--no-hooks` skips it cleanly. **Claude Code is the
  only harness that declares the `hooks` capability.** Deep-dive:
  [the gate-guard](skills-and-gates.md#the-gate-guard-the-gates-enforced-on-native-edits).
- **MCP.** mokata's `mokata-mcp` server exposes **74 tools** — **47 read** (`progress`, `lanes`,
  `govern`, `query`, …) and **27 write** — so the pipeline's state and the
  graph are reachable from inside the harness without leaving the chat. The write tools that stage a proposal return a `proposal_id` and commit nothing until you
  approve it with `mokata approve <id>` (bare `mokata approve` lists what is awaiting one); a few
  record tools write directly (see [what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt)). See
  [Command surfaces (CLI ↔ slash ↔ MCP)](../reference/command-surfaces.md).

## 8. Team mode

Team mode is memory + audit made **shared**: one Postgres-backed store, a real
run-identity stamped on every write, an access policy derived from `settings.access.grants`, a
precedence engine that resolves conflicts, and a shared activity log. It is **opt-in**: a team Postgres is only reached once you wire a DSN, and local mode stays byte-identical.
Operational guides: [Team setup](../how-to/team-setup.md) and
[Team audit](../how-to/team-audit.md).

## 9. docsync — keeping the docs true to the code

The docs you're reading are themselves governed. **docsync** (`mokata docsync`) audits the public
docs against the live code — command names, skill counts, install path, version examples, symbols
— and can **reconcile** drift through the WriteGate, which asks first. It auto-fires when a change
touches a symbol a doc references, and it backs brainstorm's doc-freshness check. Deep-dive:
[docsync](docsync.md).

## Where to go next

- Ground yourself in the flow: [Pipeline & gates](../concepts/pipeline.md).
- Understand the two skills layers: [Skills & gate map](skills-and-gates.md) →
  [Domain skills](domain-skills.md).
- See the guarantees: [Governance & audit](../concepts/governance.md).
- Get it running: [Get started](../getting-started.md) (the two-command plugin, or
  `pipx install mokata` → `mokata setup claude`).
