"""0.0.31 S1b — onboard maps the code before it asks for rules (design cell 7).

On an existing repository with no captured rules, onboard's first step maps the code read-only
(`mokata bootstrap`, `mokata query` on its top symbols), shows the map, then asks for rules anchored
to it. The step precedes the first rules question, in the registry prompt and in both shipped
renderings, and names only read-only commands.
"""
import os
import re
import unittest

import _support  # noqa: F401

from mokata import package_data_root
from mokata import skills as SK
from mokata.onboard import ONBOARD_PROTOCOL

PKG = str(package_data_root())
RENDERED = (os.path.join(PKG, "templates", "commands", "onboard.md"),
            os.path.join(PKG, "skills", "onboard", "SKILL.md"))
#: The only commands the map step may name: each reads, none writes code, memory or config.
READ_ONLY = ("mokata bootstrap", "mokata query", "mokata memory --kind", "git ls-files")
FIRST_RULES_QUESTION = "1. **Rules**"


def _map_step(text):
    return text[text.index(SK.UPGRADE_U_ONBOARD_MAP.strip()):][:len(SK.UPGRADE_U_ONBOARD_MAP)]


class Cell7_OnboardMapsFirst(unittest.TestCase):

    def test_the_map_step_precedes_the_first_rules_question_everywhere(self):
        bodies = [("prompt", ONBOARD_PROTOCOL)]
        for path in RENDERED:
            with open(path, encoding="utf-8") as fh:
                bodies.append((os.path.basename(path), fh.read()))
        for name, body in bodies:
            with self.subTest(body=name):
                self.assertIn(SK.UPGRADE_U_ONBOARD_MAP.strip(), body)
                self.assertLess(body.index(SK.UPGRADE_U_ONBOARD_MAP.strip()),
                                body.index(FIRST_RULES_QUESTION))

    def test_it_names_only_read_only_commands(self):
        named = re.findall(r"`((?:mokata|git) [^`]*)`", SK.UPGRADE_U_ONBOARD_MAP)
        self.assertTrue(any(c.startswith("mokata bootstrap") for c in named))
        self.assertTrue(any(c.startswith("mokata query") for c in named))
        self.assertEqual([], [c for c in named if not c.startswith(READ_ONLY)])

    def test_it_applies_only_to_an_existing_repo_with_no_captured_rule(self):
        text = SK.UPGRADE_U_ONBOARD_MAP
        self.assertIn("tracked source", text)
        self.assertIn("no captured rule", text)

    def test_when_to_use_names_the_first_session_on_an_existing_repository(self):
        # Worded short: the always-loaded listing sits exactly at its recorded ceiling (T12).
        self.assertIn("a repo's first session", SK.get_skill("onboard").when_to_use)


if __name__ == "__main__":
    unittest.main()
