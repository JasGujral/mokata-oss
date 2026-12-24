"""The gate-guard hook — the PreToolUse run-state gates (SI.1) and `pretooluse_verdict`, the one verdict both PreToolUse
hooks answer through.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.

Split out of `hook_cli.py` (0.0.32 SPLIT).
"""

from __future__ import annotations
from .swallow import swallowed

import json
import os
from . import hook_events, hook_io, hook_secret

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any, List, Optional, Tuple

# ======================================================================================
# gate-guard (PreToolUse, sync RUN-STATE GATE hook — SI.1 / A1)
# ======================================================================================
# The lock on the door doc 74 named: mokata's gates all fired INSIDE its MCP write tools, so the
# model could bypass every one of them by using its NATIVE Write/Edit. This hook runs on those
# native tools and blocks (exit 2) a write that violates a run-state gate — enforcement stops being
# advice the model may ignore and becomes an exit code it cannot.
#
# It is the I/O only; `gate_hook.check_write` is the decision (and is unit-tested without a
# subprocess). Sync + exit-2 is sanctioned here: this IS the gate class G4 reserves the hard block
# for. The overriding contract is FAIL-OPEN — a hook that wedges the editor would be uninstalled,
# and an uninstalled gate enforces nothing — so EVERY uncertainty (no mokata repo, no run,
# ambiguous window, unreadable state, a bug in our own code) exits 0.


def gate_guard_main(argv: Optional[List[str]] = None) -> int:
    """Block a native file-mutation tool call that violates a persisted run-state gate — and, ahead
    of that, ANY write to installed or out-of-workspace code (SELF-PROTECT, 0.0.16 stage 3).

    Reads the PreToolUse envelope on stdin (`tool_input` for the target path, `cwd` for the repo,
    `session_id` for the once-per-window notice). Exit 2 + a one-line actionable reason on a
    violation; exit 0 otherwise. Never raises: the outermost `except` is the fail-open floor.

    TWO independent decisions live here, in this order and for a reason:
      1. SELF-PROTECT — keys on the TARGET PATH alone (`selfprotect.check_target`), so it runs
         BEFORE `find_mokata_root` and before every run-state gate. Those gates are positively
         triggered and this hook exits 0 on a non-mokata cwd, which is precisely why a
         `site-packages` edit was never examined: it is never inside a mokata repo, and never
         inside a run. Security class, never overridable.
      2. the SI.1 run-state gates — unchanged, in their existing order, on their existing signals."""
    args = hook_io._parse_flags(argv, "mokata run-state gate (sync gate hook)", [
        ("--path", dict(default=None, help="target path (bypasses stdin; for testing)")),
        ("--cwd", dict(default=None, help="repo dir (bypasses stdin; for testing)")),
        ("--command", dict(default=None,
                           help="Bash command (bypasses stdin; for testing the self-protect lane)")),
    ])
    from .degrade import FAILURE_ENGINE, note_degraded     # D5: at the top, never in the handler

    try:
        # Imported lazily (like secret-guard's engine import) so a half-installed environment
        # degrades to a clean no-op instead of crashing a hook. The module's own import surface is
        # SI.2-cheap: stdlib + state + tdd_state — no engine, no govern, no config.
        from .gate_hook import (bash_command, check_write, find_mokata_root, notice_once,
                                target_content, target_path)
        from .selfprotect import (bash_write_targets, check_target, render_refusal,
                                  workspace_root_for)

        cwd, session_id, path = args.cwd or os.getcwd(), "", args.path
        command = args.command
        content = ""
        tool_name, agent_id = "", None
        payload_id = ""
        tool_input: Any = None
        transcript = ""
        if args.path is None and args.command is None:
            raw = hook_io._read_stdin_bounded(hook_io._STDIN_READ_TIMEOUT_SECS)
            payload = {}
            if raw and raw.strip():
                try:
                    loaded = json.loads(raw)
                    payload = loaded if isinstance(loaded, dict) else {}
                except (ValueError, TypeError):
                    payload = {}                  # unparseable envelope -> nothing to gate on
            cwd = args.cwd or payload.get("cwd") or os.getcwd()
            sid = payload.get("session_id")
            session_id = sid if isinstance(sid, str) else ""
            tp = payload.get("transcript_path")
            transcript = tp if isinstance(tp, str) else ""
            tool_input = payload.get("tool_input")
            path = target_path(tool_input)
            # SI-DEV — the envelope carries the TEXT about to be written, and this hook used to
            # throw it away. It is what lets the scope gate see a deferred feature being added to an
            # otherwise-authorized file (the incident's actual shape). Matched against literal
            # markers only; never interpreted, never sent anywhere.
            content = target_content(tool_input)
            command = bash_command(tool_input)
            tool_name = payload.get("tool_name") if isinstance(payload.get("tool_name"), str) else ""
            payload_id = payload.get("tool_use_id") if isinstance(payload.get("tool_use_id"), str) \
                else ""
            # D4 — Claude Code puts `agent_id` on a tool call made INSIDE a subagent.
            agent_id = payload.get("agent_id") if isinstance(payload.get("agent_id"), str) else None
            # RUN-REG (0.0.22 C1) — the MODEL invoking the brainstorm skill is the second way a
            # session asks for a pipeline (a typed `/mokata:brainstorm` is the first, recorded by
            # user-prompt-submit). Record the intent and stop: a Skill call writes no file.
            if payload.get("tool_name") == "Skill":
                _record_skill_intent(cwd, session_id, tool_input)
                from .route_ledger import record_skill_call   # RT-10: names only, never blocks
                record_skill_call(cwd, tool_input)
                return 0

        # ---- 0 · HUMAN ACTS (0.0.30 TR-1, lane B). A tool call that would run `mokata approve`,
        # `gate override`, `progress test-run`, a trusted `config set` — through Bash, PowerShell,
        # Monitor, or a host tool that types into a person's terminal — is refused EARLY, in every
        # session, with why. FRICTION, not the property: the property is the approval passphrase
        # (`human_acts`), which no tool can type. So this lane FAILS OPEN, loudly, on a command it
        # cannot read (an unbalanced quote must not wedge every Bash call that names mokata).
        lane0 = _human_act_refusal(tool_name, tool_input, command or "")
        if lane0:
            hook_io._err(lane0 + "\n")
            return hook_io.BLOCK_EXIT

        # ---- 1 · SELF-PROTECT. Target path only, BEFORE find_mokata_root and every run-state
        # gate. `_SOURCE_EXTS` is deliberately NOT consulted: that filter is what keeps a README
        # edit from tripping a methodology gate, and inheriting it here would leave
        # `settings.json` / `hooks.json` / `manifest.json` — the files that switch mokata's own
        # enforcement OFF — outside the block entirely.
        protect_root = workspace_root_for(cwd)
        for target in ([path] if path else []) + bash_write_targets(command or ""):
            # `base_dir=cwd`: a RELATIVE target is relative to the cwd the TOOL acts in (the
            # envelope's), never to this hook process's own cwd — see `resolve_target`.
            verdict = check_target(target, workspace_root=protect_root, base_dir=cwd)
            if verdict.blocked:
                hook_io._err(render_refusal(verdict) + "\n")
                return hook_io.BLOCK_EXIT

        # ---- 1a · GIT-CONTROL (0.0.27 SEC-HARDEN, P2). A write to git's hooks or config — what git
        # EXECUTES, later, as whoever commits — waits for a human's `mokata approve` of exactly this
        # call. Like self-protect it keys on the destination alone, in every session, before any
        # run-state gate; unlike self-protect it is approvable (it is a P2 gate, not a fence).
        from .git_control import hits as git_control_hits
        from .git_control import refusal as git_control_refusal
        bash = None
        if command:
            from .bash_lane import analyze
            bash = analyze(command, cwd)          # D5 — bare names included, resolved against cwd
        # The bash lane's targets follow a literal `cd` (`cd .git/hooks && echo x > pre-commit` is
        # judged at .git/hooks/pre-commit); self-protect's parser adds what it alone sees.
        gc_hits = git_control_hits(cwd, path, (list(bash.targets) if bash else []) +
                                   bash_write_targets(command or ""), command or "")
        if gc_hits:
            refusal = git_control_refusal(cwd, session_id, gc_hits, tool_name, tool_input,
                                          command or "", path)
            if refusal:
                hook_io._err(refusal + "\n")
                return hook_io.BLOCK_EXIT

        # ---- 1b · the SUBAGENT CONTRACT (HP.S3, 0.0.22 D4). Only a call made inside a subagent,
        # or a call that STARTS one, is judged; everything else passes straight through.
        if agent_id is not None or tool_name in _SPAWN_TOOLS:
            refusal = _subagent_contract_refusal(
                cwd, session_id, agent_id, tool_name, path,
                list(bash.targets) if bash else [],
                (bash.unreadable + bash.mutates) if bash else ())
            if refusal:
                hook_io._err(refusal + "\n")
                return hook_io.BLOCK_EXIT
        if tool_name in _SPAWN_TOOLS:
            # ---- 1b+ · R6 (0.0.26) — a mokata ROLE's subagent names its model tier, at or above
            # the role's floor; the tier is recorded for the run.
            refusal = _model_tier_lane(cwd, session_id, tool_input, transcript)
            if refusal:
                hook_io._err(refusal + "\n")
                return hook_io.BLOCK_EXIT

        # ---- 1b' · MOKATA'S OWN RUN RECORD (0.0.22 verification, D4-forge). The state directory
        # holds the evidence the gates trust — which subagent finished, which test failed, which
        # run a session holds. mokata writes it; an agent tool call never does (no skill asks it
        # to). A Write or a Bash redirect into it is refused in every session.
        refusal = _own_record_refusal(cwd, ([path] if path else []) +
                                      (list(bash.targets) if bash else []), command or "", bash)
        if refusal:
            hook_io._err(refusal + "\n")
            return hook_io.BLOCK_EXIT

        # ---- 1b'' · SESSION WORKTREES (0.0.26 P31). Bind this session to the worktree its cwd is in
        # (the hook `cwd` follows the worktree; `${CLAUDE_PROJECT_DIR}` does not); refuse a write to
        # the main checkout until the session is in its own worktree (policy `always`); stamp a
        # Bash call's start for a session that is NOT in one (the fallback attribution window).
        refusal = _worktree_lane(cwd, session_id, tool_name, path,
                                 list(bash.targets) if bash else [], payload_id, agent_id)
        if refusal:
            hook_io._err(refusal + "\n")
            return hook_io.BLOCK_EXIT

        # ---- 1c · the BASH WRITE SIDE DOOR (SP-BLIND + HP.S4's Bash half, 0.0.22 D5). Every write a
        # command makes that mokata can SEE meets the same run-state gates as a native Write to that
        # path; one it cannot see is refused, but only in a session that is in a pipeline.
        if bash is not None and (bash.targets or bash.unreadable):
            refusal = _bash_lane_refusal(cwd, session_id, bash)
            if refusal:
                hook_io._err(refusal + "\n")
                return hook_io.BLOCK_EXIT

        if not path:
            return 0                              # no file target (or no envelope) -> nothing to do

        # ---- 2 · the SI.1 run-state gates. Untouched, including this fail-open floor.
        root = find_mokata_root(cwd)
        if root is None:
            return 0                              # not a mokata project -> zero cost, instant allow

        # P31 — a write inside a linked worktree is judged as the SAME repo path in the main
        # checkout (the spec's scope, test/implementation split and basename are tree-relative);
        # the run state is the one shared store `root` names.
        outcome = check_write(root, _main_equivalent(path, cwd, root), content=content,
                              session_id=session_id or None)

        if outcome.notice:
            once = notice_once(root, session_id, outcome.notice)
            if once:
                hook_io._err(once + "\n")

        if outcome.allowed:
            hook_events._snapshot_before(root, path, session_id, cwd)
            return 0
        _record_in_loop_catch(root, outcome, path, session_id)
        hook_io._err(f"BLOCKED [{outcome.gate}] {outcome.reason}\n")
        return hook_io.BLOCK_EXIT
    except Exception as exc:
        # FAIL OPEN, as ruled. A gate that breaks the harness is worse than a gate that misses one
        # write: the user can always re-run the tool, but they cannot edit through a crashed hook.
        # The `return 0` and the BROAD catch are both correct and both stay — a floor that only
        # catches the failures we predicted is not a floor.
        #
        # 0.0.30 C (§3d) — what was wrong was the CHANNEL. The D5 notice went to stderr at exit 0,
        # which Claude Code never shows. Now the failure is a `systemMessage` the user sees (a fixed
        # code and the exception CLASS only — never its text, which can carry a path or input) and a
        # `hooks-down.gate-guard` marker that session start, the status line and doctor repeat until
        # this hook runs cleanly again.
        swallowed()
        hook_io.HOOK_FAILED.append("engine-error")
        cls = type(exc).__name__
        try:
            from mokata_emit import note_hooks_down
            note_hooks_down("gate-guard", "engine-error", cls)
        except Exception:  # noqa: BLE001 — the message below still goes out
            swallowed()
            pass
        hook_io._system(f"mokata: the gate guard could not check this call (engine-error, {cls}) and let it "
                f"through — the run-state gate is failing open. Run `mokata doctor`.")
        return 0


def _main_equivalent(path: str, cwd: str, root: str) -> str:
    """P31 — `path` as the same repo-relative file under `root` when it lies inside a linked
    worktree of that repo; unchanged otherwise. Pure path math (one ancestor walk), never raises."""
    try:
        from .repo_identity import worktree_toplevel
        ab = os.path.abspath(path if os.path.isabs(path) else os.path.join(cwd, path))
        tree = worktree_toplevel(os.path.dirname(ab))     # an ancestor of `ab`, spelled the same
        from .fs_identity import same_entry
        if tree is None or same_entry(tree, root):
            return path
        from .repo_paths import name_of, path_of
        return path_of(root, name_of(ab, tree))
    except (OSError, ValueError):
        return path


def _worktree_lane(cwd: str, session_id: str, tool_name: str, path: Optional[str],
                   bash_targets: List[str], call_id: str, agent_id: Optional[str] = None) -> str:
    """P31 SESSION-WORKTREES at the gate: bind, refuse a main-checkout write under `always`, stamp
    a Bash call's start. "" = proceed. Silent on any fault (the gate's fail-open floor is the outer
    `except`; a binding that cannot be written is the next call's retry)."""
    if not session_id:
        return ""
    from .gate_hook import find_mokata_root
    root = find_mokata_root(cwd)
    if root is None:
        return ""
    from . import session_worktrees as SW
    if agent_id is None:
        # A subagent's call carries its PARENT's session id but its OWN cwd (an `isolation:
        # worktree` subagent has a worktree of its own): never re-point the session's binding.
        SW.bind(root, session_id, cwd)
    targets = ([path] if path else []) + list(bash_targets)
    refusal = SW.entry_refusal(root, cwd, session_id, targets)
    if refusal:
        return refusal
    if tool_name == "Bash" and call_id:
        SW.bash_begin(root, session_id, call_id, cwd)
    return ""


def _record_in_loop_catch(root: str, outcome: Any, path: str, session_id: str) -> None:
    """SL.S3 (0.0.22 C2) — a block keyed to a run is an IN-LOOP catch for that run: mokata caught
    it before review. Recorded so "caught at review vs in the loop" has a denominator. Silent and
    total: a lost record makes the run's figure smaller, never the write allowed.

    Credited ONLY when this session holds the run (its own bound claim) — 0.0.22 verification D-1:
    a second window with no claim is still policed by the repo's only run (so `/clear` is not a
    way around the gates), but its blocks are not that run's catches and must not inflate them."""
    try:
        rid = getattr(outcome, "run_id", None)
        if not rid or not session_id:
            return
        from .run_intent import CLAIM_BOUND, session_claim
        claim, claimed = session_claim(root, session_id)
        if claim != CLAIM_BOUND or claimed != rid:
            return
        from .progress_events import record_gate_block
        from .repo_paths import name_of
        from .tdd_state import state_dir
        try:
            rel = name_of(path if os.path.isabs(path) else os.path.join(root, path), root)
        except (ValueError, OSError):
            rel = os.path.basename(path)
        record_gate_block(state_dir(root), rid, outcome.gate or "", rel)
    except Exception:  # noqa: BLE001 — the block stands whether or not it was counted
        swallowed()
        pass


#: The tools that start a subagent (`subagent_contract.SPAWN_TOOLS`, restated so the hot path does
#: not import the contract module for every write; a test pins the two equal).
_SPAWN_TOOLS = ("Agent", "Task")


GATE_OWN_RECORD = "own-record"


def _human_act_refusal(tool_name: str, tool_input: Any, command: str) -> str:
    """Lane 0 (0.0.30 TR-1): the BLOCKED line when this tool call would run a human act; "" else.
    A command it cannot read fails OPEN with the loud degraded line (B §3.2, L1)."""
    try:
        from .human_acts_scan import ScanError, refusal, tool_acts
        try:
            acts = tool_acts(tool_name, tool_input, command)
        except ScanError as exc:
            from .degrade import FAILURE_INTERNAL, note_degraded
            note_degraded("gate-guard human-act lane", FAILURE_INTERNAL,
                          fallback="this command was not checked for a human act (approve, gate "
                                   "override, test-run); the approval passphrase still guards them",
                          fix="re-phrase the command so it parses", detail=str(exc))
            return ""
        return refusal(acts) if acts else ""
    except Exception as exc:  # noqa: BLE001 — fail open, loudly: the passphrase holds the property
        swallowed()
        from .degrade import FAILURE_ENGINE, note_degraded
        note_degraded("gate-guard human-act lane", FAILURE_ENGINE,
                      fallback="human acts were not refused early; the approval passphrase still "
                               "guards them", fix="Run `mokata doctor`", detail=str(exc))
        return ""


def _own_record_refusal(cwd: str, targets: List[str], command: str = "", bash: Any = None) -> str:
    """BLOCKED when an agent tool call would write, delete or move what mokata decides from — the run
    record `.mokata/temp_local/state/`, the manifest, the audit ledger, the approval passphrase file
    (0.0.30 TR-1), and writes into the project env's `bin/`/`Scripts/` (what the test runner runs) —
    in ANY session. Deleting the run record is the worst case: with no state there is no run, and
    every run-state gate opens (0.0.22 verification). Fail open on a fault, like every lane here."""
    try:
        from .gate_hook import find_mokata_root
        root = find_mokata_root(cwd)
        if root is None:
            return ""
        from .bash_lane import own_record_hits
        guarded, write_only = _own_record_paths(root)
        hit = own_record_hits(root, cwd, guarded, targets, command, bash, write_only)
        if hit:
            return (f"BLOCKED [{GATE_OWN_RECORD}] {hit} — that is what mokata decides from (its run "
                    f"record, manifest, ledger, approval passphrase, or the project env the tests "
                    f"run in). mokata writes it; a tool call may not change or remove it. Use the "
                    f"mokata command for what you meant (e.g. `mokata config set`, `mokata reset`).")
        return ""
    except Exception:  # noqa: BLE001
        swallowed()
        return ""


def _own_record_paths(root: str) -> Tuple[List[str], List[str]]:
    """(guarded, write_only) for `own_record_hits`. Each piece degrades on its own: a path that cannot
    be resolved is left out rather than taking the whole guard down."""
    import os as _os
    from . import MANIFEST_FILENAME, MOKATA_DIR, TEMP_LOCAL_DIRNAME
    from .explain.store import REVIEWS
    from .tdd_state import state_dir
    mdir = _os.path.join(root, MOKATA_DIR)
    guarded = [state_dir(root), _os.path.join(mdir, MANIFEST_FILENAME)]
    # 0.0.31 S3: the review store — its sidecars' grades are the verdict floor's evidence
    guarded.append(_os.path.join(mdir, TEMP_LOCAL_DIRNAME, REVIEWS))
    write_only: List[str] = []
    try:
        from .govern.ledger import AuditLedger
        guarded.append(AuditLedger.path_for(mdir))
    except Exception:  # noqa: BLE001 — degrade: the rest of the set still guards
        swallowed()
        pass
    try:
        from .human_acts import passphrase_path
        guarded.append(passphrase_path())
    except Exception:  # noqa: BLE001
        swallowed()
        pass
    try:
        from .project_env import resolve, settings_python
        env = resolve(root, settings_python(_manifest_of(root)), ask_tools=False)
        if env is not None:
            write_only.extend(env.bin_dirs)
    except Exception:  # noqa: BLE001
        swallowed()
        pass
    return guarded, write_only


def _manifest_of(root: str) -> Any:
    import os as _os
    from . import MANIFEST_FILENAME, MOKATA_DIR
    from .manifest import Manifest
    try:
        return Manifest.load(_os.path.join(root, MOKATA_DIR, MANIFEST_FILENAME))
    except Exception:  # noqa: BLE001 — no readable manifest: the env is still found without it
        swallowed()
        return None


def _bash_lane_refusal(cwd: str, session_id: str, bash: Any) -> str:
    """The BLOCKED line when a Bash command's writes break a run-state gate, or when — in a session
    that is in a pipeline — mokata cannot tell what it writes. "" otherwise. Fail open on a fault,
    like every lane here: the floor is the gate's, not this helper's."""
    try:
        from .gate_hook import check_write, find_mokata_root, notice_once
        root = find_mokata_root(cwd)
        if root is None:
            return ""
        if bash.unreadable and session_id:
            from .run_intent import CLAIM_NONE, session_claim
            claim, rid = session_claim(root, session_id)
            if claim != CLAIM_NONE:
                from .bash_lane import GATE_UNREADABLE, refusal
                if rid:
                    try:
                        from .progress_events import record_gate_block
                        from .tdd_state import state_dir
                        record_gate_block(state_dir(root), rid, GATE_UNREADABLE, "(bash)")
                    except Exception:  # noqa: BLE001 — the block stands whether or not counted
                        swallowed()
                        pass
                return refusal(bash.unreadable)
        for target in bash.targets:
            outcome = check_write(root, target, session_id=session_id or None)
            if outcome.notice:
                once = notice_once(root, session_id, outcome.notice)
                if once:
                    hook_io._err(once + "\n")
            if not outcome.allowed:
                _record_in_loop_catch(root, outcome, target, session_id)
                return f"BLOCKED [{outcome.gate}] {outcome.reason}"
        return ""
    except Exception:  # noqa: BLE001
        swallowed()
        return ""


def _subagent_contract_refusal(cwd: str, session_id: str, agent_id: Optional[str], tool_name: str,
                               path: Optional[str], bash_targets: List[str],
                               bash_unreadable: Any = ()) -> str:
    """The BLOCKED line when this call breaks its subagent's contract, else "". Ledgers the refusal.
    Fail open on any fault: an unreadable contract is an unpoliced subagent, never a broken tool."""
    try:
        from .gate_hook import find_mokata_root
        from .subagent_contract import check_tool, ledger_unhonored, read_contract
        root = find_mokata_root(cwd)
        if root is None:
            return ""
        verdict = check_tool(root, agent_id, tool_name, path, bash_targets,
                             session_id=session_id or None, bash_unreadable=tuple(bash_unreadable))
        if verdict.allowed:
            return ""
        contract = read_contract(root, agent_id) if agent_id else None
        ledger_unhonored(root, contract, verdict.gate, tool=tool_name,
                         target=path or (bash_targets[0] if bash_targets else ""))
        return f"BLOCKED [{verdict.gate}] {verdict.reason}"
    except Exception:  # noqa: BLE001
        swallowed()
        return ""


def _model_tier_lane(cwd: str, session_id: str, tool_input: Any, transcript: str = "") -> str:
    """R6 — the BLOCKED line for a role-tagged Agent/Task spawn that names no tier, an unknown one,
    or one below its role's floor; else "" (after recording the tier for the session's run). An
    untagged spawn is not policed. Fail open on a fault: an unrecorded tier never breaks a spawn.

    0.0.31 S3 — the independent-reviewer role is recognised by its tag OR its brief's marker (a
    brief under another tag is still this role) and admitted by `independent_pass.check_admission`;
    a fault leaves no admitted row, so the stop path records `not observed`, never `different`."""
    try:
        from .independent_pass import is_role
        from .model_tiers import check_spawn, record_spawn, role_of
        independent = is_role(tool_input)
        if not independent and role_of(tool_input) is None:
            return ""
        from .gate_hook import find_mokata_root
        root = find_mokata_root(cwd)
        if root is None:
            return ""
        if independent:
            return _independent_lane(root, session_id, tool_input, transcript)
        role, model, refusal = check_spawn(root, tool_input)
        if refusal:
            return f"BLOCKED [model-tier] {refusal}"
        from .run_intent import CLAIM_BOUND, session_claim
        claim, rid = session_claim(root, session_id) if session_id else (None, None)
        if claim == CLAIM_BOUND and rid:
            record_spawn(root, rid, role, model, session_id=session_id)
        return ""
    except Exception:  # noqa: BLE001
        swallowed()
        return ""


def _independent_lane(root: str, session_id: str, tool_input: Any, transcript: str) -> str:
    """S3 — admit or block one independent-reviewer spawn; an admitted one in a bound run gets
    the row its SubagentStop binds to."""
    from .independent_pass import ROLE, check_admission
    from .model_tiers import record_spawn
    refusal, row, run = check_admission(root, session_id, tool_input, transcript)
    if refusal:
        return f"BLOCKED [model-tier] {refusal}"
    if row is not None and run:
        record_spawn(root, run, ROLE, row.pop("model"), session_id=session_id, extra=row)
    return ""


def _record_skill_intent(cwd: str, session_id: str, tool_input: Any) -> None:
    """A `Skill` call that starts a registering pipeline records this session's intent. Silent and
    total: an unrecorded intent leaves the gate exactly as it was before this stage (fail open)."""
    try:
        from .gate_hook import find_mokata_root
        from .run_intent import pipeline_in_skill_call, record_intent
        pipeline = pipeline_in_skill_call(tool_input)
        root = find_mokata_root(cwd) if pipeline else None
        if root and session_id:
            record_intent(root, session_id, "skill:" + pipeline)
    except Exception:  # noqa: BLE001
        swallowed()
        pass


# ======================================================================================
# the PreToolUse verdict as a function (U8 — the http gate's decision IS the command gates')
# ======================================================================================

def pretooluse_verdict(payload: dict) -> "tuple":
    """`(exit code, message, decision)` for ONE Claude Code PreToolUse payload — running
    `secret_guard_main` and `gate_guard_main` exactly as the two command hooks would, in-process,
    each only when its `mokata setup` matcher covers the tool (`harness_setup.HOOK_PRETOOL_MATCHER` /
    `HOOK_GATE_MATCHER`). Both run when both match — Claude Code runs matching hooks in parallel —
    so their side effects (notices, recorded intent, in-loop catches) are the command route's too.

    `decision` is "block", "ask" or "allow", with Claude Code's own precedence: any block wins,
    then any ask (the secret guard could not scan in an asking mode, 0.0.30 C), else allow. The
    message is what each blocking hook wrote; for an ask, the ask's reason; for an allow, any
    `systemMessage` a hook raised (the gate guard failing open says so). `code` is 2 on a block, else
    0. Never touches the process's real stdin/stderr: the payload goes in and the messages come out
    through `_HOOK_IO`, per call."""
    import contextvars
    import re
    from .harness_setup import HOOK_GATE_MATCHER, HOOK_PRETOOL_MATCHER
    if hook_io._HOOK_IO is None:
        hook_io._HOOK_IO = contextvars.ContextVar("mokata_hook_io", default=None)
    tool = payload.get("tool_name")
    tool = tool if isinstance(tool, str) else ""
    raw = json.dumps(payload)
    blocks, asks, system = [], [], []
    for matcher, run in ((HOOK_PRETOOL_MATCHER, hook_secret.secret_guard_main),
                         (HOOK_GATE_MATCHER, gate_guard_main)):
        if not re.fullmatch(matcher, tool):
            continue
        io = {"stdin": raw, "err": []}
        token = hook_io._HOOK_IO.set(io)
        try:
            rc = run([])
        finally:
            hook_io._HOOK_IO.reset(token)
        system.extend(io.get("system") or [])
        if rc == hook_io.BLOCK_EXIT:
            blocks.append("".join(io["err"]).strip())
        elif io.get("decision") == "ask":
            asks.append(str(io.get("reason") or ""))
    if blocks:
        return hook_io.BLOCK_EXIT, "\n".join(b for b in blocks if b), "block"
    if asks:
        return 0, "\n".join(a for a in asks if a), "ask"
    return 0, "\n".join(system), "allow"
