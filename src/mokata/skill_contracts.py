"""SK.S1 — per-skill Contracts, grounded in the boundary→gate integrity map.

Every mokata skill announces a `## Contract` (CAN / MUST NOT / DEPENDS ON) so its boundaries
are legible instead of buried in prose. The load-bearing rule of this module: **a Contract
clause may cite a gate ONLY if that gate is a real, executable enforcement point** (a `GateRef`
with ``backed=True`` in :data:`GATES`). A boundary that no code enforces is stated as *advisory*,
never as a gate — so a Contract can never claim an enforcement that doesn't exist.

This module is the SINGLE SOURCE the shipped SKILL.md Contract blocks render from (via
:func:`render_contract_md`, injected by ``agent_skills.render_skill_md``) AND the source the
``⛭`` activation line reads its per-skill gate one-liner from (``progress.active_skill_line``).
The mapping is authored to match the gate-integrity map exactly; the SK.S1 parity guard re-derives
and compares so the two can't drift.

Clean-room: mokata's own words; no external framework imported.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .claims import GROUNDING, SK_SCAN


# --------------------------------------------------------------- the gate registry
@dataclass(frozen=True)
class GateRef:
    """One enforcement point. ``backed=True`` means it is an executable gate (a Contract clause
    may cite it); ``backed=False`` is a protocol boundary (advisory — never cited as a gate)."""

    id: str
    one_line: str                    # what it enforces, one line
    enforcement_point: str = ""      # the module that implements it (empty for advisory)
    backed: bool = True


# The REAL, executable gates (Part 1 of the SK.S1 map). Enforcement-point paths are asserted to
# exist by the parity guard, so this table can't cite a module that was moved/removed.
GATES: Dict[str, GateRef] = {
    "write-gate": GateRef(
        "write-gate",
        # 0.0.30 A (D27): the claim is the one `claims.SK_SCAN` states, word for word. It covers MCP write
        # proposals only: the record tools write directly and the CLI's `--yes` path is not staged (the
        # trust page lists both, and the Grounding line links it).
        SK_SCAN,
        "src/mokata/govern/gate.py"),
    "secret-guard": GateRef(
        "secret-guard",
        "a write that reaches mokata's write gate or the Claude Code `secret-guard` hook with a "
        "credential in it is blocked, and approving it does not lift the block",
        "src/mokata/govern/secrets.py"),
    "spec-persisted": GateRef(
        "spec-persisted",
        "during an active run in Claude Code, native code and test edits are blocked until a saved "
        "spec with at least one acceptance criterion exists",
        "src/mokata/engine/spec_gate.py"),
    "completeness": GateRef(
        "completeness",
        "`spec_emit` refuses a spec until every acceptance criterion maps to a test",
        "src/mokata/engine/completeness.py"),
    "no-code-without-failing-test": GateRef(
        "no-code-without-failing-test",
        "during an active run in Claude Code, native implementation edits are blocked until a "
        "failing (RED) test is on record",
        "src/mokata/govern/tdd.py"),
    "deviation": GateRef(
        "deviation",
        "a plan change is shown as what, why and options, and the request and the decision go on "
        "the audit ledger",
        "src/mokata/govern/deviation.py"),
    "hard-rule": GateRef(
        "hard-rule",
        "a hard governance rule in scope blocks the write, and there is no runtime override",
        "src/mokata/govern/enforce.py"),
    # `approach-approval` was advisory until PH-GATE.S0 (doc 76 FU-1): the SI.1 gate hook now
    # ENFORCES the brainstorm boundary — a native implementation write with a run registered but no
    # approach approved exits 2 (`gate_hook.GATE_PHASE`). It is a backed gate now, so the brainstorm
    # Contract may cite it.
    "approach-approval": GateRef(
        "approach-approval",
        "during an active run in Claude Code, native implementation edits are blocked until "
        "exactly one approach is approved",
        "src/mokata/gate_hook.py"),
    # `self-protect` is LAYER 0 of `WriteGate.submit` (`govern/gate.py`), running ahead of the trust
    # dial, the secret scan and the human gate, and it is layer 1 of the gate-guard PreToolUse hook
    # (`hook_cli.gate_guard_main`) where it keys on the TARGET PATH alone — so it runs before
    # `find_mokata_root` and before every run-state gate. A gate that runs FIRST on every durable
    # write is backed by any definition; doc 85 §4 has listed it since 2026-07-26 and this table
    # simply did not have the row. SECURITY-class: non-overridable, no P14 escape, no env switch.
    # Added 0.0.17 stage 5 — its reachability was measured REACHABLE by `tests/_gatereach.py`.
    "self-protect": GateRef(
        "self-protect",
        "a write into an installed package tree, mokata's own install, or outside the workspace "
        "root is refused, and approving it does not lift the refusal",
        "src/mokata/selfprotect.py"),
    # `git-control` (0.0.30 F4, `GIT-CONTROL-UNDOCUMENTED`; Jas J12, 15 → 16): lane 1a of the
    # gate-guard PreToolUse hook (`hook_cli.gate_guard_main` → `git_control.hits` / `refusal`). An
    # agent's write into a git hooks directory or a git config file is refused unless a person
    # approved exactly that write (`mokata approve <id>`); the refusal proposes it so the id is real.
    "git-control": GateRef(
        "git-control",
        "an agent's write to git hooks or git config waits for a person's approval of that exact "
        "write",
        "src/mokata/git_control.py"),
    # --- 0.0.25 Lane D2: the frontend/backend DOMAIN gates. Each is RUN by `mokata gate check <id>`
    # (`govern/domain_gates.py:run_domain_gate`), exits non-zero on a violation, reports NOT
    # CONFIGURED (exit 3, never a pass) when the repo is not set up for it, and has a detection
    # fixture in `tests/test_d2_domain_gates.py` proving it fires on a bad sample and passes a good
    # one. The two mokata-owned checks are stdlib; the four tool-backed ones propagate the tool's
    # exit code, whose semantics were verified against the real tools when this was built.
    "dep-cooldown": GateRef(
        "dep-cooldown",
        "a JS project's package manager enforces a release-age cooldown, and no dependency is a "
        "git/URL spec that bypasses it",
        "src/mokata/govern/domain_gates.py"),
    "route-guarded": GateRef(
        "route-guarded",
        "every NestJS route handler has a guard attached or is explicitly @Public() — attachment "
        "only; whether the guard's policy is right stays a human review",
        "src/mokata/govern/domain_gates.py"),
    "bundle-budget": GateRef(
        "bundle-budget",
        "no built asset exceeds its declared size-limit / lhci budget",
        "src/mokata/govern/domain_gates.py"),
    "react-lint": GateRef(
        "react-lint",
        "eslint with eslint-plugin-react-hooks recommended reports zero errors and zero warnings",
        "src/mokata/govern/domain_gates.py"),
    "bundle-secret-scan": GateRef(
        "bundle-secret-scan",
        "no credential appears in built output (gitleaks over dist/build/out/.next/static)",
        "src/mokata/govern/domain_gates.py"),
    "dep-vulnerability": GateRef(
        "dep-vulnerability",
        "no high/critical advisory against the npm lockfile (npm audit); the osv-scanner route "
        "for other lockfiles is advisory",
        "src/mokata/govern/domain_gates.py"),
    # --- advisory protocol boundaries (backed=False): headline-gate copy only, never cited ---
    # `render-regression` (Lane D2): no off-the-shelf tool exits non-zero on a render-count
    # regression, so it is a review boundary. No Contract may cite it (pinned by test_d2).
    "render-regression": GateRef(
        "render-regression",
        "a change does not regress render counts or durations — a review boundary, not a check "
        "that runs",
        "", backed=False),
    # `ship-readiness` was BACKED until 0.0.17 stage 5, and the demotion is the honest state, not a
    # loss of function. REVIEW-FIX.R3 deleted `check_ship_readiness` and moved the review truth to
    # `progress_events.ship_review_gate`, leaving this entry naming the "landing-decision half" of
    # `engine/ship.py`. Stage 4's reachability derivation then showed that half has NO CONSUMER
    # EITHER: nothing in the package so much as imports `engine/ship.py` (a certified zero, not a
    # resolver shadow). There is no `mokata ship` subcommand and no `ship` MCP tool, because `ship`
    # is an agent-facing SKILL — so "record the finish" is prose an agent follows, not code a
    # surface runs. `backed=True` means "an executable gate a Contract clause may cite", and
    # nothing executes this one.
    #   PROMOTION BACK TO BACKED REQUIRES A SURFACE THAT RUNS IT — a `mokata ship` subcommand or a
    # `ship` MCP tool reaching `engine/ship.py`. That is self-correcting: build the surface and the
    # reachability pin promotes this entry with evidence, rather than on a claim.
    #   `engine/ship.py` is NOT deleted and this is NOT a `BACKCOMPAT-SWEEP` hit: the module is the
    # landing-decision recorder the ship skill's prose depends on, and it works — it is simply not
    # reached from a production surface today.
    "ship-readiness": GateRef(
        "ship-readiness",
        "landing is not presented while tests are red, ACs are unmet, or no review verdict is "
        "recorded — an agent-facing protocol boundary, not a code gate",
        "", backed=False),
    "refinement-approval": GateRef(
        "refinement-approval",
        "the skill stops for you to approve a scoped set of refinements before it hands off to spec",
        "", backed=False),
    "red-before-green": GateRef(
        "red-before-green",
        "tests are shown FAILING (RED) before any implementation exists",
        "", backed=False),
    "spec-then-quality": GateRef(
        "spec-then-quality",
        "check the diff against the approved spec first, then quality",
        "", backed=False),
    "repro-first": GateRef(
        "repro-first",
        "reproduce the failure and capture it in a failing test before any fix",
        "", backed=False),
    "reproducer-required": GateRef(
        "reproducer-required",
        "a reproducer and a failing test come before the fix",
        "", backed=False),
    "measure-first": GateRef(
        "measure-first",
        "keep no change without a before/after measurement proving the win",
        "", backed=False),
    "finish-is-human-landed": GateRef(
        "finish-is-human-landed",
        "verify done, then the human chooses how to land it (merge, PR, keep or discard) — a "
        "protocol the skill follows",
        "", backed=False),
    "typed-capture-human-gated": GateRef(
        "typed-capture-human-gated",
        "each captured entry is typed and stored through the `remember` tool, which stages a proposal",
        "", backed=False),
    "read-only-view": GateRef(
        "read-only-view",
        "the governed-state view renders what is stored and edits nothing; a change goes through "
        "`mokata memory edit`",
        "", backed=False),
    "portable-human-gated": GateRef(
        "portable-human-gated",
        "the whole bundle is secret-scanned on push; `session_push` and `session_pull` stage a "
        "proposal and `mokata session` asks or takes `--yes`",
        "", backed=False),
    "explicit-request-only": GateRef(
        "explicit-request-only",
        "a long flow that writes directly — run on explicit request only; confirm on a dirty tree",
        "", backed=False),
    "repair-then-restart": GateRef(
        "repair-then-restart",
        "re-check and rewrite the MCP registration, then you restart Claude Code",
        "", backed=False),
    "docs-truth": GateRef(
        "docs-truth",
        "docs are cross-checked against the code; the audit writes no doc, and `--reconcile` "
        "previews the diff, then asks or takes `--yes`",
        "", backed=False),
}


# --------------------------------------------------------------- the contract model
@dataclass(frozen=True)
class Clause:
    """One MUST-NOT / DEPENDS-ON boundary. ``gate`` names a BACKED gate id when the boundary is
    code-enforced; ``None`` means advisory (prose-only). ``hard`` marks a hard dependency."""

    text: str
    gate: Optional[str] = None       # a backed GATES id, or None (advisory)
    hard: bool = False               # DEPENDS-ON hardness (unused for MUST-NOT)


@dataclass(frozen=True)
class Contract:
    skill: str
    headline_gate: str               # a GATES id (backed or advisory) — the ⛭ line announces it
    can: Tuple[str, ...]
    must_not: Tuple[Clause, ...]
    depends_on: Tuple[Clause, ...]


def _c(text: str, gate: Optional[str] = None, hard: bool = False) -> Clause:
    return Clause(text=text, gate=gate, hard=hard)


# The 16 Contracts — authored from doc 45 + the doc-76 map. Terse (P11); every gate cited is a
# backed GATES id (the parity guard asserts it), and every prose-only boundary is advisory.
CONTRACTS: Dict[str, Contract] = {
    "brainstorm": Contract(
        skill="brainstorm", headline_gate="approach-approval",
        can=(
            "converse Socratically, one question per turn",
            "query the graph, memory, and code",
            "present 2–3 grounded approaches and write the design write-up",
            "persist the approved approach",
            "checkpoint each answered turn (cheap, atomic) + each coarse milestone + the approval "
            "+ a passed gate so a crash can't lose them (the `session_save` tool records it "
            "directly, with no proposal; add `turn` for a per-turn autosave)",
        ),
        must_not=(
            _c("write or edit code"),
            _c("draft a spec or write implementation code before an approach is explicitly approved",
               "approach-approval"),
            _c("batch questions, or rewrite the immutable problem statement"),
        ),
        depends_on=(
            _c("nothing hard — graph/memory are optional (degrade to read/grep, "
               "assumptions stated)"),
        )),
    "spec": Contract(
        skill="spec", headline_gate="completeness",
        can=(
            "turn the problem into concrete, testable acceptance criteria",
            "run the completeness gate and map each AC to a test",
            "emit the spec — `spec_emit` stages a proposal and `mokata spec emit` asks or takes "
            "`--yes`: persists the run's spec AND the shared spec corpus in one commit (read it "
            "back with `spec_show`)",
        ),
        must_not=(
            _c("emit a spec that fails completeness", "completeness"),
            _c("emit durable spec output other than through `spec_emit`, which stages a proposal",
               "write-gate"),
            _c("write code or tests"),
        ),
        depends_on=(
            _c("an approved approach when a brainstorm/refine ran (read as a constraint, "
               "not required)"),
        )),
    "test": Contract(
        skill="test", headline_gate="red-before-green",
        can=(
            "write failing tests (RED) mapped 1:1 to approved ACs, against real symbols",
        ),
        must_not=(
            _c("write tests before a spec is persisted", "spec-persisted"),
            _c("write implementation, or fake RED (the RED must be on record)",
               "no-code-without-failing-test"),
            _c("invent ACs or cover behaviour the approved spec doesn't state"),
        ),
        depends_on=(
            _c("the run's persisted spec (`spec_show`) — stop and route to spec if absent",
               "spec-persisted", hard=True),
        )),
    "develop": Contract(
        skill="develop", headline_gate="no-code-without-failing-test",
        can=(
            "implement the minimum to green an existing failing test",
            "run baseline / spec-check / blast-radius queries first",
            "stage small, ordered, grounded tasks",
        ),
        must_not=(
            _c("write code without a persisted spec", "spec-persisted"),
            _c("write code without a failing test that demands it",
               "no-code-without-failing-test"),
            _c("change scope, approach, ACs, or design beyond approval", "deviation"),
            _c("fan out to subagents without an explicit per-run choice, or skip the "
               "green baseline"),
        ),
        depends_on=(
            _c("the run's persisted spec (`spec_show`)", "spec-persisted", hard=True),
            _c("a failing test", "no-code-without-failing-test", hard=True),
        )),
    "review": Contract(
        skill="review", headline_gate="spec-then-quality",
        can=(
            "read the diff and code",
            "run pass 1 against the approved spec/approach (flag unapproved divergence) "
            "then pass 2 for quality",
            "surface prioritized findings",
        ),
        must_not=(
            _c("apply fixes itself — review reports findings and edits nothing"),
            _c("pass silently on an unapproved divergence, or approve its own work "
               "(review gates ship)"),
        ),
        depends_on=(
            _c("a diff to review; the approved spec fetched with `spec_show` — optional "
               "(quality-only without one, and it says so)"),
        )),
    "refine": Contract(
        skill="refine", headline_gate="refinement-approval",
        can=(
            "deep-review existing code (user-steerable)",
            "propose prioritized refinements and HARD-GATE a scoped set",
            "hand off the approved set to spec",
        ),
        must_not=(
            _c("implement anything — its output is an approved set, not code"),
            _c("expand the approved set silently (a scope change is a plan change)",
               "deviation"),
        ),
        depends_on=(
            _c("nothing hard — graph/memory optional with a stated degrade"),
        )),
    "debug": Contract(
        skill="debug", headline_gate="repro-first",
        can=(
            "reproduce the failure, capture it in a failing test, then fix minimally",
            "root-cause from the real code via structural queries",
        ),
        must_not=(
            _c("fix before the failure is captured as a failing test",
               "no-code-without-failing-test"),
            _c("widen the fix beyond the reproduced failure, or weaken/delete the test"),
        ),
        depends_on=(
            _c("a reproducer — debug builds it first"),
        )),
    "bug": Contract(
        skill="bug", headline_gate="reproducer-required",
        can=(
            "start from the reproducer, capture it in a failing test, fix to green, "
            "leave the test as a regression guard",
        ),
        must_not=(
            _c("fix before a failing test captures the bug",
               "no-code-without-failing-test"),
            _c("widen the fix, or \"fix\" by weakening the test"),
        ),
        depends_on=(
            _c("a user-provided reproducer (hard input, not machine-checked)", hard=True),
        )),
    "optimize": Contract(
        skill="optimize", headline_gate="measure-first",
        can=(
            "measure a baseline, propose, and apply behaviour-preserving wins proven by "
            "measurement",
            "keep the suite green throughout",
        ),
        must_not=(
            _c("optimize without a before-measurement, or keep an unmeasured change"),
            _c("alter behaviour — a test change routes through the deviation gate",
               "deviation"),
        ),
        depends_on=(
            _c("a green suite and a measurable target"),
        )),
    "ship": Contract(
        skill="ship", headline_gate="finish-is-human-landed",
        can=(
            "verify done-ness (green suite vs baseline, ACs met, review recorded)",
            "summarize and PREPARE landing (stage a commit, draft PR text)",
            "record the finish and show the audit --why recap",
        ),
        must_not=(
            # These two cited `ship-readiness` as a GATE until 0.0.17 stage 5 demoted it to
            # advisory (see its entry). The BOUNDARIES are unchanged and still binding; what
            # changed is that they may no longer be announced as a code enforcement, because no
            # code enforces them. Re-cite the gate when a surface runs `engine/ship.py`.
            _c("present landing options while anything is red or unmet"),
            _c("merge, PR, push, delete, or discard without the human's explicit choice"),
        ),
        depends_on=(
            _c("completed develop+review artifacts", hard=True),
            _c("git (soft — report if absent)"),
        )),
    "onboard": Contract(
        skill="onboard", headline_gate="typed-capture-human-gated",
        can=(
            "guide capture of rules, guardrails, conventions, domain, and docs",
            "distil each into a TYPED memory entry and propose it through `remember`",
        ),
        must_not=(
            _c("store raw input verbatim, or write memory other than through `remember`, which "
               "stages a proposal", "write-gate"),
            _c("write code"),
        ),
        depends_on=(
            _c("the memory store (the product of this skill; degrades to a note)", hard=True),
        )),
    "govern": Contract(
        skill="govern", headline_gate="read-only-view",
        can=(
            "render the governed-state view (rules, memory by kind, read/write "
            "ratio, pending proposals)",
            "name the `mokata memory edit` path for a change",
        ),
        must_not=(
            _c("write anything from the view — a change goes through `mokata memory edit`"),
            _c("trigger self-healing writes"),
        ),
        depends_on=(
            _c("the govern MCP tool (degrades to the CLI)"),
        )),
    "session": Contract(
        skill="session", headline_gate="portable-human-gated",
        can=(
            "package session state into a path-free, hashed bundle",
            "push/pull via the local/postgres transports (`session_push` and `session_pull` "
            "stage a proposal), and resume",
        ),
        must_not=(
            _c("push a bundle other than through `session_push`, which stages a proposal, or "
               "`mokata session push`, which asks or takes `--yes`", "write-gate"),
            _c("include a secret in a bundle", "secret-guard"),
            _c("overwrite another machine's state unconfirmed"),
        ),
        depends_on=(
            _c(".mokata/temp_local/ state", hard=True),
            _c("transport availability (postgres DSN) — degrade to local with a note"),
        )),
    "playbook": Contract(
        skill="playbook", headline_gate="explicit-request-only",
        can=(
            "run the full v1 story end-to-end as an integration check",
        ),
        must_not=(
            _c("run implicitly — explicit user request only; or run on a dirty tree "
               "without confirmation"),
            _c("approve an MCP write proposal it makes — only your `mokata approve` does (advisory: "
               "`mokata playbook` itself commits its own test memory directly, with no proposal)"),
        ),
        depends_on=(
            _c("the full toolchain and a repo the user accepts test writes in"),
        )),
    "docsync": Contract(
        skill="docsync", headline_gate="docs-truth",
        can=(
            "audit a doc (or sweep + drift-detect the docs) against the code — the audit edits no doc",
            "cross-reference claims: skill counts, command names, install/getting-started "
            "path, version examples, symbols/config keys (via graph + memory)",
            "propose reconcile edits and PREVIEW the diff",
            "write reconcile edits (`--reconcile` previews the diff, then asks or takes `--yes`)",
        ),
        must_not=(
            _c("apply a doc edit without showing the diff first"),
            _c("edit code, or invent a fix it cannot ground in the code"),
            _c("silently pass a stale claim — a discrepancy is a finding, never a quiet skip"),
        ),
        depends_on=(
            _c("a doc to audit (a path) or the doc tree to sweep"),
            _c("the code facts — curated-skills registry, CLI parser, version (the "
               "graph/memory sharpen the symbol + config checks, never required)"),
        )),
    "mcp-repair": Contract(
        skill="mcp-repair", headline_gate="repair-then-restart",
        can=(
            "re-check the MCP server registration, rewrite it, and name the one step left "
            "(restart Claude Code)",
        ),
        must_not=(
            _c("do first-time setup or initial installation (use /mokata:setup)"),
            _c("rewrite the Claude Code registration other than with `mokata mcp install`, which "
               "writes directly: it neither asks nor takes `--yes`, so say what you are about to "
               "write first"),
        ),
        depends_on=(
            _c("an already-installed mokata (this is repair, not install)"),
        )),
}


# --------------------------------------------------------------- rendering + validation
def headline_gate_line(skill: str) -> str:
    """The one-line gate the `⛭` activation line announces for `skill`. Single source for the
    activation line's `gate:` copy (read by ``progress.active_skill_line``)."""
    return GATES[CONTRACTS[skill].headline_gate].one_line


def _clause_tag(clause: Clause) -> str:
    """`(gate: <id>)` for a backed clause, `(advisory)` for a prose-only one. Fails loudly if a
    clause ever cites a non-backed/unknown gate id — the invariant this module guarantees."""
    if clause.gate is None:
        return "(advisory)"
    ref = GATES.get(clause.gate)
    if ref is None or not ref.backed:
        raise ValueError(
            f"contract clause cites gate '{clause.gate}' which is not a backed enforcement "
            f"point — a Contract may never claim an enforcement that doesn't exist")
    return f"(gate: {clause.gate})"


def render_contract_md(skill: str) -> str:
    """Render the `## Contract` block for `skill` from :data:`CONTRACTS`. Deterministic — the
    parity/drift guard re-renders and compares byte-for-byte to the shipped SKILL.md."""
    c = CONTRACTS[skill]
    lines: List[str] = ["## Contract", ""]
    lines.append("**CAN**")
    for item in c.can:
        lines.append(f"- {item}")
    lines.append("")
    lines.append("**MUST NOT**")
    for cl in c.must_not:
        lines.append(f"- {cl.text} {_clause_tag(cl)}")
    lines.append("")
    lines.append("**DEPENDS ON**")
    for cl in c.depends_on:
        hard = " **(hard)**" if cl.hard else ""
        lines.append(f"- {cl.text}{hard} {_clause_tag(cl)}")
    lines.append("")
    lines.append(GROUNDING + gate_enforcement_note(skill))
    return "\n".join(lines)


def gate_enforcement_note(skill: str) -> str:
    """What each gate this skill's Contract cites actually enforces, from :data:`GATES` — the one place
    that wording lives, so no skill types it. Empty when the Contract cites no gate. A leading space
    makes it a continuation of the Grounding line."""
    c = CONTRACTS[skill]
    return gate_note([cl.gate for cl in list(c.must_not) + list(c.depends_on)])


def gate_note(gate_ids: List[Optional[str]]) -> str:
    """The note for a list of cited gate ids (``None`` = advisory, skipped; repeats collapse). The
    hand-authored domain SKILL.md files take their footer from this too, so no file types it."""
    ids: List[str] = []
    for g in gate_ids:
        if g is not None and g not in ids:
            ids.append(g)
    if not ids:
        return ""
    return ". Gates cited above: " + "; ".join(f"`{i}` — {GATES[i].one_line}" for i in ids) + "."


def cited_gate_ids() -> List[str]:
    """Every gate id cited by any Contract clause (deduped, sorted) — what the invariant checks."""
    ids = set()
    for c in CONTRACTS.values():
        for cl in list(c.must_not) + list(c.depends_on):
            if cl.gate is not None:
                ids.add(cl.gate)
    return sorted(ids)


def unbacked_citations() -> List[Tuple[str, str]]:
    """`(skill, gate_id)` for any clause that cites a gate that is missing or not backed. Empty
    list == the invariant holds (no Contract claims an enforcement the map didn't back)."""
    bad: List[Tuple[str, str]] = []
    for skill, c in CONTRACTS.items():
        for cl in list(c.must_not) + list(c.depends_on):
            if cl.gate is not None:
                ref = GATES.get(cl.gate)
                if ref is None or not ref.backed:
                    bad.append((skill, cl.gate))
    return bad


def prose_only_headline_skills() -> List[str]:
    """Skills whose HEADLINE gate is advisory (prose-only) — surfaced for the SK.S1 report so the
    flags in doc 76 stay honest (these announce a protocol HARD-GATE, not a code gate)."""
    return sorted(s for s, c in CONTRACTS.items() if not GATES[c.headline_gate].backed)
