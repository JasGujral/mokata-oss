"""The graph-freshness BASELINE and GIT readers: the fingerprint sentinels (`UNFINGERPRINTABLE`, `ABSENT`), `git_head_sha`,
`git_changed_since`, `git_untracked`, and the stale/drift judgements drawn from them (`stale_against`, `stat_unchanged`,
`baseline_drift`).

Moved out of `knowledge/freshness.py` verbatim (0.0.31 X2b, SX-9): a pure move, no behaviour change. The session ledger,
dirty set and `FreshnessController` stay in `knowledge/freshness.py`, which imports these names.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations
from ..swallow import swallowed

import os
from typing import Any, Callable, Dict, List, Optional

# 🔴 REVIEW FINDING A3 — the content-hash sentinel for a path that EXISTS and CANNOT BE HASHED
# (a `*.py` symlink to a directory, a mode-000 file). It is deliberately not a hex digest, so no real
# `file_fingerprint` can ever equal it: the moment the path becomes readable, `is_stale` says True.
# "Known and unhashable" is a THIRD state beside "indexed" and "absent" (§7g), and collapsing it into
# either of those is a forever-rebuild loop or a missed change.
UNFINGERPRINTABLE = "unfingerprintable"


# 🔴 REVIEW FINDING 3-5 — the ABSENCE TOMBSTONE. `_advance_baseline` used to POP a path that no
# longer existed, so a reconciled DELETE followed by a byte-identical RECREATE had nothing to compare
# against and no signal said the file was back (finding A5, filed at stage 14 as unfixable). A
# tombstone makes "indexed, reconciled as gone" a THIRD state beside "indexed" and "unknown" (§7g) —
# the same idiom `UNFINGERPRINTABLE` already uses one line above — and "tombstoned but now on disk"
# becomes detectable at zero added cost.
ABSENT = "absent"


def _git_dir(root: str) -> Optional[str]:
    """The git dir for `root` (a `.git` directory, or the gitdir a `.git` FILE points at for a
    linked worktree). Walks up from root. Zero-subprocess. None when not in a repo."""
    cur = os.path.abspath(root)
    while True:
        cand = os.path.join(cur, ".git")
        if os.path.isdir(cand):
            return cand
        if os.path.isfile(cand):
            try:
                with open(cand, encoding="utf-8") as fh:
                    for line in fh:
                        line = line.strip()
                        if line.startswith("gitdir:"):
                            gd = line[len("gitdir:"):].strip()
                            if not os.path.isabs(gd):
                                gd = os.path.normpath(os.path.join(cur, gd))
                            return gd
            except OSError:
                return None
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


def git_head_sha(root: str) -> Optional[str]:
    """The current commit SHA — read straight from `.git/HEAD` (+ the loose/packed ref it names).
    Zero-subprocess, cheap (a couple of small file reads). None on a non-repo / unborn branch /
    any error (degrade-clean)."""
    try:
        gitdir = _git_dir(root)
        if gitdir is None:
            return None
        with open(os.path.join(gitdir, "HEAD"), encoding="utf-8") as fh:
            head = fh.read().strip()
        if not head.startswith("ref:"):
            return head or None                 # detached HEAD: a raw SHA
        ref = head[len("ref:"):].strip()
        loose = os.path.join(gitdir, ref)
        try:
            with open(loose, encoding="utf-8") as fh:
                return fh.read().strip() or None
        except OSError:
            pass
        packed = os.path.join(gitdir, "packed-refs")
        try:
            with open(packed, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line or line.startswith("#") or line.startswith("^"):
                        continue
                    parts = line.split()
                    if len(parts) == 2 and parts[1] == ref:
                        return parts[0]
        except OSError:
            pass
        return None                              # unborn branch (no commit yet)
    except OSError:
        return None


def _default_git_run(root: str, args: List[str]):
    # ⚠ UTF-8, NAMED (0.0.21 cut, mirror run 37438013172, all three Windows legs). `text=True`
    # alone decodes with the LOCALE codec — cp1252 on Windows — while git emits paths as raw UTF-8
    # bytes under `-z`. `caf\u00e9.py` came back mojibaked (two cp1252 chars for the one UTF-8
    # e-acute): a path that names no file, so signal 2 reported a change nothing could find. `replace` keeps an undecodable byte VISIBLE as U+FFFD
    # rather than raising inside a degrade-clean reader.
    from .. import git_parse
    import subprocess   # lazy: the dirty-track hook imports this module (HOOK-BUDGET)
    p = subprocess.run(git_parse.argv(root, *args),
                       env=git_parse.env(root), cwd=root, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=10)
    return p.returncode, p.stdout


def _source_only(paths: List[str]) -> List[str]:
    """The diff narrowed to files the code graph actually indexes.

    🔴 FOUND BY THIS STAGE'S OWN TEST, and it is the more serious of the two things that test
    caught. Signal 2 hands `changed` to `_rebuild`, so ANY path git reports would rebuild the
    graph — including mokata's OWN transient state under `.mokata/temp_local/`, which
    `_reconcile` REWRITES on every pass. In a checkout where that directory is tracked (no
    `mokata init`, or a `git add -f`) the reconcile therefore sees its own writes as source
    changes and rebuilds forever, on every query, for the rest of the repo's life. A fix for a
    signal that never fired had introduced one that never stops.

    Narrowing to `languages.SOURCE_EXTENSIONS` closes that by construction rather than by
    depending on the user's `.gitignore` being right — and it is independently correct: a graph
    OF CODE has no reason to rebuild because a README, a lockfile or a JSON state file moved.
    The extension set is the one `grep_backend` already declares, so the two cannot drift.

    🔴 REVIEW FINDING A6 — THE SECOND, "DELIBERATELY REDUNDANT" `.mokata` PREFIX GUARD IS GONE, AND
    THE PARAGRAPH THAT DEFENDED IT WAS WRONG ON THE FACTS. It argued these were not two defences of
    one property — *"the extension filter is about RELEVANCE, the prefix guard is about
    SELF-REFERENCE"* — and claimed an exemption from §7f on that basis. The independent review
    measured it and the attribution was BACKWARDS:

      * the EXTENSION filter is what actually stops the self-reference loop (the offending path was
        `.mokata/temp_local/state/graph_freshness_index__*.json`, dropped on the extension test);
      * the PREFIX guard has NO REACHABLE OFFENDER: `find .mokata -type f` over ~17,700 files yields
        `lock/json/db/db-journal/log/marker/stamp/md/jsonl` and ZERO source extensions, and hooks are
        written to `repo_root()/hooks` → `.claude/`, never under `.mokata`.

    ⛔ And it was UNGRADABLE, which is §7f's whole point. Two mutants the reviewer wrote: removing
    the prefix guard → GREEN (survivor); removing the extension filter → GREEN (survivor); removing
    BOTH → RED. Neither half was gradable, only the pair — §7f's textbook signature. §7f's remedy is
    separate or delete, so the unreachable one is deleted and the one that does the work is the one
    that stays, with the mutant that grades it in this stage's batch.
    """
    from .. import languages
    return [rel for rel in paths if rel.lower().endswith(languages.SOURCE_EXTENSIONS)]


def stale_against(base: Any, root: str, rel: str) -> bool:
    """Is `rel` stale against baseline `base`? NEVER RAISES, and that is the whole reason it exists.

    🔴 REVIEW FINDING A3, SECOND ROUND — MY OWN FIRST FIX FOR A3 TRADED A FOREVER-LOOP FOR A
    FOREVER-CRASH, and the only reason the test passed is that `ensure_fresh` fails open to
    `fresh=True` on any exception (§7e, in the fix for A3).

    `KnowledgeIndex.is_stale` ends in `file_fingerprint(ab)[0] != entry.content_hash`, which OPENS
    the file. For an indexed path that cannot be read — a `*.py` symlink to a directory, a mode-000
    file — it raises `IsADirectoryError`/`PermissionError` straight out of `_reconcile`, so every
    pass after the first recorded a degrade and returned a silent `fresh=True`. Measured:
    `pass2 raw: False ['link.py']` then `IsADirectoryError` on pass 3.

    FOUR STATES, and `is_stale` is deliberately left alone because it is correct for its own callers:
      * indexed, hashable, hash moved        -> True
      * indexed, hashable, hash matches      -> False
      * indexed as UNFINGERPRINTABLE, still unhashable -> False (already reconciled; no loop)
      * indexed, now UNHASHABLE for the first time     -> True (it changed — it broke)
    An unindexed path is not this function's question; the caller decides that (§7g)."""
    entry = getattr(base, "entries", {}).get(rel)
    if entry is None:
        return False                      # unknown, not stale — the caller decides what that means
    recorded = getattr(entry, "content_hash", None)
    ab = os.path.join(root, rel)
    if not os.path.exists(ab):
        # 🔴 3-5 — a TOMBSTONED path that is still gone has already been reconciled. Without this
        # the tombstone would re-report the deletion on every pass forever, which is the loop the
        # pop was there to avoid — the tombstone has to answer BOTH halves to be an improvement.
        return recorded != ABSENT
    if recorded == ABSENT:
        return True                       # 🔴 3-5 — tombstoned and BACK. This is finding A5.
    try:
        from .index import file_fingerprint
        current = file_fingerprint(ab)[0]
    except Exception:  # noqa: BLE001 — ANY read fault means "cannot hash", not "unchanged"
        swallowed()
        return recorded != UNFINGERPRINTABLE
    return current != recorded


def stat_unchanged(base: Any, root: str, rel: str) -> bool:
    """0.0.25 K — True only when `rel`'s baseline record is a real fingerprint AND its recorded
    `(mtime, size, ctime)` all match the filesystem now: the case in which hashing it cannot change
    `stale_against`'s verdict (POSIX gives userspace no way to set ctime, so a content write always
    moves it — finding 4-1). Anything else — no record, a sentinel, no ctime on record (an index
    from before that field), a `stat` that fails, or Windows, where ctime is the creation time —
    answers False, which means "ask `stale_against`" (hash), never "unchanged". Never raises."""
    if not CTIME_CLAUSE_CATCHES_A_RESTORED_WRITE:
        return False
    entry = getattr(base, "entries", {}).get(rel)
    if entry is None:
        return False
    if getattr(entry, "content_hash", None) in (ABSENT, UNFINGERPRINTABLE):
        return False
    try:
        recorded_ctime = float(getattr(entry, "ctime", 0) or 0)
        if not recorded_ctime:
            return False
        st = os.stat(os.path.join(root, rel))
        return (st.st_mtime == float(getattr(entry, "mtime", 0))
                and st.st_size == int(getattr(entry, "size", -1))
                and st.st_ctime == recorded_ctime)
    except (OSError, TypeError, ValueError):
        return False


def baseline_drift(base: Any, root: str) -> List[str]:
    """Indexed paths whose recorded `(mtime, size)` no longer match the filesystem. STAT ONLY.

    🔴 REVIEW FINDING 3-5, AND IT OVERTURNS THIS MODULE'S OWN FILED EXCUSE. Stage 14 filed findings
    A4 (an out-of-band REVERT to a previously-indexed state) and A5 (a reconciled DELETE then a
    byte-identical RECREATE) as unfixable, on the stated grounds that *"making the baseline an
    ADDITIVE source means asking `stale_against` about every indexed path, which hashes every indexed
    file — that IS the full mtime/hash walk, 1615 ms"*. **That reasoning was wrong twice.**

      1. `IndexEntry` has persisted `mtime` AND `size` since it was written, and NOTHING EVER
         COMPARED THEM — `KnowledgeIndex.is_stale` reads only `content_hash`. An additive pass needs
         a `stat`, not a read. Measured on the same 2423-file corpus the 1615 ms figure came from:
         full hash walk **843 ms**, stat-only pass **6.7 ms**. **127x.**
      2. There is no WALK either. The persisted baseline IS the path list, so the 245 ms
         `_iter_files` traversal the cold walk pays does not apply here at all.

    So the signal the module said it could not afford costs ~7 ms and closes A4. The hash is then paid
    only on the paths that drifted — ∝ churn, which is this module's whole perf contract.

    ⚠ A drifted path is a CANDIDATE, not a verdict: `touch` moves mtime without changing content, and
    reporting that as changed would rebuild the graph for nothing. The caller confirms with
    `stale_against`, which hashes — the candidates only.

    Never raises: a path that cannot be stat'ed is reported when it is not already tombstoned, which
    is the loud direction (`stale_against` then decides what it is)."""
    out: List[str] = []
    entries = getattr(base, "entries", None) or {}
    for rel, entry in entries.items():
        recorded = getattr(entry, "content_hash", None)
        ab = os.path.join(root, rel)
        try:
            st = os.stat(ab)
        except OSError:
            if recorded != ABSENT:
                out.append(rel)                     # indexed, and gone
            continue
        if recorded == ABSENT:
            out.append(rel)                         # tombstoned, and back (finding A5)
            continue
        if recorded == UNFINGERPRINTABLE:
            out.append(rel)                         # parked as unhashable — ask again now it stats
            continue
        try:
            # 🔴 REVIEW FINDING 4-1 — THREE FIELDS, AND THE THIRD IS THE ONLY UNFORGEABLE ONE.
            # `mtime` and `size` are both settable from userspace, so a same-size write that restores
            # the mtime left both unchanged — and git's own stat cache is blind to exactly the same
            # thing, so signal 2 reported clean too. The result was a REAL content edit to a tracked,
            # indexed, non-ignored `.py` reading `fresh=True` with an EMPTY note (§7g): the same
            # representation as a genuinely clean tree. Reproduced with `os.utime` AND with a real
            # `tar -xp` of two same-length versions — which is what every vendor drop, `cp -p`,
            # `rsync --times` and `touch -r` does.
            #
            # ⭐ `st_ctime` is the inode CHANGE time and POSIX gives userspace NO way to set it, so a
            # content write always moves it. Measured on both attacks: mtime False, size False,
            # ctime True.
            #
            # ⚠ AND IT IS NOT A WINDOWS FIX. There `st_ctime` is the CREATION time and does not move
            # on a content write, so this class survives on Windows and is DISCLOSED rather than
            # claimed closed. A recorded 0.0 means an index written before this field existed — no
            # opinion, which must not read as changed (§7g).
            recorded_ctime = float(getattr(entry, "ctime", 0) or 0)
            if st.st_mtime != float(getattr(entry, "mtime", 0)) \
                    or st.st_size != int(getattr(entry, "size", -1)) \
                    or (recorded_ctime and st.st_ctime != recorded_ctime):
                out.append(rel)
        except (TypeError, ValueError):
            out.append(rel)                         # an unreadable record is a candidate, not a pass
    return sorted(out)


# WINDOWS-CTIME-IS-CREATION-TIME — the ctime clause above is a POSIX mechanism. On Windows
# `st_ctime` is the CREATION time and does not move on a content write, so a same-size write that
# restores the mtime is NOT caught there. This constant is the one place that says so; the product
# doc (docs/concepts/knowledge.md, "Known limitation (Windows)") and the Windows arm of `test_a28`
# 4_1_a are graded against it, so the disclosure cannot outlive (or under-state) the behaviour.
CTIME_CLAUSE_CATCHES_A_RESTORED_WRITE = os.name != "nt"


def _git_paths(out: str) -> List[str]:
    r"""Split a NUL-delimited git path list.

    🔴 REVIEW FINDING 4-5 — `-c core.quotePath=false` CLOSED ONE OF FOUR QUOTING CLASSES, and the
    docstring that chose it over `-z` said `-z` gave *"the same result"*. It does not. `quotePath`
    only stops git quoting NON-ASCII; git still quotes a path containing a `"`, a `\` or a control
    character, measured:

        ['"back\\\\slash.py"', 'café.py', '"new\\nline.py"', '"quo\\"te.py"']
        _source_only kept only: ['café.py']

    So 3-2's exact symptom — an edit invisible because the name git handed over ends in `"` — was
    live for three legal POSIX filename classes. `-z` closes all four, and the format change the old
    docstring was avoiding is this one function."""
    return [p for p in (out or "").split("\0") if p]


def git_changed_since(root: str, sha: str,
                      *, run: Optional[Callable[[str, List[str]], Any]] = None) -> List[str]:
    """ONE batched `git diff --name-only <sha>` — the paths that differ from `sha` (committed AND
    working-tree). Output is ∝ changed files (option-B). Degrade-clean: [] on any error."""
    if not sha:
        return []
    runner = run or _default_git_run
    try:
        rc, out = runner(root, ["diff", "--name-only", "-z", sha])
    except Exception:  # noqa: BLE001
        swallowed()
        return []
    if rc != 0:
        return []
    return _git_paths(out)          # 4-5 — NUL-delimited: every quoting class, not just non-ASCII


def git_untracked(root: str, *, run: Optional[Callable[[str, List[str]], Any]] = None) -> List[str]:
    """ONE bounded `git ls-files --others --exclude-standard` — the paths git has never been told
    about, minus everything `.gitignore` excludes.

    ⭐ Fix C (0.0.21 stage 14) and MEASURED, like its sibling: 30 ms on a 787-.py checkout, against
    5 ms for the diff. It earns that because `git diff --name-only <sha>` CANNOT report a path that
    is not in the index — so before this call a brand-new source file was invisible to signal 2, and
    (this is the part the grounding got wrong) invisible to the cold walk as well: the walk only
    reports against a PRIOR persisted baseline, and a new session has none. A new file was therefore
    seen by NO signal until someone ran `git add`, which is a large piece of "the graph degrades".

    `--exclude-standard` is what keeps this bounded on a real checkout: build trees, venvs and
    caches are gitignored and never reach `_source_only`. Degrade-clean: [] on any error, which is
    also the answer in a non-git tree."""
    runner = run or _default_git_run
    try:
        rc, out = runner(root, ["ls-files", "--others", "--exclude-standard", "-z"])
    except Exception:  # noqa: BLE001
        swallowed()
        return []
    if rc != 0:
        return []
    return _drop_python_envs(root, _git_paths(out))          # 4-5 — see `_git_paths`


def _drop_python_envs(root: str, names: List[str]) -> List[str]:
    """0.0.23 verification M4 — a venv that is NOT gitignored is untracked, so every one of its
    files came back here and the freshness check saw tens of thousands of "changed" files on every
    query (6.5 s of the amend lens at 60k files). The walker already prunes environments by marker
    (`repo_walk.is_python_env`); this applies the same rule to git's list. One stat per DIRECTORY,
    memoised, so the cost is the number of directories, not files."""
    from ..repo_walk import is_python_env
    memo: Dict[str, bool] = {}

    def in_env(rel_dir: str) -> bool:
        if not rel_dir:
            return False
        hit = memo.get(rel_dir)
        if hit is None:
            parent = rel_dir.rsplit("/", 1)[0] if "/" in rel_dir else ""
            hit = in_env(parent) or is_python_env(os.path.join(root, *rel_dir.split("/")))
            memo[rel_dir] = hit
        return hit

    return [n for n in names if not in_env(n.rsplit("/", 1)[0] if "/" in n else "")]
