"""0.0.27 P21 `ID-MERGE-GATED` — the gated merge: a session worktree's branch lands in the main
checkout's branch only with recorded evidence AT ITS HEAD and a human's approval of exactly that
merge. One implementation for the IDE, the CLI and MCP (rule note `reports/P21.rule.md`).

WHAT IT MERGES. `refs/heads/<b>` at `H` (a linked worktree's branch) into `refs/heads/<B>` at `base`
(the branch the main checkout has checked out). Local only — no fetch, push, forge or PR.
Strategies: `merge-commit` (parents base, H; the default), `squash` (parent base), `ff` (M = H).
Because `base` must be an ancestor of `H` (sync first otherwise), the merged tree IS `H^{tree}` —
the tree that was tested and reviewed; `merge-tree` confirms it, anything else is `tree-mismatch`.

THE PRECONDITIONS (all read from recorded state, three-state: ok / absent / unreadable; only ok
passes, unreadable reads `unknown` and blocks):
  P1 exactly one run is bound to the worktree (or a human's evidence override for "no run")
  P2 the last test run was mokata's runner, the FULL configured command, in this worktree, with
     head == H and a clean tree both before and after the run, and it passed; nothing owed
  P3 every acceptance criterion maps to a test that passed in that run
  P4 the review verdict passes (`ship_review_gate`) and is stamped at this worktree, H and base
  P5 both trees clean, no operation in progress, the main checkout on B at base
  P6 base is an ancestor of H (not behind)
  P7 nothing a checkout would silently destroy: hidden local changes, case collisions,
     unportable names (Windows), gitlinks, sparse / split indexes
plus, before anything runs: no repo filter or merge driver applies to a changed path, and the
committer identity is known.

THE EXECUTION (`run_merge`) — one commit point, git truth everywhere:
  s1 re-plan under the per-base lock; any drift from what the human approved refuses by name
  s2 `merge-tree --write-tree base H` -> T (must equal H^{tree})
  s3 `commit-tree` -> M (objects only; unsigned)
  s4 take `.git/index.lock` WITH our owner record; re-measure the main checkout lock-free; seal the
     job (no Cancel after this); burn the approval
  s5 CAS: `update-ref --stdin` {verify b H; update B M base} — THE COMMIT POINT
  s6 bring the main checkout to M through a temp index, then commit it onto `.git/index`
A failure in s6 KEEPS the lock (a `git commit` there would revert the merge) until Recover.
Recovery (`recover`) decides from B, the index and the files — never from the journal's phase.

Nothing here runs a repo hook, filter, merge driver, signing program or a git found in the repo
(`git_safe`). Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations
from .swallow import swallowed

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from .errors import MokataError
from .git_safe import Git, GitSafeError
from .plugin_runtime import localize_commands

TOOL = "worktree_merge"
TOOL_OVERRIDE = "worktree_merge_override"
TOOL_UNLOCK = "worktree_merge_unlock"
APPROVAL_RUN = "gated-merge"
STRATEGIES = ("merge-commit", "squash", "ff")
CHAT_ACTOR = "chat-relayed"

JOURNAL_PREFIX = "merge__"
OVERRIDE_PREFIX = "merge_override__"
LEDGER_KIND = "gated_merge"
REQUEST_PREFIX = "merge_request__"

# ---------------------------------------------------------------- outcome states (all distinct)
READY, BLOCKED, REFUSED, BUSY, CANCELLED = "ready", "blocked", "refused", "busy", "cancelled"
#: A transient index.lock held by another git: the merge is BUSY (retryable), not blocked.
INDEX_LOCKED = "index-locked"
CONFLICT, TREE_MISMATCH, DIRTY = "conflict", "tree-mismatch", "dirty"
BASE_MOVED, HEAD_MOVED, DIVERGED = "base-moved", "head-moved", "checkout-diverged"
NEEDS_FILTER, NEEDS_DRIVER = "needs-filter", "needs-merge-driver"
EXEC_CHANGED, NO_IDENTITY, GIT_TOO_OLD = "exec-config-changed", "no-identity", "git-too-old"
INTERRUPTED, INCOMPLETE, MERGED = "interrupted", "merged-checkout-incomplete", "merged"
NOT_MERGED, LOCK_HELD, CONTENT_CHANGED = "not-merged", "lock-held", "content-changed"
HIDDEN, CASE, UNPORTABLE, SUBMODULE = ("hidden-local-change", "case-collision", "unportable-path",
                                       "submodule-change")
UNSUPPORTED_INDEX = "unsupported-index"
#: 0.0.28 F — the spec legs (spec-awareness, spec-drift) as merge evidence (`merge_spec`).
SPEC_BLOCKED, SPEC_DEGRADED = "spec-leg-blocked", "spec-leg-degraded"
SPEC_NOT_RUN, SPEC_STALE = "spec-leg-not-run", "spec-leg-stale"
#: A blocker whose code IS the outcome state (named, not a generic "blocked").
NAMED = frozenset({NEEDS_FILTER, NEEDS_DRIVER, NO_IDENTITY, GIT_TOO_OLD, HIDDEN, CASE, UNPORTABLE,
                   SUBMODULE, UNSUPPORTED_INDEX, EXEC_CHANGED, SPEC_BLOCKED, SPEC_DEGRADED,
                   SPEC_NOT_RUN, SPEC_STALE})

_SAFE_BRANCH = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]{0,200}$")
_SHA = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")
_IN_PROGRESS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "REBASE_HEAD", "rebase-merge",
                "rebase-apply", "BISECT_LOG")
_WIN_RESERVED = re.compile(r"^(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(\..*)?$", re.I)
_WIN_BAD = re.compile(r'[<>:"|?*\x00-\x1f]')
_CONFIG_KEYS = r"^(core\.hookspath|core\.fsmonitor|filter\..*|merge\..*\.driver|commit\.gpgsign)$"


class MergeGateError(MokataError):
    """A merge-gate request that cannot be answered as asked (an unknown strategy, a target that is
    not a worktree of this repo). The message says what to do."""


# ================================================================================ records
@dataclass
class MergePlan:
    """The previewed merge (doc 85: a `*Plan` is the actions before the write). `args` is exactly
    what an approval binds; `blocked` lists every unmet precondition with its cite."""

    ok: bool
    state: str
    blocked: List[Dict[str, str]] = field(default_factory=list)
    args: Dict[str, Any] = field(default_factory=dict)
    card: Dict[str, Any] = field(default_factory=dict)

    def reason(self) -> str:
        return "; ".join(b["text"] for b in self.blocked)

    def to_dict(self) -> Dict[str, Any]:
        return {"ok": self.ok, "state": self.state, "blocked": list(self.blocked),
                "args": dict(self.args), "card": dict(self.card), "reason": self.reason()}

    def render(self) -> str:
        c = self.card
        lines = [f"merge     : {c.get('branch', '?')} @ {str(c.get('head', ''))[:12]} -> "
                 f"{c.get('into', '?')} @ {str(c.get('base', ''))[:12]}",
                 f"strategy  : {self.args.get('strategy', '?')}  ·  {c.get('commits', '?')} commit(s), "
                 f"{c.get('files', '?')} file(s)",
                 f"lands     : tree {str(c.get('head_tree', ''))[:12]} — "
                 + ("the branch head's tree, NOT tested or reviewed by mokata (override)"
                    if c.get("override") else "the tree that was tested and reviewed"),
                 f"author    : {self.args.get('author', '?')}",
                 "signing   : unsigned (the gated merge runs no signing program)",
                 f"hooks     : not run — {', '.join(c.get('hooks') or []) or 'none present'} "
                 f"(this bypasses the repo's commit hooks)",
                 "lock      : the main checkout's index is locked while the merge writes files; "
                 "git commands there wait"]
        for e in c.get("evidence") or []:
            lines.append(f"evidence  : {e}")
        for u in c.get("unchecked") or []:
            lines.append(f"unchecked : {u}")
        if c.get("override"):
            lines.append(f"override  : merging WITHOUT run evidence — {c['override']}")
        if self.args.get("message") is not None:
            lines.append("message   :")
            lines += ["  " + ln for ln in str(self.args.get("message") or "").splitlines()[:12]]
        for b in self.blocked:
            lines.append(f"BLOCKED   : [{b['code']}] {b['text']}")
        return "\n".join(lines)


@dataclass
class MergeOutcome:
    """What a merge (or a recovery) did (doc 85: an `*Outcome`). `merged` only when the CAS landed
    AND the main checkout reads back M; every other state names what is true instead."""

    state: str
    message: str
    merge_id: str = ""
    facts: Dict[str, Any] = field(default_factory=dict)

    @property
    def merged(self) -> bool:
        return self.state == MERGED

    def to_dict(self) -> Dict[str, Any]:
        return {"state": self.state, "merged": self.merged, "message": self.message,
                "merge_id": self.merge_id, "facts": dict(self.facts)}


def _block(code: str, text: str, cite: str = "") -> Dict[str, str]:
    return {"code": code, "text": text, "cite": cite}


# ================================================================================ small reads
def _store(main: str):
    from .state import StateStore
    from .tdd_state import state_dir
    return StateStore(state_dir(main))


def read3(store: Any, key: str) -> Tuple[str, Any]:
    """('ok', data) | ('absent', None) | ('unreadable', None) — a damaged record is never absent."""
    try:
        if not store.exists(key):
            return "absent", None
    except OSError:
        return "unreadable", None
    data = store.read(key)
    if not isinstance(data, dict):
        return "unreadable", None
    return "ok", data


def _same(a: str, b: str) -> bool:
    """One file-system object? (aliases, case flips on a folding FS, symlinks, `a/./b`, `a//b`)."""
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        return False


def _sha(text: Any) -> str:
    return hashlib.sha256(json.dumps(text, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _ident(raw: str) -> str:
    """`Name <mail> 1700000000 +0000` -> `Name <mail>` (the date is not part of the identity)."""
    return re.sub(r"\s+\d+\s+[+-]\d{4}\s*$", "", raw.strip())


def _z(out: bytes) -> List[str]:
    return [p for p in out.decode("utf-8", "surrogateescape").split("\0") if p]


def _gitdir(git: Git, tree: str) -> Optional[str]:
    code, out = git.text(tree, "rev-parse", "--absolute-git-dir", read=True)
    return out if code == 0 and out else None


def _common_dir(git: Git, tree: str) -> Optional[str]:
    code, out = git.text(tree, "rev-parse", "--path-format=absolute", "--git-common-dir", read=True)
    return out if code == 0 and out else None


def _rev(git: Git, tree: str, ref: str) -> Optional[str]:
    code, out = git.text(tree, "rev-parse", "--verify", "-q", ref + "^{commit}", read=True)
    return out if code == 0 and _SHA.match(out) else None


def _status_clean(git: Git, tree: str, untracked: bool) -> Optional[bool]:
    code, out, _err = git.run(tree, "status", "--porcelain=v2", "-z", "--ignore-submodules=none",
                              "--untracked-files=" + ("all" if untracked else "no"), read=True)
    if code != 0:
        return None
    return not out.strip(b"\0")


def _in_progress(gitdir: str) -> List[str]:
    return [n for n in _IN_PROGRESS + ("index.lock",) if os.path.exists(os.path.join(gitdir, n))]


# ================================================================================ tree stamp
def tree_stamp(path: str, git: Optional[Git] = None) -> Dict[str, Any]:
    """Where a test run or a review happened, as git says it is: the worktree, its HEAD, whether it
    was clean (untracked files count), and the main checkout's HEAD (the base it was judged
    against). `{"error": ...}` when git cannot say — that reads `unknown` at merge time."""
    own = git is None
    try:
        g = git or Git(path).__enter__()
    except GitSafeError as exc:
        return {"error": str(exc)}
    try:
        code, top = g.text(path, "rev-parse", "--show-toplevel", read=True)
        if code != 0:
            return {"error": f"not a git worktree: {top[:200]}", "git": False}
        head = _rev(g, top, "HEAD")
        clean = _status_clean(g, top, untracked=True)
        from .repo_identity import canonical_repo_root
        try:
            main = canonical_repo_root(top)
        except (OSError, ValueError) as exc:
            return {"error": f"the main checkout could not be found: {exc}"}
        return {"worktree": os.path.realpath(top), "head": head, "clean": clean,
                "base": _rev(g, main, "HEAD"), "main": os.path.realpath(main), "at": time.time()}
    finally:
        if own:
            g.close()


# ================================================================================ the target
def _worktrees(git: Git, main: str) -> List[Dict[str, Any]]:
    code, out, _e = git.run(main, "worktree", "list", "--porcelain", "-z", read=True)
    if code != 0:
        return []
    rows: List[Dict[str, Any]] = []
    cur: Dict[str, Any] = {}
    for item in out.decode("utf-8", "surrogateescape").split("\0"):
        if not item:
            if cur:
                rows.append(cur)
                cur = {}
            continue
        k, _, v = item.partition(" ")
        cur[k] = v if v else True
    if cur:
        rows.append(cur)
    return rows


def find_target(git: Git, main: str, target: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """The LISTED linked worktree `target` names — by path (same file-system object, however it is
    spelled) or by branch — or (None, why). The main checkout is never a target."""
    rows = _worktrees(git, main)
    if not rows:
        return None, "git could not list this repository's worktrees"
    linked = rows[1:]
    hits = [r for r in linked if os.path.isdir(str(r.get("worktree", "")))
            and os.path.exists(target) and _same(str(r["worktree"]), target)]
    if not hits:
        want = target if target.startswith("refs/heads/") else "refs/heads/" + target
        hits = [r for r in linked if r.get("branch") == want]
    if rows and os.path.exists(target) and _same(str(rows[0].get("worktree", "")), target):
        return None, "that is the main checkout — the merge goes INTO it, from a session worktree"
    if len(hits) != 1:
        return None, (f"{target!r} is not a linked worktree of this repository (by path or branch)"
                      if not hits else f"{target!r} names {len(hits)} worktrees — use its path")
    return hits[0], ""


# ================================================================================ evidence
def _runs_bound(main: str, worktree: str) -> List[str]:
    from .session_worktrees import _session_run, bindings
    runs = set()
    for sid, b in bindings(main).items():
        if _same(str(b.get("path", "")), worktree):
            rid = _session_run(main, sid)
            if rid:
                runs.add(rid)
    return sorted(runs)


def override_key(common: str, worktree: str, head: str) -> str:
    return OVERRIDE_PREFIX + hashlib.sha256(
        f"{os.path.realpath(common)}\0{os.path.realpath(worktree)}\0{head}".encode()).hexdigest()[:20]


def read_override(main: str, common: str, worktree: str, head: str) -> Optional[Dict[str, Any]]:
    st, data = read3(_store(main), override_key(common, worktree, head))
    if st != "ok" or data.get("head") != head:
        return None
    return data


def evidence(main: str, run_id: str, worktree: str, head: str, base: str,
             changes: List[Tuple[str, str, str, str]]
             ) -> Tuple[List[Dict[str, str]], Dict[str, Any], List[str]]:
    """(blockers, fingerprint, card lines) for P2–P4 of `run_id` at this worktree and head (and
    P3b, the spec legs over `changes`; its NOT CHECKED lines are `fingerprint["spec_unchecked"]`
    and the card's `unchecked`)."""
    from .config import Surface
    from .run_resolver import SPEC_PREFIX
    from .tdd_state import TDD_STATE_PREFIX, from_state
    from .test_runs import PASSED, key as test_key, mapped_tests, suite_verdict, _map
    store = _store(main)
    out: List[Dict[str, str]] = []
    lines: List[str] = []
    fp: Dict[str, Any] = {"run": run_id}
    unknown = lambda what: _block("unknown-evidence", f"{what} could not be read — the evidence "  # noqa: E731
                                  "is UNKNOWN, which never passes (`mokata doctor`)", what)
    if not Surface.is_initialized(main):
        return [_block("unknown-evidence", "this repository is not initialised for mokata, so no "
                       "evidence can be read (`mokata init`)")], fp, lines
    st, spec = read3(store, SPEC_PREFIX + run_id)
    if st == "unreadable":
        return [unknown(f"the run's emitted spec ({run_id})")], fp, lines
    if st == "absent":
        return [_block("no-spec", localize_commands(f"run {run_id} has no emitted spec — nothing says what done "
                       f"means (/mokata:spec)", main))], fp, lines
    crit = spec.get("criteria")
    if not isinstance(crit, list):
        return [unknown(f"the run's spec criteria ({run_id})")], fp, lines
    acs = [c["id"] for c in crit if isinstance(c, dict) and isinstance(c.get("id"), str)]
    fp["plan_hash"] = spec.get("plan_hash")
    st, rec = read3(store, test_key(run_id))
    if st == "unreadable":
        out.append(unknown("the run's test record"))
        rec = {}
    suite = (rec or {}).get("last_suite") if isinstance((rec or {}).get("last_suite"), dict) else None
    tree = suite.get("tree") if suite and isinstance(suite.get("tree"), dict) else {}
    if st == "absent" or suite is None:
        out.append(_block("no-suite-run", "no full test run is recorded — run the suite with "
                          "mokata's runner (`mokata worktree test <worktree>` or Run suite in the "
                          "IDE)"))
    else:
        cite = f"test run at {time.strftime('%Y-%m-%d %H:%M', time.localtime(suite.get('at') or 0))}"
        fp["suite_at"] = suite.get("at")
        if suite.get("source") != "runner":
            out.append(_block("suite-not-runner", f"the last test run was {suite.get('source')!r} "
                              f"by {suite.get('actor') or '?'}, not mokata's full-suite runner — "
                              f"an attested or partial run is shown, not counted", cite))
        elif tree.get("scope") != "full":
            out.append(_block("suite-subset", "the last run was a subset of the tests, not the "
                              f"suite — run the full command: {suite.get('command') or '?'}", cite))
        elif not _same(str(tree.get("worktree") or ""), worktree):
            out.append(_block("suite-elsewhere", "the last full run was in another worktree "
                              f"({tree.get('worktree')}), not this one", cite))
        elif tree.get("head_before") != tree.get("head_after"):
            out.append(_block("suite-moved", "the branch moved DURING the last test run — what "
                              "ran is not one commit", cite))
        elif tree.get("head_after") != head:
            out.append(_block("suite-stale", f"the last full run was at "
                              f"{str(tree.get('head_after'))[:12]}, not at {head[:12]} — re-run the "
                              f"suite", cite))
        elif not (tree.get("clean_before") is True and tree.get("clean_after") is True):
            out.append(_block("suite-dirty", "the worktree had uncommitted changes during the last "
                              "run — what ran is not the commit being merged", cite))
        elif suite_verdict(suite)[0] != PASSED or suite.get("exit_code") not in (0,):
            v, said = suite_verdict(suite)
            # each verdict its own block and its own words (0.0.28 D): a cancelled or partial run
            # is never told as "FAILED", and a pre-verdict record is refused with what to do
            out.append(_block({"passed": "suite-failed", "failed": "suite-failed",
                               "cancelled": "suite-cancelled",
                               "not-all-ran": "suite-not-all-ran"}.get(v, "unknown-evidence"),
                              said if v != PASSED else
                              f"the last full test run exited {suite.get('exit_code')!r}", cite))
        else:
            lines.append(f"tests green at {head[:12]}: `{suite.get('command')}` "
                         f"({cite}, by {suite.get('actor') or '?'})")
    green: set = set()
    red: set = set()
    st_t, tdd = read3(store, TDD_STATE_PREFIX + run_id)
    if st_t == "unreadable":
        out.append(unknown("the run's TDD record"))
    elif st_t == "ok":
        try:
            red, green = from_state(tdd)
        except (TypeError, ValueError, KeyError):
            out.append(unknown("the run's TDD record"))
    owed = sorted(red - green)
    if owed:
        out.append(_block("owed-red", "still RED (recorded failing, never passing): "
                          + ", ".join(owed[:10])))
    record = {"ac_tests": _map((rec or {}).get("ac_tests")), "planned": _map((rec or {}).get("planned"))}
    unmapped = [a for a in acs if not mapped_tests(record, a)]
    unproven = [a for a in acs if mapped_tests(record, a) and not set(mapped_tests(record, a)) & green]
    if unmapped:
        out.append(_block("ac-unmapped", "no test is mapped to " + ", ".join(unmapped[:10])))
    if unproven:
        out.append(_block("ac-unproven", "no mapped test PASSED for " + ", ".join(unproven[:10])))
    if acs and not unmapped and not unproven:
        lines.append(f"{len(acs)} acceptance criteria, each with a passing test")
    # P3b — the spec legs (0.0.28 F): one record, read three-state, judged here
    out += _spec_leg(main, store, run_id, worktree, head, base, changes, fp, lines)
    # P4 — review
    try:
        from .progress_events import latest_review_verdict_event, ship_review_gate
        surface = Surface.load(main)
        gate = ship_review_gate(surface, run_id=run_id)
        ev = latest_review_verdict_event(surface, run_id=run_id) if gate.present else None
    except (OSError, ValueError, MokataError) as exc:
        out.append(unknown(f"the review verdict ({exc})"))
        return out, fp, lines
    if gate.blocks:
        out.append(_block("review-blocks", gate.message if (gate.unblock or "") in gate.message
                             else f"{gate.message} — {gate.unblock}".strip(" —")))
    else:
        data = (ev or {}).get("data") if isinstance((ev or {}).get("data"), dict) else {}
        stamp = data.get("tree") if isinstance(data.get("tree"), dict) else None
        fp["verdict_ts"] = (ev or {}).get("ts")
        if stamp is None or stamp.get("error"):
            out.append(_block("review-unstamped", localize_commands("the review verdict does not say which commit it "
                              "reviewed — the evidence is UNKNOWN; re-run review at "
                              f"{head[:12]} (/mokata:review)", main)))
        elif not _same(str(stamp.get("worktree") or ""), worktree) or stamp.get("head") != head:
            out.append(_block("review-stale", f"the review was of {str(stamp.get('head'))[:12]} in "
                              f"{stamp.get('worktree')}, not {head[:12]} here — re-review"))
        elif stamp.get("clean") is not True:
            out.append(_block("review-dirty", "the review ran on a worktree with uncommitted "
                              "changes — re-review the commit"))
        elif stamp.get("base") != base:
            out.append(_block("review-base", f"the review was against base "
                              f"{str(stamp.get('base'))[:12]}, the base is now {base[:12]} — "
                              f"re-review"))
        else:
            lines.append(f"review passed at {head[:12]}"
                         + ("" if gate.independent else " (inline two-pass, not an independent "
                                                        "reviewer)"))
    return out, fp, lines


def _spec_leg(main: str, store: Any, run_id: str, worktree: str, head: str, base: str,
              changes: List[Tuple[str, str, str, str]], fp: Dict[str, Any],
              lines: List[str]) -> List[Dict[str, str]]:
    """P3b — the spec legs' record (`merge_spec`), valid only for this worktree at `head` against
    `base`, clean before and after, over this change, this spec corpus and the decisions it read
    (by content, any age; 0.0.29 lane G). `pass` is a card line; `absent` is NOT CHECKED (allowed, ruling F-Q1, and bound into the
    approval through `fp`); `block`, `degraded`, no record, unreadable and stale each block."""
    from . import merge_spec as MSL
    fp["spec_unchecked"] = []
    redo = (f"re-run the spec legs at {head[:12]}: `mokata worktree test {worktree}` (or Run suite "
            f"in the IDE)")
    st, rec = read3(store, MSL.key(run_id))
    if st == "unreadable":
        return [_block("unknown-evidence", "the spec legs' record could not be read — the "
                       "evidence is UNKNOWN, which never passes (`mokata doctor`)", "spec leg")]
    if st == "absent":
        return [_block(SPEC_NOT_RUN, "the spec legs (spec-awareness, spec-drift) have not run on "
                       f"this change — {redo}")]
    legs = rec.get("legs")
    rows = {x.get("name"): x for x in legs if isinstance(x, dict)} if isinstance(legs, list) else {}
    if any(not isinstance(rows.get(n), dict)
           or rows[n].get("status") not in ("pass", "block", "absent")
           or not isinstance(rows[n].get("degraded"), bool) for n in MSL.LEGS):
        return [_block("unknown-evidence", "the spec legs' record does not say how each leg "
                       "ended — the evidence is UNKNOWN, which never passes (`mokata doctor`)",
                       "spec leg")]
    at = rec.get("at") if isinstance(rec.get("at"), (int, float)) else 0.0
    cite = f"spec legs at {time.strftime('%Y-%m-%d %H:%M', time.localtime(at))}"
    stale = ""
    if not _same(str(rec.get("worktree") or ""), worktree):
        stale = f"they ran in another worktree ({rec.get('worktree')}), not this one"
    elif rec.get("head_before") != rec.get("head") or rec.get("base_after") != rec.get("base"):
        stale = "the branch or the base moved WHILE they ran — what was checked is not one commit"
    elif rec.get("head") != head:
        stale = f"they ran at {str(rec.get('head'))[:12]}, not at {head[:12]}"
    elif rec.get("base") != base:
        stale = f"they ran against base {str(rec.get('base'))[:12]}, the base is now {base[:12]}"
    elif not (rec.get("clean_before") is True and rec.get("clean_after") is True):
        stale = "the worktree had uncommitted changes while they ran"
    elif rec.get("files_sha") != MSL.files_digest(changes):
        stale = "they checked a different change than the one being merged"
    elif rec.get("corpus_fp") != MSL.corpus_fp(main):
        stale = "the saved spec corpus changed since they ran"
    elif not isinstance(rec.get("decisions"), dict):
        stale = "the record does not say which decisions they read"
    if not stale:
        # 0.0.29 lane G — the decisions they read, BY CONTENT, from the same worktree's store; no
        # age bound (`review.verdict_max_age_hours` governs review only).
        try:
            moved = MSL.decisions_moved(rec["decisions"], MSL.decisions_fp(worktree))
        except Exception as exc:  # noqa: BLE001 — UNKNOWN, which never passes
            swallowed()
            return [_block("unknown-evidence", f"the decision store could not be read "
                           f"({type(exc).__name__}) — the spec legs' validity is UNKNOWN, which "
                           "never passes (`mokata doctor`)", cite)]
        if moved:
            stale = f"{moved} decision(s) recorded, changed or retired since they ran"
    if stale:
        return [_block(SPEC_STALE, f"the spec legs are stale: {stale} — {redo}", cite)]
    fp["spec_leg_at"] = at
    fp["spec_leg"] = _sha({n: rows[n] for n in MSL.LEGS})
    out: List[Dict[str, str]] = []
    for n in MSL.LEGS:
        leg = rows[n]
        summary = str(leg.get("summary") or "")
        if leg["degraded"]:
            out.append(_block(SPEC_DEGRADED, f"{n} ran on an INCOMPLETE read ({summary}) — it "
                              "compared the change with what it could read, not with the corpus; "
                              "`mokata doctor`, then re-run the spec legs", cite))
        elif leg["status"] == "block":
            out.append(_block(SPEC_BLOCKED, f"{n} blocks: {summary} — "
                              f"{leg.get('unblock') or 'see `mokata ci-check`'}", cite))
        elif leg["status"] == "absent":
            fp["spec_unchecked"].append(n)
        else:
            lines.append(f"{n} passed at {head[:12]}: {summary} ({cite})")
    return out


def _unchecked_lines(main: str, run_id: str, names: List[str]) -> List[str]:
    """The card's NOT CHECKED lines: each absent leg with what it said (it looked at nothing)."""
    from . import merge_spec as MSL
    _st, rec = read3(_store(main), MSL.key(run_id))
    said = {x.get("name"): str(x.get("summary") or "") for x in (rec or {}).get("legs") or []
            if isinstance(x, dict)}
    return [f"NOT CHECKED: {n} ({said.get(n) or 'nothing to check'})" for n in names]


# ================================================================================ the plan
def _changes(git: Git, main: str, base: str, head: str) -> Tuple[Optional[List[Tuple[str, str, str, str]]], str]:
    """[(old mode, new mode, status, path)] for base..head, no renames."""
    code, out, err = git.run(main, "diff-tree", "-r", "-z", "--raw", "--no-renames",
                             "--no-ext-diff", "--no-textconv", base, head, read=True)
    if code != 0:
        return None, err.strip()[:300]
    parts = out.decode("utf-8", "surrogateescape").split("\0")
    rows = []
    i = 0
    while i + 1 < len(parts):
        meta = parts[i]
        if not meta.startswith(":"):
            i += 1
            continue
        f = meta[1:].split()
        rows.append((f[0], f[1], f[4] if len(f) > 4 else "?", parts[i + 1]))
        i += 2
    return rows, ""


def _attr_hits(git: Git, main: str, rev: str, paths: List[str]) -> Tuple[Optional[Dict[str, List[str]]], str]:
    """{filter|merge: [driver]} that the attributes of `rev` assign to `paths` (values only)."""
    if not paths:
        return {"filter": [], "merge": []}, ""
    code, out, err = git.run(main, "check-attr", f"--source={rev}", "-z", "--stdin", "filter",
                             "merge", stdin=("\0".join(paths) + "\0").encode("utf-8", "surrogateescape"),
                             read=True)
    if code != 0:
        return None, err.strip()[:300]
    items = _z(out)
    hits: Dict[str, List[str]] = {"filter": [], "merge": []}
    for j in range(0, len(items) - 2, 3):
        attr, val = items[j + 1], items[j + 2]
        if attr in hits and val not in ("unspecified", "unset", "set", "binary", "text", "union"):
            hits[attr].append(val)
    return hits, ""


def _config(git: Git, main: str) -> Tuple[str, List[str]]:
    """(fingerprint, lines) of the effective config keys that name code (includes followed). Our
    own `-c` overrides (scope `command`) are not the repo's config and are left out — they carry
    this job's private hooks path, which differs per run."""
    code, out, _e = git.run(main, "config", "--show-origin", "--show-scope", "-z", "--get-regexp",
                            _CONFIG_KEYS, read=True)
    items = _z(out) if code == 0 else []
    kept: List[str] = []
    for j in range(0, len(items) - 2, 3):
        if items[j] != "command":
            kept += items[j:j + 3]
    return hashlib.sha256("\0".join(kept).encode("utf-8", "surrogateescape")).hexdigest(), kept


def _fold(path: str) -> str:
    from .repo_paths import fold_component
    return "/".join(fold_component(p) for p in path.split("/"))


def _unportable(path: str, main: str, longpaths: bool) -> str:
    for comp in path.split("/"):
        if _WIN_RESERVED.match(comp):
            return f"{path} (reserved name {comp!r})"
        if comp.endswith((".", " ")):
            return f"{path} (ends with a dot or space)"
        if _WIN_BAD.search(comp):
            return f"{path} (a character Windows cannot store)"
    if not longpaths and len(os.path.join(main, *path.split("/"))) >= 260:
        return f"{path} (longer than 260 characters and core.longpaths is off)"
    return ""


#: What a merge WITHOUT run evidence (the override path) has not shown, named in its message.
OVERRIDE_UNMET = ("no mokata run is bound to this branch", "no full-suite run by mokata's runner",
                  "no acceptance criterion proven by a passing test", "no review at this head",
                  "no spec-awareness or spec-drift leg at this head")
#: The override path's card line for the spec legs: never run, so never passed.
OVERRIDE_UNCHECKED = "NOT CHECKED: spec-awareness, spec-drift (override: no run is bound)"


def _evidence_line(head: str, run_id: Optional[str], blocked: List[Dict[str, str]],
                   override: Optional[Dict[str, Any]], unchecked: List[str]) -> str:
    """The message's evidence line, built from the evidence ACTUALLY present at `head` — never a
    claim the plan did not verify. A clean plan says what was verified; an override says it is one
    and names each unmet item; a blocked plan names each blocker (it cannot be proposed as is)."""
    at = f"at {head[:12]}" + (f" (run {run_id})" if run_id else "")
    if blocked:
        return (f"Gated merge by mokata {at}: NOT ready — unmet: "
                + "; ".join(f"{b['code']}" for b in blocked) + ".")
    if override is not None:
        return (f"Gated merge by mokata {at}: merged under override "
                f"{override.get('id')} by {override.get('actor')}: {override.get('reason')}. "
                f"Unmet: " + "; ".join(OVERRIDE_UNMET) + ".")
    spec = ("Spec legs: NOT CHECKED: " + ", ".join(unchecked) + " (nothing to check)."
            if unchecked else "Spec legs (spec-awareness, spec-drift): passed.")
    return f"Gated merge by mokata: tests green and review passed {at}.\n{spec}"


def _draft_message(main: str, run_id: Optional[str], branch: str, head: str,
                   blocked: List[Dict[str, str]], override: Optional[Dict[str, Any]],
                   unchecked: List[str]) -> str:
    title, acs = "", []
    if run_id:
        from .run_resolver import SPEC_PREFIX
        st, spec = read3(_store(main), SPEC_PREFIX + run_id)
        if st == "ok":
            title = str(spec.get("title") or "")
            acs = [c for c in spec.get("criteria") or [] if isinstance(c, dict)]
    short = branch[len("refs/heads/"):] if branch.startswith("refs/heads/") else branch
    lines = [f"Merge {short}" + (f": {title}" if title else "")]
    if acs:
        lines += ["", "Acceptance criteria:"]
        lines += [f"- {c.get('id')}: {str(c.get('text') or '')[:160]}" for c in acs[:30]]
    lines += ["", _evidence_line(head, run_id, blocked, override, unchecked)]
    return "\n".join(lines)


def plan_merge(root: str, target: str, strategy: str = "merge-commit",
               message: Optional[str] = None, *, git: Optional[Git] = None,
               nt: Optional[bool] = None) -> MergePlan:
    """Preview the merge of `target` (a session worktree's path or branch) into the main checkout.
    Pure: reads git and mokata's record, writes nothing."""
    if strategy not in STRATEGIES:
        raise MergeGateError(f"strategy must be one of {', '.join(STRATEGIES)}")
    from .repo_identity import canonical_repo_root
    main = canonical_repo_root(root)
    if git is None:
        try:
            with Git(main) as g:
                return plan_merge(root, target, strategy, message, git=g, nt=nt)
        except GitSafeError as exc:
            return MergePlan(False, GIT_TOO_OLD if exc.code == GIT_TOO_OLD else BLOCKED,
                             [_block(exc.code, str(exc))])
    blocked: List[Dict[str, str]] = []
    row, why = find_target(git, main, target)
    if row is None:
        return MergePlan(False, BLOCKED, [_block("not-a-worktree", why)])
    wt = str(row["worktree"])
    common = _common_dir(git, main) or ""
    branch = str(row.get("branch") or "")
    head = str(row.get("HEAD") or "")
    if not branch.startswith("refs/heads/") or not _SAFE_BRANCH.match(branch[len("refs/heads/"):]):
        return MergePlan(False, BLOCKED, [_block("unsafe-branch", "the worktree is not on a plain "
                                                 "local branch (detached, or an unusual name)")])
    code, into = git.text(main, "symbolic-ref", "-q", "HEAD", read=True)
    if code != 0 or not into.startswith("refs/heads/"):
        return MergePlan(False, BLOCKED, [_block("detached-main", "the main checkout is on a "
                                                 "detached HEAD — check out the branch to merge into")])
    base = _rev(git, main, into) or ""
    if _rev(git, wt, "HEAD") != head or _rev(git, main, branch) != head:
        return MergePlan(False, BLOCKED, [_block("head-moving", "the worktree's branch is moving "
                                                 "while it is read — try again")])
    head_tree = git.text(main, "rev-parse", head + "^{tree}", read=True)[1]
    c1, behind = git.text(main, "rev-list", "--count", f"{head}..{base}", read=True)
    c2, ahead = git.text(main, "rev-list", "--count", f"{base}..{head}", read=True)
    behind_n = int(behind) if c1 == 0 and behind.isdigit() else -1
    ahead_n = int(ahead) if c2 == 0 and ahead.isdigit() else -1
    card: Dict[str, Any] = {"worktree": wt, "branch": branch, "head": head, "into": into,
                            "base": base, "head_tree": head_tree, "commits": ahead_n,
                            "behind": behind_n}
    # P6 — base
    if behind_n != 0:
        blocked.append(_block("behind", f"{behind_n if behind_n > 0 else '?'} commit(s) landed on "
                              f"{into[len('refs/heads/'):]} since this branch — Sync (rebase onto it), "
                              f"re-run the full suite, re-review, then merge"))
    if ahead_n == 0:
        blocked.append(_block("nothing-to-merge", "the branch has no commit the base lacks"))
    # P5 — trees
    wt_gitdir, main_gitdir = _gitdir(git, wt), _gitdir(git, main)
    for name, tree, gd, untracked in (("worktree", wt, wt_gitdir, True), ("main checkout", main,
                                                                          main_gitdir, False)):
        clean = _status_clean(git, tree, untracked)
        if clean is None:
            blocked.append(_block("unknown-tree", f"the {name}'s status could not be read"))
        elif not clean:
            blocked.append(_block("dirty-worktree" if tree == wt else "dirty-main",
                                  f"the {name} has uncommitted changes" + (" (untracked files "
                                  "count)" if untracked else "") + " — commit or clean them first"))
        busy = _in_progress(gd) if gd else ["(git dir unreadable)"]
        if busy == ["index.lock"]:
            blocked.append(_block(INDEX_LOCKED, f"the {name}'s index is locked by another git "
                                  "command (index.lock) — retry when it finishes"))
        elif busy:
            blocked.append(_block("op-in-progress", f"the {name} has an operation in progress or a "
                                  f"lock: {', '.join(busy)}"))
    # the change
    changes, err = _changes(git, main, base, head)
    if changes is None:
        return MergePlan(False, BLOCKED, blocked + [_block("unknown-change", f"the change could "
                                                           f"not be listed: {err}")], card=card)
    paths = [p for _o, _n, _s, p in changes]
    card["files"] = len(paths)
    added = [p for o, _n, s, p in changes if s == "A"]
    # P7
    gitlinks = [p for o, n, _s, p in changes if "160000" in (o, n)]
    if gitlinks:
        blocked.append(_block(SUBMODULE, f"the change touches {len(gitlinks)} submodule link(s) "
                              f"({gitlinks[0]}) — the gated merge does not update submodules"))
    code, sparse = git.text(main, "config", "--type=bool", "--get", "core.sparseCheckout", read=True)
    code2, split = git.text(main, "config", "--type=bool", "--get", "core.splitIndex", read=True)
    code3, shared = git.text(main, "rev-parse", "--shared-index-path", read=True)
    if sparse == "true" or split == "true" or (code3 == 0 and shared):
        blocked.append(_block(UNSUPPORTED_INDEX, "the main checkout uses a sparse checkout or a "
                              "split index — the gated merge does not support it in 0.0.27"))
    changed = set(paths)
    code, out, _e = git.run(main, "ls-files", "-v", "-z", read=True)
    hidden = [it[2:] for it in _z(out) if len(it) > 2 and (it[0] == "S" or it[0].islower())
              and it[2:] in changed] if code == 0 else []
    if hidden:
        blocked.append(_block(HIDDEN, f"{len(hidden)} changed path(s) are marked assume-unchanged "
                              f"or skip-worktree in the main checkout ({hidden[0]}) — a checkout "
                              f"would overwrite local changes git is hiding"))
    code, out, _e = git.run(main, "ls-tree", "-r", "-z", "--name-only", "--full-tree", head, read=True)
    if code == 0:
        groups: Dict[str, List[str]] = {}
        for p in _z(out):
            groups.setdefault(_fold(p), []).append(p)
        col = [g for g in groups.values() if len(g) > 1 and changed & set(g)]
        if col:
            blocked.append(_block(CASE, f"{len(col)} group(s) of paths differ only by case or a "
                                  f"Windows-equivalent spelling ({', '.join(col[0][:3])}) — a "
                                  f"checkout on macOS/Windows would overwrite one with another"))
    base_paths = None
    for p in added:
        full = os.path.join(main, *p.split("/"))
        if os.path.lexists(full):
            parent = os.path.dirname(full)
            try:
                exact = os.path.basename(full) in os.listdir(parent)
            except OSError:
                exact = True
            if exact:
                blocked.append(_block("untracked-collision", f"{p} already exists in the main "
                                      f"checkout (untracked) — the merge would overwrite it"))
                break
            if base_paths is None:
                c0, o0, _e0 = git.run(main, "ls-tree", "-r", "-z", "--name-only", "--full-tree",
                                      base, read=True)
                base_paths = {_fold(x) for x in _z(o0)} if c0 == 0 else set()
            if _fold(p) not in base_paths or _fold(p) in {_fold(x) for x in added if x != p}:
                blocked.append(_block(CASE, f"{p} collides with an existing file that differs only "
                                      f"by case"))
                break
    is_nt = (os.name == "nt") if nt is None else nt
    if is_nt:
        _c, lp = git.text(main, "config", "--type=bool", "--get", "core.longpaths", read=True)
        bad = next((u for u in (_unportable(p, main, lp == "true") for p in added) if u), "")
        if bad:
            blocked.append(_block(UNPORTABLE, f"a path cannot exist on Windows: {bad}"))
    # code the repo could choose: attributes in M and base, config, hooks
    attrs: Dict[str, List[str]] = {"filter": [], "merge": []}
    for rev in (head, base):
        hits, err = _attr_hits(git, main, rev, paths)
        if hits is None:
            blocked.append(_block("unknown-attributes", f"the attributes of the change could not be "
                                  f"read: {err}"))
            break
        for k in attrs:
            attrs[k] = sorted(set(attrs[k]) | set(hits[k]))
    config_fp, config_items = _config(git, main)
    configured = " ".join(config_items).lower()
    flt = [d for d in attrs["filter"] if f"filter.{d.lower()}." in configured]
    drv = [d for d in attrs["merge"] if f"merge.{d.lower()}.driver" in configured]
    if flt:
        blocked.append(_block(NEEDS_FILTER, f"the change's .gitattributes apply the filter "
                              f"{', '.join(flt)} (configured in this repo) — the gated merge never "
                              f"runs repo-chosen filters; merge from your own terminal"))
    if drv:
        blocked.append(_block(NEEDS_DRIVER, f"the change's .gitattributes name the merge driver "
                              f"{', '.join(drv)} — the gated merge never runs it"))
    hooks_dir = os.path.join(common or os.path.join(main, ".git"), "hooks")
    try:
        hooks = sorted(n for n in os.listdir(hooks_dir) if not n.endswith(".sample"))
    except OSError:
        hooks = []
    card["hooks"] = hooks
    # identity
    _c1, author = git.text(main, "var", "GIT_AUTHOR_IDENT", read=True)
    _c2, committer = git.text(main, "var", "GIT_COMMITTER_IDENT", read=True)
    if _c1 != 0 or _c2 != 0 or "<" not in author:
        blocked.append(_block(NO_IDENTITY, "git has no author identity here (user.name / "
                              "user.email) — set it with `git config user.email …`; identities "
                              "set only in GIT_* environment variables are not used"))
    # P1–P4 — the run and its evidence
    runs = _runs_bound(main, wt)
    override = None
    fp: Dict[str, Any] = {}
    run_id: Optional[str] = None
    lines: List[str] = []
    if len(runs) > 1:
        blocked.append(_block("ambiguous-run", f"{len(runs)} runs are bound to this worktree "
                              f"({', '.join(runs[:3])}) — the evidence would be ambiguous"))
    elif not runs:
        override = read_override(main, common, wt, head)
        if override is None:
            blocked.append(_block("no-run", "no mokata run is bound to this worktree, so there is "
                                  "no evidence to judge. To merge anyway, file an override: "
                                  f"`mokata worktree merge-override {wt} --reason \"…\"`"))
        else:
            card["override"] = (f"{override.get('id')} by {override.get('actor')}: "
                                f"{override.get('reason')}")
            card["unchecked"] = [OVERRIDE_UNCHECKED]
    else:
        run_id = runs[0]
        ev_block, fp, lines = evidence(main, run_id, wt, head, base, changes)
        blocked += ev_block
        card["unchecked"] = _unchecked_lines(main, run_id, fp.get("spec_unchecked") or [])
    card.setdefault("unchecked", [])
    card["evidence"] = lines
    card["run"] = run_id
    msg = None if strategy == "ff" else (message if message is not None
                                          else _draft_message(main, run_id, branch, head,
                                                              blocked, override,
                                                              fp.get("spec_unchecked") or []))
    args = {"repo": os.path.realpath(common) if common else "", "worktree": os.path.realpath(wt),
            "branch": branch, "head": head, "head_tree": head_tree, "into": into, "base": base,
            "strategy": strategy, "message": msg,
            "message_sha": None if msg is None else hashlib.sha256(msg.encode("utf-8")).hexdigest(),
            "evidence": fp, "override": (override or {}).get("id"),
            "author": _ident(author), "committer": _ident(committer),
            "git": [git.exe, git.version_text], "config": config_fp,
            "attrs": _sha(attrs), "hooks": hooks}
    state = READY
    if blocked:
        named = next((b["code"] for b in blocked if b["code"] in NAMED), "")
        state = named or BLOCKED
    return MergePlan(not blocked, state, blocked, args, card)


# ================================================================================ approval
def _approval_args(args: Dict[str, Any]) -> Dict[str, Any]:
    """What the approval hashes: the plan's args minus the message text (its sha is bound)."""
    return {k: v for k, v in args.items() if k != "message"}


def propose(root: str, plan: MergePlan) -> Dict[str, Any]:
    from . import approval
    from .awaiting import APPROVE_CMD
    from .repo_identity import canonical_repo_root
    p = approval.propose(canonical_repo_root(root), tool=TOOL, args=_approval_args(plan.args),
                         run_id=APPROVAL_RUN, target=plan.args["worktree"],
                         summary=f"merge {plan.card.get('branch')} into {plan.card.get('into')} "
                                 f"({plan.args['strategy']})", preview=plan.render())
    _save_message(root, p.proposal_id, plan)
    return {"proposal_id": p.proposal_id, "command": APPROVE_CMD.format(proposal_id=p.proposal_id),
            "expires_in": p.expires_in(time.time())}


def _save_message(root: str, pid: str, plan: MergePlan) -> None:
    """What a re-call needs besides the id: the message text (only its sha is hashed), the
    strategy, and the heads the human saw — so a moved branch is NAMED, not 'content changed'."""
    from .repo_identity import canonical_repo_root
    a = plan.args
    _store(canonical_repo_root(root)).write(REQUEST_PREFIX + pid, {
        "message": a.get("message"), "strategy": a.get("strategy"), "head": a.get("head"),
        "base": a.get("base"), "into": a.get("into"), "worktree": a.get("worktree")})


def approved_request(root: str, proposal_id: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """The (worktree, strategy, message) a proposal was made for, so a re-call needs only its id."""
    from . import approval
    from .repo_identity import canonical_repo_root
    main = canonical_repo_root(root)
    p = approval.load(main, proposal_id)
    if p is None or p.tool != TOOL:
        return None, "no such merge proposal (it expired, was pruned, or is not a merge)"
    st, data = read3(_store(main), REQUEST_PREFIX + proposal_id)
    if st != "ok" or data.get("strategy") not in STRATEGIES:
        return None, "the proposal's request record is missing — propose the merge again"
    return {"worktree": p.target, "message": data.get("message"), "strategy": data["strategy"],
            "head": data.get("head"), "base": data.get("base"), "into": data.get("into")}, ""


def ready_to_run(root: str, proposal_id: str) -> Tuple[bool, str, str]:
    """(ok, code, reason) — a cheap screen before a merge job starts: the proposal is a merge, a
    human approved it (not in chat), it is unused and unexpired. Burns nothing; `run_merge` re-checks
    everything against the re-planned merge."""
    from . import approval
    from .repo_identity import canonical_repo_root
    p = approval.load(canonical_repo_root(root), proposal_id)
    if p is None or p.tool != TOOL:
        return False, approval.REFUSED_UNKNOWN, approval._REFUSAL_TEXT[approval.REFUSED_UNKNOWN]
    for code, bad in ((approval.REFUSED_USED, p.status == approval.STATUS_USED),
                      (approval.REFUSED_REJECTED, p.status == approval.STATUS_REJECTED),
                      (approval.REFUSED_EXPIRED, p.expired()),
                      (approval.REFUSED_NOT_APPROVED, p.status != approval.STATUS_APPROVED)):
        if bad:
            return False, code, approval._REFUSAL_TEXT[code]
    if p.approved_by == CHAT_ACTOR:
        return False, "chat-relayed", CHAT_REFUSAL
    return True, "", ""


CHAT_REFUSAL = ("a merge needs your approval passphrase, typed in your own terminal "
                "(`mokata approve <id>`) or the review window's masked field — an in-chat approval "
                "does not license a merge")


def _check_approval(main: str, proposal_id: str, args: Dict[str, Any]) -> Tuple[bool, str, str]:
    """(ok, code, reason) WITHOUT burning: is there a human approval of exactly this merge?"""
    from . import approval
    p = approval.load(main, proposal_id)
    code = approval._verify(p, chash=approval.content_hash(TOOL, _approval_args(args)),
                            run_id=APPROVAL_RUN, now=time.time())
    if code is not None:
        return False, code, approval._REFUSAL_TEXT.get(code, "refused")
    if p is not None and p.approved_by == CHAT_ACTOR:
        return False, "chat-relayed", CHAT_REFUSAL
    return True, "", ""


def _burn(main: str, proposal_id: str, args: Dict[str, Any],
          redeem: Optional[Callable[[Dict[str, Any]], Any]] = None) -> Tuple[bool, str, str, Any]:
    from . import approval
    if redeem is not None:
        c = redeem(_approval_args(args))
    else:
        c = approval.redeem(main, proposal_id, tool=TOOL, args=_approval_args(args),
                            run_id=APPROVAL_RUN)
    return c.granted, c.code, c.reason, c.proposal


# ================================================================================ the journal
def _journal(main: str, mid: str, **fields: Any) -> None:
    store = _store(main)
    key = JOURNAL_PREFIX + mid

    def mut(cur: Any) -> Dict[str, Any]:
        cur = dict(cur) if isinstance(cur, dict) else {}
        cur.update(fields)
        cur["merge_id"] = mid
        cur["updated"] = time.time()
        return cur
    store.update(key, mut, default=None)


def journals(root: str) -> List[Dict[str, Any]]:
    """Every merge whose journal is not `done` — what every surface shows until it is recovered."""
    from .repo_identity import canonical_repo_root
    from .tdd_state import state_dir
    main = canonical_repo_root(root)
    try:
        names = sorted(n for n in os.listdir(state_dir(main))
                       if n.startswith(JOURNAL_PREFIX) and n.endswith(".json"))
    except OSError:
        return []
    out = []
    store = _store(main)
    for n in names[:200]:
        data = store.read(n[:-len(".json")])
        if isinstance(data, dict) and data.get("phase") != "done":
            out.append(data)
    return out


def _ledger(main: str, **fields: Any) -> None:
    from . import MOKATA_DIR
    from .govern.ledger import AuditLedger
    try:
        AuditLedger.from_mokata_dir(os.path.join(main, MOKATA_DIR)).record(LEDGER_KIND, **fields)
    except OSError:
        pass                           # the merge stands; the journal still holds its facts


# ================================================================================ override
def file_override(root: str, target: str, reason: str, actor: str) -> Dict[str, Any]:
    """Record a human's evidence override for ONE worktree at ONE head. Callers gate it (a TTY
    confirmation, or a redeemed approval) — this only writes the record and the ledger line."""
    reason = (reason or "").strip()
    if len(reason) < 8:
        raise MergeGateError("an override needs a real reason (8+ characters) — it is shown on the "
                             "merge card and kept in the audit ledger")
    from .repo_identity import canonical_repo_root
    main = canonical_repo_root(root)
    with Git(main) as git:
        row, why = find_target(git, main, target)
        if row is None:
            raise MergeGateError(why)
        common = _common_dir(git, main) or ""
    wt, head = os.path.realpath(str(row["worktree"])), str(row.get("HEAD") or "")
    key = override_key(common, wt, head)
    rec = {"id": key[len(OVERRIDE_PREFIX):], "worktree": wt, "head": head,
           "repo": os.path.realpath(common), "reason": reason[:500], "actor": actor,
           "at": time.time(), "waives": "no-run"}
    _store(main).write(key, rec)
    _ledger(main, decision="override", worktree=wt, head=head, reason=reason[:500], actor=actor,
            override=rec["id"])
    return rec


def override_args(root: str, target: str, reason: str) -> Dict[str, Any]:
    from .repo_identity import canonical_repo_root
    main = canonical_repo_root(root)
    with Git(main) as git:
        row, why = find_target(git, main, target)
        if row is None:
            raise MergeGateError(why)
        common = _common_dir(git, main) or ""
    return {"repo": os.path.realpath(common), "worktree": os.path.realpath(str(row["worktree"])),
            "head": str(row.get("HEAD") or ""), "reason": (reason or "").strip()[:500]}


__all__ = ["APPROVAL_RUN", "MergeGateError", "MergeOutcome", "MergePlan", "STRATEGIES",
           "TOOL", "TOOL_OVERRIDE", "TOOL_UNLOCK", "approved_request", "evidence",
           "file_override", "find_target", "journals", "override_args", "plan_merge", "propose",
           "read3", "read_override", "ready_to_run", "tree_stamp"]
