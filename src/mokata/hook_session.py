"""The session-start hook — the briefing a session opens with, and the session's ancestry/index records.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.

Split out of `hook_cli.py` (0.0.32 SPLIT).
"""

from __future__ import annotations
from .swallow import swallowed

import json
import os
from . import hook_io

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any, List, Optional

def _record_plugin_root(plugin_root: Optional[str]) -> None:
    """Cache the plugin root so the /mokata:init command can find the bundled engine.

    Unlike the old in-tree hook, this module lives inside the installed package, so its
    ``__file__`` is NOT the plugin root — the root is passed explicitly (the plugin
    ``hooks.json`` forwards ``${CLAUDE_PLUGIN_ROOT}``; ``mokata setup`` forwards the clone
    root) or read from the ``CLAUDE_PLUGIN_ROOT`` env. Never raises."""
    try:
        from .plugin_cache import record_plugin_root
        root = plugin_root or os.environ.get("CLAUDE_PLUGIN_ROOT")
        if root:
            record_plugin_root(root)
    except Exception:
        # D5 — broad + silent ON PURPOSE: this is a best-effort CACHE of a hint. Nothing degrades
        # when it fails (`/mokata:init` re-derives the root), so there is no fallback to announce
        # and a notice here would be noise on a SessionStart that is working perfectly.
        swallowed()
        pass


def _harvest_waiting(root: str) -> Optional[str]:
    """H-1c (0.0.22 D6) — one line when session notes are waiting for review; inside the budget."""
    try:
        from .harvest import briefing_line
        return briefing_line(root)
    except Exception:  # noqa: BLE001 — a briefing line is never worth a failed SessionStart
        swallowed()
        return None


def _intentions_due(surface: Any) -> Optional[str]:
    """PM.S1 (0.0.23 D15) — "N intentions due" (and any UNREADABLE ones), inside the budget."""
    try:
        from .memory import MemoryStore
        from .memory.intentions import briefing_line as _line
        # O12 — a read of due intentions needs neither the knowledge layer nor an embedding model.
        return _line(MemoryStore.from_surface(surface, knowledge=False, load_model=False),
                     root=getattr(surface, "root", ""))
    except Exception as exc:  # noqa: BLE001 — a briefing line is never worth a failed SessionStart
        # LOUD, not silent: a reminder the user is counting on must not vanish without a word. The
        # briefing still starts; it says the check did not run, and the degrade is classed.
        swallowed()
        try:
            from .degrade import FAILURE_LOCAL_IO, note_degraded
            note_degraded("memory-intentions", FAILURE_LOCAL_IO, detail=str(exc),
                          fallback="due intentions were NOT checked this session",
                          fix="run `mokata memory --kind intention` to see them; `mokata doctor`")
        except Exception:  # noqa: BLE001
            swallowed()
            pass
        return ("mokata: intentions could NOT be checked this session — run "
                "`mokata memory --kind intention`.")


def _mcp_reachability_warning(root: str) -> Optional[str]:
    """One-line SessionStart warning when mokata's MCP server is registered but its command
    can't be resolved. Fast local lookup (no subprocess); None (silent) on reachable/absent
    or any error — never blocks or breaks the session."""
    try:
        from .mcp_admin import unreachable_registration
        reg = unreachable_registration(root=root)
        if reg is None:
            return None
        return (f"⚠ mokata-mcp: registered but its command isn't reachable ({reg.command}) — "
                "run `mokata mcp install` to repair, then restart Claude Code.")
    except Exception:
        swallowed()
        return None


def _plugin_route_line() -> Optional[str]:
    """0.0.26 L8 — the plugin route's first-session line (`plugin_runtime.first_session_line`),
    after stamping "a plugin hook fired" for `doctor --plugin`. Never raises: a SessionStart line is
    never worth a failed session."""
    try:
        from .plugin_runtime import first_session_line, record_hook_seen
        record_hook_seen("session-start")
        return first_session_line()
    except Exception:  # noqa: BLE001 — D5: observability + a hint; silence is the safe failure
        swallowed()
        return None


def _mode_dependencies_missing(root: str, via_plugin: bool = False) -> Optional[str]:
    """0.0.25 I-04 — check on miss. Claude Code has no plugin install hook, so the plugin route
    reaches the CLI route's end state by being TOLD, once per session, the one command that gets
    there. Policy lives in `adoption_modes.first_session_check`; this only renders it. Never
    installs (P2 / DB.S4), never raises: a check that cannot run says nothing."""
    try:
        from .adoption_modes import first_session_check
        return first_session_check(root, via_plugin=via_plugin).line
    except (ImportError, OSError, ValueError, KeyError):
        return None


def _new_worktree_notice(surface) -> Optional[str]:
    """WT.S3 FR-WT-4 — the one-line "new git worktree(s) since the last session" notice, or None.
    Zero subprocess (git's admin files only); `new_worktree_notice` never raises."""
    from .worktree_manage import new_worktree_notice
    return new_worktree_notice(surface)


def _worktree_briefing(root: str, cwd: str, session_id: Optional[str]) -> Optional[str]:
    """P31 — bind (in a worktree) or instruct `EnterWorktree` before the first edit (not in one)."""
    try:
        from .session_worktrees import briefing_line
        return briefing_line(root, cwd, session_id)
    except Exception:  # noqa: BLE001 — the briefing must start even if this line cannot
        swallowed()
        return None


def _one_log_parse(fn):
    """0.0.28 F (round 3) — the whole SessionStart shares ONE parse of the progress log
    (`log_read_scope.shared_backward_reads`): the resume record, the re-anchor, the current stage
    and the next-step derivation each walked it again, which on a log at its read bound was the
    session-start budget. A decorator, so the hook keeps its name (callers are derived by name)."""
    import functools

    @functools.wraps(fn)
    def run(argv: Optional[List[str]] = None) -> int:
        from .log_read_scope import shared_backward_reads
        with shared_backward_reads():
            return fn(argv)
    return run


@_one_log_parse
def session_start_main(argv: Optional[List[str]] = None) -> int:
    args = hook_io._parse_flags(argv, "mokata SessionStart briefing hook", [
        ("--plugin-root", dict(default=None,
                               help="the plugin/clone root holding the bundled engine")),
        (hook_io.VIA_PLUGIN_FLAG, dict(dest="via_plugin", action="store_true",
                               help="served by the plugin's hooks.json (the route decides "
                                    "the check-on-miss wording)")),
    ])

    # B-BADGE — one stdin read yields cwd AND the session identity (`session_id` + `source`) the
    # badge binding needs; stdin can only be consumed once.
    payload = hook_io._payload_from_stdin()
    cwd = payload.get("cwd") or os.getcwd()
    _sid = payload.get("session_id")
    session_id = _sid if isinstance(_sid, str) and _sid.strip() else None
    _src = payload.get("source")
    source = _src if isinstance(_src, str) and _src.strip() else None
    try:
        from .bootstrap import build_bootstrap, build_setup_offer
        from .config import ConfigError, Surface, find_project_root
    except ImportError as exc:
        # 0.0.30 C (ST-9) — never silent: an engine that cannot import is said to the user and the
        # model, and `hooks-down.session-start` stays until a session start runs cleanly again.
        hook_io.HOOK_FAILED.append("engine-import")
        from mokata_emit import hooks_down_line, note_hooks_down
        note_hooks_down("session-start", "engine-import", type(exc).__name__)
        line = hooks_down_line({"sub": "session-start", "code": "engine-import",
                                "class": type(exc).__name__, "since": __import__("time").time()})
        print(json.dumps({"systemMessage": line, "hookSpecificOutput": {
            "hookEventName": hook_io.SESSION_START_EVENT, "additionalContext": line}}))
        return 0

    _record_plugin_root(args.plugin_root)
    # 0.0.26 L8 (MP.S1) — the plugin route's own first-session line (no uv → how to get it, one
    # line per OS; first start → the download it costs) and the "hooks firing" stamp doctor reads.
    plugin_line = _plugin_route_line() if args.via_plugin else None

    # Key off the REAL project root so an already-initialized repo is recognized from a
    # subdirectory and never re-offered init (Stage 23 — the "asks every time" bug).
    root = find_project_root(cwd)

    if not Surface.is_initialized(root):
        # WT-ROOT — the silent no-op goes, and THIS is where it did the most damage. A linked
        # worktree of a repo that has a `.mokata/` but no readable manifest lands here, and the
        # setup offer below is the single worst thing to say to it: `mokata init` run inside a
        # worktree is precisely what forks the memory store and the audit ledger. A broken mokata
        # repo must not be greeted in the voice of a directory that was never one.
        #
        # SessionStart is also the one surface where "say it once" is honestly once — the gate hook
        # is a fresh process per tool call and would repeat this forever, so it stays silent.
        from .repo_identity import resolve_mokata_root
        resolution = resolve_mokata_root(cwd)
        if resolution.unresolved_worktree:
            hook_io._emit("mokata: this is a linked git WORKTREE of a repo whose `.mokata/` has no readable "
                  "manifest.json — a BROKEN mokata repo, not an uninitialized one. Fix it in the "
                  "main checkout. Do NOT run `mokata init` here: it would fork this repo's memory "
                  "store and audit ledger into a second, empty copy.")
            return 0
        # Proactive, one-time offer. Disappears for good once .mokata/ exists.
        hook_io._emit(build_setup_offer(root=cwd).text + (f"\n{plugin_line}" if plugin_line else ""))
        return 0

    # IDE-RESUME-LOSES-RUN (0.0.26 O10) — a resumed (or forked) conversation stays in its run: a
    # kept id records the break; a NEW id carries the claim of the predecessor its own transcript
    # names. FIRST, so the re-anchor block, the badge binding and every later write see the run.
    # `on_session_start` never raises and reads the transcript only at its two bounded ends.
    from .session_resume import on_session_start as _resume_run
    _tp = payload.get("transcript_path")
    _resume_run(root, session_id, source, _tp if isinstance(_tp, str) else None)
    # P33 SESSION-INDEX — every session gets its durable row HERE, whatever it goes on to do
    # (read-only, brainstorm-only, blocked, Bash-only): a segment with its cwd, branch, process.
    # 0.0.28 F round 4 — ONE process-table snapshot for this start: the index row's Claude process
    # and the ancestry map below each took their own (`ps -A` twice on macOS, ~25 ms apiece).
    from .session_ancestry import system_lookup
    procs = system_lookup()
    _index_session_start(root, session_id, source, cwd, _tp if isinstance(_tp, str) else None,
                         lookup=procs)

    # SESSION-BIND-BY-ANCESTOR (0.0.23 F1) — tell the MCP server (a sibling descendant of this
    # Claude process, which can never see `session_id` — #25642) which session this process now
    # serves. On `resume` this is what re-points a process whose session `/resume` just switched.
    _record_session_ancestry(root, session_id, lookup=procs)

    try:
        surface = Surface.load(root)
    except ConfigError:
        hook_io._emit(build_setup_offer(root=cwd).text)
        return 0
    except Exception as exc:  # never let a config problem break a session
        swallowed()
        hook_io._emit(f"mokata: bootstrap skipped ({exc}).")
        return 0

    # H-8 (0.0.22 D3) — the re-anchor block and the MCP reachability warning are built FIRST and
    # handed to `build_bootstrap`, so they are counted inside the ONE briefing budget instead of
    # being appended after it (a second, unmetered channel).
    reanchor = None
    try:
        from .reanchor import build_reanchor
        reanchor = build_reanchor(root, session_id, source)
    except Exception:  # noqa: BLE001 — the briefing must start even if the re-anchor cannot
        swallowed()
        reanchor = None
    # O12b (0.0.26) — the dependency check and the due-intentions check are read from the
    # background-refreshed briefing cache (`briefing_cache`): fresh → the line; stale → the line
    # marked with when it was taken; none yet → a line saying it is being checked.
    off = hook_io.FRONT_DOOR
    if off:
        from . import briefing_cache as BC
        mode = BC.MODE_PLUGIN if args.via_plugin else BC.MODE_CLI
        mcp_line, mode_line = BC.lookup(root, BC.MCP)[1], BC.lookup(root, mode)[1]
        due_line = BC.lookup(root, BC.INTENTIONS)[1]
    else:
        mcp_line = _mcp_reachability_warning(root)
        mode_line = _mode_dependencies_missing(root, args.via_plugin)
        due_line = _intentions_due(surface)
    footer = [f for f in (plugin_line, _worktree_briefing(root, cwd, session_id), mcp_line,
                          mode_line, _harvest_waiting(root), due_line,
                          _new_worktree_notice(surface)) if f]
    briefing = build_bootstrap(surface, reanchor=reanchor,
                               footer="\n".join(footer) if footer else None,
                               off_path=off,   # O12/O12b: no tree walk, no `git` call here
                               session=session_id or "")
    context = briefing.text
    # R11 — the briefing's tokenizer-free chars/4 estimate is logged so its safety margin is
    # MEASURED. O12b: the ledger write moved into the detached refresher started below (with the
    # cache refresh), so SessionStart no longer pays it.
    # Stage 3b.3 — minimal MCP reachability warning. If mokata's MCP server is registered but
    # its command can't be resolved (a broken auto-start), append ONE warning line + the fix.
    # A fast LOCAL lookup only (no handshake subprocess): SessionStart is async/observability
    # and must never block or slow the session. Degrade-clean: any doubt → say nothing.
    hook_io._emit(context)
    # O12b — ONE detached refresher per repo: re-derives the cached briefing lines (git, due
    # intentions, the dependency check, the structure summary) for the NEXT session and logs this
    # briefing's estimate. Started after the emit; it never delays the briefing.
    refreshing = off and BC.start_refresh(root, via_plugin=bool(args.via_plugin),
                                          calibrate=briefing.token_estimate, capture=True,
                                          session=session_id or "")
    if not refreshing:
        try:                                # in-process / no refresher: the estimate is logged here
            from .govern import log_bootstrap_calibration
            log_bootstrap_calibration(surface, briefing.token_estimate)
        except Exception:
            swallowed()
            pass

    # HP.S5 (0.0.23 E1) — record this session's prefix fingerprint (its baseline for the per-turn
    # comparison, and a data point for PIPE-TOKEN-AUDIT). After the emit: it never touches the
    # briefing. `observe_prefix` never raises.
    from .govern.cache import observe_prefix
    observe_prefix(surface, root, session_id, event="session-start")

    # Stage 60 — advance the "since last session" baseline at the session boundary. The briefing
    # above already DERIVED its diff against the OLD snapshot (read-only); now capture the new
    # baseline so the next session compares against this one. Guarded: a transient write to
    # gitignored temp_local/, read-only on the governed state, never raises, never blocks.
    # O12b — the capture runs in the detached refresher started above (after this briefing derived
    # its diff, which is the order that matters). Only when no refresher could be started does
    # SessionStart pay for it here, so the baseline is never skipped.
    if not refreshing:
        try:
            from .visibility import capture_session_snapshot
            capture_session_snapshot(surface)
        except Exception:
            swallowed()
            pass

    # B-BADGE — bind THIS Claude Code session to its single live run so the statusline badge is
    # session-aware (a cleared session never wears a dead run's strip; a resumed one re-attaches).
    # SessionStart is the writer because the MCP process that REGISTERS the run cannot learn Claude
    # Code's `session_id` (harness gap #25642) — see `run_resolver.maybe_bind_on_session_start`, which
    # binds only on source=startup/resume with exactly one live run (never on `clear`). Run-state
    # class, ungated, degrade-clean: on any failure the badge falls open to live-narrowing.
    try:
        from .run_resolver import maybe_bind_on_session_start
        maybe_bind_on_session_start(root, session_id, source)
    except Exception:
        swallowed()
        pass
    return 0


def _record_session_ancestry(root: str, session_id: Optional[str], lookup: Any = None) -> None:
    """SESSION-BIND-BY-ANCESTOR — record `session_id` against this hook's ancestor pids (see
    `session_ancestry`). SessionStart/UserPromptSubmit only, never PreToolUse. Bounded; never
    raises: an unrecorded map only means the MCP side resolves exactly as it did before.
    `lookup`: the hook's process-table snapshot, when it already took one."""
    try:
        from .session_ancestry import record_session
        record_session(root, session_id, lookup=lookup)
    except Exception:  # noqa: BLE001 — observability-class write in a hook that must exit 0
        swallowed()
        pass


def _index_session_start(root: str, session_id: Optional[str], source: Optional[str], cwd: str,
                         transcript_path: Optional[str], lookup: Any = None) -> None:
    try:
        from .session_index import on_start
        on_start(root, session_id, source, cwd, transcript_path, lookup=lookup)
    except Exception:  # noqa: BLE001 — the index is observability: the briefing still goes out
        swallowed()
        pass
