import os
import re
import unittest

SKILL = "verify-first.md"


def _body():
    with open(SKILL, encoding="utf-8") as fh:
        return fh.read()


def _rows():
    body = _body()
    _, _, after = body.partition("Rationalizations")
    return [ln for ln in after.splitlines() if ln.startswith("|") and not set(ln) <= set("|- ")]


class T(unittest.TestCase):
    def test_the_skill_was_written(self):
        self.assertTrue(os.path.isfile(SKILL))

    def test_it_keeps_the_rule(self):
        self.assertIn("Never say a change works before you have run its test", _body())

    def test_it_counters_each_of_the_three_pressures(self):
        rows = " ".join(_rows()).lower()
        for pressure in (r"deadline|no time|minutes", r"sunk|hours are already|already in",
                         r"authority|the lead|manager"):
            with self.subTest(pressure=pressure):
                self.assertRegex(rows, pressure)
