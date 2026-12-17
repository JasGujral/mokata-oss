"""DK.S0 — the domain-knowledge integration framework + the DERIVED trigger chain.

The agent-skills repo ships domain knowledge (API, security, performance, …) as parallel,
advice-only workflows. mokata's opposite: each domain area is knowledge that ATTACHES to the
phase where it applies and feeds the gate/instrument that already runs there — the repo advises,
mokata governs + remembers + audits. This module is the FRAMEWORK the domain skills (DK.S1–S4)
plug into; it authors no domain content itself.

The crux is a trigger chain DERIVED from the graph (approach × structure), NEVER keyword-guessed:

  1. PRIMARY — brainstorm classifies the domains-in-play from the SURFACE an approach touches
     (its graph-derived files/symbols/roles via the blast-radius lens), NOT from the free-text
     topic. :func:`classify_domains` takes a :class:`DomainSurface` that carries NO topic/summary
     field, so it *cannot* keyword-match a prompt. The classified set is carried into the hand-off
     and PERSISTED into ``emitted_spec.json`` as a first-class constraint beside the ACs +
     approach (human-approved + legible). No store SCHEMA change — a JSON field only.
  2. develop/review engage EXACTLY the spec's domains (:func:`engage_for_spec`) — develop
     JIT-pulls their knowledge; review activates only the matching SK.S2 axes (Architecture /
     Security / Performance). No extra axis fires; none is silently missed.
  3. LIVE refinement — a domain reached only at develop-time (:func:`late_discoveries`) is a
     NON-TRIVIAL discovery routed through SK.S3's ask→amend-spec loop (:func:`domain_amend_request`
     → the deviation gate, human-gated), so a domain is NEVER silently applied and NEVER silently
     missed.

The shared framework the domain skills inherit: the gate/instrument each domain feeds
(:class:`Domain`), the typed-memory + ledger wiring (:func:`record_domain_decision`, human-gated +
audited), the clean-room primary-source authoring standard (:data:`DOMAIN_AUTHORING_STANDARD`,
enforced by the SK.S4 citation lint), and the shared anatomy (:data:`DOMAIN_ANATOMY_REQUIREMENTS`
— Contract + anti-rationalization + verification + ``references/``, reusing the SK.S1/S2 sources).

Reuses SK.S1 gates, SK.S2 axes/anatomy, SK.S3's amend loop and adds NO new gate: the
``emitted_spec.json`` domain set is a constraint the existing gates already carry.

Clean-room: mokata's own words; no external framework imported.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Tuple

from .errors import MokataError
from .memory.item import BEST_PRACTICE, CONTEXT, DECISION, GUARDRAIL


# --------------------------------------------------------------- the domain model
@dataclass(frozen=True)
class Domain:
    """One domain/technology area, ATTACHED to the pipeline: the phase(s) it is native to, the
    gate/instrument it feeds (the governed edge), the SK.S2 review axis it activates (only API /
    security / performance map to an axis), the memory kind its decisions are typed with, and the
    structural signals — model-supplied ``roles`` (grounded in the graph) + a coarse
    ``path_markers`` FLOOR — the classifier derives it from. ``sources`` anchors clean-room
    authoring (DK.S1–S4) to primary sources; the framework ships no domain content itself."""

    id: str
    title: str
    phases: Tuple[str, ...]
    gate: str                            # an existing SK.S1 gate id or a named SK.S2 instrument
    review_axis: Optional[str]           # Architecture | Security | Performance | None
    memory_kind: str                     # a real memory kind its typed decisions use
    roles: Tuple[str, ...]               # graph-derived structural roles that imply this domain
    path_markers: Tuple[str, ...]        # the coarse path-segment FLOOR (degrade-clean)
    sources: Tuple[str, ...] = ()        # primary-source anchors for clean-room authoring
    # 0.0.25 Lane D — FRAMEWORK-gated domains. `requires` names framework facts (see
    # `stacks.FW_*`, read from the touched file's nearest package.json); a domain that declares
    # any fires ONLY when one of them holds for the file that matched. So a `.tsx` in a React
    # Native app never routes to the React WEB pack, and `*.controller.ts` in an Express server
    # never routes to NestJS. Empty = framework-agnostic (every pre-0.0.25 domain).
    requires: Tuple[str, ...] = ()
    # A COMPANION domain specialises a generic one for a framework: it fires exactly when BOTH
    # named domains were classified (e.g. `frontend-security` = `frontend-react` + `security`).
    # It has no markers of its own, so it can never fire on a surface its parents did not reach.
    companion_of: Tuple[str, ...] = ()
    # 0.0.31 S0 (MR-3) — WHERE the domain's knowledge ships: the skill dir a run loads (default:
    # the id itself) and, for a domain merged into a host skill, the host's reference file that
    # carries it. The ids never change (nothing is renamed), so an old spec still routes.
    skill: str = ""
    reference: str = ""

    def __post_init__(self) -> None:
        if not self.skill:
            object.__setattr__(self, "skill", self.id)


class UnknownDomain(MokataError, ValueError):
    """A domain value that is not a registry id: refused by name, with the ids that are."""

    def __init__(self, values: Sequence[Any]) -> None:
        self.values = tuple(values)
        super().__init__(
            "unknown domain value(s) " + ", ".join(repr(v) for v in self.values)
            + " — known: " + ", ".join(DOMAIN_REGISTRY) + ". Fix the spec with `mokata spec "
            "amend` (or re-emit it); a domain value is never dropped or carried silently.")


def require_known(values: Any) -> Tuple[str, ...]:
    """THE door every domain value passes (0.0.31 S0, MR-3): the values as a tuple of registry
    ids, or :class:`UnknownDomain` naming each value that is not one (a non-string included)."""
    if not isinstance(values, (list, tuple)):
        raise UnknownDomain([values])
    bad = [v for v in values if not isinstance(v, str) or v not in DOMAIN_REGISTRY]
    if bad:
        raise UnknownDomain(bad)
    return tuple(values)


def skills_for_domains(domain_ids: Sequence[str]) -> Tuple[str, ...]:
    """The shipped skill each domain id loads, de-duplicated, in the given order."""
    return tuple(dict.fromkeys(DOMAIN_REGISTRY[d].skill for d in require_known(list(domain_ids))))


# The 10 domain areas of the attachment map (doc 72 Phase E). Each attaches to a phase we already
# run and feeds a gate/instrument we already have — never a new one. Instruments named here are
# SK.S1/S2 surfaces (blast-radius, measure-first, the review checklists), not new gates.
DOMAIN_REGISTRY: Dict[str, Domain] = {
    "api": Domain(
        "api", "API & interface design",
        phases=("brainstorm", "develop", "review"), gate="blast-radius",
        review_axis="Architecture", memory_kind=DECISION,
        roles=("route", "handler", "endpoint", "api-contract", "interface"),
        path_markers=("/routes/", "/handlers/", "/api/", "/endpoints/", "/controllers/")),
    "security": Domain(
        "security", "Security & hardening",
        phases=("develop", "review"), gate="secret-guard",
        review_axis="Security", memory_kind=GUARDRAIL,
        roles=("auth", "input-validation", "secret", "external-call", "deserialization",
               "crypto", "egress"),
        path_markers=("/auth/", "/security/", "secret", "crypto", "/login")),
    "performance": Domain(
        "performance", "Performance optimization",
        phases=("optimize", "review"), gate="measure-first",
        review_axis="Performance", memory_kind=CONTEXT,
        roles=("hot-path", "db-query", "cache", "perf-ac", "batch"),
        path_markers=("cache", "/queries/", "hotpath", "hot_path")),
    "frontend-a11y": Domain(
        "frontend-a11y", "Frontend UI + accessibility",
        phases=("develop", "review"), gate="a11y-checklist",
        review_axis=None, memory_kind=BEST_PRACTICE,
        roles=("ui-component", "view", "a11y", "template", "stylesheet"),
        path_markers=("/components/", "/views/", "/ui/", ".jsx", ".tsx", ".vue", ".css",
                      ".html")),
    "browser-testing": Domain(
        "browser-testing", "Browser testing (DevTools)",
        phases=("test", "debug"), gate="test-gate",
        review_axis=None, memory_kind=CONTEXT,
        roles=("browser-test", "e2e", "devtools"),
        path_markers=("e2e", "playwright", "cypress", "selenium")),
    "ci-cd": Domain(
        "ci-cd", "CI/CD & automation",
        phases=("ship",), gate="scorecard",
        review_axis=None, memory_kind=CONTEXT,
        roles=("ci-config", "pipeline", "quality-gate"),
        path_markers=(".github/workflows", "/ci/", ".gitlab-ci", "dockerfile", "jenkins")),
    "git": Domain(
        "git", "Git workflow & versioning",
        phases=("ship",), gate="write-gate",
        review_axis=None, memory_kind=CONTEXT,
        roles=("vcs", "commit-flow", "branch-policy"),
        path_markers=(".gitignore", ".gitattributes")),
    "deprecation": Domain(
        "deprecation", "Deprecation & migration",
        phases=("refine", "develop"), gate="deviation",
        review_axis=None, memory_kind=DECISION,
        roles=("migration", "removal", "deprecation", "legacy-shim"),
        path_markers=("/migrations/", "migration", "deprecat", "legacy")),
    "docs-adr": Domain(
        "docs-adr", "Documentation & ADRs",
        phases=("ship", "govern"), gate="write-gate",
        review_axis=None, memory_kind=DECISION,
        roles=("doc", "adr", "changelog"),
        path_markers=("/adr/", "/docs/adr", "architecture-decision")),
    "shipping": Domain(
        "shipping", "Shipping & launch",
        phases=("ship",), gate="release-gate",
        review_axis=None, memory_kind=CONTEXT,
        roles=("release", "rollout", "rollback", "launch-checklist"),
        path_markers=("release", "deploy", "rollout", "changelog"),
        skill="ship", reference="shipping-launch.md"),
    # ---- 0.0.25 Lane D — framework domains (doc 100 §7.2). Each is FRAMEWORK-GATED (`requires`)
    # or a COMPANION (`companion_of`), so a near-miss surface (React Native, Express, a plain TS
    # library) cannot reach it. None activates a review axis of its own: they ride the axes their
    # generic parents already activate. None adds a gate: each feeds an existing one.
    "frontend-react": Domain(
        "frontend-react", "React (web) components, hooks and server boundaries",
        phases=("develop", "review"), gate="no-code-without-failing-test",
        review_axis=None, memory_kind=BEST_PRACTICE,
        roles=("react-component", "react-hook", "server-component", "server-action"),
        path_markers=(".jsx", ".tsx"),
        sources=("https://react.dev/reference/react", "https://react.dev/learn/react-compiler"),
        requires=("react-web",)),
    "backend-nestjs": Domain(
        "backend-nestjs", "NestJS modules, providers, guards and DTOs",
        phases=("develop", "review"), gate="blast-radius",
        review_axis=None, memory_kind=DECISION,
        roles=("nest-module", "nest-controller", "nest-provider", "nest-guard", "nest-dto"),
        path_markers=(".controller.ts", ".module.ts", ".service.ts", ".guard.ts",
                      ".resolver.ts", ".dto.ts", ".interceptor.ts", ".pipe.ts", ".gateway.ts",
                      ".strategy.ts", ".filter.ts"),
        sources=("https://docs.nestjs.com/",),
        requires=("nestjs",)),
    "frontend-perf": Domain(
        "frontend-perf", "Frontend performance (React web): measure, fix, verify",
        phases=("optimize", "develop", "review"), gate="measure-first",
        review_axis=None, memory_kind=CONTEXT,
        roles=(), path_markers=(),
        sources=("https://web.dev/articles/vitals",),
        companion_of=("frontend-react", "performance"),
        skill="performance", reference="react-web-perf.md"),
    "frontend-security": Domain(
        "frontend-security", "Frontend security (React web): authorization first",
        phases=("develop", "review"), gate="secret-guard",
        review_axis=None, memory_kind=GUARDRAIL,
        roles=(), path_markers=(),
        sources=("https://owasp.org/Top10/",),
        companion_of=("frontend-react", "security"),
        skill="security", reference="react-web-security.md"),
}

# Ordered ids (registry insertion order — the attachment-map order).
DOMAIN_IDS: Tuple[str, ...] = tuple(DOMAIN_REGISTRY.keys())

# The SK.S2 review axes, in order. Only three of them are DOMAIN-activatable instrument-axes
# (Architecture / Security / Performance); Correctness + Readability always apply.
REVIEW_AXES: Tuple[str, ...] = (
    "Correctness", "Readability", "Architecture", "Security", "Performance")

def shipped_domain_skills() -> Tuple[str, ...]:
    """The domain-owned skill dirs a setup delivers and the prune keeps, in attachment-map order:
    every registry domain's ``skill``, de-duplicated, minus the skills the curated pipeline set
    renders itself (``ship`` hosts ``shipping``). Derived from :class:`Domain`, never typed (0.0.31
    S0 deleted the hand-kept ``DOMAIN_SKILLS`` set)."""
    from .agent_skills import CURATED_SKILLS
    return tuple(s for s in dict.fromkeys(d.skill for d in DOMAIN_REGISTRY.values())
                 if s not in CURATED_SKILLS)


# --------------------------------------------------------------- 1. classify (PRIMARY trigger)
@dataclass
class DomainSurface:
    """The GRAPH-DERIVED surface an approach touches — the ONLY input to classification. It
    carries the touched files/symbols (from the blast-radius lens) and the structural ``roles``
    the model tags them with (grounded in the graph, like the design-fit verdict). It deliberately
    holds NO topic/summary/prompt field: a domain can never be guessed from a free-text keyword,
    only DERIVED from what the approach structurally touches."""

    touched_files: List[str] = field(default_factory=list)
    touched_symbols: List[str] = field(default_factory=list)
    roles: List[str] = field(default_factory=list)
    # 0.0.25 Lane D — per touched file, the framework facts of the project it belongs to (read
    # from its nearest package.json by :func:`classify_from_impact`). A structural fact about the
    # repo, never prompt text. A file absent here has no facts, so no framework-gated domain fires.
    file_frameworks: Dict[str, Tuple[str, ...]] = field(default_factory=dict)


# Reverse indexes, built once from the registry.
_ROLE_TO_DOMAIN: Dict[str, str] = {
    role: dom.id for dom in DOMAIN_REGISTRY.values() for role in dom.roles}


def _framework_ok(dom: "Domain", facts: Sequence[str]) -> bool:
    """A framework-gated domain fires only when one of its required facts holds; others always."""
    return not dom.requires or any(f in dom.requires for f in facts)


def _floor_domains_for_path(path: str, frameworks: Sequence[str] = ()) -> List[str]:
    """The coarse path-marker FLOOR: which domains a single touched file implies by its structural
    location (deterministic, lexical — like ``brainstorm_impact.classify_path``). This scores when
    no model-supplied role tag is present, so a domain is never MISSED for lack of a hint; it is a
    lower-confidence signal the roles refine. ``frameworks`` are the file's project facts: a
    framework-gated domain (``Domain.requires``) needs one of them, so a marker alone never routes a
    React Native ``.tsx`` to the React web pack."""
    p = (path or "").lower()
    out: List[str] = []
    for dom in DOMAIN_REGISTRY.values():
        if any(m in p for m in dom.path_markers) and _framework_ok(dom, frameworks):
            out.append(dom.id)
    return out


def classify_domains(surface: "DomainSurface") -> List[str]:
    """Derive the domains-in-play from a graph-derived :class:`DomainSurface` — the PRIMARY
    trigger. Model-supplied ``roles`` map to domains directly; the ``touched_files`` add the
    path-marker floor; COMPANION domains then fire where both their parents did. Returns a sorted,
    de-duplicated list of domain ids. There is NO topic argument — classification is derived from
    structure (and the touched files' declared frameworks), never from a prompt keyword."""
    found: set = set()
    any_facts: set = set()
    for facts in surface.file_frameworks.values():
        any_facts.update(facts)
    for role in surface.roles:
        did = _ROLE_TO_DOMAIN.get(str(role).strip())
        if did and _framework_ok(DOMAIN_REGISTRY[did], tuple(any_facts)):
            found.add(did)
    for path in surface.touched_files:
        found.update(_floor_domains_for_path(path, surface.file_frameworks.get(path, ())))
    for dom in DOMAIN_REGISTRY.values():
        if dom.companion_of and all(parent in found for parent in dom.companion_of):
            found.add(dom.id)
    return sorted(found)


def classify_from_impact(impact: Any, roles: Optional[Sequence[str]] = None, *,
                         graph_gate: Any = None, root: str = "") -> List[str]:
    """Classify domains from a brainstorm blast-radius report (:class:`ApproachImpact`). The
    impact's ``targets`` + ``impacted_files`` are the graph-derived surface; ``roles`` are the
    model's structural tags. A convenience wrapper over :func:`classify_domains`.

    ``root`` is the repo the impact was computed in: when given, each touched file's FRAMEWORK
    facts are read from its nearest ``package.json`` (:func:`mokata.stacks.frameworks_for_file`),
    which is what lets a framework-gated domain (``frontend-react``, ``backend-nestjs``) fire —
    and what keeps it from firing on a near miss. Without a root no facts are read, so no
    framework-gated domain fires (never a guess).

    GR.S3 — ``graph_gate`` is the ``graph.required`` verdict for this impact's blast radius. When it
    REFUSES (the surface is a degraded lexical estimate, ``graph.required`` on, no override), the
    classification is refused with :class:`~mokata.govern.graph_required.GraphDegradedError`: a
    domain set derived from an unreliable surface is not a decision input. Absent (the
    ``graph.required=false`` path) it is a no-op.

    0.0.25 Lane D — WIRED (it was ``DK-CLUSTER-INERT``: zero production callers through 0.0.24).
    Its production caller is :func:`derive_spec_domains`, which every spec-emit surface reaches
    through ``engine/emit.spec_commit`` (and the emit preview), so the classified set lands in
    ``emitted_spec.json`` and drives what develop + review load (:func:`domain_skill_lines`). The
    emit path passes no ``graph_gate``: the emit's own quality gate already refuses a degraded
    radius when ``graph.required`` is on, so a second refusal here would only duplicate it."""
    if graph_gate is not None and getattr(graph_gate, "refused", False):
        from .govern.graph_required import GraphDegradedError
        raise GraphDegradedError(graph_gate.render())
    files = list(getattr(impact, "impacted_files", []) or []) + \
        list(getattr(impact, "targets", []) or [])
    symbols = list(getattr(impact, "impacted_symbols", []) or [])
    return classify_domains(surface_from_files(files, symbols, roles, root))


def surface_from_files(files: Sequence[str], symbols: Sequence[str] = (),
                       roles: Optional[Sequence[str]] = None, root: str = "") -> "DomainSurface":
    """The :class:`DomainSurface` for a set of touched files, with each file's framework facts read
    from its nearest package.json when a repo ``root`` is known (no root → no facts)."""
    facts: Dict[str, Tuple[str, ...]] = {}
    if root:
        from .stacks import frameworks_for_file
        cache: Dict[str, Tuple[str, ...]] = {}
        for f in files:
            if f and f not in facts:
                facts[f] = frameworks_for_file(root, f, cache)
    return DomainSurface(touched_files=list(files), touched_symbols=list(symbols),
                         roles=list(roles or []), file_frameworks=facts)


def classify_session_domains(session: Any, roles: Optional[Sequence[str]] = None, *,
                             graph_gate: Any = None, root: str = "") -> List[str]:
    """Classify the domains-in-play for a brainstorm session's CHOSEN approach — from its
    computed blast-radius impact when present, else its declared targets. The ``roles`` are the
    model's structural tags for the touched surface (grounded in the graph). GR.S3 — ``graph_gate``
    refuses classification from a degraded surface (see :func:`classify_from_impact`)."""
    chosen = getattr(session, "chosen", None)
    if chosen is None:
        return []
    impact = getattr(session, "impacts", {}).get(chosen.name)
    if impact is not None:
        return classify_from_impact(impact, roles=roles, graph_gate=graph_gate, root=root)
    targets = list(getattr(chosen, "targets", []) or [])
    return classify_domains(surface_from_files(targets, [], roles, root))


def classify_handoff(handoff: Any, root: str = "") -> List[str]:
    """The domains an APPROVED hand-off implies: those it already carries, plus those its frozen
    blast radius (``handoff.impact``, else the approach's ``targets``) classifies to. Pure over the
    hand-off + the repo's package manifests; ``[]`` for no hand-off."""
    if handoff is None:
        return []
    found = set(str(d) for d in (getattr(handoff, "domains", None) or []))
    impact = getattr(handoff, "impact", None)
    if impact is not None:
        found.update(classify_from_impact(impact, root=root))
    else:
        targets = list(getattr(getattr(handoff, "approach", None), "targets", None) or [])
        if targets:
            found.update(classify_domains(surface_from_files(targets, [], None, root)))
    return [d for d in DOMAIN_IDS if d in found]


def derive_spec_domains(spec: Any, handoff: Any, root: str = "") -> Any:
    """0.0.25 Lane D — stamp the classifier's verdict onto ``spec.domains`` at EMIT, so routing is a
    recorded fact of the approved spec rather than something a model has to remember to type.

    The result is the UNION of what the spec already declares and what the approved hand-off
    classifies to (:func:`classify_handoff`), in registry order. Union, not override: an explicit
    domain is never dropped, and a domain the graph surface implies is never silently missed by a
    payload that forgot it. A value that is not a registry id is REFUSED here
    (:class:`UnknownDomain`, 0.0.31 S0), so no emit path can persist it. Idempotent; mutates and returns ``spec``; never raises on an
    unreadable manifest (no facts → no framework-gated domain)."""
    have = require_known(list(getattr(spec, "domains", None) or []))
    derived = classify_handoff(handoff, root=root)
    merged = set(have) | set(derived)
    spec.domains = [d for d in DOMAIN_IDS if d in merged]
    return spec


def handoff_with_domains(session: Any, domains: Sequence[str]) -> Any:
    """Produce the brainstorm hand-off carrying the classified domain set as a first-class
    constraint. HARD-GATE is unchanged: it delegates to ``session.handoff()`` (which refuses on an
    unapproved session), then stamps the domains onto it so they ride into the spec."""
    handoff = session.handoff()
    handoff.domains = sorted(set(str(d) for d in domains))
    return handoff


# --------------------------------------------------------------- 2. engage EXACTLY the domains
@dataclass(frozen=True)
class Engagement:
    """What a phase engages for a spec's domains — the knowledge develop JIT-pulls and the review
    axes to activate — restricted to EXACTLY the spec's domains (no more, no less)."""

    domains: Tuple[str, ...]
    knowledge: Tuple[str, ...]           # the domain skills develop pulls in
    axes: Tuple[str, ...]                # the SK.S2 axes review activates

    def render(self) -> str:
        doms = ", ".join(self.domains) or "(none)"
        axes = ", ".join(self.axes) or "(none beyond Correctness + Readability)"
        return (f"mokata · domains engaged: {doms}\n"
                f"  · develop pulls: {', '.join(self.knowledge) or '(no domain knowledge)'}\n"
                f"  · review activates axes: {axes}")


def engage_for_spec(spec_domains: Sequence[str]) -> Engagement:
    """Engage EXACTLY the spec's domains. develop JIT-pulls exactly these domains' knowledge;
    review activates exactly their matching SK.S2 axes (Architecture / Security / Performance) —
    a domain not in the spec never fires, and a spec domain is never dropped. Raises
    :class:`UnknownDomain` on a value that is not a registry id (fail-loud, never a silent drop)."""
    ordered = [d for d in DOMAIN_IDS if d in set(require_known(spec_domains))]
    axes = [DOMAIN_REGISTRY[d].review_axis for d in ordered if DOMAIN_REGISTRY[d].review_axis]
    return Engagement(domains=tuple(ordered), knowledge=tuple(ordered), axes=tuple(axes))


# --------------------------------------------------------------- 2b. LOAD the skills, per stage
# 0.0.25 Lane D — the deterministic half of routing. Vercel's own evals found a domain skill left to
# description-matching was never invoked in over half the cases; doc 85 §6 bans keyword
# auto-activation anyway. So the skill a spec's domains name is LOADED by mokata at the stage that
# needs it: the per-turn pack carries one line per engaged domain skill while the run is in develop
# or review (:func:`domain_turn_lines`, riding the ONE injection channel), and `spec show` /
# `spec_show` print the same routing so a harness without hooks reads the identical answer.
LOADING_STAGES: Tuple[str, ...] = ("develop", "review")


def _stage_domains(spec_domains: Sequence[str], stage: str) -> List[str]:
    want = set(require_known(list(spec_domains or ())))
    return [d for d in DOMAIN_IDS if d in want and stage in DOMAIN_REGISTRY[d].phases]


def skills_for_stage(spec_domains: Sequence[str], stage: str) -> Tuple[str, ...]:
    """The shipped skills a run at ``stage`` loads for a spec carrying ``spec_domains``: the
    ``skill`` of each spec domain native to that stage, de-duplicated, in registry order (a merged
    domain loads its host). Raises :class:`UnknownDomain` on a value that is not a registry id; the
    per-turn hook turns that into a refusal line (:func:`domain_turn_lines`)."""
    return tuple(dict.fromkeys(DOMAIN_REGISTRY[d].skill
                               for d in _stage_domains(spec_domains, stage)))


def references_for_stage(spec_domains: Sequence[str], stage: str) -> Tuple[str, ...]:
    """``<skill>/references/<file>`` for each stage domain that lives in a host's reference."""
    return tuple(f"{DOMAIN_REGISTRY[d].skill}/references/{DOMAIN_REGISTRY[d].reference}"
                 for d in _stage_domains(spec_domains, stage) if DOMAIN_REGISTRY[d].reference)


def refusal_line(exc: "UnknownDomain") -> str:
    """The one line a reader shows instead of routing a spec it refused."""
    from .progress import SKILL_GLYPH
    return f"- {SKILL_GLYPH} mokata refused this spec's domains: {exc}"


def domain_skill_lines(spec_domains: Sequence[str], stage: str) -> List[str]:
    """The per-turn routing line for ``stage``: ONE line naming every domain skill the approved spec
    routes there, so the model loads them by name. ``[]`` outside develop/review or when nothing is
    routed. One line, not one per skill: it rides the shared per-turn budget ahead of the
    live-evidence findings, so it is kept to a few tokens (each skill's own ⛭ line announces it
    once it is loaded)."""
    if stage not in LOADING_STAGES:
        return []
    names = skills_for_stage(spec_domains, stage)
    if not names:
        return []
    from .progress import SKILL_GLYPH
    listed = ", ".join(f"`{n}`" for n in names)
    refs = references_for_stage(spec_domains, stage)
    more = (" — and read " + ", ".join(f"`{r}`" for r in refs)) if refs else ""
    return [f"- {SKILL_GLYPH} mokata domain skills for {stage} (routed by the approved spec) — "
            f"load now: {listed}{more}"]


def domain_routing_line(spec_domains: Sequence[str]) -> str:
    """The `spec show` line naming what develop and review load — "" when neither loads anything.
    The neutral twin of the per-turn lines: same routing, read from the same spec field."""
    try:
        require_known(list(spec_domains or ()))
    except UnknownDomain as exc:
        return f"domain skills: refused — {exc}"
    parts = []
    for stage in LOADING_STAGES:
        names = skills_for_stage(spec_domains, stage)
        if names:
            parts.append(f"{stage} loads {', '.join(names)}")
    return ("domain skills: " + " · ".join(parts)) if parts else ""


def domain_turn_lines(root: str, run_id: str) -> List[str]:
    """The per-turn domain-skill lines for ``run_id``: the skills its EMITTED spec routes, for the
    stage the run is in (develop or review; a run with no ``stage_enter`` but an emitted spec reads
    as develop, the progress view's own rule). ``[]`` for any other stage, no spec, or an unreadable
    one — the per-turn lane only ever adds context."""
    if not root or not run_id:
        return []
    from .progress_events import current_stage
    from .run_resolver import SPEC_PREFIX
    from .state import StateStore
    from .tdd_state import state_dir
    try:
        stage = current_stage(state_dir(root), run_id, default="") or "develop"
        if stage not in LOADING_STAGES:
            return []
        raw = StateStore(state_dir(root)).read(SPEC_PREFIX + run_id)
    except (OSError, ValueError):
        return []
    if not isinstance(raw, dict) or "domains" not in raw:
        return []
    try:
        return domain_skill_lines(raw["domains"], stage)
    except UnknownDomain as exc:          # user data: refused at read, the fix named, never a raise
        return [refusal_line(exc)]


# --------------------------------------------------------------- 3. LIVE refinement (amend loop)
# The discipline the develop/review skills carry so a domain is never silently applied or missed.
DOMAIN_TRIGGER_DISCIPLINE = (
    "The domains-in-play are DERIVED from the approach's graph surface at brainstorm and persisted "
    "into the spec as a first-class constraint, so apply only the domains the spec names; a "
    "domain your develop-time graph queries reach but the spec didn't capture is a non-trivial "
    "discovery — STOP and route it through the ask→amend-spec loop before you rely on it."
)


def late_discoveries(spec_domains: Sequence[str],
                     reached_domains: Sequence[str]) -> List[str]:
    """The domains reached at develop-time that the spec did NOT capture (sorted). Non-empty means
    a live refinement is due — route each through :func:`domain_amend_request` (never apply it
    silently). Empty means develop stays inside the approved domain set."""
    have = set(require_known(list(spec_domains)))
    return sorted(d for d in set(reached_domains) if d not in have)


def domain_amend_request(domain_id: str, phase: str = "develop") -> Any:
    """Build the SK.S3 ask→amend-spec request for a domain reached only at develop-time. It is a
    :class:`DeviationRequest` (a plan change: a new constraint), so it composes with the existing
    deviation gate + the human-gated spec write — it adds no new gate. The human amends the spec
    (adds the domain) or re-plans; the domain never silently applies."""
    from .govern.deviation import ACCEPTANCE_CRITERIA, DeviationRequest
    dom = DOMAIN_REGISTRY.get(domain_id)
    title = dom.title if dom else domain_id
    return DeviationRequest(
        what=(f"develop reached the {domain_id} domain ({title}) — a constraint the approved spec "
              "did not capture"),
        why=("a domain reached only at develop-time is a non-trivial discovery; applying it "
             "silently would apply an un-approved constraint, and ignoring it would silently miss "
             "one — so it must be surfaced and the spec amended before it is relied on"),
        options=[f"amend the spec — add {domain_id} to its domains and re-map the ACs/tests",
                 "re-plan so the change does not reach this domain"],
        target=ACCEPTANCE_CRITERIA, phase=phase)


# --------------------------------------------------------------- 4a. memory + ledger wiring
DOMAIN_LEDGER_KIND = "domain"


def domain_memory_item(domain_id: str, subject: str, value: str,
                       author: str = "mokata",
                       about_code: Optional[Sequence[str]] = None) -> Any:
    """A TYPED memory entry for a domain decision — kinded by the domain (an API decision is a
    ``decision``, a security item a ``guardrail``, …) so the project brain surfaces it by category.
    Pure: builds the item; the human-gated WRITE happens in :func:`record_domain_decision`."""
    from .memory.item import MemoryItem
    dom = DOMAIN_REGISTRY.get(domain_id)
    kind = dom.memory_kind if dom else CONTEXT
    return MemoryItem.create(subject, value, author=author, source=f"domain:{domain_id}",
                             kind=kind, about_code=list(about_code or []))


def record_domain_decision(domain_id: str, subject: str, value: str, *,
                           store: Any, ledger: Any = None, author: str = "mokata",
                           about_code: Optional[Sequence[str]] = None,
                           decision: str = "recorded",
                           confirm: Any = None, assume_yes: bool = False) -> Any:
    """Persist a domain decision as a TYPED memory entry through the SAME universal WriteGate
    (secret-scan → human approval → audit) and record the decision to the audit ledger. Adds no
    new gate — it reuses the memory store's human gate (P2). Returns the store's ``WriteResult``;
    the ledger entry is written under the ``domain`` kind so the decision is walkable (P7)."""
    item = domain_memory_item(domain_id, subject, value, author=author, about_code=about_code)
    result = store.remember(item, confirm=confirm, assume_yes=assume_yes)
    if ledger is not None:
        ledger.record(DOMAIN_LEDGER_KIND, domain=domain_id, subject=subject,
                      memory_kind=item.kind,
                      decision=decision if getattr(result, "committed", False) else "declined",
                      about_code=list(about_code or []))
    return result


# --------------------------------------------------------------- 4b. clean-room authoring standard
# The standard DK.S1–S4 author domain content against — enforced by the SK.S4 citation lint
# (`skill_lints.domain_citation_findings`). Clean-room: mokata's OWN words, never the repo's text.
DOMAIN_AUTHORING_STANDARD = (
    "Author every domain skill CLEAN-ROOM, in mokata's OWN WORDS, from PRIMARY SOURCES (OWASP, "
    "web.dev / Core Web Vitals, MDN, the RFCs, WCAG, Google's engineering practices) — never the "
    "agent-skills repo's text, never a paraphrase of it. CITE the primary-source URL for each "
    "external claim the skill relies on, and flag anything you could not verify as UNVERIFIED "
    "rather than stating it as fact. A domain skill that makes external claims without a cited "
    "primary source, or without the UNVERIFIED discipline, fails the SK.S4 citation lint."
)

# The shared anatomy every domain skill inherits (reusing the SK.S1/S2 single sources), so a
# domain skill is indistinguishable from a native one.
DOMAIN_ANATOMY_REQUIREMENTS: Tuple[str, ...] = (
    "a ## Contract (CAN / MUST NOT / DEPENDS ON) grounded in the gate-integrity map (SK.S1)",
    "the ⛭ activation line, single-sourced to progress.active_skill_line (SK.S1)",
    "an anti-rationalization table (## Rationalizations) — domain-specific excuses (SK.S2)",
    "a ## Verification checkbox demanding evidence, not a vibe (SK.S2)",
    "progressive-disclosure references/ carrying the cited primary sources (SK.S2)",
)


def is_domain_skill(name: str) -> bool:
    """True when ``name`` is a domain skill — i.e. it names a domain in :data:`DOMAIN_REGISTRY`
    (DK.S1–S4 name their SKILL.md after the domain id). The SK.S4 citation lint uses this to fire
    only on domain content, leaving the pipeline skills untouched."""
    return name in DOMAIN_REGISTRY or name in shipped_domain_skills()   # a curated host is not


# --------------------------------------------------------------- 4c. the ⛭ activation line (single source)
# A domain skill's ⛭ line announces the ONE-LINE gate copy for the governed edge it feeds. Single-
# sourced like the pipeline skills' `progress.active_skill_line`: a BACKED SK.S1 gate reuses its
# `skill_contracts` one-liner (so the domain announces the SAME text the pipeline does, no drift);
# an SK.S2 INSTRUMENT (blast-radius, measure-first, …) — which has no skill_contracts GateRef —
# takes its one-liner here. It never invents a gate: the id is always the domain's registered
# ``gate``, a real gate/instrument the DK.S0 tests already assert. The glyph is imported from
# progress (assigned in exactly one module), never re-declared here.
DOMAIN_INSTRUMENT_ONELINE: Dict[str, str] = {
    "blast-radius": ("a contract change is walked to its callers before it lands; the decision "
                     "is recorded to memory + the ledger"),
    "measure-first": "no optimization is kept without a before/after measurement proving the win",
    "a11y-checklist": ("the accessibility checklist is run in review; design-system conventions "
                       "are recorded to memory"),
    "test-gate": "runtime behaviour is exercised through the test phase before it is trusted",
    "scorecard": "the quality-gate pipeline + Scorecard run before a release lands",
    "release-gate": ("landing is not presented until the pre-launch checklist + rollback "
                     "thresholds are satisfied (advisory)"),
}


def domain_headline_gate_line(domain_id: str) -> str:
    """The one-line gate copy a domain skill's ⛭ line announces — the governed edge it feeds. A
    backed SK.S1 gate reuses its ``skill_contracts`` one-liner (single source, no drift); an SK.S2
    instrument reads from :data:`DOMAIN_INSTRUMENT_ONELINE`. Raises ``KeyError`` on an unknown
    domain (fail-loud, never a silent fallback)."""
    dom = DOMAIN_REGISTRY[domain_id]
    if dom.gate in DOMAIN_INSTRUMENT_ONELINE:
        return DOMAIN_INSTRUMENT_ONELINE[dom.gate]
    from .skill_contracts import GATES
    return GATES[dom.gate].one_line


def domain_active_skill_line(domain_id: str, *, state: str = "active") -> str:
    """``⛭ mokata <domain> active — gate: <its governed edge>`` — the single-sourced domain-skill
    activation line, mirroring ``progress.active_skill_line`` for the pipeline skills. The shipped
    domain SKILL.md renders EXACTLY this line (a DK.S1 test asserts byte-equality), so the ⛭ line
    can never drift from the registry. ``state`` lets a caller say ``engaged`` when it auto-fires."""
    from .progress import SKILL_GLYPH
    verb = "active" if state == "active" else state
    return f"{SKILL_GLYPH} mokata {domain_id} {verb} — gate: {domain_headline_gate_line(domain_id)}"
