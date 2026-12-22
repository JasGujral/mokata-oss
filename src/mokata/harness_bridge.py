"""Split out of ``mokata.harness_setup`` (0.0.31 X2b2): a pure move, no behaviour change."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional
from mokata.harness_setup import ChangedSincePlan, HTTP_GATES_PATH, IDE_BRIDGE_HEADER, SetupError, _EXPECTED_HOOK_WIRING, _HOOK_SUBCOMMAND, _is_mokata_gate_hook, _load_json, _write_json, http_gate_matcher, http_gates_wired
from mokata.harness_merge import _write_or_remove_json


# ID.S3 (0.0.25, ruling U7) — the OBSERVE-ONLY Claude Code `type: "http"` hooks that post straight to
# the running IDE's event bus (no process spawn). Opt-in: `mokata setup claude --ide-bridge`.
#   * Written to `.claude/settings.local.json` — the URL carries this machine's per-repo port and the
#     header a per-repo hook token, so the entry is machine-local and must never be committed.
#   * Observe-only: the IDE answers 2xx with an EMPTY body ("success, no decision"); a refused or
#     absent server is a NON-BLOCKING error per the hooks reference, so a closed IDE never slows or
#     blocks a session beyond the `timeout`. No `onFailure` (default "continue").
#   * SessionStart is NOT here: the hooks reference says only `command` and `mcp_tool` hooks run on
#     it. The bus learns the session from its first event instead.
#   * No `if` filter: `if` takes exactly ONE positive permission rule and follow mode wants every
#     in-repo edit, which the `matcher` already selects; out-of-repo paths are dropped by the server.
#   * Gate hooks are NOT moved (ruling U8): they stay `mokata-hook` command hooks.
#   * PostToolUse takes NO matcher (0.0.27 P12 ruling): the Activity panel shows EVERY tool the
#     agent ran (Read, Grep, Task, Bash, …), not only the file-mutating ones `dirty-track` watches.
#     The server keeps the tool's NAME and nothing else (`ide.bus.from_claude_hook`).
IDE_BRIDGE_EVENTS: Dict[str, Optional[str]] = {
    "PostToolUse": None,
    "Stop": None,
    "SessionEnd": None,
}


IDE_BRIDGE_TIMEOUT_SECS = 1


IDE_BRIDGE_COMMAND_TIMEOUT_SECS = 5     # Windows command shape: a spawn, then <= 0.25 s of connect


IDE_BRIDGE_MODULE = "mokata.ide.bridge_client"


# U8 (0.0.25 Lane HB, ruling U8) — OPT-IN http GATE hooks: `mokata setup claude --http-gates`. OFF by
# default; the `mokata-hook` command gates stay wired either way and stay the default.
#   * ONE PreToolUse matcher group posting to the IDE's `/api/gate`, whose verdict is
#     `hook_gate.pretooluse_verdict` — the SAME secret-guard + gate-guard code, under the same matchers
#     (the group's matcher is their union; the verdict applies each hook's own).
#   * `onFailure: "block"` (Claude Code ≥ 2.1.295, verified against code.claude.com/docs/en/hooks
#     2026-10-19): a refused connection, a non-2xx or a timeout BLOCKS the tool call. So the flag
#     REQUIRES a running `mokata ide` (`mokata ide --foreground` never idles out): with no server,
#     every gated tool call is refused. Fail-closed is the point of the flag, and the reason it is off.
#   * machine-local like the bridge (port + hook token): `.claude/settings.local.json`. A setup run
#     WITHOUT the flag removes it — a fail-closed lane never outlives the run that did not ask for it.
HTTP_GATES_TIMEOUT_SECS = 10


def http_gate_url(port: int) -> str:
    return f"http://127.0.0.1:{port}{HTTP_GATES_PATH}"


def http_gate_hooks(url: str, token: str) -> Dict[str, List[Dict[str, Any]]]:
    """`{"PreToolUse": [group]}` for the fail-closed http gate — read by the writer and the tests."""
    return {"PreToolUse": [{"matcher": http_gate_matcher(),
                            "hooks": [{"type": "http", "url": url,
                                       "timeout": HTTP_GATES_TIMEOUT_SECS,
                                       "headers": {IDE_BRIDGE_HEADER: token},
                                       "onFailure": "block"}]}]}


def _set_http_gates(path: Path, wiring: Optional[Dict[str, List[Dict[str, Any]]]]) -> bool:
    """Replace mokata's http gate group in `path` with `wiring` (None removes it). Merge-safe: the
    user's own entries and the ID.S3 bridge groups are untouched; a file left empty is deleted
    (unless it holds anything else). Returns True when the file changed."""
    if wiring is None and not http_gates_wired(path):
        return False
    data = _load_json(path) if path.exists() else {}
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}
    for event in list(hooks):
        entries = hooks.get(event)
        if isinstance(entries, list):
            hooks[event] = [e for e in entries
                            if not (isinstance(e, dict) and _is_mokata_gate_hook(e))]
    for event, groups in (wiring or {}).items():
        entries = hooks.get(event)
        hooks[event] = (entries if isinstance(entries, list) else []) + groups
    hooks = {k: v for k, v in hooks.items() if v}
    if hooks:
        data["hooks"] = hooks
    else:
        data.pop("hooks", None)
    _write_or_remove_json(path, data)
    return True


def ide_bridge_hooks(url: str, token: str, root: str = "",
                     windows: Optional[bool] = None) -> Dict[str, List[Dict[str, Any]]]:
    """`{event: [matcher-group]}` for the observe-only bridge hooks — one declaration, read by the
    writer and by the tests.

    O4 (0.0.26) — on WINDOWS the hook is a `type: "command"` hook running `bridge_client`, not an
    http hook: Windows retries a refused localhost connect for ~1 s, and Claude Code's http client
    cannot check first, so every hook cost ~1 s while the IDE was closed. The command hook checks
    the IDE's own record (file + live pid) before any connect and posts with a short timeout. The
    settings file is machine-local, so a per-OS shape is safe. POSIX keeps the http hook (no spawn;
    a refused connect is instant there)."""
    if windows is None:
        windows = os.name == "nt"
    if windows:
        hook: Dict[str, Any] = {"type": "command", "command": sys.executable,
                                "args": ["-m", IDE_BRIDGE_MODULE, "--root", root],
                                "timeout": IDE_BRIDGE_COMMAND_TIMEOUT_SECS}
    else:
        hook = {"type": "http", "url": url, "timeout": IDE_BRIDGE_TIMEOUT_SECS,
                "headers": {IDE_BRIDGE_HEADER: token}}
    out: Dict[str, List[Dict[str, Any]]] = {}
    for event, matcher in IDE_BRIDGE_EVENTS.items():
        group: Dict[str, Any] = {"hooks": [dict(hook)]}
        if matcher:
            group["matcher"] = matcher
        out[event] = [group]
    return out


def _is_mokata_http_hook(entry: Dict) -> bool:
    """True for a matcher group mokata's `--ide-bridge` wired — the POSIX http shape (loopback URL
    to `/api/bus` with mokata's hook header) or the Windows command shape (`-m bridge_client`) — so
    re-setup refreshes it and unsetup removes it, never a user's own."""
    for h in entry.get("hooks", []):
        if not isinstance(h, dict):
            continue
        if h.get("type") == "command":
            args = h.get("args")
            if isinstance(args, list) and IDE_BRIDGE_MODULE in args:
                return True
            continue
        if h.get("type") != "http":
            continue
        url = str(h.get("url", ""))
        headers = h.get("headers")
        if (url.startswith("http://127.0.0.1:") and url.endswith("/api/bus")
                and isinstance(headers, dict) and IDE_BRIDGE_HEADER in headers):
            return True
    return False


def ide_bridge_surfaces(path: Path) -> List[str]:
    """CC-COMPAT — the manifest ids of the Claude Code surfaces the `--ide-bridge` groups in `path`
    actually use (`hook.type.http` for the POSIX shape, `hook.command.args` for the Windows exec
    form). Empty when nothing is wired. Read by doctor to check the installed Claude Code."""
    if not path.exists():
        return []
    hooks = _load_json(path).get("hooks")
    found: List[str] = []
    for entries in (hooks.values() if isinstance(hooks, dict) else []):
        for e in entries if isinstance(entries, list) else []:
            if not (isinstance(e, dict) and _is_mokata_http_hook(e)):
                continue
            for h in e.get("hooks", []):
                sid = ("hook.type.http" if isinstance(h, dict) and h.get("type") == "http"
                       else "hook.command.args" if isinstance(h, dict) and h.get("args") else None)
                if sid and sid not in found:
                    found.append(sid)
    return found


def _merge_ide_bridge(path: Path, wiring: Dict[str, List[Dict[str, Any]]]) -> None:
    """Merge-safe and idempotent, exactly like `_merge_hooks`: drop mokata's prior http groups on
    every event, then add the current ones; the user's own entries are untouched."""
    data = _load_json(path)
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}
    for event in list(hooks):
        entries = hooks.get(event)
        if isinstance(entries, list):
            hooks[event] = [e for e in entries
                            if not (isinstance(e, dict) and _is_mokata_http_hook(e))]
    for event, groups in wiring.items():
        entries = hooks.get(event)
        hooks[event] = (entries if isinstance(entries, list) else []) + groups
    data["hooks"] = {k: v for k, v in hooks.items() if v}
    _write_json(path, data)


def baked_tokens(path: Path) -> List[str]:
    """The hook tokens mokata baked into `path` (its `--ide-bridge` http groups and its `--http-gates`
    group), in file order, each once. Empty for a file with none, or one that cannot be read as JSON.
    Read by `mokata doctor --fix` (0.0.29 H4) to tell a stale bake from a current one."""
    try:                    # one non-blocking read of a regular file: a FIFO never hangs the plan
        data = json.loads(_read_regular(path).decode("utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    hooks = data.get("hooks")
    out: List[str] = []
    for entries in (hooks.values() if isinstance(hooks, dict) else []):
        for e in entries if isinstance(entries, list) else []:
            if not (isinstance(e, dict) and (_is_mokata_http_hook(e) or _is_mokata_gate_hook(e))):
                continue
            for h in e.get("hooks", []):
                headers = h.get("headers") if isinstance(h, dict) else None
                tok = headers.get(IDE_BRIDGE_HEADER) if isinstance(headers, dict) else None
                if isinstance(tok, str) and tok not in out:
                    out.append(tok)
    return out


def foreign_hooks(path: Path) -> List[str]:
    """Every hook entry in `path` that is NOT mokata's, as `<event>: <type> <command or url>` — what a
    `mokata doctor --fix` plan names before it rewrites a file others could have written (0.0.29 H4).
    Control characters are replaced and each line is cut at 200 characters: the plan prints it as
    text, never as anything a terminal would interpret."""
    try:                    # one non-blocking read of a regular file: a FIFO never hangs the plan
        data = json.loads(_read_regular(path).decode("utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    hooks = data.get("hooks")
    out: List[str] = []
    for event, entries in (hooks.items() if isinstance(hooks, dict) else []):
        for e in entries if isinstance(entries, list) else []:
            if not isinstance(e, dict):
                continue
            ours = _is_mokata_http_hook(e) or _is_mokata_gate_hook(e)
            for h in e.get("hooks", []) if isinstance(e.get("hooks"), list) else []:
                # Judged PER HOOK: a group counts as mokata's when ANY hook in it is, so an entry
                # appended inside mokata's group is still named (the re-bake drops that whole group).
                if not isinstance(h, dict) or _is_mokata_http_hook({"hooks": [h]}) \
                        or _is_mokata_gate_hook({"hooks": [h]}):
                    continue
                what = h.get("command") if h.get("type") == "command" else h.get("url")
                args = h.get("args") if isinstance(h.get("args"), list) else []
                text = " ".join(str(x) for x in [what or ""] + args).strip()
                line = f"{event}: {h.get('type')} {text}"
                line = "".join(c if c.isprintable() else "?" for c in line)[:200]
                out.append(line + (" (inside mokata's group: the re-bake drops it)" if ours else ""))
    return out


def _read_regular(path) -> bytes:
    """`path`'s bytes, from ONE handle opened without blocking (`O_NONBLOCK`: a FIFO swapped in at the
    path never hangs the reader) and fstat-checked: anything but a regular file raises `OSError`."""
    import stat as _stat
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    try:
        if not _stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(f"{path} is not a regular file")
        chunks = []
        while True:
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                return b"".join(chunks)
            chunks.append(chunk)
    finally:
        os.close(fd)


def file_digest(path) -> Optional[str]:
    """sha256 of `path`'s bytes, or None when it is absent, unreadable or not a regular file (0.0.29 H-a
    round 3: a FIFO never blocks it). What a `mokata doctor --fix` plan records for every file it will
    act on, so the apply acts only on what the human was shown."""
    import hashlib
    try:
        return hashlib.sha256(_read_regular(path)).hexdigest()
    except OSError:
        return None


def rebake_token(path: Path, rec: Dict[str, Any], root: str, expect: Optional[str] = None) -> bool:
    """Re-bake bridge record `rec` (`port`, `token`) into `path` — ONLY where mokata's groups already
    are (its `--ide-bridge` groups, its `--http-gates` group); nothing is added to a file that had
    neither. The file is read ONCE; `expect` (the sha256 its plan recorded) must match those bytes or
    `ChangedSincePlan` is raised and nothing is written — a hook planted after the plan was shown is
    never kept on a yes that never saw it. The new content is built from those same bytes and written
    once, through `_write_json` (private: temp + replace, so an old weak file, a hard link or a link at
    the path is replaced, never written through). True when the file changed. Raises `SetupError` /
    `OSError` for a file that cannot be parsed or written: `mokata doctor --fix` names it and goes on
    with the rest (0.0.29 H4)."""
    import hashlib
    try:
        raw: Optional[bytes] = _read_regular(path)
    except FileNotFoundError:
        raw = None
    except OSError as exc:
        if expect is not None:
            raise ChangedSincePlan(f"{path} changed since the plan was shown ({exc}): not rewritten — "
                                   f"re-run `mokata doctor --fix` and read the new plan") from exc
        raise SetupError(f"{path} can't be read as a regular file ({exc}) — mokata won't overwrite "
                         f"it. Fix or remove it, then re-run.") from exc
    if expect is not None and (raw is None or hashlib.sha256(raw).hexdigest() != expect):
        raise ChangedSincePlan(f"{path} changed since the plan was shown: not rewritten — re-run "
                               f"`mokata doctor --fix` and read the new plan")
    if raw is None:
        return False
    try:
        data = json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise SetupError(f"{path} isn't valid UTF-8 JSON ({exc}) — mokata won't overwrite a config it "
                         f"can't parse. Fix or remove the file, then re-run.") from exc
    if not isinstance(data, dict):
        raise SetupError(f"{path} isn't a JSON object (found {type(data).__name__}) — mokata won't "
                         f"overwrite it. Fix or remove the file, then re-run.")
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return False
    bridge = gates = False
    for entries in hooks.values():
        for e in entries if isinstance(entries, list) else []:
            if isinstance(e, dict):
                bridge = bridge or _is_mokata_http_hook(e)
                gates = gates or _is_mokata_gate_hook(e)
    if not (bridge or gates):
        return False
    port, token = int(rec["port"]), str(rec["token"])
    wiring: Dict[str, List[Dict[str, Any]]] = {}
    if bridge:
        from .ide.bus import bridge_url
        for event, groups in ide_bridge_hooks(bridge_url(port), token, root=root).items():
            wiring.setdefault(event, []).extend(groups)
    if gates:
        for event, groups in http_gate_hooks(http_gate_url(port), token).items():
            wiring.setdefault(event, []).extend(groups)
    for event in list(hooks):
        entries = hooks.get(event)
        if isinstance(entries, list):
            hooks[event] = [e for e in entries if not (isinstance(e, dict) and (
                (bridge and _is_mokata_http_hook(e)) or (gates and _is_mokata_gate_hook(e))))]
    for event, groups in wiring.items():
        entries = hooks.get(event)
        hooks[event] = (entries if isinstance(entries, list) else []) + groups
    data["hooks"] = {k: v for k, v in hooks.items() if v}
    _write_json(path, data)
    return True


def _strip_ide_bridge(path: Path) -> bool:
    """Remove mokata's http hook groups from `path`; delete the file if nothing else is left."""
    if not path.exists():
        return False
    data = _load_json(path)
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return False
    changed = False
    for event in list(hooks):
        entries = hooks.get(event)
        if not isinstance(entries, list):
            continue
        kept = [e for e in entries if not (isinstance(e, dict) and _is_mokata_http_hook(e))]
        if len(kept) != len(entries):
            changed = True
            if kept:
                hooks[event] = kept
            else:
                del hooks[event]
    if changed:
        if hooks:
            data["hooks"] = hooks
        else:
            data.pop("hooks", None)
        _write_or_remove_json(path, data)
    return changed


def expected_hook_wiring() -> Dict[str, List[Dict[str, Optional[str]]]]:
    """`{event: [{"subcommand", "matcher"}]}` — what a CURRENT `mokata setup claude` wires.

    The declarative half of the wiring (which events, which `mokata-hook` subcommand, which
    matcher) with the install-specific half (the resolved absolute executable) deliberately
    left out: an absolute path differs legitimately between two healthy installs, so comparing
    it would report drift where there is none. Everything here is what a stale wiring actually
    gets WRONG."""
    return {event: [{"subcommand": _HOOK_SUBCOMMAND[spec["script"]],
                     "matcher": spec["matcher"]}
                    for spec in specs]
            for event, specs in _EXPECTED_HOOK_WIRING.items()}
