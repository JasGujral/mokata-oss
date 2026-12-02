# Concept: the 7-phase pipeline & gates

mokata's engine is a 7-phase pipeline. Each phase consumes the prior phase's handoff, and
several phases carry **gates** — checks that must hold before the run proceeds.

```
brainstorm → analysis → strawman → pre_mortem → probes → completeness_gate → emit
```

These are the canonical `PIPELINE_PHASES`. You can run the whole thing
(`mokata playbook`) or enter at any phase (`mokata enter <phase>`).

**Front-ends.** Two phases sit *in front of* the pipeline and hand a gated direction into
it: `brainstorm` (for a *new* problem) and `refine` (for *existing* code — review → approve
a scoped set → hand off to `spec`). Both skills stop at your approval before the spec (their HARD-GATE protocol); the completeness
gate reads whichever ran. See [refine existing code](../how-to/refine-existing-code.md).

**mokata engages brainstorm when you're exploring.** You don't have to remember to type
`/brainstorm` — the skill is *model-invocable*, so Claude Code can auto-activate it
when you're weighing options or describing a new problem before any code. You'll know it
stepped in by the banner `mokata · brainstorm (engaged)`. It's proactive, **not** intrusive:
it only *starts* the conversation — the skill's protocol still stops at your approval of an
approach before a spec, and it won't hijack a direct command or mid-implementation work. Turn it off or
make it ask first with `settings.brainstorm.auto` (`on` | `off` | `ask`, default `on`):

```bash
mokata config set settings.brainstorm.auto off    # do not auto-engage
mokata config set settings.brainstorm.auto ask     # offer first, don't dive in
```

**A long brainstorm stays on-thread (anti-drift anchor).** On longer explorations the
original ask can scroll out of view and replies start to wander. mokata holds the thread down
with two pieces of session state, re-surfaced every turn:

- an **immutable anchor** — the user's original ask/goal, captured *once* at the start. It is
  set-once and is not rewritten by a later turn or by a resume, so the thing you came to
  explore is always the reference point.
- a **compact running synthesis** — the goal, the constraints decided so far, the approaches
  on the table, and the current open question. It is updated each turn and **bounded** (a few
  short lines, hard-capped): a running state, not a transcript dump.

Each turn mokata restates the anchor + synthesis and runs a light **drift-check** — *"we're
exploring &lt;the anchor&gt; — does this still serve that?"* — and re-grounds to the anchor
when a turn strays. Resuming an in-progress brainstorm (`mokata brainstorm`) reprints this
anchor brief first, so you pick up grounded to the original goal. It's frugal/JIT (bounded, no
context dump), degrade-clean (no synthesis yet ⇒ just the anchor; no explicit anchor ⇒ the
topic), and the anchor is grounding, not approval: the protocol still waits for an explicit approval of
an approach before a spec, including after a restore.

## The phases

1. **brainstorm** — Socratic, *one question at a time*; surfaces 2–3 real approaches with
   tradeoffs; **HARD-GATE** (the skill's protocol): no spec until exactly one approach is explicitly approved.
   The approved approach is persisted to `.mokata/temp_local/state/approved_approach.json` and becomes
   a downstream constraint.
2. **analysis** — grounds the approved approach in the codebase (structural facts from the
   knowledge layer) and the answered questions; produces components/notes.
3. **strawman** — a first-cut design mapping the approach to each acceptance criterion.
4. **pre_mortem** — derives adversarial *risk probes* from the approved approach (each
   declared downside becomes a probe, plus standard failure/scale/rollback angles).
5. **probes** — checks the spec addresses each probe.
6. **completeness_gate** — the **provable-completeness blocker**: `emit` is refused until
   every acceptance criterion maps to a test (RED-before-GREEN traceability). It reads the
   brainstorm handoff so the approved approach is in view.
7. **emit** — produces durable output; `mokata spec emit` asks you to confirm (or takes `--yes`),
   and the `spec_emit` MCP tool stages a proposal.

## Gates

Three phases carry a gate (the rest are advisory):

| Phase | Gate id | Kind | Blocks on |
|---|---|---|---|
| brainstorm | `approach-approval` | human | no approved approach |
| completeness_gate | `completeness` | check | any acceptance criterion with no mapped test, a UI criterion without its state matrix (or an empty spec) |
| emit | `emit-approval` | human | un-approved durable output |

The completeness gate does not pass an empty spec or any unmapped AC. See [AC traceability](knowledge.md) and the [governance model](governance.md).

**UI criteria carry a state matrix.** A criterion about what a user sees is written as a UI
criterion — its `text` is the Given/When/Then behaviour, and `states` says what the user sees when
the element is `default`, `loading`, `empty`, `error` and `disabled` (`"n/a — why"` for a state that
cannot occur):

```json
{"id": "AC-2", "kind": "ui",
 "text": "Given a dirty form, when the user clicks Save, then the change is persisted",
 "states": {"default": "Save is enabled", "loading": "Save is disabled and a spinner shows",
            "empty": "n/a — the form always has fields", "error": "an alert names the failure",
            "disabled": "Save is greyed out and not focusable"}}
```

The completeness gate refuses a UI criterion whose matrix is missing or incomplete, and names the
missing states. A spec routed to the React web pack that states no UI criterion at all gets an
advisory, never a block.

### The run-state gates (enforced on native writes)

The three above are **phase** gates: they govern the engine as it runs. A separate, smaller set —
the **four run-state gates** — governs the *code you write between the phases*, enforced on the
harness's native `Write`/`Edit` by the **`gate-guard`** hook:

| Gate | Blocks a native write to an implementation file when… |
|---|---|
| `approach-approval` | a run is registered but **no approach is approved** — a native implementation write before an approved approach is blocked |
| `spec-persisted` | an approach is approved for this run but **no spec is emitted** |
| `no-code-without-failing-test` | the spec is emitted but **no failing test is on record** |
| `spec-scope` | the write falls **outside the spec's authorized surface**, spells a **deferred** marker, or a **spec amend is in progress** |

They fire only inside an active run; test files are always writable; ambiguity fails open; and
each is overridable with `mokata gate override <gate> --reason "<why>"` (session-scoped, needs
your approval passphrase, ledgered). The full model — including what the hook does *not* police — is in
[governance](governance.md#run-state-gates-on-native-writes-the-gate-guard-hook).

**Spec before code.** The `spec-persisted` gate is enforced **twice over**: as a
precondition on the implementation entry points (`/develop`, `/test`, and
`mokata run develop`/`test`), firing *ahead of* the test gate; and by the hook, in an active run, on a native implementation
write. The entry points block unless a saved spec with ≥1 acceptance criterion exists, and the hook blocks unless a saved spec exists (`emitted_spec__<run_id>.json` — one spec per run,
written by `emit` only after the completeness gate passes). Jump straight to
`develop` with no saved spec and mokata stops with a clear next step — *"no saved spec — draft
and emit it first (`/spec`)"* — and logs the decision. The hook half applies in Claude Code (see [what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt)).

**Scope is declared, then enforced.** When the spec is emitted it carries a machine-checkable
**scope**: the paths the work is **authorized** to touch, and the items explicitly **deferred** —
the things you agreed *not* to build, with the paths they'd live in and the literal **markers**
they'd spell in code. The markers are what catch the realistic failure: a deferred feature added
to a file that is otherwise perfectly authorized. mokata does not *infer* scope (no hook can
decide "does this diff implement a deferred feature") — it enforces exactly what was declared, and
**fails open** wherever nothing was declared: a spec with no scope section, an unreadable one, or
one that draws no map blocks nothing.

**An amend forces a phase regression.** Scope isn't a cage — it's a decision you can revisit, but
only *deliberately*. `mokata spec amend` reopens the spec, and while an amend is in flight the run
has **regressed to the `spec` phase**: `spec-scope` blocks implementation writes (test files stay writable) until the new
scope is approved. While the spec is being rewritten, code has no current plan to follow. A grown spec also **owes RED**: any new acceptance criterion must have
a *failing* test before implementation of it is licensed, so an amendment can't be used to smuggle
in unproven work. Un-wedge a run you don't want to finish amending with `mokata spec amend
--abort` (*"the run returns to its existing spec, and development writes are unblocked. Nothing
was changed."*), or take responsibility explicitly with `mokata gate override spec-scope --reason
"<why>"`.

**Don't break a saved spec by mistake.** As part of grounding, `spec`/`refine`/`develop` run a
**spec-awareness** check (Stage 37): a change is cross-checked against your **saved specs** and
**recorded decisions**, and if it would affect one, mokata surfaces it and routes it through the
deviation gate — confirm (amend/supersede) or re-plan. It's frugal (only
the touch-set, graph-expanded) and degrades cleanly (no corpus ⇒ no-op; no graph ⇒ a
lexical/file check that says so). See [governance](governance.md) and `mokata spec-check`.

**Start green, finish verified.** Before implementing, confirm a clean baseline —
`mokata baseline` reports the test suite green/red so a *new* failure is attributable to your
change (it degrades cleanly when no test command is configured — mokata does not guess one).
And the flow now **ends with `/ship`**: it verifies the work is *actually* done
(evidence over claims — green tests + every AC met + review passed; otherwise it stops and reports
what's missing), summarizes what shipped, and **lets you choose how to land it** — merge, open
a PR, keep the branch, or discard. The ship skill's protocol is to prepare a commit/branch or a PR description and to run a git
action only on your explicit confirmation, and the finish decision is recorded in the audit ledger. A run bound to a session worktree
lands through the **gated merge** (`mokata worktree test <worktree>`, then `mokata worktree merge
<worktree>`): evidence at the branch's head (the suite, the acceptance criteria, the spec legs and
the review), then your approval of exactly that merge with `mokata approve`.

## Progress & visibility — one model, many channels

<a id="run-progress-tracker"></a>

**There is ONE progress model, surfaced on whichever channel you're looking at.** A multi-phase
run's state is computed once — `progress.build_progress()` derives a **`RunProgress`** (the
ordered phases marked done / current / pending, the `[done/total]` count, and what's next) from
the persisted run-state (`pipeline_run__<id>` checkpoints), so it **can't drift** from what the
engine actually did. Everything below is a **read-only renderer** over that single source — no
second progress system, no duplicated logic:

| Channel | What it is | Ask for it |
|---|---|---|
| **run-progress block** | the compact `done/current/pending` text tracker | `mokata progress` / `progress` MCP tool |
| **native to-do widget** | the *same* run-progress in the harness's own to-do list (summary + steps) | the agent renders it; derived from `build_todo_items` |
| **stage badge** | the always-on one-line mode badge in mokata's statusLine | on by default after `mokata setup` |
| **lanes + watch** | parallel-aware terminal lanes, or the IDE's Sessions screen for the run | `mokata progress --lanes` / `mokata watch [--open]` |
| **govern "what changed"** | the read-only audit recap of what changed and why | `mokata govern` / `audit --why` |
| **resume line** | the SessionStart one-liner for where to pick up | shown automatically on reopen |

All of them are **read-only, non-authoritative renderers** — they surface run state and do not
write it or gate a run. This section is the single description of that model;
other docs point here rather than re-describing it.

### The run-progress block

The compact tracker: each phase marked **done / current / pending** with a `[done/total]` count
and what's next.

```text
mokata · run  [3/7 done]
  ✓ brainstorm        approach-approval passed
  ✓ analysis
  ✓ strawman
  ▶ pre_mortem        ← you are here
  ○ probes
  ○ completeness_gate
  ○ emit
next: probes     ·     pending: 4/7
```

Ask for it anytime with **`mokata progress`** (or the `progress` MCP tool — `--ascii` for
plain glyphs). The pipeline skills also print it at the start and end of each phase, plus a
one-line banner — `mokata · develop (running)` → `mokata · develop (done)` — so you always
know **which** part of mokata is running. With no active run it says so cleanly instead of erroring. It is a read-only view of the run
state.

### The native to-do widget (Stage 70c)

Where your harness has a **native to-do list** — a top summary line plus steps you can mark
done / in-progress / pending, like Claude Code's own to-do widget — mokata renders **the same
run-progress there**: a summary line (`mokata · run [3/7 done] — current: pre_mortem`) plus one
item per phase, and it stays in sync as each gate passes. It is **not** a separate progress
system — `progress.build_todo_items()` is a **thin projection of the same `RunProgress`** (the
items map one-for-one onto the tracker's phases: `current` → `in_progress`), so it can never
drift from the block, the badge, or the lanes.

**Honest mechanism:** mokata can't call the harness's to-do tool itself — the **agent** renders
the widget, driven by mokata's single progress instruction, and mokata supplies the derived
items (via `build_todo_items` / `mokata progress`) so the steps are never invented. Where there's
**no** native to-do surface, the same instruction falls back to printing the run-progress block
above. Degrade-clean: no active run → an empty summary and no items.

### Proactive resume surfacing (SessionStart)

You never lose your place when you step away. When you reopen a repo, mokata's **SessionStart
briefing** (the sub-2k-token context injection) says what your run owes next, in **one line**:

```text
Next step for run r-42: 2 test(s) failing at the last run 3 min ago: test_totals — `/develop` (derived 4 min ago)
```

It is the **same derivation** as `mokata suggest` (and the MCP `suggest` tool, bare `mokata` and the
IDE's next-step card): the line's command is the one `mokata suggest` gives for that run. The one
difference is by design: a gate block raised in the session you are in says "clear the block" in
that session, while `mokata suggest` from a terminal (no session) reads the same block as one in a
session that ended and says `mokata resume`.
When the next step cannot be known (a record it needs is unreadable) the line says so and points at
`mokata doctor` — it is never silence. It is absent only when nothing is owed: no run, a finished
run, or a repo that is not set up yet (the briefing offers setup instead).

Every session start gets the line, including a brand-new session. A background refresher stores the
last answer, keyed on exactly the files it was derived from (never on which session asked). When
nothing the starting session would read has changed, and no time boundary the answer depends on
(the 15-minute liveness window, the review's age limit) has passed, the briefing prints the stored
answer with its age, as in the example above. Otherwise the briefing derives it on the spot, which
fits inside the session-start time budget. There is no "check back later" line. The line stays
within the briefing's token budget and never displaces the always-on rules.

### Flow legibility — verdicts, the next step, and counters (Stage 54c)

Every run reads like a guided flow: you always know what just happened, why a gate fired, the
one thing to do next, and how far along you are. These are all **read-only/derived** — mokata
formats values the gates and run-state already produce; it does not re-derive a verdict or bump
a counter.

- **Gate-verdict legibility.** Every gate decision gets the SAME one-liner —
  `✓ <gate> passed (<detail>)` on a pass, `✗ <gate> blocked — <reason>` on a block — applied
  consistently across the completeness, spec-persisted, deviation, and write gates (a pass
  gets a one-liner too, not only a block).
- **Why-blocked + how-to-unblock.** Every block names the **single next action** that clears
  it, e.g.

  ```text
  ✗ completeness blocked — 1 acceptance criterion unmapped to any test
    → to unblock: write a test for each unmapped acceptance criterion (`/test`), then re-run the gate
  ```
- **Stage recap + next-step nudge.** When a stage finishes, mokata prints a recap and names
  the one next command: `✓ spec done — 5 ACs written. Next: \`/develop\``. **Honest
  mechanism:** Claude Code has no plugin API to pre-fill the prompt box or rebind Tab, so the
  nudge just *names* the next `/` command — it reaches you through the `/` command
  **autocomplete** (click-to-fill) and **model-invoked continuation** (Claude offers to run
  the next step so you just confirm). mokata does not claim to type for you or rebind a key.
- **In-stage progress counters.** The `[done/total]` count (e.g. `[3/7 ACs]`) is surfaced in
  the stage/gate output, derived from the run-progress view.

### The always-on stage badge (Stage 54b)

Like glancing at Claude Code's own "plan mode on" indicator, you always know **which stage
mokata is in** — without asking. mokata ships **its own Claude Code statusLine**, wired **on
by default** during `mokata setup`, that renders a one-line **mode badge** of the five
user-facing stages, each glyph-marked done (`✓`) / current (`▶`, also `›bracketed‹`) /
pending (`○`) so you see at a glance what's finished, what's live, and what's still ahead:

```text
mokata ▸ [✓brainstorm · ✓spec · ▶›develop‹ · ○review · ○ship]
mokata ▸ auth-refactor · [✓brainstorm · ▶›spec‹ · ○develop · ○review · ○ship] · 3/7
mokata ▸ [✓brainstorm · ✓spec · ▶›develop‹ · ○review · ○ship] · 2 running · 1 blocked
```

(In ASCII terminals the same distinction renders `[x]` / `[>]` / `[ ]`.)

During a parallel fan-out the badge appends a compact **agents summary** (`2 running · 1
blocked`), derived from the same lane view (Stage 54d) and omitted when the run is sequential
or has no parallel batch.

The active stage is **derived read-only** from the same run-state as the progress tracker (an
in-progress brainstorm, or the pipeline checkpoint) — `brainstorm` while exploring, `spec`
while the 7-phase engine builds the spec (with its phase counter), `develop` once the spec is
emitted. The session name (shown when present) comes straight from Claude Code's statusLine
payload. It's **deterministic**, costs the model **no tokens** (it's a status command, not
injected context), and **degrades clean**: no run → a minimal `mokata`; in a non-mokata repo
→ nothing at all; it always exits 0 and does not block the harness.

The badge is **always on** — it shows the full five-stage arc every render, marking each stage
done (`✓`) / current (`▶`, also `›bracketed‹`) / pending (`○`). It adds the extras **only when
real state exists, not invented**: the `spec` phase counter while the 7-phase engine runs,
the `develop [<done>/<total>]` task counter once a real decomposition batch is on record, and
the compact agents summary during a parallel fan-out. If none of that state exists yet, those
pieces are simply absent.

**Dial the badge down — `settings.ux.badge_verbosity`.** The badge is **opt-DOWN**, mirroring
the `settings.ux.statusline` opt-out: `full` (the default) shows everything above; `minimal`
collapses it to just the current stage. Any absent, broken, or unrecognised value reads as
`full`, so the complete picture is the default — you have to *deliberately* choose
`minimal`.

```bash
mokata config set settings.ux.badge_verbosity minimal   # collapse to just the current stage
mokata config set settings.ux.badge_verbosity full      # everything on (the default)
```

It's **opt-out**. Turn it off any time and the line goes quiet (your own
statusline, if any, keeps working):

```bash
mokata config set settings.ux.statusline false    # silence the badge
mokata unsetup claude                              # remove the statusLine wiring entirely
```

**Merge-safe.** If you already have a custom statusLine, `setup` **composes** over it (runs
yours, then appends mokata's) and stashes the original so `unsetup` restores it verbatim — it
never clobbers your line. Because Claude Code reads `statusLine` from your **settings.json**
(not from a plugin), the default-on wiring is delivered by **`mokata setup`**; pure
plugin-marketplace installs enable it by running `mokata setup` (or adding the one-line
`statusLine` themselves). The CLI equivalent for terminal use is `mokata progress`.

### Parallel-aware lanes + watching in the IDE (Stage 40, 0.0.27)

When mokata runs subagents in parallel, the progress view becomes **parallel-aware**.
`mokata progress --lanes` shows one line per concurrent lane with its state
(`running`/`done`/`blocked`/`degraded`), under the `[done/total]` phase header; a sequential
run renders as a single lane (the familiar feel). It's **derived** from the run-state plus the
execmode records the orchestrator already writes to the audit ledger — nothing new is persisted.

For the browser view, **`mokata watch --open`** opens the [`mokata ide`](../how-to/review-agent-work.md)
window on its **Sessions** screen for the current run — re-using the window already serving this
repository, never a second one. Choose what plain `mokata watch` shows with
`mokata config set settings.ux.progress {terminal|ide|both}` (default `terminal`: the lanes).
(The self-contained HTML dashboard of earlier releases was folded into the IDE in 0.0.27.)

Both are **read-only and non-authoritative** — they only *reflect* run-state + the ledger;
they do not write durable state, gate, or mutate a run, and **degrade clean** (no run →
a friendly empty view; ledger absent → a single lane). See [watch a run](../how-to/watch-a-run.md).

**Inside Claude Code (Stage 54d).** The same read-only engines are reachable *without leaving
the harness*: the **`lanes`** and **`govern`** MCP tools (both declared `read`), and the
**`/progress`** (incl. the parallel lanes), **`/watch`** (opens the IDE on Sessions) and
**`/govern`** slash commands. They reuse `build_run_lanes` / `build_governance_view` — no new
engine and no gate or project-state write of their own (`govern` writes only its HTML view under gitignored `temp_local/`). And during a fan-out the
[stage badge](#the-always-on-stage-badge-stage-54b) appends a compact agents summary — e.g.
`· 2 running · 1 blocked` — derived from the same lane view, omitted when the run is sequential
or has no parallel batch.

## Mid-pipeline entry (L2)

`mokata enter <phase> [--to <phase>]` runs a slice. The gates of the phases you run still
apply; upstream phases are not forced, and the skip is reported explicitly.

```bash
mokata enter completeness_gate        # run just the gate on a hand-written spec
mokata enter strawman --to probes     # run a slice
```

## Dry-run preview (E7)

`mokata preview` lists the planned actions, the gate at each phase, and the files each
phase *would* touch — and does not write or record a ledger entry.

```bash
mokata preview                 # whole pipeline
mokata preview --start pre_mortem --to completeness_gate
```

## Worked example

```bash
mokata init --profile standard
mokata brainstorm                 # approve one approach
mokata preview                    # see what will run + what it touches
mokata playbook                   # brainstorm → … → completeness gate → emit
mokata audit                      # every gate decision + tool call, in order
```

If a criterion has no test, the completeness gate blocks `emit` and the audit ledger
records the block — fix the mapping (write the test) and re-run.
