"""The observe and bookkeeping hooks — pre-compact, stop, session-end, subagent start/stop, the stop gate, run-bind and
dirty-track (the working-set snapshots).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.

Split out of `hook_cli.py` (0.0.32 SPLIT).
"""

from __future__ import annotations
from .swallow import swallowed

import json
import os
import sys
from . import hook_io

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any, List, Optional

# ======================================================================================
# pre-compact (PreCompact — H-1b, 0.0.22 D1)
# ======================================================================================

def pre_compact_main(argv: Optional[List[str]] = None) -> int:
    """Persist THIS session's run position before Claude Code summarises the conversation, so the
    re-anchor after compaction can say whether anything moved (H-1b). ALWAYS exits 0: a PreCompact
    hook that blocks or crashes would cost the human their compaction."""
    try:
        raw = hook_io._read_stdin_bounded(hook_io._STDIN_READ_TIMEOUT_SECS)
        payload: dict = {}
        if raw and raw.strip():
            try:
                loaded = json.loads(raw)
                payload = loaded if isinstance(loaded, dict) else {}
            except (ValueError, TypeError):
                payload = {}
        sid = payload.get("session_id")
        if not isinstance(sid, str) or not sid.strip():
            return 0
        root = hook_io._mokata_root(payload.get("cwd") or os.getcwd())
        if root:
            from .reanchor import write_anchor
            write_anchor(root, sid.strip())
            # H-1b's episodic half (0.0.22 D6) — draft this session's note before the summary.
            from .harvest import harvest
            harvest(root, sid.strip(), "pre-compact")
        return 0
    except Exception:  # noqa: BLE001 — never cost the human their compaction
        swallowed()
        return 0


# ======================================================================================
# stop / session-end (Stop / SessionEnd — H-1c, 0.0.22 D6)
# ======================================================================================

def _harvest_main(event: str) -> int:
    """Rewrite this session's DRAFT note from the record. ALWAYS exits 0 and prints NOTHING: exit 2
    on Stop would send Claude back to work, and stdout on Stop is a decision channel — a harvest
    must never be either. Nothing here writes memory; a person accepts a draft at the CLI."""
    try:
        payload = hook_io._hook_payload()
        sid = payload.get("session_id")
        if not isinstance(sid, str) or not sid.strip():
            return 0
        root = hook_io._mokata_root(payload.get("cwd") or os.getcwd())
        if root is None:
            return 0
        _index_turn_or_end(root, sid.strip(), event, payload.get("reason"))
        if payload.get("stop_hook_active"):
            return 0                       # another Stop hook sent Claude back; not a real end
        from .harvest import harvest
        last = payload.get("last_assistant_message")
        harvest(root, sid.strip(), event, last if isinstance(last, str) else None)
        return 0
    except Exception:  # noqa: BLE001
        swallowed()
        return 0


def _index_turn_or_end(root: str, session_id: str, event: str, reason: Any) -> None:
    """P33 SESSION-INDEX — Stop beats the row's heart; SessionEnd writes its durable end marker
    (at HOOK time: both are drained off the harness's clock). Never raises."""
    try:
        from . import session_index as SI
        if event == "session-end":
            SI.on_end(root, session_id, reason if isinstance(reason, str) else None)
        else:
            SI.heartbeat(root, session_id)
    except Exception:  # noqa: BLE001 — the index is observability; the hook exits 0 regardless
        swallowed()
        pass


def stop_main(argv: Optional[List[str]] = None) -> int:
    return _harvest_main("stop")


def session_end_main(argv: Optional[List[str]] = None) -> int:
    return _harvest_main("session-end")


def subagent_start_main(argv: Optional[List[str]] = None) -> int:
    """Record this subagent's contract and tell the subagent what it is. Context only — SubagentStart
    cannot block — and ALWAYS exits 0: a session in no pipeline sees nothing at all."""
    try:
        payload = hook_io._hook_payload()
        sid = payload.get("session_id")
        if not isinstance(sid, str) or not sid.strip():
            return 0
        root = hook_io._mokata_root(payload.get("cwd") or os.getcwd())
        if root is None:
            return 0
        from .subagent_contract import contract_context, start_contract
        contract = start_contract(root, sid.strip(), payload.get("agent_id"),
                                  payload.get("agent_type"))
        if contract:
            sys.stdout.write(json.dumps({"hookSpecificOutput": {
                "hookEventName": "SubagentStart",
                "additionalContext": contract_context(contract)}}) + "\n")
        return 0
    except Exception:  # noqa: BLE001 — never cost the human their subagent
        swallowed()
        return 0


def subagent_stop_main(argv: Optional[List[str]] = None) -> int:
    """Read the subagent's HandbackReport; send it back ONCE when it has none (`decision: block`) or
    when it says `done` with no test behind it (R1), and record how it finished. ALWAYS exits 0 —
    the JSON decision is the only way it blocks.

    R1 (0.0.26) — FAIL-CLOSED: a crash inside a mokata repo sends the subagent back ONCE with the
    reason (its "done" is unverified); on Claude Code's own re-entry flag (`stop_hook_active`) it is
    let go, so a crash never holds a subagent open."""
    payload: dict = {}
    try:
        payload = hook_io._hook_payload()
        root = hook_io._mokata_root(payload.get("cwd") or os.getcwd())
        if root is None:
            return 0
        from .subagent_contract import finish_contract
        verdict = finish_contract(root, payload)
        if verdict.block:
            sys.stdout.write(json.dumps({"decision": "block", "reason": verdict.reason}) + "\n")
        return 0
    except Exception as exc:  # noqa: BLE001 — fail CLOSED once, never a trap
        swallowed()
        _write_stop_decision(_crash_decision(payload, exc))
        return 0


def _crash_decision(payload: dict, exc: BaseException) -> dict:
    """The Stop/SubagentStop answer when mokata's own check crashed — built HERE, on the standard
    library, because the module that would build it may be the one that failed to import."""
    what = f"mokata's stop-evidence check crashed ({type(exc).__name__}: {exc})"
    if payload.get("stop_hook_active"):
        return {"systemMessage": f"mokata: this stop was let through UNVERIFIED — {what}. Run "
                                 f"`mokata doctor`."}
    return {"decision": "block",
            "reason": f"{what}, so a 'done' here is unverified. Re-check the run's evidence "
                      f"(every AC named by a passing test) before stopping; if the check keeps "
                      f"failing, run `mokata doctor`."}


def _write_stop_decision(answer: Optional[dict]) -> None:
    if answer:
        sys.stdout.write(json.dumps(answer) + "\n")


# ======================================================================================
# stop-gate (Stop — R1, 0.0.26: the evidence gate, SYNCHRONOUS; the harvest stays deferred)
# ======================================================================================

def stop_gate_main(argv: Optional[List[str]] = None) -> int:
    """A stop that CLAIMS the work is done, in a run whose record does not back it, is sent back
    with the reason (`decision: block`). See `stop_gate`. ALWAYS exits 0 — the JSON is the decision.

    FAIL-CLOSED: any exception inside a mokata repo blocks once with the crash named; Claude Code's
    `stop_hook_active` re-entry then lets it through with a line the human sees (never a trap)."""
    payload: dict = {}
    try:
        payload = hook_io._hook_payload()
        from .stop_gate import claims_done, decide
        if not claims_done(payload.get("last_assistant_message")):
            return 0        # no completion claim: nothing to verify (the common turn end)
        root = hook_io._mokata_root(payload.get("cwd") or os.getcwd())
        if root is None:
            return 0
        _write_stop_decision(decide(root, payload).payload())
        return 0
    except Exception as exc:  # noqa: BLE001 — fail CLOSED once, never a trap
        swallowed()
        _write_stop_decision(_crash_decision(payload, exc))
        return 0


# ======================================================================================
# run-bind (PostToolUse on mokata's `session_save` — RUN-REG structural, 0.0.22 C1)
# ======================================================================================

def run_bind_main(argv: Optional[List[str]] = None) -> int:
    """Bind this Claude Code session to the run ITS OWN `session_save(register=true)` registered.

    The MCP process cannot see Claude Code's `session_id` (harness gap #25642); this hook sees both
    the session id and the tool's response, so it is the one place the two identities meet without
    a guess — which is what lets parallel runs each be policed by their own run. ALWAYS exits 0:
    the tool already ran, and a missed binding only leaves the gate where it would have been."""
    try:
        raw = hook_io._read_stdin_bounded(hook_io._STDIN_READ_TIMEOUT_SECS)
        payload: dict = {}
        if raw and raw.strip():
            try:
                loaded = json.loads(raw)
                payload = loaded if isinstance(loaded, dict) else {}
            except (ValueError, TypeError):
                payload = {}
        from .run_intent import bind_from_hook
        bind_from_hook(payload)
        return 0
    except Exception:  # noqa: BLE001 — a PostToolUse hook never fails the call it follows
        swallowed()
        return 0


# ======================================================================================
# dirty-track (PostToolUse, ASYNC OBSERVABILITY hook — GR.S4)
# ======================================================================================

def _calibrate_from_transcript(root: str, payload: dict, session_id: Optional[str]) -> None:
    """H-2 — fold the transcript's new assistant messages into `memory_stats.calibration` and
    log ONE ledger record per model with a REAL `actual`, so `doctor`'s `calibration-drift`
    finding can fire outside a test for the first time since R11 shipped it.

    Guarded end to end and silent: this is the async observability lane, and `observe` already
    returns a reason rather than raising. ⚠ It REFUSES on a repo that is not a mokata repo —
    writing `memory_stats` would otherwise create `.mokata/` in a tree the user never
    initialized, which is the one thing a hook on an uninitialized repo must not do (see
    `session_start_main`'s WT-ROOT comment for the same rule arriving from the other side)."""
    try:
        transcript_path = payload.get("transcript_path")
        if not isinstance(transcript_path, str) or not transcript_path.strip():
            return
        from .repo_identity import is_initialized   # not `config`: HOOK-BUDGET
        if not is_initialized(root):
            return
        from .govern.calibration import observe
        observe(root, transcript_path=transcript_path.strip(), session_id=session_id or "")
    except Exception:  # noqa: BLE001 — the async lane NEVER fails a tool call
        swallowed()
        pass


def dirty_track_main(argv: Optional[List[str]] = None) -> int:
    """Append the just-written path to the session graph dirty-set (GR.S4).

    This is the ASYNC OBSERVABILITY lane (doc 85): the sync PreToolUse hooks are SECURITY ONLY
    and are the only hooks that block (exit 2); this one NEVER blocks and NEVER fails an action —
    it always exits 0, and every failure is swallowed. It records which files changed so the
    read-time freshness contract can reconcile the code graph BEFORE the next query answers,
    with no watcher and no daemon.

    Input: the PostToolUse JSON envelope on stdin (`tool_input` + `cwd` + `session_id`), or the
    `--path`/`--cwd`/`--session-id` argv escape (for tests / manual wiring)."""
    try:
        args = hook_io._parse_flags(argv, "mokata graph dirty-track (async observability hook)", [
            ("--path", dict(default=None)),
            ("--cwd", dict(default=None)),
            ("--session-id", dict(default=None)),
        ])

        payload: dict = {}
        if args.path is None:
            raw = hook_io._read_stdin_bounded(hook_io._STDIN_READ_TIMEOUT_SECS)
            if raw and raw.strip():
                try:
                    loaded = json.loads(raw)
                    payload = loaded if isinstance(loaded, dict) else {}
                except (ValueError, TypeError):
                    payload = {}

        cwd = args.cwd or payload.get("cwd") or os.getcwd()
        sid = args.session_id or payload.get("session_id")
        session_id = sid if isinstance(sid, str) and sid.strip() else None

        paths: List[str] = []
        if args.path:
            paths = [args.path]
        else:
            tool_input = payload.get("tool_input")
            from .gate_hook import target_path
            p = target_path(tool_input)
            if p:
                paths = [p]

        from .repo_identity import find_project_root   # not `config`: HOOK-BUDGET
        root = find_project_root(cwd)

        # H-2 — close R11's calibration loop while we are already in this envelope. EVERY hook
        # payload carries `transcript_path`, and that file is the only place a text mokata can
        # read and a real token count the harness reports line up; `govern.calibration` reads it
        # incrementally behind `adapters.transcript` (doc 85 §7l: read-only, adapter-wrapped,
        # hooks primary) and never raises. It runs BEFORE the dirty-set block and outside its
        # `not paths` exit on purpose — a PostToolUse call with nothing to mark is still a turn
        # whose output is measurable, and tying the measurement to the dirty-set's own early
        # return would have made the sample set a side effect of someone else's guard.
        _calibrate_from_transcript(root, payload, session_id)

        # P31 SESSION-WORKTREES — the session's binding follows its cwd; a Bash call by a session
        # NOT in a worktree is attributed by its window (end time captured at hook time by the
        # emitter, `MOKATA_HOOK_T_NS`; this runs in the drainer, off the harness's clock).
        if session_id and root:
            from . import session_index as SI       # P33: a write is a heartbeat (hook time)
            SI.heartbeat(root, session_id)
            from . import session_worktrees as SW
            if not isinstance(payload.get("agent_id"), str):   # a subagent's cwd is its own
                SW.bind(root, session_id, cwd)
            if payload.get("tool_name") == "Bash":
                t_ns = os.environ.get(hook_io.HOOK_TIME_ENV, "")
                SW.bash_end(root, session_id, SW.tool_call_id(payload), cwd,
                            end_ns=int(t_ns) if t_ns.isdigit() else None)
                return 0

        if not paths:
            return 0                       # nothing to record — still a clean success

        from .knowledge.freshness import mark_dirty
        from .repo_paths import name_of
        # The dirty set is a serialized list of NAMES: `freshness`'s cold walk fills the same
        # channel with `name_of(...)` and the two are matched against each other and against the
        # knowledge index's keys. This loop built them with a bare `relpath` until the invariant
        # landed, so on Windows the hook wrote `src\a.py` into a set the walker wrote `src/a.py`
        # into — the same half-moved pair as the eleven, in a lane too quiet to fail loudly.
        rels = []
        for p in paths:
            ab = p if os.path.isabs(p) else os.path.join(cwd, p)
            try:
                rels.append(name_of(ab, root))
            except (ValueError, OSError):
                # DROPPED, not passed through raw. A path that cannot be expressed relative to
                # the root (a different drive on Windows) has no NAME, and the old fallback put
                # the caller's own string — an absolute native path — into a set of names, where
                # it could never match anything and would be re-serialized as one. Nothing is
                # lost that could have been used; the async lane stays silent either way.
                continue
        # P31 — the freshness dirty-set is a fact about ONE tree's files: a write in a linked
        # worktree marks that tree's set (keyed by the worktree, in the shared store), by names
        # relative to the worktree — never the main checkout's index.
        from .fs_identity import same_entry
        from .repo_identity import worktree_toplevel
        ktree = worktree_toplevel(cwd)
        if ktree is not None and not same_entry(ktree, root):
            krels = []
            for p in paths:
                ab = p if os.path.isabs(p) else os.path.join(cwd, p)
                try:
                    krels.append(name_of(ab, ktree))
                except (ValueError, OSError):
                    continue
            mark_dirty(ktree, krels, session_id=session_id)
        else:
            mark_dirty(root, rels, session_id=session_id)
        _record_working_set(root, session_id, rels)
        _snapshot_after(root, session_id, rels)
        return 0
    except Exception:  # noqa: BLE001 — the async lane NEVER fails a tool call
        swallowed()
        return 0


def _session_run(root: str, session_id: Optional[str]) -> Optional[str]:
    from .run_intent import CLAIM_BOUND, session_claim
    claim, rid = session_claim(root, session_id)
    return rid if claim == CLAIM_BOUND else None


def _snapshot_before(root: str, path: str, session_id: str, cwd: str) -> None:
    """E2 — the content BEFORE this session's first write to `path`, for the review window's diff at
    any point in time. Only for an ALLOWED write (a blocked one changes nothing) and only with a
    session id. Silent and total: a snapshot that cannot be taken never touches the write."""
    try:
        if not session_id:
            return
        from .ide.snapshots import capture_before_first_write
        capture_before_first_write(root, path, session_id, _session_run(root, session_id), cwd)
    except Exception:  # noqa: BLE001
        swallowed()
        pass


def _snapshot_after(root: Optional[str], session_id: Optional[str], rels: List[str]) -> None:
    """E2 — the content AFTER each native write. The async observability lane: never fails."""
    try:
        if not root or not rels:
            return
        from .ide.snapshots import AFTER, capture
        rid = _session_run(root, session_id) if session_id else None
        for rel in rels:
            if _OBSERVED is None:
                capture(root, rel, AFTER, session_id, rid)       # inline: now IS hook time
                continue
            from .repo_paths import path_of
            seen = _OBSERVED.get(os.path.realpath(path_of(root, rel)))
            if seen is not None:                                  # drained: hook-time bytes only
                capture(root, rel, AFTER, session_id, rid, observed=seen)
    except Exception:  # noqa: BLE001
        swallowed()
        pass


def _record_working_set(root: Optional[str], session_id: Optional[str], rels: List[str]) -> None:
    """HP.S2 (0.0.22 D2) — the written paths join the WorkingSet of the run THIS session is bound
    to (C1's claim — never the repo's "active" run, so parallel runs keep their own files). A
    session with no claim records nothing. Silent: this is the async observability lane."""
    try:
        if not root or not session_id or not rels:
            return
        from .run_intent import CLAIM_BOUND, session_claim
        claim, rid = session_claim(root, session_id)
        if claim != CLAIM_BOUND or not rid:
            return
        from .working_set import record_touched
        t_ns = os.environ.get(hook_io.HOOK_TIME_ENV, "")      # the tool call's own time, when spooled
        at = int(t_ns) / 1e9 if t_ns.isdigit() else None
        for rel in rels:
            record_touched(root, rid, rel, at=at)
    except Exception:  # noqa: BLE001 — never fails the tool call it follows
        swallowed()
        pass


#: The files a SPOOLED dirty-track saw at hook time — `{realpath: (state, size, t, data)}`, set by
#: `run_with_stdin` for one drained hook and None otherwise. When set, `_snapshot_after` stores these
#: and NEVER re-reads the working tree (the file may have changed since the tool call).
_OBSERVED: Optional[dict] = None
