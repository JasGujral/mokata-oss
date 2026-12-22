"""R4 (0.0.31) — MCP tiers: a tier is a LISTING, never a removal.

Every registry tool stays registered and callable. What changes is the protocol `tools/list` a
client sees first: the CORE tier, plus any group a `tools_load` call has added since. The Python
`FastMCP.list_tools()` and the tool manager keep the whole registry.

CORE IS DERIVED, never typed (D28). It is the union of
  (a) every registry tool a shipped SKILL body names outside a fenced block — as `` `name` ``,
      `` `name( ``, ``mcp__<server>__name`` or "name tool" — because the model is told to call it,
      and a read-only subagent must never need `tools_load` to follow its brief. A command template
      (a human typed the command) never makes a tool core: each one that names a tool outside the
      core loads that tool's group first (`commands_not_loading`, graded by test) — 0.0.32 R2;
  (b) S2/S3's `explain_bundle`, `explain_save`, `review_record`, `review_status`;
  (c) the MCP twins of J2's start-here commands;
  (d) `harness_cert.PROBE_TOOLS` (certification's own first calls), `suggest` and `tools_load`.
A body that calls `tools_load("<group>")` may name that group's tools without making them core:
the only way core shrinks, measured rather than typed.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Annotated, Any, Dict, Iterable, List, Optional, Set

from .registry import _tool
from .tool_annotations import Field

#: S2/S3's four (named by the note, not derivable from a body yet: S2/S3 write those bodies).
REVIEW_PAGE_TOOLS = ("explain_bundle", "explain_save", "review_record", "review_status")
ROUTER_TOOLS = ("suggest", "tools_load")
ALL = "all"

_FENCE = re.compile(r"^```.*?^```", re.S | re.M)
_LOAD = re.compile(r"tools_load\(\s*[\"']([a-z]+)[\"']\s*\)")
#: Groups a `tools_load` call has added in THIS server process (one process serves one client).
_LOADED: Set[str] = set()


def _bodies(pkg: Path) -> List[Path]:
    files = sorted((pkg / "skills").rglob("*.md")) if (pkg / "skills").is_dir() else []
    cd = pkg / "templates" / "commands"
    return files + (sorted(cd.glob("*.md")) if cd.is_dir() else [])


def named_in_bodies(pkg: Path, tools: Iterable[Any], groups: Dict[str, str]) -> Dict[str, List[str]]:
    """tool -> the shipped .md files that name it outside a fence (and outside a group the file
    itself loads with `tools_load`)."""
    names = sorted({t.name for t in tools})
    pats = {n: re.compile(r"(`%s`|`%s\(|mcp__[a-z_]*__%s\b|\b%s tool\b)" % ((re.escape(n),) * 4))
            for n in names}
    out: Dict[str, List[str]] = {}
    for f in _bodies(pkg):
        text = _FENCE.sub("", f.read_text(encoding="utf-8"))
        loads = set(_LOAD.findall(text))
        for n in names:
            if groups.get(n) in loads:
                continue
            if pats[n].search(text):
                # `f` came from walking `pkg` itself: its first parts ARE pkg's, so the name is the
                # rest (a label for the listing, never a containment decision).
                out.setdefault(n, []).append("/".join(f.parts[len(pkg.parts):]))
    return out


def commands_not_loading(pkg: Path, tools: Iterable[Any], groups: Dict[str, str],
                         core: Iterable[str]) -> List[str]:
    """`<template>: <tool>` for every command template that names a tool outside `core` without
    calling `tools_load` for THAT tool's group (the listing a typed command must not depend on)."""
    core = set(core)
    names = sorted({t.name for t in tools})
    out: List[str] = []
    for f in _bodies(pkg):
        if "templates" not in f.parts:
            continue
        text = _FENCE.sub("", f.read_text(encoding="utf-8"))
        loads = set(_LOAD.findall(text))
        for n in names:
            if n in core or groups.get(n) in loads:
                continue
            if re.search(r"(`%s`|`%s\(|mcp__[a-z_]*__%s\b|\b%s tool\b)" % ((re.escape(n),) * 4), text):
                out.append("%s: %s" % (f.name, n))
    return out


def derive_core(pkg: Path, *, tools: Iterable[Any], units: Dict[str, Dict[str, Any]]) -> List[str]:
    from ..catalog import START_HERE
    from ..harness_cert import PROBE_TOOLS
    tools = list(tools)
    have = {t.name for t in tools}
    groups = {t.name: units[t.name.replace("_", "-")]["group"] for t in tools}
    core = {n for n, files in named_in_bodies(pkg, tools, groups).items()
            if any(f.startswith("skills/") for f in files)}
    core |= set(REVIEW_PAGE_TOOLS) | set(PROBE_TOOLS) | set(ROUTER_TOOLS)
    core |= {n for n in START_HERE if n in have}
    return sorted(core & have)


def core_tool_names(cat: Optional[Dict[str, Any]] = None) -> List[str]:
    from .. import catalog
    cat = cat or catalog.load()
    return sorted(n for n, t in cat["mcp"].items() if t["tier"] == "core")


def listed_tools(cat: Optional[Dict[str, Any]] = None) -> List[str]:
    """The protocol `tools/list` right now: core ∪ every tool of a loaded group."""
    from .. import catalog
    cat = cat or catalog.load()
    every = ALL in _LOADED
    return sorted(n for n, t in cat["mcp"].items()
                  if t["tier"] == "core" or every or t["group"] in _LOADED)


def reset_loaded() -> None:
    """Back to the first listing (a new server process starts here; tests call it)."""
    _LOADED.clear()


_Group = Annotated[str, Field(description="A command group (setup, pipeline, sessions, knowledge, "
                                          "governance, team, status, discovery, maintainer) or "
                                          "\"all\".")]


@_tool("tools_load", "read", group="discovery")
def tools_load(path: Annotated[str, Field(description="Repo root (unused; default: the server's "
                                                      "working directory).")] = ".",
               group: _Group = ALL) -> Dict[str, Any]:
    """Add a group of mokata tools to this session's tool listing (or every tool, with "all").

Every mokata tool is always callable by name; the first listing shows the core set so it stays
small. Call this when you need a tool that is not listed. The client is told the listing changed.

Returns: `loaded` (the groups now listed), `added` (tool names newly listed) and `listed` (count).
Errors: refused (invalid_input) for an unknown group.
    """
    from .. import catalog
    from .validation import validate_enum
    validate_enum(group, tuple(catalog.GROUPS) + (ALL,), "group")
    before = set(listed_tools())
    _LOADED.add(group)
    after = listed_tools()
    return {"loaded": sorted(_LOADED), "added": sorted(set(after) - before), "listed": len(after)}
