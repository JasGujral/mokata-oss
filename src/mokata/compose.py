"""L5 + L6 — manual composition and context-aware suggestions.

L5: chain subtasks yourself (e.g. spec -> test, debug -> test) without the full pipeline;
each step still carries its own gate (the chain never bypasses a step's gate). Reuses the
skills registry — no parallel command system.

L6: suggest the relevant command/skill for the current context. SUGGEST only — the
functions return data; they never run anything.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List

from .skills import get_skill


# --------------------------------------------------------------- L5: chaining
@dataclass
class ChainStep:
    skill: str
    gate: str


def plan_chain(skill_names: List[str]) -> List[ChainStep]:
    """Resolve a chain to its steps, each carrying its skill's gate. Raises
    SkillNotFound for an unknown skill (no silent skip).

    Plan-only: `mokata chain` ships the resolved steps + their gates for the human to run;
    there is intentionally no in-process `run_chain` executor (removed pre-0.0.5 as
    production-orphaned — each step runs through its own gated skill, not a bypass loop)."""
    return [ChainStep(name, get_skill(name).gate.id) for name in skill_names]


# ------------------------------------------------------------ L6: suggestions
@dataclass
class SuggestionContext:
    starting_fresh: bool = False
    has_spec: bool = False
    has_failing_test: bool = False
    has_implementation: bool = False
    has_diff: bool = False
    has_bug_report: bool = False
    has_stacktrace: bool = False
    has_perf_issue: bool = False


@dataclass
class Suggestion:
    skill: str
    reason: str


#: The words a suggestion opens with, per observed fact. The UNIT a fact points at is never typed
#: here: it is whichever catalog unit declares the matching signal (`state=` or `phase=`).
_STATE_FACTS = (
    ("has_bug_report", "state", "bug", "a bug report is present"),
    ("has_stacktrace", "state", "stacktrace", "a stack trace is present"),
    ("has_perf_issue", "state", "perf", "a performance concern"),
    ("_fresh", "phase", "start", "no spec yet"),
    ("_spec_no_test", "phase", "spec", "a spec with no failing test"),
    ("_test_no_impl", "state", "failing-test", "a failing test exists"),
    ("has_diff", "state", "diff", "a diff is present"),
)


def suggest(ctx: SuggestionContext) -> List[Suggestion]:
    """Return relevant command/skill suggestions for the context. Never runs them.

    H3/R1 (0.0.31): the unit each fact points at is read from the catalog's routing signals, so a
    skill that declares `state=bug` is suggested for a bug report without a table naming it here."""
    from .catalog import load
    facts = {
        "has_bug_report": ctx.has_bug_report, "has_stacktrace": ctx.has_stacktrace,
        "has_perf_issue": ctx.has_perf_issue, "has_diff": ctx.has_diff,
        "_fresh": ctx.starting_fresh and not ctx.has_spec,
        "_spec_no_test": ctx.has_spec and not ctx.has_failing_test,
        "_test_no_impl": ctx.has_failing_test and not ctx.has_implementation,
    }
    units = load()["units"]
    out: List[Suggestion] = []
    seen = set()
    for flag, key, value, words in _STATE_FACTS:
        if not facts[flag]:
            continue
        for name in sorted(units):
            u = units[name]
            if value in (u.get("signals") or {}).get(key, ()) and name not in seen:
                seen.add(name)
                out.append(Suggestion(name, f"{words}: {u['for']}"))
    return out
