"""0.0.30 W5 F1 (T1): pytest is a DECLARED test prerequisite, and a missing one is a loud environment
failure, never a product red.

The test-run recording tests (tr3 / r1_r4 / g_save / tr1 trusted-keys) point a scratch repo's
`test_command` at `<this python> -m pytest`. With pytest declared nowhere the child exited 1 with no
report, the gate stayed shut and four modules read as product reds on CI. The CLASS control:

  1. `requirements/ci.in` declares pytest and the hash-pinned `ci.txt` pins it (never a silent skip);
  2. ONE helper, `_tr_support.pytest_test_command()`, builds the command and fails with the named
     message when the interpreter has no pytest;
  3. a sweep: no test module builds a pytest child command by hand.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import os
import re
import sys
import unittest
from unittest import mock

import _support  # noqa: F401
import _tr_support as T

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MESSAGE = "pytest is required for this test (requirements/ci.txt)"

# Modules that spell `-m pytest` but never EXECUTE it (a mocked spawn / a parsed string / a fixture
# table). Declared with the reason; a new entry is a decision, not a convenience.
NEVER_EXECUTED = {
    "test_b_one_process_door.py": "spawn is mocked (WinError 5 job) / the command string is only parsed",
    "test_tr3_runner_reports.py": "a verdict table of runner output shapes, never spawned",
    "test_a19_the_invocation_is_compared_too.py": "parses a command string",
    "test_pipe_token_audit.py": "classifies a Bash command string, never runs it",
    "test_w5_pytest_is_a_declared_prerequisite.py": "this module's own sweep pattern",
}
_PATTERN = re.compile(r"""-m pytest|"-m",\s*"pytest"|'-m',\s*'pytest'""")


class Declared(unittest.TestCase):
    def test_ci_in_declares_pytest(self):
        with open(os.path.join(ROOT, "requirements", "ci.in"), encoding="utf-8") as fh:
            names = [ln.split("#")[0].strip().lower() for ln in fh]
        self.assertIn("pytest", names, "requirements/ci.in does not declare pytest")

    def test_ci_txt_pins_it_with_a_hash(self):
        with open(os.path.join(ROOT, "requirements", "ci.txt"), encoding="utf-8") as fh:
            txt = fh.read()
        m = re.search(r"^pytest==[\d.]+ \\\n(    --hash=sha256:[0-9a-f]{64}( \\)?\n)+", txt, re.M)
        self.assertIsNotNone(m, "requirements/ci.txt does not hash-pin pytest")


class TheHelper(unittest.TestCase):
    def test_a_missing_pytest_is_a_named_failure(self):
        with mock.patch("importlib.util.find_spec", return_value=None):
            with self.assertRaises(AssertionError) as cm:
                T.pytest_test_command()
        self.assertIn(MESSAGE, str(cm.exception))

    def test_with_pytest_it_is_this_interpreters_module_run(self):
        cmd = T.pytest_test_command()
        self.assertTrue(cmd.startswith(f"{sys.executable} -m pytest"), cmd)
        self.assertIn("-p no:cacheprovider", cmd)

    def test_the_failure_cannot_be_swallowed_as_a_skip(self):
        with mock.patch("importlib.util.find_spec", return_value=None):
            try:
                T.pytest_test_command()
            except unittest.SkipTest:                      # pragma: no cover - the defect
                self.fail("a missing pytest read as a SKIP")
            except AssertionError:
                pass


class Sweep(unittest.TestCase):
    def test_no_module_builds_a_pytest_child_command_by_hand(self):
        offenders = []
        # CORPUS: THE WORKING TREE - every test module as it is on disk, including an untracked new one
        for name in sorted(os.listdir(HERE)):
            if not (name.startswith("test_") and name.endswith(".py")) or name in NEVER_EXECUTED:
                continue
            with open(os.path.join(HERE, name), encoding="utf-8") as fh:
                src = fh.read()
            for no, line in enumerate(src.splitlines(), 1):
                code = line.split("#")[0]
                if not _PATTERN.search(code):
                    continue
                if "pytest_test_command" in line or "python -m pytest tests/" in line:
                    continue
                if line.lstrip().startswith(("python -m", '"""', "'''")):
                    continue
                offenders.append(f"{name}:{no}: {line.strip()[:90]}")
        self.assertEqual([], offenders, "build the command with _tr_support.pytest_test_command()")

    def test_the_never_executed_list_is_honest(self):
        for name in NEVER_EXECUTED:
            self.assertTrue(os.path.isfile(os.path.join(HERE, name)), name)


if __name__ == "__main__":
    unittest.main()
