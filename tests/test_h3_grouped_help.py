"""T4–T6 (0.0.31 H3): the findable surface reads the catalog.

T4  `mokata --help` opens with J2's start-here eight IN ORDER, then the nine groups, covering every
    command exactly once;
T5  README's command block and counts, and the CLI reference's grouped block, equal the catalog;
T6  SX-2 — commands whose help overlaps past `OVERLAP_MAX` name each other, and a `neighbour` key
    and the help's "(not `X`, which …)" clause agree, both directions.
"""
import argparse
import io
import os
import re
import unittest
from contextlib import redirect_stdout

import _support
from mokata import catalog
from mokata.cli import build_parser

#: J2 (DECISIONS.md), the ruling the help must follow — typed here ON PURPOSE: the test is what
#: holds `catalog.START_HERE` to the ruling, so it cannot read the constant it is checking.
J2 = ("setup", "tour", "brainstorm", "status", "doctor", "ide", "memory", "update")
_ROW = re.compile(r"^  (\S+)")
_HEAD = re.compile(r"^([a-z]+) — .*:$")
_NOT = re.compile(r"\(not `([a-z-]+)`, which ")


def _choices():
    for a in build_parser()._actions:
        if isinstance(a, argparse._SubParsersAction):
            return list(a.choices)
    return []


def _help_text():
    buf = io.StringIO()
    with redirect_stdout(buf):
        try:
            build_parser().parse_args(["--help"])
        except SystemExit:
            pass
    return buf.getvalue()


def parse_help(text):
    """(start-here names, {group: [names]}) from a rendered help screen."""
    start, groups, cur = [], {}, None
    for line in text.splitlines():
        if line == "start here:":
            cur = start
        elif _HEAD.match(line):
            g = _HEAD.match(line).group(1)
            cur = groups.setdefault(g, [])
        elif line.startswith("options:"):
            cur = None
        elif cur is not None and _ROW.match(line):
            cur.append(_ROW.match(line).group(1))
    return start, groups


class T4_TheHelpScreen(unittest.TestCase):
    def test_start_here_first_in_j2_order_then_nine_groups(self):
        text = _help_text()
        start, groups = parse_help(text)
        self.assertEqual(list(J2), start)
        self.assertLess(text.index("start here:"), min(text.index(f"\n{g} — ") for g in groups))
        self.assertEqual(list(catalog.GROUPS), list(groups))

    def test_every_command_once_under_its_group(self):
        _start, groups = parse_help(_help_text())
        listed = [n for ns in groups.values() for n in ns]
        self.assertEqual(sorted(_choices()), sorted(listed))
        self.assertEqual(len(listed), len(set(listed)))
        cat = catalog.load()
        for g, ns in groups.items():
            for n in ns:
                self.assertEqual(g, cat["units"][n]["group"], n)

    def test_parse_help_sees_a_swap(self):
        text = _help_text().replace("\n  tour ", "\n  TMP ").replace("\n  setup ", "\n  tour ") \
            .replace("\n  TMP ", "\n  setup ")
        self.assertNotEqual(list(J2), parse_help(text)[0])

    def test_catalog_start_here_is_j2(self):
        self.assertEqual(J2, tuple(catalog.START_HERE))


class T5_TheDocsBlocks(unittest.TestCase):
    def _block(self, rel, start, end):
        with open(os.path.join(_support.REPO, *rel.split("/")), encoding="utf-8") as fh:
            text = fh.read().replace("\r\n", "\n")
        i, j = text.index(start), text.index(end)
        return text[i:j + len(end)]

    def test_readme_block_is_the_catalog_render(self):
        self.assertEqual(catalog.readme_block(),
                         self._block("README.md", catalog.README_START, catalog.README_END))

    def test_readme_count_is_the_parser_count(self):
        block = self._block("README.md", catalog.README_START, catalog.README_END)
        n = int(re.search(r"The CLI has (\d+) commands", block).group(1))
        self.assertEqual(len(_choices()), n)
        per = sum(int(m) for m in re.findall(r"^- \*\*[a-z]+\*\* \((\d+)\)", block, re.M))
        self.assertEqual(n, per)

    def test_cli_reference_block_is_the_catalog_render(self):
        self.assertEqual(catalog.cli_md_block(), self._block(
            "docs/reference/cli.md", catalog.CLI_MD_START, catalog.CLI_MD_END))


def sx2_findings(cat):
    """Every SX-2 breach: an over-threshold pair that does not name each other, a `neighbour` the
    help does not phrase as "(not `X`, which …)", and a clause with no `neighbour` behind it."""
    out = []
    units = cat["units"]
    for _ov, a, b in catalog.overlap_pairs(cat):
        if units[a]["neighbour"] != b and units[b]["neighbour"] != a:
            out.append(f"{a} ~ {b}: overlap past {catalog.OVERLAP_MAX} and neither names the other")
    for n, u in units.items():
        if "cli" not in u["kinds"]:
            continue
        said = _NOT.findall(u["help"])
        if u["neighbour"] and u["neighbour"] not in said:
            out.append(f"{n}: neighbour {u['neighbour']} not phrased in its help")
        for x in said:
            if x != u["neighbour"]:
                out.append(f"{n}: help says (not `{x}`) with no neighbour key")
    return out


class T6_Neighbours(unittest.TestCase):
    def test_the_catalog_is_clean(self):
        self.assertEqual([], sx2_findings(catalog.load()))

    def test_a_blank_neighbour_on_sessions_reds(self):
        import copy
        cat = copy.deepcopy(catalog.load())
        cat["units"]["sessions"]["neighbour"] = ""
        self.assertIn("sessions: help says (not `windows`) with no neighbour key", sx2_findings(cat))

    def test_two_lookalike_commands_without_neighbours_red(self):
        import copy
        cat = copy.deepcopy(catalog.load())
        same = "list the live windows of this repo with id and phase"
        for n in ("export", "import"):
            cat["units"][n].update(help=same, neighbour="")
        self.assertTrue([f for f in sx2_findings(cat) if "export ~ import" in f
                         or "import ~ export" in f])


if __name__ == "__main__":
    unittest.main()
