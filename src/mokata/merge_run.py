"""The gated merge's EXECUTION and RECOVERY: `run_merge` (the approved, lock-held merge), its helpers, and `recover`
(the journal-driven finish or rollback after an interruption).

Moved out of `merge_gate.py` verbatim (0.0.31 X2b, SX-9): a pure move, no behaviour change. The plan, approval,
journal and evidence halves stay in `merge_gate.py`, which this module imports.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple
from . import merge_lock as ML
from .git_safe import Git, GitSafeError
from .knowledge import cancel as C
from .merge_gate import (APPROVAL_RUN, BASE_MOVED, BLOCKED, BUSY, CANCELLED, CONFLICT,
                         CONTENT_CHANGED, DIRTY, DIVERGED, EXEC_CHANGED, GIT_TOO_OLD, HEAD_MOVED,
                         INCOMPLETE, INDEX_LOCKED, JOURNAL_PREFIX, LOCK_HELD, MERGED, MergeOutcome,
                         NOT_MERGED, NO_IDENTITY, REFUSED, TOOL_UNLOCK, TREE_MISMATCH, _SHA, _burn,
                         _changes, _check_approval, _common_dir, _gitdir, _journal, _ledger, _rev,
                         _status_clean, _store, _z, approved_request, plan_merge, read3)

# ================================================================================ execute
@dataclass
class Hooks:
    """Test seams INJECTED by the caller (never an environment switch): `at(step)` is called as
    each step begins, so a test can pause, fail or race the merge at an exact point."""

    at: Callable[[str], None] = lambda step: None


def _base_lock_path(main: str, args: Dict[str, Any]) -> str:
    from .tdd_state import state_dir
    h = hashlib.sha256(f"{args.get('repo')}\0{args.get('into')}".encode()).hexdigest()[:16]
    return os.path.join(state_dir(main), f"merge_base__{h}.lock")


def _hold_base(path: str):
    """The per-base cross-process lock, waited for visibly (Cancel works while waiting). Advisory:
    it serialises mokata merges on one machine; across machines the CAS is the backstop."""
    from .oslock import LockTimeout, file_lock
    os.makedirs(os.path.dirname(path), exist_ok=True)
    while True:
        C.checkpoint()
        cm = file_lock(path, timeout=0.5)
        try:
            cm.__enter__()
        except LockTimeout:
            C.report(note="waiting for another merge into this branch to finish")
            continue
        return cm


def run_merge(root: str, proposal_id: str, *, hooks: Optional[Hooks] = None,
            seal: Optional[Callable[[], bool]] = None,
            redeem: Optional[Callable[[Dict[str, Any]], Any]] = None) -> MergeOutcome:
    """Carry out the human-approved merge `proposal_id`. `seal()` is called once, just before the
    commit point: it returns False when a Cancel already won (the merge then stops, unchanged) and
    otherwise makes the job uncancellable. Every result is a named `MergeOutcome`.

    `redeem(approval_args)` is the surface's consent path, called ONCE at s4 (after the seal, before
    the CAS) to burn the human's approval; it returns an `approval.Consent`. The MCP tool passes
    its `_consent` (mcp/consent.py) here, so an MCP merge is licensed by exactly the consent check
    every other gated MCP write uses. Default: `approval.redeem` directly (CLI/IDE)."""
    from .repo_identity import canonical_repo_root
    main = canonical_repo_root(root)
    hk = hooks or Hooks()
    req, why = approved_request(main, proposal_id)
    if req is None:
        return MergeOutcome(REFUSED, why, proposal_id)
    strategy = req["strategy"]
    ML.mark_active(proposal_id, True)
    try:
        with Git(main) as git:
            return _execute(main, proposal_id, req, strategy, git, hk, seal, redeem)
    except C.Cancelled:
        try:
            _store(main).delete(JOURNAL_PREFIX + proposal_id)
        except OSError:
            pass
        return MergeOutcome(CANCELLED, "cancelled before the commit point — nothing changed",
                            proposal_id)
    except GitSafeError as exc:
        return MergeOutcome(GIT_TOO_OLD if exc.code == GIT_TOO_OLD else EXEC_CHANGED, str(exc),
                            proposal_id)
    finally:
        ML.mark_active(proposal_id, False)


def _execute(main: str, pid: str, req: Dict[str, Any], strategy: str, git: Git, hk: Hooks,
             seal: Optional[Callable[[], bool]],
             redeem: Optional[Callable[[Dict[str, Any]], Any]] = None) -> MergeOutcome:
    C.report(done=0, total=6, unit="steps", note="waiting for the branch")
    # s1 — re-plan, compare with what was approved
    hk.at("s1")
    C.report(done=0, total=6, unit="steps", note="s1 · re-checking the evidence and both trees")
    plan = plan_merge(main, req["worktree"], strategy, req.get("message"), git=git)
    if not plan.args:
        return MergeOutcome(plan.state, plan.reason(), pid, {"blocked": plan.blocked})
    cm = _hold_base(_base_lock_path(main, plan.args))
    try:
        plan = plan_merge(main, req["worktree"], strategy, req.get("message"), git=git)
        ok, code, reason = _check_approval(main, pid, plan.args)
        if not ok:
            moved = _moved(req, plan.args)
            if moved:
                return MergeOutcome(moved[0], moved[1], pid, {"plan": plan.card})
            return MergeOutcome(REFUSED if code != approval_content_changed() else CONTENT_CHANGED,
                                reason, pid, {"code": code})
        if not plan.ok:
            only_locked = plan.blocked and all(b["code"] == INDEX_LOCKED for b in plan.blocked)
            return MergeOutcome(BUSY if only_locked else plan.state, plan.reason(), pid,
                                {"blocked": plan.blocked})
        a = plan.args
        _journal(main, pid, phase="started", main_checkout=main, worktree=a["worktree"],
                 branch=a["branch"], head=a["head"], into=a["into"], base=a["base"],
                 strategy=strategy, started=time.time(), pid=os.getpid())
        # s2 — the merged tree, objects only
        hk.at("s2")
        C.report(done=1, total=6, unit="steps", note="s2 · computing the merged tree (no files touched)")
        code, out, err = git.run(main, "merge-tree", "--write-tree", "--no-messages", a["base"],
                                 a["head"])
        tree = out.decode("utf-8", "replace").splitlines()[0].strip() if out else ""
        if code == 1:
            return _end(main, pid, CONFLICT, "the branches conflict: " + ", ".join(
                out.decode("utf-8", "replace").splitlines()[1:6]))
        if code != 0 or not tree:
            return _end(main, pid, TREE_MISMATCH, f"git could not compute the merged tree: {err[:300]}")
        if tree != a["head_tree"]:
            return _end(main, pid, TREE_MISMATCH, f"the merged tree {tree[:12]} is not the tested "
                                                  f"tree {a['head_tree'][:12]} — nothing changed")
        # s3 — the commit, objects only, unsigned
        hk.at("s3")
        C.report(done=2, total=6, unit="steps", note="s3 · writing the merge commit (objects only)")
        if strategy == "ff":
            M = a["head"]
        else:
            parents = ["-p", a["base"]] + (["-p", a["head"]] if strategy == "merge-commit" else [])
            code, M = git.text(main, "commit-tree", "--no-gpg-sign", tree, *parents, "-F", "-",
                               stdin=(a["message"] or "").encode("utf-8"))
            if code != 0 or not _SHA.match(M):
                return _end(main, pid, NO_IDENTITY if "ident" in M.lower() else BLOCKED,
                            f"git could not write the merge commit: {M[:300]}")
        _journal(main, pid, merge=M)
        # s4 — the index lock with our record; re-measure lock-free; seal; burn
        hk.at("s4")
        C.report(done=3, total=6, unit="steps", note="s4 · locking the main checkout's index")
        gitdir = _gitdir(git, main) or os.path.join(main, ".git")
        lock = ML.IndexLock(gitdir, pid)
        try:
            lock.acquire()
        except ML.LockError as exc:
            return _end(main, pid, BUSY, str(exc), keep_journal=False)
        released = landed = False
        try:
            miss = _remeasure(git, main, a, M)
            if miss:
                lock.release()
                released = True
                return _end(main, pid, miss[0], miss[1])
            if seal is not None and not seal():
                lock.release()
                released = True
                return _end(main, pid, CANCELLED, "cancelled before the commit point — nothing "
                                                  "changed", keep_journal=False)
            git.sealed = True          # past here no git call can be cancelled
            granted, code, reason, prop = _burn(main, pid, a, redeem)
            if not granted:
                lock.release()
                released = True
                return _end(main, pid, REFUSED, reason)
            # s5 — THE COMMIT POINT
            hk.at("s5")
            C.report(done=4, total=6, unit="steps", note="s5 · moving the branch (compare-and-swap)")
            txn = (f"start\nverify {a['branch']} {a['head']}\n"
                   f"update {a['into']} {M} {a['base']}\nprepare\ncommit\n")
            code, _o, err = git.run(main, "update-ref", "-m", f"mokata gated merge {pid}", "--stdin",
                                    stdin=txn.encode("utf-8"), cancellable=False)
            if code != 0:
                lock.release()
                released = True
                now_b, now_h = _rev(git, main, a["into"]), _rev(git, main, a["branch"])
                if now_h != a["head"]:
                    return _end(main, pid, HEAD_MOVED, f"the branch moved to {str(now_h)[:12]} after "
                                                       f"your approval — nothing changed")
                if now_b != a["base"]:
                    return _end(main, pid, BASE_MOVED, f"{a['into']} moved to {str(now_b)[:12]} "
                                                       f"after your approval — nothing changed")
                return _end(main, pid, BUSY, f"the branch ref was locked by another git ({err[:200]}) "
                                             f"— nothing changed; retry", keep_journal=False)
            landed = True
            _journal(main, pid, phase="ref-updated", landed=time.time())
            _ledger(main, decision="merged", proposal=pid, into=a["into"], base=a["base"],
                    head=a["head"], merge=M, strategy=strategy,
                    approved_by=getattr(prop, "approved_by", ""))
            # s6 — bring the main checkout to M
            hk.at("s6")
            C.report(done=5, total=6, unit="steps", note="s6 · writing the merged files into the "
                                                         "main checkout (cannot be cancelled)")
            done, why = _checkout(git, main, gitdir, a["base"], M, lock, hk, a["into"])
            if not done:
                lock.keep()
                released = True
                _journal(main, pid, phase="checkout-incomplete", problem=why)
                return MergeOutcome(INCOMPLETE, (
                    f"MERGED — {a['into']} is now {M[:12]} — but the main checkout could not be "
                    f"brought to it: {why}. The index stays LOCKED so no git command there can "
                    f"undo the merge by accident. Fix the cause, then Recover "
                    f"(`mokata worktree merge --recover {pid}`)."), pid, {"merge": M})
            released = True
            ok_b = _rev(git, main, a["into"]) == M
            c_idx, _o2, _e2 = git.run(main, "diff-index", "--cached", "--quiet", M, read=True)
            if not ok_b or c_idx != 0:
                _journal(main, pid, phase="diverged")
                return MergeOutcome(DIVERGED, "the merge landed but the main checkout does not read "
                                              "back the merged commit — run Recover to see what is "
                                              "true", pid, {"merge": M})
            _journal(main, pid, phase="done", finished=time.time())
            C.report(done=6, total=6, unit="steps", note="merged")
            return MergeOutcome(MERGED, f"merged {a['branch'][11:]} into {a['into'][11:]} as "
                                        f"{M[:12]} ({strategy}). Undo while it is the tip: "
                                        f"`git update-ref {a['into']} {a['base']} {M}`; otherwise "
                                        f"`git revert {'-m 1 ' if strategy == 'merge-commit' else ''}"
                                        f"{M[:12]}`. The worktree is kept — "
                                        f"delete it separately.", pid,
                                {"merge": M, "into": a["into"], "base": a["base"]})
        finally:
            if not released:
                # an exception mid-step (a Cancel before the seal, a bug): before the commit point
                # nothing changed, so the lock goes; after it, the guard is never dropped silently
                (lock.keep if landed else lock.release)()
    finally:
        cm.__exit__(None, None, None)


def approval_content_changed() -> str:
    from .approval import REFUSED_CONTENT_CHANGED
    return REFUSED_CONTENT_CHANGED


def _moved(req: Dict[str, Any], args: Dict[str, Any]) -> Optional[Tuple[str, str]]:
    """When the approval no longer matches: which BRANCH moved since the human saw it, by name."""
    if req.get("head") and args.get("head") != req["head"]:
        return HEAD_MOVED, (f"the branch moved from {str(req['head'])[:12]} to "
                            f"{str(args.get('head'))[:12]} after your approval — nothing changed; "
                            f"re-test, re-review, approve again")
    if req.get("base") and args.get("base") != req["base"]:
        return BASE_MOVED, (f"{req.get('into')} moved from {str(req['base'])[:12]} to "
                            f"{str(args.get('base'))[:12]} after your approval — nothing changed")
    return None


def _end(main: str, pid: str, state: str, message: str, keep_journal: bool = True) -> MergeOutcome:
    if keep_journal:
        _journal(main, pid, phase="done", result=state, finished=time.time())
    else:
        try:
            _store(main).delete(JOURNAL_PREFIX + pid)
        except OSError:
            pass
    return MergeOutcome(state, message, pid)


def _remeasure(git: Git, main: str, a: Dict[str, Any], M: str) -> Optional[Tuple[str, str]]:
    """s4, UNDER our index lock, lock-free reads only (`diff-index --cached`, `status` with
    optional locks off) — never `write-tree` or a refresh, which would contend with our lock."""
    code, into = git.text(main, "symbolic-ref", "-q", "HEAD", read=True)
    if code != 0 or into != a["into"]:
        return BASE_MOVED, f"the main checkout is no longer on {a['into']} — nothing changed"
    now = _rev(git, main, a["into"])
    if now != a["base"]:
        return BASE_MOVED, (f"{a['into']} moved to {str(now)[:12]} after your approval — nothing "
                            f"changed; sync, re-test, re-review")
    if _rev(git, main, a["branch"]) != a["head"]:
        return HEAD_MOVED, "the worktree's branch moved after your approval — nothing changed"
    c, _o, _e = git.run(main, "diff-index", "--cached", "--quiet", a["base"], read=True)
    if c != 0:
        return DIRTY, "the main checkout's index has staged changes — nothing changed"
    clean = _status_clean(git, main, untracked=False)
    if clean is not True:
        return DIRTY, "the main checkout has uncommitted changes — nothing changed"
    _rows, _ = _changes(git, main, a["base"], a["head"])
    for _o, _n, s, p in (_rows or []):
        if s == "A" and os.path.lexists(os.path.join(main, *p.split("/"))):
            return DIRTY, f"{p} now exists in the main checkout — nothing changed"
    return None


def _head_on(git: Git, main: str, into: str, M: str) -> str:
    """"" when the main checkout's HEAD is still the branch the merge moved (symbolic ref) AND that
    branch is M; otherwise the honest reason. The CAS (s5) binds the BRANCH, not HEAD: a
    `git switch` / `symbolic-ref HEAD` between s4 and s6 would make s6 write M's files onto ANOTHER
    branch's checkout and still read back "merged". Checked immediately before any file is written."""
    code, sym = git.text(main, "symbolic-ref", "-q", "HEAD", read=True)
    if code != 0 or sym != into:
        return (f"the main checkout's HEAD moved to {(sym if code == 0 else 'a detached commit')!r} "
                f"after the branch was moved — no file was written there. Switch it back to {into} "
                f"(`git switch {into[11:] if into.startswith('refs/heads/') else into}`)")
    now = _rev(git, main, "HEAD")
    if now != M:
        return (f"{into} is {str(now)[:12]}, not the merge {M[:12]}, at checkout time — no file was "
                f"written")
    return ""


def _checkout(git: Git, main: str, gitdir: str, base: str, M: str, lock: "ML.IndexLock",
              hk: Hooks, into: str) -> Tuple[bool, str]:
    """s6: the files and the index to M through a temp index; the lock is committed onto
    `.git/index` only when that succeeded. (False, why) leaves the lock held. HEAD (symbolic ref
    and target) is re-checked first: a checkout onto a branch the merge did not move is refused."""
    moved = _head_on(git, main, into, M)
    if moved:
        return False, moved
    tmp = os.path.join(gitdir, f"mokata-merge-{lock.merge_id}.index")
    try:
        with open(os.path.join(gitdir, "index"), "rb") as src, open(tmp, "wb") as dst:
            dst.write(src.read())
    except OSError as exc:
        return False, f"the index could not be copied ({exc})"
    try:
        hk.at("s6-read-tree")
        code, _o, err = git.run(main, "read-tree", "-m", "-u", base, M,
                                env={"GIT_INDEX_FILE": tmp}, cancellable=False)
        if code != 0:
            return False, f"git read-tree failed: {err.strip()[:300]}"
        hk.at("s6-commit")
        lock.commit_index(tmp)
        return True, ""
    except (ML.LockError, OSError) as exc:
        return False, f"the merged files or index could not be written ({exc})"
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


# ================================================================================ recover
#: The Recover help every surface repeats (CLI `--recover`, the lock message, the IDE row, the docs):
#: after a hard crash MID-COMMIT the lock holds index bytes, and a human who deletes it by hand
#: leaves the branch AT the merged commit while the index still reads the base - so a plain
#: `git commit` there would REVERT the merge. The right step is Recover, which decides from git.
HAND_DELETED_LOCK_HELP = ML.HAND_DELETED_LOCK_HELP


def recover(root: str, merge_id: str, *, unlock_proposal: str = "",
            hooks: Optional[Hooks] = None) -> MergeOutcome:
    """Decide from git truth what an interrupted merge left, and finish or report it. Never acts on
    a lock that is not provably ours and dead; removing ours needs its own approval (`TOOL_UNLOCK`)."""
    from .repo_identity import canonical_repo_root
    main = canonical_repo_root(root)
    st, j = read3(_store(main), JOURNAL_PREFIX + merge_id)
    if st != "ok":
        return MergeOutcome(REFUSED, f"no journal for merge {merge_id} ({st})", merge_id)
    if ML.is_active(merge_id):
        return MergeOutcome(BUSY, "that merge is still running in this process", merge_id)
    try:
        with Git(main) as git:
            cm = _hold_base(_base_lock_path(main, {"repo": _common_dir(git, main) and
                                                    os.path.realpath(_common_dir(git, main) or ""),
                                                    "into": j.get("into")}))
            try:
                return _recover(main, merge_id, j, git, unlock_proposal, hooks or Hooks())
            finally:
                cm.__exit__(None, None, None)
    except GitSafeError as exc:
        return MergeOutcome(EXEC_CHANGED, str(exc), merge_id)


def _recover(main: str, mid: str, j: Dict[str, Any], git: Git, unlock_pid: str,
             hk: Hooks) -> MergeOutcome:
    gitdir = _gitdir(git, main) or os.path.join(main, ".git")
    into, base, M = j.get("into", ""), j.get("base", ""), j.get("merge", "")
    B = _rev(git, main, into) if into else None
    lockp = ML.lock_path(gitdir)
    facts = {"into": into, "branch_now": B, "base": base, "merge": M}
    if os.path.lexists(lockp):
        rec, why = ML.read_record(lockp)
        if rec is None:
            return MergeOutcome(LOCK_HELD, f"`.git/index.lock` exists and is NOT mokata's ({why}) — "
                                           f"it is never touched. Close the git process holding it, "
                                           f"then Recover again. "
                                           + HAND_DELETED_LOCK_HELP.replace("<merge-id>", mid),
                                mid, facts)
        ok, why = ML.stale_verdict(lockp, rec)
        if not ok:
            return MergeOutcome(LOCK_HELD, f"the index lock is mokata's but cannot be removed: {why}. "
                                           + HAND_DELETED_LOCK_HELP.replace("<merge-id>", mid),
                                mid, facts)
        sha = ML.lock_sha(gitdir) or ""
        args = {"gitdir": os.path.realpath(gitdir), "lock_sha": sha, "merge": mid}
        if not unlock_pid:
            from . import approval
            from .awaiting import APPROVE_CMD
            p = approval.propose(main, tool=TOOL_UNLOCK, args=args, run_id=APPROVAL_RUN,
                                 target=lockp, summary=f"remove mokata's stale index lock (merge {mid})",
                                 preview=f"lock   : {lockp}\nowner  : {rec}\nverdict: {why}\n"
                                         f"branch : {into} is {str(B)[:12]} (base {base[:12]}, "
                                         f"merge {M[:12]})")
            facts.update(proposal_id=p.proposal_id,
                         command=APPROVE_CMD.format(proposal_id=p.proposal_id))
            return MergeOutcome(LOCK_HELD, f"the index lock is mokata's and stale ({why}). Approve "
                                           f"its removal: {facts['command']}, then Recover with it",
                                mid, facts)
        from . import approval
        c = approval.redeem(main, unlock_pid, tool=TOOL_UNLOCK, args=args, run_id=APPROVAL_RUN)
        if not c.granted:
            return MergeOutcome(REFUSED, c.reason, mid, facts)
        removed, why = ML.remove_stale(gitdir, sha)
        _ledger(main, decision="unlocked", merge=mid, removed=removed, why=why)
        if not removed:
            return MergeOutcome(LOCK_HELD, f"not removed: {why}", mid, facts)
    if B == base:
        _journal(main, mid, phase="done", result=NOT_MERGED, finished=time.time())
        return MergeOutcome(NOT_MERGED, f"the merge did NOT land: {into} is still {base[:12]}. "
                                        f"Nothing else was changed.", mid, facts)
    if not M or B != M:
        return MergeOutcome(DIVERGED, f"{into} is {str(B)[:12]} — neither the base {base[:12]} nor "
                                      f"the merge {M[:12]}. Nothing was touched; look at "
                                      f"`git log {into}` and `git status`", mid, facts)
    # B == M: the merge landed. Finish the checkout from what is on disk.
    lock = ML.IndexLock(gitdir, mid)
    try:
        lock.acquire()
    except ML.LockError as exc:
        return MergeOutcome(BUSY, str(exc), mid, facts)
    keep = True
    try:
        moved = _head_on(git, main, into, M)
        if moved:
            _journal(main, mid, phase="checkout-incomplete", problem=moved)
            return MergeOutcome(INCOMPLETE, f"MERGED, but the checkout cannot be finished: {moved}. "
                                            f"The index stays locked; Recover again", mid, facts)
        done, why, kept = _finish(git, main, gitdir, base, M, lock)
        if not done:
            _journal(main, mid, phase="checkout-incomplete", problem=why)
            return MergeOutcome(INCOMPLETE, f"MERGED, the checkout still could not finish: {why}. "
                                            f"The index stays locked; Recover again", mid, facts)
        keep = False
        _journal(main, mid, phase="done", result=MERGED, finished=time.time())
        _ledger(main, decision="recovered", merge=mid, kept=len(kept))
        note = (f" Your edits in {len(kept)} file(s) were kept as unstaged changes "
                f"({', '.join(kept[:5])})." if kept else "")
        return MergeOutcome(MERGED, f"merged: {into} is {M[:12]} and the main checkout now reads "
                                    f"it.{note}", mid, dict(facts, kept=kept))
    finally:
        if keep:
            lock.keep()


def _blob_of(git: Git, main: str, path: str) -> Optional[str]:
    full = os.path.join(main, *path.split("/"))
    if not os.path.lexists(full):
        return None
    code, out = git.text(main, "hash-object", "--", path, read=True)
    return out if code == 0 else "?"


def _finish(git: Git, main: str, gitdir: str, base: str, M: str, lock: "ML.IndexLock"
            ) -> Tuple[bool, str, List[str]]:
    """Bring the files of the change to M, never overwriting a file that is neither the base's nor
    M's version (it is kept, as an unstaged change); then the index to M."""
    rows, err = _changes(git, main, base, M)
    if rows is None:
        return False, err, []
    want_m, want_b = {}, {}
    for spec in ("M", "B"):
        rev = M if spec == "M" else base
        code, out, _e = git.run(main, "ls-tree", "-r", "-z", "--full-tree", rev, "--",
                                *[p for _o, _n, _s, p in rows], read=True)
        for item in _z(out):
            meta, _, path = item.partition("\t")
            (want_m if spec == "M" else want_b)[path] = meta.split()[2]
    write, remove, kept = [], [], []
    for _o, _n, _s, p in rows:
        now = _blob_of(git, main, p)
        if now == want_m.get(p):
            continue
        if now == want_b.get(p):
            (write if p in want_m else remove).append(p)
        else:
            kept.append(p)
    tmp = os.path.join(gitdir, f"mokata-merge-{lock.merge_id}.index")
    try:
        env = {"GIT_INDEX_FILE": tmp}
        code, _o, err = git.run(main, "read-tree", M, env=env, cancellable=False)
        if code != 0:
            return False, f"read-tree failed: {err[:300]}", kept
        if write:
            code, _o, err = git.run(main, "checkout-index", "-f", "-z", "--stdin", env=env,
                                    stdin=("\0".join(write) + "\0").encode("utf-8", "surrogateescape"),
                                    cancellable=False)
            if code != 0:
                return False, f"checkout-index failed: {err[:300]}", kept
        for p in remove:
            try:
                os.unlink(os.path.join(main, *p.split("/")))
            except FileNotFoundError:
                pass
            except OSError as exc:
                return False, f"{p} could not be removed ({exc})", kept
        git.run(main, "update-index", "-q", "--refresh", env=env, cancellable=False)
        try:
            lock.commit_index(tmp)
        except (ML.LockError, OSError) as exc:
            return False, f"the index could not be committed ({exc})", kept
        return True, "", kept
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
