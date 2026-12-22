"""`mokata ide` — open the review window (0.0.22 E2), or re-focus the open one."""

from __future__ import annotations

from ._common import add_command

import argparse
import os
import sys

from .. import claims as _claims
from ..errors import RecordRefused


def cmd_ide(args: argparse.Namespace) -> int:
    from ..config import find_project_root
    root = os.path.realpath(find_project_root(args.path or os.getcwd()))
    if getattr(args, "trust", False) or getattr(args, "untrust", False):
        # 0.0.27 P24 — workspace trust (a language server runs the repo's code): the CLI twin of
        # the window's gated Trust. TTY-only, never inside a Claude Code session, ledgered.
        from ..ide.trust import cli_decide
        return cli_decide(root, bool(getattr(args, "trust", False)))
    target = None
    if getattr(args, "target", None):
        # 0.0.27 P11 — `mokata ide path[:line[:col]]`: a file inside the workspace, read from the
        # directory the command ran in. Refused loudly otherwise (nothing is started for it).
        from ..ide.locator import resolve
        from ..ide.nav import PathRefused
        if args.demo or args.foreground:
            print("mokata ide: a path:line:col opens in the normal window — drop "
                  f"{'--demo' if args.demo else '--foreground'}", file=sys.stderr)
            return 2
        try:
            loc = resolve(root, args.target, os.getcwd())
        except PathRefused as exc:
            print(f"mokata ide: {exc}", file=sys.stderr)
            return 2
        target = (loc.path, loc.line, loc.col)
    if args.foreground:
        from ..ide.serving import serve
        port = args.port or 0
        if not port and not args.demo:
            from ..ide.bus import preferred_port
            port = preferred_port(root)    # ID.S3: the stable port `--ide-bridge` hooks post to
        if not port:
            from ..ide.serving import free_port
            port = free_port()
        # 0.0.30 F1: no credential is made here or passed on. The server mints its own control
        # token and, once it is LISTENING, says its address — and a one-time link only to a
        # person's terminal (`server.announce`).
        # P38: a foreground window at a human TTY may print one-time workspace-trust codes to this
        # terminal (re-checked by the server; never in a detached child, never in an agent's shell).
        return serve(root, port, args.session, args.demo, None, terminal=_terminal_wanted(args),
                     approve_here=not args.demo, say=True)
    try:
        from ..ide.launch import open_or_focus
        launched = open_or_focus(root, args.session, demo=args.demo, browser=not args.no_browser,
                                 terminal=_terminal_wanted(args), target=target)
    except ImportError:
        from ..ide.serving import INSTALL_LINE
        print(INSTALL_LINE, file=sys.stderr)
        return 3
    except RuntimeError as exc:
        print(f"mokata ide: {exc}", file=sys.stderr)
        return 1
    except RecordRefused as exc:       # 0.0.29 H4: a refused server record is named, never started over
        print(f"mokata ide: {exc.line()}", file=sys.stderr)
        return 1
    launched.say()
    _bridge_notice(root, launched.base_url, args.demo)
    return 0


def _terminal_wanted(args) -> bool:
    """0.0.25 — the embedded terminal starts processes, so it is OPT-IN (`--terminal`), offered only
    to a human at a TTY, and never inside a Claude Code session (`human_acts.agent_origin`: a window
    the agent opened must not hand the agent a second shell). A refused request says why."""
    if not getattr(args, "terminal", False):
        return False
    from ..human_acts import agent_origin   # 0.0.30 lane B: ONE agent test in src/
    signal = agent_origin(lookup=False)
    if signal:
        print(f"note: --terminal ignored — this is a Claude Code session ({signal}); run "
              "`mokata ide --terminal` from your own terminal", file=sys.stderr)
        return False
    if not _human_tty():
        print("note: --terminal ignored — no interactive terminal (stdin/stdout is not a TTY)",
              file=sys.stderr)
        return False
    return True


def _human_tty() -> bool:
    """ID.S3 — the embedded terminal is offered only to a window a human started at a TTY (doc 109
    §6's bar for approvals: a model-run `mokata ide` has no TTY, so it gets no process-starting
    window)."""
    from ..prompt import real_terminal       # 0.0.29 H-a xplat: Windows NUL is not a terminal
    return real_terminal(sys.stdin) and real_terminal(sys.stdout)


def _bridge_notice(root: str, url: str, demo: bool) -> None:
    """ID.S3 — say so when `--ide-bridge` hooks cannot reach this server (their port was taken)."""
    from ..ide.bus import read_bridge
    try:
        rec = None if demo else read_bridge(root)
    except RecordRefused as exc:       # 0.0.29 H4: absent and refused are different answers
        print(f"note: {exc.line()}; Claude Code's http hooks cannot reach this window until then")
        return
    if rec and f"127.0.0.1:{rec['port']}/" not in url:
        print(f"note: the live-bridge port {rec['port']} was busy, so Claude Code's http hooks "
              "cannot reach this window; follow mode falls back to the hook timeline (≤1 s). Free "
              "the port, or re-run `mokata setup claude --ide-bridge` after deleting "
              ".mokata/temp_local/ide/bridge.json.")


def register(sub, common):
    p = add_command(sub, "ide", group="sessions", engage='Engage when you want to open the review window or local IDE in the browser to see the live diff, the change at any point in time, sessions and pull requests', not_='for opening your own editor or VS Code', parents=[common],
        help=_claims.IDE_3_HELP,
    )
    p.add_argument("target", nargs="?", default=None, metavar="path[:line[:col]]",
                   help="open the window at this file (and line, column) inside the workspace, e.g. "
                        "src/mokata/cli.py:42:7")
    p.add_argument("--session", default=None,
                   help="focus this Claude Code session (its run, files and timeline)")
    p.add_argument("--demo", action="store_true",
                   help="show a clearly-labelled SAMPLE dataset (nothing real), to review the UI")
    p.add_argument("--no-browser", dest="no_browser", action="store_true",
                   help="print the link instead of opening a browser")
    p.add_argument("--foreground", action="store_true",
                   help="serve in this terminal until Ctrl-C (default: a child that exits when idle)")
    p.add_argument("--port", type=int, default=0, help="with --foreground: the port (default: free)")
    p.add_argument("--terminal", action="store_true",
                   help="offer the embedded terminal in the window (off by default; human TTY only, "
                        "never inside a Claude Code session)")
    p.add_argument("--trust", action="store_true",
                   help="mark this workspace TRUSTED so the window may run its language servers "
                        "(they execute project code); a human at a TTY, ledgered")
    p.add_argument("--untrust", action="store_true",
                   help="revoke workspace trust (language servers stop; ledgered)")
    p.set_defaults(func=cmd_ide)


__all__ = ["cmd_ide"]
