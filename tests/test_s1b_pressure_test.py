"""0.0.31 S1b — skill-author pressure-tests a discipline skill (design cell 8).

Step 3b of `skill-author`: for a discipline skill, three read-only explorer subagents each apply one
pressure (deadline, sunk cost, authority); each excuse becomes a Rationalizations row and a
`--require` for its counter, so the draft stays RED until it carries them. The RED/GREEN engine is
unchanged: this is prose in the hand-authored command, held equal to its one constant.
"""
import os
import re
import unittest

import _support  # noqa: F401

from mokata import package_data_root
from mokata import skills as SK

TEMPLATE = os.path.join(str(package_data_root()), "templates", "commands", "skill-author.md")
PRESSURES = ("deadline", "sunk cost", "authority")


def _body():
    with open(TEMPLATE, encoding="utf-8") as fh:
        return fh.read()


class Cell8_PressureTest(unittest.TestCase):

    def test_the_template_carries_step_3b_between_red_green_and_the_write(self):
        body = _body()
        text = SK.UPGRADE_U_PRESSURE_TEST.strip()
        self.assertIn(text, body)
        self.assertLess(body.index("3. **Check it RED"), body.index(text))
        self.assertLess(body.index(text), body.index("4. **Write it**"))
        self.assertTrue(text.startswith("3b."))

    def test_three_pressures_each_by_a_read_only_explorer(self):
        text = SK.UPGRADE_U_PRESSURE_TEST
        for p in PRESSURES:
            with self.subTest(pressure=p):
                self.assertRegex(text, r"\*\*" + re.escape(p.capitalize()) + r"\*\*")
        self.assertIn("three", text)
        self.assertIn("`[mokata:explorer]`", text)
        self.assertIn("read-only", text)

    def test_each_excuse_becomes_a_row_and_a_require_so_the_draft_stays_red(self):
        text = SK.UPGRADE_U_PRESSURE_TEST
        self.assertIn("Rationalizations", text)
        self.assertIn("--require", text)
        self.assertIn("stays RED", text)


if __name__ == "__main__":
    unittest.main()
