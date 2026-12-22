"""MCP wiring — lazily imports the SDK; never imported by the core/CLI.

The MCP SDK is an unconditional dependency of mokata (Python 3.12+ floor), so a plain
`pip install mokata` always provides it. It is still imported LAZILY inside `build_server`, so
the core package and CLI import and run even in a stripped/broken env where the SDK is absent —
`mokata-mcp` then fails LOUD with a fix rather than crashing at import. Note: `mokata.mcp` (this
namespaced package) does NOT shadow the SDK's top-level `mcp` — the absolute
`from mcp.server.fastmcp import FastMCP` below resolves to the installed SDK, and
`mcp_available()`'s import looks up the same top-level SDK, never this package.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import os
import sys
from typing import Any, List, Optional
# tools_read / tools_write populate the shared TOOLS registry as an import side effect. (The
# in-chat `approve` tool was deleted at 0.0.30, J5: no MCP tool decides a proposal.)
from . import tiers, tools_read, tools_write  # noqa: F401
from .calls import (
    CHILD_PROMPT_ENV,
    CHILD_PROMPT_ENV_WINDOWS,
    CHILD_PROMPT_POP_WINDOWS,
    CHILD_SSH_COMMAND,
    cancel_all,
)
from . import registration, sdk

def _disable_child_prompts(nt: Optional[bool] = None) -> None:
    import os
    os.environ.update(CHILD_PROMPT_ENV)
    os.environ.setdefault("GIT_SSH_COMMAND", CHILD_SSH_COMMAND)
    if (os.name == "nt") if nt is None else nt:
        os.environ.update(CHILD_PROMPT_ENV_WINDOWS)
        for k in CHILD_PROMPT_POP_WINDOWS:
            os.environ.pop(k, None)


def _park_stdin() -> Optional[int]:
    """Move the JSON-RPC input to a private, non-inheritable descriptor and point fd 0 (and, on
    Windows, the process's STD_INPUT_HANDLE, which is what `subprocess` actually hands a child) at
    the null device. Returns the private descriptor, or None when fd 0 is closed or unusable — the
    server is then served as-is, exactly as the fd-1 fallback does."""
    import os
    try:
        rpc_in = os.dup(0)                    # `os.dup` gives a non-inheritable descriptor
    except (OSError, ValueError):
        return None
    try:
        null = os.open(os.devnull, os.O_RDONLY)
        try:
            os.dup2(null, 0)
        finally:
            os.close(null)
        if os.name == "nt":
            _windows_set_std_input()
        sys.stdin = open(os.devnull, "r", encoding="utf-8")
    except (OSError, ValueError):
        try:
            os.dup2(rpc_in, 0)                # put it back: never leave fd 0 half-parked
        except OSError:
            pass
        os.close(rpc_in)
        return None
    return rpc_in


def _windows_set_std_input() -> None:
    """Windows: CPython's `subprocess` takes a child's stdin from `GetStdHandle`, not from CRT fd 0,
    so the park also points STD_INPUT_HANDLE at fd 0's (now NUL) handle."""
    import ctypes
    import msvcrt
    handle = msvcrt.get_osfhandle(0)
    ctypes.windll.kernel32.SetStdHandle(ctypes.c_uint32(0xFFFFFFF6),   # STD_INPUT_HANDLE (-10)
                                        ctypes.c_void_p(handle))


def _park_stdout() -> Optional[int]:
    """O14 — duplicate the real stdout to a private fd only the transport writes, and point fd 1
    (plus `sys.stdout`) at stderr, where a stray write is harmless log noise. None when there is no
    usable stderr descriptor to park fd 1 on (a windowless launcher)."""
    import os
    try:
        sys.stdout.flush()
        rpc_out = os.dup(sys.stdout.fileno())
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    except (AttributeError, OSError, ValueError):
        return None
    sys.stdout = sys.stderr
    return rpc_out


def _unpark(rpc_in: Optional[int], rpc_out: Optional[int]) -> None:
    """Put parked descriptors back on fds 0/1 — for the paths that serve as the SDK does (or not at
    all), so nothing is left half-parked."""
    import os
    if rpc_in is not None:
        os.dup2(rpc_in, 0)
        os.close(rpc_in)
        if os.name == "nt":
            _windows_set_std_input()
        sys.stdin = sys.__stdin__
    if rpc_out is not None:
        os.dup2(rpc_out, 1)
        os.close(rpc_out)
        sys.stdout = sys.__stdout__


def main(argv: Optional[List[str]] = None) -> int:
    # 0.0.28 I1 — FIRST: the protocol input leaves fd 0 before anything else can spawn a child.
    rpc_in = _park_stdin()
    import argparse
    parser = argparse.ArgumentParser(
        prog="mokata-mcp",
        description="mokata MCP server (stdio) — mokata operations as native MCP tools.")
    parser.add_argument("--path", default=".",
                        help="repo root the tools operate on (default: current dir)")
    # B-VER: `--version` prints mokata's version and exits 0 BEFORE any SDK import — it is the
    # target of the version-parity probe (`mcp_admin.version_parity`), which launches this exact
    # registered command to learn which mokata the server actually serves. argparse's `version`
    # action fires during `parse_args`, ahead of the `mcp_available()` SDK check below, so the
    # probe target never hangs and never needs MCP deps (works in a stripped env). A server that
    # PREDATES this flag rejects it with exit 2 — and that failure is itself the staleness signal.
    # (It prints to the REAL stdout: fd 1 is parked only after argument parsing.)
    from .. import __version__
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)

    # Fail LOUD, not dead (Stage 3b.1) — and, since MCP-SDK-2-BREAKS-THE-SERVER, fail loud about
    # the RIGHT THING: the message is the SDK state's own (`diagnosis()`), so absent, incompatible
    # and broken can never be told the same thing (doc 85 §7g).
    state = sdk._public_module().sdk_state()
    if not state.usable:
        _unpark(rpc_in, None)
        sys.stderr.write(f"mokata-mcp: {state.diagnosis()}\n")
        return 1

    # 0.0.29 (M1): fd 1 is parked whenever it can be — a closed fd 0 no longer un-parks it.
    rpc_out = _park_stdout()
    _disable_child_prompts()
    # 0.0.29 R-B6 — nothing this server starts outlives it: on POSIX every door tree runs under the
    # lifeline shim (ends its group if this process dies, SIGKILL included).
    from .. import quiet_spawn
    if not quiet_spawn.enable_lifeline() and os.name != "nt":
        sys.stderr.write("mokata-mcp: the process lifeline is unavailable here; processes a tool "
                         "starts may outlive a server that is killed\n")

    # RUN-ID-DRIFT — register this window EAGERLY, at process start, so a window is in the registry
    # from the moment its server exists (a window that had not yet used mokata was otherwise pruned
    # by a sibling as dead). 0.0.28 I1 (H4): it goes through `_spawn_registration`, OFF the startup
    # path and AFTER the fd park — a contended registry lock (up to the bounded wait) can no longer
    # delay `initialize`, and a child it starts can no longer read the protocol input. `_serve`
    # still re-registers per call, as a REFRESH.
    registration._spawn_registration(getattr(args, "path", ".") or ".")
    # 0.0.26 L8 (MP.S1) — on the plugin route (`CLAUDE_PLUGIN_DATA` is exported only to a plugin's
    # servers and hooks) this process IS the pinned `uvx --from "mokata[full]==<v>"` environment:
    # record its interpreter so the plugin's hooks and CLI launcher run the same version, fast.
    # A no-op on every other route; never raises.
    from ..plugin_runtime import record_runtime
    record_runtime()
    # O14b — this process lives for the whole session: share one code-graph `serve` per repo across
    # calls instead of starting (and leaking) one per call.
    from ..knowledge.crg_client import enable_session_pool
    enable_session_pool()
    _orderly_exit_on_signals()
    try:
        _run_stdio(sdk._public_module().build_server(), rpc_in, rpc_out)
    finally:
        _end_everything()
    return 0


def _end_everything() -> None:
    """R-B6, normal exit / EOF / SIGTERM / SIGHUP (both serve paths): every lever pulled, every door
    tree ended. Never raises."""
    try:
        cancel_all()
    finally:
        from .. import quiet_spawn
        quiet_spawn.end_all()


def _orderly_exit_on_signals() -> None:
    """SIGTERM (and SIGHUP on POSIX, unless it is ignored — `nohup`) end the server through its
    `finally`, so `_end_everything` runs instead of the process just dying."""
    import signal

    def _exit(_signum: int, _frame: Any) -> None:
        raise SystemExit(0)
    for name in ("SIGTERM", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is None or (name == "SIGHUP" and os.name == "nt"):
            continue
        try:
            if signal.getsignal(sig) == signal.SIG_IGN:
                continue
            signal.signal(sig, _exit)
        except (OSError, ValueError):
            continue


def _run_stdio(server: Any, rpc_in: Optional[int] = None, rpc_out: Optional[int] = None) -> None:
    """Serve stdio on the PRIVATE descriptors `main` parked (O14 fd 1, 0.0.28 I1 fd 0).

    The protocol owns stdout and stdin: anything else that reached fd 1 used to go into the client's
    JSON-RPC stream (a stray `print`, a child started without captured stdout), and any child that
    read fd 0 swallowed a request. When either descriptor could not be parked (a closed fd, a
    windowless launcher), the server is served as the SDK does — nothing is lost that this host
    could have kept. A non-FastMCP server (a test double) is run as-is.

    The input keeps the SDK's own `errors="replace"` decoding: one invalid byte becomes a parse
    error for that line, never an exception that takes the reader's task group down."""
    import os
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:                                   # pragma: no cover - checked in main
        FastMCP = None                                    # type: ignore[assignment]
    if FastMCP is None or not isinstance(server, FastMCP) or rpc_out is None:
        _unpark(rpc_in, rpc_out)                          # the SDK (or a double) reads fds 0/1
        server.run()
        return
    from io import TextIOWrapper
    import anyio
    from mcp.server.stdio import stdio_server

    # 0.0.29 (M1): fd 0 could not be parked → the SDK reads its own stdin, and the protocol
    # OUTPUT still goes to the parked descriptor, never to fd 1.
    rpc_read = None if rpc_in is None else anyio.wrap_file(
        TextIOWrapper(os.fdopen(rpc_in, "rb"), encoding="utf-8", errors="replace"))
    rpc_write = anyio.wrap_file(TextIOWrapper(os.fdopen(rpc_out, "wb"), encoding="utf-8"))
    low = server._mcp_server                              # FastMCP's own lowlevel server (mcp<2)

    async def _serve_forever() -> None:
        async with stdio_server(stdin=rpc_read, stdout=rpc_write) as (read_stream, write_stream):
            await low.run(read_stream, write_stream, low.create_initialization_options())

    anyio.run(_serve_forever)
