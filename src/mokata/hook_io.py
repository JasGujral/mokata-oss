"""The hook runtime's shared floor: the bounded stdin reader, the one exit-code and event vocabulary, the verdict
record and the process-wide hook state (`FRONT_DOOR`, `HOOK_FAILED`, `_STDIN_MEMO`, `_HOOK_IO`). Every `hook_*` sibling
reads this module; it imports none of them (`hook_cli` holds the dispatcher).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.

Split out of `hook_cli.py` (0.0.32 SPLIT).
"""

from __future__ import annotations
from .swallow import swallowed

import json
import os
import sys

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any, Callable, List, Optional

# `mcp_admin` (≈20 ms: dataclasses, inspect, subprocess, urllib) is imported INSIDE
# `_mcp_reachability_warning`, its only user. Not a cycle workaround — Stage 3d.1 broke that cycle via
# `harness_paths` — but HOOK-BUDGET (0.0.25 Lane HB): every `mokata-hook` subcommand imports this
# module, and only session-start needs the MCP registration check.

# D5 — the degrade notice is imported at the TOP of each of its two users (`secret_guard_main`,
# `gate_guard_main`), never inside their `except`: an import that lives in the handler for "the
# engine could not be imported" is an import that can fail exactly when it is needed, turning a
# swallow into a traceback. It used to be module-level; HOOK-BUDGET moved it to the function top,
# which keeps that guarantee (if `degrade` cannot import, the gate hook fails loud before its try,
# exactly as a failed module import did) while the observability hooks stop paying for it.

# Security-block exit code (PreToolUse): a non-zero exit blocks the tool call.
BLOCK_EXIT = 2

#: P31 — the PostToolUse time the stdlib emitter captured when it spooled a deferred hook (ns since
#: the epoch). Carried in the entry's environment (`MOKATA_*`), so the drainer sees hook time.
HOOK_TIME_ENV = "MOKATA_HOOK_T_NS"

# The two events mokata injects context on, and the names Claude Code keys the payload by. A
# payload stamped with the wrong `hookEventName` is dropped silently, so these are named once.
SESSION_START_EVENT = "SessionStart"

# Keys inside tool_input that name the target path (for path-based detection, e.g. .env).
_PATH_KEYS = ("file_path", "path", "notebook_path", "target_file")

# How long a hook waits for stdin before giving up and using its default. Claude Code's real
# invocation writes its JSON payload and closes stdin, so the read returns instantly at EOF —
# this is pure headroom, not truncation. It only bites when stdin is an OPEN non-TTY pipe with
# no writer, where a bare read() would block forever and hang the session.
_STDIN_READ_TIMEOUT_SECS = 2.0
#: 0.0.26 O12b — True when this process is Claude Code's hook process (set by the `mokata_emit`
#: front door): SessionStart then serves its slow lines from `briefing_cache` and defers the rest
#: to one detached refresher. False in-process (tests, the IDE): the synchronous derivation.
FRONT_DOOR = False

# The raw stdin `main` read for its fast path (`_surely_not_mokata`), handed to the handler's own
# `_read_stdin_bounded` call — stdin can be consumed only once. Set and cleared by `main` around ONE
# invocation, so nothing leaks between in-process calls.
_STDIN_MEMO: list = []

#: 0.0.30 C (ST-9) — set by a handler that could NOT do its job (the secret guard could not scan,
#: the gate guard hit its fail-open floor). Cleared by `main` per call; the `mokata_emit` front door
#: reads it, so only a run that really worked clears that hook's `hooks-down.<sub>` marker.
HOOK_FAILED: list = []

# U8 (0.0.25 Lane HB) — the I/O seam that lets `pretooluse_verdict` run the SAME gate mains in a
# long-lived process (the IDE's `/api/gate`): stdin text in, stderr text out, per call. A
# `contextvars.ContextVar` (per thread / per task, so concurrent requests never share a buffer),
# created on first use so a command hook never imports `contextvars`. None ⇒ real stdin/stderr.
_HOOK_IO = None


def _injected() -> "Optional[dict]":
    return _HOOK_IO.get() if _HOOK_IO is not None else None


def _err(text: str) -> None:
    """The gate hooks' stderr — the message Claude Code shows on a block (exit 2)."""
    io = _injected()
    if io is not None:
        io["err"].append(text)
    else:
        sys.stderr.write(text)


def _system(text: str) -> None:
    """One `systemMessage` the user is SHOWN (stdout JSON at exit 0) — the channel for "this hook
    could not do its job" (0.0.30 C). In-process (`pretooluse_verdict`) it is collected per call."""
    io = _injected()
    if io is not None:
        io.setdefault("system", []).append(text)
    else:
        sys.stdout.write(json.dumps({"systemMessage": text}) + "\n")


def _read_stdin_bounded(timeout: float = _STDIN_READ_TIMEOUT_SECS,
                        total: "Optional[float]" = None) -> Optional[str]:
    """All of stdin, through THE stdin door (`mokata_emit.read_stdin_idle`, 0.0.30 C §9 M7): chunked,
    giving up only after ``timeout`` seconds with NO new chunk (an open pipe with no writer — a bare
    ``read()`` there blocks forever), or past ``total`` when given. None on a timeout or a read
    error (the caller falls back to its own default, or — the secret guard — says it could not
    scan). Decoded UTF-8 with replacement, so a stray byte never raises. Never raises."""
    if _STDIN_MEMO:
        return _STDIN_MEMO[0]          # `main` already read it once for its fast path
    io = _injected()
    if io is not None:
        return io["stdin"]
    if sys.stdin is None:
        return None
    from mokata_emit import read_stdin_idle
    raw = read_stdin_idle(timeout, total)
    return None if raw is None else raw.decode("utf-8", "replace")


def _bounded(work: "Callable[[], Any]", timeout: float, over_budget: Any = None) -> Any:
    """Run `work` on a daemon thread and return its result, or None if it outlives `timeout`.
    Never raises: an exception inside `work` also comes back as None, which every caller already
    treats as "nothing to say" — so there is exactly ONE no-result answer and no caller has to
    tell two flavours of nothing apart.

    The SAME pattern `_read_stdin_bounded` uses, and for the same reason — cross-platform, no
    SIGALRM, Windows-safe (the platform issue #43 was reported on). Deliberately RESULT-RETURNING
    rather than side-effecting: the caller acts on a result only after the join, so a LATE worker
    cannot emit, cannot record, and cannot be observed at all.

    `is_alive()` IS the load-bearing line, not a formality. A worker can populate its result in
    the instant between the join expiring and this check — a COMPLETE pack that arrived LATE, past
    the budget. Reading the holder unconditionally would hand that back and emit it, which is
    precisely what the budget exists to prevent, so a still-running worker is refused on the fact
    that it is still running rather than on whether it happens to have left something behind.

    The abandoned thread is left running as a daemon and dies with the process. Safe here because
    the work is READ-ONLY (`build_injection` runs the ranked recall with `stamp=False`, precisely
    so a per-prompt hook moves no durable state) — the worst a late worker can do is finish a
    computation nobody reads."""
    import threading
    holder: dict = {}

    def _run() -> None:
        try:
            holder["value"] = work()
        except Exception:            # noqa: BLE001 — the caller's own fail-open floor applies
            swallowed()
            holder["value"] = None

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        # over budget — refuse it for RUNNING, not for being empty. `over_budget` lets a caller
        # tell "ran out of time" from "finished with nothing" WITHOUT reading a clock: on Windows
        # `monotonic()` ticks at ~15.6 ms, so `join(0.3)` can return with 0.297 s measured and a
        # clock comparison called a real timeout "not over" (0.0.26 cut, windows legs).
        return over_budget
    return holder.get("value")


def _parse_flags(argv: Optional[List[str]], description: str, flags: "List[tuple]",
                 known: bool = True) -> Any:
    """The hook's flags, parsed — with `argparse` imported only when there IS a flag to parse.

    HOOK-BUDGET (0.0.25 Lane HB): Claude Code launches every hook with NO flags (the payload
    arrives on stdin), and `argparse` costs ~5 ms of a 50 ms observability budget to import and
    build. So an EMPTY argv answers with each flag's default directly; anything else — including
    `argv=None`, which means "read `sys.argv`" — goes through the real parser, unchanged. `flags`
    is the ONE declaration both branches read: `(option, add_argument kwargs)`. `known` picks
    `parse_known_args` (unknown flags ignored) over `parse_args`."""
    if argv is not None and not argv:
        from types import SimpleNamespace
        values = {}
        for option, kw in flags:
            dest = kw.get("dest") or option.lstrip("-").replace("-", "_")
            values[dest] = kw.get("default", False if kw.get("action") == "store_true" else None)
        return SimpleNamespace(**values)
    import argparse
    parser = argparse.ArgumentParser(description=description)
    for option, kw in flags:
        parser.add_argument(option, **kw)
    if known:
        return parser.parse_known_args(argv)[0]
    return parser.parse_args(argv)


def _mokata_root(start: str) -> Optional[str]:
    """`gate_hook.find_mokata_root`, for the hooks that only need the ROOT — without importing
    `gate_hook`, whose run-state machinery (run_resolver, spec_scope, awaiting) costs an
    observability hook ~10 ms it never uses (HOOK-BUDGET, 0.0.25 Lane HB). Both are the same one
    resolver, `repo_identity.resolve_mokata_root`, so they cannot disagree."""
    from .repo_identity import resolve_mokata_root
    return resolve_mokata_root(start).root


# ======================================================================================
# secret-guard (PreToolUse, sync SECURITY hook — G4 + I1)
# ======================================================================================

def _iter_strings(obj):
    """Yield every string value nested anywhere inside obj (dict/list/scalar)."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _iter_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _iter_strings(v)


def _find_path(obj):
    """First path-like string found in a tool_input mapping (for path-based detection)."""
    if isinstance(obj, dict):
        for k in _PATH_KEYS:
            v = obj.get(k)
            if isinstance(v, str) and v:
                return v
        for v in obj.values():
            found = _find_path(v)
            if found:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = _find_path(v)
            if found:
                return found
    return None


def _from_envelope(raw):
    """If raw stdin is a PreToolUse JSON envelope, return (content_to_scan, target_path)
    drawn ONLY from tool_input. Return None if it isn't such an envelope (so the caller
    falls back to raw-text scanning). The envelope metadata is never scanned."""
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict) or "tool_input" not in data:
        return None
    tool_input = data.get("tool_input")
    if not isinstance(tool_input, (dict, list)):
        return None
    content = "\n".join(_iter_strings(tool_input))   # command / content / edit strings only
    path = _find_path(tool_input)
    return content, path


class Verdict:
    """One secret-guard answer (0.0.30 C, ST-10): `kind` in {allow, block, ask}; `code` is "" for a
    completed scan, else one fixed `mokata_emit.DOWN_CODES` value; `cls` an exception CLASS name
    or ""; `message` the text the harness shows. Never carries exception text or input."""

    __slots__ = ("kind", "code", "cls", "message")

    def __init__(self, kind: str, code: str = "", cls: str = "", message: str = "") -> None:
        self.kind, self.code, self.cls, self.message = kind, code, cls, message

    @property
    def scanned(self) -> bool:
        return not self.code

    def __repr__(self) -> str:  # pragma: no cover — debugging aid
        return f"Verdict({self.kind!r}, code={self.code!r}, cls={self.cls!r})"


# ======================================================================================
# subagent-start / subagent-stop (SubagentStart / SubagentStop — HP.S3 + H-3, 0.0.22 D4)
# ======================================================================================

def _hook_payload() -> dict:
    raw = _read_stdin_bounded(_STDIN_READ_TIMEOUT_SECS)
    if not raw or not raw.strip():
        return {}
    try:
        loaded = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


# ======================================================================================
# session-start (SessionStart, async/observability hook — A4 bootstrap + Stage 23 offer)
# ======================================================================================

def _stdin_at_a_terminal() -> bool:
    """True when there is no hook payload to read: no payload was HANDED IN (`run_with_stdin`'s
    memo, an injected io) and the real stdin is missing or a TTY. 0.0.26 O15 — the TTY test came
    first, so a payload the front door / drainer handed in was IGNORED whenever that process's own
    stdin was a terminal: measured under a pty, SessionStart read `{}` (no session id, no source)
    and 25 hook tests failed at Jas's terminal while passing in CI."""
    if _STDIN_MEMO or _injected() is not None:
        return False
    try:
        return sys.stdin is None or sys.stdin.isatty()
    except (ValueError, OSError):
        return False                  # a closed/broken stream: the bounded read answers it


def _read_cwd_from_stdin() -> str:
    """Claude Code passes a JSON payload on stdin; honour its cwd if present."""
    if _stdin_at_a_terminal():
        return os.getcwd()
    raw = _read_stdin_bounded(_STDIN_READ_TIMEOUT_SECS)
    if not raw or not raw.strip():
        return os.getcwd()
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return os.getcwd()
    return payload.get("cwd") or os.getcwd()


def _payload_from_stdin() -> dict:
    """The SessionStart JSON payload as a dict, or `{}` (TTY / EOF / unparseable / not a mapping).
    Reads stdin exactly ONCE — SessionStart needs `cwd` AND (B-BADGE) `session_id` + `source`, and
    stdin can only be consumed once. Same bounded, never-blocks guards as `_read_cwd_from_stdin`."""
    if _stdin_at_a_terminal():
        return {}
    raw = _read_stdin_bounded(_STDIN_READ_TIMEOUT_SECS)
    if not raw or not raw.strip():
        return {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _emit(context: str, event: str = SESSION_START_EVENT) -> None:
    """Emit ONE `additionalContext` payload for `event`.

    The event name was hard-coded to `SessionStart` while there was exactly one context-injecting
    hook. H-1a adds the second (`UserPromptSubmit`), and Claude Code keys the payload on
    `hookEventName` — an emit stamped with the wrong event is silently ignored, so the parameter is
    load-bearing, not cosmetic. It stays a DEFAULT rather than a required argument so every
    existing SessionStart call site is byte-identical.

    ONE channel, deliberately (doc 84's "no second competing channel"): both injection surfaces go
    through this function, so the budget accounting has a single place to live."""
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": context,
        }
    }))


#: Appended by the PLUGIN's `hooks.json` to every command (0.0.23 B3,
#: `HOOKS-FIRE-TWICE-WITH-PLUGIN-AND-PROJECT-WIRING`). Stripped before dispatch — except that
#: `session-start` is handed it back (0.0.25 I-04: the check-on-miss line names the route switch
#: only on the plugin route).
VIA_PLUGIN_FLAG = "--via-plugin"
