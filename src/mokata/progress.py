"""Stage 27 — run-progress UX (a read-only view over existing run-state).

A glanceable step tracker so a multi-phase run is legible instead of opaque: the ordered
phases (with their gates) marked done / current / pending, plus counts ([done/total]), and a
one-line active-skill banner. It is **derived** from the persisted run-state
(`pipeline_run__<id>` checkpoints) + the canonical `PIPELINE_PHASES`, so it is a single
source that can't drift from what the engine actually did. Read-only, local, no telemetry; a
run that doesn't exist degrades to a friendly message, never an error.
"""

from __future__ import annotations
from .swallow import swallowed

import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .errors import MokataError

from .brainstorm import PIPELINE_PHASES

# Defined BEFORE the govern import below: `legibility` imports `STAGE_BADGE_STAGES` from here, and
# the `.govern.resume` import kicks off govern → enforce → legibility. Defining it up front lets
# that (pre-existing) import cycle resolve when `progress` is imported cold — e.g. during the SK.S1
# standalone skill regen (`python -m mokata.agent_skills`), which renders the single-sourced
# activation line from this module. See the Stage 54b block below for the full rationale of the set.
STAGE_BADGE_STAGES = ("brainstorm", "spec", "develop", "review", "ship")

from .govern.resume import CHECKPOINT_PREFIX, PipelineCheckpoint  # noqa: E402
from .pipeline import PHASE_GATES  # noqa: E402
from .plugin_runtime import localize_commands

DONE, CURRENT, PENDING = "done", "current", "pending"
_GLYPHS = {DONE: "✓", CURRENT: "▶", PENDING: "○"}        # ✓ ▶ ○
_ASCII_GLYPHS = {DONE: "[x]", CURRENT: "[>]", PENDING: "[ ]"}

NO_RUN_MESSAGE = (
    "mokata · no run in progress — no tracked run exists in this repo yet. Start one with "
    "/mokata:brainstorm (a new problem; it registers the run) or /mokata:refine (existing code), "
    "or resume an interrupted run with /mokata:resume."
)


@dataclass
class ProgressStep:
    phase: str
    status: str                       # done | current | pending
    gate_id: Optional[str] = None
    note: str = ""


@dataclass
class RunProgress:
    active: bool
    total: int
    done: int = 0
    pending: int = 0
    run_id: Optional[str] = None
    steps: List[ProgressStep] = field(default_factory=list)
    current: Optional[str] = None
    next_phase: Optional[str] = None
    complete: bool = False
    message: str = ""

    def to_dict(self) -> dict:
        return {
            "active": self.active, "run_id": self.run_id,
            "done": self.done, "total": self.total, "pending": self.pending,
            "current": self.current, "next": self.next_phase, "complete": self.complete,
            "steps": [{"phase": s.phase, "status": s.status, "gate": s.gate_id,
                       "note": s.note} for s in self.steps],
            "message": self.message,
        }


# --------------------------------------------------------------- run discovery
def list_runs(store: Any) -> List[str]:
    """Run ids with a persisted checkpoint, by scanning the state dir (the StateStore has
    no list API). Sorted, deterministic; empty when none / unreadable."""
    root = getattr(store, "root", None)
    if not root or not os.path.isdir(root):
        return []
    out: List[str] = []
    for fn in sorted(os.listdir(root)):
        if fn.startswith(CHECKPOINT_PREFIX) and fn.endswith(".json"):
            out.append(fn[len(CHECKPOINT_PREFIX):-len(".json")])
    return out


def list_runs_by_recency(store: Any) -> List[str]:
    """`list_runs` re-ordered OLDEST → NEWEST by the checkpoint file's mtime (ties broken by id, so
    the order stays deterministic). Empty when none / unreadable.

    REVIEW-FIX.R1 fold-in — `list_runs` sorts by NAME and run ids are `uuid4().hex`
    (`session.current_run_id`), so a lexicographic order carries NO time information: every "most
    recent run" read off it was an ARBITRARY run. The checkpoint file's mtime is the recency signal
    that actually exists on disk (it is rewritten on every `mark_passed`/`mark_completed`, so it
    tracks last activity). `list_runs` itself is UNCHANGED — its by-name order is what
    `list_sessions` and the state scans rely on; only the callers that CLAIM recency use this."""
    runs = list_runs(store)
    if not runs:
        return []
    root = getattr(store, "root", None) or ""

    def _mtime(rid: str) -> float:
        try:
            return os.path.getmtime(os.path.join(root, CHECKPOINT_PREFIX + rid + ".json"))
        except OSError:
            return 0.0            # unreadable stamp sorts oldest; never raises into a read path

    return sorted(runs, key=lambda rid: (_mtime(rid), rid))


def _shipped_run_ids(store: Any, run_id: Optional[str] = None) -> set:
    """Run ids whose most-recent logged user-stage is `ship`, or whose most-recent event of that
    kind is `run_finished` — the terminal END-OF-RUN signals in the progress-event log. B-LIFE
    grounds "finished" here (not on the pipeline checkpoint). 0.0.22 C1 (`B-LIFE-FU`) added the
    ship-completion event `run_finished`, the record that the run is over; entering `ship` (its
    `stage_enter`) still retires the run from the badge, as it did before. Uses the LAST stage_enter
    per run (matching the badge's forward-only view), so a run that re-entered develop after ship
    reads as active again. One bounded log read. Degrade-clean: no/broken log -> empty set (nothing
    is retired), so an unreadable log can never wrongly hide a run.

    REVIEW-FIX.R2 — the scan runs BACKWARD under a byte cap (`read_events_backward`) instead of over
    the trailing `DEFAULT_TAIL`=200 events, and walking backward the FIRST `stage_enter` seen for a
    run IS its most recent one, so the per-run answer is identical wherever the old window happened
    to contain the evidence. Where it did not, the old read was wrong in the worst direction:
    RETIREMENT itself got truncated away, so a shipped run read as unshipped and `find_active_run`
    resurrected it as "the current run". Passing `run_id` asks the single-run question
    (`run_resolver._run_is_shipped`) and stops the scan at that run's first match."""
    furthest: dict = {}
    stamps: dict = {}
    try:
        from .progress_events import ProgressLog, RUN_FINISHED, STAGE_ENTER
        for e in ProgressLog.from_state_dir(store.root).read_events_backward():
            etype = e.get("type")
            if etype == RUN_FINISHED:
                stage = "ship"             # the ship-completion event: terminal by definition
            elif etype == STAGE_ENTER:
                stage = e.get("stage")
            else:
                continue
            if stage not in STAGE_BADGE_STAGES:
                continue
            rid = e.get("run_id")
            if run_id is not None and rid != run_id:
                continue
            if rid not in furthest:
                furthest[rid] = stage      # backward scan: the first seen IS the last logged
                stamps[rid] = e.get("ts") or ""
            if run_id is not None:
                break                      # the one run asked about is settled — read no further
    except Exception:
        swallowed()
        furthest = {}
    shipped = {rid for rid, s in furthest.items() if s == "ship"}
    return _with_finish_index(store, shipped, furthest, stamps, run_id)


def _with_finish_index(store: Any, shipped: set, furthest: dict, stamps: dict,
                       run_id: Optional[str]) -> set:
    """0.0.31 X1 (SX-7, M2) — the log's answer UNION the per-run finish index, minus a run whose
    last logged stage (not ship) is newer than its finish (a later `stage_enter` re-activates it)."""
    from .progress_finish import read_finish_index
    index, _bad = read_finish_index(getattr(store, "root", "") or "")
    for rid, at in index.items():
        if run_id is not None and rid != run_id:
            continue
        if furthest.get(rid) not in (None, "ship") and (stamps.get(rid) or "") > at:
            continue
        shipped.add(rid)
    return shipped


def _root_of(store: Any) -> Optional[str]:
    """The repo root behind a `StateStore` — `tdd_state.root_of_state_dir` over `store.root`, so
    every read surface here recovers the repo the SAME way (RUN-ID-DRIFT). None when the store is
    not a mokata state dir; the caller then has nothing to resolve against and says so."""
    try:
        from .tdd_state import root_of_state_dir
        return root_of_state_dir(getattr(store, "root", "") or "")
    except Exception:
        swallowed()
        return None


def _no_active_run_message(store: Any, root: Optional[str] = None,
                           res: Any = None) -> str:
    """The message for "no run to show" — and RUN-ID-DRIFT makes it say WHICH kind of nothing.

    Three cases, three sentences, because the human needs a different thing from each (Class 1 on
    the user-facing surface): several runs the resolver refused to choose between ⇒ name one
    (`run_resolver.unresolved_reason`, shared word-for-word with every other surface); every run
    shipped ⇒ report the most-recent as finished-THEN — "last run '<id>' completed <when>" — plus
    the PH-GATE.S0 recovery guidance; no runs at all ⇒ the plain `NO_RUN_MESSAGE`.

    Before this stage the ambiguous case did not exist as a case: `find_active_run` picked a run and
    the message was never reached. That pick is OSS #44.

    REVIEW-FIX.R1 fold-in — "the most recent one" is read off `list_runs_by_recency` (checkpoint
    mtime), not off the by-NAME order's last element, which over `uuid4().hex` ids named an
    arbitrary run in the sentence that says "last run"."""
    if res is not None and getattr(res, "ambiguous", False):
        # "Cannot name a run" splits once more on the DISPLAY surface: a repo whose every run has
        # SHIPPED is not ambiguous to a human, it is finished, and B-LIFE's finished-THEN sentence
        # is the useful thing to say. The resolver is right to call it ambiguous — it genuinely
        # cannot name a current run — but "which of these five did you mean?" is the wrong question
        # when the honest answer is "none, they are all done".
        if not set(res.candidates) - _shipped_run_ids(store):
            return _finished_then_message(store)
        from .run_resolver import unresolved_reason
        return "mokata · " + unresolved_reason(res)
    return _finished_then_message(store)


def _finished_then_message(store: Any) -> str:
    """B-LIFE's finished-THEN sentence — "last run '<id>' completed <when> — no active run" — plus
    the PH-GATE.S0 recovery guidance (`NO_RUN_MESSAGE`), so the user still learns how to start or
    resume a tracked run. No timestamp on record ⇒ "completed" without the when, never a crash. No
    runs at all ⇒ the plain `NO_RUN_MESSAGE`.

    REVIEW-FIX.R1 fold-in — "the most recent one" is read off `list_runs_by_recency` (checkpoint
    mtime), not off the by-NAME order's last element, which over `uuid4().hex` ids named an
    arbitrary run in the sentence that says "last run"."""
    runs = list_runs_by_recency(store)
    if not runs:
        return localize_commands(NO_RUN_MESSAGE, _root_of(store))
    rid = runs[-1]                                        # the most recent on record
    when = PipelineCheckpoint(store, rid).completed_at
    when_txt = f" {when}" if when else ""
    return (f"mokata · last run '{rid}' completed{when_txt} — no active run. "
            + localize_commands(NO_RUN_MESSAGE, _root_of(store)))


# --------------------------------------------------------------- the model
def build_progress(store: Any, run_id: Optional[str] = None,
                   phases=PIPELINE_PHASES, root: Optional[str] = None) -> RunProgress:
    """Derive the progress view for `run_id` — or, given `root`, for THE run this caller is in.

    RUN-ID-DRIFT — resolution is `run_resolver.resolve_run`, the one resolver every surface reads,
    so `mokata progress` can no longer report a different run than the one a call stamps into.
    Resolution is rooted at the REPO, which `root` names; when it is omitted the root is recovered
    from the store's own directory (`tdd_state.root_of_state_dir`, the declared inverse of
    `state_dir`) — so a caller holding only a `StateStore` still gets THE run rather than a scan.
    A store that is not a mokata state dir recovers no root and the view is inactive, which is the
    honest answer: the scan that used to fill that gap is the defect. Never raises.

    B-LIFE retirement is applied HERE, to a RESOLVED run only, not inside the resolver: a run that
    reached its terminal `ship` stage is reported as finished-THEN rather than current-NOW. It is a
    DISPLAY rule, and the resolver must stay free of it so the review verdict key survives
    `mokata progress mark ship` (REVIEW-FIX.R1). An EXPLICIT `run_id` is never retired — asking for
    a run by name means you want to see that run, shipped or not."""
    total = len(phases)
    rid, res = run_id, None
    if rid is None:
        root = root if root is not None else _root_of(store)
    if rid is None and root is not None:
        from .run_resolver import resolve_run
        res = resolve_run(root)
        rid = res.run_id
        if rid is not None and rid in _shipped_run_ids(store, rid):
            rid = None                       # B-LIFE — finished; fall to the finished-THEN message
    if rid is None:
        return RunProgress(active=False, total=total, pending=total,
                           message=_no_active_run_message(store, root, res))

    if store.read(CHECKPOINT_PREFIX + rid) is None:
        # No checkpoint for this run — friendly, inactive (never an error). The two ways to get
        # here read differently to a human and so are worded differently: a NAMED run that does not
        # exist is a typo or a stale id, while a RESOLVED run without a checkpoint is a run whose
        # evidence is on disk but whose phase tracking never started (the candidate set counts
        # approach/spec/tdd state, not just checkpoints — deliberately, since that is the set the
        # gate hook enforces on).
        if run_id is not None:
            return RunProgress(active=False, total=total, pending=total, run_id=run_id,
                               message=f"mokata · no run '{run_id}' on record. "
                                       + localize_commands(NO_RUN_MESSAGE, _root_of(store)))
        return RunProgress(active=False, total=total, pending=total, run_id=rid,
                           message=(f"mokata · run '{rid}' has state in this repo but no tracked "
                                    f"pipeline checkpoint, so there are no phases to show. "
                                    + localize_commands(NO_RUN_MESSAGE, _root_of(store))))

    cp = PipelineCheckpoint(store, rid)
    passed = [p for p in cp.passed if p in phases]
    passed_set = set(passed)
    current = cp.resume_phase(phases)        # first phase after the last passed (or None)
    complete = current is None

    steps: List[ProgressStep] = []
    for p in phases:
        gate = PHASE_GATES.get(p)
        if p in passed_set:
            status, note = DONE, (f"{gate.id} passed" if gate else "")
        elif p == current:
            status = CURRENT
            note = f"{gate.id} ({gate.kind})" if gate else "in progress"
        else:
            status, note = PENDING, ""
        steps.append(ProgressStep(p, status, gate.id if gate else None, note))

    done = len(passed_set)
    next_phase = None
    if current is not None:
        i = phases.index(current)
        next_phase = phases[i + 1] if i + 1 < len(phases) else None

    return RunProgress(active=True, total=total, done=done, pending=total - done,
                       run_id=rid, steps=steps, current=current,
                       next_phase=next_phase, complete=complete)


# --------------------------------------------------------------- session lifecycle (Stage 50)
@dataclass
class SessionInfo:
    run_id: str
    done: int
    total: int
    last_passed: Optional[str]      # the most recent passed gate (None for a fresh run)
    resume_phase: Optional[str]     # the phase resume would continue at (None = complete)
    complete: bool
    active: bool                    # the run `resume` (with no id) would pick


def list_sessions(store: Any, phases=PIPELINE_PHASES,
                  root: Optional[str] = None) -> List["SessionInfo"]:
    """All runs with a checkpoint — id, progress, last-passed/resume phase, complete/active.
    Read-only + bounded (one row per recorded run); empty list when there are none.

    RUN-ID-DRIFT — `active` is the ONE resolver's answer (given `root`), so the run this listing
    stars is the run every other surface acts on. Without a `root` NO row is starred: an unstarred
    listing is honest about not knowing, where the old scan starred an arbitrary row and made five
    drifted runs look like one chosen one."""
    from .run_resolver import resolve_run
    root = root if root is not None else _root_of(store)
    active = resolve_run(root).run_id if root is not None else None
    out: List[SessionInfo] = []
    for rid in list_runs(store):
        cp = PipelineCheckpoint(store, rid)
        passed = [p for p in cp.passed if p in phases]
        rp = cp.resume_phase(phases)
        out.append(SessionInfo(run_id=rid, done=len(passed), total=len(phases),
                               last_passed=cp.last_passed(), resume_phase=rp,
                               complete=rp is None, active=(rid == active)))
    return out


# --------------------------------------------------------------- renderers
def render_progress(progress: RunProgress, ascii_only: bool = False,
                    surface: Any = None) -> str:
    """The run-progress block. No run → the friendly message (degrade-clean).

    Stage 6d — when a `surface` is passed (the `/progress` command's MAX-detail view), the
    detailed 7-phase tracker is FOLLOWED by the 5 user-stage arc (brainstorm→spec→develop→
    review→ship, done/current/pending) with the 6c develop sub-counter and an explicit
    "what's pending this session". That arc is DERIVED from `_badge_state` — the SAME single
    source the always-on badge uses, never a second progress model. With no surface (the CLI
    `--lanes`-less default callers that don't pass one, and every existing caller) the block
    is byte-identical to before, so nothing regresses."""
    if not progress.active:
        return progress.message
    glyphs = _ASCII_GLYPHS if ascii_only else _GLYPHS
    lines = [f"mokata · run  [{progress.done}/{progress.total} done]"]
    for s in progress.steps:
        suffix = ""
        if s.status == CURRENT:
            suffix = "   ← you are here" if not ascii_only else "   <- you are here"
            if s.note:
                suffix += f"  ({s.note})"
        elif s.status == DONE and s.note:
            suffix = f"   {s.note}"
        lines.append(f"  {glyphs[s.status]} {s.phase:<16}{suffix}")
    if progress.complete:
        lines.append("run complete ✓" if not ascii_only else "run complete [x]")
    else:
        nxt = progress.next_phase or "—"
        lines.append(f"next: {nxt}     ·     pending: {progress.pending}/"
                     f"{progress.total}")
    lines.extend(_user_stage_arc_lines(surface, ascii_only))   # 6d — MAX detail, degrade-clean
    lines.extend(_worktree_lines(surface, progress, ascii_only))   # WT.S4 — binding | run-start offer
    if surface is not None:                                     # SK.S1 — same active-skill line
        skill_line = active_skill_surface(surface)             # as the statusline / in-chat use
        if skill_line:
            lines.append(skill_line)
    return "\n".join(lines)


def _worktree_lines(surface: Any, progress: "RunProgress",
                    ascii_only: bool = False) -> List[str]:
    """WT.S4 — the run's worktree standing, on the surface the run is already shown on.

    Exactly ONE of two things, never both: the run is BOUND (surface which worktree/branch it owns,
    every time — a binding you have to remember isn't surfaced), or it is UNBOUND (offer it a
    worktree ONCE per run — the run-start offer; a second print would be a nag). The offer creates
    nothing. Returns `[]` with no surface or on ANY problem, so an unbound run in a non-git repo
    sees a block byte-identical to before."""
    if surface is None:
        return []
    try:
        from .session_worktree import binding_line, emit_run_start_offer_once
        bound = binding_line(surface, run_id=progress.run_id, ascii_only=ascii_only)
        if bound:
            return ["", bound]
        out: List[str] = []
        emit_run_start_offer_once(surface, out=out.append, ascii_only=ascii_only)
        return ["", *out] if out else []
    except Exception:
        swallowed()
        return []


def _user_stage_arc_lines(surface: Any, ascii_only: bool = False) -> List[str]:
    """The 5 user-stage arc (done/current/pending) + the 6c develop sub-counter + an explicit
    "what's pending this session" (the stages after the active one), DERIVED from `_badge_state`
    — the SAME source the always-on badge reads (the 6b log + the checkpoint), never a new model.
    Returns `[]` (nothing appended) with no surface or on ANY derivation problem, so the block
    degrades clean to today's phase-only view."""
    if surface is None:
        return []
    try:
        active, counter = _badge_state(surface)
    except Exception:
        swallowed()
        return []
    if active is None:
        return []
    glyphs = _ASCII_GLYPHS if ascii_only else _GLYPHS
    active_idx = STAGE_BADGE_STAGES.index(active)
    cells = []
    for i, s in enumerate(STAGE_BADGE_STAGES):
        if i < active_idx:
            cells.append(f"{glyphs[DONE]} {s}")
        elif i == active_idx:
            label = f"{s} [{counter}]" if counter else s     # 6c develop / spec sub-counter
            cells.append(f"{glyphs[CURRENT]} {label}")
        else:
            cells.append(f"{glyphs[PENDING]} {s}")
    pending = list(STAGE_BADGE_STAGES[active_idx + 1:])
    return ["",
            "user stages:  " + "  ·  ".join(cells),
            "pending this session: " + (", ".join(pending) if pending else "—")]


# =============================================================== Stage 70c — native to-do widget
# One MORE renderer over the SAME RunProgress — never a second progress model. It projects the
# existing build_progress() view into the shape a harness's NATIVE to-do widget wants: a one-line
# summary + ordered items each marked done | in_progress | pending (the harness's own idea of a
# checklist). mokata cannot call the to-do tool itself — the AGENT renders the widget, driven by
# the single PROGRESS_INSTRUCTION; this function just gives it the derived items so it never has to
# invent them. Read-only, deterministic, degrade-clean: no run (or a surface it can't read) -> an
# empty summary + [] items, which the agent falls back from to the printed run-progress block.

# Native-widget vocabulary: RunProgress' `current` is the widget's `in_progress`.
_TODO_STATUS = {DONE: "done", CURRENT: "in_progress", PENDING: "pending"}


def _todo_summary(prog: "RunProgress") -> str:
    """The widget's top summary line, DERIVED from the same RunProgress counts."""
    if prog.complete:
        return f"mokata · run [{prog.done}/{prog.total} done] — complete"
    cur = prog.current or "—"
    return f"mokata · run [{prog.done}/{prog.total} done] — current: {cur}"


def build_todo_items(surface: Any, run_id: Optional[str] = None,
                     phases=PIPELINE_PHASES) -> dict:
    """Project the EXISTING RunProgress into `{summary, items:[{step, status}]}` for a native
    to-do widget. A THIN renderer: it calls build_progress() and never recomputes progress, so it
    cannot drift from the badge / block / lanes views. The active stage's sub-steps are surfaced
    when the run-state carries them (none today — degrade-clean, so none are invented). Pure,
    read-only, deterministic; no run / an unreadable surface -> `{"summary": "", "items": []}`."""
    try:
        store = surface.state
        prog = build_progress(store, run_id=run_id, phases=phases,
                              root=getattr(surface, "root", None))
    except Exception:
        swallowed()
        return {"summary": "", "items": []}
    if not prog.active:
        return {"summary": "", "items": []}
    items = [{"step": s.phase, "status": _TODO_STATUS[s.status]} for s in prog.steps]
    return {"summary": _todo_summary(prog), "items": items}


# =============================================================== Stage 54b — the stage badge
# A persistent "mode badge" (the feel of Claude Code's own "plan mode on" indicator) that
# always shows which USER-FACING stage a run is in. The five user stages are the pipeline
# SKILLS a user steps through — distinct from the 7 internal PIPELINE_PHASES the engine runs
# under the hood. We DERIVE the active user stage from the same read-only run-state
# build_progress() already exposes (+ an in-progress brainstorm), collapsing the internal
# phases onto the user-visible arc. Read-only, deterministic, degrade-clean: no run -> a
# minimal `mokata`, never an error; nothing new is ever written.
# (STAGE_BADGE_STAGES is defined near the top of this module so the govern→legibility import cycle
# resolves on a cold `progress` import; see the note there.)

# How the internal pipeline maps onto the user-facing arc:
#   brainstorm phase / in-progress brainstorm -> "brainstorm"
#   analysis..emit (building + emitting the spec) -> "spec"
#   the pipeline is complete (spec emitted) -> "develop" (the next thing the user does)
# develop/review/ship are separate skills with no shared pipeline checkpoint, so the run
# checkpoint alone can't tell them apart. Stage 6b closes that: the develop/review/ship
# skills append a `stage_enter` to the append-only progress-event log, and _badge_state
# reads it to advance the badge across ALL FIVE stages. The log is a COMPATIBLE SUBSET of
# 0.1.0's R1.S1a event stream (one persistence layer, not two). Zero fabrication — the
# badge only claims a stage the log actually recorded; absent/corrupt log -> the
# checkpoint-derived default (today's behaviour), never an error.


def _logged_user_stage(surface: Any, run_id: Optional[str]):
    """The furthest user-stage the Stage-6b progress log recorded (its most recent
    `stage_enter`), or None when the log is absent/empty/unreadable. When `run_id` is
    given (an active pipeline run exists) only that run's events count, so a NEW run's
    fresh brainstorm is never shadowed by a PRIOR run's stale ship event; with no active
    run the whole log is the only signal, so its latest transition is used. Degrade-clean:
    any problem -> None (the caller falls back to the checkpoint-derived default)."""
    try:
        from .progress_events import ProgressLog, STAGE_ENTER
        events = ProgressLog.from_surface(surface).read_events()
    except Exception:
        swallowed()
        return None
    stage = None
    for e in events:
        if e.get("type") != STAGE_ENTER:
            continue
        if e.get("stage") not in STAGE_BADGE_STAGES:
            continue
        if run_id is not None and e.get("run_id") not in (run_id, None):
            continue
        stage = e.get("stage")          # forward-appended; the last match is "where we are"
    return stage


def statusline_enabled(surface: Any) -> bool:
    """settings.ux.statusline — the badge is opt-OUT (default True). A broken/absent surface
    reads as enabled so the default-on behaviour is never silently lost."""
    try:
        return bool((surface.manifest.setting("ux", {}) or {}).get("statusline", True))
    except Exception:
        swallowed()
        return True


# Stage 6d — the badge is EVERYTHING-ON by default. `full` renders the complete arc (per-stage
# glyphs + the spec/develop counters + the fan-out agents summary); `minimal` dials DOWN to the
# active cell alone. Opt-DOWN and degrade-clean, read EXACTLY like `statusline_enabled`: any
# absent / broken / unrecognised value reads as `full`, so the complete picture is never silently
# lost — the user must deliberately choose `minimal`.
BADGE_FULL, BADGE_MINIMAL = "full", "minimal"

# §7g — the two answers `build_stage_badge` can give WITHOUT a stage strip, which used to be one
# string. `BADGE_NO_RUN` is a REAL answer and is kept byte-identical to what shipped: this session
# is bound to no run, everything is healthy, there is simply nothing to show. `BADGE_UNRESOLVED` is
# an ABSENT answer: the surface could not be read, so mokata does not KNOW what stage this is, and
# saying "mokata" there was an absent answer wearing a pass.
#
# It has to be legible in the width a statusline actually has, so it is a glyph and two words
# rather than a sentence — but it must say WHAT it could not do, not merely differ (§7g's closing
# rule: an answer that carries its own provenance cannot be mistaken for a different answer).
BADGE_NO_RUN = "mokata"
BADGE_UNRESOLVED = "mokata ▸ ⚠ unreadable"
BADGE_UNRESOLVED_ASCII = "mokata > [!] unreadable"


def badge_verbosity(surface: Any) -> str:
    """settings.ux.badge_verbosity — `full` (default, everything on) | `minimal` (active cell
    only). Opt-DOWN, degrade-clean: an absent/broken/unrecognised value reads as `full`, mirroring
    statusline_enabled's opt-out default so the full badge is never silently lost."""
    try:
        v = (surface.manifest.setting("ux", {}) or {}).get("badge_verbosity", BADGE_FULL)
        return BADGE_MINIMAL if v == BADGE_MINIMAL else BADGE_FULL
    except Exception:
        swallowed()
        return BADGE_FULL


# WATCH-FOLD — settings.ux.progress: where `mokata watch` shows the run. `terminal` (the
# default, the floor) prints the lanes; `ide` opens the IDE on its Sessions screen; `both` does
# both. The self-contained HTML dashboard this setting used to switch on is gone (folded into the
# IDE), and so is its `dashboard` value. The manifest is the user's data: a stored value outside
# the set is REFUSED by `mokata watch` with the command that fixes it — never read as a tier.
UX_TERMINAL, UX_IDE, UX_BOTH = "terminal", "ide", "both"
UX_PROGRESS_VALUES = (UX_TERMINAL, UX_IDE, UX_BOTH)


def ux_progress(surface: Any) -> Tuple[Optional[str], Optional[str]]:
    """`(tier, refused)` — the tier `mokata watch` uses, or `(None, <stored value>)` when the stored
    value is not one of `UX_PROGRESS_VALUES`. There is no fallback tier: the caller refuses."""
    from .manifest import ManifestError
    try:
        val = (surface.manifest.setting("ux", {}) or {}).get("progress")
    except (AttributeError, ManifestError):
        val = None
    if val is None or val in UX_PROGRESS_VALUES:
        return (val or UX_TERMINAL), None
    return None, str(val)


def _badge_state(surface: Any, *, run_id: Optional[str] = None, session_mode: bool = False):
    """(active_user_stage, counter) derived read-only from run-state + the Stage-6b progress
    log — (None, "") with no run and no log. `counter` is the pipeline phase fraction shown
    only during the spec stage.

    Two sources, combined as FURTHEST-FORWARD (honest, forward-only): the pipeline checkpoint
    tells brainstorm/spec/develop; the append-only progress log advances the badge into
    develop/review/ship (the transitions the checkpoint can't see). The log can only move the
    badge FORWARD past the checkpoint-derived stage, never backward — a stage is claimed only
    if one source genuinely recorded it. Degrade-clean: no log -> the checkpoint default; no
    checkpoint but a log -> the log's stage (the user did enter it).

    B-BADGE — `session_mode` selects the run SESSION-AWARELY (the caller resolved `run_id` for THIS
    Claude Code session via `run_resolver.resolve_badge_run`): `run_id is None` renders CLEAN (the
    session is bound to no run), and a set `run_id` renders exactly that run. The brainstorm-progress
    short-circuit is SKIPPED in session mode: that key is scoped by the CURRENT process's mokata
    session_id (a statusline-hook uuid), unrelated to the Claude session being rendered, so trusting
    it would leak a foreign session's mid-stream state.

    RUN-ID-DRIFT — the non-session path resolves through the SAME one resolver (`root=surface.root`)
    rather than the deleted `find_active_run` scan, so an older/non-Claude caller's badge names the
    same run as every other surface, and an ambiguous repo badges nothing instead of an arbitrary
    run's stage strip."""
    store = surface.state                       # may raise on a broken surface -> caller guards
    if session_mode:
        if run_id is None:
            return None, ""                     # this session is bound to no run -> clean badge
        prog = build_progress(store, run_id=run_id)
    else:
        try:
            from .brainstorm import restore_brainstorm_progress
            if restore_brainstorm_progress(store) is not None:
                return "brainstorm", ""         # mid-stream exploration (HARD-GATE still holds)
        except Exception:
            # D5 — broad + silent ON PURPOSE: this is a COSMETIC refinement of a statusline badge. On
            # any failure the badge falls through to the checkpoint-derived stage below (still true,
            # just less specific), so nothing degrades — and a notice printed from the statusline,
            # which the harness re-runs on every state change, would be the noisiest line in mokata.
            swallowed()
            pass
        prog = build_progress(store, root=getattr(surface, "root", None))
    # checkpoint-derived candidate (today's behaviour) + the active run id to scope the log.
    if not prog.active:
        ckpt_stage, counter, run_id = None, "", None
    elif prog.complete:
        ckpt_stage, counter, run_id = "develop", "", prog.run_id  # spec emitted -> develop
    elif prog.current == "brainstorm":
        ckpt_stage, counter, run_id = "brainstorm", "", prog.run_id
    else:
        ckpt_stage, counter, run_id = "spec", f"{prog.done}/{prog.total}", prog.run_id

    logged = _logged_user_stage(surface, run_id)
    if logged is None:
        stage = ckpt_stage                      # degrade-clean -> checkpoint default
    elif ckpt_stage is None:
        stage, counter = logged, ""             # no checkpoint, but the log recorded a stage
    else:
        # furthest-forward: the log only advances the badge PAST the checkpoint stage.
        ck_i = STAGE_BADGE_STAGES.index(ckpt_stage)
        lg_i = STAGE_BADGE_STAGES.index(logged)
        if lg_i > ck_i:
            stage, counter = logged, ""         # advanced into develop/review/ship
        else:
            stage = ckpt_stage

    # Stage 6c — at develop, surface the REAL develop task counter (done/total) mirroring
    # the spec `[n/m]` counter, DERIVED from the same build_run_lanes fan-out view (single
    # source). Only when a real decomposition/execmode batch is on record; no batch / a
    # sequential run / unreadable ledger -> no counter, exactly like review/ship (honesty).
    if stage == "develop":
        counter = _develop_counter(surface)
    return stage, counter


def build_stage_badge(surface: Any, *, session_name: Optional[str] = None,
                      session_id: Optional[str] = None, ascii_only: bool = False) -> str:
    """The one-line mode badge, e.g. `mokata ▸ [brainstorm · spec · ›develop‹ · review · ship]`.

    Highlights the active user stage among STAGE_BADGE_STAGES; appends a compact phase
    counter during the spec stage; takes an optional `session_name` (the Stage-55 hook —
    Claude Code passes it on the statusLine stdin, omitted gracefully when absent). Pure,
    read-only, deterministic; with no run (or a surface it can't read) it degrades to a
    minimal `mokata`, never an error.

    B-BADGE — when `session_id` (Claude Code's session id, off the statusLine payload) is given, the
    run is resolved SESSION-AWARELY (`run_resolver.resolve_badge_run`: bound run -> single live run ->
    none) instead of via the session-blind `find_active_run`, so a cleared session never wears a
    dead run's strip and a fresh run flips the badge. `session_id=None` (no such field in the
    payload — an older/non-Claude caller) keeps today's behaviour byte-for-byte."""
    try:
        if session_id is not None:
            try:
                from .run_resolver import resolve_badge_run
                run_id = resolve_badge_run(surface.root, session_id)
            except Exception:
                swallowed()
                run_id = None
            active, counter = _badge_state(surface, run_id=run_id, session_mode=True)
        else:
            active, counter = _badge_state(surface)
    except Exception:
        # §7g — THIS is where the two states used to merge. `mokata` was returned both here, where
        # the surface could not be READ, and below, where it was read fine and named no run. One
        # string, two meanings, and the safe-looking meaning ("all quiet") always won: a badge that
        # says nothing when it does not know is the same lie as a green test that ran nothing.
        swallowed()
        return BADGE_UNRESOLVED_ASCII if ascii_only else BADGE_UNRESOLVED
    if active is None:
        return BADGE_NO_RUN                  # a REAL answer: this session is bound to no run
    lo, hi = (">", "<") if ascii_only else ("›", "‹")
    arrow = ">" if ascii_only else "▸"
    name = f"{session_name} · " if session_name else ""

    # Stage 6d — opt-DOWN verbosity. `minimal` collapses to the active cell alone (no per-stage
    # glyphs, no spec/develop counter, no agents summary); `full` (the degrade-clean default)
    # renders today's complete badge below. Never raises — a bad config reads as full.
    try:
        verbosity = badge_verbosity(surface)
    except Exception:
        swallowed()
        verbosity = BADGE_FULL
    if verbosity == BADGE_MINIMAL:
        ell = "..." if ascii_only else "…"
        return f"mokata {arrow} {name}{ell}{lo}{active}{hi}{ell}"

    glyphs = _ASCII_GLYPHS if ascii_only else _GLYPHS
    active_idx = STAGE_BADGE_STAGES.index(active)
    # Every cell carries a done/current/pending glyph (reusing the on-demand block's
    # vocabulary) so a passed stage reads as ✓ done, not flat-and-indistinguishable from a
    # not-yet-reached one; the active cell keeps its ›bracket‹ emphasis ON TOP of its glyph.
    cells = []
    for i, s in enumerate(STAGE_BADGE_STAGES):
        if i < active_idx:
            cells.append(f"{glyphs[DONE]}{s}")
        elif i == active_idx:
            cells.append(f"{glyphs[CURRENT]}{lo}{s}{hi}")
        else:
            cells.append(f"{glyphs[PENDING]}{s}")
    strip = "[" + " · ".join(cells) + "]"
    badge = f"mokata {arrow} {name}{strip}"
    if counter:
        badge += f" · {counter}"
    agents = _badge_agents(surface)          # Stage 54d — compact fan-out summary, if any
    if agents:
        badge += f" · {agents}"
    return badge


def statusline_badge(surface: Any, *, session_name: Optional[str] = None,
                     session_id: Optional[str] = None, ascii_only: bool = False) -> str:
    """The full statusline segment: the run-mode badge + the pipeline-stage badge, e.g.
    `local · mokata ▸ [brainstorm · ›spec‹ · develop · review · ship]`.

    TM.S1 — the run mode (local|team) ALWAYS prefixes the badge so a session is never
    ambiguous about which mode it's in. The stage badge is left byte-for-byte as
    `build_stage_badge` produces it (it degrades to a plain `mokata` with no run); the mode
    is a SEPARATE segment, not folded into the stage strip. Pure, read-only, degrade-clean:
    a broken surface reads as `local`, never an error.

    B-BADGE — `session_id` (Claude Code's session id off the statusLine payload) is threaded to
    `build_stage_badge` so the stage strip is resolved for THIS session; absent it, unchanged.

    ⭐ LANE F — THE WAIT LEADS. `awaiting.statusline_segment` was composed into the shipped
    statusline (in `hook_statusline._mokata_segment`) and NOT into this function, which is the one named
    "the full statusline segment" and the one anything reusing mokata's statusline calls. Two
    things followed, and the second is the one that mattered:

      * the composition was pinned NOWHERE — every existing test drives `statusline_segment` in
        isolation, and each would have passed on a build where nothing composed it at all; and
      * it was APPENDED, so the single most urgent segment mokata renders sat at the far right of
        `local · mokata ▸ [✓brainstorm · ✓spec · ›develop‹ · review · ship] · 3/5 · ⇶2` — behind a
        strip that grows, after a user statusLine that `--wrap` prepends, on a line every terminal
        truncates from the RIGHT.

    A wait outranks both the mode and the stage: those describe where the work is, and this one
    says the work has STOPPED and is waiting on the reader. So it leads, and it is composed here,
    where the composition can be graded."""
    from .run_mode import mode_badge
    try:
        mode = mode_badge(surface, ascii_only=ascii_only)
    except Exception:
        swallowed()
        from .run_mode import LOCAL
        mode = LOCAL
    stage = build_stage_badge(surface, session_name=session_name, session_id=session_id,
                              ascii_only=ascii_only)
    line = f"{mode} · {stage}"
    wait = _wait_segment(surface)
    return f"{wait}  {line}" if wait else line


def _wait_segment(surface: Any) -> str:
    """`awaiting.statusline_segment` for this surface's root — "" for a healthy session, so the
    badge stays BYTE-IDENTICAL when nothing is pending.

    Read through the module rather than imported by name so the seam is patchable at one place, and
    guarded so that the wait signal can never be the thing that breaks the badge carrying it."""
    try:
        from . import awaiting
        return awaiting.statusline_segment(getattr(surface, "root", "."))
    except Exception:
        swallowed()
        return ""


def active_banner(label: str, running: bool = True,
                  sub_done: Optional[int] = None,
                  sub_total: Optional[int] = None,
                  state: Optional[str] = None) -> str:
    """§2b — the always-on banner for what mokata is doing RIGHT NOW. e.g.
    `mokata · brainstorm (running)` / `mokata · develop [2/3] (done)`. `state` overrides the
    running/done label (Stage 29 uses `engaged` when brainstorm auto-activates)."""
    state = state or ("running" if running else "done")
    if sub_total:
        return f"mokata · {label} [{sub_done or 0}/{sub_total}] ({state})"
    return f"mokata · {label} ({state})"


# =============================================================== SK.S1 — the active-skill line
# The ONE place the `⛭ mokata <skill> active — gate: …` activation line is constructed. Every
# shipped SKILL.md renders its line from `active_skill_line` (via agent_skills.render_skill_md),
# and the statusline / in-chat / `mokata progress` surfaces all render the SAME line from here —
# never a per-skill copy that could drift. The `gate:` copy is the skill's headline gate, read
# from the single Contract source (skill_contracts), so the announced gate is exactly the gate
# the Contract is grounded in. Extends the pre-SK.S1 active-banner coverage (brainstorm/exec/
# playbook) to all 15 curated skills.
SKILL_GLYPH = "⛭"


def active_skill_line(skill: str, *, state: str = "active") -> str:
    """`⛭ mokata <skill> active — gate: <its headline gate, one line>` — the single-sourced
    activation line. Raises on an unknown skill (there is no silent fallback: a skill must have a
    Contract). `state` lets a caller say `engaged` when a skill auto-activates."""
    from .skill_contracts import headline_gate_line
    gate = headline_gate_line(skill)
    verb = "active" if state == "active" else state
    return f"{SKILL_GLYPH} mokata {skill} {verb} — gate: {gate}"


def active_skill_surface(surface: Any, *, state: str = "active") -> str:
    """The active-skill line for `surface`'s current run, DERIVED from the same `_badge_state`
    the statusline reads (single source of "which skill is active"). Returns "" when no skill is
    active or the surface can't be read — degrade-clean, so no surface ever fabricates a line."""
    try:
        active, _counter = _badge_state(surface)
    except Exception:
        swallowed()
        return ""
    from .skill_contracts import CONTRACTS
    if active is None or active not in CONTRACTS:
        return ""
    return active_skill_line(active, state=state)


# =============================================================== Stage 40 — parallel-aware lanes
# A read-only, multi-lane view of what mokata is doing right now: one lane per concurrent
# subagent (parallel) or a single lane (sequential), DERIVED from the persisted run-state +
# the execmode records the orchestrator already writes to the audit ledger. Nothing new is
# persisted; nothing leaves the machine; absent run-state / ledger degrade to less detail.

L_RUNNING, L_DONE, L_BLOCKED, L_DEGRADED = "running", "done", "blocked", "degraded"
_LANE_GLYPHS = {L_RUNNING: "▶", L_DONE: "✓", L_BLOCKED: "✗", L_DEGRADED: "⚠"}
_LANE_ASCII = {L_RUNNING: "[>]", L_DONE: "[x]", L_BLOCKED: "[!]", L_DEGRADED: "[~]"}

# How many trailing ledger entries the lanes view reads (frugal/bounded — never the full log).
LANE_LEDGER_TAIL = 200

_PARALLEL_MODES = ("parallel", "fanout")


@dataclass
class Lane:
    name: str
    state: str                       # running | done | blocked | degraded
    note: str = ""
    at: str = ""                     # last ledger timestamp for this lane (the `lanes` tool's data)
    simulated: bool = False          # B3: nothing executed this lane's work — it is not real

    def to_dict(self) -> dict:
        return {"name": self.name, "state": self.state, "note": self.note, "at": self.at,
                "simulated": self.simulated}


@dataclass
class RunLanes:
    active: bool
    mode: str                        # sequential | parallel | fanout | none
    lanes: List[Lane] = field(default_factory=list)
    degraded: bool = False
    progress: Optional[RunProgress] = None
    message: str = ""
    tasks: int = 0                   # the batch's task total (exec_estimate.tasks); 0 = no batch
    simulated: bool = False          # B3: the batch carries simulated (not-executed) rows

    @property
    def header(self) -> str:
        p = self.progress
        if p is None or not p.active:
            return "mokata · no active run"
        cur = f" · {p.current}" if p.current else (" · complete" if p.complete else "")
        return f"mokata · run [{p.done}/{p.total} done]{cur}"

    def to_dict(self) -> dict:
        return {"active": self.active, "mode": self.mode, "degraded": self.degraded,
                "tasks": self.tasks, "simulated": self.simulated,
                "lanes": [ln.to_dict() for ln in self.lanes],
                "progress": self.progress.to_dict() if self.progress else None,
                "message": self.message}


def _ledger_tail(ledger: Any, n: int) -> List[dict]:
    """The last `n` ledger entries (bounded, frugal). Read-only; [] when absent/unreadable."""
    if ledger is None:
        return []
    try:
        return list(ledger.entries())[-n:]
    except Exception:
        swallowed()
        return []


def _subagent_state(entry: dict) -> str:
    if not entry.get("ok", True):
        return L_BLOCKED
    if entry.get("review_passed") is False:
        return L_BLOCKED
    return L_DONE


def build_run_lanes(store: Any, ledger: Any = None, run_id: Optional[str] = None,
                    phases=PIPELINE_PHASES, tail: int = LANE_LEDGER_TAIL,
                    root: Optional[str] = None) -> RunLanes:
    """Derive the lane view from run-state (phase header) + the most recent execmode batch in a
    BOUNDED tail of the ledger. Parallel → one lane per subagent; sequential (or a parallel run
    that degraded) → a single lane; no batch → a single lane from the current phase; no run →
    a friendly empty state. Never raises, never writes.

    RUN-ID-DRIFT — `root` is threaded straight into `build_progress` (which recovers it from the
    store when omitted), so the lanes render THE caller's run, never a scanned one."""
    progress = build_progress(store, run_id=run_id, phases=phases, root=root)
    if not progress.active:
        return RunLanes(active=False, mode="none", progress=progress,
                        message=progress.message)

    entries = _ledger_tail(ledger, tail)
    # the current batch begins at the last exec_estimate within the bounded tail.
    est_idx = None
    for i in range(len(entries) - 1, -1, -1):
        if entries[i].get("kind") == "exec_estimate":
            est_idx = i
            break

    if est_idx is None:
        # No execmode batch on record — fall back to a single lane from the current phase
        # (the back-compatible single-line feel).
        state = L_DONE if progress.complete else L_RUNNING
        name = progress.current or "run"
        return RunLanes(active=True, mode="none", progress=progress,
                        lanes=[Lane(name=name, state=state)])

    est = entries[est_idx]
    batch = entries[est_idx + 1:]
    mode = str(est.get("mode", "sequential"))
    tasks_n = int(est.get("tasks", 0) or 0)
    degraded = any(e.get("kind") == "exec_degrade" for e in batch)

    if mode in _PARALLEL_MODES and not degraded:
        lanes: List[Lane] = []
        for e in batch:
            if e.get("kind") != "subagent":
                continue
            st = _subagent_state(e)
            note = "review failed" if e.get("review_passed") is False else (
                "isolated" if e.get("isolated") else "")
            lanes.append(Lane(name=str(e.get("task", f"task{len(lanes)}")),
                              state=st, note=note, at=e.get("at", "")))
        # tasks estimated but not yet reported are still running (live mid-flight view).
        for i in range(max(tasks_n - len(lanes), 0)):
            lanes.append(Lane(name=f"task[{len(lanes)}]", state=L_RUNNING))
        return RunLanes(active=True, mode=mode, lanes=lanes, progress=progress,
                        tasks=tasks_n)

    # sequential, or a parallel run that degraded to sequential — a single lane.
    seqs = [e for e in batch if e.get("kind") == "sequential"]
    # B3: a row nothing executed says so (`simulated: true`). The lane repeats the label rather
    # than presenting placeholder work as a completed task.
    simulated = any(e.get("simulated") for e in seqs)
    if degraded:
        state = L_DEGRADED
    elif seqs and all(e.get("ok", True) for e in seqs) and (
            not tasks_n or len(seqs) >= tasks_n):
        state = L_DONE
    else:
        state = L_RUNNING
    note = ("degraded to sequential" if degraded else f"{len(seqs)} task(s)")
    if simulated:
        note += " · simulated (no runner executed them)"
    at = seqs[-1].get("at", "") if seqs else est.get("at", "")
    return RunLanes(active=True, mode="sequential", degraded=degraded, progress=progress,
                    lanes=[Lane(name="sequential", state=state, note=note, at=at,
                                simulated=simulated)],
                    tasks=tasks_n, simulated=simulated)


def render_lanes(rl: RunLanes, ascii_only: bool = False) -> str:
    """The multi-lane terminal block. No run → the friendly message (degrade-clean). A single
    lane reads like the old single-line banner; N lanes show N concurrent lanes."""
    if not rl.active:
        return rl.message or localize_commands(NO_RUN_MESSAGE)
    glyphs = _LANE_ASCII if ascii_only else _LANE_GLYPHS
    lines = [rl.header]
    if rl.mode in _PARALLEL_MODES:
        lines.append(f"  lanes ({len(rl.lanes)} concurrent):")
    for ln in rl.lanes:
        suffix = f"  ({ln.note})" if ln.note else ""
        lines.append(f"  {glyphs.get(ln.state, '?')} {ln.name:<20}{ln.state}{suffix}")
    return "\n".join(lines)


# =============================================================== Stage 54d — badge agents summary
# A COMPACT one-line agents summary for the 54b badge during a fan-out — e.g. "2 running ·
# 1 blocked". DERIVED from the SAME build_run_lanes view (no re-derivation); shown only for a
# parallel/fanout batch, omitted for sequential / no parallel run (degrade-clean).

def agents_summary(rl: RunLanes) -> str:
    """`<n> running · <n> done · <n> blocked` (only the non-zero states, in that order) for a
    PARALLEL/fanout batch; `""` for a sequential run, a degraded-to-sequential run, or no run."""
    if rl is None or not rl.active or rl.mode not in _PARALLEL_MODES:
        return ""
    counts: dict = {}
    for ln in rl.lanes:
        counts[ln.state] = counts.get(ln.state, 0) + 1
    parts = [f"{counts[s]} {s}"
             for s in (L_RUNNING, L_DONE, L_BLOCKED, L_DEGRADED) if counts.get(s)]
    return " · ".join(parts)


def _badge_agents(surface: Any) -> str:
    """The agents summary for `surface`'s active run (read-only, bounded ledger tail). `""` on
    any problem / no parallel batch — the badge degrades clean."""
    try:
        from .govern import AuditLedger
        ledger = AuditLedger.from_mokata_dir(surface.mokata_dir)
        return agents_summary(build_run_lanes(surface.state, ledger=ledger))
    except Exception:
        swallowed()
        return ""


# =============================================================== Stage 6c — develop task counter
# When the badge is at `develop` AND a real decomposition/execmode batch exists, the badge shows
# a REAL `<done>/<total>` task counter — the develop analogue of the spec `[n/m]` phase counter.
# It is DERIVED from the SAME build_run_lanes fan-out view the agents summary uses (one source,
# no independent task tracking, no second ledger read of its own): total = the batch's task count
# (exec_estimate.tasks, carried on RunLanes.tasks); done = the `done` lanes. Zero fabrication —
# no real per-task batch on record → NO counter (exactly as review/ship show none today), never
# a fabricated `0/0`. Changing the ledger's per-task state changes ONLY this number.

def develop_counter(rl: "RunLanes") -> str:
    """`<done>/<total>` from a RunLanes fan-out view, or "" when no real per-task batch exists.
    total = the batch's task count (`rl.tasks`, from exec_estimate.tasks); done = the `done`
    lanes. Only a parallel/fanout batch carries genuine per-task lanes, so a sequential run, a
    degraded-to-sequential run, a no-batch run, or a run with no task total yields "" — never an
    invented count where no real per-item state exists (the honesty rule). B3 extends the same
    rule per LANE: a lane whose work nothing executed (`simulated`) is never counted as done."""
    if rl is None or not rl.active or rl.mode not in _PARALLEL_MODES:
        return ""
    total = rl.tasks
    if total <= 0:
        return ""
    done = sum(1 for ln in rl.lanes if ln.state == L_DONE and not ln.simulated)
    return f"{done}/{total}"


def _develop_counter(surface: Any) -> str:
    """The develop task counter for `surface`'s active run — the single-source read the badge
    uses at the develop stage. Reuses build_run_lanes (never re-derives task state); `""` on any
    read problem / no real batch, so the badge degrades clean and never fabricates a count."""
    try:
        from .govern import AuditLedger
        ledger = AuditLedger.from_mokata_dir(surface.mokata_dir)
        return develop_counter(build_run_lanes(surface.state, ledger=ledger))
    except Exception:
        swallowed()
        return ""


# ======================================================================== idle retire (X1)


#: The proposal key every idle-retire is filed under (`approval.propose` needs a run id; a batch
#: has none of its own).
RETIRE_RUN_ID = "retire-runs"
RETIRE_TOOL = "progress_retire"
RETIRE_LANDING = "retired"


@dataclass(frozen=True)
class IdleRun:
    run_id: str
    title: str
    idle_days: float
    debris: bool


def idle_runs(root: str, days: float, now: Optional[float] = None) -> List[IdleRun]:
    """Runs that are unshipped, not live, unclaimed, unbound and idle more than `days`. One listing
    of the state dir plus one stat per run file. Debris = a self-test run: approver `playbook` and
    no spec, checkpoint or RED."""
    import time as _time
    from .run_intent import run_claimants
    from .run_resolver import BINDING_PREFIX, RUN_STATE_PREFIXES, live_runs
    from .state import StateStore
    from .tdd_state import state_dir
    now = _time.time() if now is None else now
    d = state_dir(root)
    store = StateStore(d)
    latest: Dict[str, float] = {}
    kinds: Dict[str, set] = {}
    bound: set = set()
    try:
        with os.scandir(d) as entries:
            for e in entries:
                n = e.name
                if not n.endswith(".json"):
                    continue
                if n.startswith(BINDING_PREFIX):
                    data = store.read(n[:-len(".json")])
                    if isinstance(data, dict) and data.get("run_id"):
                        bound.add(str(data["run_id"]))
                    continue
                for p in RUN_STATE_PREFIXES:
                    if n.startswith(p):
                        rid = n[len(p):-len(".json")]
                        latest[rid] = max(latest.get(rid, 0.0), e.stat().st_mtime)
                        kinds.setdefault(rid, set()).add(p)
                        break
    except OSError:
        return []
    shipped = _shipped_run_ids(store)
    cands = {r for r, t in latest.items()
             if r and r not in shipped and r not in bound and (now - t) > days * 86400}
    live = set(live_runs(root, cands))
    out = []
    for r in sorted(cands - live):
        if run_claimants(root, r):
            continue
        out.append(IdleRun(r, _run_title(store, r), (now - latest[r]) / 86400.0,
                           _is_debris(store, r, kinds.get(r, set()))))
    return out


def _run_title(store: Any, run_id: str) -> str:
    for key in ("emitted_spec__" + run_id, "approved_approach__" + run_id):
        try:
            data = store.read(key)
        except (OSError, ValueError, MokataError):
            return "(unreadable)"
        if isinstance(data, dict):
            t = data.get("title") or data.get("topic")
            if t:
                return str(t)[:80]
    return "(untitled)"


def _is_debris(store: Any, run_id: str, kinds: set) -> bool:
    if kinds - {"approved_approach__", "tdd_phase__"}:
        return False                       # a spec or a checkpoint: a real run
    try:
        appr = store.read("approved_approach__" + run_id)
        phase = store.read("tdd_phase__" + run_id)
    except (OSError, ValueError, MokataError):
        return False                       # unreadable is not debris: it is listed by id
    if not isinstance(appr, dict) or appr.get("approver") != "playbook":
        return False
    return _only_playbook_reds(phase)


def _only_playbook_reds(phase: Any) -> bool:
    """The playbook records its OWN two STORY tests RED (`playbook.STORY`); any other RED, or any
    GREEN, is real work (the note said "no RED"; the code shows every self-test run has these two)."""
    if phase is None:
        return True
    if not isinstance(phase, dict):
        return False
    from .playbook import STORY
    own = {t["name"] for t in STORY["tests"]}
    red = phase.get("red") or []
    return not phase.get("green") and isinstance(red, list) and set(red) <= own


def retire_args(days: float, runs: List[IdleRun]) -> Dict[str, Any]:
    return {"idle_days": days, "runs": sorted(r.run_id for r in runs)}


def retire_preview(days: float, runs: List[IdleRun]) -> str:
    real = [r for r in runs if not r.debris]
    debris = len(runs) - len(real)
    lines = [f"RETIRE {len(runs)} idle run(s) (idle > {days:g} day(s); unshipped, not live, "
             f"unclaimed, unbound). Files stay; each stays resumable by `--run <id>`.",
             f"  self-test debris (playbook, no spec/checkpoint/RED): {debris}"]
    for r in real:
        lines.append(f"  {r.run_id}  {r.title}  (idle {r.idle_days:.0f}d)")
    return "\n".join(lines)


def retire(root: str, runs: List[str], *, ledger: Any = None) -> int:
    """Write `run_finished__<run>` for each (landing `retired`). Moves and deletes nothing."""
    from .progress_events import _now_iso
    from .progress_finish import write_finish_index
    from .state import StateStore
    from .tdd_state import state_dir
    store = StateStore(state_dir(root))
    at = _now_iso()
    for r in runs:
        write_finish_index(store, r, RETIRE_LANDING, at)
    if ledger is not None:
        ledger.record("runs_retired", count=len(runs))
    return len(runs)
