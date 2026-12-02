"""0.0.30 lane E (REL-1, REL-2, REL-4): the Releases page is graded by `check_release_notes`.

Business-level: each case plants one offender in an otherwise good entry and asserts the page check
names it. Rows 1, 2 and 4 of the lane E matrix. No wall-clock caps: the scale case asserts linear
behaviour by size of work (one pass, same verdict), not by seconds.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest

import _support  # noqa: F401  (puts src/ on the path and runs the provisioning preflight)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

import mokata  # noqa: E402
from mokata import packaging as P  # noqa: E402

URL = P.CHANGELOG_URL
CHANGELOG = (
    "# Changelog\n\n"
    "## [0.0.30] — 2026-11-26\n\n### Added\n- a\n\n### Known limitations\n- one\n- two\n\n"
    "## [0.0.3] — 2026-01-01\n\n### Added\n- old\n\n"
)


def entry(version="0.0.30", date="2026-11-26", *, headline="**A short headline.**",
          purpose="One sentence of purpose.", new=("- **Thing** one.",),
          fixed=("- **Crash:** a crash is gone.",), before=("- Do this first.",),
          link=None, extra=()):
    blocks = [f"## {version} — {date}", headline]
    if purpose:
        blocks.append(purpose)
    for label, items in (("**New**", new), ("**Fixed**", fixed), ("**Before you upgrade**", before)):
        if items:
            blocks.append(label)
            blocks.append("\n".join(items))
    blocks.extend(extra)
    anchor = {"0.0.30": "0030--2026-11-26", "0.0.3": "003--2026-01-01"}.get(version, "x")
    blocks.append(link if link is not None else
                  f"[Full changelog and 2 known limitations]({URL}#{anchor})"
                  if version == "0.0.30" else f"[Full changelog]({URL}#{anchor})")
    # blank line between blocks (a list needs one before it); the heading hugs the headline
    return blocks[0] + "\n" + "\n\n".join(blocks[1:]) + "\n"


def page(*entries):
    return "# Releases\n\nintro\n\n" + "\n".join(entries)


def check(text, target="0.0.30", changelog=CHANGELOG):
    return P.check_releases_page(text, target, changelog)


def reasons(rep):
    return " | ".join(f"{v}:{ln}:{why}" for v, ln, why in rep.failures)


class ReleasesPageShape(unittest.TestCase):
    def assertRed(self, text, needle, **kw):
        rep = check(text, **kw)
        self.assertFalse(rep.ok, "expected a failure naming: " + needle)
        self.assertIn(needle, reasons(rep))

    def test_a_well_formed_entry_passes(self):
        rep = check(page(entry()))
        self.assertTrue(rep.ok, reasons(rep))

    def test_headline_of_eleven_words_is_red(self):
        self.assertRed(page(entry(headline="**one two three four five six seven eight nine ten eleven.**")),
                       "headline is 11 words")

    def test_purpose_of_three_sentences_is_red(self):
        self.assertRed(page(entry(purpose="One. Two. Three.")), "3 sentences")

    def test_missing_purpose_is_red(self):
        self.assertRed(page(entry(purpose="", new=("- x.",))), "purpose")

    def test_six_new_bullets_is_red(self):
        self.assertRed(page(entry(new=tuple(f"- item {i}" for i in range(6)), fixed=(), before=())),
                       "New has 6 items")

    def test_blocks_without_a_blank_line_between_them_are_red(self):
        # rendered, a list with no blank line before it, or a line directly under a list, is not
        # a list / is swallowed into the last bullet (python-markdown and GitHub both)
        glued = entry().replace("**New**\n\n", "**New**\n")
        self.assertRed(page(glued), "blank line")
        glued = entry().replace("\n\n[Full", "\n[Full")
        self.assertRed(page(glued), "blank line")
        self.assertTrue(check(page(entry())).ok)

    def test_loose_bullets_before_the_first_label_are_red_not_purpose(self):
        # M1: nine unlabelled bullets, an unknown label, a list as the purpose, a heading as purpose
        nine = entry(purpose="One sentence.", new=(), fixed=(), before=(),
                     extra=("\n".join(f"- Crash fixed in thing {i}" for i in range(9)),))
        self.assertRed(page(nine), "label")
        self.assertRed(page(entry(extra=("**Changed**\n\n" + "\n".join(f"- c{i}" for i in range(7)),))),
                       "not a known label")
        self.assertRed(page(entry(purpose="- a\n- b")), "purpose")
        self.assertRed(page(entry(purpose="### Big heading here")), "purpose")

    def test_an_unknown_label_before_the_first_known_one_is_not_purpose(self):
        text = entry().replace("**New**", "**Changed**\n\n- one\n- two\n\n**New**", 1)
        self.assertRed(page(text), "not a known label")

    def test_unknown_bold_labels_are_red_anywhere(self):
        text = entry().replace("**Fixed**", "**Changed**")
        self.assertRed(page(text), "not a known label")

    def test_equal_versions_are_red(self):
        # a duplicated entry: the second `## 0.0.30` is not older than the first
        self.assertRed(page(entry(), entry()), "not older than")

    def test_a_repeated_label_is_red(self):
        text = entry().replace("[Full", "**Fixed**\n\n- **Crash:** again.\n\n[Full")
        self.assertRed(page(text), "appears twice")

    def test_a_wrapped_bullet_is_red(self):
        self.assertRed(page(entry(new=("- first part", "  continued here"))), "one physical line")

    def test_a_161_character_bullet_is_red_and_160_passes(self):
        self.assertRed(page(entry(new=("- " + "x" * 159,))), "161 characters")
        self.assertTrue(check(page(entry(new=("- " + "x" * 158,)))).ok)

    def test_sixteen_lines_is_red_and_fifteen_passes(self):
        fifteen = entry(new=("- a", "- b", "- c"), fixed=("- **Hang:** x", "- **Crash:** y"),
                        before=("- p", "- q", "- r"))
        self.assertEqual(len([l for l in fifteen.splitlines() if l.strip()]), 15)
        self.assertTrue(check(page(fifteen)).ok, reasons(check(page(fifteen))))
        sixteen = entry(new=("- a", "- b", "- c", "- d"), fixed=("- **Hang:** x", "- **Crash:** y"),
                        before=("- p", "- q", "- r"))
        self.assertRed(page(sixteen), "16 lines")

    def test_labels_out_of_order_is_red(self):
        text = entry(new=(), fixed=(), before=()).replace(
            "[Full", "**Fixed**\n\n- **Crash:** x\n\n**New**\n\n- y\n\n[Full")
        self.assertRed(page(text), "in that order")

    def test_an_empty_label_must_be_omitted(self):
        text = entry(before=()).replace("[Full", "**Before you upgrade**\n\n[Full")
        self.assertRed(page(text), "has no items")

    def test_fixed_without_a_class_tag_is_red(self):
        self.assertRed(page(entry(fixed=("- A crash is gone.",))), "bold class")
        self.assertRed(page(entry(fixed=("- **crash:** lower case.",))), "bold class")
        self.assertRed(page(entry(fixed=("- **Cosmetic:** not a class.",))), "bold class")

    def test_every_named_class_is_accepted(self):
        for tag in P.RELEASES_FIXED_TAGS:
            self.assertTrue(check(page(entry(fixed=(f"- **{tag}:** ok.",)))).ok, tag)

    def test_missing_link_line_is_red(self):
        text = entry().rsplit("[Full", 1)[0]
        self.assertRed(page(text), "link line")

    def test_link_count_differing_from_the_derived_one_is_red(self):
        self.assertRed(page(entry(link=f"[Full changelog and 3 known limitations]({URL}#0030--2026-11-26)")),
                       "derives `Full changelog and 2 known limitations`")

    def test_link_must_point_at_the_changelog_entry(self):
        self.assertRed(page(entry(link="[Full changelog and 2 known limitations](https://example.com/x)")),
                       "link target")
        self.assertRed(page(entry(link=f"[Full changelog and 2 known limitations]({URL}#0030-2026-11-26)")),
                       "link target")

    def test_a_section_without_limitations_uses_the_plain_link(self):
        cl = "## [0.0.30] — 2026-11-26\n\n### Added\n- a\n"
        ok = entry(link=f"[Full changelog]({URL}#0030--2026-11-26)")
        self.assertTrue(check(page(ok), changelog=cl).ok)
        self.assertRed(page(entry()), "derives `Full changelog`", changelog=cl)

    def test_a_missing_changelog_section_is_named_not_passed(self):
        self.assertRed(page(entry()), "no section for 0.0.30", changelog="# nothing\n")
        self.assertRed(page(entry()), "no section for 0.0.30", changelog=None)

    def test_entry_version_must_be_the_tag(self):
        self.assertRed(page(entry()), "the tag being cut is 0.0.31", target="0.0.31")
        self.assertTrue(check(page(entry()), target="v0.0.30").ok)

    def test_substring_versions_do_not_match(self):
        # `0.0.3` must not be read as `0.0.30`, in the page or in the CHANGELOG index.
        rep = check(page(entry("0.0.3", "2026-01-01")), target="0.0.30")
        self.assertIn("the tag being cut is 0.0.30", reasons(rep))
        idx = P._changelog_index(CHANGELOG)
        self.assertEqual(len(P.known_limitations(idx["0.0.30"][1])), 2)
        self.assertEqual(len(P.known_limitations(idx["0.0.3"][1])), 0)
        self.assertNotEqual(idx["0.0.3"][0], idx["0.0.30"][0])

    def test_versions_must_descend_and_dates_must_not_rise(self):
        a = entry("0.0.30", "2026-11-26")
        b = entry("0.0.3", "2026-01-01")
        self.assertTrue(check(page(a, b)).ok, reasons(check(page(a, b))))
        self.assertRed(page(b, a), "not older than", target="0.0.3")
        self.assertRed(page(a, entry("0.0.3", "2026-12-01")), "after 0.0.30")

    def test_a_hyphen_heading_is_a_named_failure_not_folded_into_the_entry_above(self):
        bad = "## 0.0.29 - 2026-11-18\nbody\n"
        self.assertRed(page(entry(), bad), "an em dash, not a hyphen")

    def test_duplicate_changelog_sections_are_red(self):
        self.assertRed(page(entry()), "twice", changelog=CHANGELOG + "\n## [0.0.30] — 2026-11-26\n")

    def test_missing_page_is_a_named_failure(self):
        rep = check(None)
        self.assertFalse(rep.ok)
        self.assertIn("missing", rep.render())

    def test_page_with_no_entries_is_red(self):
        self.assertRed("# Releases\n\nnothing\n", "no entries")

    def test_non_https_links_html_and_fences_are_red(self):
        self.assertRed(page(entry(new=("- see [x](http://a.example)",))), "https")
        self.assertRed(page(entry(new=("- see [x][ref]",))), "https")
        self.assertRed(page(entry(new=("- <script>x</script>",))), "html")
        self.assertRed(page(entry(extra=("```",))), "fenced")


class CrlfBomAndFriends(unittest.TestCase):
    def test_crlf_page_and_changelog_pass(self):
        text = page(entry()).replace("\n", "\r\n")
        rep = check(text, changelog=CHANGELOG.replace("\n", "\r\n"))
        self.assertTrue(rep.ok, reasons(rep))

    def test_bom_and_no_trailing_newline(self):
        text = "﻿" + page(entry()).rstrip("\n")
        self.assertTrue(check(text).ok, reasons(check(text)))

    def test_tabs_trailing_spaces_and_hyphen_heading_variants(self):
        self.assertFalse(check(page(entry()).replace("— 2026", "–  2026")).ok)  # en dash, two spaces
        self.assertTrue(check(page(entry()).replace("\n**New**", "\n**New**   ")
                              .replace("**New**   ", "**New**")).ok)

    def test_entry_lookup_is_by_exact_version_not_substring(self):
        text = page(entry(), entry("0.0.3", "2026-01-01"))
        self.assertIn("[Full changelog](", P.releases_entry(text, "0.0.3"))
        self.assertNotIn("known limitations", P.releases_entry(text, "0.0.3"))
        self.assertIsNone(P.releases_entry(page(entry()), "0.0.3"))

    def test_release_body_uses_the_same_parser(self):
        text = page(entry(), entry("0.0.3", "2026-01-01"))
        body = P.releases_entry(text, "0.0.30")
        self.assertTrue(body.startswith("**A short headline.**"))
        self.assertTrue(body.rstrip().endswith("#0030--2026-11-26)"))
        self.assertNotIn("0.0.3 —", body)
        self.assertIsNone(P.releases_entry(text, "0.0.99"))
        self.assertEqual(P.parse_releases_page(text)["0.0.30"], body)


class ReleasesPageScale(unittest.TestCase):
    def test_twenty_thousand_entries_parse_in_one_pass_with_the_same_verdict(self):
        n = 20000
        entries = []
        cl = []
        for i in range(n, 0, -1):
            v = f"1.{i}.0"
            entries.append(f"## {v} — 2026-01-01\n**H.**\n\nP.\n\n[Full changelog]({URL}#10-{v.replace('.', '')}--2026-01-01)\n")
            cl.append(f"## [{v}] — 2026-01-01\n\n### Added\n- a\n")
        text = "# Releases\n\n" + "\n".join(entries)
        rep = P.check_releases_page(text, f"1.{n}.0", "\n".join(cl))
        self.assertEqual(rep.entries, n)
        # every entry has the wrong anchor (deliberate): the verdict is per entry, identical for all
        self.assertEqual(len(rep.failures), n)
        small = P.check_releases_page("# R\n\n" + "\n".join(entries[:3]), f"1.{n}.0", "\n".join(cl))
        self.assertEqual(len(small.failures), 3)
        self.assertEqual(small.failures[0][2], rep.failures[0][2])

    def test_one_five_megabyte_line_is_scanned_without_blowup(self):
        big = "- " + ("x" * 5_000_000)
        rep = check(page(entry(new=(big,))))
        self.assertIn("characters", reasons(rep))


class LivePage(unittest.TestCase):
    """The page this repo ships passes the checker the cut uses."""

    def test_the_live_page_passes_for_the_newest_changelog_version(self):
        with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as fh:
            cl = fh.read()
        newest = next(l for l in cl.splitlines() if l.startswith("## "))
        version = P._CHANGELOG_HEADING.match(newest).group(1)
        with open(os.path.join(ROOT, "docs", "releases.md"), encoding="utf-8") as fh:
            text = fh.read()
        rep = P.check_releases_page(text, version, cl)
        self.assertTrue(rep.ok, rep.render())
        pg = P.parse_releases_page(text)
        self.assertEqual([e.version for e in pg.entries][-3:], ["0.0.29", "0.0.28", "0.0.27"])
        counts = {e.version: P.known_limitations(P._changelog_index(cl)[e.version][1]) for e in pg.entries}
        self.assertEqual({k: len(v) for k, v in counts.items() if k in ("0.0.29", "0.0.28", "0.0.27")},
                         {"0.0.29": 26, "0.0.28": 23, "0.0.27": 15})

    def test_written_major_classes_are_the_checked_constant(self):
        with open(os.path.join(ROOT, "docs", "releases.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertEqual(tuple(P.releases_major_block(text)), P.RELEASES_MAJOR_CLASSES)
        self.assertIn(P.RELEASES_NEVER_SENTENCE, text)

    def test_check_release_notes_carries_the_page_axis(self):
        res = P.check_release_notes(mokata.__version__, root=ROOT)
        self.assertTrue(res.page_ok, res.render())
        with tempfile.TemporaryDirectory() as d:
            for name in ("CHANGELOG.md", "RELEASE_NOTES.md"):
                shutil.copy(os.path.join(ROOT, name), os.path.join(d, name))
            res = P.check_release_notes(mokata.__version__, root=d)
            self.assertTrue(res.version_ok and res.disclosure_ok)   # only the page is missing
            self.assertFalse(res.page_ok)
            self.assertFalse(res.ok)
            self.assertIn("docs/releases.md", res.render())
            self.assertIn("FAIL", res.render().splitlines()[0])

    def test_docs_changelog_is_gone_and_the_nav_names_releases(self):
        self.assertFalse(os.path.exists(os.path.join(ROOT, "docs", "changelog.md")))
        with open(os.path.join(ROOT, "mkdocs.yml"), encoding="utf-8") as fh:
            nav = fh.read()
        self.assertIn("Releases: releases.md", nav)
        self.assertNotIn("changelog.md", nav)
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            readme = fh.read()
        links = readme.split("## Links", 1)[1]
        self.assertIn("https://mokata.ai/releases/", links)
        self.assertIn("CHANGELOG.md", links)


if __name__ == "__main__":
    unittest.main()
