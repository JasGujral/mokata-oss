"""0.0.30 W5 round 2 (M-3): a hung test is a NAMED red in minutes, never a 61-minute job cancel.

Windows shard 1 never completed in a wave-5 probe: `Stdin.test_an_open_pipe_with_no_writer_is_
unreadable_not_a_hang` closed a dup'd fd while a daemon reader was blocked in `os.read` on it, and
on Windows that close waits for the read - forever. `_support`'s watchdog only DUMPED stacks every
15 minutes, so the job ran to its ceiling and was CANCELLED (a cancel names nothing).

Two controls:
  * the INSTANCE (`test_c_secret_guard_never_fails_open`): the write end is closed so the read sees
    EOF before the dup is closed. A structural check below keeps the class out of the tree: a test
    that closes a stream another thread may be reading must end the read first. (A POSIX close does
    not wait, so the hang itself can only be shown on Windows: the mirror probe does.)
  * the CLASS (`_support.HARD_BOUND_S`): every `TestCase.run` is bounded; past it the process
    writes the test's id and every thread's stack and exits 1. Planted here, under `unittest` and under
    `scripts/shard_tests.py run` (what CI runs); both go through `TestCase.run`.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

import _support  # noqa: F401

TESTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS)
SCRIPTS = os.path.join(ROOT, "scripts")

HANG = textwrap.dedent("""
    import sys, time, unittest
    sys.path.insert(0, {tests!r})
    import _support
    class T(unittest.TestCase):
        def test_quick(self):
            pass
        def test_planted_hang_here(self):
            time.sleep(120)
""")
QUICK_THEN_SLOW_TEARDOWN = textwrap.dedent("""
    import sys, time, unittest
    sys.path.insert(0, {tests!r})
    import _support
    class T(unittest.TestCase):
        def test_quick(self):
            pass
    def tearDownModule():
        time.sleep(2.5)           # past the bound, but OUTSIDE any test: the timer must be gone
""")


def _tree(body: str) -> str:
    d = tempfile.mkdtemp(prefix="mk-hard-bound-")
    __import__("atexit").register(__import__("shutil").rmtree, d, True)
    with open(os.path.join(d, "test_planted_bound.py"), "w", encoding="utf-8") as fh:
        fh.write(body.format(tests=TESTS))
    return d


def _run(argv, cwd, bound="1.5"):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env.update(MOKATA_TEST_HARD_BOUND_S=bound, PYTHONDONTWRITEBYTECODE="1")
    t0 = time.monotonic()
    p = subprocess.run([sys.executable, *argv], cwd=cwd, env=_support.child_env(env), capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, timeout=90)
    return p, time.monotonic() - t0


class TheHardBound(unittest.TestCase):
    def _assert_named_red(self, p, took):
        self.assertNotEqual(0, p.returncode, p.stderr[-1500:])
        self.assertIn("HARD-BOUND: test_planted_bound.T.test_planted_hang_here", p.stderr)
        self.assertIn("test_planted_hang_here", p.stderr.split("Every thread's stack follows.", 1)[-1],
                      "the dump must carry the hung test's own frame")
        self.assertLess(took, 60, "the 120 s sleep was not cut short")

    def test_a_hung_test_ends_the_run_naming_itself_under_unittest(self):
        d = _tree(HANG)
        p, took = _run(["-m", "unittest", "test_planted_bound"], d)
        self._assert_named_red(p, took)

    def test_and_under_the_shard_runner_ci_uses(self):
        d = _tree(HANG)
        p, took = _run([os.path.join(SCRIPTS, "shard_tests.py"), "run", "--shard", "1", "--of", "1",
                        "-s", ".", "-t", "."], d)
        self._assert_named_red(p, took)

    def test_a_test_that_finishes_is_not_ended_and_its_timer_does_not_outlive_it(self):
        d = _tree(QUICK_THEN_SLOW_TEARDOWN)
        p, _ = _run(["-m", "unittest", "test_planted_bound"], d, bound="1")
        self.assertEqual(0, p.returncode, p.stderr[-1500:])
        self.assertNotIn("HARD-BOUND", p.stderr)

    def test_the_bound_is_finite_and_under_the_job_ceiling(self):
        self.assertTrue(300 <= _support.HARD_BOUND_S <= 2400, _support.HARD_BOUND_S)
        self.assertGreater(_support.HARD_BOUND_S, 528 * 2, "under the slowest recorded module's time")


class TheRealHookExitsOnAnOpenPipeWithNoWriter(unittest.TestCase):
    """The PRODUCT side of the same Windows hazard, on every OS (so the mirror's Windows legs answer
    it): a hook whose stdin is an open pipe NOBODY writes to or closes - the harness that forgot to -
    must exit after the idle timer, not wait for ever. The standard streams are opened with
    `closefd=False`, so the reader's blocked `os.read` never holds a lock a close needs."""

    ENTRIES = (("mokata_emit", "secret-guard"), ("mokata.hook_cli", "secret-guard"))

    def test_the_hook_process_exits_with_its_stdin_open_and_silent(self):
        for module, sub in self.ENTRIES:
            with self.subTest(entry=module):
                d = tempfile.mkdtemp(prefix="mk-hook-nowriter-")
                self.addCleanup(__import__("shutil").rmtree, d, True)
                env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
                env.update(PYTHONPATH=os.path.join(ROOT, "src"), CLAUDE_PLUGIN_DATA=d,
                           MOKATA_HOOK_SPOOL=os.path.join(d, "sp"), PYTHONDONTWRITEBYTECODE="1")
                with open(os.path.join(d, "out"), "wb") as out, open(os.path.join(d, "err"), "wb") as err:
                    p = subprocess.Popen([sys.executable, "-m", module, sub], stdin=subprocess.PIPE,
                                         stdout=out, stderr=err, env=_support.child_env(env))
                    try:
                        try:
                            rc = p.wait(timeout=90)
                        except subprocess.TimeoutExpired:
                            p.kill()
                            p.wait(30)
                            self.fail(f"{module} {sub} did not exit with an open stdin and no writer")
                    finally:
                        p.stdin.close()
                self.assertIn(rc, (0, 2), open(os.path.join(d, "err"), "rb").read()[-800:])


class NoTestClosesAStreamItsReaderIsStillBlockedOn(unittest.TestCase):
    """The instance's class, structurally: in a test that starts NO writer, a
    `with os.fdopen(os.dup(r)...)` around `read_stdin_idle` leaves a reader blocked on a pipe nobody
    writes to; the block must `os.close(...)` the write end before it ends."""

    def test_every_writerless_dup_closes_the_writer_inside_the_block(self):
        bad = []
        # every test module as it is on disk (SHIPS)
        for name in _support.listdir(TESTS, _support.SHIPS):
            if not (name.startswith("test_") and name.endswith(".py")):
                continue
            with open(os.path.join(TESTS, name), encoding="utf-8") as fh:
                src = fh.read()
            if "read_stdin_idle" not in src or "os.dup(" not in src:
                continue
            for fn in ast.walk(ast.parse(src)):
                if not isinstance(fn, ast.FunctionDef) or "threading.Thread" in (ast.get_source_segment(src, fn) or ""):
                    continue
                for node in ast.walk(fn):
                    if not isinstance(node, ast.With):
                        continue
                    head = ast.get_source_segment(src, node.items[0].context_expr) or ""
                    body = "\n".join(ast.get_source_segment(src, n) or "" for n in node.body)
                    if "os.dup(" in head and "read_stdin_idle" in body and "os.close(" not in body:
                        bad.append(f"{name}:{node.lineno}")
        self.assertEqual([], bad, "a dup'd fd is closed while its reader waits on a pipe nobody writes to")

    def test_the_scan_finds_the_instance(self):
        with open(os.path.join(TESTS, "test_c_secret_guard_never_fails_open.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("test_an_open_pipe_with_no_writer_is_unreadable_not_a_hang", src)
        self.assertIn("os.dup(", src)


if __name__ == "__main__":
    unittest.main()
