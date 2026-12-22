"""The CI-only npm installs of the IDE gates (axe, `tsc`) stay off the public mirror, and their pins ship.

Both checks read `scripts/sync-public.sh`, which the mirror does not carry, so both classes skip there by design.
They live apart from `test_h5b_accessible` and `test_p0i_tsc_job` because a module with a boundary guard must skip
nothing else in this repo (`test_b1_internal_tests_meet_their_subject`), and those two have other work and other skips.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import os
import unittest

import _support

ROOT = _support.REPO
SYNC_SH = os.path.join(ROOT, "scripts", "sync-public.sh")


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


@unittest.skipUnless(os.path.exists(SYNC_SH), "scripts/sync-public.sh is internal: the public mirror does not carry it")
class R6_TheInstalledAxeStaysOffTheMirror(unittest.TestCase):

    def test_r6_the_installed_tree_is_internal_in_both_controls_and_the_pin_ships(self):
        sync = _read("scripts", "sync-public.sh")
        self.assertIn("--exclude='/requirements/axe/node_modules/'", sync)
        internal = sync[sync.index("INTERNAL_PATHS"):]
        self.assertRegex(internal, r"(?m)^\s*requirements/axe/node_modules\s*$")
        for path in ("requirements/axe/package.json", "requirements/axe/package-lock.json"):
            self.assertNotIn(path, sync, "%s is run by a workflow: it must ship" % path)
        self.assertRegex(_read(".gitignore"), r"(?m)^requirements/axe/node_modules/$")


@unittest.skipUnless(os.path.exists(SYNC_SH), "scripts/sync-public.sh is internal: the public mirror does not carry it")
class T6_TheMirrorBoundary(unittest.TestCase):
    sync = None

    @classmethod
    def setUpClass(cls):
        cls.sync = _read("scripts", "sync-public.sh")

    def test_t6_the_install_is_excluded_by_both_controls(self):
        self.assertIn("--exclude='/requirements/tsc/node_modules/'", self.sync)
        internal = self.sync[self.sync.index("INTERNAL_PATHS=("):]
        internal = internal[:internal.index("\n)")]
        self.assertRegex(internal, r"(?m)^\s*requirements/tsc/node_modules\s*$")

    def test_t6_what_the_workflow_runs_ships(self):
        for path in ("requirements/tsc/package.json", "requirements/tsc/package-lock.json", "scripts/tsc_check.py",
                     "src/mokata/ide/static/types/registry.d.ts"):
            self.assertNotIn(path, self.sync, "%s is run or shipped: neither control may exclude it" % path)
            self.assertNotIn("'%s'" % os.path.dirname(path), self.sync)


if __name__ == "__main__":
    unittest.main()
