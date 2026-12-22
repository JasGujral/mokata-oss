"""The published reference pages (`docs/reference/*.md`) carry no internal build-process code.

`test_cli_help_no_paren_codes` grades what argparse renders; this grades the published pages a user
reads next. Inline code is NOT exempt: a code in backticks is still a code. SHAPES are graded
everywhere (the mirror included), and a VOCABULARY is derived from the private tree when it is
there. Nothing here types a code list:

  * stage / lane / decision codes  `P0I`, `H3R1`, `H7b`, `D14`, `GR.S3`, and their lower case
  * hyphen-digit requirement ids   `RT-10`, `AX-3` (`rt-10` too)
  * UPPER-HYPHEN row ids           `ZZ-NOT-A-ROW`
  * a numbered build step          `Stage 12`, `stage-63`, `Phase 2`
  * a spec section                 `Part C`, `Parts D, L`, `Part 35d`
  * `doc NN` in any case or spacing, and the section sign
  * derived: every lane id named by a `docs/build/handoff/` file, and every row id of doc 84's first
    column. `docs/build/` is absent on the public mirror, where the shapes alone are graded; this
    file reads that tree and never copies a word of it, so it leaks nothing.

The text is NORMALISED before any shape is tried, so a code cannot hide behind its spelling: NFKC,
every Unicode hyphen and minus folded to `-`, every no-break or thin space to a space, zero-width
characters and soft hyphens deleted, and markdown emphasis markers (`_x_`, `**x**`, `~~x~~`) that
sit outside a word removed. An underscore INSIDE a word is an identifier (`audit_share`,
`test_d12_x.py`) and is left alone, as `\\b` would.

Case: a shape is matched case-insensitively wherever its lower-case form is not ordinary English
(`h5c`, `rt-10`, `Doc 84`). An all-letter row id is not: `read-only` and `opt-out` are words, so the
row-id shape and the all-letter vocabulary stay upper case. The lower-case tokens a page may carry
that the stage shape would otherwise take (`v2`, `bm25`, `sha256`, `fts5`) are listed in STANDARDS.

The allowance is keyed on (page, code[, line]) and holds only product vocabulary a user sees outside
the docs: `C1`-`C6` are the certification report's check ids, `T1` is the task id `migrate` prints,
`HARD-GATE` is printed in an imported record, `MUST-CONTAIN` is `--require` syntax. An allowance
with a line anchor holds only on the line that contains the anchor: cli.md's release-notes section
names `doc 84` and `stage 7` as examples of what that check refuses, and nowhere else may.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""
import os
import re
import unicodedata
import unittest

import _support

#: Not a letter, digit or underscore: `\b` over ASCII, which keeps `foo_h5c` an identifier.
_L, _R = r"(?<![A-Za-z0-9_])", r"(?![A-Za-z0-9_])"
#: A stage / lane / decision code: `L5`, `E2`, `H7b`, `P0I`, `H3R1`, `D14`, `GR.S3`; any case.
STAGE = _L + r"(?:[A-Za-z]{1,3}\.)?[A-Za-z]{1,3}\d{1,3}[A-Za-z]?\d{0,2}" + _R
#: A requirement id: `RT-10`, `AX-3`, `G3-EVIDENCE`; lower case only with a one- or two-character
#: prefix (`rt-10`), since `exit-2` and `top-3` are English, and not inside a slug (`removed-in-0018`).
HYPHEN_DIGIT = _L + r"(?:[A-Z][A-Z0-9]{0,3}|(?<!-)[A-Za-z][A-Za-z0-9]?)-\d+" + _R
#: A row id: two or more UPPER segments, `ZZ-NOT-A-ROW`, `QQ-SAMPLE-ROW`.
ROW_ID = _L + r"[A-Z][A-Z0-9]+(?:-[A-Z0-9]+)+" + _R
#: A numbered build step: `Stage 12`, `stage-63`, `Phase 2`.
STEP = _L + r"(?i:stages?|phases?)[ -]\d+[A-Za-z]?" + _R
#: A spec section: `Part C`, `Parts D, L`, `Parts F, G, I`, `Part 35d`, `Parts A6/H`. A bare capital
#: followed by a lower-case word is English (`the part I wrote`), not a section.
_PART_ID = r"(?:[A-Z]\d*(?![A-Za-z0-9_])(?! [a-z])|\d+[a-z]?(?![A-Za-z0-9_]))"
PART = _L + r"(?i:parts?) " + _PART_ID + r"(?:\s*(?:,|/|and)\s*" + _PART_ID + r")*"
#: `doc 84` in any case and spacing (`Doc 84`, `doc-84`, `doc #84`, `docs 84`), and the section sign.
DOC_REF = _L + r"(?i:docs?)[\s#-]*\d{2,3}" + _R + "|\u00a7"
SHAPES = re.compile("|".join((STAGE, HYPHEN_DIGIT, ROW_ID, STEP, PART, DOC_REF)))
#: Standards, formats and versions, not codes (matched case-insensitively, whole token).
STANDARDS = re.compile(r"(?i:(?:UTF|SHA|ISO)-?\d+|YYYY-MM-DD|FTS\d|SHA\d+|MD5|BM25|V\d+|X86|X64|ARM64|E2E)")
COMMENT = re.compile(r"<!--.*?-->", re.S)

#: Folded before matching: every Unicode hyphen and minus to `-`, every no-break / thin space to a
#: space, zero-width characters and the soft hyphen deleted.
_FOLD = {c: "-" for c in (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2015, 0x2212, 0xFE58, 0xFE63, 0xFF0D)}
_FOLD.update({c: " " for c in (0x00A0, 0x2007, 0x202F, 0x2009, 0x200A, 0x2008, 0x205F, 0x3000)})
_FOLD.update({c: None for c in (0x00AD, 0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF)})
#: A run of emphasis markers that does not sit between two word characters.
_EMPHASIS = re.compile(r"(?<![A-Za-z0-9])[_*~]+|[_*~]+(?![A-Za-z0-9])")


def normalise(text):
    """`text` as the shapes see it (see the module docstring)."""
    return _EMPHASIS.sub(" ", unicodedata.normalize("NFKC", text).translate(_FOLD))


#: Product vocabulary: (page, code) holds on the whole page, (page, code, anchor) only on a line
#: containing `anchor`. A code is never allowed everywhere.
_RELEASE_NOTES_EXAMPLE = "Section signs, `doc 84`, `stage 7`, row"
ALLOWED = {("docs/reference/harness-certification.md", f"C{i}") for i in range(1, 7)}
ALLOWED |= {("docs/reference/cli.md", "T1"),
            ("docs/reference/cli.md", "doc 84", _RELEASE_NOTES_EXAMPLE),
            ("docs/reference/cli.md", "stage 7", _RELEASE_NOTES_EXAMPLE),
            ("docs/reference/cli.md", "HARD-GATE"), ("docs/reference/skills.md", "HARD-GATE"),
            ("docs/reference/cli.md", "MUST-CONTAIN"),
            ("docs/reference/cli.md", "RED-GREEN"), ("docs/reference/skills.md", "RED-GREEN-REFACTOR")}

_BUILD = os.path.join(_support.REPO, "docs", "build")


def derived_vocabulary():
    """Lane ids and doc-84 row ids read from the private tree; the empty set where it is absent."""
    out, lanes = set(), set()
    if not os.path.isdir(_BUILD):
        return out
    # TRACKED: docs/build is internal, so SHIPS (the sync's excludes) holds none of it; the question is what the private index carries
    for rel, ab in _support.iter_files(_BUILD, corpus=_support.TRACKED, skip_dirs=("archive",)):
        base = os.path.basename(rel)
        if rel.startswith("handoff/"):
            m = re.match(r"\d{2,4}-([A-Za-z0-9]+)(?:-[A-Z]+)?\.", base)
            if m and "/" not in rel[len("handoff/"):]:
                lanes.add(m.group(1))
        elif base.startswith("84-") and base.endswith(".md") and "/" not in rel:
            with open(ab, encoding="utf-8") as fh:
                for line in fh:
                    m = re.match(r"\|\s*\*{0,2}`?([A-Z][A-Z0-9]+(?:-[A-Z0-9]+)*)`?", line)
                    if m and re.search(r"[-0-9]", m.group(1)):  # a bare `CLI` is public vocabulary
                        out.add(m.group(1))
    return {w for w in out | lanes if w.upper() == w and len(w) >= 2 and not STANDARDS.fullmatch(w)}


def _vocab_re(vocab):
    """One regex over the vocabulary. An entry with a digit is matched in any case (`h3r1`); an
    all-letter entry (`SELF-HOST`, `SPLIT`) only as written, since its lower case is English."""
    if not vocab:
        return None
    alt = []
    for w in sorted(vocab, key=len, reverse=True):
        alt.append("(?i:%s)" % re.escape(w) if re.search(r"\d", w) else re.escape(w))
    return re.compile(r"(?<![A-Za-z0-9_-])(?:" + "|".join(alt) + r")(?![A-Za-z0-9_-])")


VOCAB = derived_vocabulary()
VOCAB_RE = _vocab_re(VOCAB)


def pages():
    root = os.path.join(_support.REPO, "docs", "reference")
    return ["docs/reference/" + rel for rel, _ab in _support.iter_files(root, corpus=_support.SHIPS) if rel.endswith(".md")]


def _allowed(rel, hit, raw_line):
    if (rel, hit) in ALLOWED:
        return True
    return any(len(a) == 3 and a[0] == rel and a[1] == hit and a[2] in raw_line for a in ALLOWED)


def findings(rel, text, vocab_re=VOCAB_RE):
    hits = set()
    for raw in COMMENT.sub("", text).splitlines():
        line = normalise(raw)
        found = {m.group(0) for m in SHAPES.finditer(line) if not STANDARDS.fullmatch(m.group(0))}
        if vocab_re is not None:
            found |= {m.group(0) for m in vocab_re.finditer(line)}
        hits |= {h for h in found if not _allowed(rel, h, raw)}
    return sorted(hits)


#: Every class a page has carried or a reviewer has planted; each must red on its own.
PLANTS = (
    # stage / lane / decision codes, any case, any wrapping
    "the hint is off per H7b", "a row (L5)", "set `E2/E3`", "per P0I", "see H3R1", "decision D14",
    "J2 ruled", "lane H5c", "the W5 wave", "`GR.S3`", "**P0I**", "<sub>W5</sub>", "P0I's", "D14a",
    "[H3R1](x)", "| D17 | x |", "lane h5c", "per p0i", "_H5c_", "__P0I__", "*h5c*", "~~H5c~~",
    "H3\u200bR1", "P0\u00adI",
    # requirement ids, Unicode hyphens included
    "see RT-10", "as AX-3 says", "G3-EVIDENCE", "OSS-1", "D-14", "see rt-10", "RT\u201110",
    "RT\u201010", "RT\u201310", "AX\u22123", "RT\uff0d10",
    # row ids
    "the ZZ-NOT-A-ROW row", "QQ-SAMPLE-ROW", "ZZ\u2011NOT\u2011A\u2011ROW",
    # numbered build steps and spec sections
    "Stage 12", "(Stage 54b)", "the Stage-63 agents", "stage 7", "Phase 2", "Part C", "(Part C)",
    "Parts D, L", "Parts F, G, I", "Part 35d", "Parts A6/H, J",
    # doc refs and the section sign
    "doc 84 says", "Doc 84", "DOC 84", "doc\u00a084", "doc  84", "doc-84", "doc #84", "docs 84",
    "\u00a77b",
)


class ReferencePagesCarryNoInternalCodes(unittest.TestCase):
    def test_the_walk_reaches_every_page(self):
        names = {os.path.basename(p) for p in pages()}
        self.assertTrue({"cli.md", "manifest.md", "skills.md", "mcp-tools.md", "command-surfaces.md",
                         "platform-support.md"} <= names, names)

    def test_no_page_carries_a_code(self):
        bad = {}
        for rel in pages():
            with open(os.path.join(_support.REPO, rel), encoding="utf-8") as fh:
                f = findings(rel, fh.read())
            if f:
                bad[rel] = f
        self.assertEqual({}, bad)

    def test_a_planted_code_reds(self):
        for text in PLANTS:
            with self.subTest(plant=text):
                self.assertTrue(findings("docs/reference/manifest.md", text, vocab_re=None), text)

    def test_the_example_allowance_holds_on_its_line_only(self):
        self.assertEqual([], findings("docs/reference/cli.md", "x. " + _RELEASE_NOTES_EXAMPLE + " ids"))
        self.assertEqual(["doc 84"], findings("docs/reference/cli.md", "as doc 84 says"))
        self.assertEqual(["stage 7"], findings("docs/reference/cli.md", "in stage 7"))
        self.assertEqual(["doc 84", "stage 7"], findings("docs/reference/manifest.md", _RELEASE_NOTES_EXAMPLE))

    def test_the_derived_vocabulary_reds_a_lane_and_a_row_id(self):
        v = _vocab_re({"QXL", "Q9X", "ZZ-SAMPLE"})
        self.assertEqual(["QXL"], findings("docs/reference/cli.md", "the QXL lane", v))
        self.assertEqual(["ZZ-SAMPLE"], findings("docs/reference/cli.md", "see ZZ-SAMPLE", v))
        self.assertEqual(["ZZ-SAMPLE"], findings("docs/reference/cli.md", "see ZZ\u2011SAMPLE", v))
        self.assertEqual(["q9x"], findings("docs/reference/cli.md", "the q9x wave", v))
        self.assertEqual([], findings("docs/reference/cli.md", "Qxlx, qxl and zz-sample", v))

    @unittest.skipUnless(VOCAB, "docs/build/ is absent here (the public mirror): the shapes are graded alone")
    def test_the_vocabulary_is_read_from_the_private_tree(self):
        self.assertGreater(len(VOCAB), 20)
        self.assertTrue(any(re.search(r"\d", w) for w in VOCAB))
        self.assertTrue(any("-" in w for w in VOCAB))

    def test_the_allowance_is_per_page(self):
        self.assertEqual([], findings("docs/reference/harness-certification.md", "check C3"))
        self.assertEqual(["C3"], findings("docs/reference/cli.md", "check C3"))
        self.assertEqual(["T1"], findings("docs/reference/manifest.md", "task T1"))

    def test_plain_words_pass(self):
        for text in ("Python 3.12, UTF-8, utf-8, HTTP, ISO-8601, sqlite3, python3, the CLI and IDE",
                     "v2 schema, v1, bm25, sha256, SHA-256, fts5, e2e, x86, arm64",
                     "read-only, opt-out, an exit-2 block, [x](y.md#removed-in-0018), the top-3 hits, five stages, a stage badge",
                     "the part I wrote, part of the run, in part", "the pipeline-stage badge",
                     "`audit_share`, `tools_load`, `tests/test_d12_harness_cert_matrix.py`",
                     "**bold** and _emphasis_ and ~~gone~~", "brainstorm Lens-1, Lens 1",
                     "documents, docstring, doc comments", "Phase one, stage two"):
            with self.subTest(text=text):
                self.assertEqual([], findings("docs/reference/manifest.md", text), text)


if __name__ == "__main__":
    unittest.main()
