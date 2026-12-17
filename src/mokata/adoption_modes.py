"""G1 — GRADUATED ADOPTION: `mokata init --mode {seatbelt,memory,full}`.

Bare Claude Code's onboarding is "read the docs". mokata's is three NAMED on-ramps, each
landing a visible win in under five minutes and printing the ONE command that proves it.

A mode is an **alias + an onboarding flavour**, never a second config axis (P8, and the
Two-modes-one-shape decision). It resolves to an EXISTING profile, and the PROFILE is the
only thing persisted: a manifest written by `--mode memory` is byte-identical to one written
by `--profile standard`. Nothing records the mode: the offers fire and the quickstart prints
inside the same init, and the one later reader — the SessionStart check on miss (0.0.25 I-04,
`first_session_check`) — DERIVES the mode from the persisted profile + embedder setting.

**Why `seatbelt` maps to `standard`, not `minimal`** (grounded, not assumed). The seatbelt IS
the gates, and brainstorm's HARD-GATE is a two-lens gate whose Lens 1 is the blast radius from
`KnowledgeLayer.blast_radius()`. `settings.graph.required` is ON by default (GR.S3), so a
DEGRADED radius is REFUSED as decision input. Verified from code on one scratch repo, same
symbol, only the profile changed:

    --profile minimal   ->  blast_radius(beta) via grep [grep fallback]
                            "(lexical fallback (no structural graph; results are approximate))"
    --profile standard  ->  blast_radius(beta) via ast  [graph]

`minimal` disables the `knowledge` layer, so `code_graph` is dropped at resolution (K1) and the
radius falls to the lexical floor with `degraded=True` (a genuine absence — no floor can
account for the symbol at all) — which `govern.graph_required` then refuses at `spec emit`
(`mcp/tools_spec.py`, phase 7). ⚠ NOT at `BrainstormSession.approve(graph_gate=...)`, as this
note said until 0.0.17: that parameter has no production caller and the approve-path refusal is
inert (`GATE-UNREACHABLE-BRAINSTORM`, doc 84; wiring deferred to 0.0.20 by ruling F2(b), which
supersedes D14 — the JS/TS floor it must land beside moved with it). The CONCLUSION
below is unchanged — the refusal still lands, just later in the pipeline — so a `seatbelt` mode
on `minimal` would still ship a mode whose headline command dead-ends on default settings, and
the dead-end is WORSE for arriving at phase 7 than it would be at phase 1. The gates consume
the AST floor, so seatbelt wires it. `seatbelt` and `memory` land the same profile and differ
in FLAVOUR: memory offers the semantic tier, seatbelt structurally never does.

A mode's optional packages are fetched by the INSTALLER, never by setup (0.0.26 L1): `memory`
is `mokata[embeddings]`, `full` is `mokata[full]`. `wire_mode` only detects and wires them, and
for anything missing prints the ONE install line for the installer that owns this environment —
so no setup, `--yes` or not, ever reaches `pip` or rebuilds the env it runs from.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations
from .swallow import swallowed

import os
from dataclasses import dataclass, field
from .fixes import MODEL_SIZE, fix_for
from typing import Any, Callable, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class ModeSpec:
    """One named on-ramp: the profile it aliases, which offers it carries, its quickstart."""

    name: str
    profile: str
    summary: str
    offers_embeddings: bool
    offers_graph: bool
    quickstart: Tuple[str, ...]
    extra: str = ""               # the pyproject extra that installs everything this mode wires


# The three on-ramps. `profile` is the ONLY thing that reaches the manifest.
ADOPTION_MODES: Dict[str, ModeSpec] = {
    "seatbelt": ModeSpec(
        name="seatbelt",
        profile="standard",
        summary="just the gates (and the code graph they need to be real)",
        offers_embeddings=False,
        offers_graph=False,
        quickstart=(
            "── seatbelt mode: the gates are on ─────────────────────────────",
            "  You got: the spec-driven TDD engine, the governance gates (secret",
            "  scanning, RED-before-GREEN), and the built-in AST code",
            "  graph the blast-radius gate needs to answer structurally instead of by grep.",
            "  Try it now:  /brainstorm  — propose a change and watch the HARD-GATE refuse",
            "  to emit a spec until you have approved an approach.",
            "  See the guardrails any time:  mokata rules",
        ),
    ),
    "memory": ModeSpec(
        name="memory",
        profile="standard",
        summary="the gates + typed project memory that survives every session",
        offers_embeddings=True,
        offers_graph=False,
        quickstart=(
            "── memory mode: the gates + memory that persists ────────────────",
            "  You got: everything seatbelt gives you, plus typed project memory on the",
            "  local SQLite store — rules, guardrails, decisions and context that outlive",
            "  the session instead of being re-explained every time.",
            "  Try it now:  /onboard  — teach mokata one project rule, then run",
            "  `mokata memory` to see it back in the store.",
            "  Semantic recall comes with mokata[embeddings] (or mokata[full]).",
        ),
        extra="embeddings",
    ),
    "full": ModeSpec(
        name="full",
        profile="full",
        summary="everything the spine can wire",
        offers_embeddings=True,
        offers_graph=True,
        quickstart=(
            "── full mode: everything wired ─────────────────────────────────",
            "  You got: the gates, persistent memory, and every graph and memory provider",
            "  the spine knows about (each degrades to its floor when absent).",
            "  Try it now:  mokata query blast_radius <symbol>  — ask who actually calls a",
            "  function; answered from the code graph, not from a grep.",
            "  Then:  /brainstorm  — that same blast radius lands inside the decision.",
        ),
        extra="full",
    ),
}


#: Row statuses. Each non-active row also carries its CAUSE — "not installed", "installed but the
#: model could not be fetched", and "installed but not switched on" are different facts with
#: different fixes and never share a representation (doc 85 §7g).
ACTIVE = "active"
MISSING = "not installed"
BLOCKED = "installed, not usable"
NOT_WIRED = "installed, not switched on"


@dataclass
class DepRow:
    """One optional dependency of a mode and what setup found."""

    key: str                      # "embeddings" | "code-graph" | "code-graph-index" | "graph-ts"
    label: str                    # what a human calls it
    status: str = ""
    cause: str = ""               # WHY a non-active row is not active — never empty for one
    fix: str = ""                 # the one line that fixes THIS row, when it is not the install
    detail: str = ""              # what is live, for an active row (e.g. the embedder id)

    @property
    def ok(self) -> bool:
        return self.status == ACTIVE


@dataclass
class ModeWiringResult:
    """What setup's detect-and-wire step found and did. `*Result` = produced value (doc 85 §3)."""

    mode: str = ""
    rows: List[DepRow] = field(default_factory=list)
    install_line: str = ""        # the ONE line that installs every missing package, or ""
    graph_adopted: bool = False
    embedder_wired: bool = False  # settings.memory.embedder is set — WITHOUT it the semantic
                                  # tier is OFF even with model2vec installed (measured, I-02)
    notes: List[str] = field(default_factory=list)
    rerun: str = ""               # the setup command a fix names; "" = `setup_command_for(mode)`
    actions: List[str] = field(default_factory=list)  # ACT_* keys, in order: what this run DID
                                  # (0.0.29 C1 M3 — `plan_mode` must have stated each one first)
    graph_build_due: bool = False # full mode, graph pinned + runnable: setup starts the
                                  # background build AFTER the tour (0.0.30 D, H1)

    def row(self, key: str) -> Optional[DepRow]:
        return next((r for r in self.rows if r.key == key), None)

    @property
    def complete(self) -> bool:
        """Every dependency the mode wants is installed, usable and switched on."""
        return all(r.ok for r in self.rows) and not self.notes

    @property
    def only_install_left(self) -> bool:
        """#86 (0.0.29 C1): everything is wired and the ONE install line is all that is left —
        every row that is not active is a package that line installs."""
        return (bool(self.install_line) and not self.notes
                and all(r.ok or r.status == MISSING for r in self.rows))


def mode_names() -> List[str]:
    """The `--mode` choices, in adoption order (least to most)."""
    return list(ADOPTION_MODES)


def mode_spec(mode: str) -> ModeSpec:
    try:
        return ADOPTION_MODES[mode]
    except KeyError:
        raise ValueError(
            f"unknown mode '{mode}'; choose one of {mode_names()}"
        ) from None


def profile_for_mode(mode: str) -> str:
    """The profile a mode aliases. `*_for` always returns (doc 85 §3) — unknown mode raises."""
    return mode_spec(mode).profile


def setup_command_for(mode: str) -> str:
    """The command that detects and wires `mode`, as THIS route runs it.

    0.0.26 L8: on the plugin route (a plugin hook or MCP server — `CLAUDE_PLUGIN_ROOT` — or the
    plugin's CLI launcher — `MOKATA_VIA_PLUGIN`) there is no `mokata` on PATH, so every fix line
    names the plugin's pinned command instead of a CLI the user does not have."""
    # 0.0.30 D (FR-1) — the plugin route's ONE setup step is the slash command; the uvx line is
    # what that command runs, never what a person is told to type. The fix door spells both.
    from .fixes import setup_line
    return setup_line(mode_spec(mode).name)


#: 0.0.30 D r2 (L4) — the plugin route has no `mokata` binary and namespaces every slash command:
#: each quickstart line that names a CLI-only command is said the plugin's way there.
#: `{govern}` is filled by `plugin_runtime.slash_command` (the one route door), never a literal.
_PLUGIN_LINES = {
    "  See the guardrails any time:  mokata rules":
        "  See the guardrails any time:  {govern}",
    "  `mokata memory` to see it back in the store.":
        "  {govern} to see it back in the store.",
    "  Try it now:  mokata query blast_radius <symbol>  — ask who actually calls a":
        "  Try it now:  ask Claude who actually calls a function — mokata's query tool",
    "  function; answered from the code graph, not from a grep.":
        "  answers from the code graph, not from a grep.",
}


def _plugin_line(line: str) -> str:
    import re
    from .plugin_runtime import slash_command
    env = {"MOKATA_VIA_PLUGIN": "1"}           # the plugin route: every command is namespaced
    line = _PLUGIN_LINES.get(line, line).replace("{govern}", slash_command("govern", None, env=env))
    return re.sub(r"(?<![\w:/])/(brainstorm|onboard)\b",
                  lambda m: slash_command(m.group(1), None, env=env), line)


def render_quickstart(mode: str, outcome: Optional["ModeWiringResult"] = None,
                      route: Optional[str] = None) -> str:
    """The mode's printed 5-minute quickstart. Pure: renders, never writes (doc 85 §3).

    Every command named here is real and works on the wiring the mode actually lands — the
    doc-00 rule-2 spirit applied to CLI output. Slash commands use the BARE `/<name>` form,
    which is the canonical pip/setup route this command belongs to (doc 85 §3).

    0.0.25 I-02 (`INSTALL-OUTCOME-REPORT`): given an `outcome` that is not complete, the banner
    never claims "everything wired" — it says what is not, and points at the table above it."""
    lines = list(mode_spec(mode).quickstart)
    from .fixes import ROUTE_PLUGIN
    if route == ROUTE_PLUGIN:
        lines = [_plugin_line(ln) for ln in lines]
    if outcome is not None and outcome.only_install_left:
        # The block above already carries the one line; repeating it here would be a second copy.
        lines[0] = lines[0].replace("everything wired", "wired, one command left")
    elif outcome is not None and not outcome.complete:
        lines[0] = lines[0].replace("everything wired", "PARTIALLY wired")
        lines.append("  ⚠ Not every dependency is active — the table above names each "
                     "one, why, and its fix.")
    return "\n".join([""] + lines)


#: 0.0.30 W5 F2 — setup's ONE machine-readable wiring verdict: a fixed FINAL line, produced from
#: the wiring rows (`ModeWiringResult`) alone. The install checks (`install-e2e.yml`,
#: `scripts/plugin_route_smoke.py`) read this line and nothing else — never a glyph in the free
#: text, which the tour's gate demo ("✗ write-secret blocked") also writes.
WIRING_VERDICT_PREFIX = "mokata-setup-wiring:"


def render_wiring_verdict(outcome: "ModeWiringResult") -> str:
    """`mokata-setup-wiring: ok` when every row the mode wants is active and nothing is noted,
    `mokata-setup-wiring: incomplete` otherwise (including "only the install line is left")."""
    return f"{WIRING_VERDICT_PREFIX} {'ok' if outcome.complete else 'incomplete'}"


def parse_wiring_verdict(text: str) -> Optional[str]:
    """The LAST verdict line of `text` ("ok" / "incomplete"), or None when there is none. A line
    counts only whole and at its start: a quoted or indented echo of it is not a verdict."""
    import re
    found = re.findall(rf"^{re.escape(WIRING_VERDICT_PREFIX)} (ok|incomplete)[ \t]*\r?$", text, re.M)
    return found[-1] if found else None


def render_outcome(outcome: "ModeWiringResult") -> str:
    """The one closing block (#86, 0.0.29 C1) — exactly one of two shapes beyond "all active":

      * only packages are missing -> the ONE install line for THIS installer and nothing else (the
        embedder setting and the graph pin are already written; each switches itself on when its
        package lands, so no setup re-run follows);
      * otherwise -> the table: each dependency, its status and CAUSE, and the row's own fix — a row
        whose fix is not the install (a blocked model fetch, a failed index build) — plus the
        install line once when packages are also missing.
    Empty for a mode with no dependencies."""
    if not outcome.rows:
        return ""
    if outcome.only_install_left:
        missing = ", ".join(r.label for r in outcome.rows if not r.ok)
        return "\n".join([
            "", f"── {outcome.mode} mode: wired — one command left " + "─" * 20,
            f"  mokata is wired for {missing}; run this once to install them (setup never "
            f"rebuilds its own environment):",
            f"      {outcome.install_line}"])
    w = max(len(r.label) for r in outcome.rows)
    out = ["", f"── {outcome.mode} mode: optional dependencies " + "─" * 20]
    for r in outcome.rows:
        mark = "✓" if r.ok else "✗"
        text = r.status + (f" ({r.detail})" if r.ok and r.detail else "")
        if not r.ok and r.cause:
            text += f" — {r.cause}"
        out.append(f"  {mark} {r.label.ljust(w)}  {text}")
        if not r.ok and r.fix:
            out.append(f"      fix: {r.fix}")
    for n in outcome.notes:
        out.append(f"  note: {n}")
    if outcome.install_line:
        out.append(f"  → one line installs every missing package (setup never rebuilds its own "
                   f"environment); what is wired for them switches on when they land:")
        out.append(f"      {outcome.install_line}")
    return "\n".join(out)


#: What a human calls each dependency — one table, read by the setup rows AND the I-04 check.
_DEP_LABELS: Dict[str, str] = {
    "embeddings": "semantic memory model",
    "code-graph": "code-review-graph (structural)",
    "graph-ts": "TypeScript parser (graph-ts)",
    "lexical": "word search (ripgrep)",
}


#: The package a missing row names in its cause.
_DEP_PACKAGES: Dict[str, str] = {
    "embeddings": "model2vec",
    "code-graph": "code-review-graph",
    "graph-ts": "tree-sitter-typescript",
    "lexical": "ripgrep",
}


def mode_dependencies(mode: str) -> List[str]:
    """The dependency keys `mode` wires, in table order."""
    spec = mode_spec(mode)
    return ((["embeddings"] if spec.offers_embeddings else [])
            + (["code-graph", "graph-ts", "lexical"] if spec.offers_graph else []))


def _importable(mod: str) -> bool:
    from importlib.util import find_spec
    try:
        return find_spec(mod) is not None
    except (ImportError, ValueError):
        return False


def _present_embeddings() -> bool:
    """Offline: is the package there? (The model is a separate fact — `_warm_model`.)"""
    return _importable("model2vec")


def _present_crg() -> bool:
    """0.0.26 O15: installed IN mokata's environment (usable or refused for its version) — a copy
    on PATH from another environment does not count; the row's cause names it instead."""
    from .crg_resolve import resolve_crg
    res = resolve_crg()
    return res.ok or bool(res.refused)


def _present_graph_ts() -> bool:
    from .knowledge import ts_edges
    return ts_edges.available()


#: Is each dependency's PACKAGE importable in this environment? (setup: imports are fine here.)
#: The machines the pinned `ripgrep` wheel exists for (pyproject's marker on `ripgrep==14.1.0`).
_RG_WHEEL_MACHINES = ("x86_64", "AMD64", "aarch64", "arm64")


def _rg_wheel_here() -> bool:
    import platform
    return platform.machine() in _RG_WHEEL_MACHINES


def _rg_command() -> Optional[str]:
    from .detect import find_command
    return find_command("rg")


def _present_lexical() -> bool:
    """ripgrep found — or this machine has no ripgrep wheel, where the pure-Python floor IS the
    end state (and the row says so) rather than a package the install line could fetch."""
    return _rg_command() is not None or not _rg_wheel_here()


_PRESENT: Dict[str, Callable[[], bool]] = {
    "embeddings": _present_embeddings,
    "code-graph": _present_crg,
    "graph-ts": _present_graph_ts,
    "lexical": _present_lexical,
}


#: 0.0.29 C1 re-verify M3 — what `wire_mode` can DO, each stated by `plan_mode` before the human
#: approves the setup run (the text approved must be true and complete).
ACT_EMBEDDER = "embedder-setting"
ACT_MODEL_FETCH = "model-fetch"
ACT_MODEL_LOAD = "model-load"
ACT_GRAPH_PIN = "graph-pin"
ACT_GRAPH_INDEX = "graph-index"


def _model_cached() -> bool:
    from .memory.embed import MODEL2VEC_MODEL, cached_model_dir
    return cached_model_dir(MODEL2VEC_MODEL) is not None


def plan_mode(root: str, mode: str, *, fetch: bool = True,
              present: Optional[Dict[str, Callable[[], bool]]] = None,
              crg_command_fn: Optional[Callable[[], Optional[str]]] = None,
              graph_pinned_fn: Optional[Callable[[str], bool]] = None,
              embedder_wired_fn: Optional[Callable[[str], bool]] = None,
              model_cached_fn: Optional[Callable[[], bool]] = None,
              install_line_fn: Optional[Callable[[str], str]] = None) -> List[Tuple[str, str]]:
    """What `wire_mode(root, mode, fetch=fetch)` is about to do, as `(ACT_*, sentence)` — read-only,
    the SAME probes `wire_mode` reads, shown in the plan the human approves (0.0.29 C1 M3). A
    missing package adds a sentence with no action key: nothing is installed."""
    from .memory.embed import MODEL2VEC_MODEL, MODEL_SIZE, MODEL_SOURCE
    keys = mode_dependencies(mode)
    probes = {**_PRESENT, **(present or {})}
    have = {k: bool(probes[k]()) for k in keys}
    out: List[Tuple[str, str]] = []
    from .config import Surface
    by_init = not Surface.is_initialized(root) and profile_for_mode(mode) == "full"
    if by_init:
        # the setup plan's own "Will initialize mokata (profile 'full')" writes these two: said
        # here so the plan names them, with no action key (`wire_mode` then finds them done)
        out.append(("", "the init above also writes `settings.memory.embedder = auto` and makes "
                        "code-review-graph the code graph (profile 'full')"))
    if "embeddings" in keys:
        if not by_init and not (embedder_wired_fn or _embedder_wired)(root):
            out.append((ACT_EMBEDDER, "set `settings.memory.embedder = auto` in .mokata/manifest.json "
                                      "(switches the semantic memory tier on)"))
        if have["embeddings"] and fetch:
            if (model_cached_fn or _model_cached)():
                out.append((ACT_MODEL_LOAD, f"load the semantic model {MODEL2VEC_MODEL} from this "
                                            f"machine's Hugging Face cache (no download)"))
            else:
                out.append((ACT_MODEL_FETCH, f"DOWNLOAD the semantic model {MODEL2VEC_MODEL} "
                                             f"({MODEL_SIZE}) from {MODEL_SOURCE} into the Hugging "
                                             f"Face cache (HF_HOME) — the one network call this step makes"))
    if "code-graph" in keys:
        runnable = have["code-graph"] and bool((crg_command_fn or _crg_command)())
        if (not have["code-graph"] or runnable) and not by_init \
                and not (graph_pinned_fn or _graph_pinned)(root):
            out.append((ACT_GRAPH_PIN, "pin code-review-graph as the code graph in "
                                       ".mokata/manifest.json"))
        if runnable and fetch and mode == "full":
            from .fixes import COSTS
            out.append((ACT_GRAPH_INDEX, "after the tour, START code-review-graph's index build "
                                         "for this repo in the background (local, under "
                                         f".code-review-graph/; {COSTS['graph-build']}) — setup "
                                         "does not wait for it"))
    missing = [_DEP_PACKAGES[k] for k in keys if not have[k]]
    if missing:
        out.append(("", f"install NOTHING: {', '.join(missing)} not in this environment — the "
                        f"closing block names the one install line"))
    return out


def render_mode_plan(mode: str, plan: List[Tuple[str, str]]) -> str:
    if not plan:
        return ""
    return "\n".join([f"\nMode '{mode_spec(mode).name}' will also:"]
                     + [f"  - {text}" for _key, text in plan])


def _warm_model() -> str:
    """Load (downloading on a cold cache, `fixes.MODEL_SIZE` from huggingface.co) and encode once — the model
    warm-up. Returns the live embedder id; raises with the reason when it cannot."""
    from .memory.embed import Model2VecEmbedder
    # 0.0.29 C1 re-verify M2/M3 — the fetch consent: this runs only under `setup --mode`, after
    # the human approved a plan that states the download (`plan_mode`).
    return Model2VecEmbedder(fetch_consent=True).embedder_id


def _crg_missing_cause(cause: str) -> str:
    """0.0.26 O15 — a code-review-graph on PATH from ANOTHER environment is named, not used."""
    from .crg_resolve import resolve_crg
    res = resolve_crg()
    if res.disabled:
        return f"{cause} (code-review-graph is switched off: MOKATA_CRG=off)"
    outside = res.outside
    if outside:
        return (f"{cause}; found code-review-graph on PATH outside mokata's environment "
                f"({outside}) — it is not used")
    return cause


def _crg_command() -> Optional[str]:
    from .detect import find_command
    return find_command("code-review-graph")


def model_fetch_cause(error: str, environ: Optional[Dict[str, str]] = None) -> str:
    """See `memory.embed.model_fetch_cause` — one classifier, read by setup and doctor."""
    from .memory.embed import model_fetch_cause as _cause
    return _cause(error, environ)


_EMBEDDER_KEY = "settings.memory.embedder"

#: 0.0.29 C1 (#86, rulings C-Q1/Q2 + T-Q3) — the settings a PROFILE itself names, written by every
#: door that lands it (`init --profile`, the wizard, `reconfigure --profile`: all `init.plan_init`)
#: into the manifest the human approves, and shown in that plan. `full` switches the semantic tier
#: on (`auto` degrades to hashing until mokata[full] is installed); the model is never
#: fetched by init — it downloads on first use, or in `setup --mode full`'s warm-up. The
#: code-review-graph pin is already the head of `full`'s `code_graph` chain (`profiles.py`).
PROFILE_SETTINGS: Dict[str, Tuple[Tuple[Tuple[str, ...], str], ...]] = {
    "full": ((("memory", "embedder"), "auto"),),
}


def apply_profile_settings(data: Dict[str, Any], profile: str) -> List[str]:
    """Set `profile`'s own settings in manifest `data` (in place) unless the user already set the
    key; returns the `key = value` lines it set, for the plan the human approves."""
    said: List[str] = []
    for path, value in PROFILE_SETTINGS.get(profile, ()):
        node = data.setdefault("settings", {})
        for part in path[:-1]:
            node = node.setdefault(part, {})
        if not node.get(path[-1]):
            node[path[-1]] = value
            said.append(f"{'.'.join(path)} = {value}")
    return said


def _embedder_wired(root: str) -> bool:
    from .knowledge.graph_adopt import _load_manifest_data
    data = _load_manifest_data(root)
    return bool(((data.get("settings") or {}).get("memory") or {}).get("embedder"))


def _wire_embedder(root: str, *, out: Callable[[str], None], ledger: Any) -> bool:
    """`settings.memory.embedder = auto` through the gated config write. The setup run that calls
    this was itself approved (its own gate, or `--yes`), and choosing `--mode memory|full` IS the
    request to switch the semantic tier on (P2: consent already given, not assumed)."""
    from .config_cmd import config_set
    res = config_set(root, _EMBEDDER_KEY, "auto", assume_yes=True, out=out, ledger=ledger)
    return bool(res.committed)


def _graph_pinned(root: str) -> bool:
    from .knowledge.graph_adopt import _load_manifest_data, graph_pinned_tool
    return bool(graph_pinned_tool(_load_manifest_data(root)))


def _install_line(extra: str) -> str:
    from .install_route import plan_extra_install
    return plan_extra_install(extra).display


def wire_mode(
    root: str,
    mode: str,
    *,
    ledger: Any = None,
    out: Optional[Callable[[str], None]] = None,
    present: Optional[Dict[str, Callable[[], bool]]] = None,
    warm_fn: Optional[Callable[[], str]] = None,
    crg_command_fn: Optional[Callable[[], Optional[str]]] = None,
    install_line_fn: Optional[Callable[[str], str]] = None,
    adopt_fn: Optional[Callable[..., Any]] = None,
    graph_pinned_fn: Optional[Callable[[str], bool]] = None,
    embedder_wired_fn: Optional[Callable[[str], bool]] = None,
    wire_embedder_fn: Optional[Callable[..., bool]] = None,
    rerun: str = "",
    rg_command_fn: Optional[Callable[[], Optional[str]]] = None,
    fetch: bool = True,
    model_cached_fn: Optional[Callable[[], bool]] = None,
) -> ModeWiringResult:
    """DETECT and WIRE the mode's optional dependencies. Never installs anything.

    0.0.26 L1 (`FULL-INSTALLS-EVERYTHING-IN-ONE-GO`, absorbs `WIN-FULL-SEMANTIC-OFF-AFTER-WITH-
    DEPS`). Until 0.0.25 this step INSTALLED the extras into the environment mokata runs from —
    on Windows + uv tool that env holds the running, locked `mokata.exe`, so the rebuild was
    deferred to a printed line, and a full setup took three commands and still ended "PARTIALLY
    wired" when the second setup run was missed (Jas, 2026-10-21). Now the INSTALLER fetches
    everything (`uv tool install "mokata[full]"`), and this step only:

      * detects each package (model2vec, code-review-graph, tree-sitter-typescript);
      * switches the semantic tier on (`memory.embedder = auto`) and WARMS the model — the
        model download (`fixes.COSTS["model"]`) happens here, with its cause named when blocked;
      * pins code-review-graph as the code graph (gated `adopt_graph`);
      * `full` only (0.0.26 O13, R-b): BUILDS code-review-graph's index for this repo, with
        progress, and adds the `code-review-graph index` row saying built / failed + why;
      * for anything missing, names ONE install line for THIS installer (`install_route.
        plan_extra_install`) and the setup re-run — and spawns nothing.

    The writes go through the existing gates with `assume_yes`: the setup that calls this was
    itself approved, and `--mode` is the request for exactly this wiring (ruling R-c, 0.0.26 O13:
    approving the setup run IS the consent for the embedder setting, the CRG pin and the index
    build).
    0.0.29 C1 verify H1 — `fetch=False` is the INIT door (C-Q1/Q2, §3a NEVER): the same settings
    and pin, and NOTHING fetched or built — no model warm-up, no meaning-search index, no
    code-review-graph index. The rows say where each one happens instead (first use, or
    `setup --mode full`, the separate explicit yes). The plan init shows says "init downloads
    nothing", and this is what makes that sentence true.
    DEGRADE_CLEAN: the repo is already wired when this runs; nothing here can undo that."""
    emit = out or print
    spec = mode_spec(mode)
    result = ModeWiringResult(mode=mode, rerun=rerun)
    keys = mode_dependencies(mode)
    if not keys:
        return result
    probes = {**_PRESENT, **(present or {})}
    try:
        result.rows = [DepRow(k, _DEP_LABELS[k]) for k in keys]
        for r in result.rows:
            if not probes[r.key]():
                r.status = MISSING
                r.cause = f"{_DEP_PACKAGES[r.key]} is not in the environment mokata runs from"
                if r.key == "code-graph":
                    r.cause = _crg_missing_cause(r.cause)
        if any(r.status == MISSING for r in result.rows):
            result.install_line = (install_line_fn or _install_line)(spec.extra)

        e = result.row("embeddings")
        if e is not None:
            # 0.0.29 C1 (#86): the setting is written whether or not model2vec is here yet — `auto`
            # degrades to the hashing tier until the package (and then its model) is usable and
            # switches itself on after that, so the install line alone completes the mode.
            wired = bool((embedder_wired_fn or _embedder_wired)(root))
            if not wired:
                result.actions.append(ACT_EMBEDDER)
                wired = bool((wire_embedder_fn or _wire_embedder)(root, out=emit, ledger=ledger))
            result.embedder_wired = wired
            if e.status == MISSING and not wired:
                # the install line will not fix an uncommitted write: its own cause and fix
                e.status = NOT_WIRED
                e.cause = (f"{_DEP_PACKAGES['embeddings']} is not installed and the "
                           f"`memory.embedder` setting write was not committed")
                e.fix = fix_for("embedder", "uncommitted")
        if e is not None and e.status not in (MISSING, NOT_WIRED):
            wired = result.embedder_wired
            if fetch:
                result.actions.append(ACT_MODEL_LOAD if (model_cached_fn or _model_cached)()
                                      else ACT_MODEL_FETCH)
            try:
                e.detail = ((warm_fn or _warm_model)() if fetch else
                            f"switched on; the model ({MODEL_SIZE}) is fetched only by "
                            f"`{result.rerun or setup_command_for(mode)}`, after you approve its "
                            f"plan — keyword ranking meanwhile")
                e.status = ACTIVE
            except Exception as exc:                  # noqa: BLE001 — see the D5 register
                swallowed()
                e.status = BLOCKED
                e.cause = (f"the model ({MODEL_SIZE}) could not be fetched: "
                           + model_fetch_cause(f"{type(exc).__name__}: {exc}"))
                e.fix = fix_for("meaning", "model-unfetchable", mode=mode)
            if e.status == ACTIVE and not wired:
                e.status, e.cause = NOT_WIRED, "the `memory.embedder` setting write was not committed"
                e.fix = fix_for("embedder", "uncommitted")

        g = result.row("code-graph")
        if g is not None and g.status == MISSING:
            # 0.0.29 C1 (#86): pinned before the package exists. The chain keeps the AST/lexical
            # floors beneath it (they answer meanwhile, as on every `--profile full` repo without
            # it); once installed it answers and the first structural query builds its index.
            pinned = bool((graph_pinned_fn or _graph_pinned)(root))
            if not pinned:
                if adopt_fn is None:
                    from .knowledge.graph_adopt import adopt_graph as adopt_fn
                result.actions.append(ACT_GRAPH_PIN)
                ares = adopt_fn(root, tool="code-review-graph", assume_yes=True, out=emit,
                                ledger=ledger)
                pinned = bool(getattr(ares, "committed", False))
            result.graph_adopted = pinned
            if not pinned:
                g.status = NOT_WIRED
                g.cause = ("code-review-graph is not installed and pinning it as the code graph "
                           "was not committed")
                g.fix = fix_for("code-graph", "unpinned")
        elif g is not None:
            if not (crg_command_fn or _crg_command)():
                g.status = BLOCKED
                from .crg_resolve import resolve_crg
                from .detect import env_scripts_dirs
                res = resolve_crg()
                g.cause = res.refused or (
                    "the package is installed but its `code-review-graph` command is not in "
                    "mokata's environment (" + ", ".join(env_scripts_dirs()) + ")")
                if res.outside:
                    g.cause += (f"; the code-review-graph on PATH ({res.outside}) belongs to "
                                f"another environment and is not used")
                g.fix = fix_for("code-graph", "not-installed")
            else:
                pinned = bool((graph_pinned_fn or _graph_pinned)(root))
                if not pinned:
                    if adopt_fn is None:
                        from .knowledge.graph_adopt import adopt_graph as adopt_fn
                    result.actions.append(ACT_GRAPH_PIN)
                    ares = adopt_fn(root, tool="code-review-graph", assume_yes=True, out=emit,
                                    ledger=ledger)
                    pinned = bool(getattr(ares, "committed", False))
                result.graph_adopted = pinned
                if pinned:
                    g.status = ACTIVE
                    g.detail = "pinned as the code graph"
                    if not fetch:
                        g.detail += "; its index builds on the first structural query"
                    elif mode == "full":
                        # 0.0.30 D (H1/J14) — the index is NOT built here: setup runs the tour
                        # first, then starts ONE detached build (`crg_build.ensure_building`)
                        result.graph_build_due = True
                else:
                    g.status, g.cause = NOT_WIRED, "pinning it as the code graph was not committed"
                    g.fix = fix_for("code-graph", "unpinned")

        t = result.row("graph-ts")
        if t is not None and t.status != MISSING:
            t.status = ACTIVE

        lx = result.row("lexical")
        if lx is not None and lx.status != MISSING:
            rg = (rg_command_fn or _rg_command)()
            lx.status = ACTIVE
            lx.detail = (f"ripgrep: {rg}" if rg else
                         "pure-Python floor — ripgrep ships no wheel for this machine")
    except Exception as exc:                      # noqa: BLE001 — DEGRADE_CLEAN
        # The repo is already wired; a dependency step that blows up costs the user the extra
        # tiers, never their setup. Same posture as onboarding.run_wizard.
        swallowed()
        result.notes.append(f"dependency step skipped ({type(exc).__name__}: {exc})")
        emit(f"note: the dependency step was skipped ({type(exc).__name__}: {exc}); "
             f"mokata's built-in floors are active.")
    return result


# ------------------------------------------------------------------ I-04: check on miss
# 0.0.25 I-04 (`PLUGIN-ROUTE-FIRST-SESSION-INSTALL`). Claude Code has NO plugin install hook, and
# a plugin's `dependencies` are other PLUGINS — never pip packages. So the plugin route cannot
# install a mode's optional dependencies at install time, and must not try at session time either:
# a hook that installs ~360 MB unasked is exactly what DB.S4 / P2 forbid. The documented pattern is
# CHECK ON MISS at SessionStart: if the repo's mode wants dependencies this environment lacks, the
# briefing names the commands that reach the CLI route's end state — the ONE install line for
# `mokata[<extra>]` when a package is missing, and `mokata setup claude --mode <m>` ONLY when the
# mode's settings are themselves unwired (0.0.26 L1: setup itself never installs; 0.0.29 C1 #86:
# a repo whose settings are written before the packages exist needs the install line alone).
#
# The mode is DERIVED, never recorded (the module docstring's rule — a mode is not a second config
# axis). Two persisted facts name it:
#   * profile `full`                               -> full   (only `--mode full` lands on it)
#   * profile `standard` + `settings.memory.embedder` set to a semantic embedder -> memory
#     (the user asked for the semantic tier; seatbelt structurally never sets it)
# A seatbelt / plain-standard repo has no mode dependencies, so it is never told anything.
#
# Plugin `userConfig` was considered as the place to record the mode and NOT used: `options`
# (the picker) needs Claude Code >= 2.1.271 — far above mokata's floor — and a plugin using it
# fails to LOAD below that; a free-text option adds an enable-time dialog to the one-step install
# and makes the mode a second persisted axis beside the profile.

#: The marketplace id the README tells users to install (`/plugin install mokata@mostack`).
PLUGIN_ID = "mokata@mostack"

#: Embedder names that are a request for SEMANTIC recall (`memory.embed.make_embedder`).
_SEMANTIC_EMBEDDERS = ("auto", "model2vec")


def mode_for_manifest(data: Dict[str, Any]) -> Optional[str]:
    """The adoption mode a manifest's persisted facts imply, or None when it implies none with
    dependencies. Pure (`*_for` reads; here None is a real answer: 'no mode dependencies')."""
    profile = data.get("profile")
    if profile == "full":
        return "full"
    embedder = ((data.get("settings") or {}).get("memory") or {}).get("embedder")
    if profile == "standard" and embedder in _SEMANTIC_EMBEDDERS:
        return "memory"
    return None


def _present_code_graph() -> bool:
    """'present' is what mokata will actually run (`detect.find_command`: 0.0.26 O15, mokata's own
    environment only, version-checked from installed metadata). Never imports it, never spawns."""
    from .detect import find_command
    return find_command("code-review-graph") is not None


def _present_graph_ts_spec() -> bool:
    return _importable("tree_sitter_typescript")


#: Offline, import-free presence probes for the SessionStart check (no model load, no import of a
#: heavy package, no subprocess — the hook budget).
_PRESENCE: Dict[str, Callable[[], bool]] = {
    "embeddings": _present_embeddings,
    "code-graph": _present_code_graph,
    "graph-ts": _present_graph_ts_spec,
    "lexical": _present_lexical,
}


@dataclass(frozen=True)
class FirstSessionCheck:
    """What the SessionStart check found. `*Check` = a read-only verdict (doc 85 §3)."""

    mode: Optional[str] = None
    missing: Tuple[str, ...] = ()       # human labels of what the mode still lacks
    commands: Tuple[str, ...] = ()      # what the human runs, in order, to reach the end state
    via_plugin: bool = False            # the briefing is served by the PLUGIN's hook

    @property
    def line(self) -> Optional[str]:
        """The one briefing line, or None when there is nothing to say."""
        if not self.mode or not self.missing:
            return None
        # Commands are listed, never `&&`-joined: Windows PowerShell 5.1 has no `&&`.
        steps = ", then ".join(f"`{c}`" for c in self.commands)
        if self.via_plugin:
            # 0.0.30 D (FR-1) — the plugin route's one step is a slash command the human types in
            # Claude Code (it shows one plan and asks one approval); never a terminal line.
            return (f"⚠ mokata {self.mode} mode is not complete here — missing: "
                    f"{', '.join(self.missing)}. To finish it, the human types {steps} in Claude "
                    f"Code: it shows one plan and asks one approval. Do not run it for them.")
        return (f"⚠ mokata {self.mode} mode is not complete here — missing: "
                f"{', '.join(self.missing)}. To finish it, the human runs in their terminal: "
                f"{steps}. Do not run it for them.")


def plugin_setup_command(mode: str, *, platform: Optional[str] = None) -> str:
    """The plugin route's `setup claude --mode <m>`: through `uvx`, pinned to the plugin's version
    (the same environment the plugin's MCP server runs in), with `--plugin`."""
    from .install_route import quote_arg
    from .plugin_runtime import UV_PYTHON, pin_spec
    return (f"uvx --python {quote_arg(UV_PYTHON, platform)} --from {quote_arg(pin_spec(), platform)} mokata setup claude "
            f"--mode {mode_spec(mode).name} --plugin")


def finish_commands_for(mode: str, *, packages_missing: bool, mokata_on_path: bool,
                        unwired: bool,
                        via_plugin: bool = False,
                        install_line_fn: Optional[Callable[[str], str]] = None,
                        platform: Optional[str] = None) -> Tuple[str, ...]:
    """The commands that take this machine to `mode`'s end state, in order.

    A package is missing, or there is no `mokata` CLI -> first the ONE install line: the README's
    `uv tool install "mokata[<extra>]"` on a plugin-only machine or from the plugin's uvx env
    (whose installer is not the user's), else the line for the installer that owns this env.
    Then the setup that wires — only when the repo is `unwired` (0.0.29 C1, #86: a wired repo's
    settings switch themselves on when the packages land, so the install is the one command)."""
    extra = mode_spec(mode).extra
    if via_plugin:
        # 0.0.30 D (FR-1) — the plugin route: ONE slash command. `/mokata:setup <mode>` runs the
        # plugin's pinned environment (`plugin_setup_command`) behind one plan and one approval.
        from .plugin_runtime import slash_command
        return (f"{slash_command('setup', None, env={'MOKATA_VIA_PLUGIN': '1'})} "
                f"{mode_spec(mode).name}",)
    cmds: List[str] = []
    if packages_missing or not mokata_on_path:
        if via_plugin or not mokata_on_path:
            from .install_route import quote_arg
            cmds.append(f"uv tool install {quote_arg(f'mokata[{extra}]', platform)}")
        else:
            cmds.append((install_line_fn or _install_line)(extra))
    if unwired or not cmds:
        cmds.append(setup_command_for(mode))
    return tuple(cmds)


def first_session_check(
    root: str,
    *,
    data: Optional[Dict[str, Any]] = None,
    presence: Optional[Dict[str, Callable[[], bool]]] = None,
    mokata_on_path: Optional[bool] = None,
    via_plugin: bool = False,
    install_line_fn: Optional[Callable[[str], str]] = None,
) -> FirstSessionCheck:
    """Check on miss (I-04): does this repo's mode lack anything its CLI-route end state has?

    Read-only, offline, never raises past a narrow set (the caller is a SessionStart hook that must
    never break a session), never installs and never writes. The end state compared against is
    `wire_mode`'s `complete`: every package present, the embedder wired (memory/full),
    code-review-graph pinned (full)."""
    try:
        if data is None:
            from .knowledge.graph_adopt import _load_manifest_data
            data = _load_manifest_data(root)
    except (OSError, ValueError):
        return FirstSessionCheck()
    mode = mode_for_manifest(data)
    if mode is None:
        return FirstSessionCheck()
    spec = mode_spec(mode)
    probes = {**_PRESENCE, **(presence or {})}
    # 0.0.26 L8 — on the plugin route the packages live in the plugin's pinned `mokata[full]`
    # environment, not necessarily in the Python this hook happens to run on (it may be a system
    # Python running the plugin's source). Probing THIS interpreter would report them missing
    # forever; only the repo's WIRING is this route's to check.
    missing: List[str] = [] if via_plugin else [
        _DEP_LABELS[k] for k in mode_dependencies(mode) if not probes[k]()]
    packages_missing = bool(missing)
    n_packages = len(missing)
    if spec.offers_embeddings and not (
            ((data.get("settings") or {}).get("memory") or {}).get("embedder")):
        missing.append("semantic tier switched on (memory.embedder)")
    if spec.offers_graph:
        from .knowledge.graph_adopt import graph_pinned_tool
        if not graph_pinned_tool(data):
            missing.append("code-review-graph pinned as the code graph")
    if not missing:
        return FirstSessionCheck(mode=mode, via_plugin=via_plugin)
    if mokata_on_path is None:
        from .detect import find_command
        mokata_on_path = find_command("mokata") is not None
    return FirstSessionCheck(
        mode=mode, missing=tuple(missing), via_plugin=via_plugin,
        commands=finish_commands_for(mode, packages_missing=packages_missing,
                                     mokata_on_path=mokata_on_path, via_plugin=via_plugin,
                                     unwired=len(missing) > n_packages,
                                     install_line_fn=install_line_fn))


__all__ = [
    "ADOPTION_MODES",
    "FirstSessionCheck",
    "finish_commands_for",
    "plugin_setup_command",
    "first_session_check",
    "mode_dependencies",
    "mode_for_manifest",
    "model_fetch_cause",
    "setup_command_for",
    "ModeSpec",
    "ModeWiringResult",
    "mode_names",
    "mode_spec",
    "profile_for_mode",
    "render_quickstart",
    "render_outcome",
    "wire_mode",
    "DepRow",
]
