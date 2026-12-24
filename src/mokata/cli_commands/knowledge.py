"""brainstorm / onboard / query / spec-check / ci-check — capture typed project knowledge, query the graph, and check changes against the specs."""
from __future__ import annotations

from .. import git_parse
from ._common import add_command

import argparse
import sys
from typing import Optional

from ._common import (
    ground,
    load_approved_approach,
    render_launch,
    ConfigError,
    Surface,
    AuditLedger,
    QUERY_KINDS,
    KnowledgeLayer,
    ManifestError,
    MemoryStore,
    get_skill,
    render_skill,
    _load_surface,
)


def cmd_brainstorm(args: argparse.Namespace) -> int:
    surface = _load_surface(args.path)
    if args.status:
        handoff = load_approved_approach(surface.state)
        if handoff is None:
            print("brainstorm: no approved approach persisted yet.")
        else:
            print(
                f"brainstorm: approved approach '{handoff.approach.name}' for topic "
                f"'{handoff.topic}' (by {handoff.approver} at {handoff.approved_at})."
            )
        return 0
    # Stage 50 — resume a saved IN-PROGRESS brainstorm if one exists (left mid-stream). The
    # HARD-GATE still holds: this only re-hydrates exploration; nothing is approved by resuming.
    from ..brainstorm import build_anchor_brief, restore_brainstorm_progress
    wip = restore_brainstorm_progress(surface.state)
    if wip is not None and not wip.approved:
        print(f"mokata brainstorm: resuming in-progress brainstorm for '{wip.topic}' — "
              f"{len(wip.answered_questions)} answered question(s), {len(wip.approaches)} "
              f"approach(es) on the table; NOT yet approved (the spec stays HARD-GATED).\n")
        # Stage 54g — re-surface the immutable anchor + compact synthesis so the resumed
        # brainstorm picks up grounded to the original ask, not just wherever it left off.
        sys.stdout.write(build_anchor_brief(wip))
        sys.stdout.write("\n")
        sys.stdout.write(wip.design_writeup())
        return 0
    # Standalone launch (L1): print the clean-room protocol + live grounding. No prior
    # pipeline phase is required to run this.
    grounding = ground(surface.router)
    sys.stdout.write(render_launch(grounding))
    return 0


def cmd_onboard(args: argparse.Namespace) -> int:
    # Stage 36 — guided, LLM-driven capture of typed project knowledge (like brainstorm). Prints
    # the clean-room protocol + live grounding; persistence happens through the gated writes the
    # protocol drives. Runs standalone, no prior phase required; degrades cleanly uninitialized.
    skill = get_skill("onboard")
    surface = None
    if Surface.is_initialized(args.path):
        try:
            surface = Surface.load(args.path)
        except (ConfigError, ManifestError):
            surface = None
    grounding = ground(surface.router) if surface is not None else ground(None)
    sys.stdout.write(render_skill(skill, grounding, args.path))

    # Stage 59 — surface AUTO-PROPOSED guardrails: rule PROPOSALS distilled from recurring
    # ledger corrections (declined writes / reverts / spec conflicts, G5). PROPOSAL-ONLY —
    # the user approves each through the gated capture; mokata never auto-adds a rule. Quiet
    # + bounded when there are none (degrade-clean).
    if surface is not None:
        from ..govern import learn_from_ledger
        proposals = learn_from_ledger(AuditLedger.from_mokata_dir(surface.mokata_dir))
        if proposals:
            print("\nProposed guardrails (recurring corrections mokata noticed — "
                  "shown here, never added to your rules by this command):")
            for p in proposals:
                print(f"  - {p.proposed_rule} [{p.rationale}]")
    return 0


def cmd_query(args: argparse.Namespace) -> int:
    from ..knowledge.layer import run_query
    from ..knowledge.query import BUDGET_DEFAULT, BUDGET_FULL
    full = bool(getattr(args, "full", False))
    if full and args.kind != "blast_radius":
        # 0.0.26 O7 — only the blast radius has a budget; refuse rather than silently ignore.
        print(f"--full applies to blast_radius only, not '{args.kind}'", file=sys.stderr)
        return 2
    surface = _load_surface(args.path)
    layer = KnowledgeLayer.from_surface(surface)
    result = run_query(layer, args.kind, args.target, depth=args.depth,
                       budget=BUDGET_FULL if full else BUDGET_DEFAULT)
    if getattr(args, "json", False):
        # 0.0.23 C1 — the machine form. The IDE's `/api/query` answers these exact bytes, through
        # the one serialiser both share, so the review window and the CLI cannot disagree.
        from ..ide.nav import query_payload
        print(query_payload(result))
        return 0
    # D2 — THREE modes, because there are three answers. A leaf used to print
    # `via grep [grep fallback] — 0 result(s)`, which reads as "I could not find out" when the
    # truth is "I looked, and the answer is none". The gate stopped conflating them at the
    # backend; the surface a human actually reads must stop conflating them too.
    if result.verified_empty:
        mode = "verified empty"
    elif result.degraded:
        mode = "grep fallback"
    else:
        mode = "graph"
    print(
        f"{result.kind}({result.target}) via {result.backend} [{mode}] — "
        f"{result.count} result(s)"
    )
    # ID.S3 (doc 109 §4.2 item 4) — each `path:line` is an OSC-8 link into the running IDE, only on
    # a TTY that renders it with an IDE up; otherwise these bytes are exactly the plain text.
    from ..ide.links import Linker
    link = Linker(surface.root, sys.stdout)
    for ref in result.references:
        sym = f"  «{ref.symbol}»" if ref.symbol else ""
        where = link.ref(ref.path, ref.line, f"{ref.path}:{ref.line}")
        print(f"  {where}{sym}  {ref.snippet}")
    if result.note:
        print(f"  ({result.note})")
    if result.kind == "blast_radius" and result.truncated and not full:
        # 0.0.26 O7 — a cut radius offers the on-request full walk instead of leaving it there.
        from ..knowledge.ast_backend import BLAST_RADIUS_FULL_MAX_REFS as ceiling
        print(f"  → the default bound cut this radius; `mokata query blast_radius {result.target}"
              f" --depth {args.depth} --full` walks it with the full budget (no time limit — "
              f"Ctrl-C stops it; at most {ceiling:,} references)")
    # GRAPH-FIRST-IMPACT (d) — a lexical blast radius names itself degraded, with ITS remedy.
    from ..knowledge.layer import impact_degrade
    deg = impact_degrade(layer, result)
    if deg:
        print(f"  ⚠ {deg['message']}")
    return 0


def _split_csv(value: Optional[str]) -> list:
    return [v.strip() for v in (value or "").split(",") if v.strip()]


def cmd_spec_check(args: argparse.Namespace) -> int:
    # Stage 37 — spec-awareness / regression guard: cross-check a change's touch-set against the
    # saved specs + decision memory; surface a conflict and route it through the deviation gate
    # (human-gated, logged). Degrade-clean: no corpus -> no-op; no graph -> lexical/file overlap.
    from ..engine import ChangeSet, guard_change, load_decisions
    from ..engine.spec_living import corpus as living_corpus
    from ..govern import AuditLedger
    surface = _load_surface(args.path)
    change = ChangeSet(symbols=_split_csv(args.symbols), files=_split_csv(args.files),
                       text=args.text or "")
    specs = living_corpus(surface.state)
    # decisions are read by key: no model is loaded or fetched (0.0.29 C1 verify M2)
    store = MemoryStore.from_surface(surface, knowledge=False, load_model=False)
    decisions = load_decisions(store)
    layer = KnowledgeLayer.from_surface(surface)
    ledger = AuditLedger.from_mokata_dir(surface.mokata_dir)

    # GR.S3 — the `graph.required` gate + its ledgered `--allow-degraded` escape. When the touch-set
    # is degraded and graph.required is on, the guard REFUSES unless this session has an override. A
    # `--allow-degraded` run re-confirms at the TTY (the model cannot type it), writes a session-
    # scoped ledgered override, and proceeds with the degraded marking intact (P22).
    from ..govern import graph_required as GR
    from ..session import current_run_id
    from ..prompt import confirmed, decline_notice
    run_id = current_run_id()
    graph_required = GR.graph_required_enabled(surface)
    if getattr(args, "allow_degraded", False) and graph_required:
        reason = args.reason or "operator accepted degraded evidence"
        plan = (f"Accept a DEGRADED (grep-floor) blast radius as decision input for this session "
                f"(run {run_id[:8]}).\n"
                f"  The regression guard cannot vouch for a clean corpus without a real graph.\n"
                f"  Scope: THIS session only — a new session enforces again.\n"
                f"  Reason (recorded to the audit ledger): {reason}")
        decision = confirmed(args.yes, plan, "Accept degraded evidence for this session?")
        if not decision:
            print(f"the graph.required gate stays enforced — {decline_notice(decision)}.")
            return 1
        GR.write_degraded_override(surface, run_id, reason=reason, ledger=ledger)
    graph_overridden = bool(GR.read_degraded_override(surface.root, run_id))
    notice = None
    if graph_required and not graph_overridden:
        notice = GR.fire_upgrade_notice_once(surface.root)

    outcome = guard_change(change, specs=specs, decisions=decisions, layer=layer,
                           ledger=ledger, phase=args.phase, assume_yes=args.yes,
                           graph_required=graph_required, graph_overridden=graph_overridden,
                           graph_backend=getattr(layer, "backend_name", None), notice=notice)
    print(outcome.render())
    return 0 if outcome.proceeded else 1


#: `ci-check` exits 0 on a verdict (pass, absent or --no-fail'd block), 1 on a block and this when
#: it COULD NOT RUN: a base git cannot resolve is not an empty diff, and a check that did not run
#: must not look like one that passed. `--no-fail` does not soften it.
REFUSED_EXIT = 2


def base_refusal(base: str) -> str:
    """The plain-words refusal, shared by stderr, the PR comment and the action's step summary."""
    return (f"mokata could not resolve the base `{base}` to a git diff, so NOTHING was checked "
            f"(this is not a pass). Fix: check the ref name, and make sure the base is fetched. "
            f"In GitHub Actions a shallow checkout is the usual cause: use `actions/checkout` "
            f"with `fetch-depth: 0`, or run `git fetch origin <base-branch>` first. Or pass "
            f"--files.")


def cmd_ci_check(args: argparse.Namespace) -> int:
    # Stage 58 — mokata as a CI / PR check: run the completeness gate + spec-awareness over a PR's
    # changed files. READ-ONLY (surfaces blocks; never posts to GitHub). DEGRADE-CLEAN: nothing to
    # check → that leg is ABSENT (never a pass, never a false block). Reuses the existing engines (no logic duplicated).
    from .. import ci_check as CI
    files = _split_csv(args.files)
    diff_base = ""
    # 0.0.30 D21: the comment and evidence files are the caller's paths
    from ..human_acts import ProtectedDestination, refuse_protected_dest, write_caller_path
    try:
        for attr in ("comment_file", "evidence_file"):
            if getattr(args, attr, None):
                setattr(args, attr, refuse_protected_dest(getattr(args, attr), root=args.path))
    except ProtectedDestination as exc:
        print(f"error: {exc}", file=sys.stderr)
        return REFUSED_EXIT
    if args.base and not files:
        files = _git_changed_files(args.path, args.base)
        diff_base = args.base
        if files is None:
            text = base_refusal(args.base)
            print("error: " + text, file=sys.stderr)
            if args.comment_file:           # the PR comment names the ref and the fix too
                try:
                    write_caller_path(args.comment_file,
                                      "## ➖ mokata PR check — **NOT RUN**\n\n" + text + "\n",
                                      root=args.path)
                except (OSError, ProtectedDestination) as exc:
                    print(f"warning: could not write comment file: {exc}", file=sys.stderr)
            return REFUSED_EXIT
    symbols = _split_csv(args.symbols) if args.symbols else None
    from ..knowledge.cancel import Cancelled
    try:
        with CI.cancel_on_sigint():          # 0.0.28 F: Ctrl-C ends the check with no verdict
            result = CI.run_ci_check(args.path, files, changed_symbols=symbols,
                                     diff_base=diff_base)
    except Cancelled as exc:
        print(f"mokata ci-check: {exc}")
        return CI.CANCELLED_EXIT
    print(result.render(ascii_only=args.ascii))
    # G3-EVIDENCE — links point at this repo on GitHub at the checked-out SHA, and only when the
    # base is https (from --link-base, else GITHUB_SERVER_URL + GITHUB_REPOSITORY).
    import os
    from ..ci_evidence import LinkContext
    head = getattr(args, "link_sha", "") or ""
    if not head and not os.environ.get("GITHUB_SHA"):
        from ..session_worktrees import _git
        code, out = _git(args.path, "rev-parse", "HEAD")
        head = out.strip() if code == 0 else ""
    link = LinkContext.from_env(os.environ, link_base=getattr(args, "link_base", "") or "",
                                head_sha=head)
    for dest, render, what in ((args.comment_file, result.comment_body, "comment"),
                               (getattr(args, "evidence_file", None), result.evidence_markdown,
                                "evidence")):
        if not dest:
            continue
        try:                                # 0.0.30 D22: replaced over the name
            write_caller_path(dest, render(link) + "\n", root=args.path)
        except (OSError, ProtectedDestination) as exc:
            print(f"warning: could not write {what} file: {exc}", file=sys.stderr)
    # `--no-fail` makes it report-only (the workflow still posts the comment but the job stays
    # green) -- on a verdict only; a refusal (exit 2, above) is never softened. The default fails
    # the check on a real block so it gates the PR.
    if args.no_fail:
        return 0
    return result.exit_code


def _git_changed_files(root: str, base: str) -> list:
    r"""The files changed since `base` (`git diff --name-only base...HEAD`). A git failure
    yields None (the caller refuses, exit 2), never a crash or a pass; an empty diff is `[]`.

    🔴 REVIEW FINDING 4-6 — THE SAME BLINDNESS AS `knowledge/freshness.py`'s READERS, IN THE ONE
    PLACE IT GATES A MERGE. `core.quotePath` is on by default and git quotes any path with a
    non-ASCII byte, a `"`, a `\` or a control character. This function fed `run_ci_check`, which
    derives `symbols_in_files(root, changed_files)` — so a PR touching an accented path yielded
    the quoted name, `symbols_in_files` found nothing under it, the spec-awareness leg had nothing
    to check, and **the gate passed green**:

        symbols for the REAL name     : ['accented_symbol']
        symbols for git's QUOTED name : []

    ⛔ That is §7e at a merge boundary: an instrument that fails OPEN is a false green, and this one
    failed open on a filename. `-z` plus NUL splitting closes every quoting class; the degrade-clean
    empty-list contract above is UNCHANGED — what changed is that a legal filename is no longer a
    reason to produce it.

    ⚠ `-c core.quotePath=false` was here too and is GONE (§7f, §7d): with `-z` git does not quote at
    all, so no input distinguishes the two and nothing can grade the flag. (The measurement lived
    in `freshness._no_quote_path`, since deleted; `git log -S _no_quote_path` finds it.)"""
    # SPEC-TRISTATE H1 -- `None` means git could NOT resolve `base` (a typo, an unfetched ref, a
    # shallow checkout). That is not "no files changed": the caller must refuse, because an empty
    # list here used to flow into grading and print PASSED over a diff nobody looked at. A resolved,
    # genuinely empty diff is `[]`, which the spec-awareness leg reports as ABSENT.
    import subprocess
    if base.lstrip().startswith("-"):
        return None             # a base is a ref, never an option: `--output=X` makes git WRITE X
    for spec in (f"{base}...HEAD", base):
        try:
            out = subprocess.run(
                git_parse.argv(root, "diff", "--name-only", "-z", spec), env=git_parse.env(root),
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        except (OSError, subprocess.SubprocessError):
            return None
        if out.returncode == 0:
            return [p for p in (out.stdout or "").split("\0") if p]
    return None


def register(sub, common):
    p_brain = add_command(sub, "brainstorm", group="pipeline", parents=[common],
        help="launch the Socratic pre-spec brainstorm (standalone)",
    )
    p_brain.add_argument(
        "--status", action="store_true",
        help="show whether an approved approach is persisted, instead of launching",
    )
    p_brain.set_defaults(func=cmd_brainstorm)

    p_onboard = add_command(sub, "onboard", group="knowledge", parents=[common],
        help="guided capture of typed project knowledge (rules/guardrails/context/docs)",
    )
    p_onboard.set_defaults(func=cmd_onboard)

    p_query = add_command(sub, "query", group="knowledge", engage='Engage when you want to ask a structural question about the code: who calls a function, where a symbol is defined, what depends on a module, using the code graph or grep', not_='to build or inspect the graph itself (that is graph)', parents=[common],
        help="run a structural query (graph if present, else grep floor)",
    )
    p_query.add_argument(
        "kind", choices=list(QUERY_KINDS) + ["semantic"],
        # CRG-NAV: `defs`/`refs` are the navigation intents — where a symbol is DEFINED and
        # everywhere it is REFERENCED. The choices come from QUERY_KINDS, so a kind added to the
        # graph layer is accepted here for free.
        help="the structural question — navigation: defs (where it's defined) · refs "
             "(everywhere it's referenced) · callers · callees · implementers · imports; "
             "impact: blast_radius ('semantic' needs an adopted graph)")
    p_query.add_argument("target", help="symbol or module to ask about")
    p_query.add_argument(
        "--depth", type=int, default=2,
        help="hops for blast_radius (default: 2; ignored by other kinds)",
    )
    p_query.add_argument(
        "--full", action="store_true",
        help="blast_radius only: a radius the default bound cut (20k references / 2 s) is walked "
             "again with the full budget (no time limit; Ctrl-C cancels)",
    )
    p_query.add_argument(
        "--json", action="store_true",
        help="print the answer as one JSON line (kind, target, backend, basis, references) — "
             "the same bytes `mokata ide` shows",
    )
    p_query.set_defaults(func=cmd_query)

    p_speck = add_command(sub, "spec-check", group="pipeline", engage='Engage when you want to check whether a change contradicts a saved spec or an earlier decision, a regression check against what was agreed', not_='to write a spec (that is spec)', parents=[common],
        help='check a change against the saved specs and decisions; raise a conflict through the deviation gate',
    )
    p_speck.add_argument("--symbols", default=None,
                         help="comma-separated symbols the change touches")
    p_speck.add_argument("--files", default=None,
                         help="comma-separated files the change touches")
    p_speck.add_argument("--text", default=None,
                         help="optional free-text description of the change")
    p_speck.add_argument("--phase", default="develop",
                         help="phase this runs at (develop/refine/spec; default: develop)")
    p_speck.add_argument("--yes", action="store_true",
                         help="confirm the change at the deviation gate (amend/supersede)")
    p_speck.add_argument("--allow-degraded", action="store_true", dest="allow_degraded",
                         help="explicitly accept a DEGRADED (grep-floor) touch-set for this "
                              "session when graph.required is on — recorded to the audit ledger; "
                              "the result stays marked degraded")
    p_speck.add_argument("--reason", default="",
                         help="why the degraded evidence is being accepted (recorded to the ledger)")
    p_speck.set_defaults(func=cmd_spec_check)

    p_ci = add_command(sub, "ci-check", group="maintainer", parents=[common],
        help="mokata-as-a-check: run the completeness gate + spec-awareness over a PR's "
             "changed files (writes no project file; degrade-clean — never false-blocks)",
    )
    p_ci.add_argument("--files", default=None,
                      help="comma-separated changed files (the PR's touch-set)")
    p_ci.add_argument("--symbols", default=None,
                      help="comma-separated changed symbols (default: derived from --files)")
    p_ci.add_argument("--base", default=None,
                      help="git base ref/SHA to diff against (changed files via `git diff`)")
    p_ci.add_argument("--comment-file", default=None,
                      help="write the PR review comment body (markdown) to this path")
    p_ci.add_argument("--evidence-file", default=None,
                      help="write the evidence render (markdown, for the job's step summary) "
                           "to this path")
    p_ci.add_argument("--link-base", default="",
                      help="https://host/owner/repo for evidence links (default: from "
                           "GITHUB_SERVER_URL + GITHUB_REPOSITORY)")
    p_ci.add_argument("--link-sha", default="",
                      help="the commit evidence links point at (default: GITHUB_SHA, else HEAD)")
    p_ci.add_argument("--no-fail", action="store_true",
                      help="report-only: print/post the verdict and exit 0 unless the check could not "
                           "run (an unresolvable --base), which exits 2")
    p_ci.add_argument("--ascii", action="store_true",
                      help="ASCII-only glyphs in the printed report")
    p_ci.set_defaults(func=cmd_ci_check)


__all__ = [
    "cmd_brainstorm",
    "cmd_onboard",
    "cmd_query",
    "_split_csv",
    "cmd_spec_check",
    "cmd_ci_check",
    "_git_changed_files",
]
