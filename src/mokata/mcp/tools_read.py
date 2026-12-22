"""READ tools — safe, expose their data directly, write nothing.

Every function is pure and SDK-free (fully usable/testable without the `mcp` SDK). Each is
registered into the shared `TOOLS` registry via `@_tool(name, "read")`; heavier engine imports
stay lazy inside the functions so importing this module is cheap and dependency-light.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations
from ..swallow import swallowed

import os
from typing import Annotated, Any, Dict, List, Optional
from .. import fixes
from ..adapters import AdapterContract, negotiate, overlapping_capabilities
from ..config import Surface
from ..engine import preview_pipeline
from ..govern import AuditLedger, BudgetReport, diagnose
from ..knowledge import KnowledgeLayer
from ..memory import MemoryStore
from ..axi_out import with_count
from .pagination import DEFAULT_PAGE_LIMIT, paginate
from .registry import _mokata_dir, _surface, _tool
from .response_format import LazyRender, apply_response_format
from .tool_annotations import Field
from .validation import ValidationError, validate_comma_list, validate_enum
from ..plugin_runtime import localize_commands
from .tool_common import (
    QUERY_TOOL_KINDS,
    _Format,
    _Limit,
    _MemoryTier,
    _Offset,
    _Path,
    _QueryKind,
    _empty_says,
    _with_degrade,
)
from . import tool_common

__all__ = [
    "query",
    "recall",
    "doctor",
    "coverage",
    "budget",
    "audit",
    "status",
    "preview",
    "progress",
    "lanes",
    "govern",
    "rules",
    "skills",
    "suggest",
    "lat_check",
    "index_status",
    "tour",
    "ci_check",
    "baseline",
]


# MCP-R.D1d — the allowed `kind` values are grounded on the router it feeds: `run_query` handles
# `semantic` itself and delegates every other kind to backends that reject anything outside
# `QUERY_KINDS`. Validated BEFORE the layer is built so a caller typo costs nothing. GR.S2 semantic.
# GRAPH-FIRST-IMPACT (d) (0.0.23 D2): `impact_degraded` carries the SAME degraded wording + remedy the
# CLI prints; absent on a structural answer. Every kind needs a target, so an empty one is refused here
# (0.0.28 I2) rather than travelling to the backend.
@_tool("query", "read")
def query(path: _Path = ".", *,
          target: Annotated[str, Field(description="Symbol to ask about (or the search text for "
                                       "`semantic`). Every kind needs one.")],
          kind: Annotated[_QueryKind, Field(description="Query kind: defs, refs, callers, callees, "
                                            "implementers, imports, blast_radius or semantic "
                                            "(default callers).")] = "callers",
          depth: Annotated[int, Field(description="How many call levels to walk for transitive "
                                      "kinds (default 2).")] = 2) -> Dict[str, Any]:
    """Look up code structure: where a symbol is defined, referenced, called, or what a change would affect.

Prefer this over grep or Read to navigate. Uses the code graph when one is wired and degrades to an
AST then grep floor; every answer names the backend that produced it, so a lexical answer is never
mistaken for a structural one.

Returns: the matches, the `backend` used, and `impact_degraded` when a blast radius was answered
by a weaker backend.
Errors: refused (invalid_input) for an unknown `kind` or an empty `target`.
    """
    from ..knowledge.layer import run_query
    # D1d — validate BEFORE the layer is built: an unknown kind used to travel all the way to the
    # backend and raise `ValueError` (reclaimed as a server `error`), after paying for the surface
    # load and backend selection. It is a caller typo, so it refuses here, up front, for free.
    validate_enum(kind, QUERY_TOOL_KINDS, "kind")
    if not (target or "").strip():
        raise ValidationError("target", "is required: name the symbol (or search text) to look up")
    layer = KnowledgeLayer.from_surface(_surface(path))
    result = run_query(layer, kind, target, depth=depth)
    out = result.to_dict()
    # GRAPH-FIRST-IMPACT (d) (0.0.23 D2) — the SAME degraded wording + remedy the CLI prints; absent
    # on a structural answer, so a graph-backed response is byte-identical.
    from ..knowledge.layer import impact_degrade
    deg = impact_degrade(layer, result)
    if deg:
        out["impact_degraded"] = deg
    return out


# Stage 59 — explainable retrieval: each hit names WHY it surfaced (frugal, top-k).
# 0.0.28 I2: the deprecated `mtype` alias parameter (and its response key) is deleted, not demoted.
@_tool("recall", "read", group="knowledge")
def recall(path: _Path = ".",
           subject: Annotated[str, Field(description="Return only items with exactly this subject "
                                         "(default: no subject filter).")] = "",
           query: Annotated[str, Field(description="Free text; returns the most relevant items, "
                                       "each with a `why` (default: none).")] = "",
           memory_type: Annotated[Optional[_MemoryTier], Field(
               description="Only this storage tier: persistent, decision or episodic "
                           "(default: all).")] = None) -> Dict[str, Any]:
    """Read the project's active memory: by relevance to a `query`, by exact `subject`, or everything.

With `query`, returns the top matches and a short reason each one surfaced. With `subject`, exact
matches only. With neither, every active item. Surfaces nothing disabled; writes only recall counters.

Returns: `items` (memory_type, kind, subject, value), `count`, `backend`, and a `message` when empty.
Errors: refused (invalid_input) for a `memory_type` outside persistent, decision, episodic.
    """
    store = MemoryStore.from_surface(_surface(path))
    if not store.enabled_types:
        return {"enabled": False, "items": [], "count": 0,
                "message": "memory is disabled in this repo's profile — nothing to recall."}
    if query:
        from ..memory.intelligence import explain_recall
        hits = store.recall_relevant(query)
        return _with_degrade(store, _empty_says(with_count({
            "enabled": True, "backend": store.backend.name, "query": query,
            "items": [{"memory_type": e.item.mtype, "kind": e.item.effective_kind,
                       "subject": e.item.subject, "value": e.item.value, "why": e.why}
                      for e in explain_recall(query, hits)]}, "items"),
            "items", f"no active memory is relevant to '{query}'."))
    items = (store.recall(subject, mtype=memory_type) if subject
             else store.all_active(mtype=memory_type))
    return _with_degrade(store, _empty_says(with_count({
        "enabled": True, "backend": store.backend.name,
        "items": [{"memory_type": i.mtype, "kind": i.effective_kind,
                   "subject": i.subject, "value": i.value}
                  for i in items]}, "items"),
        "items", (f"no active memory with subject '{subject}'." if subject
                  else localize_commands("no active memory yet — capture some with `/mokata:onboard` or the "
                  "`remember` tool.", _surface(path).root))))


# P22: `concise` answers with `ok`; `detailed` adds the rendered `report`.
@_tool("doctor", "read")
def doctor(path: _Path = ".", response_format: _Format = "concise") -> Dict[str, Any]:
    """Check the project's mokata config for missing providers, broken adapters, role conflicts and bad trust dials.

Call it when something seems miswired. Changes no project file. `concise` answers with `ok`; `detailed` adds the
full rendered `report`.

Returns: `ok` (true when nothing is wrong) and, if detailed, `report`.
Errors: refused (invalid_input) for an unknown `response_format`; fails if `path` is not a mokata repo.
    """
    report = diagnose(_surface(path))
    return apply_response_format(response_format,
                                 {"ok": report.ok, "report": LazyRender(report.render)})


# P22: `concise` answers with the structured `overlaps`; `detailed` adds `report`.
@_tool("coverage", "read")
def coverage(path: _Path = ".", response_format: _Format = "concise") -> Dict[str, Any]:
    """Show which capabilities the current stack covers, which are unmet, and where providers overlap.

Read-only; reads the manifest only. `concise` answers with `overlaps`; `detailed` adds the rendered
coverage `report`.

Returns: `overlaps` (capability to its providers) and, if detailed, `report`.
Errors: refused (invalid_input) for an unknown `response_format`; fails if `path` is not a mokata repo.
    """
    m = _surface(path).manifest
    adapters = [AdapterContract(name=tid, provides=[t.get("provides")],
                                kind=t.get("kind", "external"))
                for tid, t in m.tools.items() if t.get("provides")]
    report = negotiate(list(m.capabilities), adapters)
    overlaps = overlapping_capabilities(m)
    return apply_response_format(response_format, {
        "report": LazyRender(report.render),
        "overlaps": {need: providers for need, providers in overlaps.items()}})


# P22: `concise` answers with the `events` count; `detailed` adds `report`.
@_tool("budget", "read")
def budget(path: _Path = ".", response_format: _Format = "concise") -> Dict[str, Any]:
    """Show the token savings mokata has recorded in the audit ledger.

Read-only. `concise` answers with the number of recorded `events`; `detailed` adds the rendered
`report`.

Returns: `events` and, if detailed, `report` ("no savings recorded yet" when empty).
Errors: refused (invalid_input) for an unknown `response_format`.
    """
    ledger = AuditLedger.from_mokata_dir(_mokata_dir(path))
    report = BudgetReport.from_ledger(ledger)
    if not report.events:
        return apply_response_format(response_format, {
            "events": 0, "report": LazyRender(lambda: "budget: no savings recorded yet.")})
    return apply_response_format(response_format, {
        "events": len(report.events), "report": LazyRender(report.render)})


# MCP-R.D1c — the whole ledger is an unbounded payload, so `limit` defaults to 50 and `limit=0` opts
# out. Stage 71: `team=true` shows the TEAM-WIDE who-did-what over the SHARED log on the team's OWN
# storage (no telemetry, nothing phoned home); degrade-clean when sharing is off / backend absent.
@_tool("audit", "read")
def audit(path: _Path = ".", limit: _Limit = DEFAULT_PAGE_LIMIT, offset: _Offset = 0,
          team: Annotated[bool, Field(description="Show the team-wide shared log instead of this "
                                      "repo's own (default false).")] = False,
          routes: Annotated[bool, Field(description="Show which mokata commands were suggested and "
                                        "which were used, by name, over the last 30 days "
                                        "(default false).")] = False) -> Dict[str, Any]:
    """Show the append-only audit ledger of gate decisions and tool calls, newest first, in pages.

`offset=0` is the most recent `limit` entries; paging forward walks back in time. With `team=true`,
shows the shared team log (all actors, on the team's own storage); reports `available: false` with a
message when sharing is off.

With `routes=true`, returns `routes`: the suggested-versus-used report (`mokata audit --routes`).

Returns: `entries`, `count` (this page), `total`, `has_more`, `next_offset` (null at the end).
Errors: none expected; a negative `limit` or `offset` is clamped.
    """
    if routes:
        from ..route_ledger import report
        return {"routes": report(os.path.abspath(path))}
    if team:
        from ..team_audit import render_team_timeline, team_audit_view
        view = team_audit_view(path, _surface(path))
        if not view.available:
            return {"team": True, "available": False, "message": view.message,
                    "count": 0, "entries": []}
        return {"team": True, "available": True, "actors": view.actors,
                **paginate(view.entries, key="entries", limit=limit, offset=offset,
                           from_end=True),
                "who_did_what": render_team_timeline(view)}
    entries = AuditLedger.from_mokata_dir(_mokata_dir(path)).entries()
    return paginate(entries, key="entries", limit=limit, offset=offset, from_end=True)


@_tool("status", "read")
def status(path: _Path = ".") -> Dict[str, Any]:
    """One-line stack summary: mokata version, profile, and what each capability resolves to right now.

Read-only. Also reports a stale hook wiring and any unflushed team writes when they exist.

Returns: `version`, `profile`, `capabilities`, and optional `pending` and `wiring`.
Errors: fails if `path` is not a mokata repo (run `mokata init`).
    """
    surface = _surface(path)
    m = surface.manifest
    resp = {"version": m.mokata_version, "profile": m.profile,
            "capabilities": [r.summary() for r in surface.router.resolve_all()]}
    # CM.S4 (C-4) — surface the local-only team backlog here too (structured), reusing the ONE
    # CM.S2 routing verdict so it agrees with the degraded read notice. Absent in local mode / when
    # nothing is pending. Degrade-clean — a hiccup never breaks the status readout.
    try:
        from ..degrade import resolve_read_routing
        from ..flush_liveness import pending_status
        ps = pending_status(surface, routing=resolve_read_routing(surface))
        if ps is not None:
            resp["pending"] = ps.to_dict()
    except Exception:  # pragma: no cover - surfacing is best-effort
        # (iv) SUPPRESS-OK: an ADDITIVE, optional key on an otherwise-complete status response. Both
        # callees are themselves degrade-clean and loud — `resolve_read_routing` never raises on the
        # read path and carries its own DegradeNotice — so nothing is hidden here; the only thing
        # this guard can lose is the pending COUNT, and the degrade itself is reported elsewhere.
        # Broad because it spans routing + journal + team-health, three subsystems' classes.
        swallowed()
        pass
    # DOC-ONBOARD — the channel that survives dead hooks. When the wiring is a dead bare name,
    # mokata's hooks never launch, so the SessionStart briefing cannot say a word — but the MCP
    # server is registered separately and still answers, which makes THIS the only in-session
    # surface left. Same verdict (`hook_wiring.wiring_drift`) and same wording
    # (`wiring_drift_line`) the doctor finding and the briefing use — one source, three surfaces.
    # ABSENT when the wiring is current: a key that is always there is a key nobody reads.
    try:
        from ..hook_wiring import wiring_drift, wiring_drift_line
        drift = wiring_drift(path)
        if drift.drifted:
            resp["wiring"] = {"stale": True, "codes": drift.codes, "reasons": drift.reasons,
                              "where": drift.where,
                              "fix": fixes.fix_for("setup", "unwired", root=path),
                              "note": wiring_drift_line(drift)}
    except Exception:  # pragma: no cover - surfacing is best-effort
        # (iv) SUPPRESS-OK: an ADDITIVE, optional key, and `wiring_drift` is itself never-raise
        # (it returns `checked=False` rather than throwing). What could still reach here is a
        # half-installed package; losing an advisory key must not break a status readout.
        swallowed()
        pass
    return resp


@_tool("preview", "read")
def preview(path: _Path = ".",
            start: Annotated[Optional[str], Field(description="Phase to start the dry run at "
                                                  "(default: the first).")] = None,
            stop: Annotated[Optional[str], Field(description="Phase to stop the dry run after "
                                                 "(default: the last).")] = None
            ) -> Dict[str, Any]:
    """Dry-run the pipeline: the planned phases, gates and file touches, with no side effects.

Use it to see what a run would do before starting one.

Returns: `preview`, the rendered plan text.
Errors: fails if `start` or `stop` names a phase mokata does not have.
    """
    pv = preview_pipeline(start=start, stop=stop, mokata_dir=_surface(path).mokata_dir)
    return {"preview": pv.render()}


# P22 — no ASCII table you did not ask for. MCP-R.D1b — the rendered `block` is a LazyRender: dropped
# under concise, built only under detailed. Stage 6d — MAX detail: the phase tracker + the 5 user-stage
# arc + develop sub-counter + what is pending, all from one `_badge_state` source.
@_tool("progress", "read")
def progress(path: _Path = ".", run: tool_common._Run = "",
             response_format: _Format = "concise") -> Dict[str, Any]:
    """Show where the run is: done, current and pending phases with counts, from the saved run state.

Read-only. With no active run it returns a clean inactive view, not an error. `detailed` adds the
rendered `block`.

Returns: the structured tracker and, if detailed, `block`.
Errors: refused (invalid_input) for an unknown `response_format`.
    """
    from ..progress import build_progress, render_progress
    surface = _surface(path)
    p = build_progress(surface.state, run_id=run or None)
    out = p.to_dict()
    out["block"] = LazyRender(lambda: render_progress(p, surface=surface))
    return apply_response_format(response_format, out)


# Stage 40 — one lane per concurrent subagent, from run-state + the execmode ledger tail.
@_tool("lanes", "read", group="sessions")
def lanes(path: _Path = ".", run: tool_common._Run = "",
          ascii_only: Annotated[bool, Field(description="Render the `block` with ASCII only "
                                            "(default false).")] = False,
          response_format: _Format = "concise") -> Dict[str, Any]:
    """Show the parallel lanes: one per concurrent subagent (running, done, blocked, degraded) under the run's phase.

Read-only. A sequential run shows one lane; no run degrades to an empty view. `detailed` adds the
rendered `block`.

Returns: the structured lanes and, if detailed, `block`.
Errors: refused (invalid_input) for an unknown `response_format`.
    """
    from ..progress import build_run_lanes, render_lanes
    surface = _surface(path)
    ledger = AuditLedger.from_mokata_dir(surface.mokata_dir)
    rl = build_run_lanes(surface.state, ledger=ledger, run_id=run or None)
    out = rl.to_dict()
    out["block"] = LazyRender(lambda: render_lanes(rl, ascii_only=ascii_only))
    return apply_response_format(response_format, out)


# Stage 48 governed-state view; Stage 59 memory-health nudge (proposal-only); Stage 60 since-last-session diff.
@_tool("govern", "read")
def govern(path: _Path = ".",
           live: Annotated[bool, Field(description="Make the written HTML dashboard refresh itself "
                                       "(default false).")] = False) -> Dict[str, Any]:
    """Show the governed state: always-on rules, memory by kind, read/write ratio, pending proposals and what changed since last session.

Writes a self-contained HTML dashboard under the git-ignored `temp_local/` and returns its path
with a summary. Changes no project state; edits go through `mokata memory edit`, which asks first.

Returns: `path` (the HTML), `version`, `profile`, `rules`, `reads`, `writes`, `ratio`, `proposals`,
`health`, `since_last_session`.
Errors: fails if `path` is not a mokata repo.
    """
    from ..governance_view import build_governance_view, write_governance_dashboard
    surface = _surface(path)
    view = build_governance_view(surface)
    refresh = 2 if live else None
    written = write_governance_dashboard(surface, refresh_secs=refresh)
    h = view.health
    health = {"stale": h.stale, "contradictory": h.contradictory, "unused": h.unused,
              "healthy": h.healthy, "nudge": h.nudge()} if h is not None else {}
    d = view.session_diff
    since = {"first_session": d.first_session, "has_changes": d.has_changes,
             "summary": d.summary_line(), "new_memory": d.new_memory,
             "changed_memory": d.changed_memory, "new_rules": d.new_rules,
             "decisions": d.decision_count} if d is not None else {}
    return {"path": written, "version": view.version, "profile": view.profile,
            "rules": view.rule_count, "memory_enabled": view.memory_enabled,
            "reads": view.reads, "writes": view.writes, "ratio": view.ratio,
            "proposals": len(view.proposals), "health": health, "live": bool(refresh),
            "since_last_session": since,
            "note": "a view of the governed state written under temp_local/; change memory "
                    "with the `mokata memory edit` command."}


# --------------------------------------------------------------------------------------
# Stage 54e — command-parity READ tools. Each REUSES an existing engine; read-only.
# --------------------------------------------------------------------------------------
# Stage 54e command-parity read; G5 rule proposals are distilled from recurring ledger corrections, never auto-added.
@_tool("rules", "read")
def rules(path: _Path = ".") -> Dict[str, Any]:
    """List the always-on rules and guardrails by tier, with each tier's line count and budget cap.

Also lists rule proposals distilled from recurring corrections in the ledger; they are proposals
only and are never added automatically. Read-only.

Returns: `tiers` (lines, cap, within_cap), `cap_errors`, `proposals`, `proposal_count`.
Errors: fails if `path` is not a mokata repo.
    """
    from ..govern import learn_from_ledger, load_rules, validate_caps
    surface = _surface(path)
    by_tier = load_rules(surface)
    proposals = learn_from_ledger(AuditLedger.from_mokata_dir(surface.mokata_dir))
    return {"tiers": {tier: {"lines": rs.line_count, "cap": rs.cap,
                             "within_cap": rs.within_cap}
                      for tier, rs in by_tier.items()},
            "cap_errors": validate_caps(by_tier),
            "proposals": [p.proposed_rule for p in proposals],
            "proposal_count": len(proposals)}


# L4 progressive disclosure; Stage 70 discoverable keyword filter. An unknown `name` is a caller fault (refused).
@_tool("skills", "read")
def skills(path: _Path = ".",
           name: Annotated[str, Field(description="Return this one skill's gate, phase and full "
                                      "prompt (default: list skills).")] = "",
           query: Annotated[str, Field(description="Keep only skills whose name or summary contains "
                                       "this text (default: no filter).")] = "") -> Dict[str, Any]:
    """Browse the skill catalog: all skills, a keyword-filtered list, or one skill in full.

With no arguments, the cheap (name, summary) list; with `query`, a filtered list; with `name`, that
skill's gate, phase and prompt. Read-only; never runs a skill.

Returns: `skills` with `count`, or one skill's `name`, `summary`, `phase`, `gate`, `prompt`.
Errors: refused (invalid_input) when `name` is not a known skill.
    """
    from ..skills import SkillNotFound, get_skill, list_skills
    if name:
        try:
            s = get_skill(name)
        except SkillNotFound:
            raise ValidationError("name", "is not a known skill",
                                  allowed=[n for n, _ in list_skills()]) from None
        return {"name": s.name, "summary": s.summary, "phase": s.phase,
                "gate": {"id": s.gate.id, "kind": s.gate.kind,
                         "description": s.gate.description},
                "prompt": s.prompt}
    catalog = list_skills()
    if query:
        q = query.lower()
        catalog = [(n, sm) for n, sm in catalog if q in n.lower() or q in sm.lower()]
    return _empty_says(with_count({"skills": [{"name": n, "summary": sm} for n, sm in catalog]},
                                  "skills"),
                       "skills", f"no skill matches '{query}' — call `skills` with no query "
                                 f"for the full catalog.")


# L6 suggestion; G-3 (deterministic keyword match, each hit naming the words that produced it).
# 0.0.27 P14 — with NONE of the state flags or `intent`, the next step is DERIVED from the run's
# recorded state via `hints.derive`: `{status: hints|none|unknown, hints[...], reason, basis}`; each
# hint cites the fact it came from; `unknown` names the store that could not be read.
@_tool("suggest", "read")
def suggest(path: _Path = ".",
            fresh: Annotated[bool, Field(description="Starting fresh, nothing built yet.")] = False,
            spec: Annotated[bool, Field(description="A spec already exists.")] = False,
            failing_test: Annotated[bool, Field(description="A failing test is on record.")] = False,
            implementation: Annotated[bool, Field(description="An implementation exists.")] = False,
            diff: Annotated[bool, Field(description="There is a diff to review.")] = False,
            bug: Annotated[bool, Field(description="A bug report is in hand.")] = False,
            stacktrace: Annotated[bool, Field(description="A stack trace is in hand.")] = False,
            perf: Annotated[bool, Field(description="A performance concern is in hand.")] = False,
            intent: Annotated[str, Field(description="Free text such as \"flaky test, find the "
                                         "cause\", routed to a command (default: none).")] = "",
            run: tool_common._Run = "",
            session: Annotated[str, Field(description="Session id for resolving the run "
                                          "(default: resolved).")] = "") -> Dict[str, Any]:
    """Suggest the next /mokata command for the current context. It only suggests and never runs anything.

Pass the state flags that describe where you are, and/or `intent` free text. Free text is routed
over every mokata command and skill: at most three `candidates` (invocation, why, gate) when one
clearly fits, else `no-confident-match` with the two `nearest` and what separates them (never a
guess). With none of these, the next step is derived from the run's recorded state.

Returns: `status` and `candidates` for intent; `suggestions` (skill, reason) for flags only; with no
input, `status` (hints, none or unknown) and `hints`.
Errors: none for a caller fault; `unknown` names a store that could not be read.
    """
    if not (intent and intent.strip()) and not any(
            (fresh, spec, failing_test, implementation, diff, bug, stacktrace, perf)):
        from ..hints import derive
        return derive(os.path.abspath(path), run=run or "", session=session or "")
    from ..compose import SuggestionContext, suggest as _suggest
    ctx = SuggestionContext(starting_fresh=fresh, has_spec=spec,
                            has_failing_test=failing_test, has_implementation=implementation,
                            has_diff=diff, has_bug_report=bug, has_stacktrace=stacktrace,
                            has_perf_issue=perf)
    if intent and intent.strip():
        from ..skill_router import context_for, route
        states = tuple(s for on, s in ((bug, "bug"), (stacktrace, "stacktrace"), (perf, "perf"),
                                       (diff, "diff"), (failing_test, "failing-test")) if on)
        answer = route(intent, context_for(path, state=states, run=run or "", session=session or ""))
        from ..cli_commands.pipeline import _record_route
        _record_route(path, answer, "mcp")                  # 0.0.31 X1 (RT-10): names only
        return dict(answer.to_dict(), intent=intent, basis="your words and this repo's state")
    return _empty_says(with_count(
        {"basis": "as you described it",
         "suggestions": [{"skill": s.skill, "reason": s.reason} for s in _suggest(ctx)]},
        "suggestions"), "suggestions", "no command fits the state you described — pass the "
                                       "booleans that describe it (fresh/spec/diff/bug/…).")


# B5 concept-drift scan over @lat anchors; P22 response_format; P41 scans the session's worktree files.
@_tool("lat_check", "read")
def lat_check(path: _Path = ".", response_format: _Format = "concise") -> Dict[str, Any]:
    """Scan `@lat` anchors in the code and flag concept drift.

Read-only. With no anchors there is no drift. `concise` answers with `has_drift`; `detailed` adds
the rendered `report`.

Returns: `has_drift` and, if detailed, `report`.
Errors: refused (invalid_input) for an unknown `response_format`.
    """
    from ..knowledge import lat_check as _lat
    from ..tree_scope import code_root
    report = _lat(code_root(_surface(path).root))     # P41: the session's worktree's files
    return apply_response_format(response_format,
                                 {"has_drift": report.has_drift, "report": LazyRender(report.render)})


# B4 freshness index: a read-only diff; the durable rebuild stays `mokata index` on the CLI.
@_tool("index_status", "read", group="knowledge")
def index_status(path: _Path = ".") -> Dict[str, Any]:
    """Report the code index's freshness: files tracked and what changed since the last build.

Read-only: nothing is rebuilt or written (`mokata index` rebuilds).

Returns: `built`, `tracked`, `added`, `removed`, `changed`, `coverage`, `backend`,
`languages_indexed`, `unsupported_files` (`count`, `counted_for_languages`); before a first
build, `built: false`, `coverage` and a `note` (no counts).
Errors: fails if `path` is not a mokata repo.
    """
    from ..knowledge import KnowledgeIndex, KnowledgeLayer
    from ..knowledge.index import coverage_line
    surface = _surface(path)
    layer = KnowledgeLayer.from_surface(surface)
    backend = {"uses_graph": layer.uses_graph, "backend": layer.backend_name}
    data = surface.state.read("knowledge_index")
    if data is None:
        return {"built": False, "coverage": "index: not built — run `mokata index`",
                "note": "no index yet — run `mokata index` to build it (a durable write). "
                        "The index covers Python files only; other languages are not indexed.",
                **backend}
    idx = KnowledgeIndex.from_dict(data)
    d = idx.diff(surface.root)
    cov = idx.coverage()
    return {"built": True, "tracked": len(idx.entries), "added": len(d["added"]),
            "removed": len(d["removed"]), "changed": len(d["changed"]),
            "languages_indexed": sorted(cov["indexed"]),
            "unsupported_files": {"count": cov["unsupported_total"],
                                  "counted_for_languages": cov["counted"]},
            "unsupported_by_language": cov["unsupported"],
            "coverage": coverage_line(cov), **backend}


# Stage 56 self-contained demo.
@_tool("tour", "read")
def tour(path: _Path = ".") -> Dict[str, Any]:
    """Show mokata on this repo's own code: a recently changed function and its real callers, the newest remembered decision, and a secret gate-catch.

Read-only; no network. One streamed pass over the source files, so a large repo takes seconds. Show the returned text to the user.

Returns: `tour`, the text; `basis` ("code graph", "lexical floor", "sample" or "empty").
Errors: none expected.
    """
    from ..config import ConfigError
    from ..tour import run_tour
    try:
        root = str(_surface(path).root)
    except ConfigError:              # the tour runs before setup too: it reads, it never needs one
        root = os.path.realpath(path)
    res = run_tour(root)
    return {"tour": res.text, "basis": res.basis}


# Stage 58 — mokata as a PR check. D1d: a non-empty list with no usable entries now REFUSES instead of
# degrading to the unscoped default (which returned PASS over an unchecked change). D5: `degraded`
# rides the structure so "checked, clean" differs from "could not check". SPEC-TRISTATE: `checked` and
# `absent` ride too; `exit_code` is the CLI's. P41: runs against the session's tree.
@_tool("ci_check", "read")
def ci_check(path: _Path = ".",
             files: Annotated[str, Field(description="Comma-separated changed files to check "
                                         "(default: no file scope).")] = "",
             symbols: Annotated[str, Field(description="Comma-separated changed symbols (default: "
                                           "those defined in `files`).")] = "") -> Dict[str, Any]:
    """Run mokata as a PR check: the completeness gate and spec regression guard over a change's files.

Read-only: it reports blocks and produces the review-comment text but never posts to GitHub. A leg
with nothing to check (no saved spec, no corpus, repo not initialized) reports `absent`, never a pass.

Returns: `blocked`, `overall`, `degraded`, `checked`, `absent`, `exit_code`, `legs`, `comment_body`.
Errors: refused (invalid_input) when `files` or `symbols` has no usable entries or a control character.
    """
    from .. import ci_check as CI
    # D1d — same parse as before, but a non-empty list with no usable entries now REFUSES instead of
    # silently degrading to the unscoped default (which returned PASS over an unchecked change).
    fl = validate_comma_list(files, "files")
    sy = validate_comma_list(symbols, "symbols") or None
    from ..tree_scope import code_root
    res = CI.run_ci_check(code_root(path), fl, changed_symbols=sy)   # P41: the session's tree
    # D5 — `degraded` rides the structured response too: an agent reading this dict must be able to
    # tell "checked, and clean" from "could not check" without parsing the prose.
    # SPEC-TRISTATE — `checked` and `absent` ride the structure too: a leg with status "absent"
    # had nothing to check, and `blocked: false` alone must not read as "clean". `exit_code` is the
    # CLI's (1 only on a block), so an agent can see a 0 that is not a pass.
    return {"blocked": res.blocked, "degraded": res.degraded, "overall": res.overall,
            "checked": res.checked, "absent": res.absent_legs, "exit_code": res.exit_code,
            "initialized": res.initialized,
            "legs": [{"name": leg.name, "status": leg.status, "summary": leg.summary,
                      "degraded": leg.degraded, "unblock": leg.unblock} for leg in res.legs],
            "comment_body": res.comment_body()}


# Stage 34B; 0.0.29 lane G (#82-1b) — no wall clock: the reply budget answers `running`, the suite runs on.
@_tool("baseline", "read")
def baseline(path: _Path = ".",
             cmd: Annotated[str, Field(description="Test command to run (default: the "
                                       "project's own).")] = "",
             tests: Annotated[Optional[List[str]], Field(description="Full test ids to run through "
                                                         "the configured test command and RECORD "
                                                         "for the run (not with `cmd`).")] = None,
             run: Annotated[str, Field(description="Run id to record `tests` against (default: "
                                       "this session's run).")] = "",
             response_format: _Format = "concise") -> Dict[str, Any]:
    """Run the test suite once and report green or red; with `tests`, run those tests and record what the runner reports.

Without `tests` it writes nothing; never guesses a framework. With `tests` (full ids) each runs as the
configured test command plus the id, and mokata records each as red, green or not-run from the runner's
own report: this is how a failing test is put on record before code (a RED). Past the reply budget it
answers `running` and runs on until exit or `settings.baseline.silence_seconds` of silence; the result
is recorded when the run ends; re-call with the same arguments. `detailed` adds `report`.

Returns: `ok` and, if detailed, `report`; with `tests`: `tests` (id, state, note), `verdict`, `recorded`.
Errors: refused (invalid_input) for an unknown `response_format`, or `tests` with `cmd`.
    """
    if tests:
        if cmd:
            raise ValidationError("tests", "runs the configured test command — pass `tests` or "
                                  "`cmd`, not both")
        return _observe_tests(path, list(tests), run)
    from ..baseline import baseline_command, baseline_status, silence_seconds
    from ..config import ConfigError
    manifest = None
    if Surface.is_initialized(path):
        try:
            manifest = Surface.load(path).manifest
        except (ConfigError, OSError):
            # ConfigError: an absent/invalid manifest (Surface.load re-wraps ManifestError as one).
            # OSError: an unreadable constitution file. Without a manifest, `baseline_command` falls
            # back to the explicit `cmd` override or reports that no test command is known — mokata
            # never guesses a framework, so the degrade is visible in the baseline report itself.
            manifest = None
    # 0.0.29 lane G — no clock on the run (the reply budget is the server's, not the suite's);
    # it ends on silence (the repo's knob), the derived spool bound, a cancel, or exit.
    from ..project_env import settings_python
    result = baseline_status(baseline_command(manifest, override=cmd or None), cwd=path,
                             silence=silence_seconds(manifest),
                             settings_python=settings_python(manifest))
    return apply_response_format(response_format,
                                 {"ok": result.ok, "report": LazyRender(result.render)})


def _observe_tests(path: str, tests: List[str], run: str) -> Dict[str, Any]:
    """0.0.30 TR-3 — the agent's route to an observed RED (`test_runs.observe`, origin `mcp`)."""
    from ..run_resolver import resolve_run_for_process, unresolved_reason
    from ..test_runs import ObserveError, observe
    surface = _surface(path)
    res = resolve_run_for_process(surface.root, run_id=run or None)
    if not res.run_id:
        return {"ok": False, "recorded": False,
                "message": "not recorded — " + unresolved_reason(res)}
    try:
        out = observe(surface.root, res.run_id, ids=tests, origin="mcp", actor="agent:mcp")
    except ObserveError as exc:
        return {"ok": False, "recorded": False, "message": f"not recorded — {exc}"}
    rows = [{"id": r.get("id"), "state": r.get("state"), "note": r.get("note", "")}
            for r in out.get("tests", [])]
    return {"ok": out.get("verdict") == "passed", "verdict": out.get("verdict", ""),
            "recorded": bool(out.get("recorded")), "run": res.run_id, "tests": rows}


# The READ tools continue in the siblings below, imported HERE, at the tail, in this order: the registry
# order is an append-only public surface (`test_pre_simp_tool_registry_parity`), and a module registers
# its tools as it is imported.
from . import tools_sessions, tools_review, tools_runs  # noqa: E402,F401
# 0.0.25 ID3 — ID.S3's `ide_*` tools (`ide_status`, `ide_open`, `ide_sessions`), all READ-kind, at the READ tail.
from . import tools_ide  # noqa: E402,F401
# 0.0.27 P46 — `explain_bundle` + `explain_save` (the change explainer), APPENDED to the READ tail
# after the ide_* tools (registry order is append-only).
from . import tools_explain  # noqa: E402,F401
