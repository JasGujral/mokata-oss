"""The statusline hook — the mokata segment, and the `--wrap` of the person's own statusline command.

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
    from typing import List, Optional

# ======================================================================================
# statusline (Claude Code statusLine command — Stage 54b)
# ======================================================================================
# Claude Code's statusLine is a command that receives the session JSON on stdin and prints
# ONE line to stdout (re-run, debounced, as state changes). This subcommand reads that
# payload, builds mokata's pipeline-stage mode-badge from the run-state, and prints it.
# It is READ-ONLY, ALWAYS exits 0, never blocks, and prints NOTHING when the badge is
# disabled (settings.ux.statusline=false) or mokata isn't initialized here — so it's pure,
# safe surfacing that can never get in the way of a session.

# How long we let a wrapped (pre-existing user) statusline command run before giving up —
# a statusline must never block the harness, so composition degrades to mokata's part alone.
_WRAP_TIMEOUT_SECS = 5


def _read_statusline_stdin() -> str:
    """The raw statusLine JSON on stdin; "" when there's nothing/at a TTY (never blocks)."""
    if sys.stdin is None:
        return ""
    try:
        if sys.stdin.isatty():
            return ""
    except (ValueError, OSError):
        # D5 — the two classes `isatty()` actually raises: ValueError on a CLOSED stream ("I/O
        # operation on closed file") and OSError on a broken/errored one. Either way there is no
        # TTY to detect, so fall through to the bounded read. Nothing else is swallowed.
        pass
    raw = hook_io._read_stdin_bounded(hook_io._STDIN_READ_TIMEOUT_SECS)
    return raw if raw is not None else ""


def _cwd_and_session_name(raw: str):
    """(cwd, session_name, session_id) from the statusLine payload. Honour `workspace.current_dir`
    (then top-level `cwd`), the optional `session_name` Claude Code passes (the Stage-55 badge
    slot), and the top-level `session_id` (B-BADGE — the session-aware badge resolution key).
    Degrade to the process cwd / no name / no id on any parse problem — a payload with no
    `session_id` (older/non-Claude caller) yields None, which keeps today's badge byte-identical."""
    cwd, name, session_id = os.getcwd(), None, None
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        return cwd, name, session_id
    if isinstance(payload, dict):
        ws = payload.get("workspace")
        if isinstance(ws, dict) and ws.get("current_dir"):
            cwd = ws["current_dir"]
        elif payload.get("cwd"):
            cwd = payload["cwd"]
        sn = payload.get("session_name")
        if isinstance(sn, str) and sn.strip():
            name = sn
        sid = payload.get("session_id")
        if isinstance(sid, str) and sid.strip():
            session_id = sid
    return cwd, name, session_id


def _mokata_segment(cwd: str, session_name: Optional[str],
                    session_id: Optional[str] = None) -> str:
    """mokata's badge for `cwd` — "" when mokata isn't initialized here, the badge is
    disabled, or the engine is unavailable. Never raises.

    0.0.30 C (ST-9) — a mokata hook that could not run outranks the badge: while any
    `hooks-down.<sub>` marker exists the segment says which hook is failing (one `listdir`)."""
    try:
        from mokata_emit import read_hooks_down
        down = read_hooks_down()
    except Exception:  # noqa: BLE001 — the status line never raises
        swallowed()
        down = []
    if down:
        from . import fixes
        return (f"mokata: {down[0]['sub']} hook failing — "
                + fixes.render(fixes.fix_for("hooks", "down", root=cwd or None)))
    try:
        # the cheap question first, on the leaf module: a repo mokata is not set up in renders
        # nothing, and must not pay for `config` + `progress` to learn that (HOOK-BUDGET)
        from .repo_identity import find_project_root, is_initialized
        root = find_project_root(cwd)
        if not is_initialized(root):
            return ""
        from .config import Surface
        from .progress import statusline_badge, statusline_enabled
    except Exception:
        swallowed()
        return ""
    try:
        surface = Surface.load(root)
        if not statusline_enabled(surface):
            return ""
        # TM.S1 — the statusline segment prefixes the run mode (local|team) so a session is
        # never ambiguous about which mode it's in, then the pipeline-stage badge. B-BADGE — the
        # payload's `session_id` scopes the stage strip to THIS session (see `run_resolver`).
        #
        # MCP-R.D2's wait segment (UX-NOTIFY) used to be appended HERE, one call below. Lane F
        # moved the composition into `statusline_badge` and put the wait FIRST — see that
        # function for why order is the deliverable and why composing it here left it unpinned.
        # Nothing is lost: this is `statusline_badge`'s only production caller, so the shipped
        # line gains the ordering and loses nothing it rendered before.
        return statusline_badge(surface, session_name=session_name, session_id=session_id)
    except Exception:
        swallowed()
        return ""


def statusline_refused_text(raw: str = "") -> str:
    """What the statusLine shows in place of a wrapped line the Windows cmd guard refused (D16)."""
    from .plugin_runtime import slash_command
    try:
        cwd = _cwd_and_session_name(raw)[0] if raw else None
    except Exception:                                      # noqa: BLE001 - best-effort root
        swallowed()
        cwd = None
    return f"mokata: statusLine refused — run {slash_command('doctor', cwd or None)}"


def _run_wrapped(command: str, raw: str) -> str:
    """Run the statusLine command that was already in this settings.json (merge-safe
    composition), feeding it the SAME payload, and return its first stdout line. Best-effort +
    bounded: any failure / timeout degrades to "" so mokata's badge still renders and the
    harness never blocks.

    "already in this settings.json" is deliberate and is NOT "the user's own" — see the
    B602 justification below."""
    if not command:
        return ""
    from .quiet_spawn import CmdLineRefused
    try:
        from .quiet_spawn import run_jobbed
        # Justification for the B602 suppression (F10, rewritten — the previous one asserted
        # this string was never under an attacker's control, which is FALSE at the default
        # scope and had been for four releases):
        #
        #   `command` reaches here from ONE writer — `harness_setup._statusline_command`, the
        #   only thing in the package that spells this flag — which composes it from a
        #   `harness_setup.WrapOrigin`: a statusLine command STAMPED WITH THE settings.json IT
        #   WAS READ FROM. That function REFUSES a WrapOrigin whose origin is not the file
        #   being written, so mokata never carries a statusLine command between files or
        #   across scopes. The string that lands here is therefore always one the harness
        #   itself already runs through a shell out of that same file — mokata adds no
        #   execution path, and the human was shown the exact line before approving setup.
        #
        #   NOT "the user's own": at the default `project` scope the file is
        #   `<root>/.claude/settings.json`, Claude Code's checked-in, shareable project
        #   settings — a clone can carry one nobody here wrote. The no-added-privilege
        #   argument above does not depend on who authored it, which is why it is the one
        #   stated. The caller graph it rests on is DERIVED in
        #   `tests/test_stage5_statusline_wrap_origin.py`, so a second writer, a second merge
        #   site, or a `_merge_statusline` that read one file and wrote another goes RED here
        #   rather than quietly turning this comment into a lie.
        #
        # The SHELL stays: it must match how the harness itself runs a statusLine (pipes,
        # $VARS); a shlex.split arg-list would silently break a user's existing line — a
        # behaviour change. It is the process door's `shell_line` (Python's own `shell=True`),
        # 0.0.28 lane B: output in temp files and, on the timeout, the whole tree ended — on
        # Windows `subprocess.run(capture_output, timeout)` answered a timeout with an UNBOUNDED
        # `communicate()`, so a grandchild holding the pipe stalled every statusline tick.
        # Best-effort: any failure, a refusal or the timeout → "".
        _rc, out, _err = run_jobbed(shell_line=command, stdin_bytes=raw.encode("utf-8"),  # nosec B602
                                    timeout=_WRAP_TIMEOUT_SECS)
        first = (out or "").splitlines()
        return first[0].strip() if first else ""
    except CmdLineRefused:
        # Ruling D16 (round-4 verifier M1): the Windows cmd guard refused the user's own line —
        # never a silent blank. A short visible marker in its place; `mokata doctor` names the
        # line, the reason and the fix.
        return statusline_refused_text(raw)
    except Exception:
        swallowed()
        return ""


def statusline_main(argv: Optional[List[str]] = None) -> int:
    """Print mokata's pipeline-stage badge for the Claude Code statusLine. With ``--wrap``
    it first runs the user's pre-existing statusLine command and prepends its output
    (compose, don't clobber). ALWAYS exits 0 and prints at most ONE line; prints nothing
    when there's nothing to show."""
    args = hook_io._parse_flags(argv, "mokata statusLine badge", [
        ("--wrap", dict(default=None,
                        help="a pre-existing statusLine command to run + compose with")),
    ])

    raw = _read_statusline_stdin()
    cwd, session_name, session_id = _cwd_and_session_name(raw)

    their = _run_wrapped(args.wrap, raw) if args.wrap else ""
    mine = _mokata_segment(cwd, session_name, session_id)

    line = "  ".join(part for part in (their, mine) if part)
    if line:
        sys.stdout.write(line + "\n")
    return 0
