"""0.0.32 T1 (T8): the keeper of every stage-named test module is derived, and the file agrees."""

import os
import unittest

import _keeperless
import _support


class TheKeeperDerivation(unittest.TestCase):
    SRC = {
        "tests/test_a1_x.py": "from mokata.m import a\n",
        "tests/test_wide.py": "from mokata.m import a, b\n",
        "tests/test_a2_alone.py": "from mokata.zz import q\n",
        "tests/test_a3_nosym.py": "import os\n",
        "tests/test_a4_walk.py": "import os\nos.walk('.')\nfrom mokata.m import a\n",
    }

    def test_each_mode(self):
        rows = {r[0]: r for r in _keeperless.derive(self.SRC)}
        self.assertEqual(rows["tests/test_a1_x.py"][1:], ("pair", "test_wide.py"))
        self.assertEqual(rows["tests/test_a2_alone.py"][1:], ("suite", "no superset keeper"))
        self.assertEqual(rows["tests/test_a3_nosym.py"][1:], ("suite", "imports no mokata symbol"))
        self.assertNotIn("tests/test_a4_walk.py", rows)           # a walker is not a candidate
        self.assertNotIn("tests/test_wide.py", rows)

    def test_a_candidate_never_keeps_a_candidate_and_no_mutual_pair_exists(self):
        src = {"tests/test_a1_x.py": "from mokata.m import a\n",
               "tests/test_a2_y.py": "from mokata.m import a\n",      # a mutual pair of candidates
               "tests/test_a3_z.py": "from mokata.m import a\n",
               "tests/test_wide.py": "from mokata.m import a, b\n"}
        rows = _keeperless.derive(src)
        for c, mode, keeper in rows:
            self.assertEqual((mode, keeper), ("pair", "test_wide.py"), c)
        only = _keeperless.derive({k: v for k, v in src.items() if k != "tests/test_wide.py"})
        self.assertEqual({r[1:] for r in only}, {("suite", "no superset keeper")})

    def test_no_committed_keeper_row_names_a_candidate(self):
        rows = _keeperless.derive(_keeperless.sources_from_repo())
        cands = {os.path.basename(r[0]) for r in rows}
        for c, mode, keeper in rows:
            if mode == "pair":
                self.assertFalse(set(keeper.split(",")) & cands, (c, keeper))

    def test_every_candidate_has_a_keeper(self):
        for row in _keeperless.derive(self.SRC):
            self.assertIn(row[1], ("pair", "suite"))
            self.assertTrue(row[2])

    def test_the_committed_file_is_what_the_tree_derives(self):
        text = _keeperless.render(_keeperless.derive(_keeperless.sources_from_repo()))
        with open(_keeperless.KEEPERS_FILE, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), text, "run `python tests/_keeperless.py --write`")


if __name__ == "__main__":
    unittest.main()
