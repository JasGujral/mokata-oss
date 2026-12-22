"""The READ tools' shared parameter types and result helpers — every parameter a model sees is `Annotated[T, Field(...)]` (its
description reaches `tools/list`); a closed set is a `Literal` (FastMCP emits an `enum`).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.

Split out of `mcp/tools_read.py` (0.0.32 SPLIT).
"""

from __future__ import annotations

from typing import Annotated, Any, Dict, Literal
from ..knowledge import QUERY_KINDS
from .tool_annotations import Field

# MCP-R.D1d — the allowed `kind` values of the `query` tool, grounded on the router it feeds:
# `knowledge.layer.run_query` handles `semantic` itself and delegates every other kind to the
# backends, all three of which reject anything outside `QUERY_KINDS`. Composed here (rather than
# hard-coded) so a new structural kind added to the graph layer is accepted by the tool for free.
QUERY_TOOL_KINDS = tuple(QUERY_KINDS) + ("semantic",)

# 0.0.28 I2 — the shared parameter types. Every parameter a model sees is `Annotated[T, Field(...)]`
# (its description reaches `tools/list`); a closed set is a `Literal` (FastMCP emits an `enum`).
# The set a Literal names is the set the body validates against — `_QueryKind` is DERIVED from
# `QUERY_TOOL_KINDS` so a new structural kind reaches the schema for free.
_Path = Annotated[str, Field(description="Repo root the tool operates on (default: the server's "
                                         "working directory).")]
_Format = Annotated[Literal["concise", "detailed"], Field(
    description="`concise` (default) returns the structured answer; `detailed` adds the rendered "
                "text view.")]
_Run = Annotated[str, Field(description="Run id to act on (default: the active or most recent "
                                        "run).")]
_Limit = Annotated[int, Field(description="Page size; 0 returns everything (default 50).")]
_Offset = Annotated[int, Field(description="How many entries to skip before this page (default 0).")]
_QueryKind = Literal[QUERY_TOOL_KINDS]  # type: ignore[valid-type]
_MemoryTier = Literal["persistent", "decision", "episodic"]
_Stage = Literal["brainstorm", "spec", "develop", "review", "ship"]   # == progress.STAGE_BADGE_STAGES
_Landing = Literal["merged", "pr", "kept", "discarded"]               # == progress_events.LANDINGS


def _empty_says(resp: Dict[str, Any], list_key: str, message: str) -> Dict[str, Any]:
    """AXI-OUT (3) — an EMPTY list says why, so "0 results" never reads like a broken read.
    Non-empty results are untouched."""
    if not resp.get(list_key) and "message" not in resp:
        resp["message"] = message
    return resp


def _with_degrade(store: Any, resp: Dict[str, Any]) -> Dict[str, Any]:
    """CM.S2 (C-2) — attach the explicit degraded marker when a team-mode read was served from
    the LOCAL fallback, so an MCP consumer is never handed local state dressed as team state.
    The marker names the resolved env-var NAME + failure class, NEVER the DSN value. A healthy /
    local read carries no marker (byte-identical response)."""
    notice = store.degrade_notice
    if notice is not None:
        resp["degraded"] = notice.to_dict()
    # CM.S4 (C-4) — the structured local-only backlog field: the count of approved-but-unflushed
    # team writes (+ oldest age + last-failure class). Computed from the SAME routing verdict as
    # the degrade marker (store.read_routing) so the two always agree. Absent when nothing is
    # pending / in local mode (byte-identical response). Never carries a DSN value / memory content.
    ps = getattr(store, "pending_status", None)
    if ps is not None:
        resp["pending"] = ps.to_dict()
    return resp
