"""0.0.30 TR-3 (lane B) — each runner's OWN report decides RED and GREEN (B §3.3, refute M2; matrix
rows 15, 16). Recorded outputs under `tests/fixtures/runner_reports/` (pytest and unittest captured
from real runs; jest, vitest, go test and cargo test in their documented formats).

A failure is RED only when the process exited > 0 by itself, the code is not the runner's own
"nothing was tested" code, and the runner's report names THIS id failed. Everything else that is
not a reported pass is not-run — it never opens the gate.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import os
import time
import unittest

import _support  # noqa: F401

from mokata import test_ids as TI

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "runner_reports")

#: (fixture, argv the run used, rc, the id asked, the verdict)
CASES = [
    ("pytest_fail", ["python", "-m", "pytest", "-q"], 1, "tests/test_x.py::T::test_fail", TI.V_RED),
    ("pytest_pass", ["pytest", "-q"], 0, "tests/test_x.py::T::test_ok", TI.V_GREEN),
    ("pytest_collect", ["pytest", "-q"], 2, "tests/test_broken.py", TI.V_NOT_RUN),
    ("ut_fail", ["python", "-m", "unittest"], 1, "tests.test_x.T.test_fail", TI.V_RED),
    ("ut_pass", ["python", "-m", "unittest", "-v"], 0, "tests.test_x.T.test_ok", TI.V_GREEN),
    ("ut_collect", ["python", "-m", "unittest"], 1, "tests.test_broken", TI.V_NOT_RUN),
    ("jest_fail", ["npx", "jest"], 1, "src/sum.test.js", TI.V_RED),
    ("jest_pass", ["npx", "jest"], 0, "src/sum.test.js", TI.V_GREEN),
    ("vitest_fail", ["npx", "vitest", "run"], 1, "src/sum.test.ts", TI.V_RED),
    ("vitest_pass", ["npx", "vitest", "run"], 0, "src/sum.test.ts", TI.V_GREEN),
    ("go_fail", ["go", "test", "-run"], 1, "TestSum", TI.V_RED),
    ("go_pass", ["go", "test"], 0, "example.com/m/sum", TI.V_GREEN),
    ("cargo_fail", ["cargo", "test"], 101, "tests::adds", TI.V_RED),
    ("cargo_pass", ["cargo", "test"], 0, "tests::adds", TI.V_GREEN),
]


def verdict(name, argv, rc, tid):
    runner = TI.runner_of(argv)
    scan = TI.ReportScan(runner, [tid])
    with open(os.path.join(FIX, name + ".txt"), encoding="utf-8") as fh:
        for line in fh:
            scan.feed(line)
    return TI.classify(runner, rc, tid, scan)


class RunnerReports(unittest.TestCase):
    """Row 16."""

    def test_each_recorded_output_gives_its_verdict(self):
        for name, argv, rc, tid, want in CASES:
            with self.subTest(fixture=name):
                got, basis, note = verdict(name, argv, rc, tid)
                self.assertEqual(want, got, note)
                self.assertEqual(TI.BASIS_REPORT, basis)

    def test_a_failure_under_another_id_is_not_this_ids_red(self):
        got, _b, _n = verdict("pytest_fail", ["pytest"], 1, "tests/test_x.py::T::test_ok")
        self.assertEqual(TI.V_NOT_RUN, got)

    def test_an_unknown_runner_is_exit_code_basis(self):
        runner = TI.runner_of(["make", "test"])
        self.assertIsNone(runner)
        got, basis, note = TI.classify(runner, 1, "t", None)
        self.assertEqual(TI.BASIS_EXIT, basis)
        self.assertIn("never opens the gate", note)

    def test_a_fifty_thousand_line_report_is_linear(self):
        def feed(n):
            scan = TI.ReportScan("pytest", ["tests/test_x.py::T::test_fail"])
            t = time.perf_counter()
            for i in range(n):
                scan.feed(f"tests/test_x.py::T::test_{i} PASSED\n")
            scan.feed("FAILED tests/test_x.py::T::test_fail - boom\n")
            return time.perf_counter() - t, scan
        small, _ = feed(5_000)
        big, scan = feed(50_000)
        self.assertIn("tests/test_x.py::T::test_fail", scan.failed)
        self.assertLess(big, max(2.0, 30 * small))


class ExactToken(unittest.TestCase):
    """Round 2 (pool Low taken): an id answers only to ITS OWN name in each runner's report — never
    to a longer name that contains it (`test_x` is not `test_x_other`). Each row also has the
    positive control, so the negative cannot pass vacuously."""

    #: runner -> (asked id, a report line naming a LONGER test that contains it, a line naming it)
    ROWS = {
        "pytest": ("tests/t.py::test_x", "FAILED tests/t.py::test_x_other - AssertionError",
                   "FAILED tests/t.py::test_x - AssertionError"),
        "unittest": ("tests.test_m.T.test_x",
                     "FAIL: test_x_other (tests.test_m.T.test_x_other)",
                     "FAIL: test_x (tests.test_m.T.test_x)"),
        "jest": ("src/a.test.js", "FAIL src/a.test.jsx", "FAIL src/a.test.js"),
        "vitest": ("src/a.test.ts", "FAIL src/a.test.tsx", "FAIL src/a.test.ts"),
        "go": ("TestX", "--- FAIL: TestXOther (0.00s)", "--- FAIL: TestX (0.00s)"),
        "cargo": ("tests::x", "test tests::x_other ... FAILED", "test tests::x ... FAILED"),
    }

    def test_a_longer_name_is_not_this_id(self):
        self.assertEqual(set(TI.RUNNERS), set(self.ROWS))
        for runner, (tid, longer, exact) in self.ROWS.items():
            with self.subTest(runner=runner):
                scan = TI.ReportScan(runner, [tid])
                scan.feed(longer + "\n")
                self.assertEqual(set(), scan.failed, longer)
                scan.feed(exact + "\n")
                self.assertEqual({tid}, scan.failed, exact)


class NotAFailure(unittest.TestCase):
    """Row 15 — the M2 classes never read as RED."""

    def _scan_failed(self):
        scan = TI.ReportScan("pytest", ["t.py::x"])
        scan.feed("FAILED t.py::x - boom")
        scan.feed("1 failed in 0.01s")
        return scan

    def test_a_signal_is_not_a_failure(self):
        for rc in (-9, -15):
            self.assertEqual(TI.V_NOT_RUN, TI.classify("pytest", rc, "t.py::x", self._scan_failed())[0])

    def test_pytests_nothing_tested_codes_are_not_a_failure(self):
        for rc in (2, 3, 4, 5):
            self.assertEqual(TI.V_NOT_RUN, TI.classify("pytest", rc, "t.py::x", self._scan_failed())[0])

    def test_unittest_ran_zero_is_not_a_failure(self):
        scan = TI.ReportScan("unittest", ["a.b.C.t"])
        scan.feed("Ran 0 tests in 0.000s")
        self.assertEqual(TI.V_NOT_RUN, TI.classify("unittest", 5, "a.b.C.t", scan)[0])

    def test_a_kill_that_leaves_rc_1_and_no_failed_line_is_not_red(self):
        """Windows `TerminateProcess` leaves rc 1 with no report line."""
        for runner, tid in (("pytest", "t.py::x"), ("unittest", "a.T.t"), ("jest", "a.test.js"),
                            ("go", "TestX"), ("cargo", "tests::x")):
            scan = TI.ReportScan(runner, [tid])
            scan.feed("some progress output")
            self.assertEqual(TI.V_NOT_RUN, TI.classify(runner, 1, tid, scan)[0], runner)

    def test_never_started_is_not_run(self):
        self.assertEqual(TI.V_NOT_RUN, TI.classify("pytest", None, "t.py::x", None)[0])


if __name__ == "__main__":
    unittest.main()
