"""D2/D3 — the spec model: acceptance criteria and the tests that trace to them.

A spec is a title plus concrete, testable acceptance criteria (ACs). The AC-mapper and
the completeness gate are built on this; a `TestRef` records which ACs a test covers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..plan_tasks import (ASSUMPTIONS_KEY, CLARIFICATIONS_KEY, TASKS_KEY, Assumption,
                          Clarification, Task, clarify_from_state, tasks_from_state)
from ..spec_scope import SCOPE_KEY, SpecScope, scope_from_dict


# SPEC-ANCHOR (0.0.23 D4) — WHERE an acceptance criterion lives in the code, so the test phase places
# its test without re-exploring the tree. ADVISORY LOCATIONS, never authoritative over live code
# (Jas 2026-07-18): each anchor names the evidence it came from (`source`) and how sure that evidence
# is (`confidence`), and develop RE-VERIFIES it against live code (LIVE-EVIDENCE) — a stale anchor is
# a finding, not a directive.
ANCHOR_IMPL = "impl"                    # the code the AC changes
ANCHOR_TEST_TARGET = "test-target"      # where the AC's test belongs
ANCHOR_REFERENCE = "reference"          # a coarse pointer (a scope glob), not a location
ANCHOR_KINDS = (ANCHOR_IMPL, ANCHOR_TEST_TARGET, ANCHOR_REFERENCE)
#: approach = AP-SD `decisions[].about_code` · blast-radius = brainstorm Lens-1 impact · graph = a
#: graph query · scope = `scope.authorized` fallback · spec = written by the spec's author.
ANCHOR_SOURCES = ("approach", "blast-radius", "graph", "scope", "spec")
ANCHOR_CONFIDENCE = ("high", "medium", "low")


@dataclass(frozen=True)
class CodeAnchor:
    file: str
    symbol: str = ""
    kind: str = ANCHOR_IMPL
    source: str = "spec"
    confidence: str = "medium"

    @property
    def key(self) -> "tuple":
        return (self.file, self.symbol, self.kind)

    def label(self) -> str:
        return f"{self.file}:{self.symbol}" if self.symbol else self.file

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"file": self.file}
        if self.symbol:
            out["symbol"] = self.symbol
        out.update({"kind": self.kind, "source": self.source, "confidence": self.confidence})
        return out

    @classmethod
    def from_dict(cls, d: Any) -> "CodeAnchor":
        """STRICT. An anchor that is not the shape above raises `ValueError`, so a persisted spec
        carrying one reads as MALFORMED (`spec_gate.read_emitted_spec`) — refused loudly, never
        silently dropped (pre-1.0: no shims, and never a quiet loss of what a user wrote)."""
        if not isinstance(d, dict):
            raise ValueError("a code anchor must be an object {file, symbol?, kind, source, "
                             "confidence}")
        f = d.get("file")
        if not isinstance(f, str) or not f.strip():
            raise ValueError("a code anchor needs a non-empty `file`")
        sym = d.get("symbol", "") or ""
        kind = d.get("kind", ANCHOR_IMPL)
        source = d.get("source", "spec")
        conf = d.get("confidence", "medium")
        if not isinstance(sym, str):
            raise ValueError(f"anchor {f}: `symbol` must be a string")
        if kind not in ANCHOR_KINDS:
            raise ValueError(f"anchor {f}: kind {kind!r} is not one of {', '.join(ANCHOR_KINDS)}")
        if source not in ANCHOR_SOURCES:
            raise ValueError(f"anchor {f}: source {source!r} is not one of "
                             f"{', '.join(ANCHOR_SOURCES)}")
        if conf not in ANCHOR_CONFIDENCE:
            raise ValueError(f"anchor {f}: confidence {conf!r} is not one of "
                             f"{', '.join(ANCHOR_CONFIDENCE)}")
        return cls(file=f.strip(), symbol=sym.strip(), kind=kind, source=source, confidence=conf)


# 0.0.25 Lane D — the UI acceptance-criterion FORM (research 2026-10-16, item 6). A UI criterion
# states its BEHAVIOUR (Given/When/Then, in `text`) AND what the user sees in every state the UI can
# be in. A spec that says only the happy path ships a component whose loading, empty, error and
# disabled states nobody decided — so the completeness gate refuses a UI criterion without the full
# matrix. A state that genuinely cannot occur is still written down: `"n/a — <why>"`.
AC_KIND_BEHAVIOUR = "behaviour"
AC_KIND_UI = "ui"
AC_KINDS = (AC_KIND_BEHAVIOUR, AC_KIND_UI)
UI_STATES = ("default", "loading", "empty", "error", "disabled")


@dataclass
class AcceptanceCriterion:
    id: str
    text: str = ""
    # SPEC-ANCHOR — additive, serialized ONLY when set, so an anchorless AC's bytes are unchanged.
    anchors: List[CodeAnchor] = field(default_factory=list)
    # 0.0.25 Lane D — `ui` criteria carry a state matrix {state: what the user sees}. Serialized only
    # for a UI criterion; a behaviour criterion has no `kind`/`states` keys on disk.
    kind: str = AC_KIND_BEHAVIOUR
    states: Dict[str, str] = field(default_factory=dict)
    # 0.0.31 S2 — the approved change-page items (`u:`/`x:`/`p:`/`e:` ids) this criterion covers.
    # Serialized only when set: a criterion of a no-page run keeps today's bytes.
    covers: List[str] = field(default_factory=list)
    # 0.0.31 change form — how this criterion changes the record (`added`, `modified`, `removed`)
    # and, for a modified/removed one, the landed criterion it replaces (`<run_id>/<ac_id>`).
    # Serialized only when not the default: an `added` criterion keeps today's bytes.
    change: str = "added"
    supersedes: str = ""

    def missing_states(self) -> List[str]:
        """For a UI criterion, the states (in :data:`UI_STATES` order) with no stated expectation;
        always ``[]`` for a behaviour criterion."""
        if self.kind != AC_KIND_UI:
            return []
        return [st for st in UI_STATES if not str(self.states.get(st, "")).strip()]

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"id": self.id, "text": self.text}
        if self.anchors:
            out["anchors"] = [a.to_dict() for a in self.anchors]
        if self.kind == AC_KIND_UI:
            out["kind"] = AC_KIND_UI
            out["states"] = {st: self.states[st] for st in UI_STATES if st in self.states}
        if self.covers:
            out["covers"] = list(self.covers)
        if self.change != "added":
            out["change"] = self.change
        if self.supersedes:
            out["supersedes"] = self.supersedes
        return out

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "AcceptanceCriterion":
        """STRICT, like the anchors: an unknown `kind`, a non-object `states`, a state outside
        :data:`UI_STATES`, or a state matrix on a behaviour criterion raises `ValueError`, so a
        malformed spec is refused loudly at the surface rather than judged as something else."""
        raw = d.get("anchors", [])
        if not isinstance(raw, list):
            raise ValueError(f"criterion {d.get('id')}: `anchors` must be a list")
        kind = d.get("kind", AC_KIND_BEHAVIOUR) or AC_KIND_BEHAVIOUR
        if kind not in AC_KINDS:
            raise ValueError(f"criterion {d.get('id')}: kind {kind!r} is not one of "
                             f"{', '.join(AC_KINDS)}")
        states = d.get("states", {}) or {}
        if not isinstance(states, dict):
            raise ValueError(f"criterion {d.get('id')}: `states` must be an object "
                             f"{{{', '.join(UI_STATES)}}}")
        unknown = sorted(str(k) for k in states if k not in UI_STATES)
        if unknown:
            raise ValueError(f"criterion {d.get('id')}: unknown UI state(s) {', '.join(unknown)} "
                             f"— the states are {', '.join(UI_STATES)}")
        if states and kind != AC_KIND_UI:
            raise ValueError(f"criterion {d.get('id')}: `states` belong to a UI criterion — set "
                             f"\"kind\": \"ui\"")
        for st, val in states.items():
            if not isinstance(val, str):
                raise ValueError(f"criterion {d.get('id')}: state {st!r} must be text")
        return cls(id=d["id"], text=d.get("text", ""),
                   anchors=[CodeAnchor.from_dict(a) for a in raw],
                   kind=kind, states=dict(states), covers=covers_of(d, f"criterion {d.get('id')}"),
                   **change_of(d))


def covers_of(d: Dict[str, Any], where: str) -> List[str]:
    """0.0.31 S2 — a `covers` list of page-item ids, STRICT: anything but a list of strings is
    refused in words (a malformed cover must not read as "covers nothing")."""
    raw = d.get("covers", []) or []
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
        raise ValueError(f"{where}: `covers` must be a list of page-item ids")
    return list(dict.fromkeys(raw))


#: The change form of a criterion (0.0.31): what it does to the record.
AC_CHANGES = ("added", "modified", "removed")


def change_of(d: Dict[str, Any]) -> Dict[str, str]:
    """`{change, supersedes}` of one criterion dict, strictly: an unknown `change` is refused, a
    modified/removed criterion must name the criterion it replaces (`<run_id>/<ac_id>`), and an
    added one may not name one."""
    from .spec_living import split_ref
    where = f"criterion {d.get('id')}"
    change = d.get("change") or "added"
    sup = d.get("supersedes") or ""
    if change not in AC_CHANGES:
        raise ValueError(f"{where}: change {change!r} is not one of {', '.join(AC_CHANGES)}")
    if not isinstance(sup, str):
        raise ValueError(f"{where}: `supersedes` must be `<run_id>/<criterion_id>`")
    if change == "added" and sup:
        raise ValueError(f"{where}: an added criterion replaces nothing — set `change` to "
                         f"modified or removed, or drop `supersedes`")
    if change != "added":
        if not sup:
            raise ValueError(f"{where}: a {change} criterion names the criterion it replaces in "
                             f"`supersedes` (`<run_id>/<criterion_id>`)")
        split_ref(sup)
    return {"change": change, "supersedes": sup}


@dataclass
class TestRef:
    name: str
    ac_ids: List[str] = field(default_factory=list)
    path: str = ""
    line: int = 0
    resolved_from: str = ""     # L9 r4 — the bare name this was resolved from at emit ("" = as given)


@dataclass
class Spec:
    title: str
    criteria: List[AcceptanceCriterion] = field(default_factory=list)
    approach: Optional[str] = None       # the approved-approach name, if known
    source: str = ""
    # DK.S0 — the domains-in-play, classified at brainstorm from the approach's graph surface and
    # persisted here as a FIRST-CLASS constraint beside the ACs + approach (human-approved +
    # legible). develop/review engage EXACTLY these; a domain reached only later amends the spec.
    # A JSON field only — the store SCHEMA is untouched; a legacy spec with no key reads as [].
    domains: List[str] = field(default_factory=list)
    # SI-DEV — the MACHINE-CHECKABLE scope: the paths this spec authorized, and the items it
    # explicitly DEFERRED (each carrying the paths/markers a hook can recognise it by). The gate
    # hook enforces exactly this and nothing more; a spec with no scope (every spec written before
    # SI-DEV) reads as None and is NOT policed. Additive, like `domains` above: a JSON field only,
    # serialized ONLY when set, so a scope-less spec's persisted bytes are unchanged.
    scope: Optional["SpecScope"] = None
    # R2 (0.0.26) — the TASK PLAN: ordered tasks, each with its ACs and its own write scope, approved
    # with the ACs and sealed by the plan hash (`plan_tasks`). Always serialized: the new shape.
    tasks: List["Task"] = field(default_factory=list)
    # R3 (0.0.26) — the capped clarify record (<= `plan_tasks.CLARIFY_CAP` questions, each with its
    # recommended answer) and the stated assumptions the spec proceeds on.
    clarifications: List["Clarification"] = field(default_factory=list)
    assumptions: List["Assumption"] = field(default_factory=list)
    # 0.0.32 G1 (`SPEC-NON-GOALS-KEY`) — what this change will NOT do. Required at emit
    # (`emit.require_non_goals`); `[]` is a stated "none", None is "never stated" (a spec persisted
    # before G1). Serialized whenever stated — `[]` included — so the plan hash seals the answer.
    non_goals: Optional[List[str]] = None
    # 0.0.31 X1 (SX-6, D36 a) — the small-change route: `{name, base, branch, at}`, set ONLY on a
    # small spec, so every other spec's bytes (and its plan hash) are unchanged. Sealed by the plan
    # hash like every key outside `UNHASHED`.
    route: Optional[Dict[str, Any]] = None
    # 0.0.31 S2 — the approved change-page item set `[{id, label, kind, basis, target, …}]`, written
    # ONLY by `spec_commit` (the hand-off's set ∪ the previous spec's), never from a payload, so a CI
    # checkout with no `temp_local/` still checks it. Serialized only when non-empty.
    page_items: List[Dict[str, Any]] = field(default_factory=list)
    # L9 r3 — set ONLY by `committed_specs.load_committed`: the spec was read from the tracked
    # `.mokata/specs/` and `tests` is its OWN AC -> test map (None = the file records none, so its
    # tests cannot be graded). Never serialized by `to_dict`: the committed file carries the map.
    committed: bool = False
    tests: Optional[List[Any]] = None
    # 0.0.31 change form — the run this spec was emitted in, read from the record (the corpus
    # entry's or the committed file's `run_id`); "" when it records none. Never serialized by
    # `to_dict`, so no sealed plan hash moves.
    run_id: str = ""

    @property
    def ac_ids(self) -> List[str]:
        return [c.id for c in self.criteria]

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "title": self.title,
            "criteria": [c.to_dict() for c in self.criteria],
            "approach": self.approach,
            "domains": list(self.domains),
        }
        if self.scope is not None:
            out[SCOPE_KEY] = self.scope.to_dict()
        out[TASKS_KEY] = [t.to_dict() for t in self.tasks]
        out[CLARIFICATIONS_KEY] = [q.to_dict() for q in self.clarifications]
        out[ASSUMPTIONS_KEY] = [a.to_dict() for a in self.assumptions]
        if self.route is not None:
            out["route"] = dict(self.route)
        if self.page_items:
            out["page_items"] = [dict(i) for i in self.page_items]
        if self.non_goals is not None:
            out["non_goals"] = list(self.non_goals)
        return out

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Spec":
        return cls(
            title=d.get("title", ""),
            criteria=[AcceptanceCriterion.from_dict(c) for c in d.get("criteria", [])],
            approach=d.get("approach"),
            source=d.get("source", ""),
            domains=list(d.get("domains", [])),
            scope=scope_from_dict(d.get(SCOPE_KEY)),
            tasks=list(tasks_from_state(d.get(TASKS_KEY))),
            clarifications=list(clarify_from_state(d.get(CLARIFICATIONS_KEY),
                                                   d.get(ASSUMPTIONS_KEY))[0]),
            assumptions=list(clarify_from_state(d.get(CLARIFICATIONS_KEY),
                                                d.get(ASSUMPTIONS_KEY))[1]),
            non_goals=non_goals_in(d),
            route=_route_from(d.get("route")),
            page_items=[dict(i) for i in d.get("page_items") or [] if isinstance(i, dict)],
            run_id=str(d.get("run_id") or ""),
        )


def _route_from(raw: Any) -> Optional[Dict[str, Any]]:
    """STRICT: a `route` that is not `{name: "small", base, branch, at}` raises ValueError, so the
    spec reads as MALFORMED and is refused loudly."""
    if raw is None:
        return None
    if (not isinstance(raw, dict) or raw.get("name") != "small"
            or not all(isinstance(raw.get(k), str) and raw.get(k) for k in ("base", "branch"))
            or not isinstance(raw.get("at"), (int, float))):
        raise ValueError("a spec's `route` must be {name: \"small\", base, branch, at}")
    return dict(raw)


def non_goals_in(d: Dict[str, Any]) -> Optional[List[str]]:
    """0.0.32 G1 — a spec dict's `non_goals`: None when the key is absent (never stated), else STRICT:
    a list of non-empty strings (each stripped), `[]` for a stated "none". Anything else is refused
    in words, so a malformed answer never reads as one."""
    if "non_goals" not in d:
        return None
    raw = d["non_goals"]
    if not isinstance(raw, list) or not all(isinstance(x, str) and x.strip() for x in raw):
        raise ValueError("the spec: `non_goals` must be a list of non-empty strings (what this "
                         "change will not do; [] states there are none)")
    return [x.strip() for x in raw]
