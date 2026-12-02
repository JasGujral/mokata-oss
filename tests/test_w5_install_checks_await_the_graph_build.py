"""0.0.30 W5 F2 (second half, probe 45780715897): the install checks WAIT for the graph build they
started, they do not grade the moment after it began.

Once the wiring verdict was read correctly (F2), the plugin-route smoke and `install-e2e` got one step
further and failed on the next stale assumption: "`doctor` must say `code graph active
(code-review-graph)` right after setup". Since lane D, setup STARTS the build in the background and
never awaits it (a 20,000-file repo takes minutes), so the doctor line honestly says `building` until it
is done. A check written for a setup that waited reads that truth as a failure. The CLASS: a check that
grades an asynchronous end state at a fixed instant. The control: ONE bounded wait for the state, never a
single read - `plugin_route_smoke.wait_for_live_graph` for the script, the same loop in the workflow -
failing, with the last doctor output, only when the bound passes.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import os
import re
import sys
import unittest

import _code_lines as CL
import _support  # noqa: F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import plugin_route_smoke as P  # noqa: E402

LIVE = "code graph active (code-review-graph)"
BUILDING = "code graph: code-review-graph building — code-review-graph is building its index"


class TheWait(unittest.TestCase):
    def _run(self, outputs, bound=60.0):
        seq, slept, now = list(outputs), [], [0.0]

        def doctor():
            return seq.pop(0) if len(seq) > 1 else seq[0]

        def sleep(s):
            slept.append(s)
            now[0] += s
        out = P.wait_for_live_graph(doctor, bound_s=bound, poll_s=5.0, sleep=sleep, clock=lambda: now[0])
        return out, slept

    def test_a_graph_still_building_is_waited_for_not_failed(self):
        out, slept = self._run([BUILDING, BUILDING, "semantic: m\n" + LIVE])
        self.assertIn(LIVE, out)
        self.assertEqual([5.0, 5.0], slept)

    def test_a_graph_live_at_once_is_not_waited_for(self):
        out, slept = self._run([LIVE])
        self.assertIn(LIVE, out)
        self.assertEqual([], slept)

    def test_a_graph_that_never_comes_up_fails_after_the_bound_with_the_last_output(self):
        out, slept = self._run([BUILDING], bound=20.0)
        self.assertNotIn(LIVE, out)
        self.assertIn("building", out, "the LAST doctor output is what the failure shows")
        self.assertLessEqual(sum(slept), 25.0, "the wait is bounded")
        self.assertGreater(sum(slept), 0)

    def test_the_bound_is_finite_and_generous(self):
        self.assertTrue(60 <= P.GRAPH_BUILD_BOUND_S <= 900, P.GRAPH_BUILD_BOUND_S)


class TheWorkflow(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, ".github", "workflows", "install-e2e.yml"), encoding="utf-8") as fh:
            self.code = CL.code_text(fh.read())

    def test_the_doctor_step_waits_in_a_bounded_loop(self):
        step = self.code.split('"3 · doctor')[1].split('- name: "4')[0]
        self.assertRegex(step, r"for \w+ in \$\(seq 1 \d+\)", "no bounded retry around the doctor read")
        self.assertIn("sleep", step)
        self.assertIn(LIVE, step)

    def test_no_check_reads_the_live_graph_line_from_a_single_doctor_call_after_setup(self):
        """Every doctor read that asserts the live graph sits inside a loop (step 3) or follows an
        upgrade of an already-built index (step 4, which the build above has finished)."""
        for name in ("plugin_route_smoke.py",):
            with open(os.path.join(ROOT, "scripts", name), encoding="utf-8") as fh:
                src = fh.read()
            self.assertGreaterEqual(src.count("wait_for_live_graph("), 2, "defined but never called")
            self.assertNotRegex(src, r'for want in \("code graph active \(code-review-graph\)"',
                                "the smoke still reads the live graph once, at an instant")


if __name__ == "__main__":
    unittest.main()
