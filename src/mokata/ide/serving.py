"""Serving the IDE: the server record, the port, the stoppable uvicorn server, the announce line, `serve` and the
`python -m mokata.ide.serving` entry point `mokata ide` launches.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.

Split out of `ide/server.py` (0.0.32 SPLIT).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import secrets
import socket
import sys
import threading
import time
from typing import Any, Dict, Optional
from .appstate import AppState, _exit_watch, _idle_watch
from .server import build_app
from . import pairing

IDLE_SECS = 30 * 60

INSTALL_LINE = ('mokata ide needs its web dependencies: pip install "mokata[ide]" '
                "(starlette, uvicorn, sse-starlette — normally already present with mokata's MCP SDK)")
SHUTDOWN_GRACE_SECS = 2.0       # how long a SIGTERM/SIGINT waits for open requests before closing
SWITCH_INTERVAL_SECS = 0.001   # the GIL hand-off interval while serving (see `serve`)


def record_path(root: str) -> str:
    from .statedir import ide_dir
    return os.path.join(ide_dir(root), "server.json")


def read_record(root: str) -> Optional[Dict[str, Any]]:
    """The server record — only if it is OURS and still private (0.0.28 C1: a record planted by another
    account, or left readable by others, is refused, never adopted; `mokata doctor` names it). None: no
    record. A refused one RAISES `errors.RecordRefused` (0.0.29 H4: absent is not refused)."""
    from ..winacl import read_private
    raw = read_private(record_path(root))
    if raw is None:
        return None
    try:
        d = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def _write_record(root: str, data: Dict[str, Any]) -> None:
    """The record holds the server TOKEN: written through the private door (born owner-only)."""
    from ..atomicfile import atomic_write_text
    from .statedir import note_repo
    path = record_path(root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    note_repo(root)                  # P29 — a user-level state dir names the repo it belongs to
    atomic_write_text(path, json.dumps(data), private=True)


def _remove_record(root: str, pid: int) -> None:
    """The shutdown path. A REFUSED record (0.0.29 H4) is not ours to remove: one line says so, it is
    never unlinked, and nothing else in the shutdown is skipped (`mokata doctor --fix` deals with it)."""
    from ..errors import RecordRefused
    try:
        rec = read_record(root)
    except RecordRefused as exc:
        print(f"mokata ide: {exc.line()}; left in place on shutdown", file=sys.stderr)
        return
    if rec and rec.get("pid") == pid:
        try:
            os.remove(record_path(root))
        except OSError:
            pass


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _stopping_server_class():
    import uvicorn

    class StoppingServer(uvicorn.Server):
        """uvicorn's server, with two changes for P37 (closing with jobs running asks first):
        it remembers WHICH signal stopped it, and it does NOT re-raise that signal once it has
        shut down (uvicorn re-raises it, and a re-raised SIGTERM kills the process on the spot —
        every running index build and update died with no word, before `serve`'s cleanup)."""
        stop_signal: Optional[int] = None

        def handle_exit(self, sig: int, frame: Any) -> None:
            if self.stop_signal is None:
                self.stop_signal = sig
            super().handle_exit(sig, frame)

        @contextlib.contextmanager
        def capture_signals(self):
            import signal as _signal
            from uvicorn.server import HANDLED_SIGNALS
            if threading.current_thread() is not threading.main_thread():
                yield
                return
            original = {sig: _signal.signal(sig, self.handle_exit) for sig in HANDLED_SIGNALS}
            try:
                yield
            finally:
                for sig, handler in original.items():
                    _signal.signal(sig, handler)
    return StoppingServer


def _StoppingServer(config: Any) -> Any:
    return _stopping_server_class()(config)


def _on_stop(state: "AppState", sig: Optional[int], *, interactive: Optional[bool] = None,
             read: Any = None) -> str:
    """0.0.26 P37 (Jas: "while closing, it should confirm to run in background") — the server has
    stopped; jobs that outlive their page are still running. Ctrl+C at a terminal ASKS
    (background / cancel safely / wait); any other stop (SIGTERM, no TTY, the idle exit, an
    update's restart) hands them to background workers. Never a silent kill."""
    import signal as _signal
    from . import handoff
    jobs = state.jobs.running_kept() if state.jobs is not None else []
    if not jobs:
        return ""
    if interactive is None:
        try:
            interactive = sig == _signal.SIGINT and sys.stdin.isatty() and sys.stdout.isatty()
        except (OSError, ValueError):
            interactive = False
    choice = handoff.ask(jobs, root=state.root, **({"read": read} if read else {})) \
        if interactive \
        else handoff.BACKGROUND
    if not interactive:
        print(f"mokata ide: stopping with {len(jobs)} job(s) running — they continue in the "
              "background (shown in Activity and Health at the next start)", flush=True)
    handoff.stop(state.jobs, state.root, choice)
    return choice


def announce(state: "AppState", out: Any = None) -> None:
    """0.0.30 F1 — what a server started in the FOREGROUND says once it is listening: its address
    (never a credential), and — only when `out` is a person's terminal — a one-time link. Anything
    else (a pipe, a file, a model's tool) is told the command instead: a pairing link is viewer-grade,
    but nothing is printed where nobody is looking."""
    from ..prompt import real_terminal
    out = sys.stdout if out is None else out
    print(f"mokata ide: serving at http://127.0.0.1:{state.port}/ (Ctrl-C to stop)", file=out,
          flush=True)
    if real_terminal(out):
        nonce = state.pairing.mint({"focus": state.focus} if state.focus else {})
        print(f"  open this one-time link to pair your browser: "
              f"http://127.0.0.1:{state.port}/pair?n={nonce}", file=out, flush=True)
    else:
        print("  to pair a browser, run `mokata ide` in your own terminal", file=out, flush=True)


async def _announce_when_up(server: Any, state: "AppState") -> None:
    """Prints `announce` the moment uvicorn is listening (its `started` flag), never before."""
    while not server.started and not server.should_exit:
        await asyncio.sleep(0.05)
    if server.started:
        announce(state)


def serve(root: str, port: int = 0, focus: Optional[str] = None, demo: bool = False,
          idle_secs: Optional[float] = IDLE_SECS, terminal: bool = False,
          approve_here: bool = False, say: bool = False) -> int:
    """Run the server in THIS process until stopped (or idle). Writes / removes the record.
    `approve_here` (P38): only `mokata ide --foreground` passes it — the code for an in-window
    approval is printed to this process's terminal, so a detached child can never offer it.
    `say` (F1): the foreground prints its address and, at a person's terminal, a one-time link
    once it is listening. The server mints its own control token; no credential is an argument."""
    try:
        import uvicorn
        build_app  # noqa: B018
        import starlette  # noqa: F401
        import sse_starlette  # noqa: F401
    except ImportError:
        print(INSTALL_LINE, file=sys.stderr)
        return 3
    # 0.0.29 H4 — a REFUSED server record (foreign, or readable by others) is never written over on
    # the strength of "no record": the window does not start, and says which file and what to run.
    from ..errors import RecordRefused
    try:
        read_record(root)
    except RecordRefused as exc:
        print(f"mokata ide: {exc.line()}", file=sys.stderr)
        return 1
    if not port and not demo:
        from .bus import preferred_port
        port = preferred_port(root)           # ID.S3: the stable port the http hooks post to
    port = port or free_port()
    # lane S: heavy graph work is pure-Python CPU on the job lanes' threads; at the default 5 ms
    # GIL switch interval every syscall a light route makes (a walk, a git read) waits up to 5 ms
    # to get the interpreter back — measured on the scale repo, /api/tree took 11 s behind one
    # running blast radius. 1 ms keeps light routes responsive; the job lanes barely notice.
    sys.setswitchinterval(SWITCH_INTERVAL_SECS)
    state = AppState(root, secrets.token_urlsafe(32), port, focus, demo, terminal, approve_here)
    pairing.sweep_pair_pages()            # F1: pages a killed server left (their nonces died with it)
    app = build_app(state)
    # lane S: a SIGTERM/SIGINT closes within SHUTDOWN_GRACE_SECS even with heavy work in flight —
    # open requests are cut after the grace, the job lanes' jobs are cancelled, and their
    # threads are daemons, so nothing still computing can hold the process open.
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning",
                            access_log=False, lifespan="off",
                            timeout_graceful_shutdown=SHUTDOWN_GRACE_SECS)
    server = _StoppingServer(config)
    # The record's `token` is the CONTROL token: ping / focus / open / pair-link, nothing else.
    _write_record(root, {"port": port, "pid": os.getpid(), "token": state.control, "root": root,
                         "demo": demo, "started": time.time()})

    async def main():
        tasks = [asyncio.create_task(server.serve()), asyncio.create_task(_exit_watch(server))]
        if say:
            tasks.append(asyncio.create_task(_announce_when_up(server, state)))
        if idle_secs:
            tasks.append(asyncio.create_task(_idle_watch(state, server, idle_secs)))
        await tasks[0]
        for t in tasks[1:]:
            t.cancel()

    try:
        asyncio.run(main())
        _on_stop(state, server.stop_signal)
    finally:
        state.close(SHUTDOWN_GRACE_SECS)   # P32: a running build kills its subprocess on the way out
        from . import nav
        nav.close_layers()          # 0.0.25 IDE-SERVER-LIGHT: no serve process outlives us
        state.terminals.close_all()  # ID.S3: no terminal outlives its window
        _remove_record(root, os.getpid())
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m mokata.ide.serving")
    p.add_argument("--root", required=True)
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--focus", default=None)
    p.add_argument("--demo", action="store_true")
    p.add_argument("--idle", type=float, default=IDLE_SECS)
    p.add_argument("--terminal", action="store_true",
                   help="enable the embedded terminal (unlocked only with your approval passphrase)")
    a = p.parse_args(argv)
    return serve(a.root, a.port, a.focus, a.demo, a.idle or None, a.terminal)


if __name__ == "__main__":
    # Run the IMPORTED module's main, never this `__main__` copy. Started as
    # `python -m mokata.ide.serving` (how `mokata ide` launches it), this file is loaded as `__main__`;
    # the request errors (`BadRequest`) live in `web`, so they stay ONE class however it is launched
    # (the 0.0.30 lane S red — two `BadRequest`s, an unknown run's 400 answered 500 — is closed by
    # that, and this keeps the imported `main` the one that runs).
    from mokata.ide.serving import main as _main
    raise SystemExit(_main())
