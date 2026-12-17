"""Every rendered `mokata … --help` is free of internal stage and row codes such as `L5`, `E2/E3`,
`F4` or `GR.S3`.

0.0.31 cut verifier M4: the SX-4 detector's `lane-code` kind is a Releases-page kind (model-facing
prose legitimately carries short codes), so codes reached the help a user reads. This grades the
class on the surface a user actually sees: the help argparse renders, for every parser, nested ones
included. The re-verify widened the shape from the parenthesised form to bare and dotted codes.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import argparse
import re
import unittest

import _support  # noqa: F401

from mokata.cli import build_parser

#: A stage/row code: `L5`, `E2`, `F4`, `GR.S3`, `SL.S3`.
CODE = re.compile(r"\b(?:[A-Z]{1,3}\.)?[A-Z]{1,2}\d{1,2}\b")
#: `D1` in `spec amend`'s help is the user's own deferred-item id, an example of what they type.
ALLOWED = {("mokata spec amend", "D1")}


def _parsers(parser, path=("mokata",)):
    yield path, parser
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                yield from _parsers(sub, path + (name,))


class EveryHelpIsFreeOfInternalCodes(unittest.TestCase):

    def test_no_rendered_help_carries_a_code(self):
        found = []
        for path, p in _parsers(build_parser()):
            where = " ".join(path)
            for m in CODE.finditer(p.format_help()):
                if (where, m.group(0)) not in ALLOWED:
                    found.append("%s: %s" % (where, m.group(0)))
        self.assertEqual([], found)

    def test_the_walk_reaches_nested_parsers(self):
        paths = {" ".join(p) for p, _ in _parsers(build_parser())}
        self.assertIn("mokata progress review-status", paths)
        self.assertGreater(len(paths), 50)

    def test_the_detector_sees_the_shapes(self):
        for text in ("gate (L5)", "review (E2/E3)", "F4 output", "GR.S3: accept", "runs (SL.S3)"):
            self.assertTrue(CODE.search(text), text)
        self.assertFalse(CODE.search("Python 3.12, UTF-8 and HTTP"))


if __name__ == "__main__":
    unittest.main()
