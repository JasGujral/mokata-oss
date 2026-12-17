---
template: home.html
title: mokata — The memory + seatbelt for your AI coding agent
description: >-
  Open-source, spec-driven TDD for Claude Code — RED before GREEN, a mandatory
  codebase graph, typed memory, and a review window for what the agent wrote.
  Apache-2.0.
hide:
  - navigation
  - toc
---

## What makes mokata different

Six things a plain coding agent does not give you. Each row names the command that proves it and
the beat of [differentiators in action](tutorials/differentiators-in-action.md) that runs it in a
fresh repo.

| # | Differentiator | Prove it | See it run |
|---|---|---|---|
| D1 | **A codebase graph, mandatory by default** — blast radius answered structurally (an embedded AST floor ships in the box), a stale graph rebuilt before it answers, a grep-grade answer refused as decision input | `mokata query callers process_payment` | [D1](tutorials/differentiators-in-action.md#d1-query-the-codebase-by-structure) |
| D2 | **Memory that heals by asking** — a contradicting decision is surfaced old → new for you to decide rather than overwriting the old one | `mokata memory` | [D2](tutorials/differentiators-in-action.md#d2-self-healing-a-contradiction-is-surfaced-for-you-to-decide) |
| D3 | **Shared with your team** — export your approved decisions and a teammate imports them (secret-scanned, deduplicated), or point the team at a Postgres you own | `mokata memory export` | [D3](tutorials/differentiators-in-action.md#d3-share-it-with-the-team-one-developers-write-seen-by-another) |
| D4 | **Your project's rules, captured once** — onboarding turns rules, guardrails and domain facts into typed memory; a later spec pulls in only what it touches | `mokata onboard` | [D4](tutorials/differentiators-in-action.md#d4-guided-capture-referenced-just-in-time-in-a-later-spec) |
| D11 | **Review what happened** — gate verdicts and approvals on a hash-chained ledger; reconstruct a run | `mokata audit` | [D11](tutorials/differentiators-in-action.md#d11-the-audit-ledger-reconstructs-the-whole-run) |
| D13 | **No telemetry** — no language model inside, no API key; [what does reach the network](security.md#what-leaves-the-machine) is listed on one page | `mokata init --profile minimal --preview` | [D13](tutorials/differentiators-in-action.md#d13-local-first-no-telemetry) |

## About mokata

mokata is an open-source framework for Claude Code that brings the strongest ideas in
AI-assisted coding into one governed engine. It brainstorms the problem with you, drafts a
spec, blocks `spec emit` until every acceptance criterion maps to a test (RED before
GREEN), and reviews the result back against the spec. Around that engine sit a codebase
graph that is **mandatory by default** (an embedded stdlib-AST floor ships in the box, so
blast radius is answered structurally rather than by grep), typed persistent memory with
in-database lexical recall and an optional consented semantic tier, active token governance,
and an audit ledger of gate decisions.
<!-- mokata:claim:TRUST-SUMMARY:start -->MCP write proposals are staged for your approval (record tools and CLI writes are not). What mokata enforces, and what it doesn't: [mokata.ai/security](https://mokata.ai/security/#what-mokata-enforces-and-what-it-doesnt).<!-- mokata:claim:TRUST-SUMMARY:end -->

<!-- mokata:claim:RUN-GATES:start -->The four run-state gates (`approach-approval`, `no-code-without-failing-test`, `spec-persisted` and `spec-scope`) block the agent's own code edits in Claude Code, while a run is active and the hooks are wired, and enforce nothing in any other harness. What Claude Code hooks enforce, and when: [mokata.ai/security](https://mokata.ai/security/#what-claude-code-hooks-enforce-and-when).<!-- mokata:claim:RUN-GATES:end --> The same hook also runs `fix-breaker` and `self-protect`. A memory item the model proposes through `remember` does not
exist until you approve it with `mokata approve`.

It keeps working when the session gets long or busy. Each Claude session is bound to its own
run, so parallel sessions do not police each other; after `/compact` the gate state is re-stated
from the record; a shell command whose write destination mokata can read meets the same gates as a native edit; and a subagent works under
a contract with a depth cap and a structured hand-back. To see what any
session actually wrote, `/mokata:review-window` opens the **review window** — a page on
your machine, with the diff of each session, any point in time, branches and PRs
([Review what your agent wrote](how-to/review-agent-work.md)).

You don't have to adopt all of it at once — `mokata init --mode seatbelt` wires just the gates
and the graph, `--mode memory` adds persistent memory, `--mode full` turns on everything.

mokata is pure Python (≥ 3.12) — the engine is stdlib-only, and the MCP SDK is its single
runtime dependency, so the MCP server works out of the box. It is Apache-2.0 under
**MoStack**, and is built clean-room (no dependency on any other framework).

**Start here → [Getting started](getting-started.md).** One install line and one setup — in your
repo run `uv tool install "mokata[full]"` (or `pipx install "mokata[full]"`),
then `mokata setup claude --mode full`, which shows one plan, asks once and ends with a tour of
your own code; restart Claude Code once so the hooks load. `setup claude` runs
`mokata init` for you on a new repo and only refreshes the wiring on an existing one. The
alternative is the Claude Code **plugin** — inside Claude Code run
`/plugin marketplace add JasGujral/mokata-oss`, then `/plugin install mokata@mostack`, then
`/mokata:setup full` (no restart; its MCP server starts through `uvx`, so `uv` must be on PATH).
Plain `pip install mokata` works too, last: inside a project venv this mixes mokata's deps into
yours — prefer the above.

## How mokata compares

Each cell below comes from the source named above its table, read on the date given there. A cell
that was not checked is left out rather than guessed.

**Against px0.** Source: [px0-ai/px0](https://github.com/px0-ai/px0) v0.1.21 (released
2026-11-06), its docs and repository, read 2026-11-16. The mokata column is this release.

| Capability | px0 | mokata |
|---|---|---|
| Diff: split / unified, intraline, image | yes | yes |
| Per-hunk stage / unstage / discard | yes (v0.1.20) | no |
| Review comments sent to the agent as a batch | yes | no |
| PR review: comment / approve / request changes / merge | yes | read |
| Forges beyond GitHub | GitLab, Gitea / Forgejo, Bitbucket Cloud | GitHub, read |
| In-browser edit; create file or folder | yes (v0.1.17) | no |
| Commit, push, pull | yes, with an AI-written commit message | no |
| Start and steer an agent from the window | yes (threads, per-turn revert) | queue context |
| Per-turn snapshot and revert | yes | snapshots, no revert action |
| Multi-repo dashboard | yes | one server per repo |
| Integrated terminal | no (requested: [#159](https://github.com/px0-ai/px0/issues/159)) | yes, opt-in |
| Windows | no (requested: [#97](https://github.com/px0-ai/px0/issues/97)) | yes |
| Spec → acceptance criterion → test → code proof | no | yes |
| Gates and approvals | no | yes |
| Audit ledger | no | yes |
| Code graph / blast radius | LSP call hierarchy | yes |
| Memory | no | yes |
| Auth on the local server | none; issues open on 2026-11-16: token leak ([#207](https://github.com/px0-ai/px0/issues/207)), DNS rebinding on GET ([#241](https://github.com/px0-ai/px0/issues/241)), symlink escape ([#186](https://github.com/px0-ai/px0/issues/186)) | token + Host + Origin + CSP + realpath containment |
| Install | one `curl` line | two in-app `/plugin` commands, then `/mokata:setup full` (needs uv) |

**Against the most-starred Claude Code workflow libraries.** Source: each repository linked below;
star counts from the GitHub API on 2026-11-16, and what each centres on from its own README, read
the same day.

| Library | Stars (2026-11-16) | What it centres on |
|---|---|---|
| [obra/superpowers](https://github.com/obra/superpowers) | 318k | A method as auto-triggering skills; one-line marketplace install |
| [github/spec-kit](https://github.com/github/spec-kit) | 150k | constitution → specify → plan → tasks → implement |
| [thedotmack/claude-mem](https://github.com/thedotmack/claude-mem) | 117k | Session memory compressed by hooks, searched in three steps |
| [Fission-AI/OpenSpec](https://github.com/Fission-AI/OpenSpec) | 75k | A spec loop: propose → apply → archive; the specs stay as the record |
| [wshobson/agents](https://github.com/wshobson/agents) | 43k | One catalog, generated for many harnesses |
| [davila7/claude-code-templates](https://github.com/davila7/claude-code-templates) | 34k | An `npx` picker plus a web catalog with previews |
| [steveyegge/beads](https://github.com/steveyegge/beads) | 29k | A task graph: `ready` lists unblocked work; claims are atomic |
| [eyaltoledano/claude-task-master](https://github.com/eyaltoledano/claude-task-master) | 28k | PRD → tasks → `next`; MCP tool sets in three tiers (7 / 15 / 36) |

mokata never calls a model itself — the brain always comes from the harness. For *why* there
are two ways to run it (and which fits your goal), see
[How mokata uses an LLM: harness vs CLI](concepts/execution-model.md).

## What's here

This site follows the [Diátaxis](https://diataxis.fr/) model:

- **[Getting started](getting-started.md)** — install and run your first pipeline in minutes.
- **Tutorials** — [**mokata catches a bad change**](tutorials/catches-a-bad-change.md): a 60-second copy-paste walkthrough — run it in your own terminal and watch the seatbelt catch a bad change; [**differentiators in action**](tutorials/differentiators-in-action.md): a runnable demo of the differentiators (graph, memory, governance — see them work); [run a story end-to-end](tutorials/run-a-story.md): a guided, learn-by-doing walkthrough.
- **How-to guides** — task recipes: [configure a profile](how-to/configure-a-profile.md),
  [choose an execution mode](concepts/execution-modes.md),
  [using and healing memory](concepts/memory.md#using-and-healing-memory),
  [write a skill](how-to/write-a-skill.md),
  [review what your agent wrote](how-to/review-agent-work.md),
  [integrate other tools](how-to/use-with-other-agents.md),
  [share and install community stacks](how-to/community-stacks.md),
  [run mokata as a team (setup & operations)](how-to/team-setup.md),
  [install the Claude Code plugin](how-to/install-mokata.md#install-the-claude-code-plugin),
  [use mokata without the plugin](how-to/use-without-plugin.md).
- **Concepts** — how each layer works: the [pipeline & gates](concepts/pipeline.md),
  [knowledge layer](concepts/knowledge.md), [memory](concepts/memory.md),
  [token governance](concepts/governance.md#token-governance),
  [execution modes](concepts/execution-modes.md),
  [governance & audit](concepts/governance.md).
- **Reference** — complete specs: [CLI](reference/cli.md),
  [manifest & configuration](reference/manifest.md), [skills catalog](reference/skills.md).
- **[Developer guide](developer-guide.md)** — architecture, dev setup, testing, contributing.

## The feature set at a glance

| Part | Area | Highlights |
|---|---|---|
| A | Spine | manifest, capability router, detection + graceful degradation, bootstrap, `init` (incl. the `--mode seatbelt\|memory\|full` on-ramp); `upgrade` refreshes the harness wiring, and **stale wiring is visible on three channels** (`doctor --wiring` exits non-zero, and works before `init`) |
| B | Knowledge | codebase graph **mandatory by default** — embedded stdlib-AST floor in the box, adopted graphs layered on top, grep beneath; a degraded blast radius is refused as decision input unless a ledgered escape is accepted; typed queries, incremental index + staleness, drift anchors |
| C | Memory | typed persistent / decision / episodic memory, self-healing (surfacing); in-database lexical recall (SQLite FTS5 + bm25, Postgres tsvector + ts_rank) with an optional consented semantic tier, `doctor` reporting which is live; **it ages** — usage signals + bi-temporal validity windows, and an over-budget scope gets a *proposed* archival sweep that closes a window rather than deleting a row; **it stays fast as it grows** — each tier nominates its shortlist in the database; summaries are *drafted* by the agent you are already talking to (no model embedded, no API key); `memory export`/`import` backs it up to `.mokata/backups/` |
| D | Engine | brainstorm → spec → test → develop → review → ship (brainstorm alone runs 7 phases); provable completeness gate, AC-mapper, pre-mortem, prior-art step, spec-compliance, dry-run; a deferred item needs a re-gated `spec amend` before it can be built |
| E | TDD & execution | RED-before-GREEN, model routing, bug/debug/optimize engines, execution-mode selector; each Claude session works in **its own git worktree** by default (`settings.sessions.worktree: always`; `off` keeps it in the main checkout), and `worktree list` joins your worktrees against their sessions with a staleness verdict per row; `worktree clean` and `worktree remove` tidy them; `worktree merge` stages a proposal to land one — the full suite and the review green at the branch's head, then your approval of exactly that merge |
| F | Token governance | tracker, JIT retrieval, handback caps, output density, budget, cache-stable prefixes |
| G | Rules & governance | 4-tier rules, taxonomy, sync/async hooks, Karpathy gates, rule-learning, skill authoring |
| I | Safety & audit | secret protection, single-use approvals, **17 backed gates (six of them frontend/backend domain gates run by `mokata gate check`) — and the hook stops 6 things on your agent's native writes in Claude Code** (`self-protect`, the four run-state gates and the `fix-breaker`), audit ledger, lethal-trifecta gate, revert, resume |
| J | Distribution | cross-harness boundary, shareable stack manifests, portable sessions (transport derived from the repo's mode); `release-notes-check` **refuses the cut** when the notes announce a different version than the tag, or quietly drop a fact the changelog declared as a known limitation |
| K | Config | per-layer/tool toggles, profiles, committed config, trust dial, doctor (incl. the DSN deep-check and retrieval-stack line), reset |
| L | Composability | standalone commands, mid-pipeline entry, direct skills, catalog, chaining, suggestions |
| M | MCP surface | 74 tools (47 read · 27 write), every call answers within its budget (a long one says `running` and a same-argument re-call joins it), typed annotations, structured `response_format`, cursor pagination, and a loud `AWAITING APPROVAL` head so waiting on a human reads as a wait, not a hang |
| + | Sessions & subagents | each Claude session bound to its own run (parallel-safe); the gate state re-anchored after compaction; one context budget; subagent contracts (read-only, depth, a structured hand-back); shell writes meet the same gates as native edits; session notes drafted from the record, which become memory only when you accept them |
| + | Review window | `mokata ide` + `/mokata:review-window` — a localhost page (what it can write is listed in its own note): what each session wrote, the diff at any point in time from mokata's own write snapshots, the live tree, branch compare and GitHub PRs by URL; re-focuses on the asking session; split or unified diffs with intra-line marks, image diff, themes (incl. two high-contrast), Copy with Context and Find Usages, the Proof screen ([AC → test → code](how-to/review-agent-work.md#see-the-proof-ac-test-code-review-proof)), next-step hints (`mokata suggest`) and a cited change explainer (`mokata explain`); `--demo` sample data ([guide](how-to/review-agent-work.md)) |

Counts in the box today: **25 Agent Skills** (14 curated + 11 domain) · **40 slash commands** ·
**73 CLI subcommands** · **74 MCP tools** · **17 backed gates** · **1 runtime dependency**.

Published docs: <https://mokata.ai/> · Source & issues:
<https://github.com/JasGujral/mokata-oss>.
