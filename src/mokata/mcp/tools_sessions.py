"""READ tools — sessions, session windows, worktrees, session save, plans, the session list, `config_get` and
`export_preview`.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.

Split out of `mcp/tools_read.py` (0.0.32 SPLIT).
"""

from __future__ import annotations
from ..swallow import swallowed

import os
from typing import Annotated, Any, Dict, List, Optional
from .. import MOKATA_DIR
from ..deprecation import RemovedChannelError
from .pagination import DEFAULT_PAGE_LIMIT, paginate
from .registry import _surface, _tool
from .tool_annotations import Field
from .validation import ValidationError
from ..plugin_runtime import localize_commands
from .tool_common import _Limit, _Offset, _Path, _empty_says

__all__ = [
    "sessions",
    "session_list",
    "session_windows",
    "worktree_list",
    "session_save",
    "config_get",
    "export_preview",
    "plan_list",
    "plan_show",
]

@_tool("sessions", "read")
def sessions(path: _Path = ".", limit: _Limit = DEFAULT_PAGE_LIMIT,
             offset: _Offset = 0) -> Dict[str, Any]:
    """List past and active pipeline runs: id, phases passed and the resume point.

Read-only, paged from the start. Continue a run with the /mokata:resume slash.

Returns: `sessions`, `count` (this page), `total`, `has_more`, `next_offset`; `message` when empty.
Errors: none expected; a negative `limit` or `offset` is clamped.
    """
    from ..progress import list_sessions
    rows = list_sessions(_surface(path).state)
    return _empty_says(paginate([{"run_id": s.run_id, "done": s.done, "total": s.total,
                                  "complete": s.complete, "active": s.active,
                                  "resume_phase": s.resume_phase, "last_passed": s.last_passed}
                                 for s in rows], key="sessions", limit=limit, offset=offset),
                       "sessions", localize_commands("no runs in this repo yet — `/mokata:brainstorm` starts one.", _surface(path).root))


# MS.S2 — each Claude Code window is its own MCP process; the caller's own window self-registers
# (transient registry upkeep, ungated) and stale (dead-pid) windows are pruned lazily. WT.S1 — a
# one-time human-gated worktree offer when a live sibling is on this repo (data, never an action).
@_tool("session_windows", "read", group="sessions")
def session_windows(path: _Path = ".", limit: _Limit = DEFAULT_PAGE_LIMIT,
                    offset: _Offset = 0) -> Dict[str, Any]:
    """List the live Claude Code windows on this repo: short id, start time, alive or stale, and pipeline phase.

Read-only apart from registering the calling window. Different from `sessions` (pipeline runs) and
`session_list` (shareable bundles).

Returns: `windows`, `count`, `total`, `has_more`, `next_offset`, and an optional `offer`.
Errors: none expected; a negative `limit` or `offset` is clamped.
    """
    from .. import session_registry as SR
    from ..repo_identity import worktree_label
    surface = _surface(path)
    try:
        SR.touch(surface)                    # self-register (transient registry upkeep, ungated)
    except Exception:
        # (iv) SUPPRESS-OK: `touch` is WRITE-side upkeep (self-registering this window) inside a READ
        # tool. Failing to register affects only whether THIS window appears in a list the caller is
        # about to be shown — it cannot corrupt or hide another window's row, and the listing below
        # is unaffected. Broad because the registry spans PID probing + transient-file IO across
        # three OSes, and a listing must never die because a registry write did.
        swallowed()
        pass                                 # degrade-clean: listing must never fail on upkeep
    rows = SR.list_sessions(surface)
    result: Dict[str, Any] = paginate(
        [{"session_id": r.session_id, "short_id": r.short_id,
          "started": r.started_at, "last_seen": r.last_seen,
          "alive": r.alive, "phase": r.phase,
          "worktree": worktree_label(r.repo_root) if r.repo_root else "main",
          "branch": r.branch,                # WT.S4 — the run↔worktree binding, same as the CLI
          "scope": r.scope} for r in rows],
        key="windows", limit=limit, offset=offset)
    # WT.S1 — a ONE-TIME human-gated worktree offer when a live sibling is on this repo (data, not
    # an action; never creates anything). Degrade-clean.
    try:
        from .. import session_worktree as SW
        offer = SW.offer_text_once(surface, rows=rows)
        if offer:
            result["offer"] = offer
    except Exception:
        # (iv) SUPPRESS-OK: a ONE-TIME, purely ADDITIVE offer (data, never an action — it creates
        # nothing). Its absence removes a suggestion, not a capability or a warning: the window
        # listing above is complete either way. Broad because the callee spans git-worktree probing
        # + a once-only marker file, and a suggestion must never break a listing.
        swallowed()
        pass
    return result


# WT-LIST (FR-WT-1). Read-only END TO END: creates/removes nothing, does NOT `git worktree prune`, and
# registers no session (unlike `session_windows`). `unknown` is never reported as `no-session`.
@_tool("worktree_list", "read", group="sessions")
def worktree_list(path: _Path = ".") -> Dict[str, Any]:
    """List this repo's git worktrees, each joined to the mokata session that owns its branch, with a staleness verdict.

Verdicts: main, active, merged, idle, no-session, unknown (session registry unreadable). Read-only;
creates and removes nothing.

Returns: the worktree rows, `empty: true` when only the main checkout exists, and a rendered `message`.
Errors: none expected.
    """
    from ..worktree_list import build_worktree_report
    return build_worktree_report(_surface(path)).to_dict()


# SS.S0 — UNGATED by design (a local save is the user's own transient state, P2-exempt; the human gate
# sits at the SHARE boundary, `session_push`). Writes what the resume stack reads: `brainstorm_progress`
# (+ `approved_approach`) + the run checkpoint, atomically under this window's MS.S2 scope.
def _save_loss_message(res: Any) -> str:
    """0.0.29 lane G (#83) — what a `session_save` that did not fully land says (the shared
    `session_save.loss_message`, with this tool's own retry road)."""
    from ..session_save import loss_message
    return loss_message(res, "Re-call `session_save` with the same session")


# SS.S1 — routes through `SessionFlow` (the one production seam); degrade-clean, a persist failure warns
# once and returns a degraded marker. SS.S2 — `turn=True` is a per-turn brainstorm-only autosave via
# `SessionFlow.turn()`; `passed`/`run_id` are ignored on that path. RUN-REG — `register=True` registers
# the run (writes `pipeline_run__<rid>` if absent) as the brainstorm protocol's first step; idempotent.
# 0.0.24 (OSS #82/#83) — the degraded result names the exception TYPE and errno, never its text.
@_tool("session_save", "read", group="sessions")
def session_save(path: _Path = ".",
                 brainstorm: Annotated[Optional[Dict[str, Any]], Field(
                     description="The brainstorm session as a dict (`BrainstormSession.to_dict()`); "
                                 "default: none.")] = None,
                 passed: Annotated[Optional[List[str]], Field(
                     description="Pipeline phases the run has passed (default: none).")] = None,
                 run_id: Annotated[str, Field(description="Run id to save under (default: the "
                                              "current run).")] = "",
                 turn: Annotated[bool, Field(description="Autosave one brainstorm turn only: a "
                                             "single atomic write (default false).")] = False,
                 register: Annotated[bool, Field(description="Register this run first if it is not "
                                                 "yet tracked (default false).")] = False
                 ) -> Dict[str, Any]:
    """Snapshot this session's in-flight brainstorm and run state so an interrupted session can be resumed.

Saves locally with no approval (your own transient state); sharing goes through `session_push`, which stages a proposal.
Call it at each milestone, and with `turn=true` after each answer. `register=true` starts
tracking the run. A write that did not land answers `ok: false`.

Returns: keys and counts saved (never content), `registered` when set; on a loss `failed`,
`approval_persisted`, the remedy.
Errors: refused (invalid_input) for arguments of the wrong type.
    """
    from ..session_flow import SessionFlow
    surface = _surface(path)
    flow = SessionFlow(surface)
    # RUN-REG — `register=True` is the brainstorm protocol's FIRST step: it REGISTERS this run (a
    # `pipeline_run__<rid>` checkpoint) so conversational execution cannot silently bypass tracking.
    # Rides the existing write path, idempotent, and never resets a run already past its first gate.
    registered = None
    if register:
        from ..session_save import register_run
        registered = register_run(surface, run_id=run_id or None)
    if turn:
        res = flow.turn(brainstorm or {})
    else:
        res = flow.checkpoint(
            brainstorm=brainstorm, passed=passed, run_id=run_id or None, moment="session_save")
    if res is None:
        # 0.0.29 lane G (#83) — raised before any write: NOTHING was saved, and the answer says so.
        from ..session_save import failure_summary
        err = getattr(flow, "last_error", None)
        what = failure_summary(err) if err is not None else "unknown"
        if isinstance(err, OSError):
            remedy = ("Re-call `session_save` with the same session; if it fails again, `mokata "
                      "doctor` names the state directory's problem")
        else:
            remedy = "the session as sent could not be read; fix it and call `session_save` again"
        # `empty` unknown, never `true`: nothing was saved, and what is on disk was not read.
        out = {"ok": False, "status": "degraded", "empty": None, "error": what,
               "message": f"nothing was saved ({what}) — {remedy}"}
        if registered:
            out["registered"] = registered
        return out
    out = res.to_dict()
    if res.failed:
        out["message"] = _save_loss_message(res)
    if registered:
        out["registered"] = registered
    return out


# Stage 6p — plan files written at approach approval; `mokata plan export` makes an editable copy.
@_tool("plan_list", "read", group="pipeline")
def plan_list(path: _Path = ".") -> Dict[str, Any]:
    """List the saved brainstorm plan files in `.mokata/plans/`, written when an approach is approved.

Read-only. Use `mokata plan export` to keep an editable, committable copy.

Returns: `plans` (slugs), `count`, and a `message` when empty.
Errors: none expected.
    """
    from .. import plans as P
    slugs = P.list_plans(_surface(path).plans_dir)
    return _empty_says({"count": len(slugs), "plans": slugs}, "plans",
                       "no saved plans — `mokata playbook` writes a plan file when a brainstorm approach is "
                       "approved.")


# Stage 6p. An unresolvable slug is reported as `found: false`, not refused: the message names the choices.
@_tool("plan_show", "read", group="pipeline")
def plan_show(path: _Path = ".",
              slug: Annotated[str, Field(description="Plan slug from `plan_list` (default: the "
                                         "only saved plan).")] = "") -> Dict[str, Any]:
    """Print one saved brainstorm plan, the design write-up.

With no `slug` it picks the sole saved plan; when several exist it lists them so you can choose.
Read-only.

Returns: `found`, `slug`, `content`; or `found: false` with a `message`.
Errors: none; an unknown or ambiguous plan comes back as `found: false`.
    """
    from .. import plans as P
    plans_dir = _surface(path).plans_dir
    try:
        resolved = P.resolve_slug(plans_dir, slug or None)
    except P.PlanError as exc:
        return {"found": False, "message": str(exc)}
    content = P.read_plan(plans_dir, resolved)
    if content is None:
        return {"found": False, "message": f"no saved plan '{resolved}'"}
    return {"found": True, "slug": resolved, "content": content}


# Stage 55a/55b. `transport` is deliberately a free string, not a Literal: besides local/postgres the
# body answers a REMOVED kind with `status: "removed"` and its record (never "unavailable", which would
# invite a retry that cannot work, §7g), and an unknown one with `status: "unavailable"`. Bundles
# stranded in a removed channel's store are reported in `removed_channel`, whether or not the page is
# empty.
@_tool("session_list", "read", group="sessions")
def session_list(path: _Path = ".",
                 transport: Annotated[str, Field(description="Scope to one transport: `local` or "
                                                 "`postgres` (default: local, plus shared when "
                                                 "configured).")] = "",
                 limit: _Limit = DEFAULT_PAGE_LIMIT, offset: _Offset = 0) -> Dict[str, Any]:
    """List the tagged, shareable session bundles: tag, author, resume point and transport.

Read-only, paged. With no `transport` it spans local plus shared Postgres when configured. An
unavailable remote is skipped cleanly; a removed one answers `status: "removed"`. Pushing, pulling
and renaming go through `session_push`, `session_pull` and `session_name`, which stage proposals.

Returns: `bundles`, `count`, `total`, `has_more`, `next_offset`, optional `removed_channel`.
Errors: none expected; a negative `limit` or `offset` is clamped.
    """
    from .. import session_bundle as SB
    from .. import session_transport as STX
    if transport:
        try:
            transports = [STX.make_transport(transport, path)]
        except STX.SessionTransportUnavailable as exc:
            return {"count": 0, "bundles": [], "transport": transport,
                    "status": "unavailable", "message": str(exc)}
        except RemovedChannelError as exc:
            # A REMOVED kind is not an unavailable one, and the two must not share a status:
            # "unavailable" invites a retry with a DSN exported, which will never work for a
            # transport that no longer exists (§7g).
            return {"count": 0, "bundles": [], "transport": transport,
                    "status": "removed", "message": str(exc)}
    else:
        # The removed vault leg is gone; a repo that still holds bundles there is TOLD so rather
        # than silently listed short (see `cli_commands/collab.py`'s note).
        transports = [STX.LocalTransport(path)]
        if STX.resolve_pg_dsn(root=path):
            try:
                transports.append(STX.make_transport("postgres", path))
            except STX.SessionTransportUnavailable:
                pass
    infos = SB.list_session_bundles_across(path, transports)
    result = paginate([{"tag": i.tag, "author": i.author, "created": i.created,
                        "source": i.source, "run_id": i.run_id,
                        "resume_phase": i.resume_phase, "done": i.done, "total": i.total,
                        "transport": i.transport}
                       for i in infos], key="bundles", limit=limit, offset=offset)
    # Same fact the CLI prints, in the shape this surface speaks. A model that reads a short list
    # and reports "you have no sessions" is the empty-store defect with a narrator — and it is
    # attached whether or not the page is empty, because a repo with one local bundle and nine
    # stranded ones is exactly the case an is-it-empty guard would miss.
    stranded = STX.removed_bundle_tags("vault", path)
    if stranded:
        from .. import deprecation
        result["removed_channel"] = {
            "channel": "vault", "stranded": len(stranded),
            "message": deprecation.removal_answer("vault", path, True)}
    return _empty_says(result, "bundles", "no session bundles on this transport — "
                                          "`mokata session save` writes one.")


# Stage 24A. The write counterpart is the gated `config_set`. An unreadable manifest propagates to the front door as a mokata-side error.
@_tool("config_get", "read", group="setup")
def config_get(path: _Path = ".", *,
               key: Annotated[str, Field(description="Dotted key in the manifest, e.g. "
                                         "`tools.sqlite.config.path`.")]) -> Dict[str, Any]:
    """Read one dotted key from the committed manifest, e.g. `tools.sqlite.config.path`.

Read-only. The counterpart that changes a value is `config_set`, which stages a proposal.

Returns: `found`, `key`, `value` (null when not found).
Errors: refused (invalid_input) for an empty `key`; fails if the repo is not initialized (`mokata init`).
    """
    from .. import config_cmd
    if not [p for p in (key or "").split(".") if p]:
        raise ValidationError("key", "is required: a non-empty dotted path")
    _surface(path)      # an uninitialized repo is refused with `mokata init`, never an error
    found, val = config_cmd.config_get(path, key)
    return {"found": found, "key": key, "value": val if found else None}


# J3 shareable stack export; `export_stack` is the gated write.
@_tool("export_preview", "read", group="team")
def export_preview(path: _Path = ".",
                   file: Annotated[str, Field(description="Destination file to preview "
                                              "(default: the standard share file in `.mokata`)."
                                              )] = "") -> Dict[str, Any]:
    """Preview the shareable stack export: the profile, capabilities and tools that would be written, and where.

Writes nothing. Use `export_stack`, which stages a proposal, to write it.

Returns: `dest`, `profile`, `capabilities` (count), `tools` (count), `preview` (the JSON).
Errors: fails if `path` is not a mokata repo.
    """
    from ..manifest import Manifest
    from ..share import SHARE_FILENAME, export_manifest
    data = export_manifest(_surface(path))      # dest=None → returns data, writes nothing
    dest = file or os.path.join(path, MOKATA_DIR, SHARE_FILENAME)
    return {"dest": dest, "profile": data.get("profile"),
            "capabilities": len(data.get("capabilities", {}) or {}),
            "tools": len(data.get("tools", {}) or {}),
            "preview": Manifest.from_dict(data).to_json()}
