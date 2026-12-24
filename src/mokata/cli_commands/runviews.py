"""progress / sessions / resume / watch / govern — read-only run views (watch opens the IDE)."""
from __future__ import annotations
from ..swallow import swallowed

from ._common import add_command

import argparse
import os
import sys
from typing import Optional, Tuple

from ._common import (
    AuditLedger,
    _load_surface,
)
from ..plugin_runtime import localize_commands


def cmd_progress(args: argparse.Namespace) -> int:
    # Stage 27 — read-only run-progress tracker. Degrades cleanly with no active run.
    # Stage 40 — `--lanes` renders the parallel-aware multi-lane view (read-only).
    surface = _load_surface(args.path)
    if getattr(args, "lanes", False):
        from ..progress import build_run_lanes, render_lanes
        ledger = AuditLedger.from_mokata_dir(surface.mokata_dir)
        rl = build_run_lanes(surface.state, ledger=ledger, run_id=args.run, root=surface.root)
        print(render_lanes(rl, ascii_only=args.ascii))
        return 0
    from ..progress import build_progress, render_progress
    progress = build_progress(surface.state, run_id=args.run, root=surface.root)
    # Stage 6d — pass the surface so /progress renders the MAX-detail view: the 7-phase tracker
    # PLUS the 5 user-stage arc + 6c develop sub-counter + what's pending this session.
    print(render_progress(progress, ascii_only=args.ascii, surface=surface))
    return 0


def cmd_progress_mark(args: argparse.Namespace) -> int:
    # Stage 6b — append a `stage_enter` to the append-only progress-event log so the
    # always-on badge can tell develop/review/ship apart. OBSERVABILITY tier: append-only
    # + UNGATED (same trust tier as the audit ledger — NOT a P2 durable write, so it never
    # routes through the WriteGate/human-gate). Degrade-clean: any failure is reported and
    # non-fatal (a skills-template call must never break the phase it's recording).
    from ..progress_events import ProgressLog, STAGE_ENTER
    from ..run_resolver import resolve_run, unresolved_reason
    try:
        surface = _load_surface(args.path)
        # RUN-ID-DRIFT — THE resolver, not a scan. This is the surface OSS #44 was reported on: the
        # scan stamped a stage into whichever run sorted first, so `progress` read `[2/7]` on one run
        # while the marks landed on a different, unstarted one.
        #
        # The TWO unresolved cases are handled differently, and that difference is the whole Class-1
        # point rather than an inconsistency:
        #
        #   AMBIGUOUS — several runs, none identifiably the caller's. REFUSE. A stage mark in the
        #     wrong run is worse than an absent one: it is a false green a later reader trusts, and
        #     it is exactly what #44 reported. Say which runs were seen and name `--run`.
        #   NO RUN AT ALL — nothing exists to mis-attribute to, so recording a RUN-LESS stage_enter
        #     is honest observability, not a guess (it is what the badge's "no checkpoint but a log
        #     recorded a stage" path reads, and it is byte-for-byte the pre-#44 behaviour here).
        res = resolve_run(surface.root, run_id=getattr(args, "run", None))
        run_id = res.run_id
        if res.ambiguous:
            print(f"mokata progress: not recording '{args.stage}' — " + unresolved_reason(res))
            return 0
        # R2 (0.0.26) — a stage after approval ATTESTS the plan hash: entering it on a plan that
        # is not the approved one is refused (nothing recorded, exit 3); otherwise the stage event
        # carries the hash it attested.
        from ..plan_tasks import stage_attestation
        attested, refusal = stage_attestation(surface.root, run_id, args.stage)
        if refusal:
            print(f"mokata progress: {refusal}")
            return 3
        ProgressLog.from_surface(surface).append_event(
            STAGE_ENTER, args.stage, run_id=run_id, data=attested)
        # B-LIFE — entering `ship` is the run's terminal END-OF-RUN signal: stamp the checkpoint's
        # `completed_at` (once, additive, run-state class) so a finished run is reported as
        # finished-THEN, not current-NOW. Best-effort: a stamp failure never blocks recording the
        # transition. Keyed on SHIP (not the emit checkpoint) — a spec-emitted run is AT develop.
        if args.stage == "ship" and run_id:
            try:
                from ..govern.resume import PipelineCheckpoint
                PipelineCheckpoint(surface.state, run_id).mark_completed()
            except Exception:
                swallowed()
                pass
        # MS.S2 — a stage transition is a natural touchpoint to refresh this window's registry
        # entry (its current phase). Degrade-clean: registry upkeep never breaks recording a stage.
        try:
            from .. import session_registry as _SR
            _SR.touch(surface, phase=args.stage)
        except Exception:
            swallowed()
            pass
        where = f" (run {run_id})" if run_id else ""
        print(f"mokata progress: entered '{args.stage}'{where}.")
        return 0
    except Exception as exc:
        # never fail the caller — the log is best-effort observability.
        #
        # REVIEW-FIX.R4 deliberately LEFT this posture alone while making the sibling
        # `record-review` failure exit non-zero, and the asymmetry is the point, not an oversight:
        # a `stage_enter` is OBSERVABILITY (it moves a badge), while a `review_verdict` is GATE
        # EVIDENCE (`ship_review_gate` refuses to ship without it). Losing the first costs a
        # cosmetic; losing the second means a review that happened cannot be proven, which is the
        # one failure the 6r loop exists to make impossible to miss. Do not "fix" this by symmetry.
        swallowed()
        print(f"mokata progress: could not record '{args.stage}' ({exc}); continuing.")
        return 0


def cmd_progress_working_set(args: argparse.Namespace) -> int:
    from ..progress_events import _resolve_verdict_run
    from ..working_set import add_note, working_set
    surface = _load_surface(args.path)
    rid = (args.run or "").strip() or _resolve_verdict_run(surface)
    if not rid:
        print("mokata working-set: no run could be resolved here — name it with --run "
              "(`mokata sessions` lists them).")
        return 1
    if args.note:
        add_note(surface.root, rid, args.note)
    ws = working_set(surface.root, rid)
    print(f"run {rid} · phase {ws.phase or '-'} (last passed {ws.last_passed or '-'}) · "
          f"stage {ws.stage or '-'}")
    print("  " + ws.line())
    return 0


def run_finished_line(run_id: str, landing: str) -> str:
    """The one line a recorded finish reports — shared by `mokata progress finish` and the MCP
    `run_finish` tool, so both surfaces say the same thing (the REVIEW-FIX.R3 rule)."""
    return f"mokata progress: run {run_id} finished ({landing})."


def run_finish_refused_line(reason: str) -> str:
    """The one line a REFUSED or FAILED finish reports — nothing was written, and the remedy."""
    return (f"mokata progress: did NOT record the finish — {reason}. Nothing was written; the run "
            f"still reads as unfinished.")


def cmd_progress_retire(args: argparse.Namespace) -> int:
    """0.0.31 X1 (SX-7, M3) — `mokata progress finish --idle-days N [--proposal <id>]`. CLI only;
    the approval is a person's (`mokata approve`, passphrase). Nothing is moved or deleted."""
    from .. import approval
    from ..progress import (RETIRE_RUN_ID, RETIRE_TOOL, idle_runs, retire, retire_args,
                            retire_preview)
    surface = _load_surface(args.path)
    runs = idle_runs(surface.root, args.idle_days)
    if not runs:
        print(f"mokata progress: no run is idle more than {args.idle_days:g} day(s) — nothing "
              "to retire.")
        return 0
    rargs = retire_args(args.idle_days, runs)
    if not args.proposal:
        p = approval.propose(surface.root, tool=RETIRE_TOOL, args=rargs, run_id=RETIRE_RUN_ID,
                             target="state/run_finished__*",
                             summary=f"retire {len(runs)} idle run(s)",
                             preview=retire_preview(args.idle_days, runs))
        print(retire_preview(args.idle_days, runs))
        print(f"\nNothing was written. A person approves it with:  mokata approve "
              f"{p.proposal_id}\nthen run this command again with --proposal {p.proposal_id}.")
        return 0
    granted = approval.redeem(surface.root, args.proposal, tool=RETIRE_TOOL, args=rargs,
                              run_id=RETIRE_RUN_ID)
    if not granted.granted:
        print(f"mokata progress: retirement NOT done — {granted.reason}. The idle set may have "
              "changed since it was approved; propose it again. Nothing was written.")
        return 1
    ledger = AuditLedger.from_mokata_dir(surface.mokata_dir)
    n = retire(surface.root, rargs["runs"], ledger=ledger)
    approval.record_redemption(ledger, granted.proposal, committed=True)
    print(f"mokata progress: retired {n} idle run(s). Files stay; `--run <id>` resumes any of them.")
    return 0


def cmd_progress_finish(args: argparse.Namespace) -> int:
    # 0.0.22 C1 (`B-LIFE-FU`) — the ship-completion event. Unlike `mark`, a refusal EXITS 1: a
    # stage mark moves a badge, but a finish is the record that the run is OVER, and a finish that
    # silently did not land is the "accurate about the past, presented as the present" bug B-LIFE
    # was filed for, one layer down.
    from ..progress_events import FinishRefused, record_run_finished, _CURRENT_RUN
    if getattr(args, "idle_days", None) is not None:
        return cmd_progress_retire(args)
    if not args.landing:
        print(run_finish_refused_line("name how the run was landed: --landing "
                                      "merged|pr|kept|discarded (or --idle-days N)"))
        return 1
    try:
        surface = _load_surface(args.path)
        event = record_run_finished(surface, landing=args.landing,
                                    run_id=(args.run or "").strip() or _CURRENT_RUN)
    except FinishRefused as exc:
        print(run_finish_refused_line(str(exc)))
        return 1
    except Exception as exc:                 # noqa: BLE001
        swallowed()
        print(run_finish_refused_line(f"could not write it ({exc})"))
        return 1
    print(run_finished_line(event["run_id"], args.landing))
    return 0


def review_recorded_line(verdict: str, kind: str, run_id: str) -> str:
    """The one line a recorded verdict reports — lifted VERBATIM out of
    `cmd_progress_record_review` (no text change) so the MCP `review_record` tool says the SAME
    thing (REVIEW-FIX.R3). One truth source deserves one wording; a second copy is a drift class.
    `test_review_fix_r3` reconstructs the pre-R3 f-string and pins byte-identity."""
    return f"mokata review: recorded verdict {verdict} ({kind}) for run {run_id}."


def review_runless_line(verdict: str, kind: str) -> str:
    """The same, for a verdict that landed with NO run — which satisfies NO gate (R1). Shared by
    the CLI and the MCP `review_record` tool so both name the same remedy (REVIEW-FIX.R3)."""
    return (f"mokata review: recorded verdict {verdict} ({kind}) WITHOUT a run — no run could "
            f"be resolved here, and ship will NOT accept a run-less verdict. Re-record it "
            f"naming the run: `mokata progress record-review --{verdict}"
            f" --run <run id>` (`mokata sessions` lists them).")


def review_record_failed_line(exc: BaseException) -> str:
    """The one line a FAILED recording reports (REVIEW-FIX.R4) — shared by the CLI and the MCP
    `review_record` tool, the R3 way, so the failure reads the same on both surfaces.

    It states the CONSEQUENCE before the remedy, because the consequence is what the caller gets
    wrong: nothing was written, so ship's gate will block as though review never ran. The remedy is
    the MCP tool's pre-R4 hint, promoted to shared text.

    `{exc}` IS echoed here, unlike the read path's sentences. The asymmetry is grounded, not
    inconsistent: this is a WRITE fault (resolving the run, then appending to the log), so the
    exception carries filesystem/permission detail and never log CONTENT — whereas a read fault can
    quote the offending line, and a `review_verdict` line carries findings text."""
    return (f"mokata review: FAILED to record the verdict ({exc}) — nothing was written, so ship's "
            f"review gate will BLOCK as if review never ran. Retry, or record it from the terminal: "
            f"`mokata progress record-review --passed|--failed --run <run id>` "
            f"(`mokata sessions` lists them).")


# REVIEW-FIX.R4 — the exit code a FAILED recording returns, chosen and not inherited.
#
# 1, not 2. In this cluster 2 means the review gate BLOCKS — a verdict about the CODE, which
# `review-status` returns and which routes the human to /mokata:review. A record failure is not a
# verdict about anything; it is this command failing to do its job, and giving it 2 would tell a
# caller that reads the code (a script, a skill) to send someone to re-review when the actual fault
# is a log that could not be written. That mis-routing is exactly the defect R4 fixes on the READ
# side, and minting it on the write side would be perverse. 1 is already the repo's "the operation
# failed" code (`vault pull`/`push` on a VaultError, `worktree create` when nothing was created),
# and argparse owns 2 for usage errors besides.
RECORD_REVIEW_FAILED_EXIT = 1

# R4 (0.0.26) — the review loop hit its cap (`loop_guard.REVIEW_ROUND_CAP` failed rounds in a row):
# 3, distinct from 1 (the recording itself failed) and 2 (the review gate blocks), because the
# remedy is neither a retry nor a re-review — it is a human.
REVIEW_LOOP_CAPPED_EXIT = 3


def cmd_progress_record_review(args: argparse.Namespace) -> int:
    # Stage 6r — persist the closing review's verdict as a `review_verdict` event in the SAME
    # append-only progress-event log (one persistence layer, not a second store). Observability
    # tier: append-only + UNGATED (like `mark`). `--independent` records that the review ran as
    # a fresh-context subagent; omit it when it degraded to the inline two-pass. Degrade-clean:
    # any failure is reported and non-fatal (the review skill must never break on recording).
    # REVIEW-FIX.R1 — `--run` names the run the verdict belongs to (the record-key ship reads back
    # with); omitted, it resolves session-awarely. A verdict that lands run-less satisfies NO gate,
    # so say that here rather than let ship discover it later.
    from ..progress_events import _CURRENT_RUN, ReviewLoopCapped, record_review_verdict
    passed = args.passed and not args.failed        # --failed wins if somehow both slip through
    try:
        surface = _load_surface(args.path)
        event = record_review_verdict(surface, passed=passed, independent=args.independent,
                                      findings=args.findings,
                                      blocking=getattr(args, "blocking", None),
                                      run_id=args.run if args.run else _CURRENT_RUN,
                                      tree_root=args.path)
        kind = "independent" if args.independent else "inline"
        verdict = "passed" if passed else "failed"
        rid = event.get("run_id")
        if rid:
            print(review_recorded_line(verdict, kind, rid))
            return 0
        print(review_runless_line(verdict, kind))
        return 0
    except ReviewLoopCapped as exc:
        # R4 — the review loop is over its cap: round six escalates to the human, nothing recorded.
        print(f"mokata review: ESCALATE — {exc}")
        return REVIEW_LOOP_CAPPED_EXIT
    except Exception as exc:
        # REVIEW-FIX.R4 — this used to print "…; continuing." and return 0: a review whose verdict
        # could NOT be written exited GREEN, so nothing checking the exit code could tell a recorded
        # verdict from a lost one. That is the single failure this whole cluster exists to prevent
        # (evidence over claims) and it was the one made invisible.
        #
        # The review skill's "degrade-clean: never break on recording" contract SURVIVES, relocated:
        # nothing raises, no traceback reaches the user, and the review's own findings are still
        # theirs to act on. What moves is the honesty of the signal — the failure is LOUD in the
        # message and TRUE in the exit code, instead of silent in both.
        swallowed()
        print(review_record_failed_line(exc))
        return RECORD_REVIEW_FAILED_EXIT


def cmd_progress_fix_attempt(args: argparse.Namespace) -> int:
    """R4 (0.0.26) — record one fix attempt at a failure; the third FAILED one trips the breaker.

    Run-state, like the TDD record (UNGATED, under temp_local). Exit 0 recorded, 3 the breaker IS
    tripped (the caller must stop fixing and escalate; a new approach clears it), 1 nothing
    recorded."""
    from ..loop_guard import ESCALATE, FIX_BREAKER_LIMIT, record_fix_attempt
    from ..run_resolver import resolve_run_for_process, unresolved_reason
    try:
        surface = _load_surface(args.path)
        res = resolve_run_for_process(surface.root, run_id=getattr(args, "run", None))
        if not res.run_id:
            print("mokata fix-attempt: not recorded — " + unresolved_reason(res))
            return 1
        row = record_fix_attempt(surface.root, res.run_id, args.failure, passed=args.passed)
    except ValueError as exc:
        print(f"mokata fix-attempt: not recorded — {exc}")
        return 1
    if args.passed and not row["tripped"]:
        print(f"mokata fix-attempt: \"{row['signature']}\" fixed — its count is clear "
              f"(run {res.run_id[:8]}).")
        return 0
    if row["tripped"]:
        print(localize_commands(f"mokata fix-attempt: BREAKER TRIPPED — {row['attempts']} failed fixes at "
              f"\"{row['signature']}\" (run {res.run_id[:8]}). {ESCALATE}. Implementation writes "
              f"stay blocked until a NEW approach is approved (/mokata:brainstorm) or a human "
              f"overrides `fix-breaker`.", surface.root))
        return 3
    print(f"mokata fix-attempt: {row['attempts']} of {FIX_BREAKER_LIMIT} failed fixes at "
          f"\"{row['signature']}\" (run {res.run_id[:8]}).")
    return 0


def cmd_progress_test_run(args: argparse.Namespace) -> int:
    """0.0.30 TR-3 — a PERSON runs tests through mokata and mokata records what the runner REPORTS
    (`test_runs.observe`, origin `cli`). A human act (D1): it needs the approval passphrase, so an
    agent's route is MCP `baseline(tests=[…])`. Nothing is ever recorded from anyone's say-so —
    `--passed/--failed/--command/--runner-report` are gone. `--ac AC=<id>` maps a criterion to a test
    once the run is recorded. Exit 0 recorded, 1 nothing recorded."""
    from ..human_acts import actor, require_person
    from ..run_resolver import resolve_run_for_process, unresolved_reason
    from ..test_runs import ObserveError, observe, parse_ac_pairs
    try:
        surface = _load_surface(args.path)
        res = resolve_run_for_process(surface.root, run_id=getattr(args, "run", None))
        if not res.run_id:
            print("mokata test-run: not recorded — " + unresolved_reason(res))
            return 1
        ac_map = parse_ac_pairs(args.ac or ())
        ids = list(args.tests or []) + [t for v in ac_map.values() for t in v if t not in
                                        (args.tests or [])]
        if not ids:
            print("mokata test-run: not recorded — name the test(s) to run: "
                  "`mokata progress test-run <full test id>…`")
            return 1
        print(f"mokata · run {len(ids)} test(s) through the configured test command and record what "
              f"the runner reports (run {res.run_id[:8]}):")
        for t in ids:
            print(f"  {t}")
        refused = require_person("test-run", root=surface.root)
        if refused:
            print(refused)
            return 1
        out = observe(surface.root, res.run_id, ids=ids, origin="cli", actor=actor())
        if ac_map and out.get("recorded"):
            from ..test_runs import record_ac_map
            record_ac_map(surface.root, res.run_id, ac_map)
    except ObserveError as exc:
        print(f"mokata test-run: not recorded — {exc}")
        return 1
    except ValueError as exc:
        print(f"mokata test-run: not recorded — {exc}")
        return 1
    for r in out.get("tests", []):
        note = f" — {r['note']}" if r.get("note") else ""
        print(f"  {r['state'].upper():8} {r['id']}{note}")
    if not out.get("recorded"):
        print("mokata test-run: nothing ran, so nothing was recorded.")
        return 1
    print(f"mokata test-run: {out.get('verdict', '').upper()} recorded (run {res.run_id[:8]}).")
    return 0


def cmd_progress_models(args: argparse.Namespace) -> int:
    """R6 (0.0.26) — each role's model tier here (defaults, this repo's overrides, floors), and for
    the run: the tier each role's subagent was spawned with and what it actually used. Read-only."""
    from ..model_tiers import DEFAULTS, FLOORS, ROLES, configured, read_record
    from ..run_resolver import resolve_run_for_process
    surface = _load_surface(args.path)
    tiers = configured(surface.root)
    print("mokata model tiers (Claude Code aliases; your own login, no API key):")
    for role in ROLES:
        note = [] if tiers[role] == DEFAULTS[role] else [f"default {DEFAULTS[role]}"]
        if role in FLOORS:
            note.append(f"floor {FLOORS[role]}")
        print(f"  {role:16} {tiers[role]:7} {'(' + ', '.join(note) + ')' if note else ''}".rstrip())
    res = resolve_run_for_process(surface.root, run_id=getattr(args, "run", None))
    if not res.run_id:
        return 0
    rec = read_record(surface.root, res.run_id)
    print(f"run {res.run_id[:8]}: {len(rec['spawns'])} role spawn(s), "
          f"{len(rec['usage'])} subagent usage record(s)")
    for row in rec["spawns"][-20:]:
        print(f"  spawned {row.get('role')} on {row.get('model')}")
    tot_in = sum(int(r.get("input_tokens", 0) or 0) for r in rec["usage"])
    tot_out = sum(int(r.get("output_tokens", 0) or 0) for r in rec["usage"])
    if rec["usage"]:
        models = sorted({m for r in rec["usage"] for m in (r.get("models") or {})})
        print(f"  measured: {tot_in} input / {tot_out} output tokens across "
              f"{len(rec['usage'])} subagent(s) · models: {', '.join(models) or 'not stated'}")
    return 0


def cmd_progress_review_status(args: argparse.Namespace) -> int:
    # Stage 6r — the read side of the review gate, surfaced so `/mokata:ship` VERIFY checks the
    # RECORD, not conversation vibes. Prints the one-line gate verdict and returns non-zero when
    # ship must BLOCK (no verdict recorded, or the review failed) — fail-closed, evidence over
    # claims. An inline (non-independent) PASS returns 0 (ships) but says so honestly.
    # REVIEW-FIX.R1 — `--run` reads THAT run's verdict; omitted, the run is resolved session-awarely
    # and an unresolvable run BLOCKS with the remedy (never a global scan of every run's verdicts).
    # REVIEW-FIX.R4 — a read ERROR and an ABSENT verdict are now DIFFERENT answers. Both still
    # BLOCK (fail-closed is unchanged and is the whole reason this gate is trustworthy); what
    # changes is that the remedy names the real fault. The gate itself distinguishes them (so the
    # MCP twin gets the same two answers from the same place); this handler covers only the case
    # where the read raised before any gate could be built.
    from ..progress_events import (FAULT_UNKNOWN, review_log_path, review_read_error_message,
                                   review_read_error_unblock, ship_review_gate)
    surface = None
    try:
        surface = _load_surface(args.path)
        gate = ship_review_gate(surface, run_id=args.run or None)
    except Exception:
        # SECRET-SAFETY (R3's bar, binding on the CLI since R4): `{exc}` is NOT echoed. This line
        # used to print it, and a parse fault can quote the offending log line — a `review_verdict`
        # line carries FINDINGS text, which may quote project content. The fault is named by KIND
        # and located by PATH instead; neither is derived from the log's bytes.
        swallowed()
        path = review_log_path(surface)
        print(review_read_error_message(FAULT_UNKNOWN, path)
              + f"  → to unblock: {review_read_error_unblock(path)}")
        return 2
    if gate.blocks:
        line = gate.message + (f"  → to unblock: {gate.unblock}" if gate.unblock else "")
        print(line)
        return 2
    print(gate.message)
    if getattr(args, "caught", False):
        _print_review_yield(surface, args.run or None)
    return 0


def _print_review_yield(surface, run_id) -> None:
    """SL.S3 (0.0.22 C2) — `review-status --caught`: the run's caught-at-review figure and the
    repo's, after the gate line. Opt-in, so the gate's one-line answer — which ship and scripts
    read — is byte-identical without it. Informational: never changes the exit code."""
    try:
        from ..progress_events import _resolve_verdict_run, review_yield, review_yield_all
        rid = run_id or _resolve_verdict_run(surface)
        print("  " + review_yield(surface, rid).line())
        print("  across runs: " + review_yield_all(surface).line())
    except Exception:  # noqa: BLE001 — a figure that cannot be read is omitted, never a block
        swallowed()
        pass


def cmd_sessions(args: argparse.Namespace) -> int:
    # Stage 50 — list past + active runs (read-only; bounded; friendly empty state).
    from ..progress import list_sessions
    surface = _load_surface(args.path)
    sessions = list_sessions(surface.state, root=surface.root)
    if not sessions:
        print(localize_commands("mokata sessions: no runs on record yet. Start one with /mokata:brainstorm "
              "or /mokata:refine.", surface.root))
        return 0
    print(f"mokata sessions — {len(sessions)} run(s):")
    for s in sessions:
        status = ("complete ✓" if s.complete
                  else f"resume at '{s.resume_phase}'") + (" · active" if s.active else "")
        last = f" · last passed '{s.last_passed}'" if s.last_passed else " · not started"
        print(f"  {s.run_id:24} [{s.done}/{s.total}]{last} — {status}")
    return 0


def cmd_windows(args: argparse.Namespace) -> int:
    # MS.S2 — list the LIVE Claude Code windows on this repo (each window is its own MCP process),
    # so two windows are no longer invisible to each other. Read-only: the caller's own window
    # self-registers (transient registry upkeep, ungated — never routes through the WriteGate), and
    # stale (dead-pid) windows are shown once then pruned. Degrade-clean: any registry problem lists
    # nothing rather than tracebacking. Distinct from `sessions` (pipeline RUNS).
    from ..session import short_id
    from .. import session_registry as SR
    from ..repo_identity import worktree_label
    surface = _load_surface(args.path)
    try:
        SR.touch(surface)                    # register self so `windows` always shows this window
    except Exception:
        swallowed()
        pass
    rows = SR.list_sessions(surface)
    if not rows:
        print("mokata windows: no live sessions on record yet.")
        return 0
    live = sum(1 for r in rows if r.alive)
    stale = len(rows) - live
    tail = f", {stale} stale" if stale else ""
    print(f"mokata windows — {live} live{tail}:")
    for r in rows:
        status = "live " if r.alive else "stale"
        phase = f"phase: {r.phase}" if r.phase else "phase: —"
        started = f"started {r.started_at}" if r.started_at else "started —"
        dead = " (dead pid)" if not r.alive else ""
        wt = worktree_label(r.repo_root) if r.repo_root else "main"    # WT.S1: main | rel worktree
        branch = f"  branch: {r.branch}" if r.branch else ""           # WT.S4: the run's binding
        scope = f"  scope: {r.scope}" if r.scope else ""
        print(f"  {short_id(r.session_id):10} {status}  {started}  {phase}  wt: {wt}"
              f"{branch}{scope}{dead}")
    # WT.S1 — a ONE-TIME human-gated worktree offer when a live sibling is on this repo (never
    # creates anything). Reuses the rows just listed; degrade-clean.
    try:
        from .. import session_worktree as SW
        SW.emit_offer_once(surface, rows=rows)
    except Exception:
        swallowed()
        pass
    return 0


def cmd_worktree_create(args: argparse.Namespace) -> int:
    # WT.S1 — create a git worktree to isolate THIS session's working tree. The ONLY durable action
    # in WT and explicitly HUMAN-GATED (P2/P14): it recommends a topic-aware branch/dir name and
    # confirms via the standard read_yes_no path (fail-closed non-TTY) unless `--yes`. Refuses
    # politely outside a git repo. Returns 0 when created, 1 when nothing was created.
    from .. import session_worktree as SW
    surface = _load_surface(args.path)
    res = SW.create_worktree(surface, topic=args.topic, assume_yes=args.yes, out=print)
    return 0 if res.created else 1


def cmd_worktree_list(args: argparse.Namespace) -> int:
    # WT-LIST (FR-WT-1) — READ-ONLY: every git worktree of this repo joined to its owning session,
    # with a staleness verdict. It creates nothing, removes nothing, and deliberately does NOT
    # `git worktree prune` (that is FR-WT-2/3, 0.0.17) — a lister must not mutate what it lists.
    # It also does not `SR.touch()`: unlike `windows`, this surface registers no session.
    # Renders the SAME report the `worktree_list` MCP tool returns, so the two cannot disagree.
    # Degrade-clean: not a git repo / git absent / an unreadable registry ⇒ one honest line and a
    # CLEAN exit (0) — the answer is a legitimate read-only answer, not a command failure.
    from ..worktree_list import build_worktree_report
    surface = _load_surface(args.path)
    report = build_worktree_report(surface)
    print(report.render(ascii_only=getattr(args, "ascii", False)))
    return 0


def cmd_worktree_clean(args: argparse.Namespace) -> int:
    # WT.S3 FR-WT-2 — PREVIEW the plan (merged + clean + no live session → remove; directory gone →
    # prune; everything else KEPT with its reason), then ask (fail-closed read_yes_no) unless --yes.
    # Never automatic. Exit: 0 nothing to do / all done · 1 a removal failed or the human declined
    # with work pending · 2 not a git repo / git unavailable.
    from .. import worktree_manage as WM
    surface = _load_surface(args.path)
    plan = WM.plan_worktree_clean(surface)
    print(plan.render())
    if not plan.ok:
        return 2
    if not plan.actionable:
        return 0
    if not args.yes:
        from ..prompt import read_yes_no
        if not read_yes_no(f"mokata · remove/prune the {len(plan.actionable)} worktree(s) marked "
                           f"above? (the branches are kept; only the worktrees go)",
                           "clean the worktrees?"):
            print("mokata worktree clean: declined — nothing was removed.")
            return 1
    outcome = WM.apply_worktree_clean(surface, plan)
    print(outcome.render("clean"))
    return 0 if outcome.ok else 1


def cmd_worktree_remove(args: argparse.Namespace) -> int:
    # WT.S3 FR-WT-3 — remove ONE worktree. Refuses the main checkout and a live session always;
    # refuses dirty / unmerged unless --force. Asks (fail-closed) unless --yes. The branch is kept.
    from .. import worktree_manage as WM
    surface = _load_surface(args.path)
    row, refusal = WM.check_remove(surface, args.target, force=args.force)
    if row is None or refusal:
        print(f"mokata worktree remove: refused — {refusal}" if row is not None
              else f"mokata worktree remove: {refusal}")
        return 1
    if not args.yes:
        from ..prompt import read_yes_no
        forced = " (FORCED: uncommitted / unmerged work in it is discarded)" if args.force else ""
        if not read_yes_no(f"mokata · remove worktree {row.path} (branch "
                           f"'{row.branch or '(detached)'}' is kept){forced}?",
                           "remove the worktree?"):
            print("mokata worktree remove: declined — nothing was removed.")
            return 1
    outcome = WM.remove_worktree(surface, args.target, force=args.force)
    print(outcome.render("remove"))
    return 0 if (outcome.ok and (outcome.removed or outcome.pruned)) else 1


def cmd_worktree_merge(args: argparse.Namespace) -> int:
    # 0.0.27 P21 (ID-MERGE-GATED) — the gated merge, CLI face of `merge_gate` (the IDE and MCP call
    # the same functions). No --proposal: print the plan + evidence; when nothing blocks, propose
    # it (approve with `mokata approve <id>`). --proposal: run the approved merge. --recover: decide
    # from git truth what an interrupted merge left, and finish or report it.
    from .. import merge_gate as MG
    from .. import merge_run as MGR
    root = os.path.abspath(args.path)
    if args.recover:
        out = MGR.recover(root, args.recover, unlock_proposal=args.unlock_proposal or "")
        print(f"mokata worktree merge --recover: {out.state} — {out.message}")
        if out.facts.get("command"):
            print(f"  approve: {out.facts['command']}  then: mokata worktree merge --recover "
                  f"{args.recover} --unlock-proposal {out.facts['proposal_id']}")
        return 0 if out.state in (MG.MERGED, MG.NOT_MERGED) else 1
    if args.proposal:
        ok, code, reason = MG.ready_to_run(root, args.proposal)
        if not ok:
            print(f"mokata worktree merge: refused ({code}) — {reason}")
            return 1
        out = MGR.run_merge(root, args.proposal)
        print(f"mokata worktree merge: {out.state} — {out.message}")
        return 0 if out.merged else 1
    if not args.target:
        print("mokata worktree merge: name the worktree (path or branch), or --proposal / --recover")
        return 2
    message = None
    if args.message_file:
        with open(args.message_file, encoding="utf-8") as fh:
            message = fh.read()
    try:
        plan = MG.plan_merge(root, args.target, args.strategy, message)
    except MG.MergeGateError as exc:
        print(f"mokata worktree merge: {exc}")
        return 2
    print(plan.render())
    if not plan.ok:
        print(f"mokata worktree merge: {plan.state} — nothing was proposed")
        return 1
    prop = MG.propose(root, plan)
    print(f"\nproposed — approve it in your terminal: {prop['command']}\n"
          f"then run it: mokata worktree merge --proposal {prop['proposal_id']}")
    return 0


def cmd_worktree_merge_override(args: argparse.Namespace) -> int:
    # 0.0.27 P21 — a HUMAN's evidence override for one worktree at its current head (waives only
    # "no mokata run is bound"). Asked on the terminal, fail-closed; there is no --yes: an agent
    # cannot file it.
    from .. import merge_gate as MG
    from ..prompt import read_yes_no
    from ..ide.review_context import ide_actor as os_user
    root = os.path.abspath(args.path)
    try:
        a = MG.override_args(root, args.target, args.reason)
    except MG.MergeGateError as exc:
        print(f"mokata worktree merge-override: {exc}")
        return 1
    if not read_yes_no(f"mokata · allow merging {a['worktree']} at {a['head'][:12]} WITHOUT run "
                       f"evidence (tests and review are not checked)? reason: {a['reason']}",
                       "file the override?"):
        print("mokata worktree merge-override: declined — nothing was recorded.")
        return 1
    try:
        rec = MG.file_override(root, args.target, args.reason, actor=os_user())
    except MG.MergeGateError as exc:
        print(f"mokata worktree merge-override: {exc}")
        return 1
    print(f"mokata worktree merge-override: recorded {rec['id']} for {rec['head'][:12]} — it dies "
          f"when the branch moves")
    return 0


def cmd_worktree_test(args: argparse.Namespace) -> int:
    # 0.0.27 P21 — mokata's full-suite runner in a session worktree: the merge's test evidence.
    # 0.0.28 F — then the spec legs (spec-awareness, spec-drift) in the same worktree, recorded as
    # the merge's spec evidence. A red suite does not skip them; Ctrl-C records nothing (exit 2).
    from .. import ci_check as CI
    from .. import merge_spec as MSL
    from .. import merge_suite as MS
    from ..knowledge.cancel import Cancelled
    from ..merge_gate import MergeGateError
    try:
        with CI.cancel_on_sigint(planned=("the suite run", "the spec legs")):
            res = MSL.run_suite_and_leg(os.path.abspath(args.path), args.target)
    except Cancelled as exc:
        print(f"mokata worktree test: {exc}")
        return CI.CANCELLED_EXIT
    except (MS.SuiteError, MSL.SpecLegError, MergeGateError) as exc:
        print(f"mokata worktree test: {exc}")
        return 1
    t = res["tree"]
    print(res["output"][-4000:])
    print(f"mokata worktree test: {'PASSED' if res['passed'] else 'FAILED'} (exit {res['exit_code']}) "
          f"`{res['command']}` at {str(t.get('head_after'))[:12]} — recorded for run {res['run']}")
    leg = res["spec_leg"]
    bad = False
    for x in leg["legs"]:
        word = ("DEGRADED" if x["degraded"] else
                {"pass": "passed", "block": "BLOCKS", "absent": "NOT CHECKED"}[x["status"]])
        bad = bad or x["degraded"] or x["status"] == "block"
        print(f"  spec leg {x['name']}: {word} — {x['summary']}"
              + (f" — {x['unblock']}" if x["status"] == "block" and x["unblock"] else ""))
    print(f"mokata worktree test: spec legs recorded for run {leg['run']} at "
          f"{str(leg['head'])[:12]}")
    return 0 if res["passed"] and not bad else 1


def cmd_resume(args: argparse.Namespace) -> int:
    # Stage 50 — PREVIEW where a run resumes (read-only): the phase + the gate that still
    # applies. mokata never auto-runs the pipeline; the gates hold on resume.
    from ..pipeline import PHASE_GATES
    from ..progress import build_progress
    from ..run_resolver import resolve_run, unresolved_reason
    surface = _load_surface(args.path)
    # RUN-ID-DRIFT — resume reads THE resolver. An ambiguous repo is told to name a run rather than
    # handed an arbitrary one to resume, which is how a resume landed in someone else's pipeline.
    res = resolve_run(surface.root, run_id=args.id)
    rid = res.run_id
    if rid is None:
        print("mokata resume: no run to resume — " + unresolved_reason(res, flag="--id"))
        return 0
    progress = build_progress(surface.state, run_id=rid)
    if not progress.active:
        print(f"mokata resume: {progress.message}")
        return 0
    if progress.complete:
        print(f"mokata resume: run '{rid}' is complete — nothing to resume.")
        return 0
    phase = progress.current
    gate = PHASE_GATES.get(phase)
    print(f"mokata resume: run '{rid}' — [{progress.done}/{progress.total}] phases passed.")
    print(f"  resume at: '{phase}'"
          + (f" (the '{gate.id}' gate still applies — {gate.kind})" if gate else ""))
    print(localize_commands(f"  continue with: mokata enter {phase}   (or /mokata:{phase}) — gates hold.", surface.root))
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    # 0.0.27 WATCH-FOLD (Jas, UX-REVIEW #46) — ONE browser window: watching a run in a browser IS
    # the IDE's Sessions screen. settings.ux.progress picks where: `terminal` (default) prints the
    # lanes, `ide` opens the IDE on Sessions, `both` does both; `--open` adds the IDE to any tier.
    # The IDE already serving this repo is re-used (`open_or_focus`), never a second server.
    from ..progress import UX_BOTH, UX_IDE, UX_TERMINAL, ux_progress
    surface = _load_surface(args.path)
    tier, refused = ux_progress(surface)
    if refused is not None:
        # The manifest is the user's: a value that is not a tier is refused, never guessed at.
        print(f"mokata watch: refused — settings.ux.progress={refused!r} in this repo's manifest "
              f"is not a tier (terminal | ide | both); the HTML dashboard it may have named was "
              f"folded into the IDE. Fix it with: mokata config set settings.ux.progress ide",
              file=sys.stderr)
        return 2
    if tier in (UX_TERMINAL, UX_BOTH):
        from ..progress import build_run_lanes, render_lanes
        ledger = AuditLedger.from_mokata_dir(surface.mokata_dir)
        rl = build_run_lanes(surface.state, ledger=ledger, run_id=args.run, root=surface.root)
        print(render_lanes(rl))
    if not (args.open or tier in (UX_IDE, UX_BOTH)):
        return 0
    return _watch_in_ide(surface.root, args.run, browser=not args.no_browser)


def _run_session(root: str, run: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """`(run, session)` — the run being watched (`--run`, else the resolver's answer) and the most
    recently active Claude session working on it, which the Sessions screen then focuses. Either is
    None when there is no answer: the screen then opens on the session list, it never guesses."""
    from ..ide.sessions import sessions
    from ..run_resolver import resolve_run
    rid = resolve_run(root, run_id=run).run_id
    if not rid:
        return None, None
    rows = [r for r in sessions(root, transcripts=False) if r.run == rid]
    return rid, (max(rows, key=lambda r: r.last).id if rows else None)


def _watch_in_ide(root: str, run: Optional[str], browser: bool) -> int:
    from ..errors import RecordRefused
    from ..ide.launch import open_or_focus
    root = os.path.realpath(root)
    rid, session = _run_session(root, run)
    try:
        launched = open_or_focus(root, session, browser=browser, screen="sessions")
    except ImportError:
        from ..ide.serving import INSTALL_LINE
        print(INSTALL_LINE, file=sys.stderr)
        return 3
    except RecordRefused as exc:      # 0.0.29 H-a round 2 (M4): named, never a traceback
        print(f"mokata watch: {exc.line()}", file=sys.stderr)
        return 1
    except RuntimeError as exc:
        print(f"mokata watch: {exc}", file=sys.stderr)
        return 1
    what = (f"run {rid}" + (f", session {session[:8]}" if session else " (no session has "
            "written for it yet)")) if rid else "every session (no run resolved)"
    print(f"mokata watch: Sessions, {what}")
    launched.say()           # 0.0.30 F1: the address; a one-time link only to a person's terminal
    return 0


def cmd_govern(args: argparse.Namespace) -> int:
    # Stage 48 — write the self-contained governance view (rules + memory-by-kind +
    # read/write ratio + pending proposals + Stage 60 "since last session" diff). Read-only;
    # never mutates state. The manage commands are surfaced, not run. `--live` re-writes it on an
    # interval with a self meta-refresh. (0.0.27 WATCH-FOLD: `--live` no longer waits on the
    # deleted `dashboard` tier of settings.ux.progress — the flag is the person's own ask.)
    from ..governance_view import write_governance_dashboard
    surface = _load_surface(args.path)
    live = getattr(args, "live", False) and not getattr(args, "once", False)
    refresh = 2 if live else None
    path = write_governance_dashboard(surface, refresh_secs=refresh)
    print(f"mokata govern: wrote {path}")
    print("  a view of the governed state; it writes only its own page. Manage it via the surfaced "
          "`mokata memory edit` commands.")
    if args.open:
        import webbrowser
        webbrowser.open("file://" + os.path.abspath(path))
    if not live:
        return 0
    # Live mode: rewrite the file on an interval; the page meta-refreshes itself. Read-only.
    print("mokata govern: live — refreshing every 2s (Ctrl-C to stop).")
    try:
        import time
        while True:
            time.sleep(2)
            write_governance_dashboard(surface, refresh_secs=refresh)
    except KeyboardInterrupt:
        print("\nmokata govern: stopped.")
    return 0


def register(sub, common):
    p_prog = add_command(sub, "progress", group="sessions", neighbour="watch", parents=[common],
        help='show the run-progress tracker (done/current/pending); read-only (not `watch`, which keeps it live in the terminal or the IDE)',
    )
    p_prog.add_argument("--run", default=None,
                        help="a specific run id (default: the active/most-recent run)")
    p_prog.add_argument("--ascii", action="store_true",
                        help="ASCII glyphs ([x]/[>]/[ ]) instead of unicode")
    p_prog.add_argument("--lanes", action="store_true",
                        help="parallel-aware multi-lane view (one line per concurrent lane)")
    p_prog.set_defaults(func=cmd_progress)

    # Stage 6b — `mokata progress mark <stage>`: append a user-stage transition to the
    # append-only progress-event log (observability, UNGATED). A nested sub-action, so the
    # top-level command set (and the Stage-54e parity matrix) still sees one `progress`
    # command; bare `mokata progress` keeps its default (the tracker) since this sub-action
    # is optional, not required.
    prog_sub = p_prog.add_subparsers(dest="progress_action")
    from ..progress import STAGE_BADGE_STAGES
    p_mark = prog_sub.add_parser(
        "mark", parents=[common],
        help="record entering a user-stage (brainstorm/spec/develop/review/ship) in the "
             "append-only progress log (writes directly, with no prompt)",
    )
    p_mark.add_argument("stage", choices=list(STAGE_BADGE_STAGES),
                        help="the user-stage being entered")
    # RUN-ID-DRIFT — the same `--run` spelling as `record-review` / `review-status` / `progress`.
    # A mark is a WRITE into a run's history, so when resolution is ambiguous this is the remedy
    # the refusal names; without it the user would be told to name a run they could not name.
    p_mark.add_argument("--run", default=None,
                        help="the run this stage mark belongs to (default: the run resolved for "
                             "this session)")
    p_mark.set_defaults(func=cmd_progress_mark)

    # 0.0.22 C1 — `mokata progress finish --landing <how>`: the ship-completion event, recorded by
    # /mokata:ship once the human has chosen how to land the run. Observability tier (append-only,
    # UNGATED) like `mark`, but it refuses — exit 1 — rather than record a finish keyed to no run.
    from ..progress_events import LANDINGS
    p_fin = prog_sub.add_parser(
        "finish", parents=[common],
        help="record that the run is over and how it was landed (merged/pr/kept/discarded) in "
             "the append-only progress log (writes directly, with no prompt)",
    )
    p_fin.add_argument("--landing", default=None, choices=list(LANDINGS),
                       help="how the human chose to land the run (required unless --idle-days)")
    p_fin.add_argument("--idle-days", type=float, default=None, metavar="N",
                       help="retire every unshipped, not-live, unclaimed, unbound run idle more "
                            "than N days: proposes ONE retirement a person approves (`mokata "
                            "approve <id>`), then redeem it with --proposal <id>. Files stay")
    p_fin.add_argument("--proposal", default="",
                       help="with --idle-days: redeem this approved retirement (the set is "
                            "re-derived and must be byte-equal)")
    p_fin.add_argument("--run", default=None,
                       help="the run being finished (default: the run resolved for this session)")
    p_fin.set_defaults(func=cmd_progress_finish)

    # 0.0.22 D2 (HP.S2) — `mokata progress working-set [--note TEXT] [--run ID]`: the run's one
    # keyed working-memory object (the CLI twin of the MCP `working_set` tool).
    p_ws = prog_sub.add_parser(
        "working-set", parents=[common],
        help="show the run's working set (phase, spec/approach refs, touched files, notes); "
             "--note appends a note for the next phase",
    )
    p_ws.add_argument("--note", default=None, help="append one short note first")
    p_ws.add_argument("--run", default=None,
                      help="the run (default: the run resolved for this session)")
    p_ws.set_defaults(func=cmd_progress_working_set)

    # Stage 6r — `mokata progress record-review` / `review-status`: the closing review's
    # verdict is persisted as a `review_verdict` event in the SAME log (one persistence layer),
    # and ship reads it back. Both are nested sub-actions (like `mark`), so the top-level
    # command set + the Stage-54e parity matrix still see one `progress` command.
    p_rec = prog_sub.add_parser(
        "record-review", parents=[common],
        help="persist the closing review's verdict (passed/failed, independent?) in the "
             "append-only progress log (writes directly, with no prompt)",
    )
    outcome = p_rec.add_mutually_exclusive_group(required=True)
    outcome.add_argument("--passed", action="store_true", help="the review passed")
    outcome.add_argument("--failed", action="store_true", help="the review failed (findings)")
    p_rec.add_argument("--independent", action="store_true",
                       help="the review ran as a fresh-context subagent (vs the inline "
                            "two-pass)")
    p_rec.add_argument("--findings", default=None,
                       help="optional finding count / summary to record with the verdict")
    # SL.S3 (0.0.22 C2) — the number that makes "caught at review" MEASURABLE. Omitted is not zero:
    # the run's rate then reads "not measured".
    p_rec.add_argument("--blocking", type=int, default=None,
                       help="how many Blocking findings this review raised (0 if none) — what "
                            "review caught that the loop did not; omitted leaves the run's "
                            "caught-at-review rate unmeasured")
    # REVIEW-FIX.R1 — the record-key, mirrored on `review-status` (the read-key). Same spelling as
    # `progress --run` / `watch --run`.
    p_rec.add_argument("--run", default=None,
                       help="the run this verdict belongs to (default: the run resolved for this "
                            "session; ship reads back the SAME run)")
    p_rec.set_defaults(func=cmd_progress_record_review)

    # R4 (0.0.26) — `mokata progress fix-attempt --failure SIG --failed|--passed`: the 3-fix breaker's
    # record (run-state, UNGATED). The develop/debug skills record each fix attempt here.
    p_fix = prog_sub.add_parser(
        "fix-attempt", parents=[common],
        help="record one fix attempt at a failure; three FAILED attempts at the same failure trip "
             "the breaker (implementation writes blocked until it is fixed or a human overrides)",
    )
    p_fix.add_argument("--failure", required=True,
                       help="the failure the fix aimed at: the failing test id or the error line")
    fix_outcome = p_fix.add_mutually_exclusive_group(required=True)
    fix_outcome.add_argument("--failed", action="store_true", help="the failure is still there")
    fix_outcome.add_argument("--passed", action="store_true", help="the fix worked")
    p_fix.add_argument("--run", default=None,
                       help="the run (default: the run resolved for this session)")
    p_fix.set_defaults(func=cmd_progress_fix_attempt)

    # R1 (0.0.26) — `mokata progress test-run`: the recorded test evidence the Stop gate reads.
    p_tr = prog_sub.add_parser(
        "test-run", parents=[common],
        help="run tests through mokata and record what the test runner reports (needs your "
             "approval passphrase) — the evidence the TDD and Stop gates read",
    )
    p_tr.add_argument("tests", nargs="*", default=None,
                      help="the FULL test id(s) to run, path::Class::test (pytest's node id); each "
                           "runs as `<settings.baseline.test_command> <id>`")
    p_tr.add_argument("--ac", action="append", default=None,
                      help="AC=TEST — map an acceptance criterion to a test id (repeatable); the "
                           "test is run too")
    p_tr.add_argument("--run", default=None,
                      help="the run (default: the run resolved for this session)")
    p_tr.set_defaults(func=cmd_progress_test_run)

    # R6 (0.0.26) — `mokata progress models`: the tier per role, and the run's recorded tiers/usage.
    p_models = prog_sub.add_parser(
        "models", parents=[common],
        help="show the model tier each mokata role uses here, and what the run's subagents were "
             "spawned with and actually used (read-only)",
    )
    p_models.add_argument("--run", default=None,
                          help="the run (default: the run resolved for this session)")
    p_models.set_defaults(func=cmd_progress_models)

    p_rs = prog_sub.add_parser(
        "review-status", parents=[common],
        help="print ship's review gate from the persisted verdict; exits non-zero when ship "
             "must BLOCK (no verdict, or review failed)",
    )
    p_rs.add_argument("--run", default=None,
                      help="read THIS run's verdict (default: the run resolved for this session; "
                           "an unresolvable run BLOCKS rather than reading another run's verdict)")
    p_rs.add_argument("--caught", action="store_true",
                      help="also print what review caught vs what the gates caught in the loop, "
                           "for this run and across runs")
    p_rs.set_defaults(func=cmd_progress_review_status)

    p_sessions = add_command(sub, "sessions", group="sessions", engage='Engage when you want to list the pipeline runs in this repo, past and active, with the phases each passed and where it would resume', not_='for the live Claude Code windows (that is windows)', neighbour="windows", parents=[common],
        help='list past + active pipeline runs (id, phases passed, resume point); read-only (not `windows`, which lists the live Claude Code windows)',
    )
    p_sessions.set_defaults(func=cmd_sessions)

    p_windows = add_command(sub, "windows", group="sessions", engage='Engage when several Claude Code windows are open on this repo and you want to see which are alive or stale and what phase each is in', not_='for the pipeline runs (that is sessions)', neighbour="sessions", parents=[common],
        help="list the live Claude Code windows on this repo (id, started, alive/stale, phase); changes nothing but mokata's own window record (not `sessions`, which lists pipeline runs)",
    )
    p_windows.set_defaults(func=cmd_windows)

    p_worktree = add_command(sub, "worktree", group="sessions", engage='Engage when you want this session to work in its own git worktree, isolated from other windows, or to list, clean, remove or merge session worktrees', not_='for git branching strategy in general (that is git)', parents=[common],
        help="isolate a session's working tree with a git worktree (create, list, clean, remove, merge)",
    )
    wt_sub = p_worktree.add_subparsers(dest="worktree_command", required=True)
    p_wt_create = wt_sub.add_parser(
        "create", parents=[common],
        help="create a git worktree for this session (asks the scope, recommends a name, confirms)",
    )
    p_wt_create.add_argument("topic", nargs="?", default=None,
                             help="what this session is working on (the scope; asked if omitted)")
    p_wt_create.add_argument("--yes", action="store_true",
                             help="approve non-interactively (the durable git worktree add)")
    p_wt_create.set_defaults(func=cmd_worktree_create)
    p_wt_list = wt_sub.add_parser(
        "list", parents=[common],
        help="list this repo's git worktrees joined to their sessions, with a staleness "
             "verdict (read-only; creates, prunes and removes nothing)",
    )
    p_wt_list.add_argument("--ascii", action="store_true",
                           help="ASCII-only output (no box-drawing/arrow glyphs)")
    p_wt_list.set_defaults(func=cmd_worktree_list)
    p_wt_clean = wt_sub.add_parser(
        "clean", parents=[common],
        help="preview and remove stale worktrees (merged + clean + no live session) and prune "
             "vanished ones (asks first; branches are kept)",
    )
    p_wt_clean.add_argument("--yes", action="store_true",
                            help="approve non-interactively (removes only what the preview marks)")
    p_wt_clean.set_defaults(func=cmd_worktree_clean)
    p_wt_remove = wt_sub.add_parser(
        "remove", parents=[common],
        help="remove ONE worktree (asks first; refuses a live session, and a dirty or unmerged "
             "one unless --force; the branch is kept)",
    )
    p_wt_remove.add_argument("target", help="the worktree path, its `list` label, or its branch")
    p_wt_remove.add_argument("--force", action="store_true",
                             help="discard uncommitted / unmerged work (never overrides a live "
                                  "session)")
    p_wt_remove.add_argument("--yes", action="store_true",
                             help="approve non-interactively")
    p_wt_remove.set_defaults(func=cmd_worktree_remove)
    p_wt_merge = wt_sub.add_parser(
        "merge", parents=[common],
        help="the GATED merge of a session worktree into the main checkout's branch: evidence at "
             "its head, then your approval (`mokata approve <id>`), then --proposal runs it",
    )
    p_wt_merge.add_argument("target", nargs="?", default="",
                            help="the worktree's path or branch")
    p_wt_merge.add_argument("--strategy", default="merge-commit",
                            choices=["merge-commit", "squash", "ff"])
    p_wt_merge.add_argument("--message-file", default="",
                            help="the merge commit message (default: drafted from the spec)")
    p_wt_merge.add_argument("--proposal", default="", help="run this APPROVED merge proposal")
    p_wt_merge.add_argument("--recover", default="", metavar="MERGE_ID",
                            help="finish or report an interrupted merge, from git truth. After a crash, never "
                                 "`git commit` with the lock deleted by hand (it reverts the merge): "
                                 "run this instead")
    p_wt_merge.add_argument("--unlock-proposal", default="",
                            help="with --recover: the approved removal of mokata's stale index lock")
    p_wt_merge.set_defaults(func=cmd_worktree_merge)
    p_wt_override = wt_sub.add_parser(
        "merge-override", parents=[common],
        help="(human, terminal only) allow merging a worktree with NO mokata run bound, at its "
             "current head; dies when the branch moves",
    )
    p_wt_override.add_argument("target", help="the worktree's path or branch")
    p_wt_override.add_argument("--reason", required=True, help="why (kept in the audit ledger)")
    p_wt_override.set_defaults(func=cmd_worktree_merge_override)
    p_wt_test = wt_sub.add_parser(
        "test", parents=[common],
        help="run the FULL configured test command in a session worktree and record it as the "
             "merge's test evidence",
    )
    p_wt_test.add_argument("target", help="the worktree's path or branch")
    p_wt_test.set_defaults(func=cmd_worktree_test)

    p_resume = add_command(sub, "resume", group="sessions", neighbour="progress", parents=[common],
        help='preview where a run resumes: the phase + the gate that still applies (not `progress`, which shows the whole tracker)'    )
    p_resume.add_argument("id", nargs="?", default=None,
                          help="run id to resume (default: the active/most-recent run)")
    p_resume.set_defaults(func=cmd_resume)

    p_watch = add_command(sub, "watch", group="sessions", neighbour="progress", parents=[common],
        help="watch the run live: its terminal lanes, or (--open / settings.ux.progress ide|both) the IDE's Sessions screen, re-using the IDE already open for this repo (not `progress`, which prints once)",
    )
    p_watch.add_argument("--open", action="store_true",
                         help="open the IDE on its Sessions screen for this run (starts it, or "
                              "re-uses the one serving this repo)")
    p_watch.add_argument("--no-browser", action="store_true",
                         help="with --open: print the IDE link instead of launching a browser")
    p_watch.add_argument("--run", default=None,
                         help="a specific run id (default: the active/most-recent run)")
    p_watch.set_defaults(func=cmd_watch)

    p_govern = add_command(sub, "govern", group="governance", parents=[common],
        help="write a clickable local HTML view of the governed state "
             "(rules + memory by kind + pending proposals); changes no project file but the view",
    )
    p_govern.add_argument("--open", action="store_true",
                          help="open the dashboard in your browser after writing it")
    p_govern.add_argument("--live", action="store_true",
                          help="auto-refresh: re-write on an interval + self meta-refresh "
                               "(Ctrl-C to stop)")
    p_govern.add_argument("--once", action="store_true",
                          help="write a single static snapshot and exit (no live loop)")
    p_govern.set_defaults(func=cmd_govern)


__all__ = [
    "RECORD_REVIEW_FAILED_EXIT",
    "review_recorded_line",
    "review_runless_line",
    "review_record_failed_line",
    "cmd_progress",
    "cmd_progress_mark",
    "cmd_progress_record_review",
    "cmd_progress_review_status",
    "cmd_sessions",
    "cmd_windows",
    "cmd_worktree_create",
    "cmd_worktree_list",
    "cmd_worktree_clean",
    "cmd_worktree_remove",
    "cmd_resume",
    "cmd_watch",
    "cmd_govern",
]
