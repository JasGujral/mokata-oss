"""Shared imports + helpers for the cli_commands package.

This module is a re-export hub: the symbols below are imported for the command
modules (`from ._common import ...`), not used here — hence the explicit __all__.
"""
from __future__ import annotations

import argparse
import os
import sys
from typing import Any, Dict, List, Optional

from .. import __version__
from ..bootstrap import build_bootstrap
from ..brainstorm import ground, load_approved_approach, render_launch
from ..config import ConfigError, Surface
from .. import config_cmd
# Stage 3d.1: the mcp_admin ↔ harness_setup cycle is broken (shared pieces extracted to
# harness_paths), so this import — previously lazy inside `_cmd_mcp_status` — is now top-level.
from .. import mcp_admin
from ..crossplat import current_user as _current_user
from ..detect import Detector
from ..init import init_repo, plan_init, render_plan
from ..notify import announce_prompt
from ..prompt import confirmed, decline_notice, read_yes_no
from .. import MOKATA_DIR
from ..adapters import (
    AdapterContract,
    MCPRegistry,
    negotiate,
    overlapping_capabilities,
)
from ..brainstorm import PIPELINE_PHASES
from ..compose import SuggestionContext, plan_chain, suggest
from ..execmode import (
    PARALLEL,
    SEQUENTIAL,
    ExecutionChoice,
    resolve_execution_choice,
)
from ..govern import (
    AuditLedger,
    BudgetReport,
    budget_statusline,
    diagnose,
    load_rules,
    plan_reset,
    reset_state,
    validate_caps,
    WriteGate,
    WriteRequest,
)
from ..harness import HARNESS_CAPABILITIES, claude_code_harness
from ..share import SHARE_FILENAME, apply_manifest, export_manifest, load_shared
from ..knowledge import QUERY_KINDS, KnowledgeIndex, KnowledgeLayer, lat_check
from ..manifest import ManifestError
from ..memory import MemoryStore
from ..engine import preview_pipeline
from ..pipeline import ENTRY_PHASES, PhaseError, plan_entry, render_entry
from ..playbook import run_playbook
from ..skills import SKILL_NAMES, SkillNotFound, get_skill, list_skills, render_skill
from ..profiles import DEFAULT_PROFILE, TOOL_CATALOG, profile_names
from ..harness_setup import HARNESSES, SCOPES, SetupError, plan_setup, render_setup_plan
from ..harness_apply import setup_harness, unsetup_harness


#: The attribute a top-level parser carries its routing declaration on. `mokata.catalog` reads it
#: from `cli.build_parser()`; a top-level command registered without `add_command` has none, and
#: the catalog's build refuses it (H3: every command is a unit with a group).
UNIT_ATTR = "mokata_unit"


def add_command(sub, name: str, *, group: str, help: str, engage: Optional[str] = None,
                not_: Optional[str] = None, signals: Optional[str] = None,
                neighbour: Optional[str] = None, aliases=(), **argparse_kw):
    """Register ONE top-level command and declare its routing keys at the source.

    `help` is the command's `for` line (what `mokata --help` prints under its group). A command
    with a skill/slash twin of the same name passes no `engage`/`not_`: the twin's front matter is
    the one home of its routing text. `signals` is `phase=a,b; files=glob,glob; state=x|y`.
    `aliases` are extra names `catalog.resolve` accepts; they are never argparse aliases."""
    p = sub.add_parser(name, help=help, **argparse_kw)
    setattr(p, UNIT_ATTR, {
        "group": group, "help": help, "engage": engage, "not": not_, "signals": signals,
        "neighbour": neighbour, "aliases": tuple(aliases),
        "source": sys._getframe(1).f_globals.get("__name__", ""),
    })
    return p


def _load_surface(root: str) -> Surface:
    try:
        return Surface.load(root)
    except (ConfigError, ManifestError) as exc:
        # AXI-OUT (7) — the agent-facing error, which already names its fix (`mokata init`, or the
        # main-checkout repair), goes to STDOUT where the caller reads results; stderr is reserved
        # for diagnostics. Exit stays 1.
        print(f"error: {exc}")
        raise SystemExit(1)


# Stage 71a — review scoping for the SHARED backends (memory / audit / sessions). A shared DSN can
# host many projects; review DEFAULTS to the current project, with `--all` / `--project` escapes.
_SCOPE_CURRENT = object()          # the default: the current project only


def _review_scope(args: argparse.Namespace):
    """Resolve --all / --project into a scope: `ALL_PROJECTS` (span all), a specific project id, or
    the `_SCOPE_CURRENT` sentinel (the default — the current project)."""
    from ..project import ALL_PROJECTS
    if getattr(args, "all", False):
        return ALL_PROJECTS
    proj = getattr(args, "project", None)
    if proj:
        return proj
    return _SCOPE_CURRENT


def _backend_projects(obj: Any) -> Optional[List[str]]:
    """The distinct project keys a shared backend/transport reports, or None when there IS no
    cross-project space to report (a local, per-repo backend). RAISES when a shared backend was
    reachable at construct time and its QUERY then failed — see below.

    D5 — this used to swallow that query failure into the SAME `None`, and `None` already MEANT
    something else. Two very different facts collapsed into one word, and every caller read the
    word as the FIRST one:

        audit   → "audit: 0 project(s) on the shared team log"
        session → "session: 0 project(s) with bundles on the shared backend"
        memory  → "memory backend: postgres — local/per-repo (single project: X)"

    Three commands, three lies: an unreachable shared Postgres rendered as an EMPTY one, and (worst)
    as a backend that isn't shared at all. The driver error is now allowed to propagate so each
    caller degrades with a NAMED reason instead of inventing an answer. The `getattr` check above
    still returns None for its one honest meaning — a backend with no `list_projects` genuinely has
    no cross-project space."""
    fn = getattr(obj, "list_projects", None)
    if fn is None:
        return None
    return fn()


def _cli_ask(question: str, default: str) -> str:
    # Stage 1b (E8/P2) — fail closed on a non-interactive stdin. When stdin isn't a TTY
    # (CI, piped, closed), never call input() blindly: take the safe default and log to
    # stderr so the decision is visible, not silent.
    if not sys.stdin.isatty():
        print(f"execution: stdin is not a TTY — defaulting to '{default}' without "
              f"prompting.", file=sys.stderr)
        return default
    # Lane F — the execution-mode ask blocks a human on a free-text answer; announced after the
    # TTY guard, like every other blocking read in the package.
    announce_prompt()
    try:
        return input(f"{question} [{default}] ").strip() or default
    except (EOFError, OSError):
        return default


def _profile_for(path: str) -> str:
    """The project profile if initialized, else a friendly placeholder. Never raises."""
    try:
        if Surface.is_initialized(path):
            return Surface.load(path).manifest.profile
    # D5 — the set `_load_surface` (above) already names for exactly this call, plus the OSError a
    # read of the manifest can raise. Narrowed from `Exception` so an AttributeError/TypeError bug
    # in the config layer surfaces instead of masquerading as "(not initialized)".
    except (ConfigError, ManifestError, OSError):
        pass
    return "(not initialized)"


def _ledger_for(path: str):
    """The audit ledger if the repo is initialized, else None (degrade-clean)."""
    try:
        if Surface.is_initialized(path):
            return AuditLedger.from_mokata_dir(Surface.load(path).mokata_dir)
    except (ConfigError, ManifestError, OSError):     # D5 — same set as `_load_surface`; see above
        pass
    return None


__all__ = [
    "argparse",
    "os",
    "sys",
    "Any",
    "Dict",
    "List",
    "Optional",
    "__version__",
    "build_bootstrap",
    "ground",
    "load_approved_approach",
    "render_launch",
    "ConfigError",
    "Surface",
    "config_cmd",
    "mcp_admin",
    "_current_user",
    "Detector",
    "init_repo",
    "plan_init",
    "render_plan",
    "read_yes_no",
    "confirmed",
    "decline_notice",
    "MOKATA_DIR",
    "AdapterContract",
    "MCPRegistry",
    "negotiate",
    "overlapping_capabilities",
    "PIPELINE_PHASES",
    "SuggestionContext",
    "plan_chain",
    "suggest",
    "PARALLEL",
    "SEQUENTIAL",
    "ExecutionChoice",
    "resolve_execution_choice",
    "AuditLedger",
    "BudgetReport",
    "budget_statusline",
    "diagnose",
    "load_rules",
    "plan_reset",
    "reset_state",
    "validate_caps",
    "WriteGate",
    "WriteRequest",
    "HARNESS_CAPABILITIES",
    "claude_code_harness",
    "SHARE_FILENAME",
    "apply_manifest",
    "export_manifest",
    "load_shared",
    "QUERY_KINDS",
    "KnowledgeIndex",
    "KnowledgeLayer",
    "lat_check",
    "ManifestError",
    "MemoryStore",
    "preview_pipeline",
    "ENTRY_PHASES",
    "PhaseError",
    "plan_entry",
    "render_entry",
    "run_playbook",
    "SKILL_NAMES",
    "SkillNotFound",
    "get_skill",
    "list_skills",
    "render_skill",
    "DEFAULT_PROFILE",
    "TOOL_CATALOG",
    "profile_names",
    "HARNESSES",
    "SCOPES",
    "SetupError",
    "plan_setup",
    "render_setup_plan",
    "setup_harness",
    "unsetup_harness",
    "_load_surface",
    "_SCOPE_CURRENT",
    "_review_scope",
    "_backend_projects",
    "_cli_ask",
    "_profile_for",
    "_ledger_for",
    "add_command",
    "UNIT_ATTR",
]
