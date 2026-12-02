"""0.0.30 W5 F6 (T6): no e2e `page.evaluate` can hang without a bound.

The wave-5 Chromium run stopped for 12.5 hours at 0 % CPU inside
`ACountMountedTwiceKeepsItsReason.test_3`: the flow opened `new EventSource('/api/events?...')` by
hand, 0.0.30 F1 made that stream a ticketed load (a bare one is a 401), `changed` never fired and the
`page.evaluate(new Promise(...))` waited forever - Playwright's evaluate has no timeout of its own.

Two causes, two controls:

  * the instance: the flow now asks for the stream's ticket (`MK.ticketed`) as the page does;
  * the class: `_harness.bounded_evaluate` - every page a flow gets has an `evaluate` with a bound
    (a watchdog closes the page; the call raises `EvaluateDidNotSettle` naming the expression), so a
    hang is a red with a message. This module proves the mechanism with a stand-in page (no browser,
    every OS), and sweeps the tree so no flow reaches around it.
    The real thing runs in a browser in `tests/e2e_ide/test_evaluate_bound.py`.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import asyncio
import ast
import os
import re
import sys
import threading
import time
import unittest

import _support  # noqa: F401

E2E = os.path.join(os.path.dirname(os.path.abspath(__file__)), "e2e_ide")
if E2E not in sys.path:
    sys.path.append(E2E)

import _harness as H  # noqa: E402


class _Closed(Exception):
    pass


class _StandInPage:
    """A page whose evaluate never settles until the page is closed (what Playwright does)."""

    def __init__(self):
        self.closed = threading.Event()
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        self._impl_obj = self

    def shutdown(self):
        """Stop the loop, join its thread, CLOSE the loop: an unclosed loop is collected inside
        whichever test runs next, as a ResourceWarning on its stderr (round 2, M-2)."""
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(10)
        self._loop.close()

    async def close(self):
        self.closed.set()

    def hang(self, expression, arg=None, **kw):
        if not self.closed.wait(30):
            raise AssertionError("the stand-in was never closed: the bound did not fire")
        raise _Closed("Target page, context or browser has been closed")

    def quick(self, expression, arg=None, **kw):
        return ("ok", expression, arg, kw)


class TheBound(unittest.TestCase):
    def setUp(self):
        self.page = _StandInPage()
        self.addCleanup(self.page.shutdown)

    def test_a_promise_that_never_settles_is_a_red_naming_the_expression(self):
        ev = H.bounded_evaluate(self.page, self.page.hang, bound_s=0.4)
        t0 = time.time()
        with self.assertRaises(H.EvaluateDidNotSettle) as cm:
            ev("new Promise(() => {})  // the stream that never connected")
        self.assertLess(time.time() - t0, 10)
        self.assertIn("did not settle within 0.4 s", str(cm.exception))
        self.assertIn("new Promise(() => {})", str(cm.exception))
        self.assertTrue(self.page.closed.is_set(), "the watchdog must end the wait by closing the page")

    def test_a_settling_evaluate_is_untouched_and_passes_its_arguments_through(self):
        ev = H.bounded_evaluate(self.page, self.page.quick, bound_s=5)
        self.assertEqual(("ok", "1", None, {}), ev("1"))
        self.assertEqual(("ok", "(a) => a", 7, {}), ev("(a) => a", 7))
        self.assertFalse(self.page.closed.is_set())

    def test_the_watchdog_is_off_after_a_call_returns(self):
        ev = H.bounded_evaluate(self.page, self.page.quick, bound_s=0.2)
        ev("1")
        time.sleep(0.5)
        self.assertFalse(self.page.closed.is_set(), "a watchdog outlived the call it was bounding")

    def test_another_error_is_not_dressed_as_a_hang(self):
        def boom(expression, arg=None, **kw):
            raise ValueError("a real page error")
        with self.assertRaises(ValueError):
            H.bounded_evaluate(self.page, boom, bound_s=5)("x")

    def test_the_default_bound_is_finite_and_generous(self):
        self.assertTrue(30 <= H.EVAL_BOUND_S <= 1800, H.EVAL_BOUND_S)


class NoFlowReachesAround(unittest.TestCase):
    def _trees(self):
        # CORPUS: THE WORKING TREE - every e2e flow file as it is on disk (none is tracked-only)
        for name in sorted(os.listdir(E2E)):
            if name.endswith(".py"):
                with open(os.path.join(E2E, name), encoding="utf-8") as fh:
                    yield name, fh.read()

    def test_the_harness_bounds_every_page_it_listens_to(self):
        with open(os.path.join(E2E, "_harness.py"), encoding="utf-8") as fh:
            src = fh.read()
        tree = ast.parse(src)
        listen = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_listen")
        body = ast.get_source_segment(src, listen)
        self.assertIn("page.evaluate = bounded_evaluate(page, page.evaluate)", body,
                      "a page the harness hands a flow has an unbounded evaluate")

    def test_no_flow_opens_a_page_around_the_harness(self):
        """`browser.new_context` / `new_page` direct skips `_listen` (and so the bound): the d6 door
        test owns this; here it is asserted again for the bound's own sake."""
        bad = []
        for name, src in self._trees():
            if name == "_harness.py":
                continue
            for no, line in enumerate(src.splitlines(), 1):
                if "browser.new_context(" in line or "browser.new_page(" in line:
                    bad.append(f"{name}:{no}")
        self.assertEqual([], bad)

    #: element-level evaluates run a SYNCHRONOUS callback on one element (no promise to wait on).
    ELEMENT_SYNC = {("test_approval_card.py", "locator.evaluate"): "a sync focus/keydown callback",
                    ("test_lsp_call_hierarchy.py", "evaluate_all"): "a sync map over elements"}

    def test_no_unbounded_flavour_is_used(self):
        bad = []
        for name, src in self._trees():
            if name == "_harness.py":
                continue
            for node in ast.walk(ast.parse(src)):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    attr = node.func.attr
                    if attr == "evaluate_handle":
                        bad.append(f"{name}:{node.lineno}: evaluate_handle (no bound)")
                    elif attr == "evaluate_all" and (name, "evaluate_all") not in self.ELEMENT_SYNC:
                        bad.append(f"{name}:{node.lineno}: evaluate_all (no bound)")
                    elif attr == "evaluate" and isinstance(node.func.value, ast.Call) \
                            and isinstance(node.func.value.func, ast.Attribute) \
                            and node.func.value.func.attr == "locator" \
                            and (name, "locator.evaluate") not in self.ELEMENT_SYNC:
                        bad.append(f"{name}:{node.lineno}: locator(...).evaluate (no bound)")
        self.assertEqual([], bad, "use page.evaluate (bounded), or declare a synchronous element callback")

    def test_the_declared_exceptions_still_exist(self):
        for (name, _what), why in self.ELEMENT_SYNC.items():
            self.assertTrue(why)
            self.assertTrue(os.path.isfile(os.path.join(E2E, name)), name)


class NoFlowStripsItsOwnCredentials(unittest.TestCase):
    """The class behind the other e2e reds the first run of the whole tree showed (0.0.30 F1 made
    every `/api/*` call need the page's session secret, and no e2e flow had been run since): a flow
    that reaches the API around the page's own door, or that wipes the secret the page keeps in
    localStorage, is a 401 for every call after it."""

    #: a raw fetch that is the POINT of the flow: the un-authenticated probe, declared with its reason
    RAW_FETCH_DECLARED = {"test_pairing.py": "the image route asked with NO headers: the refusal is the assertion"}

    def _sources(self):
        # CORPUS: THE WORKING TREE - every e2e flow file as it is on disk
        for name in sorted(os.listdir(E2E)):
            if name.endswith(".py") and name != "_harness.py":
                with open(os.path.join(E2E, name), encoding="utf-8") as fh:
                    yield name, fh.read()

    def test_no_flow_fetches_the_api_around_the_pages_own_door(self):
        bad = []
        for name, src in self._sources():
            if name in self.RAW_FETCH_DECLARED:
                continue
            for no, line in enumerate(src.splitlines(), 1):
                if re.search(r"""[^.\w]fetch\(\s*['"]/api/""", line):
                    bad.append(f"{name}:{no}: {line.strip()[:90]}")
        self.assertEqual([], bad, "use MK.api(...): it carries the session secret a bare fetch does not")

    def test_no_flow_wipes_the_session_secret_with_the_view_state(self):
        bad = [f"{name}:{no}" for name, src in self._sources()
               for no, line in enumerate(src.splitlines(), 1) if "localStorage.clear()" in line]
        self.assertEqual([], bad, "evaluate _harness.FORGET_VIEW_STATE_JS: clear() deletes mokata-ide:session")

    def test_the_forgetting_script_keeps_the_secret(self):
        self.assertIn("mokata-ide:session", H.FORGET_VIEW_STATE_JS)
        self.assertNotIn("clear()", H.FORGET_VIEW_STATE_JS)

    def test_the_declared_exceptions_still_exist(self):
        for name in self.RAW_FETCH_DECLARED:
            self.assertTrue(os.path.isfile(os.path.join(E2E, name)), name)


class TheCause(unittest.TestCase):
    def test_the_flow_asks_for_the_streams_ticket_like_the_page(self):
        with open(os.path.join(E2E, "test_table_view.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertNotIn("new EventSource('/api/events", src,
                         "a bare EventSource URL is a 401 since 0.0.30 F1: it never connects")
        self.assertIn("MK.ticketed('/api/events", src)


if __name__ == "__main__":
    unittest.main()
