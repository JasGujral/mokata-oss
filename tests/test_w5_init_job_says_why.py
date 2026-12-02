"""0.0.30 W5 F3 (T3, `test_p39_ide_first_run.R34`): a failed `mokata init` job says WHY.

On the Windows run the IDE's init job ended `failed` and its error showed only the tail of the
child's STDOUT - the plan text. The child's stdout is a pipe (block-buffered) and its stderr is not,
so a traceback written to stderr arrived BEFORE the buffered stdout and the last six lines never
contained it. The class: a job that merges a child's two streams must read them in the order they
were written. The control: the child runs unbuffered, and the failure carries the tail of what it
said last.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import sys
import tempfile
import unittest
from unittest import mock

import _support  # noqa: F401

from mokata.ide import firstrun as F
from mokata.ide import health as HL


class TheInitJob(unittest.TestCase):
    def test_the_child_runs_unbuffered_so_stderr_and_stdout_keep_their_order(self):
        seen = {}

        def fake(argv, label, buf, env=None):
            seen["env"] = env
            buf += ["plan line", "Traceback (most recent call last):", "ValueError: the real cause"]
            return 1
        with mock.patch.object(HL, "_stream", fake):
            with self.assertRaises(HL.ActionFailed) as cm:
                F._init_job(tempfile.mkdtemp(prefix="mk-w5-init-"))
        self.assertEqual("1", (seen["env"] or {}).get("PYTHONUNBUFFERED"))
        self.assertIn("ValueError: the real cause", str(cm.exception))

    def test_stream_hands_the_env_to_the_child(self):
        got = {}

        class Tree:
            class proc:
                stdout = iter(())
            def wait_exit(self):
                return 0
            def close(self):
                pass

        def spawn(argv, **kw):
            got.update(kw)
            return Tree()
        with mock.patch("mokata.quiet_spawn.spawn_jobbed", spawn), \
                mock.patch.object(HL, "report", lambda **k: None), \
                mock.patch.object(HL, "checkpoint", lambda: None):
            HL._stream([sys.executable, "-c", "pass"], "x", [], env={"A": "1"})
        self.assertEqual({"A": "1"}, got.get("env"))

    def test_a_failure_names_more_than_the_last_two_lines(self):
        def fake(argv, label, buf, env=None):
            buf += [f"line {i}" for i in range(30)]
            return 2
        with mock.patch.object(HL, "_stream", fake):
            with self.assertRaises(HL.ActionFailed) as cm:
                F._init_job(tempfile.mkdtemp(prefix="mk-w5-init-"))
        self.assertIn("line 29", str(cm.exception))
        self.assertIn("line 20", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
