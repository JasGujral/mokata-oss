"""0.0.31 S1-0 — the GAIN RULE, written before any run (J14): does an upgrade earn its place?

Every skills upgrade (`Upgrade: <id>` commit) is graded against the SAME mokata with that one
commit reverted (the `minus:<id>` arm IS the removal). Per upgrade, over its gain tasks and the
repeats of each:

  gain     solved(mokata) - solved(minus) >= GAIN_SOLVED_MIN, summed over its tasks, and no task
           regresses (fewer solves with the upgrade than without);
       or  equal solves, median tokens(mokata) <= TOKEN_RATIO x median tokens(minus), no regression.
  no gain  anything else — a TIE INCLUDED. An upgrade that changes nothing measurable is reverted.

A `non-inferiority` upgrade (SX-5, the shared layers) asks the opposite question — is layered at
least as good as inline: solved(mokata) >= solved(minus) on every task and median tokens strictly
lower. Anything else is no gain.

`verdict` is a PURE function of the raw rows: no file, no clock, no model. The CLI wraps it
(`python -m bench.ab verdict --out <dir>`) and prints one `git revert <sha>` per no-gain upgrade.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import statistics
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

GAIN_SOLVED_MIN = 2
TOKEN_RATIO = 0.9
MINUS = "minus:"
GAIN, NO_GAIN = "gain", "no gain"
KINDS = ("capability", "prose", "non-inferiority")


def minus_arm(upgrade_id: str) -> str:
    return f"{MINUS}{upgrade_id}"


def _field(row: Any, name: str) -> Any:
    return row.get(name) if isinstance(row, Mapping) else getattr(row, name)


def _tokens(row: Any) -> Optional[float]:
    usage = _field(row, "usage") or {}
    if not usage:
        return None
    return float(usage.get("context_tokens", 0) + usage.get("output_tokens", 0))


def _median(xs: List[float]) -> Optional[float]:
    return statistics.median(xs) if xs else None


def _tally(rows: Iterable[Any], arm: str, tasks: Sequence[str]) -> Dict[str, Any]:
    mine = [r for r in rows if _field(r, "arm") == arm and _field(r, "task") in tasks
            and not _field(r, "contamination")]
    per_task = {t: sum(bool(_field(r, "solved")) for r in mine if _field(r, "task") == t)
                for t in tasks}
    toks = [t for t in (_tokens(r) for r in mine) if t is not None]
    return {"runs": len(mine), "solved": sum(per_task.values()), "per_task": per_task,
            "median_tokens": _median(toks)}


def verdict(rows: Sequence[Any], upgrade_id: str, tasks: Sequence[str],
            kind: str = "capability") -> Dict[str, Any]:
    """The verdict for ONE upgrade over its `tasks`. Never "gain" on missing data."""
    if kind not in KINDS:
        raise ValueError(f"unknown upgrade kind {kind!r}; known: {KINDS}")
    m = _tally(rows, "mokata", tasks)
    x = _tally(rows, minus_arm(upgrade_id), tasks)
    out = {"id": upgrade_id, "kind": kind, "tasks": list(tasks), "mokata": m, "minus": x}
    if not tasks or not m["runs"] or not x["runs"] or m["runs"] != x["runs"]:
        return dict(out, verdict=NO_GAIN,
                    reason=f"incomplete: {m['runs']} mokata run(s) vs {x['runs']} minus run(s)")
    regressed = sorted(t for t in tasks if m["per_task"][t] < x["per_task"][t])
    mt, xt = m["median_tokens"], x["median_tokens"]
    if kind == "non-inferiority":
        ok = not regressed and m["solved"] >= x["solved"] and mt is not None and xt is not None \
            and mt < xt
        why = (f"layered {m['solved']} vs inline {x['solved']} solved, median tokens {mt} vs {xt}"
               + (f", regressed on {regressed}" if regressed else ""))
        return dict(out, verdict=GAIN if ok else NO_GAIN, reason=why)
    if regressed:
        return dict(out, verdict=NO_GAIN, reason=f"regressed on {regressed}")
    delta = m["solved"] - x["solved"]
    if delta >= GAIN_SOLVED_MIN:
        return dict(out, verdict=GAIN, reason=f"+{delta} solved over {len(tasks)} task(s)")
    if delta == 0 and mt is not None and xt is not None and xt > 0 and mt <= TOKEN_RATIO * xt:
        return dict(out, verdict=GAIN, reason=f"equal solves, median tokens {mt} <= "
                                              f"{TOKEN_RATIO} x {xt}")
    return dict(out, verdict=NO_GAIN, reason=f"{delta:+d} solved, median tokens {mt} vs {xt} "
                                             f"(a tie is no gain)")


def verdicts(rows: Sequence[Any], upgrades: Mapping[str, Mapping[str, Any]]) -> Dict[str, Any]:
    """Every upgrade's verdict. `upgrades` is `{id: {"tasks": [...], "kind": ...}}`."""
    return {uid: verdict(rows, uid, list(u["tasks"]), u.get("kind", "capability"))
            for uid, u in sorted(upgrades.items())}


def no_gain_ids(result: Mapping[str, Mapping[str, Any]]) -> List[str]:
    return sorted(uid for uid, v in result.items() if v["verdict"] != GAIN)


#: A reason short enough to be "ok" or "noise" is not a reason.
MIN_REASON = 40


def check_shipped(result: Mapping[str, Mapping[str, Any]], shipped: Iterable[str],
                  exceptions: Mapping[str, Any]) -> "tuple[List[str], List[str]]":
    """`(refusals, kept)` for the release check. A no-gain upgrade still shipped is refused unless
    `exceptions` (the human's recorded ruling, `exceptions.json`) names it with a reason. An entry
    for anything not graded no-gain is refused too, so the record cannot outlive its verdict."""
    shipped = set(shipped)
    no_gain = set(no_gain_ids(result))
    refusals, kept = [], []
    for uid in sorted(exceptions):
        reason = exceptions[uid]
        if uid not in no_gain:
            refusals.append(f"{uid}: an exception for an upgrade not graded no gain (stale record)")
        elif not isinstance(reason, str) or len(reason.strip()) < MIN_REASON:
            refusals.append(f"{uid}: an exception needs a reason of at least {MIN_REASON} characters")
    for uid in sorted(no_gain & shipped):
        if uid in exceptions and not any(r.startswith(uid + ":") for r in refusals):
            kept.append(f"{uid}: kept by exception — {exceptions[uid].strip()}")
        elif uid not in exceptions:
            refusals.append(f"{uid}: no gain and still shipped")
    return refusals, kept


__all__ = ["GAIN_SOLVED_MIN", "TOKEN_RATIO", "GAIN", "NO_GAIN", "KINDS", "MIN_REASON", "minus_arm",
           "verdict", "verdicts", "no_gain_ids", "check_shipped"]
