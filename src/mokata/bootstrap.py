"""A4 — SessionStart bootstrap (sub-2k-token context injection).

At session start mokata injects one compact briefing: which stack you're in, which
capabilities are live (and which degraded), and which gates are inviolable. It is
written terse on purpose (P11 "caveman vocab") and is enforced to stay under a hard
2,000-token budget so it never crowds the context window.

Token counting here is a deliberately conservative *estimate* (chars/4, the common
rule of thumb) — the spine must not depend on a tokenizer library. The estimate runs
high rather than low, so passing the budget here means passing it for real.
"""

from __future__ import annotations
from .swallow import swallowed

import os
import sqlite3
from dataclasses import dataclass
from typing import Any, List, Optional

from . import claims as _claims
from .config import Surface
from .router import Resolution

# Hard ceiling. The briefing is built to come in far under this; the budget exists so
# the spine can *prove* it stays small, and truncate defensively if a future addition
# ever grows it.
BOOTSTRAP_TOKEN_BUDGET = 2000

# H-1a — the PER-TURN recall injection budget (`UserPromptSubmit`). A HARD 300 tokens, not a
# target: the check is `estimate_tokens(<the emitted text>) <= 300`, on the bytes that actually
# leave the hook, with `cap_summary` as the closing arithmetic backstop.
#
# It is declared HERE, beside the briefing budget, on purpose. The two are one claim — "mokata's
# automatic context injection costs at most this much per session and this much per turn" — and a
# claim split across two modules is a claim nobody can check. Doc 84's constraint on the injection
# layer says the same thing from the other side: H-1 must SHARE the budget accounting, never open
# a second competing channel. Both budgets live here; both are spent through `_emit`.
#
# Why 300 and not more: it is paid EVERY TURN. A 2k briefing costs 2k once; 300 tokens across a
# 40-turn session is already 12k. The frugality is the feature (P11) — the budget is what forces
# the injection to be the few items relevant to THIS turn rather than a standing corpus dump.
INJECTION_TOKEN_BUDGET = 300

# Stage 36 — how many captured rule/guardrail lines the briefing surfaces. A small, capped
# always-on set (P11): the rest stay retrievable via `mokata memory --kind rule`, never dumped.
BRIEFING_RULES_MAX_LINES = 12

# H-1a — the RESERVED always-on slice inside the per-turn budget. Rules and guardrails are the
# always-on set: they are what the turn must not violate, so they get a floor the ranked recall
# cannot squeeze out. Small (the briefing already carried the full set at session start); ranked
# by the turn's query so the reserved slots go to the rules this turn is most likely to touch.
INJECTION_RULES_MAX_LINES = 4

# H-1a — how many JIT items are CONSIDERED for the remainder. The budget, not this number, is what
# decides how many survive; this only bounds the ranking work.
INJECTION_JIT_TOP_K = 5

# Inviolable gates, surfaced every session (P2 + P8 — cannot be configured away).
_INVIOLABLE_GATES = [
    _claims.GATE_2,
    _claims.LOCAL_FIRST,
]

# Injected on SessionStart when a repo isn't set up yet (Stage 23 Part 4): mokata asks
# FIRST instead of waiting to be told. One offer, never a nag — the moment .mokata/ exists
# this disappears for good. It instructs Claude to offer; it never writes anything itself.
SETUP_OFFER = (
    "mokata: this project is NOT set up yet (no .mokata/). Proactively OFFER to set it up "
    "with `/mokata:setup full` (or another mode: seatbelt / standard / memory): it shows ONE "
    "plan, asks ONE approval, and ends with a tour on this repo's own code. Do not "
    "write anything until the user approves. If the user declines, do not ask again. Once it's set up, OFFER "
    "`/mokata:onboard` to capture the project's rules, guardrails, conventions, and domain "
    "context as typed memory mokata will honour — optional, never forced."
)


def build_setup_offer(budget: int = BOOTSTRAP_TOKEN_BUDGET,
                      root: "str | None" = None) -> "BootstrapResult":
    """The one-line setup offer for an uninitialized repo (Stage 23). Same shape as the
    briefing so the SessionStart hook emits it identically."""
    from .plugin_runtime import localize_commands   # lazy: the prompt hook imports this module
    text = localize_commands(SETUP_OFFER, root) + "\n"
    return BootstrapResult(text=text, token_estimate=estimate_tokens(text), budget=budget)


def estimate_tokens(text: str) -> int:
    """Conservative token estimate. ~4 chars/token, rounded up; empty -> 0."""
    if not text:
        return 0
    return -(-len(text) // 4)  # ceil division


@dataclass
class BootstrapResult:
    text: str
    token_estimate: int
    budget: int

    @property
    def within_budget(self) -> bool:
        return self.token_estimate <= self.budget


def _render(surface: Surface, include_live: bool = True, cb: Any = None,
            structure_line: Optional[str] = None, off_path: bool = False,
            session: str = "") -> str:
    if cb is None:
        from .context_budget import context_budget
        cb = context_budget(surface.manifest)
    m = surface.manifest
    lines: List[str] = []
    lines.append(f"# mokata {m.mokata_version} · profile: {m.profile}")
    lines.append("")
    # TM.S1 — the run mode (local|team) leads the live briefing so a session is never
    # ambiguous about which mode it's in. Degrade-clean (→ local); one line (token budget).
    from .run_mode import mode_line, read_mode, TEAM
    lines.append(mode_line(surface))
    # TM.S5 — in team mode the in-chat briefing carries the ONE health verdict (same cached probe
    # the badge/mode/doctor use): a broken connection is surfaced HERE, never silent, and trouble
    # offers work-locally. The session-start probe also refreshes the shared cache the badge reads.
    # Bounded (≤500ms) + degrade-clean; one compact line healthy, +offer on trouble (token budget).
    if read_mode(surface) == TEAM:
        # D5 — the fallback SHAPE, not a `pass`. This used to swallow every error, which made the
        # health verdict line AND the work-locally offer DISAPPEAR from the briefing — and their
        # ABSENCE is exactly what a local-mode briefing looks like, so a broken shared DB read as a
        # clean session. Mirror `degrade.resolve_read_routing`: on failure fall back to an OFFLINE
        # verdict and STILL PRINT THE LINE (+ the offer, since OFFLINE is trouble). `team_health`
        # itself is imported unguarded, exactly like `.run_mode` above — a first-party import that
        # cannot fail without the whole briefing being meaningless.
        import os as _os
        from . import team_health
        try:
            verdict = team_health.check(surface, environ=_os.environ)
        except (ImportError, OSError) as exc:      # check() is itself fail-closed; belt-and-braces
            verdict = team_health.HealthVerdict(team_health.OFFLINE,
                                                f"health check failed ({str(exc)[:120]})")
        lines.append(team_health.summary_line(verdict))
        if verdict.trouble:
            lines.append(f"  → {team_health.work_locally_offer()}")
    lines.append("")
    lines.append("Active gates (inviolable):")
    for gate in _INVIOLABLE_GATES:
        lines.append(f"- {gate}")
    # DOC-ONBOARD — immediately under the gates, because that is what stale wiring costs you:
    # the gates listed above are the ones this mokata HAS, not necessarily the ones wired. One
    # line, only when actually drifted (a current install's briefing is byte-identical).
    if off_path:
        # O12b — the hook-wiring check is background-refreshed (`briefing_cache.WIRING`).
        from .briefing_cache import WIRING, lookup
        drift_line = lookup(surface.root, WIRING)[1]
    else:
        drift_line = _wiring_drift_line(surface)
    if drift_line:
        lines.append(drift_line)
    # 0.0.30 C (ST-8) — a state file the state door REFUSED is said at every session start until it
    # is restored or moved aside (one listdir of the run-state dir; re-checked, so a hand-restored
    # file stops being said). Under the gates: an operation on it stops until it is resolved.
    from .briefing_cache import state_refused_lines
    lines.extend(state_refused_lines(surface.root))
    lines.append("")

    # Live capability routing — the heart of "what stack am I in right now".
    resolutions: List[Resolution] = surface.router.resolve_all()
    if resolutions:
        lines.append("Capabilities (resolved now):")
        for r in resolutions:
            if r.available and not r.degraded:
                lines.append(f"- {r.need} -> {r.tool}")
            elif r.available:
                lines.append(
                    f"- {r.need} -> {r.tool} (degraded; preferred "
                    f"'{r.preferred}' absent)"
                )
            else:
                lines.append(f"- {r.need} -> UNAVAILABLE (no provider present)")
        lines.append("")

    # GR.S4 / HP.S1 — ONE bounded, graph-derived structure line. Rides the SAME briefing text
    # (no second channel) inside the ≤2k budget; ABSENT (byte-identical) when the structural
    # floor can't summarise the repo. So a session opens knowing the real code structure, not a
    # memory of it.
    # HP.S1 (0.0.22 D2) — the repo as it is NOW: git state, the test command, the instruction files
    # present. ≤6 lines; the FIRST thing dropped when the briefing is over budget (see
    # `build_bootstrap`), because each line is one command away and the gates are not.
    if include_live:
        try:
            from .live_context import live_context_lines
            if off_path:
                # O12b — the `git status` line is background-refreshed (`briefing_cache.GIT`).
                from .briefing_cache import GIT, lookup
                live = live_context_lines(surface, max_lines=cb.live_lines,
                                          git=lookup(surface.root, GIT)[1])
            else:
                live = live_context_lines(surface, max_lines=cb.live_lines)
        except Exception:  # noqa: BLE001 — live context is a convenience, never a broken briefing
            swallowed()
            live = []
        if live:
            lines.extend(live)
            lines.append("")
    if structure_line:
        lines.append(structure_line)
        lines.append("")

    # Layers (one terse line).
    if m.layers:
        on = [name for name in m.layers if m.layer_enabled(name)]
        off = [name for name in m.layers if not m.layer_enabled(name)]
        layer_bits = []
        if on:
            layer_bits.append("on: " + ", ".join(on))
        if off:
            layer_bits.append("off: " + ", ".join(off))
        lines.append("Layers — " + "; ".join(layer_bits))

    # Constitution pointer + article count (don't inline the prose; keep budget low).
    c = surface.constitution
    if c.present:
        n = len(c.articles())
        lines.append(
            f"Constitution: {surface.mokata_dir}/constitution.md "
            f"({n} article{'s' if n != 1 else ''}) — read before non-trivial work."
        )
    else:
        lines.append("Constitution: none committed yet.")

    # Stage 36 — captured project rules/guardrails, honoured EVERY run. A small capped set
    # (P11); over-budget entries are flagged, not dumped. Degrade-clean if memory is off.
    rules_lines = (_cached_rule_lines(surface, cb.briefing_rules_lines) if off_path
                   else _always_on_rule_lines(surface, cb.briefing_rules_lines))
    if rules_lines:
        lines.append("")
        lines.append("Project rules & guardrails (always honour):")
        lines.extend(rules_lines)

    # Stage 54, on ONE derivation since 0.0.28 F: the next step `mokata suggest` gives, for this
    # session's run — ABSENT (no noise) for the pinned silent set. The hook (`off_path`) prints the
    # refresher's stored answer when it still holds for this session, else derives it.
    if off_path:
        resume_hint = _cached_resume_hint(surface, session)
    else:
        from . import hints as H
        resume_hint = resume_line(H.derive(surface.root, session=session, rules=H.PIPELINE_ONLY))
    if resume_hint:
        lines.append("")
        lines.append(resume_hint)

    # Stage 60 — "what changed since last session": ONE bounded line, read-only/derived, ABSENT
    # (no noise) on a first session or when nothing changed. So reopening a repo tells you what
    # moved while you were away. Never writes; the baseline is captured by the SessionStart hook.
    since_line = _cached_changed_since(surface) if off_path else _changed_since_line(surface)
    if since_line:
        lines.append("")
        lines.append(since_line)

    lines.append("")
    lines.append(
        "Reflex: before acting, check the relevant gate/skill; verify with evidence, "
        "not claims. Captured context/reference surfaces just-in-time when relevant "
        "(`mokata memory`), never all at once."
    )
    # SK.S4 — proactive dispatch: every mokata skill (not just brainstorm) is model-invocable
    # and should auto-fire the moment a task fits its triggers, announced with the ⛭ banner.
    lines.append(
        "Skills: mokata's capabilities are auto-firing skills — engage the matching one "
        "PROACTIVELY when a task fits it (brainstorm, spec, test, develop, review, refine, "
        "debug, bug, optimize, ship, onboard, govern, session, playbook, mcp-repair), announce "
        "it with the ⛭ banner, follow its Contract + gate, and don't engage against its "
        "stated NOT-when."
    )
    return "\n".join(lines) + "\n"


def _wiring_drift_line(surface: Surface) -> Optional[str]:
    """DOC-ONBOARD — ONE line when the harness wiring is older than the installed mokata, and
    None (byte-identical briefing) when it is current.

    This is the channel that reaches the user who never runs `doctor`: the session they are
    already in. It is honest about its own blind spot — if the wiring is dead rather than merely
    stale, this hook did not run and nothing here printed, which is exactly why the same verdict
    also rides the MCP `status` surface and `mokata doctor --wiring`.

    Derived, never re-derived: the verdict is `hook_wiring.wiring_drift` and the wording is
    `wiring_drift_line`, the same two the doctor finding and the MCP surface read. Fully
    guarded — a briefing must never fail because a diagnostic did."""
    try:
        from .hook_wiring import wiring_drift, wiring_drift_line
        return wiring_drift_line(wiring_drift(surface.root))
    except Exception:
        # The floor: this is an ADVISORY line on the SessionStart path. Anything it could raise
        # (an exotic settings.json, a half-installed package) must cost the user the line, never
        # the briefing — and `wiring_drift` is itself never-raise, so this is belt-and-braces.
        swallowed()
        return None


def _graph_structure_line(surface: Surface, inline: bool = True) -> Optional[str]:
    """The GR.S4 briefing structure line, or None (byte-identical) on any repo the structural
    floor can't summarise. Fully guarded — the briefing never crashes on it.

    0.0.26 O12 — `inline=False` (the SessionStart hook) never walks the tree: it reads the line
    `knowledge.structure_cache` keeps, refreshed by a detached job, and SAYS when it is still being
    built. `inline=True` (a human running `mokata bootstrap`) walks, and refreshes that cache."""
    try:
        if not inline:
            from .knowledge.structure_cache import cached_line
            return cached_line(surface.root, surface, spawn=False)[0]
        from .knowledge.layer import graph_structure_line
        line = graph_structure_line(surface)
        try:
            from .knowledge.structure_cache import store
            store(surface.root, line)
        except OSError:
            pass                              # an unwritable cache costs the next hook a walk-off
        return line
    except Exception:
        swallowed()
        return None


def _always_on_rule_lines(surface: Surface,
                          max_lines: int = BRIEFING_RULES_MAX_LINES) -> List[str]:
    """The capped rule/guardrail lines for the briefing, or [] when the memory store can't be read.

    D5 — this was the WORST silent degrade in the codebase. It swallowed every error and returned
    [], so the project's captured rules & guardrails simply NEVER REACHED the briefing: Claude then
    proceeded with NONE of the user's guardrails, and the briefing looked completely normal —
    byte-indistinguishable from a project that had captured no rules at all. The user believed
    governance was on and it was NOT.

    The [] fallback STAYS (a briefing must never crash the session), but it is no longer a secret:
    one loud, classed notice per process says the rules are not being applied and how to fix it.
    The narrow classes are the ones a memory read genuinely raises — the SQLite floor
    (`sqlite3.Error`: locked/corrupt/permission-broken `.mokata/`), the local IO under it
    (`OSError`), and a half-installed package (`ImportError`). A shared-Postgres failure never gets
    here: `select_memory_backend` already degrades it to the SQLite floor."""
    lines = _rule_lines_or_none(surface, max_lines)
    return [] if lines is None else lines


def _rule_lines_or_none(surface: Surface, max_lines: int) -> "Optional[List[str]]":
    """`_always_on_rule_lines`, with a failed read as None (announced) instead of [] — so O12b's
    cache can tell "no rules" (cacheable) from "could not read the rules" (never cached)."""
    try:
        from .memory import MemoryStore, always_on_lines
        # O12 — the rules read needs neither the knowledge layer nor an embedding model.
        store = MemoryStore.from_surface(surface, knowledge=False, load_model=False)
        lines, _overflow = always_on_lines(store, max_lines)
        return lines
    except (OSError, ImportError, sqlite3.Error) as exc:
        from .degrade import FAILURE_UNREACHABLE, note_degraded
        note_degraded("memory-rules", FAILURE_UNREACHABLE,
                      fallback="your project rules are NOT being applied this session",
                      fix="run `mokata doctor` to repair the memory store",
                      detail=str(exc)[:200])
        return None


def _memory_inputs(surface: Surface) -> List[str]:
    """The files the memory-derived briefing lines depend on (O12b's freshness key)."""
    from . import TEMP_LOCAL_DIRNAME
    db = os.path.join(surface.mokata_dir, TEMP_LOCAL_DIRNAME, "memory", "memory.db")
    return [db, db + "-wal", os.path.join(surface.mokata_dir, "manifest.json")]


def _cached_rule_lines(surface: Surface, max_lines: int) -> List[str]:
    """O12b — the rules lines, from the derived cache when the memory store has not changed since
    they were read (no memory-stack import), else read NOW and cached. Never served stale: rules
    are what the session must not violate. A failed read is not cached (it stays loud)."""
    from .briefing_cache import derived
    lines = derived(surface.root, f"rules:{max_lines}", _memory_inputs(surface),
                    lambda: _rule_lines_or_none(surface, max_lines),
                    keep=lambda v: v is not None)
    return [] if lines is None else lines


def _cached_changed_since(surface: Surface) -> "str | None":
    """O12b — the "changed since last session" line, cached on exactly what it compares: the
    memory store, the audit ledger and the session snapshot. Unchanged inputs ⇒ the same line."""
    from . import TEMP_LOCAL_DIRNAME
    from .briefing_cache import derived
    from .govern.ledger import AuditLedger
    from .visibility import SESSION_SNAPSHOT_FILENAME
    paths = _memory_inputs(surface) + [
        AuditLedger.path_for(surface.mokata_dir),
        os.path.join(surface.mokata_dir, TEMP_LOCAL_DIRNAME, SESSION_SNAPSHOT_FILENAME)]
    return derived(surface.root, "changed-since", paths, lambda: _changed_since_line(surface))


#: 0.0.28 F `HINTS-UNIFY-RESUME` — the briefing's next-step line IS `hints.derive`'s primary hint
#: for this session (what `mokata suggest` says), or nothing. How each answer status is shown:
RESUME_BY_STATUS = {"hints": "primary", "none": "silent", "unknown": "said"}
#: The answers the briefing says nothing for: a finished run (`none`), and two rungs the briefing
#: already covers — `init` (it offers setup) and `no-run` (there is nothing to resume).
RESUME_SUPPRESSED_STATUS = frozenset(k for k, v in RESUME_BY_STATUS.items() if v == "silent")
RESUME_SUPPRESSED_RULES = frozenset({"init", "no-run"})
_RESUME_TEXT_MAX = 160


def _clip_text(text: str, n: int) -> str:
    """`text` cut to `n` characters; a cut never leaves an unclosed back-quote (the line's LAST
    back-quoted span is its command, and a stray one would swallow it)."""
    if len(text) <= n:
        return text
    text = text[:n - 1]
    if text.count("`") % 2:
        text = text[:text.rindex("`")].rstrip(" —-(")
    return text + "…"


def resume_line(ans: "dict | None") -> "str | None":
    """The ONE briefing line for a `hints.derive` answer: `Next step for run <id>: <text> —
    `<command>``; `unknown` is said with `mokata doctor` (never silence); None for the pinned
    silent set. The command is the primary hint's — the one `mokata suggest` prints."""
    if not isinstance(ans, dict):
        return None
    how = RESUME_BY_STATUS.get(str(ans.get("status")), "said")
    if how == "silent":
        return None
    if how == "said":
        reason = " ".join(str(ans.get("reason") or "a store it needed could not be read").split())
        reason = _clip_text(reason, 200)
        tail = "" if "`mokata doctor`" in reason else " — `mokata doctor`"
        return f"mokata: next step unknown — {reason}{tail}"
    from .hints import primary
    prim = primary(ans)
    if prim is None or prim.get("rule") in RESUME_SUPPRESSED_RULES:
        return None
    run = str((ans.get("subject") or {}).get("run") or "")
    text = _clip_text(" ".join(str(prim.get("text") or "").split()), _RESUME_TEXT_MAX)
    return f"Next step{' for run ' + run if run else ''}: {text} — `{prim.get('command')}`"


def refresh_resume_hint(root: str, session: str, now: "float | None" = None) -> dict:
    """The refresher's half (O12b): derive the answer for `session` and store it keyed on exactly
    what the derivation read (`basis.inputs`) — or nothing when it read nothing, or when it is the
    `init` answer (the hook never briefs an uninitialised repo). Returns the answer.

    The key must describe the state the STORED answer was read from, and no clock can say so (a
    write in the same timestamp tick as the read looks simultaneous; Windows' py3.12 clock is
    ~16 ms coarse). So it is bracketed instead: derive once to learn the inputs, key them, derive
    again, key them again. The second answer is stored only when its inputs are the first's and
    the key did not move across it — then nothing it read changed while it read it."""
    from . import briefing_cache as BC
    from . import hints as H
    try:
        os.makedirs(BC.cache_dir(root), exist_ok=True)      # before the read: the key is stable
    except OSError:
        pass

    import time as _t
    now = _t.time() if now is None else now      # one moment: the derivation's and the key's

    def read() -> "tuple":
        ans = H.derive(root, session=session, now=now, rules=H.PIPELINE_ONLY)
        basis = ans.get("basis") or {}
        return ans, list(basis.get("inputs") or []), list(basis.get("listed") or [])

    def facts(ans) -> "tuple":
        basis = ans.get("basis") or {}
        return basis.get("pids"), basis.get("env"), basis.get("events")
    ans, inputs, listed = read()
    if (H.primary(ans) or {}).get("rule") == H.R_INIT or not inputs:
        return ans
    before, first = BC.input_key(inputs, listed), facts(ans)
    ans, again, again_listed = read()
    if again != inputs or again_listed != listed or BC.input_key(inputs, listed) != before \
            or facts(ans) != first:
        return ans                         # it moved while being read: the next refresh stores it
    BC.store_resume(root, session, ans, before, resume_line(ans), now=now)
    return ans


def _cached_resume_hint(surface: Surface, session: str = "",
                        now: "float | None" = None) -> "str | None":
    """The hook's line (0.0.28 F, round 2): the refresher's stored answer when what THIS session
    would read is what it was derived from and its `valid_until` has not passed — said with its
    age, because its text was rendered then — else the answer derived here. One derivation, two
    moments; never a placeholder. (Measured: deriving fits the session-start ceilings.)"""
    import time as _t
    from . import briefing_cache as BC
    now = _t.time() if now is None else now
    entry = BC.read_resume(surface.root)
    if entry is not None:
        until = entry["answer"].get("valid_until")
        if not (isinstance(until, (int, float)) and now >= until) and \
                BC.resume_holds(entry, session, now=now):
            line = entry["line"]                 # rendered by `resume_line` when it was stored
            if line is None:
                return None
            return line + f" (derived {BC.age_of(max(0.0, now - float(entry['at'])))} ago)"
    from . import hints as H
    return resume_line(H.derive(surface.root, session=session, now=now, rules=H.PIPELINE_ONLY))


def _changed_since_line(surface: Surface) -> "str | None":
    """The Stage 60 "since last session" briefing line, or None. Read-only/derived; degrade-clean
    (any issue / first session / no changes -> None, never an exception)."""
    try:
        from .visibility import changed_since_line
        return changed_since_line(surface)
    except (ImportError, OSError, ValueError):
        # D5 — the real raisers: a half-installed package (ImportError), an unreadable state/
        # baseline file (OSError), a torn/unparseable JSON baseline (ValueError, the base of
        # json.JSONDecodeError). Behaviour is unchanged; a typo (AttributeError) now surfaces.
        return None


# F6 — the briefing leads with a deterministic, cache-stable prefix (manifest identity +
# always-on rules + constitution) so a prompt cache hits on it; the live, per-run content
# (capability resolution, captured rules) follows after this boundary. Keeping the volatile
# part below the prefix is what lets the cache keep hitting across sessions.
_LIVE_BOUNDARY = "\n\n=== session (live) ===\n\n"


def build_bootstrap(
    surface: Surface, budget: "Optional[int]" = None,
    reanchor: "Optional[str]" = None, footer: "Optional[str]" = None,
    off_path: bool = False, session: str = "",
) -> BootstrapResult:
    """The SessionStart briefing, inside ONE budget (H-8, 0.0.22 D3).

    `budget` omitted reads `settings.context.briefing_tokens` (default 2000). `reanchor` (the D1
    post-compaction block) is placed FIRST in the live section and `footer` (the MCP reachability
    warning) last — and both are counted against the budget, where they used to be appended after
    the check: a second, unmetered channel. Over budget, the live repo block drops first; the
    defensive truncation then keeps the re-anchor block whole at the front and cuts the rest."""
    # Local import: govern imports bootstrap.estimate_tokens, so importing it at module
    # top would be circular. Resolved at call time, after both modules are loaded.
    from .context_budget import context_budget
    from .govern import stable_prefix_for
    cb = context_budget(surface.manifest)
    if budget is None:
        budget = cb.briefing_tokens
    prefix = stable_prefix_for(surface).text()      # F6: byte-stable across runs
    head = (reanchor.rstrip("\n") + "\n\n") if reanchor else ""
    if cb.problems:
        head += cb.problem_line() + "\n\n"
    # 0.0.26 O12/O12b — `off_path` (the SessionStart hook): no full-tree walk and no `git` call
    # here; both lines come from the background-refreshed caches, marked when stale or pending.
    structure = _graph_structure_line(surface, inline=not off_path)
    text = prefix + _LIVE_BOUNDARY + head + _render(surface, cb=cb, structure_line=structure,
                                                    off_path=off_path, session=session or "")
    tokens = estimate_tokens(text)
    offers: List[str] = []          # appended after the render; kept so a re-render can re-append

    # MS.S2 — SessionStart is a window's natural birth; register it in the live-session registry so
    # `mokata windows` can see it. Transient registry upkeep (ungated), degrade-clean, and does NOT
    # touch the briefing text — a registry hiccup must never affect the bootstrap output/budget.
    try:
        from .session_registry import touch as _touch_registry
        _touch_registry(surface, phase="session-start")
    except Exception:
        swallowed()
        pass

    # WT.S1 — if another mokata window is already live on this repo, append a ONE-TIME human-gated
    # worktree offer to the live section (never creates anything). Single-window sessions get no
    # offer, so their briefing is byte-identical. Degrade-clean; recomputes `tokens` when appended.
    try:
        from .session_worktree import offer_text_once
        offer = offer_text_once(surface)
        if offer:
            text = text.rstrip("\n") + "\n" + offer + "\n"
            offers.append(offer)
            tokens = estimate_tokens(text)
    except (ImportError, OSError):
        # D5 — `offer_text_once` is already degrade-clean (it returns None on any registry
        # problem); what can still reach here is a half-installed package (ImportError) or an
        # unreadable registry path under `repo_identity` (OSError). The offer is an OFFER — its
        # absence costs nothing and must never break the briefing, so the swallow stays.
        pass

    # B-SKILLS — if THIS root has no mokata skills/commands wired (a worktree / fresh checkout /
    # never-set-up root — the new-session repro), append a ONE-LINE human-gated offer so the
    # session SAYS why the `/` menu is empty and names the fix. Never writes; a root that IS wired
    # gets no offer, so its briefing is byte-identical. Local FS reads only — no subprocess, no
    # handshake — so the async SessionStart path is never blocked/slowed. Degrade-clean.
    try:
        if off_path:
            # O12b — the skills-menu check is background-refreshed (`briefing_cache`).
            from .briefing_cache import lookup, skills_name
            offer = lookup(surface.root, skills_name())[1]
        else:
            from .skills_visibility import briefing_offer
            offer = briefing_offer(surface.root)
        if offer:
            text = text.rstrip("\n") + "\n" + offer + "\n"
            offers.append(offer)
            tokens = estimate_tokens(text)
    except Exception:
        # A briefing offer is an OFFER — its absence costs nothing and must never break the
        # briefing. The check itself never raises; this guards a half-installed package.
        swallowed()
        pass

    if footer:
        text = text.rstrip("\n") + "\n\n" + footer + "\n"
        offers.append("\n" + footer)
        tokens = estimate_tokens(text)

    if tokens > budget:
        # HP.S1 — drop the live repo block FIRST (it is the most recoverable content), and say so,
        # before the defensive truncation below is allowed anywhere near the gates or the rules.
        from .live_context import DROPPED_NOTICE
        slim = (prefix + _LIVE_BOUNDARY + head
                + _render(surface, include_live=False, cb=cb, structure_line=structure,
                          off_path=off_path)).rstrip("\n")
        text = slim + "\n" + DROPPED_NOTICE + "\n" + "".join(o + "\n" for o in offers)
        tokens = estimate_tokens(text)
    if tokens > budget:
        # Defensive truncation: keep the briefing inside budget no matter what, and
        # say so plainly rather than silently dropping context. Guaranteed to fit even
        # when the notice itself is larger than a (pathologically tiny) budget.
        max_chars = budget * 4
        notice = "\n[bootstrap truncated to fit the token budget]\n"
        # The RE-ANCHOR is kept whole and moved to the front (0.0.22 verification, D-3): cut
        # from the end, a 200–700 token budget dropped it entirely — after a compaction, the one
        # block the model cannot recover from anywhere else.
        keep = reanchor.rstrip("\n") + "\n\n" if reanchor else ""
        rest = text.replace(keep, "", 1) if keep else text
        if keep and len(keep) + len(notice) < max_chars:
            text = keep + rest[: max_chars - len(keep) - len(notice)] + notice
        elif keep and len(notice) < max_chars:
            # Even the re-anchor alone is over budget: keep ITS head (the run and the next-write
            # verdict are its first lines), never the stable prefix in its place.
            text = keep[: max_chars - len(notice)] + notice
        elif len(notice) >= max_chars:
            text = notice[:max_chars]
        else:
            text = text[: max_chars - len(notice)] + notice
        tokens = estimate_tokens(text)

    return BootstrapResult(text=text, token_estimate=tokens, budget=budget)


# ==========================================================================================
# H-1a — the PER-TURN recall injection pack (`UserPromptSubmit`)
# ==========================================================================================
# The briefing answers "what project am I in"; this answers "what does THIS turn need to know".
# Memory stops being a once-per-session briefing and becomes per-turn inbuilt RAG.
#
# Three deliberate limits, each of which is a decision rather than an omission:
#
#   * ANCHOR-FREE. Items only — no code anchors, no graph handles. Binding the injection to the
#     code graph is H-6's job, and inheriting that coupling here would create it by accident
#     instead of by decision.
#
#   * LEXICAL FLOOR ONLY. `jit_recall` + `always_on_lines`, never `store.recall_relevant` — and
#     the reason is not the ranking, it is the WRITE. `recall_relevant` STAMPS the hits it
#     returns (`record_usage`, DB.S5's recency/usage telemetry), so routing a per-turn injection
#     through it would perform a durable write on EVERY turn, which is precisely the defect
#     H-1a C1 just fixed one layer down. The wider tiered retrieval (semantic + graph + K1 edge
#     expansion) is genuinely better ranking and is worth having here — the route is a
#     `recall_relevant(stamp=False)` seam, FILED (doc 84) rather than improvised now, because it
#     needs the stamp to become optional at the store rather than suppressed at the caller.
#
#   * WHOLE LINES. When the pack is over budget, whole lines are dropped lowest-relevance-first
#     and the drop is DECLARED (`+N more`). A half-sentence of a guardrail is worse than an
#     absent one: it reads as complete, and nobody can tell it was cut.


@dataclass
class InjectionResult:
    """The per-turn pack, plus what it cost and what it left out.

    `item_ids` is what was actually injected (in emitted order) — the S4 dedup ledger keys on it,
    and it is also what makes "was this item injected this turn" answerable rather than inferred
    from the rendered text."""

    text: str
    token_estimate: int
    budget: int
    rules_shown: int = 0
    items_shown: int = 0
    dropped: int = 0
    item_ids: List[str] = None          # noqa: RUF012 - populated in __post_init__

    def __post_init__(self) -> None:
        if self.item_ids is None:
            self.item_ids = []

    @property
    def within_budget(self) -> bool:
        return self.token_estimate <= self.budget


_INJECTION_HEADER = "mokata memory — relevant to this turn:"


def _dropped_notice(n: int) -> str:
    return (f"- (+{n} more relevant item(s) not shown — over the per-turn injection budget; "
            f"ask, or run `mokata memory`)")


def _fit_to_budget(header: str, reserved: List[str], ranked: List[str], budget: int):
    """Assemble `header` + `reserved` + `ranked` into at most `budget` tokens, dropping WHOLE
    lines lowest-relevance-first and DECLARING every line dropped.

    Returns `(text, kept_reserved, kept_ranked, dropped)`. Two rules decide the drop order:

      * the ranked JIT tail goes first, and `jit_recall` already returned it sorted by relevance
        descending — so "drop from the end" IS "drop the least relevant";
      * `reserved` (the always-on rules) is the floor and is only touched once `ranked` is empty.
        A rule the turn must not violate outranks a context item that merely might help.

    `dropped` counts EVERYTHING omitted, reserved lines included. Counting only the JIT tail
    would print "+5 more" on a turn that also silently dropped four guardrails — an honest-looking
    number that is wrong in the one direction that matters.

    The `+N more` notice COSTS tokens, so it is inside the fit test rather than appended after it;
    appending afterwards is how an "enforced" budget ends up exceeded by exactly one line."""
    def _render(keep_reserved: int, keep_ranked: int, dropped: int) -> str:
        lines = [header] + reserved[:keep_reserved] + ranked[:keep_ranked]
        if dropped:
            lines.append(_dropped_notice(dropped))
        return "\n".join(lines) + "\n"

    total = len(reserved) + len(ranked)
    # 1 — drop the ranked tail, lowest relevance first; the reserved slice is untouched.
    for keep in range(len(ranked), -1, -1):
        text = _render(len(reserved), keep, total - len(reserved) - keep)
        if estimate_tokens(text) <= budget:
            return text, len(reserved), keep, total - len(reserved) - keep
    # 2 — the reserved always-on slice is over budget on its own. Give up slots there too,
    # rather than emit something that silently exceeds the number this module publishes.
    for keep_reserved in range(len(reserved) - 1, -1, -1):
        text = _render(keep_reserved, 0, total - keep_reserved)
        if estimate_tokens(text) <= budget:
            return text, keep_reserved, 0, total - keep_reserved
    return "", 0, 0, total


#: R6 (0.0.27 TIERED-RECALL-SILENT-OFF) — what the turn is told when the tiered stack raised and
#: the keyword floor ranked its memory instead (the O12 rule: a turn whose ranking could not use a
#: tier SAYS so). It rides the pack's header like the other ranking notes.
TIERED_RECALL_FALLBACK_NOTE = ("ranked by keyword overlap only this turn — the tiered recall "
                               "failed ({exc}); `mokata doctor` checks the memory store")


def _ranked_injection_items(store: Any, query: str, exclude: "set",
                            kinds: tuple, jit_recall: Any,
                            top_k: int = INJECTION_JIT_TOP_K, graph_scorer: Any = None,
                            notes: "Optional[list]" = None) -> list:
    """The ranked half of the per-turn pack: the FULL tiered stack, degrading to the lexical floor.

    JIT-STAMP-SEAM. `recall_relevant(stamp=False, kinds=…)` is what makes this legal on a hook that
    fires every prompt — it suppresses both instrumentation writes (the DB.S5 usage stamp and the
    read counter) at the STORE, so the contract and the behaviour agree. Three properties are
    preserved exactly as H-1a shipped them, and each is preserved by construction rather than by
    hoping the new path happens to keep it:

      * **DEDUP BEFORE THE CUT (S4).** The exclusion goes INTO `recall_relevant(exclude_ids=…)`
        (R6, 0.0.27). It returns the top `k + len(exclude)` minus the seen items, which is what
        this function used to compute by over-fetching, so a short session is byte-identical. A
        long session no longer over-fetches past the 150-candidate bound: that over-fetch tripped
        the bound's assert on every turn and silently handed the pack to the keyword floor
        (TIERED-RECALL-SILENT-OFF). `tiered.nomination_window` moves the exclusion inside the
        ranked query there instead.

      * **ADMISSION (C2).** A ranked list has no admission threshold — `recall_relevant` returns
        the top-k of whatever it ranked, matching or not. `injection_admits` is re-applied here so
        a turn that matches nothing injects nothing. KNOWN RESIDUAL, recorded not hidden: the
        floor's order is admit → rank → cut, and this is rank → cut → admit, so a turn CAN inject
        fewer than `k` items where the floor would have found `k`. It is bounded and points the
        right way (what it drops are items the ranker put below `k` genuinely-relevant ones), and
        on the FTS path it is nearly unreachable because only matches are candidates at all.

      * **DEGRADE.** Any failure falls back to `jit_recall` — the exact pre-seam behaviour, not an
        empty pack — and is SAID: `TIERED_RECALL_FALLBACK_NOTE` is appended to `notes`, which
        `build_injection` puts in the pack's header (R6; it used to be silent). A store with no
        tiered path (a duck-typed double, a backend without `recall_relevant`) is a normal
        outcome here, not an error, and says nothing.
    """
    from .memory.brain import injection_admits
    recall = getattr(store, "recall_relevant", None)
    if recall is not None:
        try:
            # The tiers' degrade notices go to a SINK, not to stderr, and that is a deliberate
            # exception rather than an oversight — it is the same one `build_injection`'s own
            # handler already carries in prose. A tier notice ("edge expansion was bounded",
            # "semantic recall is OFF") is written for someone who RAN a recall and got a worse
            # answer than they asked for. Here nobody asked: the hook fires on every prompt, so
            # the identical notice would print every turn and what it would report is that one
            # turn got less context than it could have — never that a guarantee was broken. The
            # same degrade still announces loudly on every path a human actually invoked.
            hits = recall(query, top_k=top_k, graph_scorer=graph_scorer, exclude_ids=exclude,
                          stamp=False, kinds=kinds, degrade_out=lambda _msg: None)
            items = [h.item for h in hits if h.item.id not in exclude
                     and injection_admits(query, h.item)]
            return items[:top_k]
        except Exception as exc:  # noqa: BLE001
            # The tiered stack is an UPGRADE over a floor that still works, so falling back is
            # the designed outcome. But it is SAID in the pack (R6): before, a long session lost
            # the graph, meaning and expansion ranking on every turn and nothing told anyone.
            swallowed()
            if notes is not None:
                notes.append(TIERED_RECALL_FALLBACK_NOTE.format(exc=type(exc).__name__))
    return jit_recall(store, query, top_k=top_k, exclude_ids=exclude)


def build_injection(surface: Surface, query: str,
                    budget: "Optional[int]" = None,
                    exclude_ids: "Optional[set]" = None,
                    evidence_lines: "Optional[List[str]]" = None,
                    graph_scorer: Any = None) -> InjectionResult:
    """The per-turn pack for `query`, guaranteed to fit `budget`.

    Never raises: every failure (an unreadable store, a half-installed package, a store that
    cannot be constructed) yields an EMPTY pack, and the hook emits nothing at all. This is the
    async context-injection lane — it only ever adds context, so having nothing to add is a
    perfectly ordinary outcome and not a condition worth announcing every turn.

    `exclude_ids` is the S4 already-injected set (repeating an item the model was handed three
    turns ago spends the budget on nothing).

    H-8 (0.0.22 D3) — `budget` omitted reads `settings.context.turn_tokens` (default 300), and the
    reserved rule lines and the ranked top-k read their `settings.context` keys too: ONE budget.

    LIVE-EVIDENCE + DEV-CC (0.0.23 D1) — `evidence_lines` are the develop-time passive findings
    (`engine/live_evidence.develop_turn_lines`). They ride THIS pack, inside THIS budget: placed at
    the head of the ranked half, so they outrank recalled memory (they are about the code this turn
    touches) but never the always-on guardrails, and the ranked tail — memory first — is what the
    budget drops. No second channel and no second budget."""
    from .context_budget import context_budget
    cb = context_budget(getattr(surface, "manifest", None))
    if budget is None:
        budget = cb.turn_tokens
    if not query or budget <= 0:
        return InjectionResult(text="", token_estimate=0, budget=budget)

    exclude = exclude_ids or set()
    ranking_notes: list = []          # R6 — a ranking that fell back is said (see below)
    evidence = [ln for ln in (evidence_lines or []) if isinstance(ln, str) and ln.strip()]
    try:
        from .memory import JIT_KINDS, MemoryStore, always_on_lines, jit_recall, render_item_line
        if graph_scorer is None:
            from .memory.graph_anchors import CachedGraphScorer
            graph_scorer = CachedGraphScorer(surface.root, query)
        store = MemoryStore.from_surface(surface, knowledge=False, load_model=False)
        # Both reads are NON-COUNTING and scope/readability filtered (H-1a C1) — a per-turn
        # injection must move no durable state and must never surface a teammate's private item.
        reserved, _overflow = always_on_lines(store, cb.turn_rules_lines, query=query)
        # `exclude_ids` goes INTO the recall, not around it: filtering the RESULT would leave the
        # already-seen items occupying the top k, so a session would fall silent while unseen
        # items sat at rank k+1. The whole point of the ledger is to promote what is new.
        # The always-on slice is deliberately NOT deduped — a guardrail is not "already known"
        # because it scrolled out of the window.
        #
        # JIT-STAMP-SEAM (2026-08-01) — the ranked half now runs the FULL tiered stack
        # (lexical + semantic + graph + K1 ≤2-hop expansion, R-1 bounded candidate selection)
        # instead of the Jaccard floor, via the `stamp=False` seam that makes it legal on a hook
        # firing every prompt. Two defects closed at once, and they were the same defect:
        #   QUALITY — the pack was delivering arm A while arm D measures +33.3pp recall (DB.S8f).
        #   SCALE   — `jit_recall` reads the WHOLE visible active set, which is the pre-R-1 read
        #             R-1 removed from `recall_relevant` and left here (975 ms/turn at 100k).
        # `stamp=False` suppresses BOTH instrumentation writes (`record_usage` AND the read
        # counter), so the read-only guarantee H-1a pins by byte snapshot is unchanged.
        hits = _ranked_injection_items(store, query, exclude, JIT_KINDS, jit_recall,
                                       top_k=cb.turn_top_k, graph_scorer=graph_scorer,
                                       notes=ranking_notes)
    except Exception:  # noqa: BLE001
        # (iv) SUPPRESS-OK, and the one place the usual "announce the degrade" answer is wrong:
        # see the D5 register entry for `hook_prompt.user_prompt_submit_main`. This runs on EVERY
        # prompt, and what it would announce is that one turn got less context than it could
        # have — never that a guarantee was broken. The rules are still enforced by the gates and
        # the always-on set still reached the SessionStart briefing, which DOES announce a broken
        # memory read loudly (`_briefing_rule_lines`). Saying it again every turn buys nothing
        # and trains the user to ignore the channel.
        #
        # D1 — the develop-time evidence does not depend on the memory store, so a broken store
        # costs the turn its memory, not its live-evidence findings.
        swallowed()
        if not evidence:
            return InjectionResult(text="", token_estimate=0, budget=budget)
        reserved, hits, render_item_line = [], [], str

    ranked = evidence + [render_item_line(i) for i in hits]
    if not reserved and not ranked:
        return InjectionResult(text="", token_estimate=0, budget=budget)

    text, kept_rules, kept_ranked, dropped = _fit_to_budget(_INJECTION_HEADER, reserved, ranked,
                                                            budget)
    # O12 — a graph tier that did not apply to THIS ranking is said, never silently skipped. The
    # line rides the header and is admitted only when it displaces NOTHING: a note about ranking
    # quality never costs the turn a guardrail or an item (under a budget that tight, the pack's own
    # "+N more" line is what speaks).
    notes = list(ranking_notes)
    if hits and hasattr(graph_scorer, "note"):
        notes.append(graph_scorer.note())
    if hits and getattr(store, "semantic_skipped", False):
        # O12 — the configured embedding MODEL is never loaded on the prompt path (~0.4 s).
        notes.append("meaning-ranking skipped this turn — the embedding model is not loaded on "
                     "the prompt path; ranked without it")
    skipped = "; ".join(n for n in notes if n)
    if skipped and text:
        noted = _fit_to_budget(f"{_INJECTION_HEADER[:-1]} ({skipped}):", reserved, ranked, budget)
        if noted[1:3] == (kept_rules, kept_ranked):
            text = noted[0]
    kept = max(0, kept_ranked - len(evidence))      # memory items shown (evidence leads the half)

    # The closing ARITHMETIC backstop. `_fit_to_budget` drops whole lines and can therefore fail
    # in one shape it cannot fix: a single line longer than the entire budget (a very long rule,
    # a pathologically small budget). `cap_summary` cannot fail in that shape — it truncates to
    # `budget * 4` chars and marks the cut — so the published number holds unconditionally rather
    # than "unless someone captured a 400-token guardrail".
    from .govern.compaction import cap_summary
    handback = cap_summary(text, budget, tail=False)   # ranked: the tail is the least relevant
    return InjectionResult(text=handback.summary, token_estimate=handback.tokens, budget=budget,
                           rules_shown=kept_rules, items_shown=kept, dropped=dropped,
                           item_ids=[i.id for i in hits[:kept]])
