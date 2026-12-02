"""0.0.30 lane E (REL-4): the internal-identifier detector `mokata.jargon` (row 3)."""
from __future__ import annotations

import os
import unittest

import _support  # noqa: F401  (puts src/ on the path and runs the provisioning preflight)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

from mokata import jargon, packaging as P  # noqa: E402


def kinds(text):
    return [k for k, _m, _c in jargon.internal_identifiers(text)]


class ReleasesLint(unittest.TestCase):
    def test_every_kind_fires_on_a_planted_entry(self):
        planted = {
            "section-sign": "see § 4 for it",
            "doc-ref": "described in doc 84",
            "stage-ref": "landed at Stage 7",
            "row-id": "closes IDE-PAIR-TOKEN-IN-ARGV",
            "lane-code": "the A6 fix",
            "internal-path": "kept under docs/build",
            "html": "<script>alert(1)</script>",
        }
        for kind, text in planted.items():
            self.assertIn(kind, kinds(text), text)

    def test_row_ids_and_lane_codes_by_name(self):
        for text in ("TR-1", "REL-3", "IDE-PAIR-TOKEN-IN-ARGV", "A6", "H6", "J3", "U7"):
            self.assertTrue(kinds(f"fixed {text} today"), text)

    def test_code_spans_and_fences_are_exempt(self):
        self.assertEqual(kinds("run `doc 84` or `REL-3` or `A6` here"), [])
        self.assertEqual(kinds("```\n§ doc 84 REL-3\n```\nplain"), [])
        self.assertTrue(kinds("```\nx\n```\nREL-3"))

    def test_standards_in_the_allow_set_pass(self):
        for text in ("Apache-2.0 licence", "reads UTF-8 text", "a SHA-256 digest", "UTF-16"):
            self.assertEqual(kinds(text), [], text)

    def test_look_alike_hyphens_are_named_not_passed(self):
        for hyphen in ("‐", "‑", "−", "－"):
            self.assertIn("row-id", kinds(f"closes REL{hyphen}3 now"), repr(hyphen))

    def test_plain_prose_is_clean(self):
        self.assertEqual(kinds("Cancel means stopped, and long suites finish. Windows, macOS and Linux."), [])

    def test_columns_point_at_the_original_text(self):
        text = "ab `x` REL-3"
        hit = jargon.internal_identifiers(text)[0]
        self.assertEqual((hit[0], hit[1], hit[2]), ("row-id", "REL-3", text.index("REL-3")))

    def test_the_page_check_names_kind_and_line(self):
        entry = ("## 0.0.30 — 2026-11-26\n**H.**\nPurpose with doc 84.\n[Full changelog](https://x)\n")
        rep = P.check_releases_page("# R\n\n" + entry, "0.0.30", None)
        self.assertTrue(any("doc-ref" in why and ln == 5 for _v, ln, why in rep.failures), rep.render())

    def test_one_huge_line_scans_linearly(self):
        self.assertEqual(kinds("a" * 5_000_000), [])
        self.assertEqual(len(kinds("<a " * 200_000)), 200_000)
        self.assertEqual(kinds("`" * 3_000_001), [])   # unmatched fence-like backticks stay linear

    def test_the_live_page_is_clean(self):
        with open(os.path.join(ROOT, "docs", "releases.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertEqual(jargon.internal_identifiers(text), [])


if __name__ == "__main__":
    unittest.main()
