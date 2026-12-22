"""0.0.30 TR-3 (lane B) — MCP `baseline(tests=[…])`, the agent's route to an observed RED, records
when the run ENDS whether or not the agent re-calls (B §3.3; matrix row 19, mutant M13).

Served through the real `_serve` wrapper with a zero reply budget, so the first answer is `running`
and the tool body runs on in its worker — the record must not wait for a re-call. The test waits on
an EVENT it controls (the observe call returning in the worker), never on the clock: under M13 the
assertion fails the moment the run ends, not at a timeout (round 2).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import sys
import threading
import unittest
from unittest import mock

import _tr_support as T
from mokata.mcp import server as MS
from mokata.mcp import calls, registration
from mokata.mcp import tools_read as TRD
from mokata.mcp.validation import ValidationError
from mokata.state import StateStore
from mokata.tdd_state import observed_of, state_dir, TDD_STATE_PREFIX

SLOW_FAIL = "import time\n\n\ndef test_slow_fail():\n    time.sleep(3)\n    assert 1 == 2\n"
TID = "tests/test_s.py::test_slow_fail"


class BaselineRecords(unittest.TestCase):

    def setUp(self):
        self.repo = T.make_repo(T.pytest_test_command())
        T.write(self.repo, "tests/test_s.py", SLOW_FAIL)
        # the reply budget: zero for the first call (it answers `running`); a re-call may be given a
        # real one, so it JOINS the work in flight and waits for its result instead of racing it
        self.budget = 0.0
        for name, val in {"_spawn_registration": lambda _p: None,
                          "_emit_tool_call": lambda *a, **k: None,
                          "_mcp_timeout_for": lambda _op, _path=".": self.budget}.items():
            p = mock.patch.object(registration if name == "_spawn_registration" else calls, name, val)
            p.start()
            self.addCleanup(p.stop)
        self.tool = calls._serve(TRD.baseline, name="baseline", kind="read")
        # the run's end, as an event: set when the worker's observe call returns (it records first)
        self.ended = threading.Event()
        real = TRD._observe_tests

        def observed_then_signal(*a, **k):
            try:
                return real(*a, **k)
            finally:
                self.ended.set()
        p = mock.patch.object(TRD, "_observe_tests", observed_then_signal)
        p.start()
        self.addCleanup(p.stop)

    def wait_for_the_run_to_end(self):
        # a generous bound on a 3-second test run; a hang is the only way to reach it
        self.assertTrue(self.ended.wait(600), "the baseline run never ended")

    def observed(self):
        d = StateStore(state_dir(self.repo)).read(TDD_STATE_PREFIX + "R-1") or {}
        return set(observed_of(d))

    def test_running_and_never_recalled_still_records_at_the_end(self):
        first = self.tool(path=self.repo, tests=[TID], run="R-1")
        self.assertEqual("running", first["status"], first)
        self.wait_for_the_run_to_end()
        self.assertEqual({TID}, self.observed())

    def test_a_recall_joins_and_returns_the_recorded_run(self):
        self.tool(path=self.repo, tests=[TID], run="R-1")
        self.wait_for_the_run_to_end()
        self.assertEqual({TID}, self.observed())
        self.budget = 600.0
        again = self.tool(path=self.repo, tests=[TID], run="R-1")
        self.assertEqual("failed", again.get("verdict"), again)
        self.assertTrue(again.get("recorded"))

    def test_tests_and_cmd_together_are_refused(self):
        with self.assertRaises(ValidationError):
            TRD.baseline(self.repo, cmd="pytest", tests=[TID])


if __name__ == "__main__":
    unittest.main()
