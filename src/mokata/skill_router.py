"""R1 (0.0.31) — the one router: free text (+ context) -> at most three mokata units, or none.

One lexical scorer, two indexes. The scorer (`Model`, `stem`, `tokens`) is the one the skill-trigger
gate has graded since 0.0.26 (`scripts/skill_evals.py` imports it from here): IDF-weighted stem and
bigram overlap with each unit's `Engage when` half, a penalty for its `Do NOT` half. The listing
gate scores what Claude Code lists; the router scores every catalog unit with routing text (skills,
slash commands, CLI commands outside `maintainer`), from the precomputed index in `catalog.json`.

`route(prompt, ctx)` is PURE over (prompt, ctx, catalog): no model, no key, no network, no clock,
no file read beyond the packaged catalog. A `match` needs the top score at or above `FLOOR` AND a
lead of at least `MARGIN` over the runner-up; both are read from the catalog (copied there from
`router_floor.json`, chosen on the development corpus and graded on held-out data). Anything else
is `no-confident-match`, naming the two nearest units and what separates them — an absent
suggestion is a correct answer, a wrong one is not.

Context only ADDS: a changed file matching a unit's `files` signal, a state the caller observed
(`failing-test`, `stacktrace`, `diff`, `bug`, `perf`), the run's stage in a unit's `phase` signal,
or a domain in play. `context_for(root)` builds the CLI/MCP context; `hook_context(root, session)`
builds the prompt hook's, which reads the bound run's stage and nothing else.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import fnmatch
import math
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

# ---------------------------------------------------------------------------------------------
# The lexical scorer (moved from scripts/skill_evals.py, unchanged in behaviour).
# ---------------------------------------------------------------------------------------------

PREFIX = re.compile(r"^\s*mokata\s*·\s*", re.I)
NEGATION_WORD = re.compile(r"\b(?:do not|not|never)\b", re.I)
CLAUSE = re.compile(r"(?<=[.;])\s+")

STOPWORDS = frozenset("""
a about above after again against all already also am an and any are as at be because been before
being below between both but by can could did do does doing done down during each either else etc
every few for from further had has have having he her here hers him his how i if in into is it its
itself just me more most my no nor not now of off on once only or other our ours out over own per
same she should so some such than that the their theirs them then there these they this those
through to too under until up upon us very via was we were what whatever when where whether which
while who whom why will with within without would yet you your yours e.g i.e eg ie
mokata engage user asks ask want wants wanted please let lets make sure its it's i'm i've don't
can't won't let's s t
""".split())

_WORD = re.compile(r"[a-z0-9][a-z0-9+#]*")
_DOUBLE = re.compile(r"([b-df-hj-kmnp-rtv-y])\1$")


def stem(word: str) -> str:
    w = word.lower()
    if len(w) > 4 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    for suffix in ("ing", "ed"):
        if len(w) > len(suffix) + 2 and w.endswith(suffix):
            w = w[:-len(suffix)]
            if _DOUBLE.search(w):
                w = w[:-1]
            break
    if len(w) > 3 and w.endswith("e"):
        w = w[:-1]
    return w


def tokens(text: str) -> List[str]:
    """Content stems in order (stopwords dropped). Hyphen/slash/underscore split words."""
    out = []
    for raw in _WORD.findall(text.lower().replace("_", " ")):
        if raw in STOPWORDS or len(raw) < 2:
            continue
        out.append(stem(raw))
    return out


def bigrams(seq: Sequence[str]) -> set:
    return {(a, b) for a, b in zip(seq, seq[1:])}


class Unit:
    """A unit's listing text: `description` (what it is for) + `when_to_use` (engage/not).

    Plain slotted classes here, not dataclasses: this module is on the cold prompt hook's path
    (RT-7), where each dataclass costs an `exec` per generated method (R6's ceiling)."""
    __slots__ = ("name", "kinds", "paths", "description", "when_to_use", "twins_agree")

    def __init__(self, name: str, kinds: List[str], paths: List[str], description: str,
                 when_to_use: str, twins_agree: bool = True) -> None:
        self.name, self.kinds, self.paths = name, kinds, paths
        self.description, self.when_to_use, self.twins_agree = description, when_to_use, twins_agree

    @property
    def listing(self) -> str:
        return (self.description + " " + self.when_to_use).strip()

    def _split(self) -> Tuple[str, str]:
        """(engage half, boundary half). A clause (split at `.`/`;`) is cut at its first negation
        (`do not`, `not`, `never`): the words after it are a boundary."""
        body = PREFIX.sub("", self.description) + " " + self.when_to_use
        pos, neg = [], []
        for clause in CLAUSE.split(body):
            m = NEGATION_WORD.search(clause)
            if m:
                pos.append(clause[:m.start()])
                neg.append(clause[m.end():])
            else:
                pos.append(clause)
        return " . ".join(pos), " . ".join(neg)

    @property
    def engage_text(self) -> str:
        return self._split()[0]

    @property
    def negative_text(self) -> str:
        return self._split()[1]


class Model:
    """IDF-weighted lexical overlap between a prompt and each unit's listing text."""

    BIGRAM_WEIGHT = 1.5
    NEGATIVE_WEIGHT = 0.5

    def __init__(self, units: Dict[str, Unit]):
        self.units = units
        self.pos: Dict[str, set] = {}
        self.neg: Dict[str, set] = {}
        self.pos_bi: Dict[str, set] = {}
        for name, u in units.items():
            seq = tokens(name.replace("-", " ")) + tokens(u.engage_text)
            self.pos[name] = set(seq)
            self.pos_bi[name] = bigrams(tokens(u.engage_text))
            self.neg[name] = set(tokens(u.negative_text)) - self.pos[name]
        self._idf()

    def _idf(self) -> None:
        n = len(self.pos)
        df: Dict[str, int] = {}
        for s in self.pos.values():
            for t in s:
                df[t] = df.get(t, 0) + 1
        self.idf = {t: math.log((n + 1) / (c + 0.5)) for t, c in df.items()}
        self._default_idf = math.log((n + 1) / 0.5)

    # -- the precomputed index (catalog.json) ------------------------------------------------
    def to_index(self) -> Dict[str, Any]:
        return {name: {"pos": sorted(self.pos[name]), "neg": sorted(self.neg[name]),
                       "bi": sorted([a, b] for a, b in self.pos_bi[name])}
                for name in sorted(self.pos)}

    @classmethod
    def from_index(cls, index: Dict[str, Any]) -> "Model":
        m = cls.__new__(cls)
        m.units = {name: None for name in index}
        m.pos = {n: set(v["pos"]) for n, v in index.items()}
        m.neg = {n: set(v["neg"]) for n, v in index.items()}
        m.pos_bi = {n: {(a, b) for a, b in v["bi"]} for n, v in index.items()}
        m._idf()
        return m

    def w(self, t: str) -> float:
        return self.idf.get(t, self._default_idf)

    def score(self, prompt: str, name: str) -> float:
        seq = tokens(prompt)
        return self._score(seq, set(seq), bigrams(seq), name)

    def _score(self, seq, ts, bi, name: str) -> float:
        s = sum(self.w(t) for t in ts & self.pos[name])
        s += self.BIGRAM_WEIGHT * len(bi & self.pos_bi[name])
        s -= self.NEGATIVE_WEIGHT * sum(self.w(t) for t in ts & self.neg[name])
        return round(s, 4)

    def ranking(self, prompt: str) -> List[Tuple[str, float]]:
        seq = tokens(prompt)
        ts, bi = set(seq), bigrams(seq)
        scored = [(name, self._score(seq, ts, bi, name)) for name in self.pos]
        return sorted(scored, key=lambda x: (-x[1], x[0]))

    def rank(self, prompt: str, name: str) -> int:
        for i, (n, _s) in enumerate(self.ranking(prompt), 1):
            if n == name:
                return i
        return len(self.pos) + 1

    def overlap(self, a: str, b: str) -> float:
        sa, sb = self.pos[a], self.pos[b]
        union = sum(self.w(t) for t in sa | sb)
        return round(sum(self.w(t) for t in sa & sb) / union, 4) if union else 0.0

    def overlaps(self) -> List[Tuple[float, str, str]]:
        names = sorted(self.pos)
        out = [(self.overlap(a, b), a, b) for i, a in enumerate(names) for b in names[i + 1:]]
        return sorted(out, reverse=True)


# ---------------------------------------------------------------------------------------------
# The router.
# ---------------------------------------------------------------------------------------------

MATCH = "match"
NO_MATCH = "no-confident-match"
MAX_CANDIDATES = 3
#: What one observed context fact adds to a unit whose signal names it. A prompt with no routing
#: words of its own cannot reach FLOOR on a stage alone (PHASE_BOOST < FLOOR); a changed migration
#: file or a stack trace is strong enough to lead.
STATE_BOOST = 3.0
FILE_BOOST = 3.0
PHASE_BOOST = 1.0
DOMAIN_BOOST = 2.0


class RouteContext:
    """What the caller observed. Every field is optional; an empty context routes on words alone.
    Immutable and compared by value. `changed_files` are repo NAMES (posix, as `git status` spells
    them)."""
    __slots__ = ("stage", "changed_files", "state", "domains")

    def __init__(self, stage: str = "", changed_files: Tuple[str, ...] = (),
                 state: Tuple[str, ...] = (), domains: Tuple[str, ...] = ()) -> None:
        for k, v in (("stage", stage), ("changed_files", tuple(changed_files)),
                     ("state", tuple(state)), ("domains", tuple(domains))):
            object.__setattr__(self, k, v)

    def __setattr__(self, key: str, value: Any) -> None:
        raise AttributeError(f"RouteContext is immutable ({key})")

    def _key(self) -> Tuple[Any, ...]:
        return (self.stage, self.changed_files, self.state, self.domains)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, RouteContext) and self._key() == other._key()

    def __hash__(self) -> int:
        return hash(self._key())

    def __repr__(self) -> str:
        return "RouteContext(stage=%r, changed_files=%r, state=%r, domains=%r)" % self._key()


class Answer:
    __slots__ = ("status", "candidates", "nearest", "separator", "scores")

    def __init__(self, status: str, candidates: Optional[List[Dict[str, Any]]] = None,
                 nearest: Optional[List[str]] = None, separator: str = "",
                 scores: Optional[List[Tuple[str, float]]] = None) -> None:
        self.status, self.separator = status, separator
        self.candidates = list(candidates or [])
        self.nearest = list(nearest or [])
        self.scores = list(scores or [])

    def __eq__(self, other: object) -> bool:
        return (isinstance(other, Answer) and self.to_dict() == other.to_dict()
                and self.scores == other.scores)

    def __repr__(self) -> str:
        return f"Answer({self.to_dict()!r})"

    @property
    def top(self) -> Optional[str]:
        return self.candidates[0]["name"] if self.status == MATCH and self.candidates else None

    def to_dict(self) -> Dict[str, Any]:
        return {"status": self.status, "candidates": [dict(c) for c in self.candidates],
                "nearest": list(self.nearest), "separator": self.separator}


def _signals(unit: Dict[str, Any]) -> Dict[str, List[str]]:
    return unit.get("signals") or {}


def _boost(unit: Dict[str, Any], ctx: RouteContext) -> Tuple[float, List[str]]:
    sig = _signals(unit)
    add, why = 0.0, []
    states = [s for s in ctx.state if s in sig.get("state", ())]
    if states:
        add += STATE_BOOST * len(states)
        why.append("state: " + ", ".join(states))
    globs = sig.get("files", ())
    hit = next((f for f in ctx.changed_files
                if any(fnmatch.fnmatchcase(f, g) for g in globs)), None)
    if hit:
        add += FILE_BOOST
        why.append(f"changed file: {hit}")
    if ctx.stage and ctx.stage in sig.get("phase", ()):
        add += PHASE_BOOST
        why.append(f"after {ctx.stage}")
    if unit["name"] in ctx.domains:
        add += DOMAIN_BOOST
        why.append("domain in play")
    return add, why


def _phase_part(unit: Dict[str, Any], ctx: RouteContext) -> float:
    """What `_boost` added for the stage alone (the one boost that may not clear FLOOR)."""
    return PHASE_BOOST if ctx.stage and ctx.stage in _signals(unit).get("phase", ()) else 0.0


def invocation(unit: Dict[str, Any]) -> str:
    """How a person runs the unit: its slash command AS INSTALLED (`plugin_runtime.slash_command`,
    the one door), else its CLI form."""
    inv = unit.get("invocations") or {}
    if inv.get("slash"):
        from .plugin_runtime import slash_command
        return slash_command(inv["slash"])
    return inv.get("cli") or ""


def route(prompt: str, ctx: Optional[RouteContext] = None, catalog: Optional[Dict[str, Any]] = None,
          *, floor: Optional[float] = None, margin: Optional[float] = None) -> Answer:
    """Rank every routable unit for `prompt` under `ctx`. Pure: the same (prompt, ctx, catalog)
    always gives the same answer, in any unit order (ties break on the unit name)."""
    from . import catalog as _catalog
    cat = catalog if catalog is not None else _catalog.load()
    ctx = ctx or RouteContext()
    model = _catalog.router_model(cat)
    units = cat["units"]
    rt = cat.get("router") or {}
    floor = rt.get("floor", 7.0) if floor is None else floor
    margin = rt.get("margin", 2.0) if margin is None else margin
    seq = tokens(prompt or "")
    ts, bi = set(seq), bigrams(seq)
    words = {}
    for raw in _WORD.findall((prompt or "").lower().replace("_", " ")):
        if raw not in STOPWORDS and len(raw) >= 2:
            words.setdefault(stem(raw), raw)
    scored: List[Tuple[str, float, List[str]]] = []
    phase_only: Dict[str, float] = {}
    for name in sorted(model.pos):
        s = model._score(seq, ts, bi, name)
        add, why = _boost(units[name], ctx)
        phase_only[name] = _phase_part(units[name], ctx)
        matched = [raw for t, raw in words.items() if t in model.pos[name]]
        if matched:
            why = ["matched: " + " ".join(matched)] + why
        scored.append((name, round(s + add, 4), why))
    scored.sort(key=lambda x: (-x[1], x[0]))
    top = scored[:MAX_CANDIDATES]
    ranking = [(n, s) for n, s, _w in scored[:5]]
    first, second = scored[0][1], (scored[1][1] if len(scored) > 1 else 0.0)
    # A tie is never confident (RT-9), whatever MARGIN the floor file carries.
    # R2 (H3R1-CUT-LOWS): the stage is the weakest fact there is. It may rank and break ties, but the
    # FLOOR, the MARGIN and the candidate list are all judged on scores WITHOUT it; measured with the
    # live hook's context it was the one boost that created wrong fires (held-out precision .8984).
    base = {n: s - phase_only[n] for n, s, _w in scored}
    top_name = scored[0][0]
    rest = max((v for n, v in base.items() if n != top_name), default=0.0)
    if (base[top_name] >= floor and first > second and first - second >= margin
            and base[top_name] - rest >= margin):
        cands = [{"name": n, "invocation": invocation(units[n]), "why": "; ".join(w),
                  "gate": units[n].get("gate")}
                 for n, s, w in top if base[n] >= floor or n == top[0][0]]
        return Answer(MATCH, cands[:MAX_CANDIDATES], [], "", ranking)
    a, b = scored[0][0], scored[1][0]
    sep = f"{a}: {units[a].get('for', '')} | {b}: {units[b].get('for', '')}"
    return Answer(NO_MATCH, [], [a, b], sep, ranking)


# ---------------------------------------------------------------------------------------------
# Context builders (kept apart from `route`, which stays pure).
# ---------------------------------------------------------------------------------------------

def _changed_files(root: str) -> Tuple[str, ...]:
    from .session_worktrees import _git_bytes
    code, out = _git_bytes(root, "status", "--porcelain", "-z", "--untracked-files=all")
    if code != 0:
        return ()
    files: List[str] = []
    parts = out.decode("utf-8", "replace").split("\0")
    i = 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        files.append(entry[3:])
        if entry[0] in "RC":            # a rename/copy carries its source as the next field
            i += 1
    return tuple(sorted(set(files)))


def context_for(root: str, *, state: Iterable[str] = (), run: str = "",
                session: str = "") -> RouteContext:
    """The CLI/MCP `suggest` context: the resolved run's stage (`hints.derive`), the working
    tree's changed files, and the domains those files put in play."""
    import os
    stage = ""
    try:
        from .hints import derive
        from .progress_events import current_stage
        from .tdd_state import state_dir
        rid = (derive(os.path.abspath(root), run=run, session=session).get("subject") or {}).get("run")
        if rid:
            stage = current_stage(state_dir(root), rid, default="")
    except (OSError, ValueError, KeyError):
        stage = ""
    changed = _changed_files(root)
    domains: Tuple[str, ...] = ()
    if changed:
        from .domains import classify_domains, skills_for_domains, surface_from_files
        # the SKILL each classified domain loads (a merged domain boosts its host, S0)
        domains = skills_for_domains(classify_domains(surface_from_files(changed, root=root)))
    return RouteContext(stage=stage, changed_files=changed, state=tuple(sorted(set(state))),
                        domains=domains)


def hook_context(root: str, session: str) -> RouteContext:
    """The prompt hook's context: the stage of the run this session is BOUND to, and nothing else
    (never `hints.derive`, never git — the hook pays only for what it reads)."""
    if not session:
        return RouteContext()
    from .run_intent import CLAIM_BOUND, session_claim
    claim, rid = session_claim(root, session)
    if claim != CLAIM_BOUND or not rid:
        return RouteContext()
    from .progress_events import current_stage
    from .tdd_state import state_dir
    return RouteContext(stage=current_stage(state_dir(root), rid, default=""))
