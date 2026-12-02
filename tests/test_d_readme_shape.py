"""0.0.30 lane D (FR-3, §3g; matrix row 18) — the README's first screen is the first run.

The README's first screen holds three things: the tagline with one line of value, a recording slot
(a still stands in until the recording exists), and the install block. The install block is NOT a
typed copy: it is the plugin route's lines exactly as `scripts/directory_listing.py` holds them for
the current listing state (two lines while the community listing is pending), followed by the
literal `/mokata:setup full` — the line an in-session installer actually needs, since SessionStart
does not fire after `/plugin install`. `scripts/first_run_check.py` parses the block and CI runs it,
so the block a reader copies is the block the five-minute check executes.

Every size the README states renders from `fixes` (the one cost door), and the tour excerpt under
"What you get in five minutes" is re-generated here from the same fixture and must still be what the
tour prints.
"""

import _support  # noqa: F401  (puts src/ on the path)

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import directory_listing as DL  # noqa: E402
import first_run_check as FRC  # noqa: E402
from mokata import fixes  # noqa: E402


def _read(*rel):
    with open(os.path.join(ROOT, *rel), encoding="utf-8") as fh:
        return fh.read()


def _section(text, heading):
    """The body of `## <heading>` up to the next `## ` heading."""
    m = re.search(r"(?m)^## " + re.escape(heading) + r"\s*$", text)
    if m is None:
        return None
    rest = text[m.end():]
    nxt = re.search(r"(?m)^## ", rest)
    return rest[:nxt.start()] if nxt else rest


class ReadmeShape(unittest.TestCase):
    """Row 18: install block == the directory_listing render + `/mokata:setup full`."""

    def setUp(self):
        self.readme = _read("README.md")

    def test_the_install_block_is_the_listing_render_then_setup(self):
        self.assertEqual(FRC.expected_install_block(), FRC.readme_install_block(self.readme))

    def test_while_the_listing_is_pending_the_block_is_two_lines_then_setup(self):
        self.assertFalse(DL.LISTED)
        self.assertEqual(list(DL.INSTALL_COMMANDS) + ["/mokata:setup full"],
                         FRC.expected_install_block(listed=False))

    def test_the_listed_state_is_refused_until_directory_listing_states_its_line(self):
        if getattr(DL, "LISTED_INSTALL_COMMANDS", None):
            self.assertEqual(list(DL.LISTED_INSTALL_COMMANDS) + ["/mokata:setup full"],
                             FRC.expected_install_block(listed=True))
        else:
            with self.assertRaises(FRC.ReadmeShapeError):
                FRC.expected_install_block(listed=True)

    def test_the_parser_takes_the_FIRST_block_under_install(self):
        text = ("# t\n\n```text\nbefore install\n```\n\n## Install\n\nprose\n\n"
                "```text\nfirst line\nsecond line\n```\n\nmore\n\n```bash\nlast block\n```\n\n"
                "## Next\n\n```text\nelsewhere\n```\n")
        self.assertEqual(["first line", "second line"], FRC.readme_install_block(text))

    def test_no_block_under_install_is_a_refusal_not_an_empty_block(self):
        with self.assertRaises(FRC.ReadmeShapeError):
            FRC.readme_install_block("## Install\n\nno block here\n\n## Next\n\n```\nx\n```\n")
        with self.assertRaises(FRC.ReadmeShapeError):
            FRC.readme_install_block("# no install heading\n\n```\nx\n```\n")

    def test_the_install_heading_is_on_the_first_screen_after_tagline_and_recording(self):
        lines = self.readme.splitlines()
        install = next(i for i, l in enumerate(lines) if l.strip() == "## Install")
        self.assertLess(install, 30)
        head = "\n".join(lines[:install])
        self.assertIn("The memory + seatbelt for your AI coding agent.", head)
        self.assertIn(FRC.RECORDING_SLOT, head)

    def test_the_recording_slot_shows_the_still_until_the_recording_exists(self):
        lines = self.readme.splitlines()
        install = next(i for i, l in enumerate(lines) if l.strip() == "## Install")
        head = "\n".join(lines[:install])
        shown = FRC.RECORDING_SLOT if os.path.isfile(os.path.join(ROOT, FRC.RECORDING_SLOT)) \
            else FRC.RECORDING_STILL
        self.assertIn('src="%s"' % shown, head)
        self.assertTrue(os.path.isfile(os.path.join(ROOT, shown)), shown)

    def test_the_sentence_under_the_block_says_no_restart_reconnect_once_and_the_download(self):
        body = _section(self.readme, "Install")
        after = body.split("```", 2)[2]
        para = " ".join(after.strip().split("\n\n", 1)[0].split())
        self.assertIn("No restart", para)
        self.assertIn("Reconnect", para)
        self.assertEqual(1, para.count("Reconnect"), "the user is told exactly once")
        self.assertIn(fixes.PLUGIN_ENV_SIZE, para)
        measured = FRC.load_measured()
        self.assertIn(FRC.transfer_phrase(measured["plugin_env"]["bytes"]), para)

    def test_every_size_the_readme_states_renders_from_fixes(self):
        sizes = set(re.findall(r"~\d+ MB", self.readme))
        self.assertTrue(sizes, "the README states the download")
        self.assertLessEqual(sizes, {fixes.MODEL_SIZE, fixes.PLUGIN_ENV_SIZE,
                                     fixes.FULL_INSTALL_SIZE})
        self.assertIn(fixes.FULL_INSTALL_SIZE, self.readme)
        self.assertIn(fixes.MODEL_SIZE, self.readme)
        self.assertNotRegex(self.readme, r"about \d+ MB", "a size spelled outside the door")

    def test_the_cli_block_is_two_commands_and_no_doctor(self):
        self.assertEqual(['uv tool install "mokata[full]"', "mokata setup claude --mode full"],
                         FRC.readme_cli_block(self.readme))

    def test_uninstall_is_one_line_per_route_and_the_plugin_route_says_two_steps(self):
        body = _section(self.readme, "Install options")
        self.assertIsNotNone(body)
        flat = " ".join(body.split())
        self.assertIn("`mokata unsetup claude`", flat)
        self.assertIn("`/plugin uninstall mokata@mostack`", flat)
        self.assertIn("`uv tool uninstall mokata`", flat)
        plugin = next(l for l in body.splitlines() if "/plugin uninstall mokata@mostack" in l)
        self.assertLess(plugin.index("mokata unsetup claude"),
                        plugin.index("/plugin uninstall mokata@mostack"),
                        "plugin route: unsetup first, then the plugin uninstall (ruling D4)")

    def test_why_mokata_links_the_dated_comparison(self):
        body = _section(self.readme, "Why mokata")
        self.assertIn("docs/index.md#how-mokata-compares", body)
        self.assertIn("## How mokata compares", _read("docs", "index.md"))

    def test_the_readme_spells_no_internal_path(self):
        for leaf in ("build", "launch", "marketing", "talks"):     # spelled apart: a shipped .py
            self.assertNotIn("docs/" + leaf + "/", self.readme)    # names no internal path


class ComparisonIsSourced(unittest.TestCase):
    """`docs/index.md`'s comparison: every non-mokata row carries a linked source and a date, and
    no cell carries an adjective."""

    ADJECTIVES = ("best", "better", "fast", "faster", "easy", "easier", "simple", "powerful",
                  "robust", "seamless", "light", "lightweight", "great", "weak", "strong")

    def _rows(self):
        body = _section(_read("docs", "index.md"), "How mokata compares")
        self.assertIsNotNone(body)
        rows = [l for l in body.splitlines()
                if l.startswith("|") and not re.match(r"\|[-| ]+\|$", l)]
        self.assertGreater(len(rows), 2)
        return body, rows

    def test_every_table_states_its_source_link_and_date(self):
        body, _rows = self._rows()
        blocks = re.split(r"\n\s*\n", body)
        tables = [i for i, b in enumerate(blocks) if b.lstrip().startswith("|")]
        self.assertEqual(2, len(tables))
        for i in tables:
            source = blocks[i - 1]                  # the paragraph that introduces the table
            self.assertIn("Source:", source)
            link = r"\]\(https://github\.com/[^)]+\)"
            if not re.search(link, source):         # then every row links its own source
                for row in blocks[i].strip().splitlines()[2:]:
                    self.assertRegex(row.split("|")[1], link, "a row with no linked source")
            self.assertRegex(source, r"read[^.]*20\d\d-\d\d-\d\d|on 20\d\d-\d\d-\d\d",
                             "a comparison table with no date it was read")

    def test_no_cell_carries_an_adjective(self):
        _body, rows = self._rows()
        for row in rows[1:]:
            cells = [c.strip().lower() for c in row.strip("|").split("|")]
            for cell in cells:
                words = set(re.findall(r"[a-z]+", re.sub(r"\(https?://[^)]*\)", "", cell)))
                self.assertFalse(words & set(self.ADJECTIVES), "%r: %s" % (cell, words & set(
                    self.ADJECTIVES)))


@unittest.skipUnless(shutil.which("git"), "the tour reads git history; no git on PATH")
class TourExcerptIsReal(unittest.TestCase):
    """The README's "What you get in five minutes" excerpt is the tour's real output on the small
    fixture `first_run_check` generates — regenerated here, so a reworded tour reds the README."""

    def test_the_excerpt_is_what_the_tour_prints_on_the_small_fixture(self):
        from mokata.tour import run_tour
        body = _section(_read("README.md"), "What you get in five minutes")
        self.assertIsNotNone(body)
        m = re.search(r"```console\n(.*?)```", body, re.DOTALL)
        self.assertIsNotNone(m, "the excerpt is a console block")
        excerpt = [l for l in m.group(1).splitlines() if l.strip()]
        self.assertTrue(excerpt[0].startswith("> " + FRC.SETUP_LINE),
                        "the excerpt shows the command it came from")
        work = tempfile.mkdtemp(prefix="mk-d-readme-tour-")
        self.addCleanup(shutil.rmtree, work, True)
        repo = os.path.join(work, "shop")
        FRC.make_fixture(repo, files=FRC.README_FIXTURE_FILES)
        FRC.commit_fixture(repo)
        # what `/mokata:setup full` prints: the tour, labelled for the build setup starts next
        out = run_tour(repo, route=fixes.ROUTE_PLUGIN, setup_followup=True,
                       progress=lambda done, total: None).text.splitlines()
        at = 0
        for line in excerpt[1:]:
            while at < len(out) and out[at].rstrip() != line.rstrip():
                at += 1
            self.assertLess(at, len(out), "README excerpt line not in the tour's output, in "
                                          "order: %r" % line)


if __name__ == "__main__":
    unittest.main()
