"""`mokata-hook` — the console entry point for mokata's Claude Code hooks (Stage 53b).

mokata's hooks used to be launched by a static plugin ``hooks.json`` that ran
``sh launch.sh`` to resolve *a* ``python3`` / ``python`` / ``py`` at run time. That chain
is fragile: Windows has no ``sh``, a GUI-launched macOS Claude Code runs with a minimal
PATH, and any stale config that baked a bare ``python3`` never re-resolves — so test users
hit ``python3: command not found`` on the PreToolUse hook.

The bundled MCP server never had this problem: it's launched as the ``mokata-mcp`` **console
entry point**, resolved exactly like any other installed script. This module gives the hooks
the *same* mechanism: a single ``mokata-hook`` entry point with its subcommands —

    mokata-hook session-start [--plugin-root <dir>]
    mokata-hook secret-guard  [--text … --path … --send]
    mokata-hook gate-guard    [--path … --cwd …]          (SI.1 — the run-state gates)
    mokata-hook statusline    [--wrap <command>]

No bare ``python3``, no ``sh``, no PATH guessing. If ``mokata-mcp`` resolves for a user (it
must, for the MCP server to work), ``mokata-hook`` resolves identically.

Two of these are PreToolUse hooks and BOTH may block with exit 2, for the two sanctioned reasons:
``secret-guard`` is the SECURITY block (G4/I1 — never overridable), and ``gate-guard`` is the
run-state GATE block (SI.1 — a methodology gate, overridable under P14's discipline). They are
independent entries on the same event; neither knows about the other.

This module is the **single source of truth** for the hook runtime. The standalone
``hooks/session_start.py`` / ``hooks/secret_guard.py`` / ``hooks/gate_guard.py`` scripts are thin
shims that import from here, so the legacy ``launch.sh`` fallback (and any direct invocation) still
works.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations
from .swallow import swallowed

import json
import os
import sys
from mokata_emit import QUIET_OUTSIDE_MOKATA
from mokata_emit import surely_not_mokata as _surely_not_mokata
from . import hook_events, hook_io
from .hook_events import (dirty_track_main, pre_compact_main, run_bind_main, session_end_main, stop_gate_main,
                          stop_main, subagent_start_main, subagent_stop_main)
from .hook_gate import gate_guard_main
from .hook_prompt import user_prompt_submit_main
from .hook_secret import secret_guard_main
from .hook_session import session_start_main, _record_plugin_root
from .hook_statusline import statusline_main

# ⚡ HOOK-BUDGET (0.0.25 Lane HB, doc 109 §17.2: an observability hook ≤ 50 ms p95). Python runs
# this module's top level for EVERY `mokata-hook` call, so it and every `hook_*` sibling it imports
# import only json/os/re/sys. `typing` is for readers (the annotations are strings under
# `from __future__ import annotations`), and `threading` and `degrade` (→ dataclasses → inspect) are
# imported where they are used. The observability hooks that have nothing to do outside a mokata
# repo answer from `main` on stdlib alone (`_surely_not_mokata`); measured before/after in the HB
# report. `mcp_admin` (≈20 ms) is imported INSIDE `hook_session._mcp_reachability_warning`, its only
# user: only session-start needs the MCP registration check.
#
# 0.0.32 SPLIT: the hooks live in the `hook_*` siblings, grouped by responsibility (`hook_io` the
# shared floor, `hook_secret`, `hook_gate`, `hook_events`, `hook_session`, `hook_prompt`,
# `hook_statusline`); this module is the dispatcher and the `mokata-hook` entry point.

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Callable, List, Optional

#: The observability hooks that do nothing outside a mokata repo, and the stdlib proof of "outside" —
#: both owned by the `mokata-hook` front door (`mokata_emit`, the stdlib-only emitter), so its fast
#: path and this module's in-process one are the same list and the same walk.
# ======================================================================================
# dispatcher
# ======================================================================================

_SUBCOMMANDS = {
    "session-start": session_start_main,
    "secret-guard": secret_guard_main,
    "gate-guard": gate_guard_main,
    "dirty-track": dirty_track_main,
    "run-bind": run_bind_main,
    "pre-compact": pre_compact_main,
    "subagent-start": subagent_start_main,
    "subagent-stop": subagent_stop_main,
    "stop": stop_main,
    "stop-gate": stop_gate_main,
    "session-end": session_end_main,
    "user-prompt-submit": user_prompt_submit_main,
    "statusline": statusline_main,
}

# The one place the subcommand list is written for HUMANS (both error strings below). Derived
# from `_SUBCOMMANDS` so a new hook cannot be added without appearing in the misconfiguration
# message that tells a user what they mistyped.
_SUBCOMMAND_LIST = " | ".join(_SUBCOMMANDS)


def _plugin_wiring(sub: str) -> List[tuple]:
    """(event, matcher) for every PLUGIN hook that runs `sub`, read from the packaged hooks.json."""
    import json as _json
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hooks", "hooks.json")
    with open(path, encoding="utf-8") as fh:
        data = _json.load(fh)
    out = []
    for event, blocks in (data.get("hooks") or {}).items():
        for block in blocks or []:
            for h in block.get("hooks") or []:
                words = str(h.get("command", "")).split()
                if len(words) >= 2 and words[1] == sub:
                    out.append((event, block.get("matcher")))
    return out


def _matcher_covers(settings_matcher: Optional[str], plugin_matcher: Optional[str]) -> bool:
    """True when the settings hook sees AT LEAST every tool the plugin hook sees. A plain `A|B|C`
    tool list is compared as a set; anything else (a regex) must be identical."""
    if not plugin_matcher:
        return not settings_matcher
    if not settings_matcher:
        return False
    plain = lambda m: all(part.isidentifier() for part in m.split("|"))   # noqa: E731
    if plain(settings_matcher) and plain(plugin_matcher):
        return set(plugin_matcher.split("|")) <= set(settings_matcher.split("|"))
    return settings_matcher == plugin_matcher


def _settings_route_owns(sub: str) -> bool:
    """True when `mokata setup`/`init` wired this SAME hook in settings.json — same subcommand, same
    EVENT, a matcher that covers at least the plugin's — and it resolves.

    With the plugin installed AND project/user wiring present, Claude Code runs every hook twice —
    two `gate_block` events 20 ms apart, the review window launched then re-focused. The settings
    route is the one the user wired explicitly, at an absolute path, so the PLUGIN invocation
    stands down — but ONLY where the settings hook does everything the plugin hook would. A 0.0.21
    wiring's gate-guard matcher has no `Skill|Agent|Task`; standing down for it would have switched
    the gate off for those tools (0.0.23 verification B1). ⛔ A dead settings hook never silences
    the live plugin one, and any doubt — unreadable settings or hooks.json — answers False, so the
    plugin hook runs: a gate that silently does not run is worse than a duplicate."""
    try:
        from .hook_wiring import _settings_hooks, _wired_subcommand
        root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
        mine = _plugin_wiring(sub)
        if not mine:
            return False
        theirs = [h for h in _settings_hooks(root, None)
                  if _wired_subcommand(h) == sub and h.resolves]
        return all(any(h.event == event and _matcher_covers(h.matcher, matcher) for h in theirs)
                   for event, matcher in mine)
    except Exception:
        swallowed()
        return False


def main(argv: Optional[List[str]] = None) -> int:
    """`mokata-hook <subcommand> [args…]`. A missing or unknown subcommand is a
    MISCONFIGURATION (a mis-wired hook command), so it fails VISIBLY with exit 1 rather than
    a silent no-op — otherwise a mis-wired hook looks successful to Claude Code and scripts.
    It must NOT use exit 2: exit 2 is mokata's reserved SECURITY-BLOCK code, and only exit 2
    blocks a PreToolUse tool call — so exit 1 still honors "hooks never block a session on a
    routing mistake" (it fails loud without tripping the security-block path)."""
    argv = list(sys.argv[1:] if argv is None else argv)
    hook_io.HOOK_FAILED.clear()
    if not argv:
        sys.stderr.write(
            f"mokata-hook: missing subcommand ({_SUBCOMMAND_LIST})\n")
        return 1  # misconfiguration → visible exit 1 (NOT 0=silent, NOT 2=security-block)
    sub, rest = argv[0], argv[1:]
    via_plugin = hook_io.VIA_PLUGIN_FLAG in rest
    rest = [a for a in rest if a != hook_io.VIA_PLUGIN_FLAG]
    handler = _SUBCOMMANDS.get(sub)
    if handler is None:
        sys.stderr.write(
            f"mokata-hook: unknown subcommand {sub!r} (expected {_SUBCOMMAND_LIST})\n")
        return 1  # misconfiguration → visible exit 1 (NOT 0=silent, NOT 2=security-block)
    if via_plugin and sub in QUIET_OUTSIDE_MOKATA and not rest:
        hook_io._STDIN_MEMO[:] = [hook_io._read_stdin_bounded(hook_io._STDIN_READ_TIMEOUT_SECS)]
        try:
            try:
                loaded = json.loads(hook_io._STDIN_MEMO[0] or "")
            except (ValueError, TypeError):
                loaded = {}
            cwd = (loaded.get("cwd") if isinstance(loaded, dict) else None) or os.getcwd()
            if isinstance(cwd, str) and _surely_not_mokata(cwd):
                return 0
            return _dispatch(sub, handler, rest, via_plugin)
        finally:
            hook_io._STDIN_MEMO.clear()
    return _dispatch(sub, handler, rest, via_plugin)


def _dispatch(sub: str, handler: "Callable[[List[str]], int]", rest: List[str],
              via_plugin: bool) -> int:
    if via_plugin and _settings_route_owns(sub):
        if sub == "session-start":
            # the plugin root is still recorded — `/mokata:init` finds the bundled engine by it
            root = None
            if "--plugin-root" in rest:
                i = rest.index("--plugin-root")
                root = rest[i + 1] if i + 1 < len(rest) else None
            _record_plugin_root(root)
        return 0
    if via_plugin and sub == "session-start":
        rest = rest + [hook_io.VIA_PLUGIN_FLAG]
    return handler(rest)


def run_with_stdin(argv: List[str], payload: str, observed: Optional[dict] = None) -> int:
    """Run one hook with `payload` standing in for the stdin the harness gave the `mokata_emit` front
    door (doc 109 §17.2, ruling U13) — the same `main`, the same argv. Called by the drainer for a
    spooled observe hook (with what the front door `observed` at hook time), and inline by the front
    door for a hook it does not defer."""
    hook_io._STDIN_MEMO[:] = [payload]
    hook_events._OBSERVED = observed
    try:
        return main(list(argv))
    finally:
        hook_io._STDIN_MEMO.clear()
        hook_events._OBSERVED = None


if __name__ == "__main__":
    raise SystemExit(main())
