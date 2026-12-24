"""R-MCP — the run self-registration seam: every MCP process registers its window in the live-session registry at
start and refreshes on each tool call, so registry liveness is a structural fact.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.

Split out of `mcp/server.py` (0.0.32 SPLIT).
"""

from __future__ import annotations
from ..swallow import swallowed

import sys
import threading
from typing import List

_NOT_INITIALIZED_SAID = threading.Event()

#: The one startup line for a repo without `mokata init` (0.0.28 I1, H9). Fixed text: no path.
NOT_INITIALIZED_NOTICE = ("mokata-mcp: mokata is not initialized here; state tools will refuse "
                          "until `mokata init`")


def _register_this_window(path: str) -> None:
    """Self-register / refresh THIS MCP process in the MS.S2 live-session registry (R-MCP).

    `session_registry.touch` is an idempotent UPSERT-SELF, so the FIRST tool call registers this
    run (session_id/run_id + pid + repo_root + last_seen — the existing MS.S2 `_ENTRY_FIELDS`, no
    new field) and every subsequent call refreshes it.

    0.0.28 I1 (H9, `MCP-NOT-INITIALIZED-READS-AS-SERVER-FAULT`) — a repo that was never `mokata
    init`-ed is NOT a degraded registry. Every Claude Code start in such a checkout used to log
    `session-registry: DEGRADED … check permissions/disk under .mokata/temp_local/`: the wrong cause
    and the wrong fix. It now says, ONCE per process, that mokata is not initialized here, and skips
    registration (there is no state to register into).

    Degrade-clean and D5-classed otherwise: a real registry failure is `note_degraded` ONCE, loudly
    and with its `detail` (the hook then stays fail-open on ambiguity), then swallowed —
    self-registering this window must NEVER break the tool call the user asked for. The class is
    broad on purpose: `touch` spans identity minting, PID/OS probing, and cross-process-locked
    transient-file IO, and none of that is worth failing a user's tool call over."""
    from ..config import ConfigError, Surface, NOT_INITIALIZED
    try:
        surface = Surface.load(path)
    except ConfigError as exc:
        if getattr(exc, "kind", "") == NOT_INITIALIZED:
            if not _NOT_INITIALIZED_SAID.is_set():
                _NOT_INITIALIZED_SAID.set()
                sys.stderr.write(NOT_INITIALIZED_NOTICE + "\n")
                sys.stderr.flush()
            return
        _registry_degraded(exc)
        return
    except Exception as exc:  # noqa: BLE001 - the contract IS broad (see docstring); it SPEAKS.
        swallowed()
        _registry_degraded(exc)
        return
    try:
        from .. import session_registry as SR
        SR.touch(surface)
    except Exception as exc:  # noqa: BLE001 - the contract IS broad (see docstring); it SPEAKS.
        swallowed()
        _registry_degraded(exc)


def _registry_degraded(exc: BaseException) -> None:
    from ..degrade import FAILURE_LOCAL_IO, note_degraded
    note_degraded(
        "session-registry", FAILURE_LOCAL_IO,
        fallback="this window is not recorded in the live-session registry; the run-state gate "
                 "stays fail-open when this repo has ambiguous run state",
        fix="check permissions/disk under `.mokata/temp_local/`, then run `mokata doctor`",
        detail=str(exc))

# R5 — fire-and-forget self-registration threads, tracked so tests/diagnostics can drain them. The
# SERVED path never joins these; draining is a test/diagnostic affordance only.
_REG_LOCK = threading.Lock()
_REG_THREADS: "List[threading.Thread]" = []


def _spawn_registration(path: str) -> "threading.Thread":
    """R5 — self-register THIS window off the served path, in a daemon thread we do not join. A
    stalled registry (a contended cross-process lock) therefore cannot delay the tool call."""
    # O14 — COALESCED: a burst of parallel calls (Claude Code fans tool calls out) used to start one
    # registry write per call, every one contending for the same cross-process registry lock with
    # the hooks. One in flight per path is a refresh; a second adds only contention.
    with _REG_LOCK:
        _REG_THREADS[:] = [x for x in _REG_THREADS if x.is_alive()]   # prune finished
        for x in _REG_THREADS:
            if getattr(x, "_mokata_path", None) == path:
                return x
        t = threading.Thread(target=_register_this_window, args=(path,),
                             name="mokata-mcp-register", daemon=True)
        t._mokata_path = path                                   # type: ignore[attr-defined]
        _REG_THREADS.append(t)
    t.start()
    return t


def _await_registrations(timeout: float = 5.0) -> None:
    """Test/diagnostic seam: block until the spawned self-registrations finish (bounded). NOT on the
    served path — the server never calls this. Registration is fire-and-forget by design (R5); a
    test that asserts the registry side effect calls this to remove the inherent race."""
    with _REG_LOCK:
        threads = list(_REG_THREADS)
    for t in threads:
        t.join(timeout)
