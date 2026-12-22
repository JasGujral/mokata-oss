"""0.0.27 P13 `ID-VIS-PROOF` — the AC → test → code TRACE, and the risk overlay on it (ruling U15:
the launch demo; mokata's core differentiator made visible).

For a change set — a run, one session's worktree diff, or a commit range — this module computes,
deterministically and from stores that already exist, the proof that the change was built the
mokata way:

    AC ──recorded/planned──▶ test ──structural/lexical──▶ code (the changed definitions)
     └────────anchor────────────────────────────────────▶ code

  * the ACs come from the run's EMITTED spec (`emitted_spec__<run>`, `engine.spec_gate`);
  * the AC → test map from the run's test record (`test_runs`: seeded at emit, extended by every
    `mokata progress test-run --ac`), and each test's RED-then-GREEN history from the same record
    plus the persisted TDD phase (`tdd_state`): a test that was never recorded failing before it
    passed is "not TDD-proven";
  * the code from the change set's hunks: the changed definitions (`nav.outline`), each with its
    callers, blast radius and the tests that reach it (`nav.impact` — the SAME blast-radius walk
    the Impact view runs, with its `basis` and its disclosed cut);
  * the approvals and gate verdicts from the audit ledger and the progress log, keyed to the run.

THE RULE (round 5 — the fallback form HANDOFF.md names; every path goes through `resolve_test`):
a test is identified by its FULL id `path::Class::name` (pytest's node id, parametrisation
stripped; `tests\\t.py` and `./tests/t.py` are the same file), and ONLY a full id can prove: its file
must be tracked by git in the tree being judged (not ignored; at `head` for a range; a live trace
also accepts an untracked file git does not ignore), and its AST — parsed here, fresh from that
text, with `ast` — must bind exactly that qualified key ONCE. A BARE id never proves (nothing short
of enumerating every tracked, untracked and ignored file could show a name unique, and that is not
bounded by the change set). A class-qualified id whose class does not hold the name is
`unlocated`; a name the file binds more than once (two classes, a module function and a method, a
rebinding, a star import in scope) makes a qualifier-less id `ambiguous`; ids of different
qualifiers are different tests and their histories never merge. Every other case is a NON-PROVING
state, shown with its reason, and counts toward nothing: `ambiguous`, `unlocated`, `unparsed` (the
file does not parse / has no structural outline), `ignored`, `deleted` (git shows the file or the
definition removed). A test is proven only when EVERY recorded id of it — each param, each spelling
of its full id — went red, then green, and is green now. Non-Python test files are located by a
structural outline of their own text, by name, for qualifier-less ids only.

Round 6 (J1-J5): every spelling of one file is ONE path (`./`, `//`, `..`, `\\`, and a case
variant where git says the filesystem folds case — `_Locator.canon`); a rootdir-relative id
resolves against the pytest rootdirs (directories holding a pytest config) and is `ambiguous`
when more than one file answers; a test a runner never collects is `unlocated`; a proof holds
only while the test's content stamp is the one it ran green under; and a later RED under a bare
or dotted spelling that could name the test (`could_name`) blocks its proof.

Round 7 (K1-K5): a bare id is qualified at write time ONLY from the runner's own report
(`test_runs.full_ids`), so a bare node here stays bare and its AC says `bare id: run with full ids
to prove`; every tracked file ending in a rootdir-relative path is a candidate (no config needed
to be ambiguous); case folding is probed on the filesystem; the stamp is the AST of the test plus
its scopes' non-test code and the conftest.py chain; a nested walk's counts never overwrite the
job's own done/total.

The RISK OVERLAY is derived, never guessed: an AC with no test; a test with no RED on record; a
changed definition no test reaches (`untested` only on a structural answer that was not cut —
otherwise `unknown`, an absence of evidence is not evidence of absence); gates red (blocked) or
skipped (an override, a stop let through unverified); the blast radius (fan-in) of each change.

BOUNDED BY THE CHANGE SET — WITH ONE DISCLOSED EXCEPTION. The graph is asked one question per
changed definition, and the test locator reads only the files recorded ids name. The exception
is the graph's own index: with no code-review-graph, the FIRST trace in a process builds the AST
floor's repo index (`ast_backend._ensure_index` — a walk of the repository's source files, pruned
by directory name, not by `.gitignore`). It runs inside this same job, reported ("indexing the
repository …", then the floor's own "reading the AST index" file count) and cancellable per file;
later traces reuse it and re-parse only changed files. Nothing in this module walks the repo. Thousands of ACs and tests
are PAGED (`page` / `size`, the answer's `next`), never capped; the page draws at most
`visuals.DRAW_LIMIT` nodes and SAYS when it reduced the picture (`draw.reduced`, `draw.note`) — the
rest is the same paged data as a table ("show all"). Progress is reported from inside the walk
(`knowledge.cancel.report`) so the route runs it as a visible job (`ide/jobs.py`, `proof.trace`).

NO API KEY, NO GRAPH NEEDED. With no code-review-graph installed the layer answers from the floor
(the AST reader on Python, the lexical floor otherwise) and the answer says so (`graph.backend`,
`graph.basis`, `graph.note`). Nothing here writes.

The JSON shape is versioned (`TRACE_VERSION`) and documented in `features/proof.contract.json`;
P46 (the change explainer) consumes it — change the shape, bump the version.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from ..knowledge.cancel import checkpoint, current_reporter, report, reporting
from . import diffs as D
from . import nav
from ..errors import MokataError
from ..test_ids import py_test_defs, test_name_of, test_path_of
from ..repo_paths import as_name
from .proof_resolve import (AC_RED, AC_UNTESTED, COV_COVERED, COV_PENDING, COV_TEST, COV_UNKNOWN,
                            COV_UNTESTED, EDGE_TEST_CODE, NON_PROVING, STATE_AMBIGUOUS,
                            STATE_DELETED, STATE_IGNORED, STATE_UNLOCATED, STATE_UNPARSED,
                            TDD_GREEN_ONLY, TDD_PROVEN, TDD_RED, TDD_UNRECORDED, _Build, _Locator,
                            _attach_record, _code_id, _head_text, status_paths)

TRACE_VERSION = 1
#: rows (ACs + code with no AC) per page — a page, not a cap; `next` continues.
PAGE_ROWS = 200
MAX_PAGE_ROWS = 2000

GATE_RED, GATE_SKIPPED, GATE_PASSED, GATE_UNKNOWN = ("red", "skipped", "passed", "unknown")
TARGET_RUN, TARGET_SESSION, TARGET_RANGE, TARGET_LIVE = ("run", "session", "range", "live")


class TraceRefused(MokataError, ValueError):
    """A target the trace cannot be asked for (no such run, a bad ref, nothing named) — a HARD
    error: the route answers it as a refusal, nothing falls back."""


# ============================================================================== the change set

def _new_side_ranges(fd: Dict[str, Any]) -> List[Tuple[int, int]]:
    """The NEW-side line ranges a file's hunks touched (added lines; a pure deletion marks the
    line it left behind so the enclosing definition still counts as changed)."""
    out: List[Tuple[int, int]] = []
    for h in fd.get("hunks") or ():
        lo = hi = None
        last_new = None
        for op, _old, new, _text in h.get("lines") or ():
            if new is not None:
                last_new = new
            if op == "+":
                lo = new if lo is None else min(lo, new)
                hi = new if hi is None else max(hi, new)
            elif op == "-" and lo is None and last_new is not None:
                lo = hi = last_new
        if lo is not None and hi is not None:
            out.append((lo, hi))
    return out


def _lines_spec(ranges: Sequence[Tuple[int, int]]) -> str:
    return ",".join(f"{lo}-{hi}" if hi != lo else str(lo) for lo, hi in ranges)


def _files_of(ds: Dict[str, Any]) -> List[Dict[str, Any]]:
    files = []
    for fd in ds.get("files") or ():
        path = fd.get("path") or ""
        if not path:
            continue
        ranges = _new_side_ranges(fd)
        files.append({"path": path, "status": fd.get("status") or "modified",
                      "added": int(fd.get("added") or 0), "removed": int(fd.get("removed") or 0),
                      "too_large": bool(fd.get("too_large")), "binary": bool(fd.get("binary")),
                      "lines": _lines_spec(ranges), "hunks": len(fd.get("hunks") or ()),
                      "is_test": nav._is_test(path)})
    return sorted(files, key=lambda f: f["path"])


def _merge_files(sets: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    by: Dict[str, Dict[str, Any]] = {}
    for ds in sets:
        for f in _files_of(ds):
            cur = by.get(f["path"])
            if cur is None:
                by[f["path"]] = f
                continue
            cur["added"] += f["added"]
            cur["removed"] += f["removed"]
            cur["hunks"] += f["hunks"]
            cur["too_large"] = cur["too_large"] or f["too_large"]
            cur["lines"] = ",".join(x for x in (cur["lines"], f["lines"]) if x)
    return [by[k] for k in sorted(by)]


def _sessions_of_run(root: str, rid: str) -> List[str]:
    from .plans import _sessions_by_run
    return sorted(_sessions_by_run(root).get(rid, []))


def _run_of_session(root: str, sid: str) -> Optional[str]:
    from ..run_intent import CLAIM_BOUND, session_claim
    claim, rid = session_claim(root, sid)
    if claim == CLAIM_BOUND and rid:
        return rid
    from .sessions import sessions as all_sessions
    for r in all_sessions(root, transcripts=False):
        if r.id == sid and r.run:
            return r.run
    return None


def change_set(root: str, *, run: Optional[str], session: Optional[str], base: str,
               head: str, live: bool = False) -> Tuple[Dict[str, Any], List[Dict[str, Any]], str]:
    """`(target, files, note)` — what changed, from the one source each target has:
    a session → `diffs.session_diff` (exact in its worktree); a range → `diffs.refs`; the live
    working tree → `diffs.live` (uncommitted and untracked, what a stranger's repo has to show
    before any run); a run → every session bound to it, plus the run's working set paths when no
    session diff names them (those come with no hunks: the whole file is read as changed)."""
    note = ""
    if live:
        ds = D.live(root).facts()
        if ds.get("note") and not ds.get("files"):
            raise TraceRefused(ds["note"])
        target = {"kind": TARGET_LIVE, "run": run, "session": None, "base": "", "head": "",
                  "title": ds.get("title") or "working tree", "basis": "git"}
        return target, _files_of(ds), str(ds.get("note") or "")
    if session:
        ds = D.session_diff(root, session).facts()
        target = {"kind": TARGET_SESSION, "run": run, "session": session, "base": "",
                  "head": "", "title": ds.get("title") or f"session {session[:8]}",
                  "basis": str(ds.get("basis") or "exact")}
        return target, _files_of(ds), str(ds.get("note") or "")
    if base or head:
        if not (base and head):
            raise TraceRefused("a commit range needs both base and head")
        ds = D.refs(root, base, head).facts()
        if ds.get("note") and not ds.get("files"):
            raise TraceRefused(ds["note"])
        target = {"kind": TARGET_RANGE, "run": run, "session": None, "base": base,
                  "head": head, "title": ds.get("title") or f"{base}...{head}", "basis": "git"}
        return target, _files_of(ds), str(ds.get("note") or "")
    if not run:
        raise TraceRefused("name a run, a session or a commit range (base + head)")
    sids = _sessions_of_run(root, run)
    sets = [D.session_diff(root, sid).facts() for sid in sids]
    files = _merge_files(sets)
    named = {f["path"] for f in files}
    from ..working_set import working_set
    ws = working_set(root, run)
    extra = sorted(p for p in ws.touched_files if p not in named)
    for p in extra:
        files.append({"path": p, "status": "modified", "added": 0, "removed": 0,
                      "too_large": False, "binary": False, "lines": "", "hunks": 0,
                      "is_test": nav._is_test(p)})
    files.sort(key=lambda f: f["path"])
    if extra:
        note = (f"{len(extra)} file(s) known only from the run's working set (no diff recorded): "
                "read whole")
    if ws.touched_dropped:
        note = (note + " | " if note else "") + \
            f"the working set dropped {ws.touched_dropped} older path(s) (its cap)"
    target = {"kind": TARGET_RUN, "run": run, "session": None, "base": "", "head": "",
              "title": f"run {run}", "basis": "sessions" if sids else "working-set"}
    return target, files, note


# ============================================================================== the run's record

def _run_store(root: str, rid: str) -> Any:
    from .plans import _run_store
    return _run_store(root, rid)


def _spec_acs(root: str, rid: str) -> Tuple[List[Dict[str, Any]], str]:
    """`(acs, note)` — each AC `{id, text, kind, anchors}`; the note says when the spec is absent
    or malformed (then there are no ACs to prove, and the answer says why)."""
    from ..engine.spec_gate import read_emitted_spec
    spec, malformed = read_emitted_spec(_run_store(root, rid))
    if malformed:
        return [], "the run's emitted spec is present but unreadable (malformed)"
    if spec is None:
        return [], "the run has no emitted spec — no acceptance criteria to prove"
    acs = []
    for c in spec.criteria:
        acs.append({"id": c.id, "text": (c.text or "")[:400], "kind": c.kind,
                    "anchors": [{"file": a.file, "symbol": a.symbol, "kind": a.kind,
                                 "source": a.source} for a in c.anchors]})
    return acs, ""


def _tdd(root: str, rid: str) -> Tuple[Set[str], Set[str], Dict[str, Dict[str, Any]]]:
    """`(red, green, history)` — the persisted phase sets and, where the test record kept them,
    each test's first RED / first GREEN-after-RED times."""
    from ..tdd_state import load
    from ..test_runs import read_test_record
    try:
        red, green = load(_run_store(root, rid), rid)
    except (OSError, ValueError, TypeError):
        red, green = set(), set()
    rec = read_test_record(root, rid)
    return red, green, rec.get("tests") or {}


#: clock margin around the run's window when attaching ledger rows that name no run
WINDOW_MARGIN_S = 300.0


def _parse_at(at: Any) -> float:
    from .plans import _parse_ts
    return _parse_ts(at) if isinstance(at, str) else 0.0


def run_window(root: str, rid: str) -> Tuple[Optional[float], Optional[float]]:
    """`(start, end)` of the run in epoch seconds — its checkpoint's `created_at` (write-once) and
    `completed_at` (None while it runs). Both None when the run has no checkpoint."""
    from ..govern.resume import CHECKPOINT_PREFIX
    try:
        data = _run_store(root, rid).read(CHECKPOINT_PREFIX + rid)
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        return None, None
    ca = data.get("created_at")
    start = float(ca) if isinstance(ca, (int, float)) and not isinstance(ca, bool) else None
    end = _parse_at(data.get("completed_at")) or None
    return start, end


def _ledger_rows(root: str, rid: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
    """`(rows_of_run, rows_unkeyed_in_window, note)` — the audit ledger's rows for this run,
    oldest first, with NO cap (verification F5: a cap with no notice made a skipped gate vanish,
    which reads as a clean run).

    Bounded by the RUN, not the ledger: the file is append-only with monotonic `at`, so the read
    BISECTS the bytes to the first row at or after the run's start (`created_at` − a clock margin)
    and streams forward from there, reporting progress (it runs inside the proof job). A run with
    no checkpoint start streams the whole file — said in `note`.

    Rows that name the run (`run == rid`) are the run's. Rows that name NO run at all (the Karpathy
    and spec gate writers record none) are attached when they fall inside the run's window —
    returned separately so the caller can LABEL them (`attached: time-window`)."""
    from .. import MOKATA_DIR
    from ..govern.ledger import AuditLedger
    path = AuditLedger.path_for(os.path.join(root, MOKATA_DIR))
    mine: List[Dict[str, Any]] = []
    unkeyed: List[Dict[str, Any]] = []
    if not os.path.exists(path):
        return mine, unkeyed, ""
    start, end = run_window(root, rid)
    lo_t = (start - WINDOW_MARGIN_S) if start is not None else None
    hi_t = (end + WINDOW_MARGIN_S) if end is not None else None
    note = "" if start is not None else ("the run has no recorded start — the whole audit ledger "
                                         "was read for its rows")
    size = os.path.getsize(path)
    import json as _json
    with open(path, "rb") as fh:

        def line_at(off: int) -> Tuple[int, Optional[Dict[str, Any]]]:
            fh.seek(off)
            if off > 0:
                fh.readline()
            start_off = fh.tell()
            raw = fh.readline()
            if not raw:
                return start_off, None
            try:
                d = _json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                d = None
            return start_off, d if isinstance(d, dict) else None

        pos = 0
        if lo_t is not None:
            lo, hi = 0, size
            while hi - lo > 4096:
                mid = (lo + hi) // 2
                _o, d = line_at(mid)
                if d is None or _parse_at(d.get("at")) < lo_t:
                    lo = mid
                else:
                    hi = mid
            pos = lo
        fh.seek(pos)
        if pos > 0:
            fh.readline()
        n = 0
        while True:
            checkpoint()
            raw = fh.readline()
            if not raw:
                break
            n += 1
            if n % 2000 == 0:
                report(done=fh.tell(), total=size, unit="bytes", note="reading the audit ledger")
            try:
                d = _json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                continue
            if not isinstance(d, dict):
                continue
            if d.get("run") == rid:
                mine.append(d)
            elif "run" not in d and lo_t is not None:
                t = _parse_at(d.get("at"))
                if t >= lo_t and (hi_t is None or t <= hi_t):
                    unkeyed.append(d)
    return mine, unkeyed, note


def _log_events(root: str, rid: str) -> List[Dict[str, Any]]:
    """This run's progress events, oldest first, uncapped — STREAMED line by line under the job
    (G4: the whole-log read held every run's events in memory and could not be cancelled); only
    this run's rows are kept, so memory is the run's, not the repository's history."""
    from ..progress_events import ProgressLog
    from ..tdd_state import state_dir
    import json as _json
    path = ProgressLog.from_state_dir(state_dir(root)).path
    out: List[Dict[str, Any]] = []
    if not os.path.exists(path):
        return out
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        n = 0
        while True:
            raw = fh.readline()
            if not raw:
                break
            n += 1
            if n % 2000 == 0:
                checkpoint()
                report(done=fh.tell(), total=size, unit="bytes", note="reading the progress log")
            # cheap pre-filter: the run id must appear in the line at all
            if rid.encode("utf-8") not in raw:
                continue
            try:
                e = _json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                continue
            if isinstance(e, dict) and e.get("run_id") == rid:
                out.append(e)
    return out


def _verdict_of(e: Dict[str, Any]) -> str:
    """A Karpathy / spec gate row's verdict — `unknown` when the row says neither way (never
    `passed` by default: verification F5)."""
    passed = e.get("passed")
    if isinstance(passed, bool):
        return GATE_PASSED if passed else GATE_RED
    decision = str(e.get("decision") or e.get("verdict") or "").lower()
    if decision in ("pass", "passed", "ok", "allowed", "allow"):
        return GATE_PASSED
    if decision in ("fail", "failed", "block", "blocked", "refused", "deny", "denied"):
        return GATE_RED
    return GATE_UNKNOWN


def gates_and_approvals(root: str, rid: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
    """`(gates, approvals, note)` for the run, oldest first.

    gates: `{gate, verdict: red|skipped|passed|unknown, at, path, detail, source, attached}` — a
    `gate_block` in the progress log is RED; a `gate_override` or a stop `released-unverified` in
    the ledger is SKIPPED; a `write_gate` decision, a passed review verdict, a Karpathy/spec gate
    pass is PASSED; a row that says neither way is UNKNOWN. `attached` is `run` for a row that
    names the run, `time-window` for a Karpathy / spec gate row that names no run and fell inside
    the run's window (labelled, never silently merged).
    approvals: `{proposal, decision, target, actor, at, tool}` from the `write_approval` and
    `plan_approved` ledger rows."""
    gates: List[Dict[str, Any]] = []
    approvals: List[Dict[str, Any]] = []
    for e in _log_events(root, rid):
        data = e.get("data") if isinstance(e.get("data"), dict) else {}
        if e.get("type") == "gate_block":
            gates.append({"gate": str(data.get("gate") or "?"), "verdict": GATE_RED,
                          "at": str(e.get("ts") or ""), "path": str(data.get("path") or ""),
                          "detail": "blocked", "source": "progress-log", "attached": "run"})
        elif e.get("type") == "review_verdict":
            ok = bool(data.get("passed"))
            gates.append({"gate": "review", "verdict": GATE_PASSED if ok else GATE_RED,
                          "at": str(e.get("ts") or ""), "path": "",
                          "detail": "review passed" if ok else "review did not pass",
                          "source": "progress-log", "attached": "run"})
    mine, unkeyed, note = _ledger_rows(root, rid)
    for e in mine:
        kind, at = str(e.get("kind") or ""), str(e.get("at") or "")
        if kind == "gate_override":
            gates.append({"gate": str(e.get("gate") or "?"), "verdict": GATE_SKIPPED, "at": at,
                          "path": "", "detail": f"overridden by {e.get('actor') or 'a human'}: "
                          f"{str(e.get('reason') or '')[:200]}", "source": "ledger",
                          "attached": "run"})
        elif kind == "stop_evidence":
            gates.append({"gate": str(e.get("gate") or "stop-evidence"), "verdict": GATE_SKIPPED,
                          "at": at, "path": "", "detail": "stop let through unverified: "
                          + str(e.get("why") or "")[:200], "source": "ledger", "attached": "run"})
        elif kind == "write_gate":
            blocked = str(e.get("decision") or "") not in ("allowed", "approved", "committed", "ok")
            gates.append({"gate": "write-gate", "verdict": GATE_RED if blocked else GATE_PASSED,
                          "at": at, "path": str(e.get("target") or ""),
                          "detail": f"{e.get('decision') or '?'}"
                          + (f": {str(e.get('reason') or '')[:160]}" if e.get("reason") else ""),
                          "source": "ledger", "attached": "run"})
        elif kind in ("karpathy_gate", "gate"):
            gates.append({"gate": str(e.get("gate") or kind), "verdict": _verdict_of(e), "at": at,
                          "path": "", "detail": str(e.get("phase") or e.get("reason") or
                                                    e.get("detail") or "")[:160],
                          "source": "ledger", "attached": "run"})
        elif kind == "write_approval":
            approvals.append({"proposal": str(e.get("proposal") or ""),
                              "decision": str(e.get("decision") or ""),
                              "target": str(e.get("target") or ""),
                              "actor": str(e.get("actor") or e.get("approved_by") or ""),
                              "at": at, "tool": str(e.get("tool") or "")})
        elif kind == "plan_approved":
            approvals.append({"proposal": "", "decision": "plan-approved", "target": "",
                              "actor": str(e.get("approver") or e.get("actor") or ""),
                              "at": at, "tool": ""})
    for e in unkeyed:
        kind, at = str(e.get("kind") or ""), str(e.get("at") or "")
        if kind in ("karpathy_gate", "gate"):
            gates.append({"gate": str(e.get("gate") or kind), "verdict": _verdict_of(e), "at": at,
                          "path": "", "detail": (str(e.get("phase") or e.get("reason") or
                                                     e.get("detail") or "")[:140]
                                                 + " (row names no run; in this run's window)"),
                          "source": "ledger", "attached": "time-window"})
    gates.sort(key=lambda g: (g["at"], g["gate"]))
    approvals.sort(key=lambda a: (a["at"], a["proposal"]))
    return gates, approvals, note


# ============================================================================== test identity

def _qualify(defs: Optional[Dict[str, Any]], line: int, name: str) -> str:
    """The qualified key of the function named `name` whose span holds `line` (the innermost),
    from `py_test_defs`; the bare `name` when the AST does not place it."""
    best: Optional[Tuple[str, int]] = None
    for key, ln, end in (defs or {}).get("funcs") or ():
        if key.rsplit(".", 1)[-1] == name and ln <= line <= end and (best is None or ln > best[1]):
            best = (key, ln)
    return best[0] if best else name


# ============================================================================== the builder

def _test_id(path: str, key: str) -> str:
    """A test node's id: `test:` + its full id (`path::Class::name`; `key` is `Class.name`)."""
    return f"test:{path}::{key.replace('.', '::')}"


def _risk_of(code: Dict[str, Any]) -> int:
    """fan-in × missing coverage: 0 when a test reaches it; else 1 + callers (an uncovered hub
    outranks an uncovered leaf). `unknown` coverage counts half: it may be covered past the cut."""
    if code["coverage"] in (COV_COVERED, COV_TEST):
        return 0
    base = 1 + int(code.get("fan_in") or 0)
    return base if code["coverage"] == COV_UNTESTED else max(1, base // 2)


def range_dirty(root: str, head: str, files: List[Dict[str, Any]],
                dirty: Optional[Dict[str, str]] = None) -> str:
    """Why a commit range CANNOT be judged from the working tree — "" when the tree IS `head` for
    everything a coverage claim would read (verification F3: an uncommitted test made code
    `covered` that is untested at `head`). Dirty when HEAD is not `head`, or any changed / test
    path is modified, untracked or deleted in the working tree. Files the blast walk CROSSES are
    checked after the walk (`crossed_dirty`), against the walk's own file set."""
    code, mine = D._git(root, "rev-parse", "--verify", f"{head}^{{commit}}")
    code2, cur = D._git(root, "rev-parse", "--verify", "HEAD^{commit}")
    if code != 0 or code2 != 0:
        return f"cannot resolve {head} and HEAD"
    if mine.strip() != cur.strip():
        return f"the working tree is at {cur.strip()[:10]}, not at {head} ({mine.strip()[:10]})"
    dirty = status_paths(root) if dirty is None else dirty
    changed = {f["path"] for f in files}
    for rel in sorted(dirty):
        if rel in changed or nav._is_test(rel.rstrip("/")) or any(
                rel.endswith("/") and c.startswith(rel) for c in changed):
            return f"{rel} is {dirty[rel]} in the working tree"
    return ""


def _dirty_hit(dirty: Dict[str, str], path: str) -> Optional[str]:
    if path in dirty:
        return path
    for rel in dirty:
        if rel.endswith("/") and path.startswith(rel):
            return rel
    return None


def crossed_dirty(dirty: Dict[str, str], crossed: Set[str], capped: bool) -> str:
    """After the walk (coordinator ruling): an uncommitted change to a file the blast walk
    crossed also makes coverage `unknown`, said. Bounded by the walk's own file set; when a
    caller list was cut (`references_capped`) the crossed set is incomplete, so ANY dirty path
    counts — conservative, still no walk."""
    if not dirty:
        return ""
    if capped:
        rel = sorted(dirty)[0]
        return (f"{rel} is {dirty[rel]} in the working tree and the walk's caller list was cut, "
                f"so it may have crossed it")
    for path in sorted(crossed):
        rel = _dirty_hit(dirty, path)
        if rel is not None:
            return f"{rel} is {dirty[rel]} in the working tree and the blast walk crossed it"
    return ""


def _inner_counts(at: int, of: int) -> Any:
    """A progress sink for a walk nested in the per-file loop (the graph floor's index): its own
    counts become WORDS in the note, and the job's `done`/`total` stay this loop's files — never
    50,000 index files "done" of 2 (K5)."""
    outer = current_reporter()

    def sink(done: Any = None, total: Any = None, unit: Any = None, note: Any = None,
             **_kw: Any) -> None:
        if outer is None:
            return
        words = str(note or "working")
        if done is not None:
            words += f" — {int(done):,} {unit or 'items'}"
            if total:
                words += f" of {int(total):,}"
        outer(done=at, total=of, unit="files", note=words)
    return sink


def _changed_code(root: str, files: List[Dict[str, Any]], b: _Build, layer_root: str,
                  head_only: str = "", head: str = "") -> Dict[str, Any]:
    """Every changed definition, with its blast radius and the tests reaching it (one `nav.impact`
    per changed non-test file — bounded by the change set, past the floor's one-time repo index:
    the module docstring). Changed TEST files contribute their
    test definitions as located, changed tests. Returns the graph facts (basis, backend, cut).

    `head_only` (a reason) — the range's head is not what the working tree holds: definitions are
    read from `git show head:path`, NO blast radius is walked (the graph answers for the tree, not
    for `head`) and every coverage is `unknown`, said per node and in the graph note."""
    bases: Dict[str, int] = {}
    backends: Set[str] = set()
    notes: List[str] = []
    crossed: Set[str] = set()
    capped = False
    pending_total = 0
    walk_defs: Dict[str, Optional[Dict[str, Any]]] = {}
    n = len(files)
    indexed = False
    if head_only:
        notes.append(f"judged at {head}: {head_only} — coverage and blast radius are not "
                     f"determined from a tree that is not {head}; commit or stash, or trace the "
                     f"working tree")
    for i, f in enumerate(files):
        checkpoint()
        report(done=i, total=n, unit="files", note=f["path"])
        path = f["path"]
        if f["status"] == "deleted" or f["binary"]:
            # 0.0.32 H7b (ST-11): a too-large file is never read — not from the tree and never
            # through `git show` — it is named, like a binary one, and judged unknown.
            if f["status"] != "deleted":
                big = bool(f["too_large"])
                label = "(too large)" if big else "(binary)"
                b.code[_code_id(path, label)] = _code_row(
                    path, label, "file", 0, f, COV_UNKNOWN,
                    note="too large to read (over the snapshot cap)" if big else "binary file")
            continue
        if head_only:
            text = _head_text(root, head, path)
            ol = nav.outline(path, text, None) if text is not None else {"symbols": []}
            ranges = nav.parse_lines(f["lines"]) if f["lines"] else None
            if f["is_test"]:
                _walk_test_file(b, path, text, ol, ranges)
                continue
            for sym in ol.get("symbols") or ():
                end = sym.get("end") or sym["line"]
                if ranges is not None and not any(sym["line"] <= hi and end >= lo
                                                  for lo, hi in ranges):
                    continue
                b.code[_code_id(path, sym["name"])] = _code_row(
                    path, sym["name"], sym.get("kind") or "def", sym["line"], f, COV_UNKNOWN,
                    note=f"not determined: {head_only}")
            if not (ol.get("symbols") or ()) and not f["is_test"]:
                b.code[_code_id(path, "(file)")] = _code_row(path, "(file)", "file", 0, f,
                                                             COV_UNKNOWN,
                                                             note=f"not determined: {head_only}")
            continue
        if f["is_test"]:
            text = D._read_text(layer_root, path)
            _walk_test_file(b, path, text, nav.outline(path, text, layer_root),
                            nav.parse_lines(f["lines"]) if f["lines"] else None)
            continue
        if not indexed:
            # the first impact question builds the graph floor's repo index (once per process):
            # say so, so a cold trace on a big repo is a visible step, never a silent stall
            report(note="indexing the repository for the blast radius (first trace only)")
            indexed = True
        try:
            with reporting(_inner_counts(i, n)):
                imp = nav.impact(layer_root, path, f["lines"] or "1-100000000")
        except nav.PathRefused as exc:
            b.code[_code_id(path, "(refused)")] = _code_row(path, "(refused)", "file", 0, f,
                                                            COV_UNKNOWN, note=str(exc))
            continue
        if imp.get("status") == "no-symbols":
            b.code[_code_id(path, "(file)")] = _code_row(path, "(file)", "file", 0, f,
                                                         COV_UNKNOWN, note=imp.get("note") or
                                                         "no definition the graph can name")
            continue
        for p in imp.get("pending") or ():
            pending_total += 1
            b.code[_code_id(path, p["name"])] = _code_row(path, p["name"], p["kind"], p["line"],
                                                          f, COV_PENDING,
                                                          note="blast radius on request")
        for s in imp.get("symbols") or ():
            blast, callers = s.get("blast") or {}, s.get("callers") or {}
            basis = str(blast.get("basis") or "")
            bases[basis] = bases.get(basis, 0) + 1
            if blast.get("backend"):
                backends.add(str(blast["backend"]))
            cov = {"covered": COV_COVERED, "untested": COV_UNTESTED}.get(s.get("verdict"),
                                                                        COV_UNKNOWN)
            for ref in callers.get("references") or ():
                if isinstance(ref, dict) and ref.get("path"):
                    crossed.add(str(ref["path"]))
            if callers.get("references_capped"):
                capped = True
            cid = _code_id(path, s["name"])
            row = _code_row(path, s["name"], s.get("kind") or "def", s.get("line") or 0, f, cov,
                            fan_in=int(callers.get("references_total") or
                                       len(callers.get("references") or ())),
                            blast=int(blast.get("count") or 0), cut=bool(blast.get("truncated")),
                            full_available=bool(blast.get("full_available")), basis=basis,
                            note=str(blast.get("not_determined") or ""))
            b.code[cid] = row
            for ref in s.get("tests") or ():
                tpath, _, rest = str(ref).partition(":")
                crossed.add(tpath)
                line_s, _, sym = rest.partition(" ")
                sym = sym or f"line {line_s}"
                ln = int(line_s) if line_s.isdigit() else 0
                # the test's identity is its full id: qualify the reached function by its file's
                # AST (one parse per test file the walk reached — bounded by the walk's answer)
                if tpath.endswith(".py"):
                    if tpath not in walk_defs:
                        walk_defs[tpath] = py_test_defs(D._read_text(layer_root, tpath))
                    key = _qualify(walk_defs[tpath], ln, sym)
                else:
                    key = sym
                tid = _test_id(tpath, key)
                t = b.test(tid, label=tid[5:], path=tpath, line=ln, symbol=sym, located=True,
                           qualifier=key.rpartition(".")[0])
                if cid not in t["code"]:
                    t["code"].append(cid)
                row["tests"].append(tid)
                b.edge(tid, cid, EDGE_TEST_CODE,
                       "structural" if basis in ("structural", "verified_empty") else "lexical",
                       f"{tpath}:{line_s}")
        if imp.get("graph_note"):
            notes.append(str(imp["graph_note"]))
    report(done=n, total=n, unit="files", note="")
    from .visuals import basis_word
    return {"basis": basis_word(bases, list(bases)) if bases else "none",
            "backend": ", ".join(sorted(backends)) or "", "bases": bases,
            "pending": pending_total, "note": " | ".join(sorted(set(notes))),
            "crossed": crossed, "capped": capped}


def _walk_test_file(b: _Build, path: str, text: Optional[str], ol: Dict[str, Any],
                    ranges: Optional[List[Tuple[int, int]]]) -> None:
    """A changed test file's changed tests, as located walk nodes under their FULL ids: a Python
    file by its own AST (`TestA.test_x`, never collapsed to `test_x`), any other by its outline."""
    if path.endswith(".py"):
        defs = py_test_defs(text)
        rows = [(key, ln, end) for key, ln, end in (defs or {}).get("funcs") or ()]
    else:
        rows = [(str(x["name"]), int(x["line"]), int(x.get("end") or x["line"]))
                for x in ol.get("symbols") or ()]
    for key, ln, end in rows:
        name = key.rsplit(".", 1)[-1]
        if not name.startswith("test"):
            continue
        if ranges is not None and not any(ln <= hi and end >= lo for lo, hi in ranges):
            continue
        nid = _test_id(path, key)
        b.test(nid, label=nid[5:], path=path, line=ln, symbol=name, located=True, changed=True,
               qualifier=key.rpartition(".")[0])


def _code_row(path: str, name: str, kind: str, line: int, f: Dict[str, Any], cov: str, *,
              fan_in: int = 0, blast: int = 0, cut: bool = False, full_available: bool = False,
              basis: str = "", note: str = "") -> Dict[str, Any]:
    return {"id": _code_id(path, name), "label": f"{path}#{name}", "path": path, "symbol": name,
            "kind": kind, "line": int(line or 0), "changed": True, "status": f["status"],
            "added": f["added"], "removed": f["removed"], "coverage": cov, "fan_in": fan_in,
            "blast": blast, "blast_cut": cut, "full_available": full_available, "basis": basis,
            "tests": [], "acs": [], "approvals": [], "note": note, "risk": 0}


_TDD_ORDER = {TDD_PROVEN: 0, TDD_RED: 1, TDD_GREEN_ONLY: 2, TDD_UNRECORDED: 3,
              STATE_DELETED: 3, STATE_AMBIGUOUS: 3, STATE_UNLOCATED: 3, STATE_UNPARSED: 3,
              STATE_IGNORED: 3}


def _attach_approvals(b: _Build, approvals: List[Dict[str, Any]]) -> None:
    by_path: Dict[str, List[Dict[str, Any]]] = {}
    for a in approvals:
        tgt = str(as_name(a["target"]))       # a ledger row: the hook payload's path
        if tgt:
            by_path.setdefault(tgt, []).append(a)
    for row in b.code.values():
        p = row["path"]
        hits = [a for t, rows in by_path.items() if t == p or t.endswith("/" + p) or p.endswith("/" + t)
                for a in rows]
        row["approvals"] = sorted({(a["decision"], a["actor"], a["at"], a["proposal"])
                                   for a in hits})
        row["approvals"] = [{"decision": d, "actor": ac, "at": at, "proposal": pr}
                            for d, ac, at, pr in row["approvals"]]


def _risk(b: _Build, gates: List[Dict[str, Any]], graph: Dict[str, Any]) -> Dict[str, Any]:
    for row in b.code.values():
        row["risk"] = _risk_of(row)
    untested_acs = sorted(a["ac"] for a in b.acs.values() if a["status"] == AC_UNTESTED)
    red_acs = sorted(a["ac"] for a in b.acs.values() if a["status"] == AC_RED)
    not_tdd = sorted(t["id"] for t in b.tests.values() if t["tdd"] in (TDD_GREEN_ONLY,
                                                                        TDD_UNRECORDED))
    ambiguous = sorted(t["id"] for t in b.tests.values() if t["state"] == STATE_AMBIGUOUS)
    deleted = sorted(t["id"] for t in b.tests.values() if t["state"] == STATE_DELETED)
    non_proving = sorted(t["id"] for t in b.tests.values() if t["state"] in NON_PROVING)
    without = sorted(c["id"] for c in b.code.values() if c["coverage"] == COV_UNTESTED)
    unknown = sorted(c["id"] for c in b.code.values() if c["coverage"] in (COV_UNKNOWN,
                                                                            COV_PENDING))
    hubs = sorted((c for c in b.code.values() if c["risk"] > 0),
                  key=lambda c: (-c["risk"], c["id"]))
    return {"untested_acs": untested_acs, "red_acs": red_acs, "tests_not_tdd_proven": not_tdd,
            "tests_ambiguous": ambiguous, "tests_deleted": deleted,
            "tests_non_proving": non_proving,
            "code_without_test": without, "code_coverage_unknown": unknown,
            "gates_red": [g for g in gates if g["verdict"] == GATE_RED],
            "gates_skipped": [g for g in gates if g["verdict"] == GATE_SKIPPED],
            "gates_unknown": [g for g in gates if g["verdict"] == GATE_UNKNOWN],
            "blast": {"fan_in_total": sum(c["fan_in"] for c in b.code.values()),
                      "cut": sum(1 for c in b.code.values() if c["blast_cut"]),
                      "top": [{"id": c["id"], "fan_in": c["fan_in"], "risk": c["risk"],
                               "coverage": c["coverage"]} for c in hubs[:20]]},
            "graph_basis": graph["basis"],
            "score": (3 * len(untested_acs) + 3 * len(red_acs) + len(not_tdd) + len(deleted)
                      + sum(c["risk"] for c in b.code.values())
                      + 5 * sum(1 for g in gates if g["verdict"] in (GATE_RED, GATE_SKIPPED)))}


def _page(b: _Build, page: int, size: int) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Rows = every AC (riskiest first) then every code node no AC reaches (riskiest first); a
    page is `size` rows with the tests and code they connect to."""
    ac_rows = sorted(b.acs.values(), key=lambda a: (-a["risk"], a["ac"]))
    reached = {c for a in ac_rows for c in a["code"]}
    orphan = sorted((c for c in b.code.values() if c["id"] not in reached),
                    key=lambda c: (-c["risk"], c["id"]))
    reached_tests = {t for a in ac_rows for t in a["tests"]} | \
                    {t for c in b.code.values() for t in c["tests"]}
    lone_tests = sorted((t for t in b.tests.values() if t["id"] not in reached_tests),
                        key=lambda t: (_TDD_ORDER.get(t["tdd"], 3) == 0, t["id"]))
    rows: List[Tuple[str, str]] = [("ac", a["id"]) for a in ac_rows] + \
                                  [("code", c["id"]) for c in orphan] + \
                                  [("test", t["id"]) for t in lone_tests]
    total = len(rows)
    start = (page - 1) * size
    chunk = rows[start:start + size]
    acs = [b.acs[i] for k, i in chunk if k == "ac"]
    code_ids: Set[str] = {i for k, i in chunk if k == "code"}
    test_ids: Set[str] = {i for k, i in chunk if k == "test"}
    for a in acs:
        code_ids.update(a["code"])
        test_ids.update(a["tests"])
    for cid in list(code_ids):
        test_ids.update(b.code[cid]["tests"])
    for tid in list(test_ids):
        code_ids.update(b.tests[tid]["code"])
    ids = {a["id"] for a in acs} | test_ids | code_ids
    edges = sorted((e for e in b.edges.values() if e["source"] in ids and e["target"] in ids),
                   key=lambda e: (e["source"], e["target"], e["kind"]))
    nodes = {"acs": acs,
             "tests": sorted((b.tests[t] for t in test_ids),
                             key=lambda t: (_TDD_ORDER[t["tdd"]] != 3 and
                                            -_TDD_ORDER[t["tdd"]], t["id"])),
             "code": sorted((b.code[c] for c in code_ids), key=lambda c: (-c["risk"], c["id"]))}
    nxt = page + 1 if start + size < total else None
    return ({"nodes": nodes, "edges": edges},
            {"n": page, "size": size, "rows": len(chunk), "total_rows": total,
             "total_acs": len(b.acs), "total_tests": len(b.tests), "total_code": len(b.code),
             "next": nxt})


def _draw(nodes: Dict[str, List[Dict[str, Any]]], more: bool = False) -> Dict[str, Any]:
    """What the page DRAWS: everything when it fits `visuals.DRAW_LIMIT`, else the riskiest ACs,
    the tests and code they connect to, within the limit — and it SAYS so (`reduced`, `note`);
    the full page stays in `nodes` for the table."""
    from .visuals import DRAW_LIMIT
    total = sum(len(v) for v in nodes.values())
    if total <= DRAW_LIMIT:
        return {"limit": DRAW_LIMIT, "total": total, "reduced": False, "note": "",
                "shown": sorted(n["id"] for v in nodes.values() for n in v)}
    shown: List[str] = []
    seen: Set[str] = set()

    def take(nid: str) -> bool:
        if nid in seen:
            return True
        if len(shown) >= DRAW_LIMIT:
            return False
        seen.add(nid)
        shown.append(nid)
        return True

    tests = {t["id"]: t for t in nodes["tests"]}
    for a in nodes["acs"]:
        if not take(a["id"]):
            break
        for tid in a["tests"]:
            take(tid)
            for cid in tests.get(tid, {}).get("code", ()):
                take(cid)
        for cid in a["code"]:
            take(cid)
    for c in nodes["code"]:
        if not take(c["id"]):
            break
    return {"limit": DRAW_LIMIT, "total": total, "reduced": True, "shown": shown,
            "note": f"drawing {len(shown)} of {total} nodes on this page (the riskiest first) — "
                    f"the table below lists all {total}" + ("; the next page continues" if more
                                                           else "")}


def trace(root: str, *, run: Optional[str] = None, session: Optional[str] = None,
          base: str = "", head: str = "", live: bool = False, page: int = 1,
          size: int = PAGE_ROWS, code_root: Optional[str] = None) -> Dict[str, Any]:
    """THE trace of one change set. See the module docstring for the sources; the contract file
    for the shape. Raises `TraceRefused` on a target that cannot be asked for."""
    from .plans import check_run_id, local_run_ids
    page = max(1, int(page))
    size = max(1, min(MAX_PAGE_ROWS, int(size)))
    rid = None
    if run:
        rid = check_run_id(run)
        if rid not in set(local_run_ids(root)):
            raise TraceRefused(f"no run {rid} has state in this repository")
    if session and not rid:
        rid = _run_of_session(root, session)
    report(note="reading the change set")
    target, files, note = change_set(root, run=rid, session=session, base=base, head=head,
                                     live=live)
    notes = [note] if note else []
    b = _Build()
    head_only = ""
    dirty: Dict[str, str] = {}
    if target["kind"] == TARGET_RANGE:
        dirty = status_paths(root)
        head_only = range_dirty(root, head, files, dirty)
    graph = _changed_code(root, files, b, code_root or root, head_only=head_only, head=head)
    if target["kind"] == TARGET_RANGE and not head_only:
        why = crossed_dirty(dirty, graph["crossed"], graph["capped"])
        if why:
            head_only = why
            for row in b.code.values():
                if row["coverage"] in (COV_COVERED, COV_UNTESTED):
                    row["coverage"] = COV_UNKNOWN
                    row["note"] = f"not determined: {why}"
            graph["note"] = " | ".join(x for x in (graph["note"], f"judged at {head}: {why} — "
                                                  "coverage is not determined from a tree that "
                                                  f"is not {head}") if x)
    loc = _Locator(root, code_root or root, head=head if head_only else "", files=files)
    acs: List[Dict[str, Any]] = []
    gates: List[Dict[str, Any]] = []
    approvals: List[Dict[str, Any]] = []
    red: Set[str] = set()
    green: Set[str] = set()
    history: Dict[str, Dict[str, Any]] = {}
    record = {"last_suite": None, "ac_tests": {}, "planned": {}}
    if rid:
        report(note="reading the run's record")
        acs, spec_note = _spec_acs(root, rid)
        if spec_note:
            notes.append(spec_note)
        from ..test_runs import read_test_record
        record = read_test_record(root, rid)
        red, green, history = _tdd(root, rid)
        gates, approvals, ledger_note = gates_and_approvals(root, rid)
        if ledger_note:
            notes.append(ledger_note)
    else:
        notes.append("no run is attached to this change set — no acceptance criteria, no TDD "
                     "record and no gate verdicts to show; the code → test half still stands")
    report(note="locating recorded tests")
    _attach_record(b, acs, record, red, green, history, loc)
    _attach_approvals(b, approvals)
    for row in b.code.values():
        row["tests"].sort()
        row["acs"].sort()
    risk = _risk(b, gates, graph)
    data, paging = _page(b, page, size)
    draw = _draw(data["nodes"], more=paging["next"] is not None)
    if graph["note"]:
        notes.append(graph["note"])
    if graph["pending"]:
        notes.append(f"{graph['pending']} changed definition(s) past the per-file bound: blast "
                     f"radius on request (Impact view)")
    suite = record.get("last_suite")
    return {"sample": False, "version": TRACE_VERSION, "target": target,
            "files": files, "nodes": data["nodes"], "edges": data["edges"],
            "gates": gates, "approvals": approvals, "risk": risk,
            "record": {"last_suite": suite, "red": len(red), "green": len(green),
                       "timed": len(history), "recorded_acs": len(record["ac_tests"]),
                       "planned_acs": len(record["planned"])},
            "graph": {"basis": graph["basis"], "backend": graph["backend"],
                      "bases": graph["bases"], "note": graph["note"]},
            "page": paging, "draw": draw, "note": " | ".join(notes)}


def targets(root: str, focus: Optional[str] = None) -> Dict[str, Any]:
    """What the Proof view can be asked about: the local runs (with how many ACs each has), the
    sessions with a recorded change, and whether a commit range can be asked (a git repo)."""
    from .plans import local_run_ids
    from .statedir import initialized
    out: Dict[str, Any] = {"sample": False, "initialized": initialized(root), "runs": [],
                           "sessions": [], "git": D.is_git(root), "focus": focus,
                           "default": None}
    if out["initialized"]:
        by_run = {}
        try:
            from .plans import _sessions_by_run
            by_run = _sessions_by_run(root)
        except OSError:          # an unreadable session index: the runs still list, unbound
            by_run = {}
        for rid in local_run_ids(root):
            acs, note = _spec_acs(root, rid)
            out["runs"].append({"run": rid, "acs": len(acs), "sessions": sorted(by_run.get(rid, [])),
                                "note": note})
        out["runs"].sort(key=lambda r: (-r["acs"], r["run"]))
        try:
            from .sessions import sessions as all_sessions
            for r in all_sessions(root, transcripts=False):
                out["sessions"].append({"session": r.id, "run": r.run or "", "files": len(r.files),
                                        "writes": r.writes})
        except OSError:          # an unreadable session index: no sessions to offer
            pass
        if focus and any(s["session"] == focus for s in out["sessions"]):
            out["default"] = {"session": focus}
        elif out["runs"]:
            out["default"] = {"run": out["runs"][0]["run"]}
    if out["default"] is None and out["git"]:
        out["default"] = {"live": "1"}
    if not out["initialized"]:
        out["note"] = ("this repository has no mokata runs yet — the working tree or a commit "
                       "range still traces code → tests; `mokata init` then a run adds the AC half")
    else:
        out["note"] = ""
    return out


__all__ = ["TRACE_VERSION", "PAGE_ROWS", "TraceRefused", "trace", "targets", "change_set",
           "gates_and_approvals", "test_name_of", "test_path_of"]
