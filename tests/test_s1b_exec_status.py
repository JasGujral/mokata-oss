"""0.0.31 S1b — the subagent status set (design cell 6).

A subagent hands back exactly one of `done`, `done-with-concerns`, `needs-context`, `blocked`;
`partial` is gone (pre-1.0, deleted); every status but `done` must say what is open (the concern,
the missing context, the blocker). `exec.md` lists the four, and a `done-with-concerns` that changed
implementation is held to the same evidence rule as `done`.
"""
import os
import unittest

import _support  # noqa: F401

from mokata import package_data_root
from mokata import skills as SK
from mokata.stop_gate import subagent_untested
from mokata.subagent_contract import HANDBACK_FORMAT, STATUSES, parse_handback

FOUR = ("done", "done-with-concerns", "needs-context", "blocked")


def _hb(status, open_="none", files="none", tests="not run"):
    return (f"HANDBACK\nstatus: {status}\nsummary: did the thing\nfiles: {files}\n"
            f"tests: {tests}\nopen: {open_}\n")


class Cell6_FourStatuses(unittest.TestCase):

    def test_the_set_is_exactly_the_four(self):
        self.assertEqual(FOUR, STATUSES)
        self.assertIn("status: " + " | ".join(FOUR), HANDBACK_FORMAT)

    def test_each_status_parses_when_it_says_what_is_open(self):
        for status in FOUR:
            with self.subTest(status=status):
                report, why = parse_handback(_hb(status, open_="the retry cap is a guess"))
                self.assertEqual("", why)
                self.assertEqual(status, report.status)

    def test_done_needs_nothing_open(self):
        report, why = parse_handback(_hb("done"))
        self.assertEqual(("done", ""), (report.status, why))

    def test_partial_is_refused(self):
        report, why = parse_handback(_hb("partial", open_="half"))
        self.assertIsNone(report)
        self.assertIn("status must be one of done, done-with-concerns, needs-context, blocked",
                      why)

    def test_every_status_but_done_without_open_is_refused(self):
        for status in FOUR[1:]:
            for open_ in ("none", "", "-", "None"):
                with self.subTest(status=status, open_=open_):
                    report, why = parse_handback(_hb(status, open_=open_))
                    self.assertIsNone(report)
                    self.assertIn(f"a {status} handback must say what is open", why)

    def test_done_with_concerns_is_held_to_the_evidence_rule(self):
        report, _ = parse_handback(_hb("done-with-concerns", open_="slow path untested",
                                       files="src/app.py"))
        self.assertIn("names no test it ran", subagent_untested(report))


class Cell6_ExecListsTheFour(unittest.TestCase):

    def test_exec_md_carries_the_upgrade_text_and_the_four(self):
        path = os.path.join(str(package_data_root()), "templates", "commands", "exec.md")
        with open(path, encoding="utf-8") as fh:
            body = fh.read()
        self.assertIn(SK.UPGRADE_U_EXEC_STATUS.strip(), body)
        for status in FOUR:
            self.assertIn(f"`{status}`", SK.UPGRADE_U_EXEC_STATUS)
        self.assertNotIn("`partial`", body)


if __name__ == "__main__":
    unittest.main()
