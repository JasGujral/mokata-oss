"""T14 (0.0.31 R1, stat-blind): every repo path `hints.derive` stats — on every rung of the ladder —
is either a path it READ (`basis.inputs`, seen by the audit hook) or a presence check it RECORDED
(`basis.probed`, through `hints._arm_stat_recorder`). A stat reads no bytes, so the audit hook never
sees it: an answer resting on "the graph index is absent" was stored blind to the index appearing.

Every stat door is patched: `os.stat`/`os.lstat`, `os.path.exists/isfile/isdir/lexists`, the
`nt._path_*` fast paths Windows routes those through, and `Path.exists/is_file/is_dir`.
"""
from __future__ import annotations

import os
import pathlib
import time
import unittest
from contextlib import ExitStack
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)

from test_p14_next_step_hints import SID
from test_f_resume_hint_one_derivation import _rungs
from mokata import briefing_cache as BC
from mokata import hints as H


def _recording_patches(seen):
    """Patches over every stat door, each recording its path argument while the DERIVATION runs
    (`hints._derive_batch` — not the bookkeeping after it, which resolves the paths it captured),
    then answering truly."""
    on = [False]
    real_batch = H._derive_batch

    def batch(*a, **kw):
        on[0] = True
        try:
            return real_batch(*a, **kw)
        finally:
            on[0] = False
    pats = [mock.patch.object(H, "_derive_batch", batch)]

    def wrap(owner, name):
        real = getattr(owner, name, None)
        if real is None:
            return

        def rec(path, *a, **kw):
            if on[0] and isinstance(path, (str, bytes, os.PathLike)):
                try:
                    seen.add(os.path.abspath(os.fsdecode(path)))
                except (TypeError, ValueError):
                    pass
            return real(path, *a, **kw)
        pats.append(mock.patch.object(owner, name, rec))

    for name in ("stat", "lstat"):
        wrap(os, name)
    for name in ("exists", "isfile", "isdir", "lexists"):
        wrap(os.path, name)
    try:
        import nt  # type: ignore[import-not-found]
    except ImportError:
        nt = None
    if nt is not None:
        for name in ("_path_exists", "_path_isfile", "_path_isdir", "_path_lexists"):
            wrap(nt, name)

    def pwrap(name):
        real = getattr(pathlib.Path, name)

        def rec(self, *a, **kw):
            if on[0]:
                seen.add(os.path.abspath(str(self)))
            return real(self, *a, **kw)
        pats.append(mock.patch.object(pathlib.Path, name, rec))
    for name in ("exists", "is_file", "is_dir"):
        pwrap(name)
    return pats


def _under(path, root):
    rp, rr = os.path.realpath(path), os.path.realpath(root)
    return rp == rr or rp.startswith(rr.rstrip(os.sep) + os.sep)


class EveryStatIsKeyed(unittest.TestCase):
    def test_every_repo_path_stated_is_read_or_probed(self):
        for rung, (d, patches) in _rungs(self).items():
            for rules in (None, H.PIPELINE_ONLY):
                with self.subTest(rung=rung, rules=rules), ExitStack() as st:
                    for p in patches:
                        st.enter_context(p)
                    seen = set()
                    for p in _recording_patches(seen):
                        st.enter_context(p)
                    ans = H.derive(d, session=SID, now=time.time(), rules=rules)
                    st.close()
                    basis = ans["basis"]
                    known = {os.path.realpath(p) for p in basis["inputs"]}
                    known |= {os.path.realpath(p) for p, _e in basis["probed"]}
                    # a directory the derivation listed covers its own stat; the repo root itself
                    # (the subject) is not a fact the answer rests on
                    blind = sorted(p for p in seen if _under(p, d)
                                   and os.path.realpath(p) not in known
                                   and os.path.realpath(p) != os.path.realpath(d))
                    self.assertEqual([], blind, f"stat'd but neither read nor probed ({rung})")

    def test_the_graph_rung_records_its_index_probe(self):
        rows = _rungs(self)
        d, patches = rows[H.R_GRAPH]
        with ExitStack() as st:
            for p in patches:
                st.enter_context(p)
            ans = H.derive(d, session=SID, now=time.time())
        from mokata.knowledge.crg_build import db_path
        self.assertIn([os.path.abspath(db_path(d)), False], ans["basis"]["probed"])


class TheCacheReprobes(unittest.TestCase):
    def test_a_probed_path_appearing_is_a_miss(self):
        d = os.path.realpath(self._tmp())
        target = os.path.join(d, "graph.db")
        entry = {"env": {}, "own": None, "inputs": [], "listed": [], "key": {}, "events": [],
                 "pids": [], "probed": [[target, False]], "root": d}
        self.assertTrue(BC.resume_holds(entry, SID))
        with open(target, "w", encoding="utf-8") as fh:
            fh.write("x")
        self.assertFalse(BC.resume_holds(entry, SID), "the index appeared: the stored answer is stale")

    def _tmp(self):
        import shutil
        import tempfile
        d = tempfile.mkdtemp(prefix="r1-probed-")
        self.addCleanup(shutil.rmtree, d, True)
        return d


if __name__ == "__main__":
    unittest.main()
