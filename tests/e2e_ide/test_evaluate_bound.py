"""IDE e2e — a hung `page.evaluate` is a red with a message, never a wait (0.0.30 W5 F6).

Business rule — what must be true for the person running the suite: a flow that waits on a promise
the page never settles (a stream that never connected, a fetch the server never answers) ends in a
failure that names the expression, within the bound. The wave-5 Chromium run stopped for 12.5 hours
at 0 % CPU because Playwright's `evaluate` has no timeout of its own.

Runs in a page of its own: the bound closes the page that hung, which is the point.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

import time

import _harness as H


class ABoundedEvaluate(H.IdeFlow):
    FIXTURE = "bare"

    def test_1_a_promise_that_never_settles_fails_with_its_expression(self):
        ctx = self.new_context()
        tab = ctx.new_page()                     # listened by the harness: its evaluate is bounded
        tab.goto("about:blank")
        tab.evaluate = H.bounded_evaluate(tab, tab.evaluate, bound_s=2.0)     # a shorter bound, nested
        t0 = time.time()
        with self.assertRaises(H.EvaluateDidNotSettle) as cm:
            tab.evaluate("new Promise(() => { /* a stream that never connected */ })")
        self.assertLess(time.time() - t0, 30, "the bound did not end the wait")
        self.assertIn("did not settle within 2 s", str(cm.exception))
        self.assertIn("a stream that never connected", str(cm.exception))

    def test_2_the_pages_every_flow_gets_is_bounded(self):
        self.assertIn("run", getattr(self.page.evaluate, "__name__", ""),
                      "the flow's page has the harness's bounded evaluate")
        self.assertEqual(3, self.page.evaluate("1 + 2"))        # and an ordinary evaluate still answers
