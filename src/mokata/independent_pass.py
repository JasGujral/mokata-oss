"""0.0.31 S3 — the independent whole-code review pass: its brief, its admission, its record.

`review` runs a third pass when `settings.review.whole_code` is on (default on, D20): a fresh,
READ-ONLY subagent reads mokata's pack for the run (the explainer bundle of target `run <run>`) and
saves a `review` page through `explain_save`, every kept finding / edge case / risk graded High,
Med or Low. The run's review verdict cannot pass while a review page saved since its last verdict
holds a kept High or Med (`page_floor`, read by `progress_events.record_review_verdict`).

INDEPENDENCE IS A RECORDED FACT, NEVER A CLAIM. Three states, said on `ship`, never blocking it (D4):

    different     a spawn the gate ADMITTED and bound at its stop ran on a model family that no
                  builder of the run used, every model's family known
    same          the same, the families intersect (with default routing this is the honest
                  common case, D24 — and `ship` says why)
    not observed  anything else, with the reason

THE GATE (PreToolUse, the `model-tier` lane): a spawn is this role when its description carries
`[mokata:independent-reviewer]` OR its prompt opens with the brief's marker line, whatever other tag
it wears. It is BLOCKED, with the fix, unless the tier is named and >= sonnet, its `subagent_type` is
a read-only type (`settings.subagents.read_only_types`, so the existing read-only contract polices its
writes), and its prompt is byte-equal to `independent_brief(run, pack)` for the session's bound run
and the NEWEST pack cached for that run. Family choice degrades, never breaks: when some tier >= the
floor has a family no builder used, the spawn must name one of them; when none does, it is admitted
and will be recorded `same`.

BINDING (SubagentStop): the stopping subagent's own transcript's first user prompt is hashed; an
admitted, unbound row of the run with that `brief_sha` (and the family of the model that answered)
is bound to the subagent's id, once. Only then is `independent_pass__<run>` written. The handback
text is never read for this; `review_record` has no argument that writes it.

STATED, NOT ENFORCED: the page save carries no agent id (S3-PAGE-AUTHOR-UNBOUND, 0.0.32); the model
string in a transcript is the harness's record; an untagged spawn without the brief is unseen by the
gate and recorded `not observed`; two versions of one family count as `same`.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .model_tiers import INDEPENDENT_REVIEWER, TIERS, rank, tier_problem
from .errors import MokataError

ROLE = INDEPENDENT_REVIEWER
RECORD_PREFIX = "independent_pass__"
DIFFERENT, SAME, NOT_OBSERVED = "different", "same", "not observed"
UNKNOWN = "unknown"
GRADES = ("High", "Med", "Low")
BLOCKING_GRADES = ("High", "Med")
WHOLE_CODE_ON, WHOLE_CODE_OFF = "on", "off"
#: The brief's first line — exact, so free text that merely mentions it is not the marker.
MARKER_RE = re.compile(r"\Amokata:independent-pass run=([A-Za-z0-9_.:-]{1,120}) "
                       r"pack=([0-9a-f]{64})\n")
_SYNTHETIC = "<synthetic>"
#: The pass references S0S1 writes (their catalog id IS the repo-relative path); S3 owns when each
#: loads, computed from the pack — never from words.
REFERENCES = {
    "silent-failures": "skills/review/references/silent-failures.md",
    "test-quality": "skills/review/references/test-quality.md",
    "converge": "skills/review/references/converge.md",
}
_ERROR_LINE = re.compile(r"^\s*(?:try\s*:|except\b|raise\b)")
_TEST_PATH = re.compile(r"(?:^|/)(?:tests?/|test_[^/]*\.py$|[^/]*_test\.py$|[^/]*\.(?:test|spec)\.)")


# ------------------------------------------------------------------------------------- family

def family(model: Any) -> str:
    """The ONE tier alias that is a `-`/`.`-delimited token of `model` (lowercased), else
    `unknown` — none, or two (`claude-opus-sonnet` is not guessed). An alias is its own family."""
    if not isinstance(model, str) or not model.strip():
        return UNKNOWN
    tokens = set(re.split(r"[-.]", model.strip().lower()))
    hits = [t for t in TIERS if t in tokens]
    return hits[0] if len(hits) == 1 else UNKNOWN


def admissible(builders: Iterable[str]) -> List[str]:
    """Tiers at or above the role's floor whose family no builder used, weakest first."""
    from .model_tiers import FLOORS
    used = set(builders)
    floor = rank(FLOORS[ROLE])
    return [t for t in TIERS if rank(t) >= floor and t not in used]


# -------------------------------------------------------------------------------------- brief

def independent_brief(run: str, pack: str) -> str:
    """mokata's fixed brief for the pass. The subagent gets exactly this and nothing else."""
    return (
        f"mokata:independent-pass run={run} pack={pack}\n"
        f"[mokata:{ROLE}] You are the independent whole-code reviewer for mokata run {run}. You "
        "have no notes from whoever built it, and you write no file.\n"
        f"1. Read the pack: call `explain_bundle` with target `run {run}`, then fetch every page "
        f"(its content_hash must be {pack}). Call `review_status` and read each pass text its "
        "`whole_code.references` marks `load: true`.\n"
        "2. Look beyond the diff: inconsistencies elsewhere in the code (a `refs` fact naming a "
        "removed or changed name still used, a `sib` fact naming a peer still on the old way, a "
        "`pattern` the change departs from), edge cases and user paths the change misses, and "
        "risks.\n"
        "3. Save ONE page with `explain_save`, setting `page_kind: \"review\"`. Each finding cites "
        "one fact or line inside the change AND one outside it; every finding, edge_case and risk "
        "carries `grade`: High (must fix before ship), Med (should fix before ship) or Low "
        "(disclosed, does not block). Ungraded or uncited claims are dropped.\n"
        "4. Hand back the review id `explain_save` returned and the count of High, Med and Low.")


def brief_sha(text: str) -> str:
    return hashlib.sha256(_normal(text).encode("utf-8")).hexdigest()


def _normal(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def brief_of(prompt: Any) -> Optional[Tuple[str, str]]:
    """`(run, pack)` when `prompt` opens with the brief's marker line, else None."""
    if not isinstance(prompt, str):
        return None
    m = MARKER_RE.match(prompt.replace("\r\n", "\n"))
    return (m.group(1), m.group(2)) if m else None


def is_role(tool_input: Any) -> bool:
    """This role wins over any other tag: the description's tag, or the prompt's marker."""
    if not isinstance(tool_input, dict):
        return False
    d = tool_input.get("description")
    if isinstance(d, str) and f"[mokata:{ROLE}]" in d:
        return True
    return brief_of(tool_input.get("prompt")) is not None


def newest_pack(root: str, run: str) -> Optional[str]:
    """The content hash of the NEWEST bundle the explain store holds for target `run <run>` (an
    over-bound stub counts: its name is held), or None. A listing of one directory, no read."""
    from .explain import store as ST
    try:
        sid = ST.check_sid("run-" + run)
        top = ST._reviews(root, "_bundles", create=False)
    except (MokataError, OSError):   # an unsafe or absent store holds no pack
        return None
    if top is None:
        return None
    pat = re.compile(re.escape(sid) + r"\.([0-9a-f]{64})(?:\.over)?\.json$")
    with top:
        best: Optional[Tuple[float, str]] = None
        for n in top.names():
            m = pat.match(n)
            if m:
                key = (top.mtime(n), m.group(1))
                best = key if best is None or key > best else best
    return best[1] if best else None


# -------------------------------------------------------------------------------- transcripts

def transcript_models(path: Any) -> Optional[Dict[str, int]]:
    """Every assistant model in a Claude Code transcript, read WHOLE and streamed line by line (a
    model switch on line 1 of a 6 MiB file is counted). `<synthetic>` is the harness's own
    placeholder and is skipped. None when there is no readable transcript."""
    if not isinstance(path, str) or not path or not os.path.isfile(path):
        return None
    models: Dict[str, int] = {}
    try:
        with open(path, "rb") as fh:
            for line in fh:
                if b'"assistant"' not in line or b'"model"' not in line:
                    continue
                model = _assistant_model(line)
                if model and model != _SYNTHETIC:
                    models[model] = models.get(model, 0) + 1
    except OSError:
        return None
    return models


def _assistant_model(line: bytes) -> str:
    try:
        entry = json.loads(line)
    except (ValueError, RecursionError):   # too deep to decode is unreadable, never a raise
        return ""
    msg = entry.get("message") if isinstance(entry, dict) else None
    if not isinstance(msg, dict) or msg.get("role") != "assistant":
        return ""
    m = msg.get("model")
    return m if isinstance(m, str) else ""


def first_prompt(path: Any) -> Optional[str]:
    """The first user prompt of a transcript: the first line whose `message.role` is `user`; a list
    content is its `text` blocks joined by a newline. None when there is none or it is unreadable."""
    if not isinstance(path, str) or not path or not os.path.isfile(path):
        return None
    try:
        with open(path, "rb") as fh:
            for line in fh:
                try:
                    entry = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                msg = entry.get("message") if isinstance(entry, dict) else None
                if not isinstance(msg, dict) or msg.get("role") != "user":
                    continue
                return _text_of(msg.get("content"))
    except OSError:
        return None
    return None


def _text_of(content: Any) -> Optional[str]:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [b.get("text") for b in content if isinstance(b, dict) and b.get("type") == "text"
                 and isinstance(b.get("text"), str)]
        return "\n".join(parts) if parts else None
    return None


# ------------------------------------------------------------------------------ builder side

def builder_families(root: str, run: str, *, transcripts: Sequence[str] = (),
                     exclude_agents: Iterable[str] = ()) -> Dict[str, Any]:
    """`{families, models, sources, problem}` of whoever BUILT the run: every assistant model in
    the transcripts of the run's sessions (and any `transcripts` given) ∪ every usage row of the
    run except bound reviewers' ∪ every implementer/debugger spawn tier. `problem` is "" or why
    the set cannot be trusted (an unreadable transcript, a session with none, an unknown family)."""
    from .model_tiers import DEBUGGER, IMPLEMENTER, read_record
    models: Dict[str, str] = {}
    sources: List[str] = []
    problem = ""
    paths: Dict[str, str] = {}
    for sid, path in _run_transcripts(root, run):
        if not path:
            problem = problem or f"session {sid} of the run has no recorded transcript"
            continue
        paths.setdefault(os.path.normcase(os.path.abspath(path)), path)
    for path in transcripts:
        if isinstance(path, str) and path:
            paths.setdefault(os.path.normcase(os.path.abspath(path)), path)
    for path in paths.values():
        got = transcript_models(path)
        if not got:   # None: unreadable; {}: read, but no assistant model line in it
            problem = problem or ("a builder transcript could not be read" if got is None
                                  else "a builder transcript names no model")
            continue
        for m in got:
            models.setdefault(m, "transcript")
        sources.append("transcript")
    skip = set(exclude_agents)
    rec = read_record(root, run)
    for row in rec["usage"]:
        if str(row.get("agent_id") or "") in skip:
            continue
        for m in (row.get("models") or {}):
            if isinstance(m, str) and m != _SYNTHETIC:
                models.setdefault(m, "usage")
        sources.append("usage")
    for row in rec["spawns"]:
        if row.get("role") in (IMPLEMENTER, DEBUGGER) and isinstance(row.get("model"), str):
            models.setdefault(row["model"], "spawn")
            sources.append("spawn")
    fams = {family(m) for m in models}
    if UNKNOWN in fams:
        bad = sorted(m for m in models if family(m) == UNKNOWN)[0]
        problem = problem or f"the builder model {bad!r} has no tier family"
    return {"families": sorted(fams), "models": sorted(models), "sources": sorted(set(sources)),
            "problem": problem}


def _run_transcripts(root: str, run: str) -> List[Tuple[str, str]]:
    """`(session, transcript path or "")` for every session bound to the run."""
    from .ide import sessions as SS
    return [(r.id, r.transcript or "") for r in SS.sessions(root, transcripts=False)
            if r.run == run]


# ----------------------------------------------------------------------------------- admission

def check_admission(root: str, session_id: str, tool_input: Dict[str, Any],
                    transcript: str = "") -> Tuple[str, Optional[Dict[str, Any]], Optional[str]]:
    """`(refusal, row, run)` for one spawn of this role. `refusal` "" admits it; `row` is what the
    run's spawn record gets (None in an unbound session: no row, so nothing can bind)."""
    from .model_tiers import GATE_MODEL_TIER, configured
    from .run_intent import CLAIM_BOUND, session_claim
    from .subagent_contract import subagent_settings
    model = tool_input.get("model")
    want = configured(root).get(ROLE, "opus")
    problem = tier_problem(ROLE, model)
    if problem:
        return (f"{GATE_MODEL_TIER}: {problem}. Spawn it with `model: \"{want}\"`.", None, None)
    stype = tool_input.get("subagent_type")
    stype = stype if isinstance(stype, str) else ""   # exact, as `start_contract` compares it
    ro = subagent_settings(root).read_only_types
    if stype not in ro:
        fix = (f"set `subagent_type` to one of: {', '.join(ro)}" if ro else
               "no read-only type is configured — add one with `mokata config set "
               "settings.subagents.read_only_types Explore`, then spawn it with that type")
        return (f"{GATE_MODEL_TIER}: the {ROLE} must be a read-only subagent "
                f"(`settings.subagents.read_only_types`); got {stype or 'none'!r}. {fix}.",
                None, None)
    claim, bound = session_claim(root, session_id) if session_id else (None, None)
    parsed = brief_of(tool_input.get("prompt"))
    run = bound if claim == CLAIM_BOUND and bound else (parsed[0] if parsed else None)
    pack = newest_pack(root, run) if run else None
    fix_brief = ("call `review_status` and spawn the reviewer with its `whole_code.brief`, "
                 "byte for byte and nothing added")
    if run and pack is None:
        return (f"{GATE_MODEL_TIER}: run {run} has no pack yet — call `explain_bundle` with target "
                f"`run {run}` first, then {fix_brief}.", None, None)
    if not run or tool_input.get("prompt") != independent_brief(run, pack or ""):
        return (f"{GATE_MODEL_TIER}: the {ROLE}'s prompt must be exactly mokata's brief for this "
                f"run's newest pack — {fix_brief}.", None, None)
    if not (claim == CLAIM_BOUND and bound):
        return "", None, run
    fams = builder_families(root, run, transcripts=[transcript] if transcript else ())
    adm = admissible(f for f in fams["families"] if f != UNKNOWN)
    if adm and model not in adm:
        pick = want if want in adm else adm[-1]
        return (f"{GATE_MODEL_TIER}: this run was built on {', '.join(fams['families'])}; the "
                f"{ROLE} must run on a different model. Spawn it with `model: \"{pick}\"`.",
                None, run)
    row = {"model": model, "type": stype, "brief_sha": brief_sha(tool_input["prompt"])}
    return "", row, run


# -------------------------------------------------------------------------------------- binding

def bind_at_stop(root: str, contract: Dict[str, Any], payload: Dict[str, Any]
                 ) -> Optional[Dict[str, Any]]:
    """Bind the stopping subagent to its admitted row and write the run's record — or None when
    it is not an admitted pass of this run (nothing is written for it)."""
    run, aid = contract.get("run_id"), str(contract.get("agent_id") or "")
    if not run or not aid:
        return None
    tpath = payload.get("agent_transcript_path")
    prompt = first_prompt(tpath)
    if prompt is None:
        return None
    sha = brief_sha(prompt)
    reviewer = transcript_models(tpath) or {}
    rfams = {family(m) for m in reviewer}
    row = _bind_row(root, run, aid, sha, rfams)
    if row is None:
        return None
    rec = _decide(root, run, aid, prompt, reviewer, payload, row)
    from .state import StateStore
    from .tdd_state import state_dir
    StateStore(state_dir(root)).write(RECORD_PREFIX + run, rec)
    return rec


def _bind_row(root: str, run: str, aid: str, sha: str, rfams: Set[str]
              ) -> Optional[Dict[str, Any]]:
    """Mark the oldest unbound admitted row with `sha` (preferring one whose tier's family
    answered) as bound to `aid`, at most once per row and per agent. The bound row, or None."""
    from .model_tiers import _key
    from .state import StateStore
    from .tdd_state import state_dir
    got: List[Dict[str, Any]] = []

    def _mutate(cur: Any) -> Dict[str, Any]:
        cur = dict(cur) if isinstance(cur, dict) else {}
        rows = [dict(r) for r in cur.get("spawns", []) if isinstance(r, dict)]
        if any(r.get("agent_id") == aid for r in rows):
            return cur
        cand = [r for r in rows if r.get("role") == ROLE and r.get("brief_sha") == sha
                and not r.get("agent_id")]
        # The row whose tier's family answered is preferred; a harness that answered another
        # family (one model behind every alias) still binds — the RECORD reads the transcript's
        # models, never the row's tier, so the verdict cannot be lifted by the choice of row.
        fit = [r for r in cand if family(r.get("model")) in rfams] or cand
        if fit:
            pick = min(fit, key=lambda r: float(r.get("at") or 0))
            pick["agent_id"] = aid
            got.append(dict(pick))
            cur["spawns"] = rows
        return cur

    StateStore(state_dir(root)).update(_key(run), _mutate, default=None)
    return got[0] if got else None


def _decide(root: str, run: str, aid: str, prompt: str, reviewer: Dict[str, int],
            payload: Dict[str, Any], row: Dict[str, Any]) -> Dict[str, Any]:
    from .model_tiers import FLOORS, read_record
    bound = {str(r.get("agent_id")) for r in read_record(root, run)["spawns"]
             if r.get("role") == ROLE and r.get("agent_id")}
    tp = payload.get("transcript_path")
    b = builder_families(root, run, transcripts=[tp] if isinstance(tp, str) and tp else (),
                         exclude_agents=bound | {aid})
    rfams = sorted({family(m) for m in reviewer})
    reason = ""
    if not reviewer:
        reason = "the reviewer's transcript names no model"
    elif UNKNOWN in rfams:
        reason = f"the reviewer model {sorted(reviewer)[0]!r} has no tier family"
    elif min(rank(f) for f in rfams) < rank(FLOORS[ROLE]):
        reason = (f"the reviewer ran on {', '.join(rfams)}, below the role's floor "
                  f"({FLOORS[ROLE]})")
    elif b["problem"]:
        reason = b["problem"]
    elif not b["models"]:
        reason = "no builder model of this run was observed"
    if reason:
        verdict = NOT_OBSERVED
    else:
        verdict = SAME if set(rfams) & set(b["families"]) else DIFFERENT
    parsed = brief_of(prompt)
    return {"agent_id": aid, "run_id": run, "pack": parsed[1] if parsed else "",
            "reviewer_models": sorted(reviewer), "reviewer_families": rfams,
            "builder_families": b["families"], "builder_models": b["models"],
            "builder_sources": b["sources"], "verdict": verdict, "reason": reason,
            "none_available": verdict == SAME and not admissible(b["families"]),
            "spawn_at": float(row.get("at") or 0), "at": time.time()}


def read_pass(root: str, run: Optional[str]) -> Optional[Dict[str, Any]]:
    if not run:
        return None
    try:
        from .state import StateStore
        from .tdd_state import state_dir
        data = StateStore(state_dir(root)).read(RECORD_PREFIX + run)
    except (MokataError, OSError):   # no readable record reads `not observed`, never `different`
        return None
    return data if isinstance(data, dict) else None


# ----------------------------------------------------------------------------------- the pages

def review_pages(root: str, run: str, since: float = 0.0) -> List[Dict[str, Any]]:
    """Sidecars of the run's `review` pages saved after `since` (epoch seconds), newest first."""
    from .explain import store as ST
    try:
        rows = ST.list_reviews(root, ST.check_sid("run-" + run), stale=False)["reviews"]
    except (MokataError, OSError):   # no readable page list contributes no floor
        return []
    out = []
    for r in rows:
        if (r.get("generated_ts") or 0) <= since:
            continue
        if r.get("page_kind") != "review":       # the listing's normalised kind (S4 (b) round 1)
            continue
        sc = ST.read_sidecar(root, r["id"])
        if isinstance(sc, dict) and sc.get("page_kind") == "review":
            g = sc.get("grades")      # store content: a count that is not an int counts nothing
            out.append(dict(sc, grades={k: v for k, v in g.items() if isinstance(v, int)
                                        and not isinstance(v, bool)} if isinstance(g, dict) else {}))
    return out


def page_floor(root: str, run: str, since: float = 0.0) -> Optional[int]:
    """The most kept High + Med findings on any `review` page of the run saved after `since`; with
    none, the run's NEWEST review page (S3 §3c: a fail-then-pass with no re-run is still judged by
    it — a re-run saves a newer page, which supersedes it). None when the run has no review page."""
    pages = review_pages(root, run, since) or review_pages(root, run)[:1]
    if not pages:
        return None
    return max(sum(int((p.get("grades") or {}).get(g, 0) or 0) for g in BLOCKING_GRADES)
               for p in pages)


# ------------------------------------------------------------------------------------- loads

def load_conditions(bundle: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Which pass reference loads, from the PACK's facts and files (never from words)."""
    facts = bundle.get("facts") or []
    kinds = {f.get("kind") for f in facts}
    err = any(f.get("kind") == "hunk" and any(
        ln[0] in ("+", "-") and _ERROR_LINE.match(str(ln[3] or "")) for ln in f.get("lines") or [])
        for f in facts)
    tests = any(_TEST_PATH.search(f.get("path") or "") for f in bundle.get("files") or [])
    out = {
        "silent-failures": (("pattern" in kinds) or err,
                 "a pattern fact or a changed try/except/raise line" if ("pattern" in kinds) or err
                 else "no pattern fact and no changed error-handling line"),
        "test-quality": (tests or "test" in kinds,
                 "a test file in the change or a test fact" if tests or "test" in kinds
                 else "no test file in the change and no test fact"),
        "converge": ("ac" in kinds, "acceptance-criteria facts" if "ac" in kinds
                 else "no acceptance-criteria fact"),
    }
    return {k: {"load": v[0], "why": v[1], "reference": REFERENCES[k]} for k, v in out.items()}


# ------------------------------------------------------------------------------ settings, ship

def whole_code_mode(surface: Any) -> str:
    """`settings.review.whole_code` — `on` (default) or `off`; anything unreadable reads `on`."""
    try:
        s = surface.manifest.setting("review", {}) or {}
        v = s.get("whole_code", WHOLE_CODE_ON) if isinstance(s, dict) else WHOLE_CODE_ON
    except AttributeError:
        return WHOLE_CODE_ON
    return WHOLE_CODE_OFF if v in (WHOLE_CODE_OFF, False, "false") else WHOLE_CODE_ON


def ship_line(root: str, run: Optional[str], mode: str = WHOLE_CODE_ON) -> str:
    """The one line `ship` prints beside its review line. Never a block."""
    if mode == WHOLE_CODE_OFF:
        return "whole-code pass: off"
    rec = read_pass(root, run)
    if rec is None:
        if run and review_pages(root, run):
            return ("whole-code pass: not observed — no admitted independent-reviewer spawn was "
                    "bound to this run (an untagged spawn, a fork, an unbound session or a hook "
                    "fault)")
        return "whole-code pass: not run"
    if not review_pages(root, run, float(rec.get("spawn_at") or 0)):
        return "whole-code pass: not observed — the reviewer saved no review page"
    rf = ", ".join(rec.get("reviewer_families") or []) or "unknown"
    bf = ", ".join(rec.get("builder_families") or []) or "unknown"
    if rec.get("verdict") == DIFFERENT:
        return f"whole-code pass: different model ✓ (reviewer {rf}; builder {bf})"
    if rec.get("verdict") == SAME:
        if rec.get("none_available"):
            return ("whole-code pass: same model ✗ — no different model was available "
                    f"(builder used {bf})")
        return f"whole-code pass: same model ✗ (reviewer {rf}; builder {bf})"
    return f"whole-code pass: not observed — {rec.get('reason') or 'unknown reason'}"


def status(root: str, run: Optional[str], mode: str = WHOLE_CODE_ON,
           transcript: str = "") -> Dict[str, Any]:
    """What `review_status` prints for the pass: the brief, the tier to use (or the plain sentence
    when every allowed model already built the run), the references to load, the record, the line."""
    from .model_tiers import configured
    out: Dict[str, Any] = {"mode": mode, "line": ship_line(root, run, mode), "brief": None,
                           "tier": None, "note": "", "references": [],
                           "record": read_pass(root, run)}
    if mode == WHOLE_CODE_OFF or not run:
        out["note"] = ("the whole-code pass is off (`settings.review.whole_code`)"
                       if mode == WHOLE_CODE_OFF else "no run resolved — no pass to brief")
        return out
    pack = newest_pack(root, run)
    if pack is None:
        out["note"] = (f"build the pack first: call `explain_bundle` with target `run {run}`, "
                       "then call `review_status` again for the brief")
        return out
    out["brief"] = independent_brief(run, pack)
    b = builder_families(root, run, transcripts=[transcript] if transcript else ())
    adm = admissible(f for f in b["families"] if f != UNKNOWN)
    want = configured(root).get(ROLE, "opus")
    if adm:
        out["tier"] = want if want in adm else adm[-1]
    else:
        out["tier"] = want
        allowed = ", ".join(reversed(admissible(())))
        out["note"] = (f"Every model this repo allows was used to build this run ({allowed}). "
                       f"The independent pass runs on {want} and will be recorded as the same "
                       "model.")
    out["references"] = _references(root, pack)
    return out


def _references(root: str, pack: str) -> List[Dict[str, Any]]:
    from .explain import store as ST
    try:
        rec = ST.load_bundle(root, pack)
    except (MokataError, OSError, ValueError):   # an evicted pack lists no references
        rec = None
    if not rec:
        return []
    conds = load_conditions(rec["bundle"])
    return [dict(v, id=k) for k, v in sorted(conds.items())]


__all__ = ["ROLE", "RECORD_PREFIX", "DIFFERENT", "SAME", "NOT_OBSERVED", "UNKNOWN", "GRADES",
           "BLOCKING_GRADES", "REFERENCES", "WHOLE_CODE_ON", "WHOLE_CODE_OFF", "family",
           "admissible", "independent_brief", "brief_sha", "brief_of", "is_role", "newest_pack",
           "transcript_models", "first_prompt", "builder_families", "check_admission",
           "bind_at_stop", "read_pass", "review_pages", "page_floor", "load_conditions",
           "whole_code_mode", "ship_line", "status"]
