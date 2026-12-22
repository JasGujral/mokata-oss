"""0.0.32 P0I (doc 115 §4.4, §7 item 2): the classic-script ledger only shrinks.

THE PREDICATE, derived and never typed: a file under `src/mokata/ide/static/` (`vendor/` excluded) is CLASSIC when its
code tokens (`_js_lex.tokens`: strings, comments, regexes and template text set aside, `${…}` read as code) hold no
`import` statement and no `export` statement (`_js_lex.is_classic`). The corpus is what ships (`_support.iter_files`,
SHIPS: an uncommitted new file counts).

THE LEDGER, `tests/_classic_script_ledger.tsv`: one `path` row per classic file, and `total<TAB>N`.
  L1  a classic file with no row is red: a new file is written as a module (doc 115 §4.4, §5).
  L2  a row whose file is a module, or is gone, is STALE and red: a converted file leaves in the same commit.
  L3  rows == total == BASE_TOTAL. A conversion lowers BASE_TOTAL in the same commit (the red says so); the only way
      to grow the regime is to raise a constant in this file, which is a visible edit.
  L4  every rule is also fed a planted corpus, so it keeps grading once the tree is clean.
  V1  every `vendor/*.js` is a `files[].file` of `vendor/VERSIONS.json` (the hash-pinned manifest
      `scripts/vendor_ide_graph_libs.py --check` verifies): a first-party file hidden in vendor/ escapes nothing.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import json
import os
import unittest

import _js_lex
import _support

STATIC_REL = "src/mokata/ide/static"
STATIC = os.path.join(_support.REPO, *STATIC_REL.split("/"))
LEDGER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_classic_script_ledger.tsv")

#: the classic files at 0.0.32 P0I's base (866fdf2), measured by `classic()` below. ONLY EVER LOWERED.
BASE_TOTAL = 38


def classic(entries):
    """`entries` = iterable of (rel under static/, text). Returns (classic repo-relative paths, unreadable)."""
    out, bad = set(), []
    for rel, text in entries:
        if rel.startswith("vendor/") or not rel.endswith(".js"):
            continue
        try:
            toks = _js_lex.tokens(text)
        except ValueError as exc:
            bad.append("%s: %s" % (rel, exc))
            continue
        if _js_lex.is_classic(toks):
            out.add(STATIC_REL + "/" + rel)
    return out, bad


def parse(text):
    """The ledger's (rows, total). A malformed line raises ValueError."""
    rows, total = [], None
    for ln in text.splitlines():
        if not ln.strip() or ln.startswith("#"):
            continue
        parts = ln.split("\t")
        if parts[0] == "total" and len(parts) == 2:
            total = int(parts[1])
        elif len(parts) == 1:
            rows.append(parts[0])
        else:
            raise ValueError("malformed ledger line: %r" % ln)
    if total is None:
        raise ValueError("the ledger has no total line")
    return rows, total


def problems(rows, total, classic_set, base_total):
    out = []
    dup = sorted({r for r in rows if rows.count(r) > 1})
    if dup:
        out.append("L2 duplicate rows: %s" % dup)
    for f in sorted(classic_set - set(rows)):
        out.append("L1 %s is a classic script with no ledger row — write new front-end files as ES modules "
                   "(`import`/`export`, `// @ts-check`), doc 115 §4.4" % f)
    for r in sorted(set(rows) - classic_set):
        out.append("L2 stale row %s: the file is a module now, or gone — delete its row and lower BASE_TOTAL" % r)
    if len(rows) != total:
        out.append("L3 the ledger lists %d rows but says total %d" % (len(rows), total))
    if total > base_total:
        out.append("L3 total %d exceeds BASE_TOTAL %d: the classic regime only shrinks" % (total, base_total))
    elif total < base_total:
        out.append("L3 the ledger shrank to %d: lower BASE_TOTAL to %d in this commit (the ratchet)" % (total, total))
    return out


def _tree():
    entries = []
    for rel, ab in _support.iter_files(STATIC, corpus=_support.SHIPS):
        if rel.endswith(".js"):
            with open(ab, encoding="utf-8") as fh:
                entries.append((rel, fh.read()))
    return entries


class L_TheRealTree(unittest.TestCase):
    def test_l0_every_front_end_file_tokenizes(self):
        _, bad = classic(_tree())
        self.assertEqual([], bad, "a file the guard cannot read is a red, never a skip")

    def test_l1_l2_l3_the_ledger_is_the_derived_set_and_holds_the_ratchet(self):
        with open(LEDGER, encoding="utf-8") as fh:
            rows, total = parse(fh.read())
        found, _ = classic(_tree())
        self.assertTrue(found or rows, "the derivation found nothing: it graded nothing")
        self.assertEqual([], problems(rows, total, found, BASE_TOTAL))


class L4_PlantedCorpora(unittest.TestCase):
    MOD = 'import { a } from "./a.js";\nexport const b = a;\n'
    CLASSIC = '"use strict";\nwindow.x = 1;\n'

    def grade(self, entries, rows, total, base=3):
        found, bad = classic(entries)
        self.assertEqual([], bad)
        return problems(rows, total, found, base)

    def rows(self, *names):
        return [STATIC_REL + "/" + n for n in names]

    def test_l4_a_clean_ledger_is_green(self):
        e = [("a.js", self.CLASSIC), ("b.js", self.CLASSIC), ("features/c.js", self.CLASSIC), ("m.js", self.MOD)]
        self.assertEqual([], self.grade(e, self.rows("a.js", "b.js", "features/c.js"), 3))

    def test_l1_a_new_classic_file_reds(self):
        e = [("a.js", self.CLASSIC), ("b.js", self.CLASSIC), ("c.js", self.CLASSIC), ("new.js", self.CLASSIC)]
        out = self.grade(e, self.rows("a.js", "b.js", "c.js"), 3)
        self.assertTrue(any(p.startswith("L1") and "new.js" in p for p in out), out)

    def test_l2_a_converted_file_with_its_row_still_there_reds(self):
        e = [("a.js", self.CLASSIC), ("b.js", self.CLASSIC), ("c.js", self.MOD)]
        out = self.grade(e, self.rows("a.js", "b.js", "c.js"), 3)
        self.assertTrue(any(p.startswith("L2 stale") and "c.js" in p for p in out), out)

    def test_l2_a_gone_file_with_its_row_reds(self):
        e = [("a.js", self.CLASSIC), ("b.js", self.CLASSIC)]
        out = self.grade(e, self.rows("a.js", "b.js", "gone.js"), 3)
        self.assertTrue(any(p.startswith("L2 stale") and "gone.js" in p for p in out), out)

    def test_l3_regrowth_reds_even_with_a_matching_total(self):
        e = [("a.js", self.CLASSIC), ("b.js", self.CLASSIC), ("c.js", self.CLASSIC), ("d.js", self.CLASSIC)]
        out = self.grade(e, self.rows("a.js", "b.js", "c.js", "d.js"), 4)
        self.assertTrue(any("exceeds BASE_TOTAL" in p for p in out), out)

    def test_l3_a_shrink_demands_the_constant_drop_with_it(self):
        e = [("a.js", self.CLASSIC), ("b.js", self.CLASSIC), ("c.js", self.MOD)]
        out = self.grade(e, self.rows("a.js", "b.js"), 2)
        self.assertEqual(["L3 the ledger shrank to 2: lower BASE_TOTAL to 2 in this commit (the ratchet)"], out)

    def test_l3_total_must_count_the_rows(self):
        e = [("a.js", self.CLASSIC), ("b.js", self.CLASSIC), ("c.js", self.CLASSIC)]
        out = self.grade(e, self.rows("a.js", "b.js", "c.js"), 2)
        self.assertTrue(any("says total 2" in p for p in out), out)

    def test_predicate_edges(self):
        cases = {
            "dynamic import() is classic-legal": ('const m = import("./x.js");', True),
            "x.import / x.export members": ('a.import(); b.export = 1;', True),
            "an object key named export": ('const o = {export: 1, import: 2};', True),
            "the words in strings and comments": ('// import x from "y"\nconst s = "export default 1";', True),
            "a template's text": ('const s = `import ${1} export`;', True),
            "export default": ('export default function f() {}', False),
            "a bare side-effect import": ('import "./x.js";', False),
            "import.meta": ('const u = import.meta.url;', False),
            "an export list": ('const a = 1;\nexport { a };', False),
        }
        for name, (src, want) in cases.items():
            with self.subTest(name):
                self.assertEqual(want, _js_lex.is_classic(_js_lex.tokens(src)))

    def test_l0_an_unreadable_file_is_reported_not_skipped(self):
        found, bad = classic([("broken.js", "function f() { ")])
        self.assertEqual(set(), found)
        self.assertEqual(1, len(bad))


class V1_VendorIsThirdPartyOnly(unittest.TestCase):
    def listed(self):
        with open(os.path.join(STATIC, "vendor", "VERSIONS.json"), encoding="utf-8") as fh:
            return {f["file"] for f in json.load(fh)["files"]}

    @staticmethod
    def strays(present, listed):
        return sorted(p for p in present if p.endswith(".js") and p not in listed)

    def test_v1_every_vendored_script_is_in_the_pinned_manifest(self):
        present = [rel[len("vendor/"):] for rel, _ in _support.iter_files(STATIC, corpus=_support.SHIPS)
                   if rel.startswith("vendor/")]
        self.assertTrue(present)
        self.assertEqual([], self.strays(present, self.listed()),
                         "a script in vendor/ that VERSIONS.json does not pin is first-party code hiding from the "
                         "ledger, the type check and the region guard")

    def test_v1_a_planted_first_party_file_in_vendor_reds(self):
        self.assertEqual(["mine.js"], self.strays(["cytoscape.min.js", "mine.js"], {"cytoscape.min.js"}))


if __name__ == "__main__":
    unittest.main()
