"""0.0.30 W5 round 2 (M-2): a test module leaves no unclosed event loop behind for the NEXT test.

`test_w5_e2e_evaluate_is_bounded._StandInPage` started a loop per test and only `stop()`ped it. The
unclosed loop is garbage-collected inside whichever test runs next and raises
`ResourceWarning: unclosed event loop` on ITS stderr, so a stderr-counting test (a CLI test that
asserts one line of output) went red - but only in an order that put it after the leaker
(`order-seeds.yml`'s seeded order; alphabetical order hid it).

The class: any module that builds its own loop (`new_event_loop`, `get_event_loop`, `Runner`,
`set_event_loop`) must close it. Control: run each such module ALONE in a subprocess, collect
garbage, and require that nothing was warned. The leak is planted (a throwaway module) so the check
is shown to see one. The module list is derived from the tree, not typed.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest

import _support  # noqa: F401

TESTS = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(TESTS, "..", "src")
MAKES_A_LOOP = re.compile(r"\b(?:new_event_loop|get_event_loop|set_event_loop|asyncio\.Runner)\b")

#: Runs one module, then collects garbage with every ResourceWarning shown. Prints what was warned.
DRIVER = textwrap.dedent("""
    import gc, os, sys, unittest, warnings
    warnings.simplefilter("always", ResourceWarning)
    suite = unittest.defaultTestLoader.loadTestsFromName(sys.argv[1])
    with open(os.devnull, "w") as quiet:
        unittest.TextTestRunner(stream=quiet, verbosity=0).run(suite)
    gc.collect(); gc.collect()
""")


def leak_report(module: str, where: str = TESTS) -> str:
    """The stderr of one module run alone, followed by a collection; '' when nothing was warned."""
    env = dict(os.environ, PYTHONPATH=os.pathsep.join((SRC, TESTS, where)), PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, "-c", DRIVER, module], cwd=where, env=_support.child_env(env),
                       capture_output=True, text=True, timeout=300)
    return "\n".join(l for l in r.stderr.splitlines() if "ResourceWarning" in l or "unclosed" in l)


def modules_that_make_a_loop() -> list:
    out = []
    # Every test module a run on this checkout would load, tracked or not: what SHIPS.
    for name in _support.listdir(TESTS, _support.SHIPS):
        if name.startswith("test_") and name.endswith(".py") and name != os.path.basename(__file__):
            with open(os.path.join(TESTS, name), encoding="utf-8") as fh:
                if MAKES_A_LOOP.search(fh.read()):
                    out.append(name[:-3])
    return out


class NoModuleLeavesALoopBehind(unittest.TestCase):
    def test_the_list_is_derived_and_not_empty(self):
        self.assertIn("test_w5_e2e_evaluate_is_bounded", modules_that_make_a_loop())

    def test_each_module_closes_the_loops_it_builds(self):
        for module in modules_that_make_a_loop():
            with self.subTest(module=module):
                self.assertEqual("", leak_report(module), f"{module} leaves an unclosed event loop")


class TheCheckSeesALeak(unittest.TestCase):
    """The planted defect: a module whose cleanup stops the loop and never closes it."""

    def _module(self, close: bool) -> tuple:
        d = tempfile.mkdtemp(prefix="mk-loop-")
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        src = textwrap.dedent(f"""
            import asyncio, unittest
            class T(unittest.TestCase):
                def test_a(self):
                    loop = asyncio.new_event_loop()
                    self.addCleanup(loop.close if {close!r} else loop.stop)
                    loop.call_soon(loop.stop); loop.run_forever()
        """)
        with open(os.path.join(d, "planted_loop_mod.py"), "w", encoding="utf-8") as fh:
            fh.write(src)
        return "planted_loop_mod", d

    def test_an_unclosed_loop_is_reported(self):
        name, d = self._module(close=False)
        self.assertIn("unclosed event loop", leak_report(name, d))

    def test_a_closed_loop_is_not(self):
        name, d = self._module(close=True)
        self.assertEqual("", leak_report(name, d))


if __name__ == "__main__":
    unittest.main()
