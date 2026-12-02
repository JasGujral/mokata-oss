"""`mokata setup <harness>` — one-command wiring for using mokata WITHOUT the plugin.

The Claude Code plugin is just a convenient bundle of three portable artifacts mokata
already ships: the prompt templates (``templates/commands/*.md``), the bundled MCP server
(``mokata-mcp``), and the hook scripts (``hooks/``). This module wires those three pieces
into a harness directly, so a user gets the full plugin experience without installing from a
marketplace. The harness still supplies the LLM ("brain"); mokata supplies the structure.

Currently the only harness is ``claude`` (Claude Code). The design leaves room for others
(Gemini CLI, Codex) — each is a different mapping of the same three artifacts.

Everything here is **human-gated** (P2): ``setup`` shows exactly what it will write/merge,
then waits for confirmation (``--yes`` is the non-interactive escape hatch). Writes are
**idempotent** (re-running converges) and **reversible** (``unsetup`` removes what was
wired). JSON files are *merged*, never clobbered — an existing ``.mcp.json`` or
``settings.json`` keeps its other entries.
"""

from __future__ import annotations

from .prompt import read_yes_no

import json
import os
import shlex
import shutil
import sys
import sysconfig
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .fixes import ROUTE_CLI, ROUTE_PLUGIN
from .init import init_repo
from . import MOKATA_DIR, MANIFEST_FILENAME, package_data_root
from . import human_acts
# Stage 3d.1: the shared MCP name + Claude config-path resolution live in the neutral
# `harness_paths` leaf so `mcp_admin` can depend on THEM instead of on this module (which
# broke the mcp_admin ↔ harness_setup cycle). Re-exported below for back-compat importers.
from .harness_paths import (MCP_SERVER_NAME,
                            MCP_TOOL_PERMISSION, claude_mcp_config_path,
                            scope_base)
# Stage 3d.1: cycle gone → the `mcp_admin` import that used to be lazy (below, in
# `setup_harness`) is now a plain module-level import.
from .mcp_admin import parity_lines, status_lines
from .errors import MokataError
from .claude_code_version import since as _cc_since

# Stage 54b — where the original statusLine is stashed when mokata composes over a user's
# own (so `unsetup` can restore it verbatim). Claude Code ignores unknown statusLine keys.
_WRAPPED_KEY = "_mokataWrapped"

# 0.0.30 D r2 (M1, FR-5) — the two KEYED values setup records adding (dotted JSON paths).
MCP_KEY = f"mcpServers.{MCP_SERVER_NAME}"
BASE_REF_KEY = "worktree.baseRef"

# Setup targets (Stage 52: claude/codex; Stage 63: cursor/copilot/windsurf/gemini/aider).
# `cowork` is registry/matrix-only (a plugin host, not a `mokata setup` target).
HARNESSES = ("claude", "codex", "cursor", "copilot", "windsurf", "gemini", "aider")
SCOPES = ("project", "user")

# Per-harness wiring map (Stage 52a, extended Stage 63). Each harness is a different mapping
# of the same portable artifacts; the capabilities a harness lacks are NOT wired (degrade
# clearly — never pretend).
#   dir             — the harness config dir under the scope base
#   commands_subdir — where prompt/slash/workflow commands live (the native surface)
#   command_format  — how a `<name>.md` template is materialized natively:
#                       "md"        → copy as-is (claude/codex/cursor/windsurf)
#                       "prompt.md" → `<name>.prompt.md` (copilot prompt files)
#                       "toml"      → `<name>.toml` with description + prompt (gemini)
#                       "reference" → copied as REFERENCE prompts (aider has no slash cmds)
#   mcp_auto        — auto-register the bundled MCP server where the agent's MCP config schema
#                     matches mokata's `mcpServers` merge (claude/cursor/gemini); else a
#                     documented MANUAL step (codex TOML, copilot VS Code schema, windsurf path)
_HARNESS_DIR = {"claude": ".claude", "codex": ".codex", "cursor": ".cursor",
                "copilot": ".github", "windsurf": ".windsurf", "gemini": ".gemini",
                "aider": ".aider"}
_HARNESS_COMMANDS_SUBDIR = {"claude": "commands", "codex": "prompts", "cursor": "commands",
                            "copilot": "prompts", "windsurf": "workflows",
                            "gemini": "commands", "aider": "mokata-commands"}
_HARNESS_COMMAND_FORMAT = {"claude": "md", "codex": "md", "cursor": "md",
                           "copilot": "prompt.md", "windsurf": "md", "gemini": "toml",
                           "aider": "reference"}
_HARNESS_MCP_AUTO = {"claude": True, "codex": False, "cursor": True, "copilot": False,
                     "windsurf": False, "gemini": True, "aider": False}

# A one-line description of each agent's NATIVE command surface (for the setup plan + docs).
_HARNESS_NATIVE_NOTE = {
    "claude": "Claude Code slash commands (.claude/commands/*.md)",
    "codex": "Codex prompts (.codex/prompts/*.md)",
    "cursor": "Cursor commands (.cursor/commands/*.md) + rules context; MCP via .cursor/mcp.json",
    "copilot": "Copilot prompt files (.github/prompts/*.prompt.md) + instructions context",
    "windsurf": "Windsurf workflows (.windsurf/workflows/*.md) + rules context",
    "gemini": "Gemini CLI commands (.gemini/commands/*.toml) + MCP via .gemini/settings.json",
    "aider": "Aider reference prompts (.aider/mokata-commands/) + conventions context "
             "— Aider has NO native slash-command files",
}

# The MCP server command (mirrors .claude-plugin/plugin.json's mcpServers entry). The
# companion `MCP_SERVER_NAME` now lives in `harness_paths` and is re-exported at the top.
MCP_COMMAND = "mokata-mcp"

# The hook console entry point (mirrors hooks/hooks.json + pyproject `mokata-hook`).
HOOK_COMMAND = "mokata-hook"

# PreToolUse matchers (mirror hooks/hooks.json). TWO independent hooks share this event:
#   secret-guard — the SECURITY block (G4/I1). Also matches Bash: a secret can leak through a
#                  shell command (`echo $KEY >> ...`, a curl with a token), not just a file write.
#   gate-guard   — TWO decisions on one event (see `hook_cli.gate_guard_main`): SELF-PROTECT (the
#                  0.0.16 non-overridable block on writes to installed / out-of-workspace code) and
#                  then the SI.1 RUN-STATE GATES.
#                  It now matches Bash TOO — SELF-PROTECT's doing. The run-state gates still decide
#                  from a target PATH and are UNCHANGED (a Bash call reaches them with no path and
#                  exits before them), but an absolute path block that a one-line `sed -i` walks
#                  around is theatre, so the self-protect lane parses the command for write
#                  destinations. `sed -i` was the known, documented hole this closes; the parser's
#                  bounds are stated honestly in `selfprotect`'s Bash-lane note.
HOOK_PRETOOL_MATCHER = "Write|Edit|MultiEdit|Bash"
#                  0.0.22 C1 adds `Skill`: the model invoking the brainstorm skill records this
#                  session's run INTENT (RUN-REG structural). A Skill call writes nothing, so the
#                  gate lane returns 0 for it straight after recording.
HOOK_GATE_MATCHER = ("Write|Edit|MultiEdit|NotebookEdit|Bash|Skill|Agent|Task|PowerShell|Monitor|"
                     "mcp__.*__run_in_terminal|mcp__.*__open_terminal_tab|mcp__.*__send_keys|"
                     "mcp__.*__type_text|mcp__computer-use__.*")
#                  0.0.30 TR-1 (lane B) adds the HUMAN-ACT lane's tools: `PowerShell` and `Monitor`
#                  (their `command` is a shell command — tool names and the field verified on the
#                  pinned build, `0030-evidence/B/`), and the host tools that type into a person's
#                  terminal or screen. Pinned equal to `human_acts.MATCHER_FRAGMENT` by a test.
#                  0.0.22 D4 adds `Agent|Task` (the tool that starts a subagent, under both of its
#                  Claude Code names): the subagent contract's depth limit is judged on the spawn.
#   dirty-track  — GR.S4 PostToolUse ASYNC OBSERVABILITY hook. File-mutation tools only (it
#                  records the written PATH into the graph dirty-set). NEVER blocks (exit 0
#                  always) — it is not a security lane; the sync PreToolUse blockers are untouched.
HOOK_DIRTY_MATCHER = "Write|Edit|MultiEdit|NotebookEdit|Bash"   # P31: Bash = fallback attribution
#   run-bind     — 0.0.22 C1 PostToolUse on mokata's OWN `session_save`: reads the run id its
#                  `register=true` returned and binds THIS Claude session to it — the one point where
#                  Claude's session id and the MCP's run id meet without a guess (parallel runs).
#                  NEVER blocks (exit 0 always). The matcher is `run_intent.REGISTER_TOOL_RE`, so
#                  the two server names (`mcp install` and the plugin) cannot drift from the reader.
from .run_intent import REGISTER_TOOL_RE as HOOK_RUN_BIND_MATCHER  # noqa: E402
#   user-prompt-submit — H-1a UserPromptSubmit ASYNC CONTEXT-INJECTION hook. Like SessionStart it
#                  takes NO matcher (the event carries no tool), only ADDS `additionalContext`,
#                  and ALWAYS exits 0. Exit 2 on this event does not block a tool call — it eats
#                  the human's TURN — so it is fail-open at every arm.

# DOC-ONBOARD — THE SHAPE `mokata setup claude` WIRES, in one place.
#
# It is declared here rather than inline in `plan_setup` because a SECOND reader needs it:
# `hook_wiring.wiring_drift` asks "is the wiring on disk the wiring THIS mokata writes?", and
# that question is only answerable against the same source the writer uses. Two hand-kept
# copies would drift the instant an event/matcher moved — and a drift check that itself
# drifts is worse than none, because it would nag a current install or bless a stale one.
# `plan_setup` builds `hook_commands` from this; the drift check reads `expected_hook_wiring()`.
_EXPECTED_HOOK_WIRING: Dict[str, List[Dict[str, Optional[str]]]] = {
    "SessionStart": [{"script": "session_start.py", "matcher": None}],
    "UserPromptSubmit": [{"script": "user_prompt_submit.py", "matcher": None}],
    "PreToolUse": [{"script": "secret_guard.py", "matcher": HOOK_PRETOOL_MATCHER},
                   {"script": "gate_guard.py", "matcher": HOOK_GATE_MATCHER}],
    "PostToolUse": [{"script": "dirty_track.py", "matcher": HOOK_DIRTY_MATCHER},
                    {"script": "run_bind.py", "matcher": HOOK_RUN_BIND_MATCHER}],
    # H-1b (0.0.22 D1) — persist this session's run position before a compaction (no matcher:
    # manual and auto compactions both lose the conversation).
    "PreCompact": [{"script": "pre_compact.py", "matcher": None}],
    # HP.S3 + H-3 (0.0.22 D4) — the subagent contract: recorded and said at start, its HandbackReport
    # read at stop. No matcher: every agent type in a pipeline session is contracted.
    "SubagentStart": [{"script": "subagent_start.py", "matcher": None}],
    "SubagentStop": [{"script": "subagent_stop.py", "matcher": None}],
    # H-1c (0.0.22 D6) — the session harvest: each rewrites this session's DRAFT note (never a
    # memory; a person accepts it). No matcher; always exit 0, silent.
    # R1 (0.0.26) — the Stop EVIDENCE gate, SYNCHRONOUS beside the deferred harvest: a "done" the
    # run's record does not back is sent back with the reason (fail-closed; never a trap).
    "Stop": [{"script": "stop.py", "matcher": None},
             {"script": "stop_gate.py", "matcher": None}],
    "SessionEnd": [{"script": "session_end.py", "matcher": None}],
}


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
IDE_BRIDGE_HEADER = "X-Mokata-Hook"
LOCAL_SETTINGS = "settings.local.json"


# U8 (0.0.25 Lane HB, ruling U8) — OPT-IN http GATE hooks: `mokata setup claude --http-gates`. OFF by
# default; the `mokata-hook` command gates stay wired either way and stay the default.
#   * ONE PreToolUse matcher group posting to the IDE's `/api/gate`, whose verdict is
#     `hook_cli.pretooluse_verdict` — the SAME secret-guard + gate-guard code, under the same matchers
#     (the group's matcher is their union; the verdict applies each hook's own).
#   * `onFailure: "block"` (Claude Code ≥ 2.1.295, verified against code.claude.com/docs/en/hooks
#     2026-10-19): a refused connection, a non-2xx or a timeout BLOCKS the tool call. So the flag
#     REQUIRES a running `mokata ide` (`mokata ide --foreground` never idles out): with no server,
#     every gated tool call is refused. Fail-closed is the point of the flag, and the reason it is off.
#   * machine-local like the bridge (port + hook token): `.claude/settings.local.json`. A setup run
#     WITHOUT the flag removes it — a fail-closed lane never outlives the run that did not ask for it.
HTTP_GATES_TIMEOUT_SECS = 10
HTTP_GATES_MIN_CLAUDE_CODE = _cc_since("hook.onFailure")    # CC-COMPAT manifest, never typed here
HTTP_GATES_PATH = "/api/gate"


def http_gate_url(port: int) -> str:
    return f"http://127.0.0.1:{port}{HTTP_GATES_PATH}"


def http_gate_matcher() -> str:
    """The union of the two command gates' matchers, in their order, each tool once."""
    seen: List[str] = []
    for tool in (HOOK_PRETOOL_MATCHER + "|" + HOOK_GATE_MATCHER).split("|"):
        if tool not in seen:
            seen.append(tool)
    return "|".join(seen)


def http_gate_hooks(url: str, token: str) -> Dict[str, List[Dict[str, Any]]]:
    """`{"PreToolUse": [group]}` for the fail-closed http gate — read by the writer and the tests."""
    return {"PreToolUse": [{"matcher": http_gate_matcher(),
                            "hooks": [{"type": "http", "url": url,
                                       "timeout": HTTP_GATES_TIMEOUT_SECS,
                                       "headers": {IDE_BRIDGE_HEADER: token},
                                       "onFailure": "block"}]}]}


def _is_mokata_gate_hook(entry: Dict) -> bool:
    """True for the matcher group `--http-gates` wired (loopback `/api/gate` + mokata's header)."""
    for h in entry.get("hooks", []):
        if not isinstance(h, dict) or h.get("type") != "http":
            continue
        url = str(h.get("url", ""))
        headers = h.get("headers")
        if (url.startswith("http://127.0.0.1:") and url.endswith(HTTP_GATES_PATH)
                and isinstance(headers, dict) and IDE_BRIDGE_HEADER in headers):
            return True
    return False


def http_gates_wired(path: Path) -> bool:
    """Does this settings file carry mokata's http gate group? (doctor + the plan read this)"""
    if not path.exists():
        return False
    hooks = _load_json(path).get("hooks")
    return isinstance(hooks, dict) and any(
        isinstance(e, dict) and _is_mokata_gate_hook(e)
        for entries in hooks.values() if isinstance(entries, list) for e in entries)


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


def local_settings_ignored(root: str) -> Optional[bool]:
    """Is `.claude/settings.local.json` git-ignored in `root`? None when git cannot say (no git,
    not a repo). Claude Code only ignores that file when IT creates it; mokata writing it first
    must not leave a hook token one `git add .` away from a commit."""
    import subprocess
    from .quiet_spawn import hidden
    try:
        r = subprocess.run(["git", "-C", str(root), "check-ignore", "-q",
                            ".claude/" + LOCAL_SETTINGS], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
                           **hidden())
    except (OSError, subprocess.SubprocessError):
        return None
    return {0: True, 1: False}.get(r.returncode)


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


def repo_root() -> Path:
    """The directory that holds the packaged artifacts — ``templates/`` and ``hooks/``.

    Stage 3: these live INSIDE the package, so this resolves to the ``mokata`` package
    directory for BOTH a pip-installed wheel (site-packages/mokata) and a clone/editable
    install (``<clone>/src/mokata``) — no manual clone required. It is a real directory
    containing the data in either case, which is what the ``--plugin-root`` embedding and
    the SessionStart hook need to locate the bundled engine."""
    return package_data_root()


def _templates_dir() -> Path:
    return repo_root() / "templates" / "commands"


def _hooks_dir() -> Path:
    return repo_root() / "hooks"


class SetupError(MokataError):
    """Raised when the artifacts mokata needs to wire can't be found."""


class ChangedSincePlan(SetupError):
    """A file `mokata doctor --fix` was about to rewrite is not the file its plan showed (0.0.29 H4
    round 2, verifier M3): nothing is written to it."""


# --------------------------------------------------------------------------------------
# Scope → target paths
# --------------------------------------------------------------------------------------

@dataclass
class Targets:
    """Resolved filesystem targets for a (scope, harness) choice."""
    base: Path                       # the directory the harness config dir lives under
    commands_dir: Path               # <base>/<hdir>/<commands subdir>
    settings_path: Optional[Path]    # <base>/.claude/settings.json (None when no hook wiring)
    mcp_path: Optional[Path]         # MCP config (None when the harness isn't auto-wired)
    skills_dir: Optional[Path] = None  # <base>/.claude/skills (Agent Skills — claude only)


def resolve_targets(scope: str, root: str, home: Optional[str] = None,
                    harness: str = "claude") -> Targets:
    if scope not in SCOPES:
        raise ValueError(f"unknown scope '{scope}'; choose one of {SCOPES}")
    if harness not in HARNESSES:
        raise ValueError(f"unknown harness '{harness}'; choose one of {HARNESSES}")
    base = scope_base(scope, root, home)
    hdir = _HARNESS_DIR[harness]
    commands_dir = base / hdir / _HARNESS_COMMANDS_SUBDIR[harness]
    settings_path = base / hdir / "settings.json"
    if _HARNESS_MCP_AUTO[harness]:
        if harness == "claude":
            # Claude Code's user-scoped MCP config lives in ~/.claude.json (where
            # `claude mcp add --scope user` writes); project scope uses .mcp.json.
            # Delegated to the neutral leaf so mcp_admin resolves the SAME path.
            mcp_path = claude_mcp_config_path(scope, root, home)
        elif harness == "cursor":
            mcp_path = base / ".cursor" / "mcp.json"        # `mcpServers` schema
        elif harness == "gemini":
            mcp_path = base / ".gemini" / "settings.json"   # top-level `mcpServers` (merged)
        else:                                               # generic mcpServers fallback
            mcp_path = base / hdir / "mcp.json"
    else:
        mcp_path = None              # harness auto-MCP not supported — manual step
    # Agent Skills are a Claude Code surface (`.claude/skills/<name>/SKILL.md`); only claude
    # gets a skills target. Other harnesses leave it None (nothing written / nothing to undo).
    skills_dir = (base / hdir / "skills") if harness == "claude" else None
    return Targets(base=base, commands_dir=commands_dir,
                   settings_path=settings_path, mcp_path=mcp_path, skills_dir=skills_dir)


# --------------------------------------------------------------------------------------
# Plan
# --------------------------------------------------------------------------------------

@dataclass
class SetupPlan:
    harness: str
    scope: str
    profile: str
    root: str
    with_hooks: bool
    targets: Targets
    command_files: List[str]          # basenames to copy
    needs_init: bool                  # .mokata/manifest.json absent
    # SI.1: event -> the LIST of hook entries mokata wires on it, each
    # `{"command", "args", "matcher"?}`. It was one command per event until PreToolUse had to
    # carry BOTH the secret-guard (security) and the gate-guard (run-state) hooks, with
    # DIFFERENT matchers — so the value is a list and the matcher travels with its own command
    # instead of being assumed per event.
    # HOOK-SHELL-AGNOSTIC: `command` is the bare executable and `args` the argument vector
    # (EXEC form) — NOT a shell command line. See `_hook_exec`.
    hook_commands: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)
    mcp_auto: bool = True             # auto-register the MCP server (claude); else manual
    grant: bool = False               # grant CC permission for mokata's MCP tools (claude)
    unsupported: List[str] = field(default_factory=list)  # capabilities this harness lacks
    skill_names: List[str] = field(default_factory=list)  # Agent Skills to install (claude)
    # F8a — the hand-authored DOMAIN skills `apply_setup` COPIES alongside the rendered ones.
    # They were written by the apply and named by no plan, so `render_setup_plan` under-reported
    # the write by the whole domain set. The plan now carries them and the apply installs THIS
    # list, so what the human is shown and what lands are one declaration, not two.
    domain_skill_names: List[str] = field(default_factory=list)
    skill_orphans: List[str] = field(default_factory=list)  # stale mokata skills to PRUNE (sync)
    # The home override the targets were resolved under. Carried on the plan because
    # `render_setup_plan` has to re-read the SAME settings.json to disclose what mokata would
    # run through a shell (F10) — a preview that resolved a different file than the apply is
    # exactly the drift the disclosure exists to prevent.
    home: Optional[str] = None
    # ID.S3 — wire the observe-only http hooks to the IDE bus (`--ide-bridge`); and why not, when
    # asked for and not possible here (user scope, no hooks, not claude).
    ide_bridge: bool = False
    ide_bridge_note: str = ""
    # U8 — the opt-in fail-closed http gate hooks (`--http-gates`); and why not, when asked for and
    # not possible here.
    http_gates: bool = False
    http_gates_note: str = ""
    # 0.0.26 L2 — `--skills-only`: write ONLY the vendored tier (commands + Agent Skills, and the
    # stale/orphan cleanup that goes with them). No init, no MCP, no hooks, no settings.json.
    skills_only: bool = False
    # 0.0.26 P31 — Claude Code's native session worktrees: `worktree.baseRef: "head"`,
    # `.worktreeinclude`, `.claude/worktrees/` in .gitignore (claude, project scope, with hooks).
    worktree_rows: List[Any] = field(default_factory=list)
    # 0.0.30 D r3 (M6) — the user's own `mcpServers.mokata` entry, KEPT (not overwritten) and named
    # in the plan; None when setup writes its entry (absent, equal, or an earlier setup's own).
    mcp_kept: Any = None


# The hook scripts (kept as standalone shims) map to `mokata-hook` subcommands.
_HOOK_SUBCOMMAND = {"session_start.py": "session-start", "secret_guard.py": "secret-guard",
                    "gate_guard.py": "gate-guard", "dirty_track.py": "dirty-track",
                    "user_prompt_submit.py": "user-prompt-submit", "run_bind.py": "run-bind",
                    "pre_compact.py": "pre-compact", "subagent_start.py": "subagent-start",
                    "subagent_stop.py": "subagent-stop", "stop.py": "stop",
                    "stop_gate.py": "stop-gate",
                    "session_end.py": "session-end"}


def _hook_exec(script: str) -> Dict[str, Any]:
    """The EXEC-FORM hook spec `mokata setup claude` wires: `{"command": <exe>, "args": [...]}`.

    Stage 53b / B1: hooks launch the `mokata-hook` console entry point — the SAME mechanism
    (and the SAME resolver, `resolved_console_script`) the bundled `mokata-mcp` server uses —
    instead of a bare `python3` or the `sh launch.sh` chain. `mokata setup` runs from the
    installed package, so `mokata-hook` is a guaranteed sibling console script; B1 resolves it
    to an ABSOLUTE path (via the interpreter-sibling fallback `which` alone misses) so hooks
    fire under the GUI-launched minimal PATH.

    HOOK-SHELL-AGNOSTIC — why this is EXEC form and not a command string. Absent `args`, the
    harness runs a hook in SHELL form, and "no `shell` key" selects the DEFAULT shell, which on
    a Windows box without Git Bash is PowerShell. The string this used to emit —
    `"<abs>\\mokata-hook.exe" secret-guard` — opens PowerShell in EXPRESSION mode on its leading
    quote, making the path a string literal and the subcommand a bare word after it: a parse
    error, so the gate never ran. Exec form is spawned directly with no shell on any platform,
    so no quoting rule and no executable-extension search can reach it, and each argument stays
    exactly one argument. On Windows exec form requires a REAL executable, which is precisely
    what `resolved_console_script`'s `.exe` branch already returns.

    The PLUGIN path cannot do this: a static hooks.json cannot bake in an install-time path and
    so must keep the self-resolving shim, which is not a spawnable executable on Windows. It
    names its shell instead (`"shell": "bash"` in `hooks/hooks.json`) so the Git-Bash-less case
    fails LOUD with the harness's own named error rather than silently."""
    exe = resolved_console_script(HOOK_COMMAND)
    sub = _HOOK_SUBCOMMAND[script]
    args = [sub]
    if sub == "session-start":
        # Forward the clone root so /mokata:init can locate the bundled engine (manual setup
        # has no ${CLAUDE_PLUGIN_ROOT}). Its OWN argv element — never a quoted blob a shell
        # would have had to re-split, which is the whole point of exec form.
        # `str(...)`: argv elements must be strings — `repo_root()` is a Path, and a Path here
        # would not survive the JSON write into settings.json.
        args += ["--plugin-root", str(repo_root())]
    # 0.0.30 C (ST-9) — the same timeout table `hooks/hooks.json` carries (`perf.HOOK_TIMEOUT_S`), and
    # the secret guard's `onFailure: "block"`: a stall past its timeout blocks the call, never allows it.
    from .perf import HOOK_TIMEOUT_S
    spec: Dict[str, Any] = {"command": exe, "args": args, "timeout": HOOK_TIMEOUT_S[sub]}
    if sub == "secret-guard":
        spec["onFailure"] = "block"
    return spec


def _hook_command(script: str) -> str:
    """The same hook rendered as a human-readable command line, for DISPLAY only.

    What `setup` previews and what doctor prints; NOT what is wired (see `_hook_exec` — the
    wiring is exec form and never goes through a shell). Rendered from `_hook_exec` so the two
    can never drift."""
    spec = _hook_exec(script)
    parts = [f'"{spec["command"]}"']
    for arg in spec["args"]:
        parts.append(f'"{arg}"' if " " in arg else arg)
    return " ".join(parts)


# ---------------------------------------------------------------------------------------
# F10 — the statusLine composition is the one thing mokata writes into a user's harness
# config that later reaches a SHELL. `hook_cli._run_wrapped` runs it with `shell=True`, and
# `shell=True` is CORRECT there: it is the user's own statusLine and it has to keep working,
# pipes and `$VARS` and all. What was NOT correct was the reason written beside it.
#
# The `# nosec B602` justification claimed the string is "the user's OWN pre-existing
# statusLine command … Not attacker input." That is a claim about THIS caller graph, and at
# the DEFAULT scope it is false: `scope` defaults to "project" everywhere setup is driven
# from, so the file read is `<root>/.claude/settings.json` — which in Claude Code's own
# layout is the checked-in, shared project settings file (`settings.local.json` is the
# personal one). A clone can carry it. Nobody in this repo authored it.
#
# THE PROPERTY THAT IS ACTUALLY TRUE, AND IS NOW ENFORCED RATHER THAN ASSERTED: mokata
# composes only over a statusLine it read from THE VERY FILE IT IS WRITING. It never carries
# a command from one settings.json into another, and never across scopes. So mokata adds no
# execution path that the harness's own reading of that same file does not already have —
# and that is a statement about two paths being equal, which code can check.
#
# `WrapOrigin` is §7g's model (`RunResolution`): an answer that carries its own provenance
# cannot be mistaken for a different answer. The command travels WITH the file it came from,
# so `_statusline_command` can refuse a foreign one instead of trusting a comment.

@dataclass(frozen=True)
class WrapOrigin:
    """A pre-existing statusLine command AND the settings.json it was read from."""
    command: str
    origin: Path


def _read_wrap_origin(path: Path, data: Dict) -> Optional[WrapOrigin]:
    """The ONE place a `--wrap` value is derived: the existing `statusLine` in `data`, stamped
    with the file it came from. None when there is nothing to compose over.

    Two shapes yield a command — a user's own block, and the original we stashed under
    ``_mokataWrapped`` on a previous setup (so re-running never double-wraps). Read by BOTH
    `_merge_statusline` (which writes it) and `statusline_wrap_disclosure` (which shows it
    before approval), so the preview and the write cannot disagree."""
    existing = data.get("statusLine")
    if not isinstance(existing, dict):
        return None
    if _is_mokata_statusline(existing):
        wrapped = existing.get(_WRAPPED_KEY)
    else:
        wrapped = existing
    if not isinstance(wrapped, dict):
        return None
    command = wrapped.get("command")
    if not isinstance(command, str) or not command:
        return None
    return WrapOrigin(command=command, origin=path)


def _statusline_command(destination: Path, wrap: Optional[WrapOrigin] = None) -> str:
    """The Claude Code statusLine command mokata writes into `destination`.

    Stage 54b / B1: the SAME absolute-path-resolved `mokata-hook` console entry point the
    hooks use (shared `resolved_console_script`, so it also survives the GUI-launched minimal
    PATH). With `wrap` set, mokata COMPOSES over an existing statusLine (runs theirs, then
    appends mokata's) instead of clobbering.

    F10 — REFUSES a `wrap` that came from any file other than `destination`. This is the
    property `hook_cli._run_wrapped`'s `# nosec B602` reasons from; enforcing it here is what
    turns that comment from a promise into a consequence."""
    from .fs_identity import same_entry
    if wrap is not None and not same_entry(str(wrap.origin), str(destination)):
        raise SetupError(
            f"refusing to compose a statusLine command read from {wrap.origin} into "
            f"{destination}. mokata wraps ONLY a statusLine it read from the same "
            f"settings.json it is writing, so a command can never be carried across scopes "
            f"(project <-> user) or between files — that string is run through a shell on "
            f"every statusline tick, and the file's owner is the only person who ever "
            f"approved it."
        )
    exe = resolved_console_script(HOOK_COMMAND)
    cmd = f'"{exe}" statusline'
    if wrap is not None and wrap.command:
        cmd += f" --wrap {shlex.quote(wrap.command)}"
    return cmd


# --- P2: the human SEES the command before approving it --------------------------------
# Three human gates can reach `_merge_statusline` (`mokata setup`, the first-run wizard,
# `mokata reconfigure`). All three render this; the cross-check in
# `tests/test_stage5_statusline_wrap_origin.py` fails if a fourth appears.

WRAP_NONE = "none"                # no existing statusLine — nothing will run through a shell
WRAP_COMPOSES = "composes"        # there IS one, and mokata will run it
WRAP_UNREADABLE = "unreadable"    # settings.json exists and cannot be parsed — setup refuses

# ⚠ THREE STATES, NEVER TWO (doc 85 §7g). "nothing to disclose" and "I could not read the file
# I would have disclosed" are different facts, and only the first is a reassurance. Folded
# together they would render as silence, and silence here reads as "no shell command involved".


@dataclass(frozen=True)
class WrapDisclosure:
    """What the human is told about the statusLine composition before they approve it."""
    state: str
    settings_path: Path
    scope: str
    origin: Optional[WrapOrigin] = None   # set iff state == WRAP_COMPOSES
    composed: str = ""                    # the exact command line that lands in settings.json
    error: str = ""                       # set iff state == WRAP_UNREADABLE


def statusline_wrap_disclosure(harness: str, root: str, scope: str = "project",
                               home: Optional[str] = None,
                               with_hooks: bool = True) -> WrapDisclosure:
    """READ-ONLY probe of the settings.json setup would merge: what (if anything) mokata would
    run through a shell, and where it came from. Never writes."""
    t = resolve_targets(scope, root, home, harness)
    path = t.settings_path
    wired = (with_hooks and harness == "claude" and path is not None
             and _statusline_setting_on(root))
    if not wired:
        return WrapDisclosure(state=WRAP_NONE, settings_path=path or Path(root), scope=scope)
    try:
        data = _load_json(path)
    except SetupError as exc:
        return WrapDisclosure(state=WRAP_UNREADABLE, settings_path=path, scope=scope,
                              error=str(exc))
    origin = _read_wrap_origin(path, data)
    if origin is None:
        return WrapDisclosure(state=WRAP_NONE, settings_path=path, scope=scope)
    return WrapDisclosure(state=WRAP_COMPOSES, settings_path=path, scope=scope, origin=origin,
                          composed=_statusline_command(path, origin))


def render_wrap_disclosure(d: WrapDisclosure) -> List[str]:
    """The disclosure lines for a human gate — EMPTY when nothing would run through a shell,
    so a preview with no composition is byte-identical to before."""
    if d.state == WRAP_NONE:
        return []
    if d.state == WRAP_UNREADABLE:
        return ["",
                "!! mokata could NOT read the statusLine in:",
                f"     {d.settings_path}",
                "   so it cannot show you what it would run. Setup will REFUSE this file "
                "rather than",
                "   overwrite it:",
                f"     {d.error}"]
    origin = d.origin
    where = ("a PROJECT file — it lives in this checkout and can be committed, so it is not "
             "necessarily one you wrote"
             if d.scope == "project" else "your own user settings")
    return ["",
            "!! This settings.json ALREADY has a statusLine, and mokata composes over it "
            "rather than",
            "   replacing it — which means mokata will RUN IT THROUGH A SHELL on every "
            "statusline",
            "   tick, exactly as your harness runs it now. Read it before approving:",
            "",
            f"     it came from : {d.settings_path}",
            f"     which is     : {where}",
            f"     it runs      : {origin.command}",
            "",
            "   and this is the exact line mokata will write:",
            "",
            f"     {d.composed}",
            "",
            "   Approving this approves that command. `mokata unsetup` restores your original "
            "statusLine verbatim."]


def _is_mokata_statusline(block: Dict) -> bool:
    """True if a settings.json statusLine block is one mokata wired (so re-setup is
    idempotent and unsetup only touches our own)."""
    cmd = str(block.get("command", "")) if isinstance(block, dict) else ""
    return "mokata-hook" in cmd and "statusline" in cmd


def plan_setup(
    harness: str,
    root: str = ".",
    scope: str = "project",
    profile: str = "standard",
    with_hooks: bool = True,
    home: Optional[str] = None,
    grant: bool = True,
    ide_bridge: bool = False,
    http_gates: bool = False,
    skills_only: bool = False,
) -> SetupPlan:
    if harness not in HARNESSES:
        raise ValueError(f"unknown harness '{harness}'; choose one of {HARNESSES}")

    tdir = _templates_dir()
    if not tdir.is_dir():
        raise SetupError(
            f"command templates not found at {tdir}. Install mokata from a clone with "
            f"`pip install -e .` (the no-plugin path), or use the Claude Code plugin."
        )
    command_files = sorted(p.name for p in tdir.glob("*.md"))
    if not command_files:
        raise SetupError(f"no command templates (*.md) found in {tdir}.")

    # Capability-aware (Stage 52a): wire only what this harness actually supports; a
    # capability it lacks is NOT wired (the engine degrades clearly when it needs it).
    from .harness import HARNESS_CAPABILITIES, get_harness
    h = get_harness(harness)
    unsupported = [c for c in HARNESS_CAPABILITIES if not h.supports(c)]
    hooks_ok = h.supports("hooks")
    with_hooks = with_hooks and hooks_ok
    mcp_auto = _HARNESS_MCP_AUTO[harness]
    # The MCP tool grant is a Claude Code concept and shares settings.json with the hooks, so
    # it rides on `with_hooks` (—no-hooks = "leave my Claude settings alone" → no grant either)
    # and only where mokata auto-registers the server (claude). Default ON; `--no-grant` opts out.
    grant = grant and harness == "claude" and mcp_auto and with_hooks

    # NOTE (Stage 3): do NOT hard-fail on a missing source ``hooks/`` dir. The hooks RUN via
    # the ``mokata-hook`` console entry point (pip-installed, Stage 53b) — the standalone
    # ``hooks/*.py`` shims + ``launch.sh`` are only the legacy pure-plugin fallback. So an
    # installed wheel wires working hooks from the entry point whether or not the source dir
    # is present; the dir requirement was a spurious pip-blocker and is gone.

    targets = resolve_targets(scope, root, home, harness)
    manifest_path = Path(root).resolve() / MOKATA_DIR / MANIFEST_FILENAME
    needs_init = not manifest_path.exists()

    # Built from `_EXPECTED_HOOK_WIRING` — the SAME declaration `hook_wiring.wiring_drift`
    # checks against, so "what we write" and "what we call stale" can never disagree. The
    # PreToolUse pair (secret-guard security + gate-guard run-state) and the PostToolUse
    # GR.S4 async-observability lane are declared there with their own matchers.
    hook_commands: Dict[str, List[Dict[str, Any]]] = {}
    if with_hooks:
        for event, specs in _EXPECTED_HOOK_WIRING.items():
            entries: List[Dict[str, Any]] = []
            for spec in specs:
                entry = dict(_hook_exec(str(spec["script"])))
                if spec["matcher"]:
                    entry["matcher"] = spec["matcher"]
                entries.append(entry)
            hook_commands[event] = entries

    # Agent Skills — the model-invocable twin of the slash commands. Only where the harness has
    # that surface (claude); degrade-clean (empty list) everywhere else. The curated set renders
    # from the SAME command templates, so it can't drift from the commands. mokata setup is a
    # REPLACE (Stage 5): it ALWAYS (over)writes the current curated skills into the project — the
    # project copy is authoritative — with NO plugin-based suppression. A reinstall therefore always
    # delivers the current, non-stale set. (If the mokata plugin is ALSO installed, Claude Code may
    # list a skill twice — `mokata:<name>` + `<name>` — which is accepted: reliably current beats
    # deduped-but-stale, and plugin detection was never dependable.)
    from .agent_skills import CURATED_SKILLS, find_orphan_skills, installed_skill_names
    # The template-rendered pipeline skills are the set setup GENERATES (skill_names); the
    # hand-authored domain skills (DK.S1+) are COPIED alongside them at apply-time. The keep-set
    # for orphan detection/prune is BOTH (installed_skill_names) so a domain skill is delivered and
    # never pruned as an orphan; template GENERATION stays curated-only (domain skills have no
    # command template to render from).
    skill_names = list(CURATED_SKILLS) if targets.skills_dir is not None else []
    keep_names = list(installed_skill_names()) if targets.skills_dir is not None else []
    # F8a — the COPIED half of the same surface, on the plan for the same reason the rendered
    # half is: a durable write the plan does not name is a durable write the human never saw.
    from .domains import shipped_domain_skills
    domain_skill_names = (list(shipped_domain_skills())
                          if targets.skills_dir is not None else [])

    # Stage 5 — SYNC: after (re)writing the current set, setup PRUNES any mokata-authored skill
    # DROPPED from it, so `.claude/skills/` matches the current set exactly and users stop seeing
    # old/removed skills after an update. Compute the orphans now (read-only) so the human-gated
    # plan can show the removal BEFORE approval — pruning is a durable delete. A user's own
    # (non-marker) skill is never an orphan; a shipped domain skill is in the keep-set, so kept.
    skill_orphans = [p.parent.name for p in
                     find_orphan_skills(targets.skills_dir, keep_names)]

    bridge_note = ""
    if ide_bridge and not (harness == "claude" and scope == "project" and with_hooks):
        bridge_note = ("--ide-bridge is Claude Code, project scope, with hooks only: its URL and "
                       "token are per repo and per machine")
        ide_bridge = False
    gates_note = ""
    if http_gates and not (harness == "claude" and scope == "project" and with_hooks):
        gates_note = ("--http-gates is Claude Code, project scope, with hooks only: its URL and "
                      "token are per repo and per machine")
        http_gates = False

    if skills_only:
        with_hooks = grant = mcp_auto = ide_bridge = http_gates = False
        bridge_note = gates_note = ""
        hook_commands = {}
        needs_init = False
    worktree_rows: List[Any] = []
    if (harness == "claude" and scope == "project" and with_hooks and not skills_only
            and targets.settings_path is not None):
        from .worktree_setup import plan_rows
        worktree_rows = plan_rows(root, targets.settings_path)
    mcp_kept = None
    if mcp_auto and targets.mcp_path is not None:
        mcp_kept = _mcp_kept(root, targets.mcp_path, _planned_mcp_command(harness))
    return SetupPlan(
        mcp_kept=mcp_kept,
        worktree_rows=worktree_rows,
        skills_only=skills_only,
        ide_bridge=ide_bridge,
        ide_bridge_note=bridge_note,
        http_gates=http_gates,
        http_gates_note=gates_note,
        harness=harness,
        scope=scope,
        profile=profile,
        root=root,
        with_hooks=with_hooks,
        targets=targets,
        command_files=command_files,
        needs_init=needs_init,
        hook_commands=hook_commands,
        mcp_auto=mcp_auto,
        grant=grant,
        unsupported=unsupported,
        skill_names=skill_names,
        domain_skill_names=domain_skill_names,
        skill_orphans=skill_orphans,
        home=home,
    )


def _render_http_gates(plan: SetupPlan) -> List[str]:
    """U8 — the plan's disclosure for the fail-closed http gates: what is written, and what it costs
    when the IDE is not running. Said BEFORE the human says yes (P2)."""
    t = plan.targets
    if plan.http_gates_note:
        return ["", f"NOTE — http gates not wired: {plan.http_gates_note}."]
    if t.settings_path is None or not (plan.with_hooks and plan.harness == "claude"
                                       and plan.scope == "project"):
        return []
    local = t.settings_path.parent / LOCAL_SETTINGS
    if not plan.http_gates:
        if http_gates_wired(local):
            return ["", f"Will REMOVE the fail-closed http gate hooks from {local} "
                        "(this setup did not ask for `--http-gates`)."]
        return []
    need = ".".join(str(x) for x in HTTP_GATES_MIN_CLAUDE_CODE)
    lines = ["", "Will wire FAIL-CLOSED http gate hooks (PreToolUse, `onFailure: \"block\"`) posting "
                 "to the local `mokata ide` in:",
             f"  {local}  (machine-local: carries this repo's IDE port + hook token)",
             "  !! While the mokata IDE server is NOT running, Claude Code BLOCKS every "
             f"{http_gate_matcher().replace('|', '/')} call. Keep it running with "
             "`mokata ide --foreground` (the background one exits after 30 idle minutes).",
             f"  (needs Claude Code >= {need}; the `mokata-hook` command gates stay wired; the "
             "verdict is the same gate code)"]
    if local_settings_ignored(plan.root) is False:
        lines.append(f"  !! {local} is NOT git-ignored here — add `.claude/{LOCAL_SETTINGS}` "
                     "to .gitignore so the hook token is never committed.")
    return lines


def render_setup_plan(plan: SetupPlan) -> str:
    t = plan.targets
    lines: List[str] = []
    lines.append(f"mokata setup {plan.harness} — scope '{plan.scope}'"
                 + (" — commands + skills only" if plan.skills_only else ""))
    lines.append("")
    if plan.skills_only:
        lines.append("Refreshing ONLY the vendored commands + Agent Skills from this mokata "
                     "(no init, no MCP, no hooks, no settings.json).")
    elif plan.needs_init:
        lines.append(f"Will initialize mokata (profile '{plan.profile}') in {plan.root}:")
        lines.append(f"  {Path(plan.root).resolve() / MOKATA_DIR}/")
    else:
        lines.append(f"mokata already initialized in {plan.root} "
                     f"(leaving the existing profile/config untouched).")
    lines.append("")
    lines.append(f"Will write {len(plan.command_files)} commands -> {t.commands_dir}:")
    lines.append("  /" + "  /".join(Path(f).stem for f in plan.command_files))
    lines.append(f"  (native surface: {_HARNESS_NATIVE_NOTE[plan.harness]})")
    lines.append("")
    all_skills = list(plan.skill_names) + list(plan.domain_skill_names)
    if all_skills and t.skills_dir is not None:
        # F8a — BOTH halves, counted from the plan the apply installs. The rendered pipeline
        # skills and the copied domain skills land in the same directory and are the same durable
        # write to the human reading this; naming only the first understated it by the second.
        lines.append(f"Will write {len(all_skills)} Agent Skills -> {t.skills_dir}"
                     f"/<name>/SKILL.md:")
        lines.append("  " + "  ".join(all_skills))
        lines.append("  (model-invocable twin of the commands; Claude may auto-engage these. "
                     "Each brings its SKILL.md and any references/ detail files.)")
        lines.append("")
    if plan.skill_orphans and t.skills_dir is not None:
        # A durable delete → it MUST be visible before approval (P2). Only mokata-authored
        # (marker-bearing) skills no longer in the curated set; user skills are never touched.
        lines.append(f"Removing {len(plan.skill_orphans)} stale mokata skill(s) no longer "
                     f"curated -> {t.skills_dir}/<name>/ (your own skills are left untouched):")
        lines.append("  " + "  ".join(plan.skill_orphans))
        lines.append("")
    if plan.skills_only:
        return "\n".join(lines).rstrip()
    if plan.mcp_auto and plan.mcp_kept is not None:
        # 0.0.30 D r3 (M6) — the user's own entry is kept; the plan says so before the yes
        lines.append(f"Keeping your existing MCP server entry '{MCP_SERVER_NAME}' "
                     f"({json.dumps(plan.mcp_kept, sort_keys=True)}); mokata's would be "
                     f"{json.dumps(_planned_mcp_entry(plan.harness), sort_keys=True)}, in:")
        lines.append(f"  {t.mcp_path}")
        if not _is_mokata_mcp_entry(plan.mcp_kept):
            lines.append(f"  (it does not run {MCP_COMMAND}, so mokata's MCP tools will not "
                         f"connect until you rename or remove it)")
    elif plan.mcp_auto:
        lines.append(f"Will register the MCP server '{MCP_SERVER_NAME}' (command: "
                     f"{MCP_COMMAND}) in:")
        lines.append(f"  {t.mcp_path}")
    else:
        lines.append(f"MCP: register the '{MCP_SERVER_NAME}' server (command: {MCP_COMMAND}) "
                     f"with {plan.harness} yourself — automated MCP wiring is claude-only.")
    if plan.with_hooks:
        lines.append("")
        lines.append("Will wire hooks (SessionStart briefing + secret-guard + run-state "
                     "gate-guard) in:")
        lines.append(f"  {t.settings_path}")
    if plan.grant and t.settings_path is not None:
        lines.append("")
        lines.append("Will grant Claude Code permission for mokata's tools + enable the "
                     "mokata MCP server (so Claude Code doesn't gate each mcp__mokata__* "
                     "call) in:")
        lines.append(f"  {t.settings_path}")
        lines.append(f"  (enabledMcpjsonServers += {MCP_SERVER_NAME}; "
                     f"permissions.allow += {MCP_TOOL_PERMISSION}; opt out with --no-grant)")
        lines.append("  (permissions.deny += the human acts — approve, gate override, test-run, "
                     "trusted config keys, the passphrase — so Claude Code refuses them from the "
                     "agent before mokata's own passphrase prompt; 0.0.30 TR-1)")
    if (plan.with_hooks and plan.harness == "claude" and t.settings_path is not None
            and _statusline_setting_on(plan.root)):
        lines.append("")
        lines.append("Will wire the pipeline-stage badge as a statusLine (default-on; "
                     "opt out with `mokata config set settings.ux.statusline false`):")
        lines.append(f"  {t.settings_path}")
        lines.append("  (any existing statusLine is composed/wrapped, not overwritten.)")
        # P2 — the composition is the one thing here that later reaches a shell, so the human
        # sees the exact command before they say yes, not after.
        lines.extend(render_wrap_disclosure(statusline_wrap_disclosure(
            plan.harness, plan.root, plan.scope, plan.home, plan.with_hooks)))
    if plan.ide_bridge and t.settings_path is not None:
        local = t.settings_path.parent / LOCAL_SETTINGS
        lines.append("")
        shape = ("command hooks that check for a live IDE before connecting" if os.name == "nt"
                 else "http hooks")
        lines.append(f"Will wire the IDE live bridge — observe-only Claude Code {shape} "
                     "(PostToolUse edits, Stop, SessionEnd) posting to the local `mokata ide` in:")
        lines.append(f"  {local}  (machine-local: carries this repo's IDE port + hook token)")
        lines.append("  (never blocks: with the IDE closed each post fails fast and non-blocking; "
                     "gate hooks stay command hooks)")
        if local_settings_ignored(plan.root) is False:
            lines.append(f"  !! {local} is NOT git-ignored here — add `.claude/{LOCAL_SETTINGS}` "
                         "to .gitignore so the hook token is never committed.")
    elif plan.ide_bridge_note:
        lines.append("")
        lines.append(f"NOTE — IDE live bridge not wired: {plan.ide_bridge_note}.")
    lines.extend(_render_http_gates(plan))
    if plan.worktree_rows:
        from .worktree_setup import render_rows
        lines.extend(render_rows(plan.worktree_rows))
    if plan.unsupported:
        # Degrade CLEARLY — never pretend a capability exists or silently skip it.
        lines.append("")
        lines.append(f"NOTE — '{plan.harness}' lacks: {', '.join(plan.unsupported)}. "
                     f"Those are NOT wired (e.g. no PreToolUse secret-guard / no native "
                     f"subagent fan-out); the engine degrades clearly when it needs them.")
    lines.append("")
    lines.append("Existing JSON files are merged, not overwritten. Reverse anytime with "
                 f"`mokata unsetup {plan.harness} --scope {plan.scope}`.")
    return "\n".join(lines)


# --------------------------------------------------------------------------------------
# JSON merge helpers (preserve unrelated keys)
# --------------------------------------------------------------------------------------

def _load_json(path: Path) -> Dict:
    """Read a JSON-object config for merging. FAIL-CLOSED (P2): a file that doesn't exist is
    fresh (`{}` — we'll create it), but a file that EXISTS and can't be understood is NEVER
    silently treated as empty — that would let `_write_json` overwrite it and destroy the
    user's other servers/keys. So an existing-but-unparseable / unreadable / non-object file
    RAISES `SetupError` naming the file and the fix. Merge-safety only holds for files that
    parse; anything else we refuse to touch."""
    if not path.exists():
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise SetupError(
            f"{path} exists but isn't valid UTF-8 JSON ({exc}) — mokata won't overwrite a config it "
            f"can't parse (it would destroy your other entries). Fix or remove the file, then "
            f"re-run."
        ) from exc
    except OSError as exc:
        raise SetupError(
            f"{path} exists but can't be read ({exc}) — mokata won't overwrite a config it "
            f"can't read. Fix the permissions or remove the file, then re-run."
        ) from exc
    if not isinstance(data, dict):
        raise SetupError(
            f"{path} exists but isn't a JSON object (found {type(data).__name__}) — mokata "
            f"merges into an object and won't overwrite this. Fix or remove the file, then "
            f"re-run."
        )
    return data


@dataclass(frozen=True)
class _JsonStyle:
    """How a JSON file the user owns is laid out, so a merge writes it back the same way."""
    indent: Any = 2
    separators: Any = None
    ensure_ascii: bool = True
    tail: str = "\n"

    def render(self, data: Any) -> str:
        return json.dumps(data, indent=self.indent, separators=self.separators,
                          ensure_ascii=self.ensure_ascii) + self.tail


_DEFAULT_JSON_STYLE = _JsonStyle()


def _json_style(raw: bytes) -> _JsonStyle:
    """0.0.29 C1 verify L3 — the style that reproduces `raw` exactly (line endings aside, which
    `_write_json` keeps separately), or the default 2-space + final newline when none does (an
    absent, empty, unparseable or hand-spaced file). DETECTED, never guessed: a candidate counts
    only if dumping the parsed data with it gives back the user's own bytes."""
    try:
        text = raw.decode("utf-8").replace("\r\n", "\n")
        data = json.loads(text)
    except (UnicodeDecodeError, ValueError):
        return _DEFAULT_JSON_STYLE
    # The candidates are read off the text (a big `~/.claude.json` must not pay dozens of dumps):
    # the second line's leading whitespace is the indent, and the final newline is there or not.
    body = text[:-1] if text.endswith("\n") else text
    tail = text[len(body):]
    if "\n" in body:
        lead = body.split("\n", 2)[1]
        ws = lead[:len(lead) - len(lead.lstrip())]
        indents: List[Any] = ["\t"] if ws and set(ws) == {"\t"} else [len(ws)]
        seps_list: List[Any] = [None]
    else:
        indents, seps_list = [None], [None, (",", ":")]
    for indent in indents:
        for seps in seps_list:
            for ascii_ in (True, False):
                style = _JsonStyle(indent, seps, ascii_, tail)
                if style.render(data) == text:
                    return style
    return _DEFAULT_JSON_STYLE


def _write_json(path: Path, data: Dict) -> None:
    # HP.S4 (0.0.22 D5) — these config writes (`.mcp.json`, `settings.json`, `~/.claude.json`) used
    # to bypass the WriteGate entirely. They now pass its DESTINATION layers — SELF-PROTECT and
    # containment, with the named user-harness-config allowance — before anything is written. The
    # flow's own consent (the preview + y/N, or `--yes`) is the human gate, and `_record_setup_ledger`
    # its record. ⚠ NOT the secret scan: the merged file is the USER's whole config (their other MCP
    # servers' tokens included), so scanning it would refuse mokata's own setup on their secrets;
    # mokata's fragment is its command path and args, which carry none.
    _gate_config_destination(path)
    # ATOMIC write (P2): render to a temp file in the SAME directory, then `os.replace` it onto
    # the target — a crash mid-write leaves the old config intact rather than a truncated/
    # half-written one. Same-dir temp keeps the rename atomic (no cross-filesystem move).
    # 0.0.28 C1 (refute H1): `settings.local.json` carries the bridge/gate hook TOKEN (`--ide-bridge`,
    # `--http-gates`), so it is written through the private door — born readable by this user only,
    # on every OS; `os.replace` carries that onto the file. Every other config keeps today's temp.
    from .atomicfile import _exclusive_temp
    # 0.0.29 C1: the file's OWN line ending, never the platform's translation (Windows turned a
    # Claude Code LF settings.json into CRLF, so unwire could not hand back the bytes it found).
    # 0.0.29 C1 verify L3: and its own LAYOUT (indent, separators, escaping, final newline), so
    # unwire hands back the user's bytes, not mokata's reformat of them.
    try:
        raw = path.read_bytes()
    except OSError:
        raw = b""
    eol = "\r\n" if b"\r\n" in raw else "\n"
    style = _json_style(raw)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = _exclusive_temp(str(path.parent), f".{path.name}.", ".tmp",
                              private=path.name == LOCAL_SETTINGS)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline=eol) as fh:
            fh.write(style.render(data))
        os.replace(tmp, path)
    except BaseException:
        # D5 — `BaseException` is CORRECT here and is deliberately NOT narrowed. This handler does
        # not swallow anything: it cleans up the temp file and RE-RAISES. A KeyboardInterrupt or a
        # SystemExit landing mid-write must also delete the stray temp file, and those are exactly
        # the two that `except Exception` would miss. Nothing is hidden; nothing degrades.
        # Never leave a stray temp file behind if the write/rename fails.
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class ConfigWriteRefused(SetupError):
    """A setup config write refused by the WriteGate's destination layers (HP.S4)."""


def _gate_config_destination(path: Path) -> None:
    """Refuse a config write whose DESTINATION the WriteGate would refuse — raised, never skipped,
    so a setup never half-applies silently."""
    from .gate_hook import find_mokata_root
    from .govern.gate import WriteGate, WriteRequest
    # A project-scope file is judged against the mokata repo it sits in (setup may run from another
    # cwd with `--path`); a user-scope one has no repo and meets the gate's own derivation, where
    # only the named user-harness-config allowance lets it out.
    root = find_mokata_root(str(path.parent))
    # actor "setup", not "cli": mokata COMPUTED these destinations (nobody typed them), so they are
    # contained — `govern.gate._human_named` exempts only a destination a person chose.
    outcome = WriteGate().submit(WriteRequest(kind="config", target=str(path), actor="setup",
                                              tool="setup"),
                                 commit=lambda: None, assume_yes=True, workspace_root=root)
    if not outcome.committed:
        raise ConfigWriteRefused(outcome.reason)


def _write_or_remove_json(path: Path, data: Dict) -> None:
    """Persist a merged config, or DELETE the file when nothing's left. If stripping mokata's
    entries emptied `data` (`not data`), the file is removed for a byte-clean reversal rather
    than left as an empty `{}` husk. This is safe by construction: any surviving non-mokata key
    keeps `data` non-empty, so the file is written, never deleted — user content is preserved."""
    if data:
        _write_json(path, data)
    else:
        path.unlink(missing_ok=True)


#: Windows script shims — what pyenv-win (and npm-style installers) put on PATH. A `.bat`/`.cmd`
#: always runs through `cmd.exe`, so wiring one into settings.json makes EVERY statusLine refresh,
#: hook and MCP start open a visible cmd window (0.0.25 `WIN-SHIM-WIRED`, reported 2026-10-19).
_WINDOWS_SHIM_EXTS = (".bat", ".cmd")


def is_windows_shim(path: str) -> bool:
    return str(path).lower().endswith(_WINDOWS_SHIM_EXTS)


def resolved_console_script(name: str) -> str:
    """Resolve a mokata console entry point (`mokata-mcp`, `mokata-hook`) to an ABSOLUTE path
    so it survives the GUI-launched minimal PATH — the classic silent killer: a GUI-launched
    macOS app inherits a PATH WITHOUT the console-script dir, so a bare name never resolves and
    the server/hook silently never runs (the same failure class as the old `python3: command
    not found`). Resolution order, SHARED so `mokata-mcp` and `mokata-hook` resolve identically,
    and ordered so what setup wires is the install that RAN setup (0.0.29
    INIT-WIRES-FIRST-PATH-INSTALL: `which` used to go first, so a second `mokata-*` earlier on
    PATH won over the venv executing this very command):
    (1) a console-script sibling of the running interpreter (`<sys.executable dir>/<name>[.exe]`;
    the interpreter is NOT `resolve()`d: a venv's python is a symlink into the base install, and
    resolving it would leave the venv); (2) the interpreter's scripts dir (`sysconfig`; e.g.
    `<prefix>\\Scripts` for a non-venv Windows Python such as pyenv-win's); (3) `shutil.which` on
    the current PATH; (4) the bare name as a last resort (e.g. `-e` source runs). The PLUGIN route
    can't call this at all (its manifests are static), so it runs the SAME ladder at hook time
    via `hooks/mokata-hook-launch`, and `mokata doctor` reports any wired command that won't
    resolve (`govern.doctor.hook_resolution_findings`) — HOOK-RESOLVE.

    0.0.25 `WIN-SHIM-WIRED`: on Windows a step-(3) hit that is a `.bat`/`.cmd` SHIM (pyenv-win's
    `shims\\mokata-hook.bat`) is taken only after (1) and (2) found nothing real. It resolves,
    but every launch goes through `cmd.exe` and flashes a window, so it is still the answer of
    last resort: a hook that flashes beats a hook that never runs."""
    dirs = [Path(sys.executable).parent]
    scripts = sysconfig.get_path("scripts")
    if scripts and Path(scripts) not in dirs:
        dirs.append(Path(scripts))
    for bindir in dirs:
        for candidate in (bindir / name, bindir / f"{name}.exe"):
            if candidate.is_file():
                return str(candidate)
    found = shutil.which(name)
    if found:
        return found
    # 0.0.30 D (FR-1, the refute's §0) — NEVER a bare name. A bare `mokata-hook` written into
    # settings.json fails every hook event with command-not-found on the machine that matters (a
    # plugin-only one, a GUI-launched PATH), and nothing says so. Refuse instead, with the one fix.
    from . import fixes
    raise SetupError(
        f"`{name}` does not resolve to a file on this machine, so wiring it would write a command "
        f"that cannot run. Fix: {fixes.render(fixes.fix_for('console-script', 'unresolved'))}")


def resolved_mcp_command() -> str:
    """The `mokata-mcp` command an installed registration should launch — resolved to an
    ABSOLUTE path so auto-start survives the GUI-launched PATH (the classic silent killer),
    via the shared `resolved_console_script` (identical rule to how the hooks resolve
    `mokata-hook`)."""
    return resolved_console_script(MCP_COMMAND)


def _merge_mcp(path: Path, command: str = MCP_COMMAND) -> None:
    # Single source of MCP-merge truth: NEVER clobber other servers or unrelated keys.
    # `command` is a parameter so `mcp install` can opt into the resolved absolute path
    # (see `resolved_mcp_command`) while the default keeps `setup`'s existing behaviour —
    # one merge implementation, no fork that can drift.
    data = _load_json(path)
    servers = data.get("mcpServers")
    if not isinstance(servers, dict):
        servers = {}
    servers[MCP_SERVER_NAME] = {"command": command, "args": []}
    data["mcpServers"] = servers
    _write_json(path, data)


def mcp_install(scope: str, root: str = ".", home: Optional[str] = None,
                grant: bool = True) -> Path:
    """Write/repair the Claude Code registration for the bundled mokata MCP server,
    resolving `mokata-mcp` to an absolute path. Reuses the shared `_merge_mcp` (merge-safe,
    idempotent). Returns the registration file path. Same scopes as the `setup` path:
    project → `<root>/.mcp.json`, user → `<home>/.claude.json`.

    With `grant` (default), it ALSO grants Claude Code permission for mokata's MCP tools +
    enables the server in `.claude/settings.json` (the "stuck-loop" fix — see `_merge_grant`),
    so a repair install fixes BOTH the registration and the permission gate. `--no-grant`
    (grant=False) leaves settings.json untouched (for teams that manage permissions)."""
    targets = resolve_targets(scope, root, home, "claude")
    if targets.mcp_path is None:                       # pragma: no cover - claude always auto
        raise SetupError("the claude harness has no auto-wired MCP config path.")
    _merge_mcp(targets.mcp_path, resolved_mcp_command())
    touched = [str(targets.mcp_path)]
    added: List[List[Any]] = []
    if grant and targets.settings_path is not None:
        added = [[str(targets.settings_path), p, v] for p, v in _merge_grant(targets.settings_path)]
        touched.append(str(targets.settings_path))
    # KB.S1 — the repair-install writes .mcp.json / settings.json through `_write_json` too; record
    # it on the repo ledger like the setup flow (P7). 0.0.30 D (FR-5): with what it inserted, so
    # unsetup removes exactly that.
    _record_setup_ledger(root, "mcp_install", touched, scope=scope,
                         **({"added": added} if added else {}))
    return targets.mcp_path


def _is_mokata_hook(entry: Dict) -> bool:
    """True if a hook block is one mokata wired. Matches the Stage-53b `mokata-hook`
    console command AND the legacy hooks-dir path (so unsetup still cleans entries written
    by an older mokata)."""
    hooks_marker = str(_hooks_dir())
    for h in entry.get("hooks", []):
        if not isinstance(h, dict):
            continue
        cmd = str(h.get("command", ""))
        if "mokata-hook" in cmd or hooks_marker in cmd:
            return True
    return False


def _merge_hooks(path: Path, hook_commands: Dict[str, List[Dict[str, str]]]
                 ) -> List[Tuple[str, Any]]:
    """Wire mokata's hook entries into settings.json — MERGE-SAFE and idempotent.

    Per event: drop EVERY prior mokata-wired entry (`_is_mokata_hook`), then append the current
    set fresh. So re-setup / update REFRESHES the wiring (the skills-sync pattern — an old command
    path or a dropped hook can never linger), a hook we ADD lands on the next `setup`, and the
    user's own entries on the same event are never touched. Each entry carries its OWN matcher, so
    the two PreToolUse hooks (secret-guard, gate-guard) can match different tool sets.

    0.0.30 D (FR-5) — returns `(json_path, block)` for each block INSERTED (equal to no block that
    was on the event before), so setup can record what it added and unsetup removes only that."""
    data = _load_json(path)
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}
    inserted: List[Tuple[str, Any]] = []

    for event, entries_to_wire in hook_commands.items():
        entries = hooks.get(event)
        if not isinstance(entries, list):
            entries = []
        before = list(entries)
        # Idempotent: drop any prior mokata-wired entry for this event, then add fresh.
        entries = [e for e in entries if not (isinstance(e, dict) and _is_mokata_hook(e))]
        for spec in entries_to_wire:
            hook: Dict = {"type": "command", "command": spec["command"]}
            # HOOK-SHELL-AGNOSTIC — `args` is what makes the hook EXEC form (spawned directly,
            # no shell, no quoting rule, no executable-extension search). It must reach disk or
            # the wiring silently degrades to the shell form that cannot run under PowerShell.
            args = spec.get("args")
            if args is not None:
                hook["args"] = list(args)
            # 0.0.30 C (ST-9) — every hook an explicit timeout; the secret guard fails CLOSED on it.
            for key in ("timeout", "onFailure"):
                if spec.get(key) is not None:
                    hook[key] = spec[key]
            block: Dict = {"hooks": [hook]}
            matcher = spec.get("matcher")
            if matcher:
                block["matcher"] = matcher
            entries.append(block)
            if block not in before:
                inserted.append((f"hooks.{event}", block))
        hooks[event] = entries

    data["hooks"] = hooks
    _write_json(path, data)
    return inserted


def _merge_statusline(path: Path) -> None:
    """Wire mokata's statusLine badge into settings.json — MERGE-SAFE (Stage 54b).

    No existing statusLine -> set ours. A user's own statusLine -> COMPOSE over it (run
    theirs, then mokata's) and stash the original under ``_mokataWrapped`` so unsetup can
    restore it verbatim. Already ours -> refresh, preserving any wrapped original
    (idempotent; never double-wraps)."""
    data = _load_json(path)
    existing = data.get("statusLine")

    wrapped = None
    if isinstance(existing, dict) and _is_mokata_statusline(existing):
        # already mokata's — keep any original we previously composed over
        prev = existing.get(_WRAPPED_KEY)
        wrapped = prev if isinstance(prev, dict) else None
    elif isinstance(existing, dict) and existing.get("command"):
        # a user's own statusLine — compose over it, preserving the original
        wrapped = existing

    # F10 — the wrap value is stamped with the file it came from, and that file is `path`:
    # the SAME one this function is about to write. `_statusline_command` refuses anything
    # else, so "mokata never carries a statusLine command between files" is enforced here
    # rather than asserted next to the `shell=True` three modules away.
    origin = _read_wrap_origin(path, data)
    block: Dict = {"type": "command", "command": _statusline_command(path, origin)}
    if isinstance(wrapped, dict):
        block[_WRAPPED_KEY] = wrapped
    data["statusLine"] = block
    _write_json(path, data)


def _merge_grant(path: Path) -> List[Tuple[str, Any]]:
    """Grant Claude Code permission for mokata's MCP tools + enable the mokata project server
    — MERGE-SAFE (never clobber; dedup arrays). This is the fix for the "MCP tools get stuck"
    hang: without these two keys Claude Code GATES every ``mcp__mokata__*`` call (approval
    loop). Two keys in ``settings.json``:

      * ``enabledMcpjsonServers`` += ``"mokata"`` — surgically trust mokata's project server
        (NOT ``enableAllProjectMcpServers``, which would trust every project's server);
      * ``permissions.allow`` += ``"mcp__mokata__*"`` — unioned into any existing allow list;
      * ``permissions.deny``  += ``human_acts.deny_rules()`` — 0.0.30 TR-1: the human acts (approve,
        gate override, test-run, trusted config keys, the passphrase) refused from the agent before
        they reach mokata's passphrase prompt. Early refusal only; the passphrase is the property.

    Idempotent (re-running converges). 0.0.30 D (FR-5): returns `(json_path, value)` for each entry
    it INSERTED (absent before) — setup records exactly those, and `_strip_grant` removes only
    recorded ones, so a user's identical entry that was there first is never taken."""
    data = _load_json(path)
    inserted: List[Tuple[str, Any]] = []

    enabled = data.get("enabledMcpjsonServers")
    if not isinstance(enabled, list):
        enabled = []
    if MCP_SERVER_NAME not in enabled:
        enabled.append(MCP_SERVER_NAME)
        inserted.append(("enabledMcpjsonServers", MCP_SERVER_NAME))
    data["enabledMcpjsonServers"] = enabled

    perms = data.get("permissions")
    if not isinstance(perms, dict):
        perms = {}
    allow = perms.get("allow")
    if not isinstance(allow, list):
        allow = []
    if MCP_TOOL_PERMISSION not in allow:
        allow.append(MCP_TOOL_PERMISSION)
        inserted.append(("permissions.allow", MCP_TOOL_PERMISSION))
    perms["allow"] = allow
    # 0.0.30 TR-1: the human acts, denied (generated from `human_acts.ACTS`, never typed here).
    deny = perms.get("deny")
    if not isinstance(deny, list):
        deny = []
    for rule in human_acts.deny_rules():
        if rule not in deny:
            deny.append(rule)
            inserted.append(("permissions.deny", rule))
    perms["deny"] = deny
    data["permissions"] = perms

    _write_json(path, data)
    return inserted


#: The JSON list paths the grant row writes values into.
_GRANT_PATHS = ("enabledMcpjsonServers", "permissions.allow", "permissions.deny")


def _grant_candidates(data: Dict) -> List[Tuple[str, Any]]:
    """The grant values present in `data` that mokata COULD have written — used only to LIST them
    when there is no record (`left behind — could not tell yours from mokata's`), never to remove."""
    out: List[Tuple[str, Any]] = []
    enabled = data.get("enabledMcpjsonServers")
    if isinstance(enabled, list) and MCP_SERVER_NAME in enabled:
        out.append(("enabledMcpjsonServers", MCP_SERVER_NAME))
    perms = data.get("permissions")
    if isinstance(perms, dict):
        allow = perms.get("allow")
        if isinstance(allow, list) and MCP_TOOL_PERMISSION in allow:
            out.append(("permissions.allow", MCP_TOOL_PERMISSION))
        deny = perms.get("deny")
        if isinstance(deny, list):
            out += [("permissions.deny", r) for r in human_acts.deny_rules() if r in deny]
    return out


def _hook_candidates(data: Dict) -> List[Tuple[str, Any]]:
    """The hook blocks present in `data` that mokata's mark identifies — LISTED, never removed,
    when there is no record of setup inserting them."""
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return []
    return [(f"hooks.{event}", e) for event, entries in hooks.items() if isinstance(entries, list)
            for e in entries if isinstance(e, dict) and _is_mokata_hook(e)]


def _strip_values(data: Dict, recorded: List[Tuple[str, Any]]) -> bool:
    """Remove each recorded `(json_path, value)` that is STILL PRESENT AND EQUAL — one occurrence
    each — from the list at `json_path`. A list emptied by the removal is dropped, and so is a
    parent object emptied by that (a byte-clean reversal). In place; True when anything changed."""
    changed = False
    for json_path, value in recorded:
        keys = json_path.split(".")
        chain: List[Dict] = [data]
        for k in keys[:-1]:
            nxt = chain[-1].get(k)
            if not isinstance(nxt, dict):
                break
            chain.append(nxt)
        else:
            lst = chain[-1].get(keys[-1])
            if not isinstance(lst, list) or value not in lst:
                continue
            lst.remove(value)
            changed = True
            if lst:
                continue
            chain[-1].pop(keys[-1], None)
            for parent, k in zip(reversed(chain[:-1]), reversed(keys[:-1])):
                if parent.get(k):
                    break
                parent.pop(k, None)
    return changed


def _strip_grant(data: Dict, recorded: List[Tuple[str, Any]]) -> bool:
    """Remove the grant entries setup RECORDED inserting (`_merge_grant`'s return, kept in the setup
    ledger) and only those — never an entry because it matches: a user's own identical
    `mcp__mokata__*` or deny rule that was there first was never recorded, so it stays. Empties
    are dropped for a byte-clean reversal. Returns True if anything changed. In-place on `data`."""
    return _strip_values(data, [(p, v) for p, v in recorded if p in _GRANT_PATHS])


def _strip_hooks(data: Dict, recorded: List[Tuple[str, Any]]) -> bool:
    """Remove the hook blocks setup RECORDED inserting, still present and equal."""
    return _strip_values(data, [(p, v) for p, v in recorded if p.startswith("hooks.")])


def _strip_keys(data: Dict, recorded: List[Tuple[str, Any]]) -> bool:
    """r2 M1 — the KEYED twin of `_strip_values`: remove the key at each recorded dotted
    `json_path` whose value is STILL EQUAL to what setup recorded (`worktree.baseRef`,
    `mcpServers.mokata`), then drop the parent objects that emptied. In place; True when changed."""
    changed = False
    for json_path, value in recorded:
        keys = json_path.split(".")
        chain: List[Dict] = [data]
        for k in keys[:-1]:
            nxt = chain[-1].get(k)
            if not isinstance(nxt, dict):
                break
            chain.append(nxt)
        else:
            if keys[-1] not in chain[-1] or chain[-1][keys[-1]] != value:
                continue
            del chain[-1][keys[-1]]
            changed = True
            for parent, k in zip(reversed(chain[:-1]), reversed(keys[:-1])):
                if parent.get(k):
                    break
                parent.pop(k, None)
    return changed


def _statusline_setting_on(root: str) -> bool:
    """settings.ux.statusline from the committed manifest (default-on / opt-out). Read the
    file directly so apply_setup needn't construct a full Surface."""
    try:
        data = _load_json(Path(root).resolve() / MOKATA_DIR / MANIFEST_FILENAME)
        ux = data.get("settings", {}).get("ux", {})
        return bool(ux.get("statusline", True)) if isinstance(ux, dict) else True
    except (SetupError, OSError, AttributeError):
        # D5 — the real raisers: `_load_json` converts an unparseable/unreadable/non-object
        # manifest into `SetupError`; `Path(root).resolve()` can still raise `OSError`; and a
        # manifest whose `settings` is null/a list makes the chained `.get` raise `AttributeError`
        # (so AttributeError is added to the named set — narrowing without it would turn today's
        # swallow into a CRASH). Default-ON is the documented opt-out default, so True is unchanged.
        return True


# --------------------------------------------------------------------------------------
# Command-file materialization (per-harness native format — Stage 63)
# --------------------------------------------------------------------------------------

#: 0.0.29 C1 — the built-in collision set, the command mark and the frontmatter reader live in
#: `plugin_runtime` (stdlib-only, so `slash_command` imports nothing heavy from a hook); the
#: writers here import them back.
from .plugin_runtime import (CLAUDE_CODE_BUILTIN_COMMANDS, MOKATA_COMMAND_MARK,  # noqa: E402
                             _frontmatter_description)


def _command_names() -> List[str]:
    """The command stems this mokata installs (one per template)."""
    tdir = _templates_dir()
    return sorted(p.stem for p in tdir.glob("*.md")) if tdir.is_dir() else []


def _localized(harness: str, text: str) -> str:
    """The CLI route's command/skill text names each command the way THIS install writes it
    (`/spec`, `/mokata-review`), not the plugin's `/mokata:spec` the user does not have. Decided
    from the set being installed, not the disk, so the expectation `vendored_files` computes is
    the same bytes `apply_setup` writes (a re-run reads as no drift). Claude Code only."""
    if harness != "claude":
        return text
    from .plugin_runtime import localize_commands
    return localize_commands(text, installed=_command_names())


def _command_target_name(harness: str, name: str) -> str:
    """The native filename a `<name>.md` template materializes to for this harness, so setup
    and unsetup agree on exactly which file to write/remove (no residue)."""
    fmt = _HARNESS_COMMAND_FORMAT[harness]
    stem = name[:-3] if name.endswith(".md") else name
    if harness == "claude" and stem in CLAUDE_CODE_BUILTIN_COMMANDS:
        stem = f"mokata-{stem}"
        name = f"{stem}.md"
    if fmt == "prompt.md":
        return f"{stem}.prompt.md"
    if fmt == "toml":
        return f"{stem}.toml"
    return name                          # "md" / "reference" keep the .md filename


def stale_command_files(harness: str, commands_dir: Path, command_files: List[str]) -> List[Path]:
    """Files in `commands_dir` that are mokata's (description starts `mokata ·`) but are NOT among
    the names this mokata writes. Claude Code's markdown commands only; a file whose frontmatter
    cannot be read is left alone. A user's own command is never touched — it carries no mark."""
    if harness != "claude" or not commands_dir.is_dir():
        return []
    current = {_command_target_name(harness, n) for n in command_files}
    return [p for p in sorted(commands_dir.glob("*.md"))
            if p.name not in current and _command_marked(p)]


def _command_marked(p: Path) -> bool:
    """Does this command file carry mokata's mark? The ONE predicate setup's stale prune and
    unsetup's strip share: a markdown command's frontmatter `description:` (codex/copilot/aider
    carry the same text) or a Gemini TOML's `description = "…"` starts with `mokata ·`. Read from
    the description only; a file that cannot be read is not ours."""
    try:
        head = p.read_text(encoding="utf-8", errors="replace")[:2000]
    except OSError:
        return False
    head = head.lstrip("﻿").replace("\r\n", "\n")
    if p.suffix == ".toml":
        return head.split("\n", 1)[0].strip().startswith(f'description = "{MOKATA_COMMAND_MARK}')
    return _frontmatter_description(head).startswith(MOKATA_COMMAND_MARK)


def _marked_commands(commands_dir: Path) -> List[Path]:
    """Every mokata-marked command file in `commands_dir` — by MARK, never by name: a command an
    older release wrote goes, a user's own unmarked file at any name stays. Symlinks are not
    followed (a link is the user's)."""
    if not commands_dir.is_dir() or commands_dir.is_symlink():
        return []
    return [p for p in sorted(commands_dir.iterdir())
            if p.suffix in (".md", ".toml") and not p.is_symlink() and p.is_file()
            and _command_marked(p)]


def _to_gemini_toml(md: str) -> str:
    """A Gemini CLI custom-command TOML from a markdown template: a `description` + the full
    prompt as a multi-line LITERAL string. Deterministic; never escapes wrongly (templates
    carry no triple single-quote)."""
    desc = _frontmatter_description(md).replace("\\", "\\\\").replace('"', '\\"')
    body = md.replace("'''", "’’’") if "'''" in md else md
    return f"description = \"{desc}\"\nprompt = '''\n{body}'''\n"


def _write_command_file(harness: str, src: Path, commands_dir: Path, name: str) -> str:
    """Materialize one command template into the harness's NATIVE command surface (md copy,
    `*.prompt.md`, a Gemini `*.toml`, or a reference copy). Returns the written path. The
    claude/codex path stays a byte-identical `copyfile` (no regression)."""
    from .skills import expand_grounding
    fmt = _HARNESS_COMMAND_FORMAT[harness]
    dst = commands_dir / _command_target_name(harness, name)
    # SK.S2 single-source: expand the grounding MARKER the template carries into the one canonical
    # block at write time, so the materialized command never ships a marker and every command
    # surface derives from `skills.GROUNDING_DISCIPLINE` (no per-template copy to drift).
    content = _localized(harness, expand_grounding(src.read_text(encoding="utf-8")))
    if fmt == "toml":
        dst.write_text(_to_gemini_toml(content), encoding="utf-8")
    else:                                # md / prompt.md / reference all carry the md content
        dst.write_text(content, encoding="utf-8")
    return str(dst)


# --------------------------------------------------------------------------------------
# Audit-ledger record (KB.S1)
# --------------------------------------------------------------------------------------

def _record_setup_ledger(root: str, action: str, files, *, actor: str = "cli",
                         removed=None, **extra) -> None:
    """Record a setup/unsetup durable write on the REPO's audit ledger (KB.S1 / P7: every durable
    write leaves a record). These flows keep their existing bespoke human-at-TTY consent; this adds
    only the record — the raw committers (`_write_json`, `_write_command_file`, `write_skill_files`,
    `prune_orphan_skills`) are recorded here, at the flow that drives them, on the repo ledger.

    Names the touched PATHS only — never their contents (mokata's own scaffolding: command
    templates, SKILL.md, .claude/settings.json, .mcp.json — not user content, so not content
    review). Best-effort: a ledger IO failure never breaks the wiring."""
    try:
        from .govern.ledger import AuditLedger
        mokata_dir = os.path.join(root, MOKATA_DIR)
        rec: Dict = {"action": action,
                     "files": sorted(str(f) for f in files), "actor": actor}
        if removed:
            rec["removed"] = sorted(str(f) for f in removed)
        rec.update(extra)
        AuditLedger.from_mokata_dir(mokata_dir).record("setup", **rec)
    except OSError:
        # Non-fatal (the `user_prefs` philosophy): the wiring is already on disk; a ledger that
        # can't be written on a broken FS never blocks setup/unsetup.
        pass


# --------------------------------------------------------------------------------------
# Apply
# --------------------------------------------------------------------------------------

@dataclass
class _Applied:
    """What one `apply_setup` did, filled by the WIRING rows' `write`s: the paths touched, the
    skills pruned, and every JSON value it INSERTED (`[file, json_path, value]`) — the record
    unsetup removes by (0.0.30 D, FR-5)."""
    emit: Callable[[str], None]
    touched: List[str] = field(default_factory=list)
    pruned: List[str] = field(default_factory=list)
    added: List[List[Any]] = field(default_factory=list)

    def touch(self, path: Any) -> None:
        if str(path) not in self.touched:
            self.touched.append(str(path))


def _write_commands(plan: SetupPlan, a: _Applied) -> None:
    # slash/prompt/workflow commands — materialized in the harness's NATIVE format.
    t = plan.targets
    t.commands_dir.mkdir(parents=True, exist_ok=True)
    for name in plan.command_files:
        a.touch(_write_command_file(plan.harness, _templates_dir() / name, t.commands_dir, name))
    # 0.0.23 — remove mokata's OWN command files that this mokata no longer writes under that
    # name (`review.md` -> `mokata-review.md`, `ide.md` -> `review-window.md`). Without this an
    # upgraded repo kept the old bare `/review` — still shadowed by Claude Code's built-in — beside
    # the new one, and a renamed command lived on under its dead name. Pre-1.0: delete, don't keep.
    for stale in stale_command_files(plan.harness, t.commands_dir, plan.command_files):
        try:
            stale.unlink()
            a.emit(f"  removed stale mokata command {stale.name} (renamed or retired)")
            a.touch(stale)
        except OSError:
            a.emit(f"  ⚠ could not remove stale mokata command {stale} — delete it by hand")


def _write_skills(plan: SetupPlan, a: _Applied) -> None:
    # Agent Skills (claude only) — the model-invocable twin of the commands, rendered from the SAME
    # command templates so the two surfaces can't drift. One dir per skill: <skills_dir>/<name>/SKILL.md.
    t = plan.targets
    if t.skills_dir is None:
        return
    if plan.skill_names:
        from .agent_skills import (copy_skill_references, generate_skill_files,
                                   install_domain_skills, write_skill_files)
        # 0.0.29 C1 — localized at write (the plugin's own skills/ tree stays verbatim).
        files = {n: _localized(plan.harness, text) for n, text in
                 generate_skill_files(_templates_dir(), names=tuple(plan.skill_names)).items()}
        for p in write_skill_files(t.skills_dir, files):
            a.touch(p)
        # SK.S2 — deliver each skill's progressive-disclosure references/ from the shipped tree.
        src_skills = _templates_dir().parent.parent / "skills"
        for p in copy_skill_references(src_skills, t.skills_dir, names=tuple(plan.skill_names)):
            a.touch(p)
        # DK.S1 — the hand-authored DOMAIN skills, copied verbatim. F8a — installs the PLAN's list.
        for p in install_domain_skills(src_skills, t.skills_dir,
                                       names=tuple(plan.domain_skill_names)):
            a.touch(p)
    # SYNC (Stage 5) — PRUNE any mokata-authored skill dropped from the curated set. Marker-guarded:
    # a user's own skill is NEVER removed; the keep-set holds the pipeline AND the domain skills.
    from .agent_skills import installed_skill_names, prune_orphan_skills
    for p in prune_orphan_skills(t.skills_dir, installed_skill_names()):
        a.touch(p)
        a.pruned.append(str(p))


def _write_mcp(plan: SetupPlan, a: _Applied) -> None:
    # MCP server (auto-registered only where the harness supports it; else manual). Stage 3b.3:
    # claude registers the RESOLVED absolute command (the SAME resolver as `mokata mcp install`).
    t = plan.targets
    if plan.mcp_auto and t.mcp_path is not None:
        command = resolved_mcp_command() if plan.harness == "claude" else MCP_COMMAND
        if _mcp_kept(plan.root, t.mcp_path, command) is not None:
            return                      # r3 M6 — the user's own entry stays (the plan said so)
        before = _mcp_entry(t.mcp_path)
        _merge_mcp(t.mcp_path, command)
        a.touch(t.mcp_path)
        # r2 M1 (FR-5) — RECORDED when setup put the entry there: it was absent, or it was an entry
        # an earlier setup recorded (an upgrade re-resolves the command). A user's own entry that
        # was there first is never recorded, so unsetup never takes it.
        after = _mcp_entry(t.mcp_path)
        if after != before and (before is None
                                or _was_recorded(plan.root, t.mcp_path, MCP_KEY, before)):
            a.added.append([str(t.mcp_path), MCP_KEY, after])


def _write_hooks(plan: SetupPlan, a: _Applied) -> None:
    # hooks (only if the harness supports them — capability-gated in plan_setup); RECORDED.
    t = plan.targets
    if plan.with_hooks and t.settings_path is not None:
        for p, v in _merge_hooks(t.settings_path, plan.hook_commands):
            a.added.append([str(t.settings_path), p, v])
        a.touch(t.settings_path)


def _write_statusline(plan: SetupPlan, a: _Applied) -> None:
    # statusLine badge (Stage 54b) — default-ON (opt-out), merge-safe, claude-only; shares
    # settings.json with the hooks, so `--no-hooks` skips it too.
    t = plan.targets
    if (plan.with_hooks and plan.harness == "claude" and t.settings_path is not None
            and _statusline_setting_on(plan.root)):
        _merge_statusline(t.settings_path)
        a.touch(t.settings_path)


def _write_ide_bridge(plan: SetupPlan, a: _Applied) -> None:
    # ID.S3 — the observe-only http hooks to the IDE bus (opt-in), in the machine-local file.
    t = plan.targets
    if plan.ide_bridge and t.settings_path is not None:
        from .ide.bus import bridge_url, ensure_bridge
        rec = ensure_bridge(str(Path(plan.root).resolve()))
        local = t.settings_path.parent / LOCAL_SETTINGS
        _merge_ide_bridge(local, ide_bridge_hooks(bridge_url(int(rec["port"])), str(rec["token"]),
                                                  root=str(Path(plan.root).resolve())))
        a.touch(local)


def _write_http_gates(plan: SetupPlan, a: _Applied) -> None:
    # U8 — the fail-closed http gate hooks: written when asked for, REMOVED when not.
    t = plan.targets
    if plan.with_hooks and plan.harness == "claude" and plan.scope == "project" \
            and t.settings_path is not None:
        local = t.settings_path.parent / LOCAL_SETTINGS
        wiring = None
        if plan.http_gates:
            from .ide.bus import ensure_bridge
            rec = ensure_bridge(str(Path(plan.root).resolve()))
            wiring = http_gate_hooks(http_gate_url(int(rec["port"])), str(rec["token"]))
        if _set_http_gates(local, wiring):
            a.touch(local)


def _write_worktree(plan: SetupPlan, a: _Applied) -> None:
    # 0.0.26 P31 — Claude Code's native session worktrees (rows shown in the plan). The plugin
    # route writes the same rows through `cli_commands.setup._apply_worktree_settings`.
    t = plan.targets
    if plan.worktree_rows and t.settings_path is not None:
        from .worktree_setup import apply_rows_recorded
        touched, added = apply_rows_recorded(plan.root, t.settings_path)
        for p in touched:
            a.touch(p)
        a.added += [[str(t.settings_path), k, v] for k, v in added]


def _write_grant(plan: SetupPlan, a: _Applied) -> None:
    # MCP tool grant (the "stuck-loop" fix) — default-ON, merge-safe, claude-only, opt out with
    # `--no-grant`; RECORDED.
    t = plan.targets
    if plan.grant and t.settings_path is not None:
        for p, v in _merge_grant(t.settings_path):
            a.added.append([str(t.settings_path), p, v])
        a.touch(t.settings_path)


def apply_setup(plan: SetupPlan, *, assume_yes: bool = False, force: bool = False,
                out: Optional[Callable[[str], None]] = None) -> List[str]:
    """Write everything the plan describes: the init, then every `WIRING` row for this harness on
    the CLI route, in order (`--skills-only`: the vendored rows alone). Returns the touched paths."""
    a = _Applied(emit=out or print)

    # init (reuse the human-gated init; we've already gated the whole setup).
    if plan.needs_init:
        res = init_repo(root=plan.root, profile=plan.profile, assume_yes=True,
                        force=force, out=a.emit)
        if res.aborted:
            raise SetupError(f"init failed: {res.message}")
        a.touched.extend(res.written)

    for row in WIRING:
        if plan.harness not in row.harnesses or ROUTE_CLI not in row.routes:
            continue
        if plan.skills_only and not row.vendored:
            continue
        row.write(plan, a)

    if plan.skills_only:
        # The vendored tier alone. Recorded only where a ledger already exists — refreshing a
        # cloned repo's skills must not create `.mokata/` as a side effect.
        if (Path(plan.root) / MOKATA_DIR).is_dir():
            _record_setup_ledger(plan.root, "setup-skills-only", a.touched, removed=a.pruned,
                                 harness=plan.harness, scope=plan.scope)
        return a.touched

    # KB.S1 — one batched record of the whole apply on the repo ledger (commands, skills, MCP /
    # settings merges, prunes). Names the paths, never their contents — and, 0.0.30 D (FR-5), the
    # JSON values this run INSERTED (`added`), the record unsetup removes by.
    _record_setup_ledger(plan.root, "setup", a.touched, removed=a.pruned,
                         harness=plan.harness, scope=plan.scope, profile=plan.profile,
                         **({"added": a.added} if a.added else {}))
    return a.touched


def _default_confirm(prompt: str) -> bool:
    return read_yes_no(prompt)


@dataclass
class SetupResult:
    touched: List[str]
    plan: SetupPlan
    aborted: bool = False
    message: str = ""


def setup_harness(
    harness: str,
    root: str = ".",
    scope: str = "project",
    profile: str = "standard",
    with_hooks: bool = True,
    assume_yes: bool = False,
    force: bool = False,
    home: Optional[str] = None,
    grant: bool = True,
    confirm: Optional[Callable[[str], bool]] = None,
    out: Optional[Callable[[str], None]] = None,
    ide_bridge: bool = False,
    http_gates: bool = False,
    skills_only: bool = False,
    extra_plan: str = "",
) -> SetupResult:
    """Plan + human-gate + apply the harness wiring end to end. `extra_plan` is what the caller
    will do AFTER the wiring on the same yes (`setup --mode`: the mode's settings, model fetch and
    index builds — 0.0.29 C1 M3), shown in the plan before the human approves."""
    emit = out or print
    plan = plan_setup(harness, root, scope, profile, with_hooks, home, grant=grant,
                      ide_bridge=ide_bridge, http_gates=http_gates, skills_only=skills_only)

    emit(render_setup_plan(plan))
    if extra_plan:
        emit(extra_plan)
    # 0.0.23 B4 — INSTALL-ISOLATED-BY-DEFAULT: name an in-project or shadowed install BEFORE the
    # user confirms, since the hooks about to be wired bind to this install. Silent when healthy.
    from .install_isolation import warnings as _install_warnings
    for _code, _text in _install_warnings(str(root)):
        emit(f"\nwarning [{_code}]: {_text}")

    if not assume_yes:
        gate = confirm or _default_confirm
        if not gate("\nWire this up? [y/N] "):
            return SetupResult(touched=[], plan=plan, aborted=True,
                               message="aborted by user")

    touched = apply_setup(plan, assume_yes=assume_yes, force=force, out=emit)

    if plan.skills_only:
        emit("")
        emit(f"Refreshed {len(touched)} vendored command/skill file(s) for {harness} "
             f"({scope} scope). Restart Claude Code to load them.")
        return SetupResult(touched=touched, plan=plan, message="ok")

    emit("")
    emit(f"mokata is wired into {harness} ({scope} scope).")
    if harness == "claude":
        installed = list(plan.skill_names) + list(plan.domain_skill_names)
        if installed:
            # F8a — the same set the plan showed. A summary that counts one half of what landed
            # is the preview's under-report arriving after the fact.
            emit(f"Installed {len(installed)} Agent Skills "
                 f"({', '.join(installed)}) alongside the /commands — Claude can now "
                 f"auto-engage them, and they show in the Agent Skills list.")
        if plan.grant:
            emit("✓ Granted Claude Code permission for mokata's MCP tools + enabled the "
                 "server.")
        emit("Restart Claude Code, then try /brainstorm or ask it to \"run mokata doctor\".")
        # Stage 3b.3 — CONNECTED verification. Run the SAME `initialize` handshake as
        # `mokata mcp status` and report the result so the user knows the server is actually
        # reachable (not just registered). INFORMATIONAL ONLY: bounded, never raises, and
        # never gates setup success — a broken server prints its specific fix, setup still ok.
        if plan.mcp_auto and plan.targets.mcp_path is not None:
            # D5 — the guard that used to wrap this call was REDUNDANT and has been deleted.
            # `mcp_admin.status_lines` is contractually never-raise ("Never raises"): it catches its
            # own failures and RETURNS them as a "status check skipped (…)" report line. The
            # `except Exception: pass` could therefore only ever have swallowed a bug in this loop,
            # while hiding the very report the call exists to print.
            _connected, lines = status_lines(root=root, home=home)
            emit("")
            for line in lines:
                emit(line)
            # B-VER — version-parity preventive check. CONNECTED above proves the server is
            # REACHABLE; this proves it serves the SAME VERSION as the CLI that just wrote the
            # registration (probing the exact command in the file just written), and sweeps for
            # scope/plugin shadowing. Loud-only: a clean MATCH emits nothing (setup stays
            # byte-identical). Additive + fail-open — the probe NEVER gates setup success.
            for line in parity_lines(root=root, home=home):
                emit(line)
    else:
        emit(f"Native surface: {_HARNESS_NATIVE_NOTE[harness]}.")
        emit(f"Point {harness} at the commands in {plan.targets.commands_dir}.")
        if not plan.mcp_auto:
            emit(f"MCP: register the '{MCP_SERVER_NAME}' server ({MCP_COMMAND}) with "
                 f"{harness} yourself (automated MCP wiring isn't available for it).")
    return SetupResult(touched=touched, plan=plan, message="ok")


# --------------------------------------------------------------------------------------
# The vendored tier — what setup writes into the harness config, and whether it drifted
# (0.0.26 L2, `MOK-UPDATE`)
# --------------------------------------------------------------------------------------

def vendored_files(harness: str, targets: Targets) -> Dict[Path, bytes]:
    """Every file the commands + Agent Skills step of `apply_setup` writes, with the bytes THIS
    mokata would write — built from the same generators apply uses (templates + grounding
    expansion, `generate_skill_files`, the shipped references/ and domain-skill trees).
    `tests/test_l2_mok_update.py` pins it to a real apply: after setup there is no drift."""
    from .agent_skills import CURATED_SKILLS, generate_skill_files
    from .domains import shipped_domain_skills
    from .skills import expand_grounding
    out: Dict[Path, bytes] = {}
    tdir = _templates_dir()
    fmt = _HARNESS_COMMAND_FORMAT[harness]
    for src in sorted(tdir.glob("*.md")):
        text = _localized(harness, expand_grounding(src.read_text(encoding="utf-8")))
        if fmt == "toml":
            text = _to_gemini_toml(text)
        out[targets.commands_dir / _command_target_name(harness, src.name)] = text.encode("utf-8")
    if targets.skills_dir is None:
        return out
    for name, text in generate_skill_files(tdir, names=tuple(CURATED_SKILLS)).items():
        out[targets.skills_dir / name / "SKILL.md"] = _localized(harness, text).encode("utf-8")
    src_skills = tdir.parent.parent / "skills"
    trees = [(n, src_skills / n / "references") for n in CURATED_SKILLS]
    trees += [(n, src_skills / n) for n in shipped_domain_skills()
              if (src_skills / n / "SKILL.md").is_file()]
    for _name, tree in trees:
        if not tree.is_dir():
            continue
        for f in sorted(tree.rglob("*")):
            if f.is_file():
                out[targets.skills_dir / f.relative_to(src_skills)] = f.read_bytes()
    return out


def _same_text(a: bytes, b: bytes) -> bool:
    # `write_text` translates newlines on Windows; `copyfile` does not. Compare the text.
    return a.replace(b"\r\n", b"\n") == b.replace(b"\r\n", b"\n")


def vendored_drift(root: str = ".", *, home: Optional[str] = None,
                   harness: str = "claude") -> List[Dict[str, Any]]:
    """Per scope (project, user): is the vendored tier installed there, and does it match THIS
    mokata? File reads only — no spawn, no network; bounded by mokata's own file list.

    `installed` — any mokata command or mokata-authored skill is on disk there.
    `drift`     — counts of `missing` (this mokata writes it, it is absent), `changed` (bytes
                  differ) and `stale` (a mokata file this mokata no longer writes).
    The fix is `mokata setup claude --skills-only` (no Python dependency is involved)."""
    from .agent_skills import find_orphan_skills, installed_skill_names
    reports: List[Dict[str, Any]] = []
    for scope in SCOPES:
        try:
            t = resolve_targets(scope, root, home, harness)
        except (ValueError, OSError):
            continue
        expected = vendored_files(harness, t)
        command_files = sorted(p.name for p in _templates_dir().glob("*.md"))
        stale = stale_command_files(harness, t.commands_dir, command_files)
        stale += find_orphan_skills(t.skills_dir, installed_skill_names())
        present = [p for p in expected if p.is_file()]
        # Installed = one of mokata's command files or skills is there. A user's own same-named
        # file is not ours — command files carry the `mokata ·` mark, skills the skill marker.
        ours = [p for p in present if _is_ours(p)]
        if not ours and not stale:
            reports.append({"scope": scope, "dir": str(t.commands_dir.parent), "installed": False,
                            "drift": False})
            continue
        missing = [p for p in expected if p not in present]
        changed = []
        for p in present:
            try:
                if not _same_text(p.read_bytes(), expected[p]):
                    changed.append(p)
            except OSError:
                changed.append(p)
        n = len(missing) + len(changed) + len(stale)
        parts = [f"{len(x)} {w}" for x, w in ((changed, "differ"), (missing, "missing"),
                                               (stale, "no longer shipped")) if x]
        reports.append({
            "scope": scope, "dir": str(t.commands_dir.parent), "installed": True,
            "drift": bool(n), "missing": len(missing), "changed": len(changed),
            "stale": len(stale),
            "summary": (", ".join(parts) + " — refresh with `mokata setup claude --skills-only"
                        + (" --scope user" if scope == "user" else "") + "`") if n else "match",
            "examples": [str(p) for p in (changed + missing + stale)[:5]],
        })
    return reports


def _is_ours(p: Path) -> bool:
    from .agent_skills import SKILL_MARKER
    try:
        head = p.read_text(encoding="utf-8", errors="replace")[:2000]
    except OSError:
        return False
    if p.name == "SKILL.md":
        return SKILL_MARKER in head
    if p.suffix == ".md" and p.parent.name in ("commands",):
        return _frontmatter_description(head).startswith(MOKATA_COMMAND_MARK)
    return False


# --------------------------------------------------------------------------------------
# Unsetup (reverse)
# --------------------------------------------------------------------------------------

@dataclass
class UnsetupPlan:
    harness: str
    scope: str
    targets: Targets
    command_files: List[str]
    has_skills: bool = False          # an Agent Skills surface to remove (claude)
    root: str = "."                   # the project root (where session-worktree rows were written)
    worktree_files: List[str] = field(default_factory=list)   # marked rows unsetup will strip
    # 0.0.30 D (FR-5) — what setup RECORDED inserting, per file (`{file: [(json_path, value)]}`),
    # read from the repo's setup ledger; None when there is no ledger (`mokata reset` ran first),
    # and then no value entry is removed: they are listed (`unresolved`) instead.
    recorded: Optional[Dict[str, List[Tuple[str, Any]]]] = None
    unresolved: List[Tuple[str, str, Any]] = field(default_factory=list)
    route: str = ROUTE_CLI


def _file_key(path: Any) -> str:
    return os.path.normcase(os.path.realpath(str(path)))


def recorded_additions(root: str) -> Optional[Dict[str, List[Tuple[str, Any]]]]:
    """The JSON values setup recorded INSERTING that no unsetup has released since, per file —
    streamed from the repo's audit ledger one line at a time (memory: the live records only). None
    when the ledger is not there or cannot be read: then nobody can tell mokata's entries from the
    user's, and unsetup removes none of them."""
    from .govern.ledger import AuditLedger
    path = AuditLedger.path_for(os.path.join(root, MOKATA_DIR))
    live: Dict[Tuple[str, str, str], Tuple[str, Any]] = {}
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if '"setup"' not in line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(entry, dict) or entry.get("kind") != "setup":
                    continue
                for field_name, keep in (("added", True), ("released", False)):
                    for item in entry.get(field_name) or ():
                        if not (isinstance(item, list) and len(item) == 3
                                and isinstance(item[0], str) and isinstance(item[1], str)):
                            continue
                        key = (_file_key(item[0]), item[1], json.dumps(item[2], sort_keys=True))
                        if keep:
                            live[key] = (item[1], item[2])
                        else:
                            live.pop(key, None)
    except (OSError, UnicodeDecodeError):
        return None
    out: Dict[str, List[Tuple[str, Any]]] = {}
    for (fkey, _p, _v), rec in live.items():
        out.setdefault(fkey, []).append(rec)
    return out


def _show_value(json_path: str, value: Any) -> str:
    """One entry as a person reads it: a hook block by its command line, anything else as JSON."""
    if isinstance(value, dict):
        parts: List[str] = []
        for h in value.get("hooks", []):
            if isinstance(h, dict):
                parts.append(" ".join([str(h.get("command", ""))]
                                      + [str(x) for x in h.get("args", []) or []]))
        return f"{json_path}: {'; '.join(parts)}"
    return f"{json_path}: {json.dumps(value)}"


class _Unwiring:
    """One unsetup's working state: the JSON documents the rows edit (each loaded once and written
    once, at `flush`), and what was removed, released and left unresolved."""

    def __init__(self, plan: UnsetupPlan) -> None:
        self.plan = plan
        self.t = plan.targets
        self.removed: List[str] = []
        self.released: List[List[Any]] = []
        self.unresolved: List[Tuple[str, str, Any]] = []
        self._docs: Dict[Path, Dict] = {}
        self._dirty: List[Path] = []

    def note(self, path: Any) -> None:
        if str(path) not in self.removed:
            self.removed.append(str(path))

    def doc(self, path: Optional[Path]) -> Optional[Dict]:
        if path is None:
            return None
        if path not in self._docs:
            if not path.exists():
                return None
            self._docs[path] = _load_json(path)
        return self._docs[path]

    def changed(self, path: Path) -> None:
        if path not in self._dirty:
            self._dirty.append(path)

    def strip_recorded(self, path: Optional[Path], owns: Callable[[str], bool],
                       strip: Callable[[Dict, List[Tuple[str, Any]]], bool],
                       candidates: Callable[[Dict], List[Tuple[str, Any]]]) -> None:
        """A VALUE row's strip: remove what setup recorded inserting in `path` that is still
        present and equal, and release those records. With no ledger nothing is removed. Either
        way, what mokata's mark still finds there afterwards — no record says setup added it — is
        LISTED as `unresolved`, never removed and never silently kept."""
        if path is None:
            return
        data = self.doc(path)
        if self.plan.recorded is not None:
            mine = [(p, v) for p, v in self.plan.recorded.get(_file_key(path), []) if owns(p)]
            if data is not None and strip(data, mine):
                self.changed(path)
            self.released += [[str(path), p, v] for p, v in mine]
        if data is not None:
            self.unresolved += [(str(path), p, v) for p, v in candidates(data)]

    def flush(self) -> None:
        for path in self._dirty:
            _write_or_remove_json(path, self._docs[path])
            self.note(path)

    def remove_emptied_dirs(self) -> None:
        """UNWIRE-HARNESS-LEAVES-RESIDUE — the directories the removal emptied. `os.rmdir`, never
        `rmtree`: a directory with ANY content of the user's stays. Claude, project scope only:
        another harness's commands_dir parent is a directory the user owns (copilot's `.github`)."""
        if self.plan.scope != "project" or self.plan.harness != "claude":
            return
        for d in (self.t.commands_dir, self.t.commands_dir.parent):
            try:
                os.rmdir(d)
            except OSError:
                continue            # absent, or not empty: not ours to remove
            self.note(d)


# ------------------------------------------------------------------ the rows' strips

def _strip_commands(u: _Unwiring) -> None:
    # BY MARK, never by name: every mokata-marked command in the dir goes — one an older release
    # wrote included — and a user's own unmarked file at any name stays.
    for p in _marked_commands(u.t.commands_dir):
        p.unlink()
        u.note(p)


def _strip_skills(u: _Unwiring) -> None:
    # keep=() → every mokata-authored (marker-bearing) skill is an orphan here; the same shared,
    # marker-guarded prune setup uses, so a user's own skills survive and no mokata residue is left.
    if u.t.skills_dir is not None and u.t.skills_dir.is_dir():
        from .agent_skills import prune_orphan_skills
        for p in prune_orphan_skills(u.t.skills_dir, ()):
            u.note(p)


def _is_mokata_mcp_entry(entry: Any) -> bool:
    """The server entry `_merge_mcp` writes: its command is the `mokata-mcp` console script (bare
    or resolved, any Windows extension). A user's own server named `mokata` running something
    else is not ours."""
    cmd = entry.get("command") if isinstance(entry, dict) else None
    if not isinstance(cmd, str):
        return False
    from .repo_paths import split_path
    base = (split_path(cmd) or [""])[-1].lower()
    for ext in (".exe", ".bat", ".cmd"):
        if base.endswith(ext):
            base = base[:-len(ext)]
    return base == MCP_COMMAND


def _mcp_entry(path: Path) -> Any:
    """The `mcpServers.mokata` entry in `path` as it is now, or None."""
    if not path.exists():
        return None
    servers = _load_json(path).get("mcpServers")
    return servers.get(MCP_SERVER_NAME) if isinstance(servers, dict) else None


def _planned_mcp_command(harness: str) -> str:
    """The command `_write_mcp` will register; the bare name when it cannot be resolved here (the
    write then refuses with its own error)."""
    if harness != "claude":
        return MCP_COMMAND
    try:
        return resolved_mcp_command()
    except SetupError:
        return MCP_COMMAND


def _planned_mcp_entry(harness: str) -> Dict[str, Any]:
    return {"command": _planned_mcp_command(harness), "args": []}


def _mcp_kept(root: str, path: Path, command: str) -> Any:
    """0.0.30 D r3 (M6) — the user's own `mcpServers.mokata` entry that setup must KEEP, or None.
    Kept when an entry exists, differs from what setup would write, and no live setup record says
    an earlier setup wrote it (an earlier setup's own entry is refreshed, e.g. a re-resolved path).
    Plan and write ask this ONE function, so the plan the human approves is what is written."""
    try:
        have = _mcp_entry(path)
    except SetupError:
        return None
    if have is None or have == {"command": command, "args": []}:
        return None
    return None if _was_recorded(root, path, MCP_KEY, have) else have


def _was_recorded(root: str, path: Path, json_path: str, value: Any) -> bool:
    """Does a live setup record say setup put `value` at `json_path` in `path`?"""
    recs = recorded_additions(root) or {}
    want = json.dumps(value, sort_keys=True)
    return any(p == json_path and json.dumps(v, sort_keys=True) == want
               for p, v in recs.get(_file_key(path), []))


def _mcp_candidates(data: Dict) -> List[Tuple[str, Any]]:
    """The server entry mokata's shape identifies (it runs `mokata-mcp`) — LISTED, never removed,
    when no record says setup added it."""
    servers = data.get("mcpServers")
    entry = servers.get(MCP_SERVER_NAME) if isinstance(servers, dict) else None
    return [(MCP_KEY, entry)] if _is_mokata_mcp_entry(entry) else []


def _base_ref_candidates(data: Dict) -> List[Tuple[str, Any]]:
    from .worktree_setup import BASE_REF
    wt = data.get("worktree")
    return [(BASE_REF_KEY, BASE_REF)] if isinstance(wt, dict) and \
        wt.get("baseRef") == BASE_REF else []


def _strip_mcp(u: _Unwiring) -> None:
    # r2 M1 (FR-5) — a VALUE row: by the record, never because the entry runs `mokata-mcp`.
    u.strip_recorded(u.t.mcp_path, lambda p: p == MCP_KEY, _strip_keys, _mcp_candidates)


def _strip_hook_row(u: _Unwiring) -> None:
    u.strip_recorded(u.t.settings_path, lambda p: p.startswith("hooks."), _strip_hooks,
                     _hook_candidates)


def _strip_statusline(u: _Unwiring) -> None:
    # BY MARK: restore the user's original (if mokata composed over one), else drop mokata's.
    data = u.doc(u.t.settings_path)
    sl = data.get("statusLine") if data is not None else None
    if isinstance(sl, dict) and _is_mokata_statusline(sl):
        wrapped = sl.get(_WRAPPED_KEY)
        if isinstance(wrapped, dict):
            data["statusLine"] = wrapped
        else:
            data.pop("statusLine", None)
        u.changed(u.t.settings_path)


def _local_settings(t: Targets) -> Optional[Path]:
    return t.settings_path.parent / LOCAL_SETTINGS if t.settings_path is not None else None


def _strip_ide_bridge_row(u: _Unwiring) -> None:
    local = _local_settings(u.t)
    if local is not None and _strip_ide_bridge(local):
        u.note(local)


def _strip_http_gates_row(u: _Unwiring) -> None:
    local = _local_settings(u.t)
    if local is not None and _set_http_gates(local, None):
        u.note(local)


def _strip_worktree(u: _Unwiring) -> None:
    # The marked `.worktreeinclude` / `.gitignore` rows (by their marks), and `worktree.baseRef`.
    if u.plan.scope != "project":
        return
    from .worktree_setup import strip_rows
    for p in strip_rows(u.plan.root):
        u.note(p)
    # r2 M1 (FR-5) — `worktree.baseRef` is a VALUE: removed only because setup recorded adding it
    u.strip_recorded(u.t.settings_path, lambda p: p == BASE_REF_KEY, _strip_keys,
                     _base_ref_candidates)


def _strip_grant_row(u: _Unwiring) -> None:
    u.strip_recorded(u.t.settings_path, lambda p: p in _GRANT_PATHS, _strip_grant,
                     _grant_candidates)


# ------------------------------------------------------------------ the rows' plan lines

def _recorded_lines(plan: UnsetupPlan, path: Optional[Path], owns: Callable[[str], bool],
                    what: str) -> List[str]:
    if path is None or plan.recorded is None:
        return []
    mine = [(p, v) for p, v in plan.recorded.get(_file_key(path), []) if owns(p)]
    if not mine:
        return []
    return [f"  {what} in {path} — the {len(mine)} entr{'y' if len(mine) == 1 else 'ies'} "
            f"setup recorded adding (your own entries kept, identical ones included):"] + \
           [f"    {_show_value(p, v)}" for p, v in mine]


def _say_commands(plan: UnsetupPlan) -> List[str]:
    return [f"  every mokata-marked command in {plan.targets.commands_dir} (older releases' too; "
            f"your unmarked files are left untouched)"]


def _say_skills(plan: UnsetupPlan) -> List[str]:
    t = plan.targets
    if not (plan.has_skills and t.skills_dir is not None):
        return []
    return [f"  mokata Agent Skills in {t.skills_dir} (only mokata's own SKILL.md; your other "
            f"skills are left untouched)"]


def _say_mcp(plan: UnsetupPlan) -> List[str]:
    return _recorded_lines(plan, plan.targets.mcp_path, lambda p: p == MCP_KEY,
                           f"the '{MCP_SERVER_NAME}' MCP server entry")


def _say_hooks(plan: UnsetupPlan) -> List[str]:
    return _recorded_lines(plan, plan.targets.settings_path, lambda p: p.startswith("hooks."),
                           "mokata hook entries")


def _say_statusline(plan: UnsetupPlan) -> List[str]:
    t = plan.targets
    if t.settings_path is None:
        return []
    return [f"  the mokata statusLine badge in {t.settings_path} (any composed-over statusLine "
            f"is restored)"]


def _say_ide_bridge(plan: UnsetupPlan) -> List[str]:
    local = _local_settings(plan.targets)
    if local is None:
        return []
    return [f"  the IDE live-bridge http hooks in {local} (if wired; your own entries kept)"]


def _say_http_gates(plan: UnsetupPlan) -> List[str]:
    local = _local_settings(plan.targets)
    if local is None or plan.scope != "project":
        return []
    return [f"  the fail-closed http gate hooks in {local} (if wired; your own entries kept)"]


def _say_worktree(plan: UnsetupPlan) -> List[str]:
    lines = [f"  the session-worktree lines mokata marked in {wf} (the file goes too if nothing of "
             f"yours is in it; unmarked lines are never touched)" for wf in plan.worktree_files]
    if plan.scope == "project":
        lines += _recorded_lines(plan, plan.targets.settings_path, lambda p: p == BASE_REF_KEY,
                                 "worktree.baseRef")
    return lines


def _say_grant(plan: UnsetupPlan) -> List[str]:
    return _recorded_lines(plan, plan.targets.settings_path, lambda p: p in _GRANT_PATHS,
                           "the mokata MCP tool grant")


# ------------------------------------------------------------------ the table

def _settings_target(t: Targets, root: str) -> List[Path]:
    return [t.settings_path] if t.settings_path is not None else []


def _local_target(t: Targets, root: str) -> List[Path]:
    local = _local_settings(t)
    return [local] if local is not None else []


@dataclass(frozen=True)
class WiringRow:
    """One thing setup wires, with the write that puts it there and the strip that takes it back.

    `target(targets, root)` names the paths the row writes; `write(plan, applied)` is setup's step;
    `strip(unwiring)` is unsetup's. File rows strip by mokata's MARK; value rows (JSON entries a
    user may also have) strip only what setup RECORDED inserting. `routes` / `harnesses` say where
    setup writes the row; `describe(plan)` is the row's lines in the unsetup plan; `vendored` rows
    are the `--skills-only` tier. A row without a strip cannot be built (0.0.30 D, FR-5)."""
    id: str
    target: Callable[[Targets, str], List[Path]]
    write: Callable[[SetupPlan, "_Applied"], None]
    strip: Callable[[_Unwiring], None]
    routes: Tuple[str, ...]
    harnesses: Tuple[str, ...]
    describe: Callable[[UnsetupPlan], List[str]]
    vendored: bool = False

    def __post_init__(self) -> None:
        for name in ("target", "write", "strip", "describe"):
            if not callable(getattr(self, name)):
                raise TypeError(f"WiringRow {self.id!r}: `{name}` must be callable — a row setup "
                                f"writes that unsetup cannot take back is residue by design")
        if not self.routes or not self.harnesses:
            raise TypeError(f"WiringRow {self.id!r}: routes and harnesses must be named")


_CLAUDE = ("claude",)
_MCP_AUTO_HARNESSES = tuple(h for h in HARNESSES if _HARNESS_MCP_AUTO[h])

#: Everything setup wires, in apply order. `apply_setup`, `apply_unsetup` and `render_unsetup_plan`
#: iterate THIS; there is no second list. `test_d_unsetup_derived.BothDirections` reds on a row
#: with no strip and on a path setup writes that no row owns.
WIRING: Tuple[WiringRow, ...] = (
    WiringRow("commands", lambda t, r: [t.commands_dir], _write_commands, _strip_commands,
              (ROUTE_CLI,), HARNESSES, _say_commands, vendored=True),
    WiringRow("skills", lambda t, r: [t.skills_dir] if t.skills_dir is not None else [],
              _write_skills, _strip_skills, (ROUTE_CLI,), _CLAUDE, _say_skills, vendored=True),
    WiringRow("mcp", lambda t, r: [t.mcp_path] if t.mcp_path is not None else [], _write_mcp,
              _strip_mcp, (ROUTE_CLI,), _MCP_AUTO_HARNESSES, _say_mcp),
    WiringRow("hooks", _settings_target, _write_hooks, _strip_hook_row, (ROUTE_CLI,), _CLAUDE,
              _say_hooks),
    WiringRow("statusline", _settings_target, _write_statusline, _strip_statusline, (ROUTE_CLI,),
              _CLAUDE, _say_statusline),
    WiringRow("ide-bridge", _local_target, _write_ide_bridge, _strip_ide_bridge_row, (ROUTE_CLI,),
              _CLAUDE, _say_ide_bridge),
    WiringRow("http-gates", _local_target, _write_http_gates, _strip_http_gates_row, (ROUTE_CLI,),
              _CLAUDE, _say_http_gates),
    WiringRow("worktree",
              lambda t, r: _settings_target(t, r) + [Path(r).resolve() / ".worktreeinclude",
                                                      Path(r).resolve() / ".gitignore"],
              _write_worktree, _strip_worktree, (ROUTE_CLI, ROUTE_PLUGIN), _CLAUDE, _say_worktree),
    WiringRow("grant", _settings_target, _write_grant, _strip_grant_row, (ROUTE_CLI,), _CLAUDE,
              _say_grant),
)

#: The value rows' candidate finders per file, for the plan's listing (`plan.unresolved`).
_VALUE_CANDIDATES = (_hook_candidates, _grant_candidates, _base_ref_candidates)
_MCP_CANDIDATES = (_mcp_candidates,)


def plan_unsetup(harness: str, root: str = ".", scope: str = "project",
                 home: Optional[str] = None, route: Optional[str] = None) -> UnsetupPlan:
    if harness not in HARNESSES:
        raise ValueError(f"unknown harness '{harness}'; choose one of {HARNESSES}")
    from .fixes import route_of
    targets = resolve_targets(scope, root, home, harness)
    tdir = _templates_dir()
    command_files = sorted(p.name for p in tdir.glob("*.md")) if tdir.is_dir() else []
    worktree_files: List[str] = []
    if harness == "claude" and scope == "project":
        from .worktree_setup import strip_rows
        worktree_files = strip_rows(root, apply=False)
    recorded = recorded_additions(root)
    unresolved: List[Tuple[str, str, Any]] = []
    # The preview of `_Unwiring.strip_recorded`'s listing: what mokata's shape finds that no live
    # record covers (everything it finds, when the ledger is gone).
    files = [(targets.mcp_path, _MCP_CANDIDATES)]
    if harness == "claude":
        settings_finders = _VALUE_CANDIDATES if scope == "project" else \
            (_hook_candidates, _grant_candidates)
        files.insert(0, (targets.settings_path, settings_finders))
    for path, finders in files:
        if path is None or not path.exists():
            continue
        data = _load_json(path)
        mine = {(p, json.dumps(v, sort_keys=True))
                for p, v in (recorded or {}).get(_file_key(path), [])}
        unresolved += [(str(path), p, v) for find in finders for p, v in find(data)
                       if (p, json.dumps(v, sort_keys=True)) not in mine]
    return UnsetupPlan(harness=harness, scope=scope, targets=targets,
                       command_files=command_files,
                       has_skills=targets.skills_dir is not None,
                       root=root, worktree_files=worktree_files, recorded=recorded,
                       unresolved=unresolved, route=route or route_of())


def render_unsetup_plan(plan: UnsetupPlan) -> str:
    t = plan.targets
    lines = [f"mokata unsetup {plan.harness} — scope '{plan.scope}'", ""]
    lines.append("Will remove:")
    for row in WIRING:
        if plan.harness in row.harnesses:
            lines.extend(row.describe(plan))
    if plan.harness == "claude" and plan.scope == "project":
        lines.append(f"  the emptied {t.commands_dir} and {t.commands_dir.parent} directories "
                     f"(only when nothing of yours is left in them)")
    if plan.unresolved:
        lines.append("")
        lines.append("Will NOT remove — no record says setup added these, so mokata could not tell "
                     "yours from mokata's" + (" (the setup ledger is gone; `mokata reset` ran "
                                              "first?):" if plan.recorded is None else ":"))
        lines += [f"  {f}: {_show_value(p, v)}" for f, p, v in plan.unresolved]
    lines.append("")
    lines.append("Left behind (sized, with one command each, after the removal): .mokata/ "
                 "(`mokata reset`), the code graph, the model cache and mokata itself.")
    return "\n".join(lines)


def apply_unsetup(plan: UnsetupPlan) -> List[str]:
    """Strip every `WIRING` row for this harness — whatever route wrote it — then write each edited
    JSON file once, then remove the directories that emptied. Returns the removed paths."""
    return _unwire(plan).removed


def _unwire(plan: UnsetupPlan) -> _Unwiring:
    u = _Unwiring(plan)
    for row in WIRING:
        if plan.harness in row.harnesses:
            row.strip(u)
    u.flush()
    u.remove_emptied_dirs()
    return u


# ------------------------------------------------------------------ what is left behind

#: Progress cadence of the size walk (files between two progress lines). A cadence, not a cap.
PROGRESS_EVERY = 10_000


def measure_tree(path: str, *, progress: Optional[Callable[[int, int], None]] = None,
                 every: int = PROGRESS_EVERY) -> Tuple[int, int]:
    """`(files, bytes)` under `path` from ONE `os.scandir` walk — no cap, no timeout, symlinks
    counted as entries and never followed. `progress(files, bytes)` every `every` files, so a
    million-file store is visibly being sized. A file is `(1, its size)`."""
    try:
        st = os.lstat(path)
    except OSError:
        return 0, 0
    if not os.path.isdir(path) or os.path.islink(path):
        return 1, st.st_size
    files = size = 0
    stack = [path]
    while stack:
        try:
            it = os.scandir(stack.pop())
        except OSError:
            continue
        with it:
            for entry in it:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
                        continue
                    size += entry.stat(follow_symlinks=False).st_size
                except OSError:
                    pass
                files += 1
                if progress is not None and files % every == 0:
                    progress(files, size)
    return files, size


def _human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} GB"                                    # pragma: no cover - loop returns


@dataclass(frozen=True)
class LeftBehind:
    """One thing unsetup did not remove: where, how big (one walk), and the ONE command that does."""
    what: str
    path: str
    files: int
    size: int
    command: str
    then: str = ""          # the plugin route's second step (D4), after `command`

    def line(self) -> str:
        step = f"`{self.command}`" + (f", then `{self.then}`" if self.then else "")
        return (f"  {self.what}: {self.path} — ≈{_human_size(self.size)}, {self.files} "
                f"file{'' if self.files == 1 else 's'} — {step}")


def _model_cache_dir() -> Optional[str]:
    """The semantic model's cache directory (the hub's whole `models--…` dir, blobs included), or
    None when it is not on this machine. Offline; no network."""
    from .memory.embed import MODEL2VEC_MODEL, cached_model_dir
    snap = cached_model_dir(MODEL2VEC_MODEL)
    if not snap:
        return None
    repo = os.path.dirname(os.path.dirname(snap))
    return repo if os.path.basename(repo).startswith("models--") else snap


def _remove_command(path: str) -> str:
    from .install_route import quote_arg
    if os.name == "nt":
        return f"Remove-Item -Recurse -Force {quote_arg(path)}"
    return f"rm -rf {quote_arg(path)}"


def _uninstall_command(prefix: str) -> str:
    from .install_route import PIPX, UV_PIP, UV_TOOL, detect_installer, quote_arg
    kind = detect_installer(prefix)
    if kind == UV_TOOL:
        return "uv tool uninstall mokata"
    if kind == PIPX:
        return "pipx uninstall mokata"
    if kind == UV_PIP:
        return f"uv pip uninstall --python {quote_arg(prefix)} mokata"
    # PIP, and NO_INSTALLER too (r2 L8): the env's own pip removes mokata and only mokata. A
    # recursive delete of the environment mokata runs from is never the offered command.
    from .fs_identity import same_entry
    exe = sys.executable if same_entry(prefix, sys.prefix) else \
        os.path.join(prefix, "Scripts" if os.name == "nt" else "bin", "python")
    return f"{quote_arg(exe)} -m pip uninstall mokata"


def _stderr_progress(what: str) -> Callable[[int, int], None]:
    def say(files: int, size: int) -> None:
        print(f"  sizing {what}: {files} files, ≈{_human_size(size)} so far…", file=sys.stderr,
              flush=True)
    return say


def left_behind(root: str, *, home: Optional[str] = None, route: str = ROUTE_CLI,
                env_prefix: Optional[str] = None) -> List[LeftBehind]:
    """What unsetup leaves on this machine, each sized by one walk (progress on stderr at scale)
    with the one command that removes it. Only what exists is listed."""
    from .plugin_cache import _cache_path
    from .plugin_runtime import plugin_data_dir
    items: List[LeftBehind] = []

    def add(what: str, path: Optional[str], command: str, then: str = "") -> None:
        if not path or not os.path.lexists(path):
            return
        files, size = measure_tree(path, progress=_stderr_progress(what))
        items.append(LeftBehind(what, path, files, size, command, then))

    r = Path(root).resolve()
    add(".mokata/ (this repo's memory, config and audit ledger)", str(r / MOKATA_DIR),
        "mokata reset")
    crg = str(r / ".code-review-graph")
    add(".code-review-graph/ (the code graph)", crg, _remove_command(crg))
    model = _model_cache_dir()
    add("the semantic model cache", model, _remove_command(model or ""))
    prefix = env_prefix or sys.prefix
    if route == ROUTE_PLUGIN:
        # D4 — the plugin is Claude Code's to remove; its pinned env lives in uv's cache.
        add("the mokata plugin and its pinned env", prefix,
            "/plugin uninstall mokata@mostack", then="uv cache clean mokata")
    else:
        add("mokata itself (its tool env)", prefix, _uninstall_command(prefix))
    pointer = _cache_path(home)
    add("~/.mokata/plugin-root (the plugin's location pointer)", pointer, _remove_command(pointer))
    data = plugin_data_dir()
    add("the plugin data dir", data, _remove_command(data or ""))
    return items


def render_left_behind(items: List[LeftBehind],
                       unresolved: List[Tuple[str, str, Any]]) -> List[str]:
    lines: List[str] = []
    if unresolved:
        by_file: Dict[str, List[str]] = {}
        for f, p, v in unresolved:
            by_file.setdefault(f, []).append(_show_value(p, v))
        lines.append("")
        lines.append("left behind — could not tell yours from mokata's: "
                     + "; ".join(f"{f} ({len(v)} entr{'y' if len(v) == 1 else 'ies'})"
                                 for f, v in by_file.items()))
        for f, shown in by_file.items():
            lines += [f"    {s}" for s in shown]
        lines.append("  No record says setup added these: delete the ones you did not add "
                     "yourself.")
    if items:
        lines.append("")
        lines.append("Left behind — each is yours to keep or remove:")
        lines += [i.line() for i in items]
    return lines


@dataclass
class UnsetupResult:
    removed: List[str]
    plan: UnsetupPlan
    aborted: bool = False
    message: str = ""
    left_behind: List[LeftBehind] = field(default_factory=list)
    unresolved: List[Tuple[str, str, Any]] = field(default_factory=list)


def unsetup_harness(
    harness: str,
    root: str = ".",
    scope: str = "project",
    assume_yes: bool = False,
    home: Optional[str] = None,
    confirm: Optional[Callable[[str], bool]] = None,
    out: Optional[Callable[[str], None]] = None,
    route: Optional[str] = None,
    env_prefix: Optional[str] = None,
) -> UnsetupResult:
    emit = out or print
    plan = plan_unsetup(harness, root, scope, home, route=route)
    emit(render_unsetup_plan(plan))
    if not assume_yes:
        gate = confirm or _default_confirm
        if not gate("\nRemove this wiring? [y/N] "):
            return UnsetupResult(removed=[], plan=plan, aborted=True,
                                 message="aborted by user")
    u = _unwire(plan)
    # KB.S1 — record the unsetup removal on the repo ledger (P7), with the setup records it
    # RELEASED (FR-5: a later unsetup never acts on them again). Only where the store still exists:
    # an unsetup after `mokata reset` must not bring `.mokata/` back to record itself.
    from .repo_identity import canonical_mokata_dir
    if os.path.isdir(canonical_mokata_dir(os.path.join(root, MOKATA_DIR))):
        _record_setup_ledger(root, "unsetup", [], removed=u.removed, actor="cli",
                             harness=harness, scope=scope,
                             **({"released": u.released} if u.released else {}))
    items = left_behind(root, home=home, route=plan.route, env_prefix=env_prefix)
    emit("")
    emit(f"removed mokata wiring for {harness} ({scope} scope).")
    for line in render_left_behind(items, u.unresolved):
        emit(line)
    return UnsetupResult(removed=u.removed, plan=plan, message="ok", left_behind=items,
                         unresolved=u.unresolved)
