"""0.0.30 W5 F5 (T5): the shipped-corpus walk never reads BUILD OUTPUT.

`test_h1_honest_claims` read `src/mokata.egg-info/PKG-INFO`, which `pip install -e .` writes (locally
and on every CI leg) and which carries the README as the package description - so the README's marked
blocks were found a second time in a file that is not shipped from the tree, and two tests went red on
a clean checkout the moment it was installed. The CLASS: the corpus is "what the mirror ships", and a
build leftover is not that. The control is in the ONE place the walk is defined
(`test_h1_honest_claims._is_build_output`, used by `walk_corpus` AND the suffix walk), so every scan
that reads the corpus is covered; this module plants each kind of output.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import os
import tempfile
import unittest

import _support  # noqa: F401

import test_h1_honest_claims as H1


def _tree(files):
    d = tempfile.mkdtemp(prefix="mk-w5-corpus-")
    for rel, text in files.items():
        p = os.path.join(d, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
    return d


class BuildOutputIsNotTheCorpus(unittest.TestCase):
    def test_each_kind_of_build_output_is_left_out(self):
        d = _tree({
            "README.md": "hello",
            "docs/a.md": "kept",
            "src/mokata.egg-info/PKG-INFO": "<!-- BEGIN HAR-TABLE -->\nx\n<!-- END HAR-TABLE -->\n",
            "src/mokata.egg-info/SOURCES.txt": "README.md\n",
            "other/deep/x.egg-info/PKG-INFO": "a leftover anywhere in the tree",
            "build/lib/mokata/x.txt": "a built copy",
            "dist/mokata-0.0.30.tar.gz.txt": "an sdist listing",
        })
        files, unreadable = H1.walk_corpus(d, frozenset())
        self.assertEqual(["README.md", "docs/a.md"], files)
        self.assertEqual([], unreadable)

    def test_a_shipped_folder_that_merely_resembles_one_is_kept(self):
        d = _tree({
            "docs/build-notes/a.md": "kept", "docs/dist/a.md": "kept (not the top-level dist)",
            "docs/egg-info-explained.md": "kept", "src/mokata/build.py.md": "kept",
        })
        files, _ = H1.walk_corpus(d, frozenset())
        self.assertEqual(["docs/build-notes/a.md", "docs/dist/a.md", "docs/egg-info-explained.md",
                          "src/mokata/build.py.md"], files)

    def test_the_suffix_walk_uses_the_same_predicate(self):
        self.assertTrue(H1._is_build_output("", "build"))
        self.assertTrue(H1._is_build_output("", "dist"))
        self.assertTrue(H1._is_build_output("src", "mokata.egg-info"))
        self.assertFalse(H1._is_build_output("docs", "dist"))
        with open(H1.__file__, encoding="utf-8") as fh:
            src = fh.read()
        # 0.0.31 M0: both walks read one generator, `_candidates`, whose one prune, `_pruned_dir`, asks
        # the predicate, so "the same predicate" now holds by construction: pin that shape.
        self.assertGreaterEqual(src.count("_candidates(ROOT, excluded, [])"), 1, "the suffix walk must read _candidates")
        self.assertGreaterEqual(src.count("_candidates(root, excluded, unreadable)"), 1, "walk_corpus must read _candidates")
        self.assertGreaterEqual(src.count("_pruned_dir("), 3, "both arms of _candidates must prune through _pruned_dir")
        self.assertIn("_is_build_output(rel_dir, d)", src, "_pruned_dir must ask the build-output predicate")

    def test_the_real_tree_never_lists_an_egg_info_file(self):
        self.assertEqual([], [f for f in H1.corpus() if ".egg-info/" in f])


if __name__ == "__main__":
    unittest.main()
