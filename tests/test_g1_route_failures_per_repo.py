"""0.0.32 G1 (`ROUTE-REPORT-READS-USER-WIDE-COUNTS`): the route report counts THIS repo's failures.

Business rules:
  * When the route recorder's own event write fails for an initialized repo with events on, it drops
    one mark in the user cache, under a folder keyed by that repo root's hashed real path.
  * `mokata audit --routes` counts only its own repo's marks in the window: a second repo's failed
    writes in the same user cache, and the errors door's user-wide `mokata.events.store` rows, do
    not move this repo's "never fired" line.
  * A write that did not fail (or a repo with events off) leaves no mark.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

import _support  # noqa: F401
from mokata import route_ledger as RL


def _repo():
    from mokata.init import init_repo
    d = tempfile.mkdtemp(prefix="mokata-g1-rt-")
    init_repo(root=d, profile="minimal", assume_yes=True, out=lambda *_: None)
    return d


class _Two(unittest.TestCase):
    def setUp(self):
        from mokata.events.store import reset_enabled_cache
        reset_enabled_cache()
        self.addCleanup(reset_enabled_cache)
        self.a, self.b = _repo(), _repo()
        self.addCleanup(shutil.rmtree, self.a, True)
        self.addCleanup(shutil.rmtree, self.b, True)
        self.cache = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.cache, True)
        env = mock.patch.dict(os.environ, {"XDG_CACHE_HOME": self.cache})
        env.start()
        self.addCleanup(env.stop)

    def fail_writes(self, root, n):
        with mock.patch("mokata.events.store.store_for_root", side_effect=OSError("disk full")):
            for _ in range(n):
                self.assertFalse(RL.record_suggested(root, "spec", "cli"))


class TheCountIsPerRepo(_Two):
    def test_a_second_repos_failures_do_not_move_this_report(self):
        self.fail_writes(self.b, 3)
        text = RL.report(self.a)
        self.assertNotIn("not certain", text)
        self.assertIn("never fired (", text)
        self.assertIn("never fired: not certain: 3 event write(s) failed", RL.report(self.b))

    def test_this_repos_failures_make_it_not_certain(self):
        self.fail_writes(self.a, 2)
        self.assertIn("never fired: not certain: 2 event write(s) failed", RL.report(self.a))

    def test_the_errors_doors_user_wide_rows_are_not_read(self):
        folder = os.path.join(self.cache, "mokata", "swallowed")
        os.makedirs(folder)
        with open(os.path.join(folder, "%020d-1-1.log" % time.time_ns()), "w",
                  encoding="utf-8") as fh:
            fh.write("mokata.events.store\t600\temit\tOperationalError\t3\n")
        self.assertNotIn("not certain", RL.report(self.a))

    def test_a_write_that_landed_leaves_no_mark(self):
        self.assertTrue(RL.record_suggested(self.a, "spec", "cli"))
        self.assertNotIn("not certain", RL.report(self.a))

    def test_events_off_leaves_no_mark(self):
        from _x1_support import set_setting
        from mokata.events.store import reset_enabled_cache
        set_setting(self.a, "events", "enabled", False)
        reset_enabled_cache()
        self.assertFalse(RL.record_suggested(self.a, "spec", "cli"))
        set_setting(self.a, "events", "enabled", True)
        reset_enabled_cache()
        self.assertNotIn("not certain", RL.report(self.a))

    def test_a_failure_before_the_window_is_not_counted(self):
        self.fail_writes(self.a, 1)
        with mock.patch("time.time", return_value=time.time() + 40 * 86400):
            self.assertNotIn("not certain", RL.report(self.a))


if __name__ == "__main__":
    unittest.main()
