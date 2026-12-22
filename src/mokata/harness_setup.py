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

import json
import os
import shlex
import shutil
import sys
import sysconfig
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import MOKATA_DIR, MANIFEST_FILENAME, package_data_root
# Stage 3d.1: the shared MCP name + Claude config-path resolution live in the neutral
# `harness_paths` leaf so `mcp_admin` can depend on THEM instead of on this module (which
# broke the mcp_admin ↔ harness_setup cycle). Re-exported below for back-compat importers.
from .harness_paths import (MCP_SERVER_NAME,
                            MCP_TOOL_PERMISSION, claude_mcp_config_path,
                            scope_base)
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
#   gate-guard   — TWO decisions on one event (see `hook_gate.gate_guard_main`): SELF-PROTECT (the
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


IDE_BRIDGE_HEADER = "X-Mokata-Hook"
LOCAL_SETTINGS = "settings.local.json"


HTTP_GATES_MIN_CLAUDE_CODE = _cc_since("hook.onFailure")    # CC-COMPAT manifest, never typed here
HTTP_GATES_PATH = "/api/gate"


def http_gate_matcher() -> str:
    """The union of the two command gates' matchers, in their order, each tool once."""
    seen: List[str] = []
    for tool in (HOOK_PRETOOL_MATCHER + "|" + HOOK_GATE_MATCHER).split("|"):
        if tool not in seen:
            seen.append(tool)
    return "|".join(seen)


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


def local_settings_ignored(root: str) -> Optional[bool]:
    """Is `.claude/settings.local.json` git-ignored in `root`? None when git cannot say (no git,
    not a repo). Claude Code only ignores that file when IT creates it; mokata writing it first
    must not leave a hook token one `git add .` away from a commit."""
    from . import git_parse
    import subprocess
    from .quiet_spawn import hidden
    try:
        r = subprocess.run(git_parse.argv(str(root), "check-ignore", "-q",
                                          ".claude/" + LOCAL_SETTINGS),
                           env=git_parse.env(str(root)), stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
                           **hidden())
    except (OSError, subprocess.SubprocessError):
        return None
    return {0: True, 1: False}.get(r.returncode)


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
# config that later reaches a SHELL. `hook_statusline._run_wrapped` runs it with `shell=True`, and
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
    property `hook_statusline._run_wrapped`'s `# nosec B602` reasons from; enforcing it here is what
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
                     "agent before mokata's own passphrase prompt)")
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
from .plugin_runtime import (CLAUDE_CODE_BUILTIN_COMMANDS, MOKATA_COMMAND_MARK,  # noqa: E402,F401
                             _frontmatter_description)


# --------------------------------------------------------------------------------------
# Audit-ledger record (KB.S1)
# --------------------------------------------------------------------------------------


# --------------------------------------------------------------------------------------
# Apply
# --------------------------------------------------------------------------------------


# --------------------------------------------------------------------------------------
# The vendored tier — what setup writes into the harness config, and whether it drifted
# (0.0.26 L2, `MOK-UPDATE`)
# --------------------------------------------------------------------------------------


# --------------------------------------------------------------------------------------
# Unsetup (reverse)
# --------------------------------------------------------------------------------------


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


# ------------------------------------------------------------------ the rows' strips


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


# ------------------------------------------------------------------ the rows' plan lines


# ------------------------------------------------------------------ the table


# ------------------------------------------------------------------ what is left behind


