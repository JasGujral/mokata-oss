"""The proof trace's vocabulary and its test resolution: the state/coverage/TDD words the page and P46 switch on, the
trace builder (`_Build`), the test locator (`_Locator`) and the rule that only a FULL test id proves.

Moved out of `ide/proof.py` verbatim (0.0.31 X2b, SX-9): a pure move, no behaviour change. The trace itself, its
change set, ledger and paging stay in `ide/proof.py`, which imports these names.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple
from ..knowledge.cancel import checkpoint
from . import diffs as D
from . import nav
from ..test_ids import (OUTSIDE, TARGET_STATES, UNRESOLVED, fs_folds_case, normalise_path,
                        py_test_defs, raw_path_of, same_target, stamp_of, stamp_target,
                        test_key_of, test_label_of, test_name_of, test_param_of, test_path_of,
                        test_qualifier_of)

# --- vocabulary (the page and P46 switch on these words; the contract lists them) -------------
AC_PROVEN, AC_GREEN_NOT_TDD, AC_RED, AC_UNRUN, AC_UNTESTED, AC_AMBIGUOUS = (
    "proven", "green-not-tdd", "red", "unrun", "untested", "ambiguous")
TDD_PROVEN, TDD_GREEN_ONLY, TDD_RED, TDD_UNRECORDED = ("proven", "green-only", "red", "unrecorded")
#: a test node's STATE in the tree: present (located, or its file exists), deleted (the record
#: names a test the tree no longer holds), ambiguous (a bare name several tests answer to),
#: unlocated (could not be looked for — a foreign head). Only `present` can prove.
STATE_PRESENT, STATE_DELETED, STATE_AMBIGUOUS, STATE_UNLOCATED, STATE_UNPARSED, STATE_IGNORED = (
    "present", "deleted", "ambiguous", "unlocated", "unparsed", "ignored")
NON_PROVING = frozenset({STATE_DELETED, STATE_AMBIGUOUS, STATE_UNLOCATED, STATE_UNPARSED,
                         STATE_IGNORED})
COV_COVERED, COV_UNTESTED, COV_UNKNOWN, COV_PENDING, COV_TEST = (
    "covered", "untested", "unknown", "pending", "test")


EDGE_AC_TEST, EDGE_TEST_CODE, EDGE_AC_CODE = ("tested-by", "exercises", "anchors")


def tdd_verdict(test_id: str, red: Set[str], green: Set[str],
                history: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """The TDD proof of ONE recorded test id. With timestamps (the test record's per-test history)
    the ORDER decides: the test's state is its LATEST outcome, and "proven" means it was recorded
    RED first, GREEN after that (`red_at < green_at`), and its latest run is green. With the phase
    sets alone (a record from before timed history) membership decides, and `basis: "sets"` says
    so. ONE id, its own history only — a test with several ids is judged by `node_verdict`."""
    test_ids = [test_id] if test_id else []
    timed = [history[i] for i in test_ids if history.get(i)]
    if timed:
        latest = max(timed, key=lambda h: (h.get("last_at") or 0.0))
        reds = [h["red_at"] for h in timed if h.get("red_at") is not None]
        red_at = min(reds) if reds else None
        greens = [h["green_at"] for h in timed
                  if h.get("green_at") is not None and red_at is not None and h["green_at"] > red_at]
        green_at = min(greens) if greens else None
        firsts = [h.get("first") for h in timed if h.get("first")]
        test_first = ("red" in firsts) if firsts else None     # None: unknown (older record)
        last = latest.get("last")
        if last == "red":
            tdd = TDD_RED
        elif (red_at is not None and green_at is not None and red_at < green_at
              and test_first is not False):
            tdd = TDD_PROVEN
        else:
            tdd = TDD_GREEN_ONLY
        return {"tdd": tdd, "red_at": red_at, "green_at": green_at, "last": last,
                "last_at": latest.get("last_at"), "basis": "timed"}
    # No timestamps: a record written before the timed history existed (the user's own `.mokata/`
    # data — kept, never discarded). Membership alone decides, and `basis: "sets"` says so.
    ids = set(test_ids)
    if ids & red and ids & green:
        tdd = TDD_PROVEN
    elif ids & red:
        tdd = TDD_RED
    elif ids & green:
        tdd = TDD_GREEN_ONLY
    else:
        tdd = TDD_UNRECORDED
    return {"tdd": tdd, "red_at": None, "green_at": None, "last": None, "last_at": None,
            "basis": "sets" if tdd != TDD_UNRECORDED else "none"}


# the id parsing and the AST locator live in `mokata.test_ids` (the record path uses them too)
_PARAM = re.compile(r"\[.*\]$")


def _code_id(path: str, name: str) -> str:
    return f"code:{path}#{name}"


def _ac_id(ac: str) -> str:
    return f"ac:{ac}"


class _Build:
    """One trace under construction (the mutable middle of `trace`)."""

    def __init__(self) -> None:
        self.acs: Dict[str, Dict[str, Any]] = {}
        self.tests: Dict[str, Dict[str, Any]] = {}
        self.code: Dict[str, Dict[str, Any]] = {}
        self.edges: Dict[Tuple[str, str, str], Dict[str, Any]] = {}

    def edge(self, src: str, dst: str, kind: str, basis: str, site: str = "") -> None:
        key = (src, dst, kind)
        if key not in self.edges:
            self.edges[key] = {"source": src, "target": dst, "kind": kind, "basis": basis,
                               "site": site}

    def test(self, nid: str, **attrs: Any) -> Dict[str, Any]:
        t = self.tests.get(nid)
        if t is None:
            t = self.tests[nid] = {"id": nid, "label": "", "path": "", "line": 0, "symbol": "",
                                   "located": False, "changed": False, "recorded_ids": [],
                                   "acs": [], "code": [], "tdd": TDD_UNRECORDED, "ambiguous": [],
                                   "state": STATE_PRESENT, "reason": "", "params": [],
                                   "qualifier": "", "tdd_note": "", "qualified_from": []}
        for k, v in attrs.items():
            if v or k not in t:
                t[k] = v
        return t


def _head_text(root: str, head: str, rel: str) -> Optional[str]:
    """The file as it is AT `head`, None when it is not there or is too large to read
    (`D.show_text`: the size is asked first — 0.0.32 H7b, ST-11)."""
    return D.show_text(root, head, rel)


def _at_head(root: str, head: str, rel: str) -> bool:
    """Whether `rel` exists AT `head` — `git cat-file -s`, never a read of the blob (ST-11)."""
    return D.blob_size(root, head, rel) is not None


def status_paths(root: str) -> Dict[str, str]:
    """`{path: untracked|ignored|modified|deleted}` for every path `git status` lists (tracked
    changes, untracked AND ignored files — G3: a gitignored test the walk crosses must be seen;
    a rename's old path is `deleted` — G6) — the ONLY working-tree facts a coverage claim may be
    checked against; its size is the tree's dirtiness, never a walk of the repository."""
    code, out = D._git(root, "status", "--porcelain", "--untracked-files=all",
                       "--ignored=matching", "-z")
    if code != 0:
        return {}
    out_paths: Dict[str, str] = {}
    fields = out.split("\0")
    i = 0
    while i < len(fields):
        entry = fields[i]
        i += 1
        if len(entry) < 4:
            continue
        xy, rel = entry[:2], entry[3:]                 # git spells paths with `/`
        if xy == "!!":
            out_paths[rel] = "ignored"
        elif xy == "??":
            out_paths[rel] = "untracked"
        elif "D" in xy:
            out_paths[rel] = "deleted"
        else:
            out_paths[rel] = "modified"
        if "R" in xy or "C" in xy:
            # with -z a rename / copy carries the OLD path as its own NUL field next
            if i < len(fields) and fields[i]:
                old = fields[i]
                if "R" in xy:
                    out_paths[old] = "deleted"
            i += 1
    return out_paths


#: the files whose directory a pytest run takes as its rootdir
_ROOTDIR_FILES = ("pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg")


class _Locator:
    """Where a recorded test id's definition IS, in the tree being judged — asked only for the
    files the record's ids NAME (bounded by the record, cached per file): git's word on the file
    (tracked / untracked / ignored / absent) and the file's own AST. Never a repo walk."""

    def __init__(self, root: str, layer_root: str, head: str = "",
                 files: Sequence[Dict[str, Any]] = ()) -> None:
        self.root, self.layer_root, self.head = root, layer_root, head
        self._py: Dict[str, Optional[Dict[str, Any]]] = {}
        self._flat: Dict[str, Optional[Dict[str, int]]] = {}
        self._tracked: Dict[str, str] = {}
        self._files = list(files)
        self._removed: Optional[Set[Tuple[str, str]]] = None
        self._gone: Optional[Set[str]] = None
        self._ic: Optional[bool] = None
        self._canon: Dict[str, str] = {}
        self._roots: Optional[List[str]] = None
        self._where: Dict[str, Tuple[str, List[str]]] = {}
        self._targets: Dict[str, str] = {}
        self._links: Dict[str, str] = {}

    # -- ONE path per file (J1, J5): case-folded where the filesystem folds case, and the pytest
    #    rootdir a rootdir-relative id was written against ----------------------------------------
    def ignorecase(self) -> bool:
        """Whether this filesystem folds case — PROBED (`test_ids.fs_folds_case`: the repo's
        `.git` stat-ed under a flipped case), never read from git's `core.ignorecase`, which a
        repo can set either way (K3). `Tests/x.py` IS `tests/x.py` there, and only there."""
        if self._ic is None:
            self._ic = fs_folds_case(self.layer_root) or fs_folds_case(self.root)
        return self._ic

    def _ls(self, *specs: str) -> List[str]:
        code, out = D._git(self.root, "ls-files", "-z", "--", *specs)
        return [x for x in out.split("\0") if x] if code == 0 else []

    def canon(self, rel: str) -> str:
        """The ONE spelling of the file `rel` names: case-folded where the filesystem folds case
        (`_case`), then every symlink resolved (`_real`: `tests/alias.py -> test_w.py` and
        `tlink -> tests` are `tests/test_w.py` — L1). Cached per path: bounded by the ids."""
        if rel in self._canon:
            return self._canon[rel]
        # at `head` a link is NEVER resolved — not on disk (which is not `head`), not in the tree
        # (0.0.28 E2, refute M6): a path with a link component is `unlocated` (`link_at_head`)
        self._canon[rel] = self._case(rel) if self.head else self._real(self._case(rel))
        return self._canon[rel]

    # -- 0.0.28 E2: the target a recorded outcome is bound to ------------------------------------
    def target(self, rel: str) -> str:
        """The file `rel` (a path as typed) opens NOW, as `test_ids.stamp_target` says — the SAME
        function the writer ran. At `head`: a path with a link component is `UNRESOLVED`; any other
        path is itself, spelled as `head` holds it. Cached per path (bounded by the ids)."""
        if rel not in self._targets:
            checkpoint()
            if not self.head:
                self._targets[rel] = stamp_target(self.layer_root, rel)
            else:
                norm = normalise_path(rel)
                if norm.startswith("/") or ".." in norm.split("/") or ".." in rel.split("/"):
                    self._targets[rel] = UNRESOLVED
                else:
                    c = self._case(norm)
                    self._targets[rel] = UNRESOLVED if self.link_at_head(c) else c
        return self._targets[rel]

    def link_at_head(self, rel: str) -> str:
        """The first component of `rel` that is a SYMLINK (mode 120000) in `head`'s tree, "" when
        none is. One `git ls-tree` over the path's prefixes; cached per path."""
        if not self.head or not rel:
            return ""
        if rel not in self._links:
            parts = rel.split("/")
            prefixes = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]
            code, out = D._git(self.root, "ls-tree", "-z", "--end-of-options", self.head,
                               "--", *prefixes)
            links = set()
            for entry in (out.split("\0") if code == 0 else ()):
                meta, _tab, name = entry.partition("\t")
                if meta.startswith("120000 "):
                    links.add(name)
            self._links[rel] = next((p for p in prefixes if p in links), "")
        return self._links[rel]

    def _real(self, rel: str) -> str:
        """`rel` with every symlink on it resolved, as a repo-relative name — when the real file
        is inside the repo. A link that leaves the repo keeps its spelling (and locates nothing a
        test can be proven by: its text is not the repo's)."""
        if not rel or rel.startswith("/") or ".." in rel.split("/"):
            return rel
        from ..fs_identity import disk_rel
        base = os.path.realpath(self.layer_root)
        try:
            got = disk_rel(base, os.path.join(base, *rel.split("/")))   # ALLOW side: identity (H3)
        except (OSError, ValueError):
            got = None
        if got is None or got[1] or not got[0]:
            return rel                           # outside, dangling, or the root itself
        name = "/".join(got[0])
        return rel if name == rel else self._case(name)

    def _case(self, rel: str) -> str:
        """The spelling the tree HOLDS on a case-folding filesystem — the tracked (or, live,
        on-disk) name whose case differs only; `rel` itself otherwise."""
        if not rel or not self.ignorecase() or rel.startswith("/") or ".." in rel.split("/"):
            return rel
        checkpoint()
        hit = ""
        if self.head:
            hit = self._canon_at_head(rel)
        else:
            names = self._ls(":(icase,literal)" + rel)
            hit = rel if rel in names else (names[0] if len(names) == 1 else "")
            if not hit:
                hit = self._canon_on_disk(rel)
        return hit or rel

    @staticmethod
    def _fold(names: Iterable[str], comp: str) -> str:
        names = list(names)
        if comp in names:
            return comp
        m = [n for n in names if n.casefold() == comp.casefold()]
        return m[0] if len(m) == 1 else ""

    def _canon_on_disk(self, rel: str) -> str:
        cur, parts = self.layer_root, []
        for comp in rel.split("/"):
            try:
                hit = self._fold(os.listdir(cur), comp)
            except OSError:
                return ""
            if not hit:
                return ""
            parts.append(hit)
            cur = os.path.join(cur, hit)
        return "/".join(parts)

    def _canon_at_head(self, rel: str) -> str:
        parts: List[str] = []
        for comp in rel.split("/"):
            code, out = D._git(self.root, "ls-tree", "-z", "--name-only",
                               f"{self.head}:{'/'.join(parts)}")
            hit = self._fold((x for x in out.split("\0") if x), comp) if code == 0 else ""
            if not hit:
                return ""
            parts.append(hit)
        return "/".join(parts)

    def rootdirs(self) -> List[str]:
        """The directories a pytest run can take as its ROOTDIR besides the repo root: every
        tracked directory holding a pytest.ini / pyproject.toml / tox.ini / setup.cfg — one
        pathspec query of git's index, not a walk of the filesystem."""
        if self._roots is None:
            found = self._ls(*(f":(glob)**/{n}" for n in _ROOTDIR_FILES))
            self._roots = sorted({f.rpartition("/")[0] for f in found} - {""})
        return self._roots

    def _held(self, rel: str) -> bool:
        if self.head and self.link_at_head(rel):
            return False                 # a committed link is never a candidate at head (E2)
        return self.exists(rel) or self.tracked(rel) == "tracked"

    def locate(self, rel: str) -> Tuple[str, List[str]]:
        """`(path, candidates)` for the file a test id names: the repo-relative file, and every
        `<rootdir>/<rel>` that exists too (a pytest node id is relative to ITS rootdir — a
        monorepo's `backend/` — never silently a different root-level file). No candidate at the
        root or under a rootdir: the ONE tracked file ending in `/<rel>`, when there is one.
        More than one candidate: the caller reports the id `ambiguous` — the rootdir is unknown."""
        if not rel:
            return rel, []
        if rel in self._where:
            return self._where[rel]
        p = self.canon(rel)
        cands = [p] if self._held(p) else []
        if not rel.startswith("/") and ".." not in rel.split("/"):
            for r in self.rootdirs():
                q = self.canon(f"{r}/{rel}")
                if q != p and self._held(q):
                    cands.append(q)
            # K2: a node id is relative to a rootdir pytest chose — with no config file that is
            # the directory it was RUN from, which no record says. Every tracked file ending in
            # `/<rel>` is therefore a candidate too: one beside the root file makes it ambiguous
            if not any(c in rel for c in "*?[]"):
                tails = self._ls(f":(glob)**/{rel}") if not self.ignorecase() else \
                    self._ls(f":(icase,glob)**/{rel}")
                tails = [self.canon(t) for t in tails]          # a symlinked twin is ONE file
                cands += [t for t in tails if t not in cands and self._held(t)]
        cands = sorted(set(cands))
        self._where[rel] = (cands[0] if len(cands) == 1 else p, cands)
        return self._where[rel]

    def label(self, test_id: str) -> str:
        """A recorded id's IDENTITY in the tree being judged: its full id with the file named by
        `locate` — every alias of one file (`./`, `//`, `..`, `\\`, a case variant where case
        folds, a rootdir-relative spelling) is ONE label, so ONE node and ONE history."""
        path = test_path_of(test_id)
        return test_label_of(test_id, self.locate(path)[0] if path else None)

    def stamp(self, rel: str, key: str, typed: str = "", real: Optional[str] = None
              ) -> Optional[str]:
        """The test's content stamp as the judged tree holds it now (`test_ids.stamp_of`: the
        test, its scopes' non-test code, the conftest.py files on its path). 0.0.28 E2: PER
        RECORDED ID — the conftests of the path as that id `typed` it, united with those of its
        `real` target, exactly as the writer (`test_runs.stamps_of`) stamped it."""
        defs = self.py_defs(rel) if rel.endswith(".py") else None

        def read(r: str) -> Optional[str]:
            c = self.canon(r)
            return self.text(c) if self.exists(c) else None
        return stamp_of(typed or rel, self.text(rel), key, defs=defs, read=read,
                        real=None if real in TARGET_STATES else real)

    def text(self, rel: str) -> Optional[str]:
        """The file in the tree being judged (`head`'s blob for a range read at head)."""
        return _head_text(self.root, self.head, rel) if self.head else \
            D._read_text(self.layer_root, rel)

    # -- positive evidence of removal (coordinator ruling: "deleted" only when git shows it) ----
    def removed_files(self) -> Set[str]:
        """Test files git shows REMOVED: deleted in the working tree against HEAD, or deleted by
        the change set itself (a `deleted` file row)."""
        if self._gone is None:
            gone = {f["path"] for f in self._files if f.get("status") == "deleted"}
            if not self.head:
                gone |= {p for p, k in status_paths(self.root).items() if k == "deleted"}
            self._gone = gone
        return self._gone

    @staticmethod
    def _keys_of(rel: str, text: Optional[str]) -> Set[str]:
        if text is None:
            return set()
        if rel.endswith(".py"):
            return set(((py_test_defs(text) or {}).get("keys") or {}))
        return {str(x["name"]) for x in (nav.outline(rel, text, None).get("symbols") or ())}

    def removed_keys(self) -> Set[Tuple[str, str]]:
        """`(file, qualified key)` of every test definition git shows removed: each test key of a
        removed test file (its HEAD content), plus the keys the change set's hunks took out of a
        test file that still exists (its HEAD keys minus its keys now)."""
        if self._removed is None:
            out: Set[Tuple[str, str]] = set()
            for rel in self.removed_files():
                if nav._is_test(rel):
                    out |= {(rel, k) for k in self._keys_of(rel, _head_text(self.root, "HEAD", rel))}
            for f in self._files:
                rel = f["path"]
                if not f.get("is_test") or rel in self.removed_files():
                    continue
                before = _head_text(self.root, "HEAD", rel)
                now = self.text(rel)
                if before is None or now is None:
                    continue
                out |= {(rel, k) for k in self._keys_of(rel, before) - self._keys_of(rel, now)}
            self._removed = {(p, k) for p, k in out if k.rsplit(".", 1)[-1].startswith("test")}
        return self._removed

    def removed_names(self) -> Set[str]:
        return {k.rsplit(".", 1)[-1] for _p, k in self.removed_keys()}

    def gone(self, rel: str, key: str) -> bool:
        """Positive evidence that `rel::key` was removed."""
        return rel in self.removed_files() or (rel, key) in self.removed_keys()

    def exists(self, rel: str) -> bool:
        if self.head:
            return _at_head(self.root, self.head, rel)
        try:
            return os.path.isfile(os.path.join(self.layer_root, *rel.split("/")))
        except OSError:
            return False

    def tracked(self, rel: str) -> str:
        """`tracked` | `untracked` | `ignored` | `absent` — what GIT says about `rel` in the tree
        being judged (at `head`: in that commit or not). Positive evidence, cached per path."""
        if rel in self._tracked:
            return self._tracked[rel]
        if self.head:
            st = "tracked" if _at_head(self.root, self.head, rel) else "absent"
        else:
            code, _o = D._git(self.root, "ls-files", "--error-unmatch", "--", rel)
            if code == 0:
                st = "tracked"
            elif not self.exists(rel):
                st = "absent"
            else:
                code, _o = D._git(self.root, "check-ignore", "-q", "--", rel)
                st = "ignored" if code == 0 else "untracked"
        self._tracked[rel] = st
        return st

    def py_defs(self, rel: str) -> Optional[Dict[str, Any]]:
        """The Python file's AST bindings (`py_test_defs`), parsed fresh from the judged text."""
        if rel not in self._py:
            checkpoint()
            self._py[rel] = py_test_defs(self.text(rel))
        return self._py[rel]

    def flat_names(self, rel: str) -> Optional[Dict[str, int]]:
        """A non-Python file's definitions `{name: count}` from a STRUCTURAL outline of the judged
        text itself (never a graph index, which can be stale); None when there is none."""
        if rel not in self._flat:
            text = self.text(rel)
            out: Optional[Dict[str, int]] = None
            if text is not None:
                ol = nav.outline(rel, text, None)
                if ol.get("basis") == "structural" and not ol.get("note"):
                    out = {}
                    for x in ol.get("symbols") or ():
                        out[str(x["name"])] = out.get(str(x["name"]), 0) + 1
            self._flat[rel] = out
        return self._flat[rel]


def _attach_record(b: _Build, acs: List[Dict[str, Any]], record: Dict[str, Any],
                   red: Set[str], green: Set[str], history: Dict[str, Dict[str, Any]],
                   loc: _Locator) -> None:
    """AC → test edges from the record (recorded runs first, the planned map second). Every
    recorded id goes through `resolve_test` (THE RULE) to ONE node — its full id — and a state.

    A test's verdict reads EVERY recorded spelling of its full id (`tests\\t.py::A::x` is
    `tests/t.py::A::x`) and nothing else: never a bare name's history, never another class's
    (verification F2, H1)."""
    from ..test_runs import mapped_tests
    located = {nid: t for nid, t in b.tests.items() if t["located"]}
    for ac in acs:
        aid = _ac_id(ac["id"])
        row = b.acs[aid] = {"id": aid, "ac": ac["id"], "text": ac["text"], "kind": ac["kind"],
                            "tests": [], "code": [], "anchors": ac["anchors"],
                            "status": AC_UNTESTED, "risk": 0, "proven_by": [], "note": ""}
        recorded = set(record["ac_tests"].get(ac["id"], []))
        for test_id in mapped_tests(record, ac["id"]):
            nid = _resolve(b, loc, test_id, located)
            t = b.tests[nid]
            if test_id not in t["recorded_ids"]:
                t["recorded_ids"].append(test_id)
            if aid not in t["acs"]:
                t["acs"].append(aid)
            if nid not in row["tests"]:
                row["tests"].append(nid)
            b.edge(aid, nid, EDGE_AC_TEST, "recorded" if test_id in recorded else "planned")
        for a in ac["anchors"]:
            if not a.get("symbol"):
                continue
            cid = _code_id(a["file"], a["symbol"])
            if cid in b.code:
                row["code"].append(cid)
                b.code[cid]["acs"].append(aid)
                b.edge(aid, cid, EDGE_AC_CODE, "anchor", a["file"])
    enforce_rule_on_located(b, loc)
    spellings: Dict[str, Set[str]] = {}
    loose: Dict[str, Set[str]] = {}
    # a spelling the writer QUALIFIED is kept in the phase sets for the TDD gate's lookups only —
    # its outcomes live under the full id it was rewritten to, never twice
    typed = {x for xs in (record.get("qualified") or {}).values() for x in xs}
    for hid in set(history) | ((red | green) - typed):
        if not isinstance(hid, str):
            continue
        if test_path_of(hid):
            spellings.setdefault(loc.label(hid), set()).add(hid)
        elif hid.strip():
            loose.setdefault(test_name_of(hid), set()).add(hid)
    qualified: Dict[str, Set[str]] = {}
    for full_id, typed in (record.get("qualified") or {}).items():
        qualified.setdefault(loc.label(full_id), set()).update(typed)
    for nid, t in b.tests.items():
        t["qualified_from"] = sorted(qualified.get(t["label"], ()))
        key = f"{t['qualifier']}.{t['symbol']}" if t.get("qualifier") else t["symbol"]
        bound: Dict[str, Tuple[Optional[str], str]] = {}
        for i in set(t["recorded_ids"]) | (spellings.get(t["label"], set()) if t["path"] else set()):
            typed = raw_path_of(i)
            if not typed:
                continue
            tgt = loc.target(typed)
            st = loc.stamp(t["path"], key, test_path_of(i), tgt) \
                if t["path"] and t["state"] == STATE_PRESENT else None
            bound[i] = (st, tgt)
        t.update(node_verdict(t, red, green, history, spellings, bound=bound,
                              loose=loose.get(t["symbol"], set()),
                              same=lambda a, b: same_target(loc.layer_root, a, b)))
        if t["state"] in NON_PROVING:
            t["tdd"] = t["state"]                    # what the trace knows about it, not a proof
        for cid in t["code"]:
            if nid not in b.code[cid]["tests"]:
                b.code[cid]["tests"].append(nid)
        for aid in t["acs"]:
            for cid in t["code"]:
                if cid not in b.acs[aid]["code"]:
                    b.acs[aid]["code"].append(cid)
                if aid not in b.code[cid]["acs"]:
                    b.code[cid]["acs"].append(aid)
    for row in b.acs.values():
        row["status"] = _ac_status([b.tests[n] for n in row["tests"]])
        # the tests that COUNT: present, and proven — what a `proven` status rests on, by name
        row["proven_by"] = sorted(n for n in row["tests"]
                                  if b.tests[n]["state"] == STATE_PRESENT
                                  and b.tests[n]["tdd"] == TDD_PROVEN) \
            if row["status"] == AC_PROVEN else []
        bare = sorted(b.tests[n]["label"] for n in row["tests"]
                      if b.tests[n]["reason"].startswith(BARE_REASON))
        if bare and row["status"] != AC_PROVEN:
            row["note"] = f"{BARE_REASON} ({', '.join(bare)})"
        row["risk"] = {AC_UNTESTED: 3, AC_RED: 3, AC_AMBIGUOUS: 3, AC_UNRUN: 2,
                       AC_GREEN_NOT_TDD: 1, AC_PROVEN: 0}[row["status"]]
        row["tests"].sort()
        row["code"].sort()


_REMOVED = "git shows the test's file or definition removed"
#: what a bare id says, on its test and on its AC (K1)
BARE_REASON = "bare id: run with full ids to prove"


def resolve_test(loc: _Locator, test_id: str, located: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """THE RULE, in one place (the module docstring). `{state, path, key, line, candidates,
    reason, …}` — `present` ONLY for a full id `path::[Class::…]name` whose file git tracks in the
    judged tree (not ignored; at `head` for a range) and whose AST binds exactly that key once:

      * a BARE id (no file: `test_x`, a dotted unittest id) never proves — `unlocated`, with the
        full ids the change set holds for that name as the hint (`deleted` when git shows a
        definition of that name removed);
      * a class-qualified id whose class does not hold the name — `unlocated`, never the file's
        other `test_x` (H2); `Class.name` bound twice — `ambiguous`;
      * a qualifier-less `path::name` whose file binds the name more than once ANYWHERE (two
        classes, a module function and a method, a rebinding) — `ambiguous` (H1); bound once
        but only inside a class — `unlocated` (a partial id; record `path::Class::name`);
      * a scope with `from x import *` can rebind anything — `ambiguous`;
      * a name that is not `test*` is not a test (`src/app.py::parse`) — `unlocated`;
      * a non-Python file: located only by a structural outline of its own text, by name, and
        only for a qualifier-less id; a qualified id there is `unlocated` (nesting unknown)."""
    name, param = test_name_of(test_id), test_param_of(test_id)
    qual, key, path = test_qualifier_of(test_id), test_key_of(test_id), test_path_of(test_id)
    out: Dict[str, Any] = {"name": name, "param": param, "qualifier": qual, "key": key,
                           "path": path, "line": 0, "candidates": [], "reason": ""}
    if not path:
        hint = sorted({t["label"] for t in located.values() if t["symbol"] == name})
        if name in loc.removed_names():
            out.update(state=STATE_DELETED, reason=_REMOVED)
        else:
            out.update(state=STATE_UNLOCATED, candidates=hint,
                       reason=f"{BARE_REASON} — record the full id path::Class::test"
                              + (f" (here: {', '.join(hint)})" if hint else ""))
        return out
    if not name.startswith("test"):
        out.update(state=STATE_UNLOCATED, reason=f"{name} is not a test (a test runner collects "
                                                  "only test* functions and methods)")
        return out
    path, where = loc.locate(path)
    out["path"] = path
    link = loc.link_at_head(path)
    if link:
        out.update(state=STATE_UNLOCATED,
                   reason=f"{link} is a symlink at {loc.head}: a link in a commit is not followed "
                          "(judge the working tree, or commit the file itself)")
        return out
    if len(where) > 1:
        out.update(state=STATE_AMBIGUOUS,
                   candidates=[f"{w}::{key.replace('.', '::')}" for w in where],
                   reason=f"{test_path_of(test_id)} names {len(where)} files ({', '.join(where)}) "
                          "— the pytest rootdir it was written against is unknown; record the "
                          "repo-relative full id")
        return out
    st = loc.tracked(path)
    if st == "absent":
        gone = loc.gone(path, key)
        out.update(state=STATE_DELETED if gone else STATE_UNLOCATED,
                   reason=_REMOVED if gone else "no such file in the tree being judged")
        return out
    if st == "ignored" or (st == "untracked" and loc.head):
        out.update(state=STATE_IGNORED, reason="its file is gitignored / not tracked in the tree "
                                                "being judged — only tracked files count")
        return out
    if not path.endswith(".py"):
        return _resolve_flat(loc, out)
    defs = loc.py_defs(path)
    if defs is None:
        out.update(state=STATE_UNPARSED, reason="its file does not parse — no outline; a file's "
                                                 "existence is not a test's location")
        return out
    keys: Dict[str, List[int]] = defs["keys"]
    scope = key.rpartition(".")[0] + "." if qual else ""
    if scope in defs["stars"]:
        out.update(state=STATE_AMBIGUOUS, candidates=[f"{path}::{key.replace('.', '::')}"],
                   reason="a `from … import *` in its scope can rebind the name")
        return out
    full = lambda k: f"{path}::{k.replace('.', '::')}"   # noqa: E731
    why_not = defs["uncollected"].get(key if qual else name)
    if qual:
        lines = keys.get(key, [])
        if len(lines) == 1 and why_not:
            out.update(state=STATE_UNLOCATED, line=lines[0],
                       reason=f"{path}::{key.replace('.', '::')} is never collected: {why_not}")
        elif len(lines) == 1:
            out.update(state=STATE_PRESENT, line=lines[0])
        elif len(lines) > 1:
            out.update(state=STATE_AMBIGUOUS, candidates=[full(key)] * len(lines),
                       reason=f"{path} binds {key.replace('.', '::')} {len(lines)} times")
        elif loc.gone(path, key):
            out.update(state=STATE_DELETED, reason=_REMOVED)
        else:
            others = sorted(k for k in keys if k.rsplit(".", 1)[-1] == name)
            out.update(state=STATE_UNLOCATED, candidates=[full(k) for k in others],
                       reason=f"{path} has no {key.replace('.', '::')}"
                              + (f" (it has {', '.join(full(k) for k in others)} — a different "
                                 f"test)" if others else ""))
        return out
    same = sorted(k for k in keys if k.rsplit(".", 1)[-1] == name)
    total = sum(len(keys[k]) for k in same)
    if total == 1 and same == [name] and why_not:
        out.update(state=STATE_UNLOCATED, line=keys[name][0],
                   reason=f"{path}::{name} is never collected: {why_not}")
    elif total == 1 and same == [name]:
        out.update(state=STATE_PRESENT, line=keys[name][0])
    elif total > 1:
        out.update(state=STATE_AMBIGUOUS, candidates=[full(k) for k in same for _ in keys[k]],
                   reason=f"{path} binds {name} {total} times ({', '.join(full(k) for k in same)})"
                          " — record the full id path::Class::test")
    elif total == 1:
        out.update(state=STATE_UNLOCATED, candidates=[full(same[0])],
                   reason=f"a partial id — {path} has {name} only as {full(same[0])}; record "
                          "that full id")
    elif loc.gone(path, key):
        out.update(state=STATE_DELETED, reason=_REMOVED)
    else:
        out.update(state=STATE_UNLOCATED, reason=f"{path} has no {name} and git shows no removal")
    return out


def _resolve_flat(loc: _Locator, out: Dict[str, Any]) -> Dict[str, Any]:
    """A non-Python test file: by name, on a structural outline of its own text only."""
    path, name, key = out["path"], out["name"], out["key"]
    names = loc.flat_names(path)
    if names is None:
        out.update(state=STATE_UNPARSED, reason="its file has no outline mokata can read — a "
                                                 "file's existence is not a test's location")
    elif out["qualifier"]:
        out.update(state=STATE_UNLOCATED, reason="a class-qualified id is located only in a Python "
                                                  "file (this outline does not carry nesting)")
    elif names.get(name, 0) == 1:
        out.update(state=STATE_PRESENT)
    elif names.get(name, 0) > 1:
        out.update(state=STATE_AMBIGUOUS, candidates=[f"{path}::{name}"] * names[name],
                   reason=f"{path} defines {name} {names[name]} times")
    elif loc.gone(path, key):
        out.update(state=STATE_DELETED, reason=_REMOVED)
    else:
        out.update(state=STATE_UNLOCATED, reason=f"{path} has no {name} and git shows no removal")
    return out


def _resolve(b: _Build, loc: _Locator, test_id: str,
             located: Dict[str, Dict[str, Any]]) -> str:
    """The node id a recorded test id stands for (creating the node) — through `resolve_test`.
    The node IS the full id (H1: `A::test_x` and `B::test_x` are two nodes, two histories)."""
    r = resolve_test(loc, test_id, located)
    label = loc.label(test_id)
    nid = "test:" + label
    t = b.test(nid, label=label, path=r["path"], line=r["line"], symbol=r["name"],
               qualifier=r["qualifier"])
    t["resolved"] = True
    t["state"], t["reason"] = r["state"], r["reason"]
    t["located"] = r["state"] == STATE_PRESENT
    if r["state"] == STATE_PRESENT:
        located[nid] = t
    if r["state"] == STATE_AMBIGUOUS:
        t["ambiguous"] = sorted({"test:" + c for c in r["candidates"]})
    return nid


def enforce_rule_on_located(b: _Build, loc: _Locator) -> None:
    """The tests the WALK located (a changed test file, a test the blast radius reached) go
    through the SAME rule, by their own full id — an ignored / unparsed / ambiguous one never
    counts (G3, H1) — and a code row whose only reaching tests are non-proving loses `covered`."""
    for t in list(b.tests.values()):
        if t.pop("resolved", False) or not t["located"] or t["state"] != STATE_PRESENT:
            continue
        r = resolve_test(loc, t["label"], {})
        if r["state"] != STATE_PRESENT:
            t["located"], t["state"], t["reason"] = False, r["state"], r["reason"]
            if r["state"] == STATE_AMBIGUOUS:
                t["ambiguous"] = sorted({"test:" + c for c in r["candidates"]})
    for row in b.code.values():
        if not row["tests"]:
            continue
        usable = [n for n in row["tests"] if b.tests[n]["state"] == STATE_PRESENT]
        if not usable and row["coverage"] == COV_COVERED:
            states = sorted({b.tests[n]["state"] for n in row["tests"]})
            row["coverage"] = COV_UNKNOWN
            row["note"] = f"the only test(s) reaching it are {', '.join(states)} — not coverage"


def node_verdict(t: Dict[str, Any], red: Set[str], green: Set[str],
                 history: Dict[str, Dict[str, Any]],
                 spellings: Optional[Dict[str, Set[str]]] = None, *,
                 bound: Optional[Dict[str, Tuple[Optional[str], str]]] = None,
                 loose: Iterable[str] = (),
                 same: Optional[Any] = None) -> Dict[str, Any]:
    """ONE test's TDD verdict. Its ids: every recorded id mapped to it plus every recorded
    spelling of its full id (`spellings`, by label) — never a bare name or another qualifier.
    EACH id is judged on its own history (`tdd_verdict`), and the test is proven only when EVERY
    id is (each param, each spelling: its own red→green, latest green); red when any id's latest
    is red; green-only otherwise. Proven also needs the test's content stamp NOW to be the one
    each id ran under (J4), and no later RED under a `loose` spelling that could name it (J2).

    0.0.28 E2 (`PROOF-SYMLINK-REPOINT`): `bound` is, per id, `(stamp now, target now)` — the target
    from `test_ids.stamp_target`, the function the writer ran; `same` compares two targets
    (`test_ids.same_target`). An id whose latest recorded target is not this file NOW is evidence
    about ANOTHER file: it does not vote, and the re-point is said, naming both targets. Proven
    then also needs, for every voting id, its red, its green and its stamp to be of ONE real file
    inside the repository."""
    bound = bound or {}
    same = same or (lambda a, b: bool(a) and a == b and a not in TARGET_STATES)
    ids = set(t["recorded_ids"])
    if t["path"]:
        ids |= (spellings or {}).get(t["label"], set())
    why: List[str] = []
    away = sorted(i for i in ids if _repointed(history.get(i) or {}, bound.get(i), same))
    for i in away:
        h = history[i]
        why.append(f"{test_path_of(i)} was {h['target']}, now {bound[i][1]} — the record is of "
                   "another file; re-run it red, then green")
    voters = (ids - set(away)) or ids
    verdicts = [tdd_verdict(i, red, green, history) for i in sorted(voters)]
    ran = [v for v in verdicts if v["tdd"] != TDD_UNRECORDED]
    if not ran:
        out = tdd_verdict("", set(), set(), {})
    else:
        out = dict(max(ran, key=lambda v: (v.get("last_at") or 0.0)))
        kinds = [v["tdd"] for v in verdicts]
        out["tdd"] = (TDD_RED if TDD_RED in kinds else
                      TDD_PROVEN if all(k == TDD_PROVEN for k in kinds) else TDD_GREEN_ONLY)
        out["red_at"] = min((v["red_at"] for v in ran if v["red_at"] is not None), default=None)
        out["green_at"] = max((v["green_at"] for v in ran if v["green_at"] is not None),
                              default=None)
        out["basis"] = "timed" if all(v["basis"] == "timed" for v in ran) else "sets"
        if out["tdd"] == TDD_PROVEN and voters is ids and away:
            out["tdd"] = TDD_GREEN_ONLY          # every id is of another file: nothing is left
        if out["tdd"] == TDD_PROVEN:
            gone = _target_trouble(sorted(voters), history, bound, same)
            if gone:
                out["tdd"] = TDD_GREEN_ONLY
                why.extend(gone)
        if out["tdd"] == TDD_PROVEN:
            # J4: a proof is of the test AS IT WAS when it ran green — a `@skip`, an `assert 0`,
            # a `__test__ = False` added since changes its stamp, and the proof does not survive
            # (J9: an id with no timed history at all has no order and no stamp — not proven)
            unstamped = sorted(i for i in voters if not (history.get(i) or {}).get("stamp"))
            stale = sorted(i for i in voters if (history.get(i) or {}).get("stamp")
                           and history[i]["stamp"] != (bound.get(i) or (None, ""))[0])
            if unstamped:
                out["tdd"] = TDD_GREEN_ONLY
                why.append("no timed, content-stamped record of " + ", ".join(unstamped)
                           + " as it ran — re-run it")
            elif stale:
                out["tdd"] = TDD_GREEN_ONLY
                why.append("the test changed since it ran green (" + ", ".join(stale) + ") — "
                           "re-run it")
        # J2: a RED recorded under a spelling that names no file (a bare `test_x`, a dotted
        # unittest id) that COULD be this test, later than its green, blocks the proof
        last_green = max((v.get("last_at") or 0.0 for v in ran if v.get("last") == "green"),
                         default=0.0)
        late = sorted(i for i in loose if could_name(i, t["path"], t.get("qualifier") or "",
                                                     t["symbol"])
                      and (history.get(i) or {}).get("last") == "red"
                      and ((history.get(i) or {}).get("last_at") or 0.0) >= last_green)
        if late and out["tdd"] != TDD_RED:
            out["tdd"] = TDD_RED
            why.append("a later RED was recorded under " + ", ".join(late) + ", which can name "
                       "this test — record full ids (path::Class::test)")
    out["params"] = sorted({test_param_of(i) for i in ids} - {""})
    out["tdd_note"] = "; ".join(why)
    return out


def _repointed(h: Dict[str, Any], now: Optional[Tuple[Optional[str], str]], same: Any) -> bool:
    """The id's latest outcome ran against a real file in the repo, and the id opens a DIFFERENT
    real file in the repo now (a re-pointed link, a file swapped for a link or back)."""
    was = h.get("target")
    if not now or not isinstance(was, str) or was in TARGET_STATES or now[1] in TARGET_STATES:
        return False
    return not same(was, now[1])


def _target_trouble(ids: List[str], history: Dict[str, Dict[str, Any]],
                    bound: Dict[str, Tuple[Optional[str], str]], same: Any) -> List[str]:
    """Why the voting ids' outcomes are NOT of one real file in the repo — [] when they are. In
    order: an id that leaves the repo or cannot be resolved (recorded or now); a record with no
    target (before 0.0.28, or damaged); a red and a green that ran in different files."""
    out: List[str] = []
    for i in ids:
        h = history.get(i) or {}
        path = test_path_of(i)
        now = (bound.get(i) or (None, UNRESOLVED))[1]
        seen = [h.get(k) for k in ("red_target", "green_target", "target")] + [now]
        if OUTSIDE in seen:
            out.append(f"{path} resolves outside the repository — a file outside it never proves")
        elif UNRESOLVED in seen:
            out.append(f"{path} cannot be resolved to a file in the repository (a dangling or "
                       "looping link, or a `..` through a link) — it never proves")
        elif not all(isinstance(x, str) and x for x in seen[:3]):
            out.append(f"no timed, target-bound record of {i} as it ran (recorded before mokata "
                       "0.0.28, or damaged) — re-run it red, then green")
        elif not same(h["red_target"], h["green_target"]):
            out.append(f"red and green ran in different files ({path}: red in {h['red_target']}, "
                       f"green in {h['green_target']}) — re-run it red, then green")
    return out


def could_name(spelling: str, path: str, qualifier: str, name: str) -> bool:
    """Whether a recorded id that names no file — `test_x`, or a dotted `pkg.test_mod.TestA.test_x`
    — could be the test `path::qualifier::name`: the same name, its class segments (when it has
    any after the module) the test's, its module segments a suffix of the test's file. Generous
    on purpose (J2): a spelling that MIGHT be this test is never ignored."""
    segs = [x for x in re.split(r"[.:]+", _PARAM.sub("", spelling.strip())) if x]
    if not segs or segs[-1] != name:
        return False
    pre = segs[:-1]
    if not pre:
        return True
    quals = [q for q in qualifier.split(".") if q]
    mod_segs = [x for x in re.sub(r"\.py$", "", path).split("/") if x]
    for cut in range(len(pre) + 1):
        mod, cls = pre[:cut], pre[cut:]
        if cls == quals and (not mod or mod_segs[-len(mod):] == mod):
            return True
    return False


def _ac_status(tests: List[Dict[str, Any]]) -> str:
    """An AC's status from the tests that can PROVE anything: an ambiguous, deleted or unlocated
    test contributes nothing (it is listed, on the overlay, but never counts as proof)."""
    usable = [t for t in tests if t["state"] not in NON_PROVING]
    if not usable:
        if tests and all(t["state"] == STATE_AMBIGUOUS for t in tests):
            return AC_AMBIGUOUS
        return AC_UNTESTED
    kinds = {t["tdd"] for t in usable}
    if TDD_RED in kinds:
        return AC_RED
    if TDD_PROVEN in kinds:
        return AC_PROVEN
    if TDD_GREEN_ONLY in kinds:
        return AC_GREEN_NOT_TDD
    return AC_UNRUN
