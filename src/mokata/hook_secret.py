"""The secret-guard hook — scan one PreToolUse envelope for a secret and say block or allow (G4/I1: the security
block, never overridable).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.

Split out of `hook_cli.py` (0.0.32 SPLIT).
"""

from __future__ import annotations
from .swallow import swallowed

import os
import sys
from . import hook_io

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any, Callable, List, Optional

#: `perf.SECRET_*` / `perf.HOOK_TIMEOUT_S["secret-guard"]` (pinned by a test; `perf` is too heavy to
#: import on a gate hook's clock).
SECRET_TIMEOUT_S = 120.0
SECRET_SCAN_BUDGET_S = 90.0
SECRET_STDIN_IDLE_S = 10.0
SECRET_STDIN_TOTAL_S = 60.0
#: What is kept back from the harness's timeout for rendering and exit, when the launcher reports
#: install time it spent before this process started (`MOKATA_HOOK_SPENT_S`).
_SECRET_EXIT_MARGIN_S = 30.0


def _could_not_scan(raw: "Optional[str]", code: str, cls: str = "") -> hook_io.Verdict:
    """The cannot-scan verdict, by the payload's permission mode (`mokata_emit`'s one table)."""
    from mokata_emit import cannot_scan_kind, cannot_scan_message, envelope_mode_tool
    mode, tool = envelope_mode_tool(raw) if isinstance(raw, str) else (None, None)
    return hook_io.Verdict(cannot_scan_kind(mode), code, cls, cannot_scan_message(tool, code, cls, mode))


def _entered_at() -> float:
    """When THIS hook process began: `mokata_emit`'s import time when the front door ran us, else
    now (an in-process call: tests, the IDE's http gate)."""
    import time
    emit = sys.modules.get("mokata_emit")
    t = getattr(emit, "ENTERED_AT", None) if hook_io.FRONT_DOOR else None
    return t if isinstance(t, float) else time.monotonic()


def _run_bounded(work: "Callable[[], Any]", budget: float, wait=None) -> tuple:
    """`("ok", value)`, `("err", exc)` or `("over", None)` for `work` run on a daemon thread under
    `budget` seconds. A result that lands after the budget is never read (the `is_alive()` check,
    as in `_bounded`). `wait(thread, budget)` is the join, injectable so a test controls time."""
    import threading
    holder: dict = {}

    def _run() -> None:
        try:
            holder["value"] = ("ok", work())
        except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001 — mapped by the caller
            swallowed()
            holder["value"] = ("err", exc)

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    (wait or (lambda t, b: t.join(b)))(thread, budget)
    if thread.is_alive():
        return ("over", None)
    return holder.get("value", ("over", None))


def secret_verdict(raw: "Optional[str]", argv: "Optional[List[str]]", entered_at: float, *,
                   clock=None, wait=None) -> hook_io.Verdict:
    """THE secret guard (ST-10), as one pure-ish function: scan ALL of the input and allow, block,
    or — when it could not scan — the mode table's ask/block. Every exception is mapped HERE, by
    class name only: argparse's `SystemExit` → `input-unreadable`; anything else (KeyboardInterrupt
    included) → `scan-error`. Findings followed by any error still BLOCK. Never raises."""
    import time
    clock = clock or time.monotonic
    try:
        return _secret_verdict(raw, argv, entered_at, clock, wait)
    except SystemExit:
        return _could_not_scan(raw, "input-unreadable")
    except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001 — never a traceback
        swallowed()
        return _could_not_scan(raw, "scan-error", type(exc).__name__)


def _secret_verdict(raw, argv, entered_at, clock, wait) -> hook_io.Verdict:
    flags = [
        ("--text", dict(default=None, help="content to scan")),
        ("--path", dict(default=None, help="target path being written/sent")),
        ("--send", dict(action="store_true", help="content is leaving the machine")),
    ]
    if argv is not None and not argv:
        args = hook_io._parse_flags(argv, "mokata secret guard (sync security hook)", flags, known=False)
    else:
        # argparse writes its own error — which QUOTES the offending value, possibly the very secret
        # being scanned — to stderr before it raises (§9 M6). Its words are swallowed; the verdict
        # names only `input-unreadable`.
        import contextlib
        import io as _io
        with contextlib.redirect_stderr(_io.StringIO()), contextlib.redirect_stdout(_io.StringIO()):
            args = hook_io._parse_flags(argv, "mokata secret guard (sync security hook)", flags,
                                known=False)
    if args.text is not None:
        text, path = args.text, args.path
    else:
        # H2 — the harness ALWAYS sends an envelope: no input is "could not read", never "clean".
        if raw is None or not raw.strip():
            return _could_not_scan(raw, "input-unreadable")
        envelope = hook_io._from_envelope(raw)
        if envelope is not None:
            text, path = envelope
            path = path or args.path        # explicit --path still honored if given
        else:
            text, path = raw, args.path     # raw-text fallback (non-envelope callers)
    try:
        from .govern import scan
    except ImportError as exc:
        return _could_not_scan(raw, "engine-import", type(exc).__name__)

    # SECRET-IGNORE — the repo's RECORDED false positives (entropy layer only). Every failure mode
    # lands on `store=None`, which suppresses NOTHING — fail-closed, and said.
    store, root, ignore_notice = None, None, ""
    try:
        from .govern.secret_ignore import load_for_scan
        root = hook_io._mokata_root(os.path.dirname(os.path.abspath(path)) if path else os.getcwd())
        if root is not None:
            store, ignore_notice = load_for_scan(root)
    except Exception:  # noqa: BLE001 — degrade: scan with NO ignores (stricter), and say so
        swallowed()
        store, ignore_notice = None, ("mokata: the recorded secret false positives could not be "
                                      "read; this call was scanned with none of them applied.")

    # The watchdog (§9 M3/M6): the budget runs from process ENTRY (and counts any install time the
    # launcher spent first), so the answer always lands before the harness's own timeout.
    since = clock() - entered_at
    try:
        spent = float(os.environ.get("MOKATA_HOOK_SPENT_S") or 0.0)
    except ValueError:
        spent = SECRET_TIMEOUT_S
    budget = min(SECRET_SCAN_BUDGET_S, SECRET_TIMEOUT_S - _SECRET_EXIT_MARGIN_S - spent) - since
    if budget <= 0:
        return _could_not_scan(raw, "scan-budget")
    status, value = _run_bounded(
        lambda: scan(text=text or "", path=path, for_send=args.send, ignores=store), budget, wait)
    if status == "over":
        return _could_not_scan(raw, "scan-budget")
    if status == "err":
        return _could_not_scan(raw, "scan-error", type(value).__name__)
    findings = value
    if findings:
        try:
            # ONE shared builder for the wording (R3/R4) — the MCP WriteGate renders the SAME text.
            from .govern.secret_ignore import render_block
            message = render_block(findings, path=path, root=root)
        except Exception:  # noqa: BLE001 — a finding is never turned into an allow by a render error
            swallowed()
            message = (f"BLOCKED: mokata found {len(findings)} likely secret(s) in this call "
                       f"(the detailed report could not be rendered).")
        return hook_io.Verdict("block", message=(ignore_notice + "\n" if ignore_notice else "") + message)
    return hook_io.Verdict("allow", message=ignore_notice)


def _has_text_flag(argv: "Optional[List[str]]") -> bool:
    words = sys.argv[1:] if argv is None else argv
    return any(w == "--text" or str(w).startswith("--text=") for w in words)


def secret_guard_main(argv: Optional[List[str]] = None) -> int:
    """Scan the tool's CONTENT (and its target path) for secrets; BLOCK (exit 2) if any are found,
    or — when it could not scan — ask or block by the permission mode (0.0.30 C, ST-10). Exits only
    0 or 2, and never with a traceback.

    Input resolution (priority): ``--text`` (+ optional ``--path``); else stdin as a PreToolUse JSON
    envelope (scan only ``tool_input``); else stdin as raw text."""
    entered = _entered_at()
    raw = None
    if not _has_text_flag(argv):
        raw = hook_io._read_stdin_bounded(SECRET_STDIN_IDLE_S, SECRET_STDIN_TOTAL_S)
    return _render_secret(secret_verdict(raw, argv, entered))


def _render_secret(v: hook_io.Verdict) -> int:
    if not v.scanned:
        hook_io.HOOK_FAILED.append(v.code)
        try:
            from mokata_emit import note_hooks_down
            note_hooks_down("secret-guard", v.code, v.cls)
        except Exception:  # noqa: BLE001 — the verdict below still stands; the marker is the extra
            swallowed()
            pass
    if v.kind == "block":
        hook_io._err(v.message.rstrip("\n") + "\n")
        return hook_io.BLOCK_EXIT
    if v.kind == "ask":
        io = hook_io._injected()
        if io is not None:
            io["decision"] = "ask"
            io["reason"] = v.message
        else:
            from mokata_emit import ask_payload
            sys.stdout.write(ask_payload(v.message) + "\n")
        return 0
    if v.message:
        hook_io._err(v.message + "\n")
    return 0
