"""The user-prompt-submit hook — the per-turn injection (context, develop evidence, IDE context) under one turn budget.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.

Split out of `hook_cli.py` (0.0.32 SPLIT).
"""

from __future__ import annotations
from .swallow import swallowed

import json
import os
import re
from . import hook_io, hook_session

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any, List, Optional

USER_PROMPT_SUBMIT_EVENT = "UserPromptSubmit"

# How long the UserPromptSubmit hook may spend on its OWN WORK — the H-1a recall pack — before it
# gives up and injects nothing (OSS issue #43: "UserPromptSubmit hook timed out after 30s").
#
# WHY IT EXISTS. `_STDIN_READ_TIMEOUT_SECS` above bounds READING the payload; nothing bounded what
# the hook then did with it. The hook is documented FAIL-OPEN, but that is fail-open on EXIT CODE,
# not on TIME: it never blocks a tool call, and it still stalls the human for however long its
# slowest phase takes. Claude Code kills a hook at 30 s, discards its output, and shows the user a
# warning on an ordinary turn — so an unbounded body converts a slow disk, a cold cache or a
# filtered network into a scary message about a hook the user never asked about.
#
# WHY 5 s. Measured, not guessed. End-to-end in a cold subprocess the whole hook is ~90-100 ms, of
# which ~85 ms is interpreter start plus imports; the recall itself ran 0.5-1.1 ms at 0 / 50 / 500
# memory items and `always_on_lines` peaked at 3.3 ms. 5 s is ~1000x the measured body cost and
# ~50x the entire process, so it cannot trip a healthy turn on a far slower machine — and it is a
# sixth of the harness's kill, so mokata's own degrade always fires FIRST and the user gets a
# normal turn instead of a stall plus a warning. It is a runaway catch, not a performance target.
#
# WHAT IT CATCHES. `build_injection` opens the store on every prompt, and `MemoryStore.from_surface`
# resolves the embedder; with `memory.embedder: auto|model2vec` that reaches `_load_model2vec`,
# whose only bound is `MODEL_FETCH_TIMEOUT_S = 30.0` for the model fetch. A sub-budget equal to the
# harness's WHOLE budget can never fire in time to help — this one can.
#
# THE DEGRADE IS SILENCE, never a partial pack: half a recall pack is context the model will trust,
# cut wherever the clock stopped. A turn with no pack is a correct turn.
_HOOK_WORK_BUDGET_SECS = 5.0
#: 0.0.26 O12 — what the turn is told when that budget fires (never a silent cut).
RECALL_TIMEOUT_LINE = ("mokata memory: recall skipped this turn — it did not finish within "
                       "{secs:g} s (no partial pack is sent; `mokata doctor` checks the memory "
                       "store and the code graph)")


# ======================================================================================
# user-prompt-submit (UserPromptSubmit, async CONTEXT-INJECTION hook — H-1a)
# ======================================================================================
# H-1a: memory stops being a once-per-session briefing and becomes per-turn inbuilt RAG. This
# hook fires on every prompt the human submits, and returns a small `additionalContext` pack of
# the rules + the recalled items relevant to THIS turn.
#
# Its class is the SessionStart class, not the PreToolUse one, and every line of it follows from
# that. It is ASYNC/OBSERVABILITY: it only ADDS context, so it must ALWAYS exit 0.
#
#   * FAIL-OPEN, absolutely. Exit 2 on a UserPromptSubmit hook does not block a tool call — it
#     EATS THE HUMAN'S TURN. There is no failure here worth that, so every arm (stdin parse,
#     Surface load, store construction, recall, budget cap) returns 0 with an empty stdout and an
#     unchanged prompt. `BLOCK_EXIT` is unreachable from this subcommand by construction and is
#     pinned as such.
#   * NON-COUNTING + SCOPED reads only (H-1a C1). It calls `jit_recall` + `always_on_lines`,
#     never `recall_relevant` — which STAMPS the hits it returns (`record_usage`) and would make
#     a per-turn injection a durable write on every turn. `recall_relevant(stamp=False)` is the
#     deliberate future route to the wider tiered retrieval (semantic + graph + edge expansion);
#     v1 is the lexical floor alone, so the injection stays zero-dependency and deterministic.
#   * ANCHOR-FREE (items only). Wiring code anchors into the injection is H-6's job; inheriting
#     that coupling here would create it by accident rather than by decision.


_IDE_PROMPT = re.compile(r"^\s*/(?:mokata:)?review-window(?=\s|$)")


def _ide_for_prompt(root: str, prompt: str, session_id: Optional[str]) -> Optional[str]:
    """E2 — the context line for a `/mokata:review-window` prompt (after opening / re-focusing), else None.
    A failure is SAID (the command template falls back to `mokata ide --no-browser`)."""
    if not _IDE_PROMPT.match(prompt or ""):
        return None
    try:
        from .ide.launch import open_or_focus
        return open_or_focus(root, session_id).line()
    except ImportError:
        plugin_root = os.environ.get("CLAUDE_PLUGIN_ROOT")
        if plugin_root:
            # 0.0.26 L8 — the plugin route: this hook ran on a Python without the IDE's web stack
            # (the pinned runtime was not recorded yet). The plugin's own launcher has it.
            launcher = os.path.join(plugin_root, "src", "mokata", "hooks", "mokata-launch")
            return ("mokata ide could not start from this hook's Python — run "
                    f"`sh \"{launcher}\" ide --no-browser` (the plugin's pinned mokata[full]) and "
                    "give the user the link it prints")
        from .ide.serving import INSTALL_LINE
        return "mokata ide could not start — " + INSTALL_LINE
    except Exception as exc:  # noqa: BLE001 — a window that will not open is said, never raised
        swallowed()
        return f"mokata ide could not start ({type(exc).__name__}: {str(exc)[:160]})"


def user_prompt_submit_main(argv: Optional[List[str]] = None) -> int:
    """Inject the per-turn recall pack (H-1a). ALWAYS exits 0; prints nothing when there is
    nothing to say (an uninitialized repo, an empty prompt, no relevant memory).

    NOTHING is the normal quiet outcome: an empty prompt, a repo mokata isn't set up in, or a
    turn with no relevant memory all emit NO `hookSpecificOutput` at all — not an empty
    `additionalContext`, which is still a channel and still says "mokata spoke and had nothing"."""
    args = hook_io._parse_flags(argv, "mokata per-turn recall injection hook", [
        ("--prompt", dict(default=None,
                          help="the submitted prompt (bypasses stdin; for testing)")),
        ("--cwd", dict(default=None, help="repo dir (bypasses stdin; for testing)")),
    ])

    try:
        prompt, cwd, session_id = _prompt_envelope(args)
        if not prompt:
            return 0                       # nothing to key a recall on — say nothing

        # Imported lazily (secret-guard's precedent) so a half-installed environment degrades to
        # a clean no-op. `config` alone here — deliberately NOT the memory stack, which is the
        # expensive import and must not be paid by the overwhelmingly common case of a repo
        # mokata is not set up in. `build_injection` is what pulls it, and only past the
        # `is_initialized` gate below.
        from .config import Surface, find_project_root

        root = find_project_root(cwd)
        if not Surface.is_initialized(root):
            return 0                       # not a mokata project — zero cost, total silence
        # RUN-REG (0.0.22 C1) — a typed `/mokata:brainstorm` is this session asking for a pipeline.
        # Recorded BEFORE the recall work and outside its budget: it is one small write, and the
        # gate's verdict for this session depends on it.
        _record_prompt_intent(root, prompt, session_id)
        if isinstance(prompt, str) and prompt.lstrip().startswith("/mokata:"):
            from .route_ledger import record_typed   # RT-10: imported only on a typed unit
            record_typed(root, prompt)
        # P33 SESSION-INDEX — the first prompt labels the session's row; later ones only move its
        # heartbeat (an mtime — no bytes change, so an injection turn stays byte-identical).
        # 0.0.29 F — ONE process-table snapshot for this prompt (as SessionStart takes), shared by
        # the index row and the ancestry map: read in-process on every OS, never a spawned `ps`.
        from .session_ancestry import system_lookup
        procs = system_lookup()
        _index_prompt(root, prompt=prompt, session_id=session_id, lookup=procs)
        # SESSION-BIND-BY-ANCESTOR (0.0.23 F1) — refresh this process's session for the MCP side
        # on every prompt (newest write wins), so a `/resume` switch is followed by the next turn.
        hook_session._record_session_ancestry(root, session_id, lookup=procs)
        # E2 (0.0.22) — `/mokata:review-window`: THIS hook is the one place that knows which session asked, so
        # it opens the review window, or re-focuses the open one on this session, and says where.
        ide_line = _ide_for_prompt(root, prompt, session_id)
        if ide_line:
            hook_io._emit(ide_line, event=USER_PROMPT_SUBMIT_EVENT)
            return 0
        surface = Surface.load(root)
        # HP.S5 (0.0.23 E1) — the cache-prefix fingerprint, compared with this session's last
        # record. A change is ONE line, costed against the turn budget; unchanged is silent and
        # writes nothing. Before the bounded work: it is a hash of three short strings.
        notice = _prefix_notice(surface, root, session_id)
        from .route_hint import ROUTE_HINT_BUDGET_SECS as _RH, hint_for  # RT-7, own budget
        hint = hook_io._bounded(lambda: hint_for(root, prompt, session_id, surface=surface)[0], _RH)
        notice = "\n".join(x for x in (notice, hint) if x)

        # THE WALL-CLOCK BUDGET (OSS issue #43). Everything expensive lives past this point —
        # opening the store, resolving the embedder, the ranked recall — and until now none of it
        # was bounded by anything. It runs on a bounded worker; if the worker outlives the budget
        # the hook injects NOTHING and returns, rather than handing back a pack the harness has
        # already given up waiting for.
        #
        # The emit and the ledger write stay HERE, on the main thread, past the join. That is the
        # load-bearing half: a worker that finishes late must not be able to emit into a turn that
        # has moved on, and must not be able to mark items "already injected" that the model never
        # saw (see `record_injected` below — the S4 ledger suppresses an item for the rest of the
        # session, so recording a dropped pack loses that memory in the name of not repeating it).
        from .injection_ledger import record_injected
        # ID.S3 (doc 109 §4.2 item 1) — context the HUMAN sent from the IDE rides THIS channel and
        # THIS budget (doc 85 §6: no second injection channel). It is costed first, after the
        # notice: the human's explicit action outranks recall. Drained only after the emit.
        ide_block, ide_ids = _ide_context_for(surface, root, session_id, notice)
        head = "\n".join(x for x in (notice, ide_block) if x)
        budget = _turn_budget_after(surface, head)
        # O12 (0.0.26) — the graph tier reads verdicts precomputed OFF the prompt path; the tokens it
        # had no verdict for are queued for the detached warmer once the work is done (below).
        from .memory.graph_anchors import CachedGraphScorer
        graph = CachedGraphScorer(root, prompt)
        over = object()
        pack = hook_io._bounded(lambda: _build_injection_for(surface, prompt, root, session_id, budget,
                                                     graph),
                        _HOOK_WORK_BUDGET_SECS, over_budget=over)
        timed_out = pack is over
        if timed_out:
            pack = None
        if pack is not None:
            graph.request_warm()
        elif timed_out:
            # 0.0.26 O12 (coordinator ruling: never a silent cut) — the runaway catch fired. No
            # partial pack (a cut pack is context the model would trust), but the turn is TOLD that
            # its memory was skipped and why; nothing is recorded as injected.
            said = RECALL_TIMEOUT_LINE.format(secs=_HOOK_WORK_BUDGET_SECS)
            head = "\n".join(x for x in (head, said) if x)
        if pack is None or not pack.text:
            # unreadable / nothing relevant — emit NO channel at all, unless the prefix moved, the
            # human sent IDE context, or the budget fired, which are said on their own.
            if head:
                hook_io._emit(head, event=USER_PROMPT_SUBMIT_EVENT)
                _ide_context_delivered(root, ide_ids, session_id)
            return 0
        hook_io._emit((head + "\n" + pack.text) if head else pack.text,
              event=USER_PROMPT_SUBMIT_EVENT)
        _ide_context_delivered(root, ide_ids, session_id)
        # AFTER the emit, and only the ids that actually SURVIVED the budget (`pack.item_ids` is
        # what was rendered, not what was retrieved). Recording a dropped item would suppress it
        # for the rest of the session without the model ever having seen it — losing memory in
        # the name of not repeating it.
        record_injected(root, pack.item_ids, session_id=session_id)
        return 0
    except Exception:  # noqa: BLE001
        # THE FAIL-OPEN FLOOR, and it is deliberately broad. On this event an exit 2 eats the
        # human's turn and even a traceback on stderr is noise in their transcript, so the floor
        # swallows and returns 0. Unlike gate-guard's floor there is no `note_degraded` here: a
        # gate failing open enforces nothing and MUST say so (P16), whereas an injection failing
        # open costs the turn some context it never promised — announcing it every turn would be
        # the louder harm.
        swallowed()
        return 0


def _prefix_notice(surface, root: str, session_id: Optional[str]) -> str:
    """HP.S5 — the one-line "cache prefix changed" notice, or "" (unchanged, first sighting, or
    any failure: observability that cannot observe says nothing)."""
    try:
        from .govern.cache import observe_prefix
        obs = observe_prefix(surface, root, session_id, event="turn")
        return obs.notice() if obs is not None else ""
    except Exception:  # noqa: BLE001 — the async lane never fails a turn over a notice
        swallowed()
        return ""


def _ide_context_for(surface, root: str, session_id: Optional[str], notice: str):
    """ID.S3 — the bounded IDE-context block for this session's turn and the ids it carries, or
    ("", []). Its budget is the SAME per-turn ceiling as the recall pack, less the notice."""
    try:
        from .bootstrap import estimate_tokens
        from .context_budget import context_budget
        from .ide.context import pending_block
        turn = context_budget(getattr(surface, "manifest", None)).turn_tokens
        block, ids = pending_block(root, session_id, max(turn - estimate_tokens(notice), 0))
    except (ImportError, OSError, ValueError):
        block, ids = "", []                 # never fail a turn over IDE context; it stays queued
    # 0.0.27 P46 — an "Explain changes" request from the IDE rides the SAME channel, from its OWN
    # one-slot record (never the 8-item queue), drained only after the emit like the rest.
    try:
        from .ide.context import explain_block
        line, rid = explain_block(root, session_id)
    except (ImportError, OSError, ValueError):
        line, rid = "", None
    if line:
        block = "\n".join(x for x in (line, block) if x)
        ids = list(ids) + [f"explain:{rid}"]
    return block, ids


def _ide_context_delivered(root: str, ids, session_id: Optional[str] = None) -> None:
    if not ids:
        return
    plain = [i for i in ids if not str(i).startswith("explain:")]
    asked = [str(i)[len("explain:"):] for i in ids if str(i).startswith("explain:")]
    try:
        from .ide.context import delivered
        delivered(root, plain)
    except (ImportError, OSError, ValueError):
        pass                                # undrained: re-sent next turn rather than lost
    for rid in asked:
        try:
            import time as _time
            from .explain.store import update_request
            from .ide.context import explain_clear
            if session_id:
                explain_clear(root, session_id, rid)
            update_request(root, rid, delivered_at=_time.time())
        except (ImportError, OSError, ValueError):
            pass                            # undrained: re-sent next turn rather than lost


def _turn_budget_after(surface, notice: str) -> Optional[int]:
    """The pack's budget with the notice's own cost taken out — ONE budget, never a notice
    appended past it. None (the pack's own default) when there is no notice."""
    if not notice:
        return None
    from .bootstrap import estimate_tokens
    from .context_budget import context_budget
    return max(context_budget(getattr(surface, "manifest", None)).turn_tokens
               - estimate_tokens(notice) - 1, 0)


def _build_injection_for(surface, prompt: str, root: str, session_id: str,
                         budget: Optional[int] = None, graph_scorer: Any = None):
    """The hook's WORK, in one callable so it can be bounded as a unit.

    Extracted for `_bounded` rather than inlined: the budget is on the hook's work, not on one
    call inside it, and the two expensive phases (`already_injected`'s read and `build_injection`'s
    store-open + recall) belong on the same side of the clock. Imported lazily here for the same
    reason the caller imports `config` lazily — a repo mokata is not set up in must never pay for
    the memory stack.

    READ-ONLY by construction (`build_injection` runs the ranked recall with `stamp=False`), which
    is what makes it safe to abandon on a timeout."""
    from .bootstrap import build_injection
    from .injection_ledger import already_injected
    # S4 — what this session has already been handed. Excluded from the ranking, so the budget
    # goes to what is NEW rather than re-handing the model turn 3's answer on turn 20.
    # LIVE-EVIDENCE + DEV-CC (0.0.23 D1) — the develop-time passive findings for the run THIS
    # session is bound to. Bounded on its own clock INSIDE this worker's, so a slow graph costs the
    # turn its evidence lines and never its memory pack.
    evidence = hook_io._bounded(lambda: _develop_evidence(surface, root, session_id),
                        _EVIDENCE_BUDGET_SECS)
    if evidence is None:
        # O12 (0.0.26) — `_develop_evidence` never raises (it answers [] on any failure), so None is
        # its clock running out: said in the pack, never a silent gap (it rides the same budget).
        evidence = [EVIDENCE_SKIPPED_LINE]
    return build_injection(surface, prompt, budget=budget,
                           exclude_ids=already_injected(root, session_id=session_id),
                           evidence_lines=evidence, graph_scorer=graph_scorer)


#: D1 — the develop-time evidence's own share of the hook's wall clock (≤3 live graph queries).
_EVIDENCE_BUDGET_SECS = 2.0
#: O12 — what the pack says when that share ran out (the live graph did not answer in time).
EVIDENCE_SKIPPED_LINE = ("- develop evidence skipped this turn: the code graph did not answer within "
                         f"{_EVIDENCE_BUDGET_SECS:g} s (`mokata doctor` checks it)")


def _develop_evidence(surface, root: str, session_id: str) -> List[str]:
    """D1 — `engine/live_evidence.develop_turn_lines` for the run this session is BOUND to (C1's
    claim — never the repo's "active" run). An unbound session, a run outside develop, or any
    failure is `[]`: the per-turn lane only ever adds context."""
    try:
        if not session_id:
            return []
        from .run_intent import CLAIM_BOUND, session_claim
        claim, rid = session_claim(root, session_id)
        if claim != CLAIM_BOUND or not rid:
            return []
        from .domains import domain_turn_lines
        from .engine.live_evidence import develop_turn_lines
        from .engine.spec_anchor import develop_anchor_lines
        from .knowledge import KnowledgeLayer
        # 0.0.25 Lane D — the domain skills the approved spec routes, LOADED in develop AND review
        # (not left to description matching). They lead: a routing instruction the model needs
        # before it reads anything else, and they cost one line per engaged skill.
        routed = domain_turn_lines(root, rid)
        # D4 (SPEC-ANCHOR S2) — the per-AC placement lines and the stale-anchor findings ride the
        # SAME lines, through the `extra` hook: one channel, one budget.
        return routed + develop_turn_lines(
            root, rid, layer_factory=lambda: KnowledgeLayer.from_surface(surface),
            extra=lambda h, s, lay: develop_anchor_lines(h, s, lay, root=root))
    except Exception:  # noqa: BLE001
        swallowed()
        return []


def _index_prompt(root: str, session_id: Optional[str], prompt: str, lookup: Any = None) -> None:
    """`lookup`: the hook's one process-table snapshot (a row opened at a prompt names its Claude)."""
    try:
        from .session_index import on_prompt
        on_prompt(root, session_id, prompt, lookup=lookup)
    except Exception:  # noqa: BLE001 — an unlabelled row is still a row; the turn is never eaten
        swallowed()
        pass


def _record_prompt_intent(root: str, prompt: str, session_id: str) -> None:
    try:
        from .run_intent import pipeline_in_prompt, record_intent
        pipeline = pipeline_in_prompt(prompt)
        if pipeline and session_id:
            record_intent(root, session_id, "prompt:" + pipeline)
    except Exception:  # noqa: BLE001 — an unrecorded intent is the gate as it was (fail open)
        swallowed()
        pass


def _prompt_envelope(args) -> "tuple":
    """(prompt, cwd, session_id) from the UserPromptSubmit envelope on stdin, or from the
    `--prompt`/`--cwd` argv escape. Never raises; every unreadable field degrades to empty."""
    if args.prompt is not None:
        return args.prompt, args.cwd or os.getcwd(), ""
    raw = hook_io._read_stdin_bounded(hook_io._STDIN_READ_TIMEOUT_SECS)
    payload = {}
    if raw and raw.strip():
        try:
            loaded = json.loads(raw)
            payload = loaded if isinstance(loaded, dict) else {}
        except (ValueError, TypeError):
            payload = {}
    prompt = payload.get("prompt")
    sid = payload.get("session_id")
    return (prompt if isinstance(prompt, str) else "",
            args.cwd or payload.get("cwd") or os.getcwd(),
            sid if isinstance(sid, str) else "")
