"""0.0.32 P0I r1 (M1): `_js_lex.tokens` keeps its token stream when it is split into helpers (X2's 100-line limit).

The stream over every first-party IDE script was diffed before and after the split (identical); these cases pin the
edges the split touched, so the next edit to a helper reds here and not in a guard that merely reads the stream.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import unittest

import _js_lex
import _support  # noqa: F401 — the one import on every test module's path (the interpreter preflight)


def kv(src):
    return [(t.kind, t.value) for t in _js_lex.tokens(src)]


class TokenStream(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual([("name", "a"), ("punc", "="), ("num", "1.5e+3"), ("punc", ";"), ("str", "x\\'y")],
                         kv("a = 1.5e+3; 'x\\'y'"))

    def test_comments_are_dropped_and_lines_counted(self):
        toks = _js_lex.tokens("// c\n/* a\nb */ x\ny")
        self.assertEqual([("x", 3), ("y", 4)], [(t.value, t.line) for t in toks])

    def test_regex_versus_division(self):
        self.assertEqual([("name", "a"), ("punc", "/"), ("name", "b"), ("punc", "/"), ("name", "c")], kv("a / b / c"))
        self.assertEqual([("name", "x"), ("punc", "="), ("re", "/[/]a/gi")], kv("x = /[/]a/gi"))

    def test_templates_read_their_expressions_as_code(self):
        self.assertEqual([("tpl", "a"), ("name", "b"), ("tpl", "c"), ("name", "d"), ("tpl", "")], kv("`a${b}c${d}`"))
        self.assertEqual([("tpl", "x\\`"), ("punc", "{"), ("punc", "}"), ("tpl", "")], kv("`x\\`${{}}`"))

    def test_punctuators_take_the_longest_match(self):
        self.assertEqual(["?.", "??=", "...", "=>", ">>>="], [v for _, v in kv("?. ??= ... => >>>=")])

    def test_unreadable_input_raises(self):
        for src in ("'a", "/* x", "`a", "(]", "}", "{", "a ` ", "x = /a\n/", "a \x00"):
            with self.subTest(src):
                with self.assertRaises(ValueError):
                    _js_lex.tokens(src)


if __name__ == "__main__":
    unittest.main()
