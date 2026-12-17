"""T7 (0.0.31 H3, SX-4): no stage number, row id, doc reference, section sign, lane word or issue
number in any user-read string — over a corpus DERIVED from what ships (`_sx4_corpus`), graded by
the one detector (`jargon.internal_identifiers(strict=True)`), with surface-scoped allow rows.

Every IDE text sink is graded or named; an allow row that no longer matches reds, so the file only
shrinks with the corpus.
"""
import unittest

import _support  # noqa: F401  (the M0 door + the suite's guards)
import _sx4_corpus as C
from mokata import jargon


def _kinds(text, strict=True):
    return [k for k, _t, _c in jargon.internal_identifiers(text, strict=strict) if k in jargon.SX4_KINDS]


class TheCorpus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.surfaces, cls.non = C.corpus()
        cls.allowed = C.load_allowed()

    def test_every_surface_is_walked(self):
        for name in ("py", "md", "mcp", "html", "js"):
            self.assertTrue(self.surfaces[name], f"surface {name} is empty — the walk lost it")
        self.assertTrue(self.non, "no non-literal IDE sink found — the JS walker lost them")

    def test_vendor_is_not_graded(self):
        files = {f for items in self.surfaces.values() for f, _t in items} | set(self.non)
        self.assertFalse([f for f in files if "/vendor/" in f])

    def test_clean_against_the_allow_rows(self):
        bad = C.grade(self.surfaces, self.non, self.allowed)
        self.assertEqual({k: v for k, v in bad.items() if v}, {},
                         "fix the string (preferred) or add a surface-scoped row to tests/_sx4_allowed.tsv")

    def test_rows_are_surface_scoped_with_a_reason(self):
        for tok, surface, reason in self.allowed:
            self.assertTrue(surface.startswith("src/mokata/"), surface)
            self.assertTrue(reason.strip(), f"{tok} in {surface} has no reason")
            self.assertNotEqual(surface, "*")


class TheDetectorAndTheGrade(unittest.TestCase):
    """The planted cases of T7, each against the same functions the corpus test uses."""

    def test_doc_ref_in_a_help_string(self):
        self.assertIn("doc-ref", _kinds('help="show the budget (doc 84)"'))

    def test_backticked_stage_ref_in_a_skill_md(self):
        self.assertIn("stage-ref", _kinds("Persisted per the backend (`Stage 35`)."))
        self.assertNotIn("stage-ref", _kinds("Persisted per the backend (`Stage 35`).", strict=False))

    def test_lane_word_in_an_error(self):
        self.assertIn("lane-word", _kinds("refused: Lane D owns this file"))
        self.assertIn("issue-ref", _kinds("see issue #12"))

    def test_section_sign_in_a_js_text_sink(self):
        lit, non = C.js_sinks('el.textContent = "governed (see §4)";\n')
        self.assertEqual(non, [])
        surfaces = {"py": [], "md": [], "mcp": [], "html": [], "js": [("src/mokata/ide/static/x.js", lit[0])]}
        self.assertEqual(C.grade(surfaces, {}, [])["unallowed"], [("§", "src/mokata/ide/static/x.js")])

    def test_unlisted_identifier_first_sink(self):
        lit, non = C.js_sinks("el.textContent = label + ' (ok)';\n")
        self.assertEqual(lit, [])
        bad = C.grade({"js": []}, {"src/mokata/ide/static/x.js": non}, [])
        self.assertEqual(len(bad["unlisted_sink"]), 1)

    def test_sink_count_is_a_multiset(self):
        site = "el.textContent = label;"
        f = "src/mokata/ide/static/x.js"
        bad = C.grade({"js": []}, {f: [site, site]}, [(C.NON_LITERAL, f, site)])
        self.assertEqual(len(bad["unlisted_sink"]), 1, "two identical sinks need two rows")

    def test_stale_allow_row(self):
        f = "src/mokata/x.py"
        bad = C.grade({"py": [(f, "clean text")]}, {}, [("HARD-GATE", f, "an English word")])
        self.assertEqual(bad["stale"], [("HARD-GATE", f)])

    def test_row_must_name_a_corpus_file(self):
        bad = C.grade({"py": [("src/mokata/x.py", "clean")]}, {}, [("X-1", "src/mokata/nope.py", "r")])
        self.assertEqual(bad["not_a_surface"], ["src/mokata/nope.py"])

    def test_releases_page_mode_unchanged(self):
        self.assertEqual(_kinds("run `mokata doctor` then Lane D", strict=False), [])


if __name__ == "__main__":
    unittest.main()
