"""0.0.30 lane D (FR-2) — `GrepBackend.callers_stream`: one streamed pass, exact counts, bounded memory.

  Exact     counts and distinct caller files are EXACT however many rows are kept; the home file
            and skipped paths are not callers; `tight` counts `name(` only, never prose or comments.
  Agree     the ripgrep-prefiltered path and the pure-Python path give the same tallies.
  Memory    peak traced memory is O(longest line + kept rows), never O(corpus): a single long line
            and a many-file corpus both stay inside 2x the longest line plus the kept rows (M16).
"""
from __future__ import annotations

import os
import tempfile
import tracemalloc
import unittest
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)

from mokata.knowledge.grep_backend import GrepBackend


def _write(d, rel, text):
    p = os.path.join(d, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)


class _Corpus(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = os.path.realpath(tmp.name)


class Exact(_Corpus):
    def setUp(self):
        super().setUp()
        _write(self.d, "lib.py", "def settle_invoice(x):\n    return x\n")
        for i in range(40):
            _write(self.d, f"pkg/m{i}.py",
                   "from lib import settle_invoice\n"
                   + "".join(f"a{j} = settle_invoice({j})\n" for j in range(3)))
        _write(self.d, "pkg/notes.py", "# settle_invoice(x) is mentioned in a comment\n"
                                       "s = 'we settle_invoice (later)'\n")
        _write(self.d, "tests/test_x.py", "settle_invoice(1)\n")

    def tally(self, **kw):
        g = GrepBackend(self.d)
        return g.callers_stream(["settle_invoice"], keep=10, tight=True,
                                skip=lambda rel: rel.startswith("tests/"), **kw)["settle_invoice"]

    def test_counts_are_exact_and_rows_are_kept_to_ten(self):
        t = self.tally(home={"settle_invoice": "lib.py"})
        self.assertEqual(120, t.count)
        self.assertEqual(40, t.files)
        self.assertEqual(10, len(t.rows))
        self.assertNotIn("pkg/notes.py", {str(r.path) for r in t.rows})

    def test_progress_is_reported_per_file(self):
        seen = []
        self.tally(progress=lambda n, total: seen.append((n, total)))
        self.assertTrue(seen)
        self.assertEqual(len(seen), seen[0][1] + 1, "once per file, then once at the end")
        self.assertEqual((seen[0][1], seen[0][1]), seen[-1], "the last file reports n == N")


class Home(_Corpus):
    """r2 M5 (V10) — a call inside the defining file is not a caller "elsewhere"."""

    def test_a_recursive_call_in_the_home_file_is_not_counted(self):
        _write(self.d, "lib.py", "def settle_invoice(x):\n    return settle_invoice(x - 1)\n")
        _write(self.d, "app.py", "settle_invoice(1)\n")
        g = GrepBackend(self.d)
        homed = g.callers_stream(["settle_invoice"], tight=True,
                                 home={"settle_invoice": "lib.py"})["settle_invoice"]
        self.assertEqual((1, 1), (homed.count, homed.files))
        self.assertEqual(["app.py"], [str(r.path) for r in homed.rows])
        open_ = g.callers_stream(["settle_invoice"], tight=True)["settle_invoice"]
        self.assertEqual((2, 2), (open_.count, open_.files), "without a home both files call it")


class Prefilter(Exact):
    """r2 M5 (V22) — the ripgrep prefilter's answer decides which files are read: a file rg did not
    list is never opened."""

    def test_only_the_files_rg_lists_are_read(self):
        keep = os.path.normcase(os.path.abspath(os.path.join(self.d, "pkg", "m0.py")))
        with mock.patch.object(GrepBackend, "_rg_prefilter", return_value={keep}):
            t = self.tally()
        self.assertEqual((3, 1), (t.count, t.files))

    @unittest.skipUnless(__import__("shutil").which("rg"), "ripgrep is not on PATH")
    def test_rg_lists_the_files_that_hold_a_call(self):
        _write(self.d, "pkg/plain.py", "x = 1\n")
        allowed = GrepBackend(self.d)._rg_prefilter("settle_invoice")
        if allowed is None:
            self.skipTest("mokata does not resolve a ripgrep here")
        norm = lambda rel: os.path.normcase(os.path.abspath(os.path.join(self.d, rel)))  # noqa
        self.assertIn(norm("pkg/m7.py"), allowed)
        self.assertNotIn(norm("pkg/plain.py"), allowed)


class Agree(Exact):
    def test_the_rg_and_python_paths_agree(self):
        a = self.tally()
        with mock.patch.object(GrepBackend, "_rg_prefilter", return_value=None):
            b = self.tally()
        self.assertEqual((a.count, a.files, a.defs), (b.count, b.files, b.defs))
        self.assertEqual([(str(r.path), r.line) for r in a.rows],
                         [(str(r.path), r.line) for r in b.rows])


class Memory(_Corpus):
    LONG = 8 * 1024 * 1024           # one 8 MB line (the 200 MB case is the scheduled scale cell)

    def _peak(self) -> int:
        g = GrepBackend(self.d)
        with mock.patch.object(GrepBackend, "_rg_prefilter", return_value=None):
            tracemalloc.start()
            try:
                g.callers_stream(["settle_invoice"], keep=10, tight=True)
                return tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()

    def test_one_long_line_is_bounded_by_the_line(self):
        _write(self.d, "big.js", "var a=1;" * (self.LONG // 8) + "settle_invoice(1);\n")
        self.assertLess(self._peak(), 2 * self.LONG + 1024 * 1024)

    def test_a_many_file_corpus_is_not_held(self):
        body = "x = settle_invoice(1)\n" + ("y = 2  # padding padding padding padding\n" * 400)
        for i in range(300):
            _write(self.d, f"m/f{i}.py", body)
        corpus = 300 * len(body)
        longest = max(len(line) for line in body.splitlines())
        peak = self._peak()
        self.assertLess(peak, corpus // 4, "the corpus was held in memory")
        self.assertLess(peak, 2 * longest + 2 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
