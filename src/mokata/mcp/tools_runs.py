"""READ tools — the vault and stack lookups, `consolidate_proposals`, and the run's in-harness stage tools
(`progress_mark`, `run_finish`, `working_set`).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.

Split out of `mcp/tools_read.py` (0.0.32 SPLIT).
"""

from __future__ import annotations
from ..swallow import swallowed

from typing import Annotated, Any, Dict
from ..govern import AuditLedger
from ..memory import MemoryStore
from .pagination import DEFAULT_PAGE_LIMIT, paginate
from .registry import _surface, _tool
from .tool_annotations import Field
from .validation import ValidationError, validate_enum
from .tool_common import _Landing, _Limit, _Offset, _Path, _Stage, _with_degrade
from . import tool_common

__all__ = [
    "consolidate_proposals",
    "progress_mark",
    "run_finish",
    "working_set",
    "vault_list",
    "vault_search",
    "stacks_list",
    "stacks_search",
    "stacks_show",
]

# --------------------------------------------------------------------------------------
# Vault READ tools — list/search/pull are safe reads over the team design vault.
# --------------------------------------------------------------------------------------
@_tool("vault_list", "read", group="team")
def vault_list(path: _Path = ".", limit: _Limit = DEFAULT_PAGE_LIMIT,
               offset: _Offset = 0) -> Dict[str, Any]:
    """List the team design vault's entries (brainstorm and spec artifacts): name, kind, author, date.

Read-only, paged from the start of the name-sorted listing.

Returns: `entries`, `count` (this page), `total`, `has_more`, `next_offset`.
Errors: none expected; a negative `limit` or `offset` is clamped.
    """
    from ..vault import vault_list as _list
    entries = _list(path)
    return paginate([{"name": e.name, "kind": e.kind, "title": e.title,
                      "author": e.author, "version": e.version,
                      "updated_at": e.updated_at} for e in entries],
                    key="entries", limit=limit, offset=offset)


@_tool("vault_search", "read", group="team")
def vault_search(path: _Path = ".", *,
                 query: Annotated[str, Field(description="Text to look for in names, titles and "
                                             "bodies.")],
                 limit: _Limit = DEFAULT_PAGE_LIMIT, offset: _Offset = 0) -> Dict[str, Any]:
    """Search the design vault by name, title or body (lexical), best match first.

Read-only, paged down the ranking.

Returns: `hits` (name, kind, title, score, author), `count`, `total`, `has_more`, `next_offset`.
Errors: refused (invalid_input) for an empty `query`.
    """
    from ..vault import vault_search as _search
    if not (query or "").strip():
        raise ValidationError("query", "is required: the text to search for")
    hits = _search(path, query)
    return paginate([{"name": h.entry.name, "kind": h.entry.kind, "title": h.entry.title,
                      "score": round(h.score, 4), "author": h.entry.author,
                      "updated_at": h.entry.updated_at} for h in hits],
                    key="hits", limit=limit, offset=offset)


# --------------------------------------------------------------------------------------
# Stage 70 — community stacks READ tools (list/search/show). install = the gated adopt path.
# NO hosted marketplace: publish is over git/the vault; the index is a reviewable index.json.
# --------------------------------------------------------------------------------------
# Stage 70 — NO hosted marketplace: reads a versioned index.json. 0.0.25 Lane D `detected` is suggest-only. A StackError propagates as a mokata-side error.
@_tool("stacks_list", "read", group="team")
def stacks_list(path: _Path = ".",
                source: Annotated[str, Field(description="Catalog to read: a git-org or vault directory, or an "
                                         "index.json (default: the bundled curated index).")] = "",
                limit: _Limit = DEFAULT_PAGE_LIMIT, offset: _Offset = 0) -> Dict[str, Any]:
    """List the curated community stack catalog (per-framework governed stacks).

Read-only, paged from the start of the name-sorted catalog. There is no hosted marketplace: it reads
a versioned `index.json`. `detected` lists starter stacks this repo looks like; nothing is installed.

Returns: `stacks`, `count`, `total`, `has_more`, `next_offset`, `detected`, `note`.
Errors: `error` if the catalog at `source` cannot be read.
    """
    from .. import stacks as ST
    index = ST.load_index(source or None)
    entries = ST.list_stacks(index)
    # 0.0.25 Lane D — the starter stacks the repo at `path` looks like, with each package's test
    # runner / linters / type checker. Suggest-only: nothing is installed or written.
    detected = [d.to_dict() for d in ST.detect_stacks(path or ".")]
    return {"status": "ok", "hosted": False,
            **paginate(entries, key="stacks", limit=limit, offset=offset),
            "detected": detected, "note": ST.HONEST_NOTE}


# Stage 70. A StackError propagates as a mokata-side error.
@_tool("stacks_search", "read", group="team")
def stacks_search(path: _Path = ".", *,
                  query: Annotated[str, Field(description="Text to match against stack name, "
                                              "framework, summary and tags.")],
                  source: Annotated[str, Field(description="Catalog to read: a git-org or vault directory, or an "
                                         "index.json (default: the bundled curated index).")] = "",
                  limit: _Limit = DEFAULT_PAGE_LIMIT, offset: _Offset = 0) -> Dict[str, Any]:
    """Search the community stack catalog by name, framework, summary or tags (lexical), best match first.

Read-only, paged down the ranking.

Returns: `hits` (the catalog entry plus `score`), `count`, `total`, `has_more`, `next_offset`.
Errors: refused (invalid_input) for an empty `query`; `error` if the catalog cannot be read.
    """
    from .. import stacks as ST
    if not (query or "").strip():
        raise ValidationError("query", "is required: the text to search the catalog for")
    index = ST.load_index(source or None)
    hits = ST.search_stacks(query, index)
    return {"status": "ok",
            **paginate([dict(h.entry, score=round(h.score, 4)) for h in hits],
                       key="hits", limit=limit, offset=offset)}


# Stage 70. A StackError propagates as a mokata-side error; an absent name is `not_found`.
@_tool("stacks_show", "read", group="team")
def stacks_show(path: _Path = ".", *,
                name: Annotated[str, Field(description="Stack name, as listed by `stacks_list`.")],
                source: Annotated[str, Field(description="Catalog to read: a git-org or vault directory, or an "
                                         "index.json (default: the bundled curated index).")] = "") -> Dict[str, Any]:
    """Show one community stack's catalog entry: framework, guardrail count, recommended skills and tags.

Read-only.

Returns: `stack` and `status: "ok"`, or `status: "not_found"` with a `message`.
Errors: refused (invalid_input) for an empty `name`; `error` if the catalog cannot be read.
    """
    from .. import stacks as ST
    if not (name or "").strip():
        raise ValidationError("name", "is required: the stack name from `stacks_list`")
    index = ST.load_index(source or None)
    entry = ST.show_stack(name, index)
    if entry is None:
        return {"status": "not_found", "message": f"no stack named '{name}' in the catalog"}
    return {"status": "ok", "hosted": False, "stack": entry}


# M-4/R5 (0.0.16) — registered LAST, not beside `recall` where it reads more naturally. The
# registry snapshot pins tool ORDER, and its own rule is that a new tool is APPENDED so every
# pre-existing entry keeps its position; slotting this next to `recall` would have shifted ~35
# entries and broken exactly what that guard protects.
# M-4/R5 PHASE 1 — mokata never drafts a summary (it calls no model); the agent drafts, the human gates via `consolidate`. Registered LAST on purpose (registry order is append-only).
@_tool("consolidate_proposals", "read", group="knowledge")
def consolidate_proposals(path: _Path = ".") -> Dict[str, Any]:
    """Get the drafting request for memory consolidation: clusters of past turns that want a summary.

Proposes only; applies nothing, writes only own state. mokata calls no model: you write each summary from the turns
returned, then submit it with the `consolidate` tool, which stages a proposal.

Returns: `enabled`, `instruction`, `drafting_requests`.
Errors: none expected; `enabled: false` when memory is off in this profile.
    """
    from ..memory.consolidation import DRAFTING_INSTRUCTION, drafting_request
    surface = _surface(path)
    store = MemoryStore.from_surface(surface)
    if not store.enabled_types:
        return {"enabled": False, "drafting_requests": []}
    # LEDGER PARITY — the agent's drafting request is recorded exactly like the human's (I3). The
    # ledger is passed EXPLICITLY rather than left to `MemoryStore.from_surface`'s attached one:
    # both resolve to the same `AuditLedger.from_mokata_dir`, so this changes no behaviour today,
    # but it states the requirement at the call site instead of inheriting it — the provenance of
    # a drafting request should not quietly depend on how the store happened to be constructed.
    ledger = AuditLedger.from_mokata_dir(surface.mokata_dir)
    return _with_degrade(store, {
        "enabled": True,
        "instruction": DRAFTING_INSTRUCTION,
        "drafting_requests": drafting_request(store.propose_consolidations(ledger=ledger))})


# --------------------------------------------------------------------------------------
# 0.0.22 C1 (`B-LIFE-FU`) — the stage mark and the ship-completion event, in-harness. APPENDED to
# the tail of the READ block (registration order is the server's order, and the registry snapshot
# protects every pre-existing position), not slotted beside `review_record` where they belong.
# --------------------------------------------------------------------------------------
# 0.0.22 C1 (`B-LIFE-FU`), appended at the READ tail (registry order is append-only). UNGATED, like its
# CLI twin: a progress-event append is observability. REFUSES when several runs exist and none is
# identifiably yours (a stage stamped into the wrong run is a false green). SESSION-BIND-BY-ANCESTOR
# (0.0.23 F1). R2 (0.0.26) — the stage attests the approved plan hash or is refused. The broad
# `except` below is the genuine mokata-side fault path (`status:"error"`, never a caller fault).
@_tool("progress_mark", "read", group="sessions")
def progress_mark(path: _Path = ".", *,
                  stage: Annotated[_Stage, Field(description="The stage being entered: brainstorm, "
                                                 "spec, develop, review or ship.")],
                  run: tool_common._Run = "") -> Dict[str, Any]:
    """Record entering a pipeline stage so the badge shows the true current stage.

Call it on entry to develop, review or ship: `progress_mark(stage="develop")`. Append-only and ungated.
Refuses when several runs exist and none is yours (naming them) or the approved plan is not attested;
a failure is reported, never raised, and never blocks the phase.

Returns: `recorded`, `status`, `run`, `stage`, `message`.
Errors: refused (invalid_input) for an unknown `stage`; `refused` result when the run is ambiguous; `error` if the write failed.
    """
    from ..progress import STAGE_BADGE_STAGES
    from ..progress_events import ProgressLog, STAGE_ENTER
    from ..run_resolver import resolve_run_for_process, unresolved_reason
    stage = (stage or "").strip()
    validate_enum(stage, STAGE_BADGE_STAGES, "stage")
    surface = _surface(path)    # uninitialized: refused with `mokata init`, not a write failure
    try:
        # SESSION-BIND-BY-ANCESTOR (0.0.23 F1): the session this MCP serves, via process ancestry.
        res = resolve_run_for_process(surface.root, run_id=(run or "").strip() or None)
        if res.ambiguous:
            return {"recorded": False, "status": "refused", "run": None,
                    "message": f"mokata progress: not recording '{stage}' — "
                               + unresolved_reason(res)}
        # R2 (0.0.26) — the stage ATTESTS the approved plan hash, or is refused (nothing recorded).
        from ..plan_tasks import stage_attestation
        attested, refusal = stage_attestation(surface.root, res.run_id, stage)
        if refusal:
            return {"recorded": False, "status": "refused", "run": res.run_id,
                    "message": f"mokata progress: {refusal}"}
        ProgressLog.from_surface(surface).append_event(STAGE_ENTER, stage, run_id=res.run_id,
                                                       data=attested)
        if stage == "ship" and res.run_id:
            try:
                from ..govern.resume import PipelineCheckpoint
                PipelineCheckpoint(surface.state, res.run_id).mark_completed()
            except Exception:          # noqa: BLE001 — the CLI twin's best-effort stamp
                swallowed()
                pass
    except Exception as exc:             # noqa: BLE001
        swallowed()
        return {"recorded": False, "status": "error", "run": None,
                "reason": f"could not record '{stage}' ({exc})",
                "hint": f"keep going — a stage mark never blocks the phase; or run "
                        f"`mokata progress mark {stage}` from the terminal."}
    where = f" (run {res.run_id})" if res.run_id else ""
    return {"recorded": True, "status": "recorded", "run": res.run_id or None, "stage": stage,
            "message": f"mokata progress: entered '{stage}'{where}."}


# 0.0.22 C1. UNGATED (the tier of `progress_mark` / `review_record`). Appends `run_finished` and stamps
# `completed_at` so the run reads finished-THEN on every surface; NEVER recorded run-less (refuses and
# names `run`). `landing` is a Literal over `progress_events.LANDINGS`; the body still refuses through
# `FinishRefused` for a direct caller. The broad `except` is the genuine mokata-side write failure.
@_tool("run_finish", "read", group="pipeline")
def run_finish(path: _Path = ".", *,
               landing: Annotated[_Landing, Field(description="How the human landed the run: "
                                                  "merged, pr, kept or discarded.")],
               run: tool_common._Run = "") -> Dict[str, Any]:
    """Record that the run is over and how the human landed it.

Call once at the end of /mokata:ship, after the human chose: `run_finish(landing="merged")`. Appends
the completion event and stamps the run's `completed_at`. Ungated. Never recorded run-less: with no
run, or several and none yours, it refuses and names `run` as the fix.

Returns: `recorded`, `status`, `run`, `landing`, `recorded_at`, `message`.
Errors: refused (invalid_input) for an unknown `landing`; `refused` result with no resolvable run; `error` if the write failed.
    """
    from ..cli_commands.runviews import run_finish_refused_line, run_finished_line
    from ..progress_events import (LANDINGS, FinishRefused, _CURRENT_RUN,
                                   record_run_finished)
    landing = (landing or "").strip()
    validate_enum(landing, LANDINGS, "landing")
    surface = _surface(path)    # uninitialized: refused with `mokata init`, not a write failure
    try:
        event = record_run_finished(surface, landing=landing,
                                    run_id=(run or "").strip() or _CURRENT_RUN)
    except FinishRefused as exc:
        return {"recorded": False, "status": "refused", "run": None,
                "message": run_finish_refused_line(str(exc))}
    except Exception as exc:             # noqa: BLE001
        swallowed()
        return {"recorded": False, "status": "error", "run": None,
                "message": run_finish_refused_line(f"could not write it ({exc})")}
    return {"recorded": True, "status": "recorded", "run": event["run_id"], "landing": landing,
            "recorded_at": event.get("ts"),
            "message": run_finished_line(event["run_id"], landing)}


# HP.S2 — ONE keyed object instead of N lookups. `note` APPENDS first (observability tier, like `progress_mark`). The `status:"error"` is a genuine read failure.
@_tool("working_set", "read", group="pipeline")
def working_set(path: _Path = ".", run: tool_common._Run = "",
                note: Annotated[str, Field(description="One short note to append for the next phase "
                                           "(default: none).")] = "") -> Dict[str, Any]:
    """Get the run's working set in one call: next phase, last stage, spec and approach keys, touched files and notes.

`note` appends one short note for the next phase before reading (run state, ungated). Failures are
reported, never raised.

Returns: `run`, `status`, `phase`, `last_passed`, `stage`, `approach_key`, `spec_key`, `plan_slug`,
`touched_files`, `notes`; `status: "unresolved"` when no run can be resolved.
Errors: `error` result if the working set cannot be read.
    """
    from ..progress_events import _resolve_verdict_run
    from ..working_set import add_note, working_set as _ws
    surface = _surface(path)
    rid = (run or "").strip() or _resolve_verdict_run(surface)
    if not rid:
        return {"run": None, "status": "unresolved",
                "message": "no run could be resolved here — name it with `run` "
                           "(`mokata sessions` lists them)."}
    try:
        if note.strip():
            add_note(surface.root, rid, note)
        out = _ws(surface.root, rid).to_dict()
    except Exception as exc:                 # noqa: BLE001
        swallowed()
        return {"run": rid, "status": "error", "message": f"could not read the working set ({exc})"}
    out["run"] = out.pop("run_id")
    out["status"] = "ok"
    return out
