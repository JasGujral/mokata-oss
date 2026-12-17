"""0.0.30 F3 (REDACT-RESIDUAL-SHAPES (b)) — a secret split across lines by string concatenation
is judged on its glued view (rows 23, 24).

Business rules — what must be true for the person:
  * A credential split over 2, 3 or 5 lines (`" +`, a `\\` continuation, two literals side by side)
    is blocked, and EVERY line it spans is flagged and replaced by the line redactor — pieces under
    the 20-char floor, or a vendor prefix on one line and its body on the next, no longer pass.
  * Recording the glued token as a false positive (`mokata secret ignore`) suppresses every line
    of that chain, in that file only.
  * Only CONCATENATION joins: a list, a call's arguments or a hash list one per line (`,`) is never
    glued; this repo's own `src/`, `tests/` and `docs/` gain no finding; a million-line file of
    joinable fragments is judged in linear time with one bounded chain held at once.

Every secret-shaped value here is GENERATED at runtime from a seed: a literal one would be one.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import os
import random
import string
import tempfile
import time
import unittest
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)

from mokata.govern import secret_ignore as SI
from mokata.govern import secrets_scan

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALNUM = string.ascii_letters + string.digits


def _token(seed: str, n: int) -> str:
    rnd = random.Random(seed)
    while True:
        t = "".join(rnd.choice(ALNUM) for _ in range(n))
        if any(c.isdigit() for c in t) and any(c.isalpha() for c in t):
            return t


def _pieces(value: str, k: int):
    step = -(-len(value) // k)
    return [value[i:i + step] for i in range(0, len(value), step)]


def _plus(value: str, k: int) -> str:
    """`x = "a" +\\n    "b" +\\n    "c"` — a `+` at every junction."""
    ps = _pieces(value, k)
    body = " +\n    ".join(f'"{p}"' for p in ps)
    return f"CONFIG = {body}\nOTHER = 1\n"


def _backslash(value: str, k: int) -> str:
    """A literal continued by `\\` at the end of each line (C, shell, Python)."""
    ps = _pieces(value, k)
    return "x = 0\nKEY = \"" + "\\\n".join(ps) + "\"\ny = 1\n"


def _implicit(value: str, k: int) -> str:
    """Adjacent literals, one per line, inside parentheses (Python's implicit concatenation)."""
    ps = _pieces(value, k)
    inner = "\n    ".join(f'"{p}"' for p in ps)
    return f"VALUE = (\n    {inner}\n)\n"


SHAPES = {"plus": _plus, "backslash": _backslash, "implicit": _implicit}


# ---- round 2 (V3): ordinary formatting between the pieces — a trailing comment on a junction
# line, a blank line, a comment-only line. Each returns (text, the lines that hold no piece).

def _plus_comment(value: str, k: int, mark: str = "#"):
    ps = _pieces(value, k)
    body = f" +  {mark} part\n    ".join(f'"{p}"' for p in ps)
    return f"CONFIG = {body}\nOTHER = 1\n"


def _implicit_comment(value: str, k: int, mark: str = "#"):
    ps = _pieces(value, k)
    inner = "\n    ".join(f'"{p}"  {mark} part {i}' for i, p in enumerate(ps))
    return f"VALUE = (\n    {inner}\n)\n"


def _implicit_blank(value: str, k: int):
    ps = _pieces(value, k)
    inner = "\n\n    ".join(f'"{p}"' for p in ps)
    return f"VALUE = (\n    {inner}\n)\n"


def _plus_blank(value: str, k: int):
    ps = _pieces(value, k)
    body = " +\n\n    ".join(f'"{p}"' for p in ps)
    return f"CONFIG = {body}\nOTHER = 1\n"


def _implicit_comment_line(value: str, k: int, mark: str = "#"):
    ps = _pieces(value, k)
    inner = f"\n    {mark} the next part\n    ".join(f'"{p}"' for p in ps)
    return f"VALUE = (\n    {inner}\n)\n"


FORMATTED = {
    "plus-comment-hash": _plus_comment,
    "plus-comment-slashes": lambda v, k: _plus_comment(v, k, "//"),
    "implicit-comment": _implicit_comment,
    "implicit-blank": _implicit_blank,
    "plus-blank": _plus_blank,
    "implicit-comment-line": _implicit_comment_line,
}


class Blocks(unittest.TestCase):
    """Row 23 — 2/3/5-line splits: every line flagged and redacted; ignore keyed on the glue."""

    def cases(self):
        guess = _token("f3-guess", 40)                       # a generated-looking 40-char token
        vendor = "gh" + "p_" + _token("f3-vendor", 36)        # a vendor prefix and its body
        for shape, make in SHAPES.items():
            for k in (2, 3, 5):
                for what, value in (("guess", guess), ("vendor", vendor)):
                    yield shape, k, what, value, make(value, k)

    def test_every_line_of_the_split_is_flagged(self):
        for shape, k, what, value, text in self.cases():
            with self.subTest(shape=shape, lines=k, what=what):
                ps = _pieces(value, k)
                self.assertTrue(all(len(p) < 20 for p in ps) or k == 2)
                alone = [f for ln in text.splitlines() for f in (secrets_scan._scan_signatures(ln)
                                                                 + secrets_scan._scan_entropy(ln))]
                if k > 2:
                    self.assertEqual([], alone, "a piece was caught alone: not a split case")
                found = secrets_scan.scan(text)
                lines = sorted({f.line for f in found})
                piece_lines = [i for i, ln in enumerate(text.splitlines(), 1)
                               if any(p in ln for p in ps)]
                self.assertEqual(piece_lines, lines, found)
                self.assertTrue(all("split across lines" in f.detail for f in found
                                    if f.line in piece_lines and f.detail.startswith("split")))

    def test_a_line_the_chain_runs_on_to_is_not_a_piece(self):
        """A trailing `+` runs the chain on to the next line; when that line holds no piece
        (`next_legit = 1`), it is not flagged and the redactor leaves it."""
        from mokata.ide.usages import redact_text
        value = _token("f3-runon", 40)
        ps = _pieces(value, 3)
        text = "CONFIG = " + " +\n    ".join(f'"{p}"' for p in ps) + " +\nnext_legit = 1\n"
        found = secrets_scan.scan(text)
        self.assertEqual([1, 2, 3], sorted({f.line for f in found}), found)
        out, _n = redact_text(text, "src/x.py")
        self.assertEqual("next_legit = 1", out.splitlines()[-1])
        for p in ps:
            self.assertNotIn(p, out)

    def test_the_line_redactor_replaces_every_piece(self):
        from mokata.ide.usages import redact_text
        for shape, k, what, value, text in self.cases():
            with self.subTest(shape=shape, lines=k, what=what):
                out, n = redact_text(text, "src/x.py")
                for p in _pieces(value, k):
                    self.assertNotIn(p, out)
                self.assertEqual(len(text.splitlines()), len(out.splitlines()))
                self.assertGreaterEqual(n, k)

    def test_the_ignore_keys_on_the_glued_token_in_that_file_only(self):
        value = _token("f3-ignore", 40)
        text = _plus(value, 3)
        found = secrets_scan.scan(text, path="src/p.py")
        tokens = {f.token for f in found if f.token}
        self.assertEqual({value}, tokens)
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            from mokata.init import init_repo
            init_repo(root=d, profile="minimal", assume_yes=True, out=lambda *a, **k: None)
            os.makedirs(os.path.join(d, "src"))
            with open(os.path.join(d, "src", "p.py"), "w", encoding="utf-8") as fh:
                fh.write(text)
            self.assertIsNotNone(SI.add_ignore(d, value, "src/p.py", reason="fixture",
                                               assume_yes=True, out=lambda *_a: None))
            store = SI.IgnoreStore.load(d)
            self.assertEqual([], secrets_scan.scan(text, path="src/p.py", ignores=store))
            self.assertTrue(secrets_scan.scan(text, path="src/q.py", ignores=store))

    def test_a_vendor_shape_split_is_never_ignorable(self):
        value = "gh" + "p_" + _token("f3-firm", 36)
        found = secrets_scan.scan(_plus(value, 3), path="src/p.py")
        self.assertTrue(found)
        self.assertTrue(any(f.layer == "signature" for f in found))
        self.assertFalse(any(SI.is_ignorable(f) for f in found if f.layer == "signature"))


class FormattingBetweenPieces(unittest.TestCase):
    """Row 23b (round 2, V3) — a comment after a junction (`#`, `//`), a blank line, or a
    comment-only line between the pieces does not break the chain: every piece line is flagged and
    redacted, and a line that holds no piece (the blank, the comment-only line) is not."""

    def cases(self):
        guess = _token("f3b-guess", 40)
        vendor = "gh" + "p_" + _token("f3b-vendor", 36)
        for shape, make in FORMATTED.items():
            for k in (2, 3, 5):
                for what, value in (("guess", guess), ("vendor", vendor)):
                    yield shape, k, what, value, make(value, k)

    def test_every_piece_line_is_flagged_and_only_those(self):
        for shape, k, what, value, text in self.cases():
            with self.subTest(shape=shape, lines=k, what=what):
                ps = _pieces(value, k)
                found = secrets_scan.scan(text)
                piece_lines = [i for i, ln in enumerate(text.splitlines(), 1)
                               if any(p in ln for p in ps)]
                self.assertEqual(piece_lines, sorted({f.line for f in found}), found)

    def test_the_line_redactor_replaces_every_piece_and_keeps_the_rest(self):
        from mokata.ide.usages import redact_text
        for shape, k, what, value, text in self.cases():
            with self.subTest(shape=shape, lines=k, what=what):
                out, _n = redact_text(text, "src/x.py")
                for p in _pieces(value, k):
                    self.assertNotIn(p, out)
                kept = [a for a, b in zip(text.splitlines(), out.splitlines()) if a == b]
                self.assertTrue(all(not any(p in ln for p in _pieces(value, k)) for ln in kept))
                for ln in text.splitlines():
                    if not ln.strip() or ln.strip().startswith(("#", "//")):
                        self.assertIn(ln, out.splitlines(), "a line with no piece was redacted")

    def test_a_comment_never_joins_two_statements(self):
        """Only a concatenation joins: a comment or blank line between two ASSIGNMENTS of separate
        literals glues nothing (each assignment line ends in a quote, the next starts with a
        name)."""
        value = _token("f3b-two", 40)
        ps = _pieces(value, 2)
        text = f'A = "{ps[0]}"  # first\n\nB = "{ps[1]}"  // second\n'
        self.assertEqual([], secrets_scan._scan_joined(text))

    def test_a_comment_marker_inside_a_literal_is_text(self):
        for line, code in (('a = "x # y"  # c', 'a = "x # y"'),
                           ("b = 'u // v' +  // w", "b = 'u // v' +"),
                           ('c = "q \\" # still" # gone', 'c = "q \\" # still"'),
                           ("# only a comment", ""),
                           ('d = "no comment"', 'd = "no comment"')):
            with self.subTest(line=line):
                self.assertEqual(code, secrets_scan._code_of(line))

    def test_a_quote_inside_a_comment_is_not_a_piece_edge(self):
        """`#` inside a literal is text, not a comment; a comment's own quotes do not join."""
        value = _token("f3b-hash", 40)
        ps = _pieces(value, 3)
        text = (f'X = "{ps[0]}#{ps[1]}" +  # see "notes"\n'
                f'    "{ps[2]}"\n')
        found = secrets_scan.scan(text)
        self.assertEqual([1, 2], sorted({f.line for f in found}), found)


class OnlyConcatenationJoins(unittest.TestCase):
    """M7 — a `,` never joins: list items, call arguments and a hash list stay separate."""

    def test_a_list_one_item_per_line_is_not_glued(self):
        value = _token("f3-list", 40)
        ps = _pieces(value, 4)
        for text in ("ITEMS = [\n" + "".join(f'    "{p}",\n' for p in ps) + "]\n",
                     "call(\n" + ",\n".join(f'    "{p}"' for p in ps) + ")\n",
                     "\n".join(f"{p}" for p in ps) + "\n"):
            with self.subTest(text=text[:20]):
                self.assertEqual([], secrets_scan._scan_joined(text))

    def test_a_word_and_hash_corpus_stays_clean(self):
        rnd = random.Random("f3-corpus")
        words = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel"]
        lines = []
        for i in range(400):
            h = "".join(rnd.choice("0123456789abcdef") for _ in range(40))
            lines.append(f'    "{rnd.choice(words)}-{i}": "{h}",')
        text = "TABLE = {\n" + "\n".join(lines) + "\n}\n"
        self.assertEqual([], secrets_scan._scan_joined(text))


class OwnTreeClean(unittest.TestCase):
    """Row 24 — the joined view adds no finding over this repo's `src/`, `tests/` and `docs/`."""

    def test_no_new_finding_over_the_repo(self):
        # "Does the joined view false-positive on what this repo is?" is a
        # question about what it TRACKS: an untracked probe file or a build output under one of
        # these folders must not red it, and the index drops them by construction (no hand-kept
        # `__pycache__` / `node_modules` prune). `build` stays skipped, as it always was here.
        hits = []
        # TRACKED: the question is what the repo tracks (the index, by design, since before M0).
        for rel, p in _support.iter_files(ROOT, _support.TRACKED, skip_dirs=("build",)):
            if rel.split("/", 1)[0] not in ("src", "tests", "docs"):
                continue
            try:
                with open(p, encoding="utf-8") as fh:
                    text = fh.read()
            except (UnicodeDecodeError, OSError):
                continue
            hits += [(rel, x.line) for x in secrets_scan._scan_joined(text)]
        self.assertEqual([], hits)


class Scale(unittest.TestCase):
    """Row 24 — a million joinable fragments: linear, one chain of at most 8 pieces held."""

    def test_a_million_fragment_lines_is_linear_with_one_bounded_chain(self):
        frag = '    "ab12" +\n'
        text = "X = (\n" + frag * 1_000_000 + '    "z")\n'
        seen = []
        real = secrets_scan._judge_chain

        def spy(lines, a, b, parts):
            seen.append(len(parts))
            return real(lines, a, b, parts)
        with mock.patch.object(secrets_scan, "_judge_chain", spy):
            t0 = time.monotonic()
            got = secrets_scan._scan_joined(text)
            took = time.monotonic() - t0
        self.assertEqual([], got)
        self.assertLessEqual(max(seen), secrets_scan._JOINED_PIECES)
        self.assertGreater(len(seen), 1_000_000 // secrets_scan._JOINED_PIECES)
        small = "X = (\n" + frag * 100_000 + '    "z")\n'
        with mock.patch.object(secrets_scan, "_judge_chain", real):
            t1 = time.monotonic()
            secrets_scan._scan_joined(small)
            took_small = time.monotonic() - t1
        self.assertLess(took, max(took_small, 0.05) * 30, "not linear in the line count")
        print(f"\n[F3] 1M joinable lines: {took:.1f} s; 100k: {took_small:.2f} s")


if __name__ == "__main__":
    unittest.main()
