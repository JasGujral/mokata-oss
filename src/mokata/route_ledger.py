"""Route telemetry: which unit mokata SUGGESTED, which one the session ENGAGED (0.0.31 X1, RT-10).

One recorder. Names only — never the prompt, never an argument. Each record is one `route_decision`
event written STRAIGHT to the event store (`events.store.emit`): no audit-ledger lock, fsync, chain or
counter rescan inside a hook (M5). A name that is not a mokata unit returns before any I/O (L6).
`events.enabled: false` writes nothing, and the report then says "not observed (events disabled)"
rather than inferring anything from the silence (M4).

`mokata audit --routes` reads the events back by type and pairs them:
  followed    — a suggestion, then the same unit engaged with no other prompt between;
  overridden  — a suggestion, then a DIFFERENT unit engaged;
  unanswered  — a suggestion, then nothing engaged before the next prompt or the window's end;
  never fired — units in the catalog that were neither suggested nor engaged in the window.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

SUGGESTED = "suggested"
ENGAGED = "engaged"
KINDS = (SUGGESTED, ENGAGED)
#: Where a record came from. `typed` = a typed `/mokata:<unit>` the prompt hook saw; `skill` = the
#: model's `Skill` call; `cli`/`mcp`/`hook` = a suggestion surface.
VIAS = ("typed", "skill", "cli", "mcp", "hook", "ide")


def _unit(name: Any) -> Optional[str]:
    if not isinstance(name, str) or not name.strip():
        return None
    n = name.strip()
    if ":" in n and not n.startswith("/"):
        plugin, _, n = n.partition(":")          # a `Skill` name: `mokata:spec`; any other plugin's
        if plugin != "mokata":                   # skill is not a mokata unit, and costs no I/O
            return None
    from .catalog import resolve
    try:
        return resolve(n)
    except (OSError, ValueError, KeyError):
        return None                              # an unreadable catalog names no unit: no record


def record_suggested(root: str, unit: Any, via: str) -> bool:
    """A suggestion surface named `unit`. False when nothing was recorded."""
    u = _unit(unit)
    if u is None:
        return False
    return _emit(root, SUGGESTED, u, via, True)


def record_engaged(root: str, name: Any, via: str, readable: bool = True) -> bool:
    """The session engaged a unit (typed slash or `Skill`). An unreadable `Skill` input records
    `unit: null, readable: false`; a name that is not a mokata unit records nothing."""
    if not readable:
        return _emit(root, ENGAGED, None, via, False)
    u = _unit(name)
    if u is None:
        return False
    return _emit(root, ENGAGED, u, via, True)


def skill_name(tool_input: Any) -> Tuple[Optional[str], bool]:
    """(the name a `Skill` call carries, readable). The input shape is not in the hooks reference, so
    the plausible fields are read (`run_intent.pipeline_in_skill_call` reads the same three)."""
    if isinstance(tool_input, dict):
        for field in ("skill", "command", "name"):
            val = tool_input.get(field)
            if isinstance(val, str) and val.strip():
                return val.strip().lstrip("/"), True
    return None, False


def record_skill_call(cwd: str, tool_input: Any) -> bool:
    """The PreToolUse `Skill` branch. A readable name that is not a mokata unit returns before the
    repo is even looked for (L6); an unreadable input is recorded as such, in a mokata repo only."""
    name, readable = skill_name(tool_input)
    if readable and _unit(name) is None:
        return False
    from .gate_hook import find_mokata_root
    root = find_mokata_root(cwd)
    if not root:
        return False
    return record_engaged(root, name, "skill", readable)


def record_typed(root: str, prompt: Any) -> bool:
    """The UserPromptSubmit hook: a prompt that starts with a typed `/mokata:<unit>` engaged it."""
    if not isinstance(prompt, str) or not prompt.lstrip().startswith("/mokata:"):
        return False
    return record_engaged(root, prompt.lstrip().split()[0], "typed")


def _emit(root: str, kind: str, unit: Optional[str], via: str, readable: bool) -> bool:
    """One event straight to the event store. `emit` honours `events.enabled`, refuses a root that
    is not a mokata repo, and never raises (a failed write is recorded by the errors door)."""
    from .events.schema import RouteDecision
    from .events.store import emit
    return emit(root, RouteDecision(kind=kind, unit=unit or "", via=via,
                                    readable=readable)) is not None


# ================================================================================ the report
def pair(events: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Bucket a chronological list of `{kind, unit, via, readable, session}` records. Pure.

    A typed slash then a `Skill` for the same unit with nothing between counts ONCE (dedupe)."""
    out = {"followed": 0, "overridden": 0, "unanswered": 0, "engaged": 0, "suggested": 0,
           "unreadable": 0, "units_seen": set()}
    pending: Dict[str, Optional[str]] = {}
    last_engaged: Dict[str, Tuple[str, str]] = {}
    for e in events:
        sid = str(e.get("session") or "")
        unit = e.get("unit") or None
        if e.get("kind") == SUGGESTED:
            if sid in pending and pending[sid] is not None:
                out["unanswered"] += 1
            pending[sid] = unit
            out["suggested"] += 1
            last_engaged.pop(sid, None)
            if unit:
                out["units_seen"].add(unit)
            continue
        if not e.get("readable", True):
            out["unreadable"] += 1
            continue
        prev = last_engaged.get(sid)
        if prev and prev[0] == unit and prev[1] == "typed" and e.get("via") == "skill":
            continue                                   # the typed slash, then its Skill: once
        last_engaged[sid] = (unit or "", str(e.get("via") or ""))
        out["engaged"] += 1
        if unit:
            out["units_seen"].add(unit)
        want = pending.pop(sid, None)
        if want is not None:
            out["followed" if want == unit else "overridden"] += 1
    out["unanswered"] += sum(1 for v in pending.values() if v is not None)
    return out


def report(root: str, days: int = 30) -> str:
    """`mokata audit --routes`: the buckets over the last `days`, the units never fired, and what
    was not observed. Never infers from silence."""
    import time
    from .events.schema import ROUTE_DECISION
    from .events.store import enabled_for_root, query
    if not enabled_for_root(root):
        return "routes: not observed (events disabled — `settings.events.enabled` is off)"
    start = time.time() - days * 86400
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(start))
    rows = [dict(e.data, session=e.session_id)
            for e in query(root, types=[ROUTE_DECISION], since=since, limit=100000)]
    b = pair(rows)
    from .catalog import load
    never = [u for u in sorted(load()["units"]) if u not in b["units_seen"]]
    failed = write_failures(start)
    lines = [f"routes since {since[:10]} ({len(rows)} record(s); names only, no prompt text)",
             f"  followed:    {b['followed']}",
             f"  overridden:  {b['overridden']}",
             f"  unanswered:  {b['unanswered']}",
             f"  engaged without a suggestion: "
             f"{max(0, b['engaged'] - b['followed'] - b['overridden'])}",
             f"  unreadable Skill calls: {b['unreadable']}"]
    if failed:
        lines.append(f"  never fired: not certain: {failed} event write(s) failed in this window")
    else:
        lines.append(f"  never fired ({len(never)}): {', '.join(never) or 'none'}")
    lines.append("not observed: a skill the model followed without calling `Skill`, prompts "
                 "outside Claude Code, and anything before events were enabled")
    return "\n".join(lines)


#: The module whose swallowed failures are event-store writes (`events.store.emit`'s handler).
EVENTS_MODULE = "mokata.events.store"


def write_failures(start: float, folder: Optional[str] = None) -> int:
    """Event-store write failures the errors door (`mokata.swallow`) recorded since `start` (epoch
    seconds): the `count` column of its rows for `EVENTS_MODULE`, in files named after `start`."""
    import os
    if folder is None:
        from . import swallow
        base = swallow._base(os)
        if base is None:
            return 0
        folder = os.path.join(base, "mokata", "swallowed")
    try:
        names = [n for n in os.listdir(folder) if n.endswith(".log")]
    except OSError:
        return 0
    floor = int(start * 1e9)
    n = 0
    for name in names:
        stamp = name.split("-", 1)[0]
        if not stamp.isdigit() or int(stamp) < floor:
            continue
        try:
            with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as fh:
                for row in fh:
                    f = row.rstrip("\n").split("\t")
                    if len(f) == 5 and f[0] == EVENTS_MODULE and f[4].isdigit():
                        n += int(f[4])
        except OSError:
            continue
    return n
