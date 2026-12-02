"""0.0.30 W5 F3 (T3, probe 45780695469): a scratch home on Windows is TWO variables, and the account's
folders must not need to exist yet.

The mirror's Windows probe showed what the wave-5 triage called "R34: the init job ends failed" and a
second red the triage had not listed (`test_h1_cli_driven.test_the_user_scope_install_is_graded...`):

  * `human_acts._win_appdata()` asked the shell's known-folder API for `%APPDATA%` WITH verification,
    so a folder that does not exist yet (a fresh `USERPROFILE`: the test's, a new account's) made
    `mokata init` die with `HumanActError: a Windows known folder cannot be found` - a crash in the
    init of a repo that has done nothing wrong. The path is wanted, not the folder: the API is now asked
    not to verify (`KF_FLAG_DONT_VERIFY`), and its failure names the folder and the HRESULT.
  * `claims.drive_cli` made its scratch home by setting `HOME` alone. `~` on Windows is `USERPROFILE`, so
    `mcp install --scope user` wrote into the RUNNER'S REAL HOME while the diff watched an empty scratch
    one. The CLASS: a scratch home is built in ONE place (`claims.scratch_env`), with both variables.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import ctypes
import inspect
import os
import unittest
from unittest import mock

import _support  # noqa: F401

from mokata import claims as C
from mokata import human_acts as H

APPDATA_ID = "{3EB685DB-65F9-4CF6-A03A-E3EF65729F3D}"


class _Shell:
    def __init__(self, hr=0):
        self.hr, self.calls = hr, []

    def SHGetKnownFolderPath(self, *a):
        self.calls.append(a)
        return self.hr


class _Ole:
    def CoTaskMemFree(self, _p):
        pass


class _Win:
    ole32 = _Ole()


def _run(shell):
    H._KNOWN_FOLDERS.clear()                 # asked once per process: each case asks afresh
    with mock.patch.object(ctypes, "WinDLL", lambda name: shell, create=True), \
            mock.patch.object(ctypes, "windll", _Win(), create=True):
        return H._win_known_folder(APPDATA_ID)


class TheKnownFolder(unittest.TestCase):
    def test_the_path_is_asked_for_without_verifying_the_folder_exists(self):
        shell = _Shell()
        _run(shell)
        flags = shell.calls[0][1]
        self.assertEqual(0x4000, flags & 0x4000, "KF_FLAG_DONT_VERIFY is not set: a folder that "
                         "does not exist yet makes `mokata init` crash")

    def test_a_failure_names_the_folder_and_the_hresult(self):
        with self.assertRaises(H.HumanActError) as cm:
            _run(_Shell(hr=0x80070002 - (1 << 32)))
        self.assertIn(APPDATA_ID, str(cm.exception))
        self.assertIn("80070002", str(cm.exception).upper())


class TheFolderIsAskedOnce(unittest.TestCase):
    """0.0.30 W5 (probe 45795237036): the shell expands a per-user folder from the process's OWN
    `%USERPROFILE%`. A test that pointed that variable at a scratch home made every LATER call answer for
    the scratch home, and a Windows shard went red on the record's location moving under the process."""

    def setUp(self):
        H._KNOWN_FOLDERS.clear()
        self.addCleanup(H._KNOWN_FOLDERS.clear)

    def test_a_second_call_returns_the_first_answer_whatever_the_shell_says_now(self):
        class Shell:
            n = 0

            def SHGetKnownFolderPath(self, g, flags, tok, out):
                Shell.n += 1
                return 0
        shells = []

        def make(name):
            shells.append(1)
            return Shell()
        with mock.patch.object(ctypes, "WinDLL", make, create=True), \
                mock.patch.object(ctypes, "windll", _Win(), create=True):
            first = H._win_known_folder(APPDATA_ID)
            with mock.patch.object(H, "_ask_known_folder", side_effect=AssertionError("asked again")):
                self.assertEqual(first, H._win_known_folder(APPDATA_ID))
        self.assertEqual(1, Shell.n)

    def test_the_warm_up_runs_at_import_and_never_raises(self):
        with open(H.__file__, encoding="utf-8") as fh:
            src = fh.read().rstrip()
        self.assertTrue(src.endswith("_warm_known_folders()"), "the warm-up must be the module's last statement")
        with mock.patch.object(H.os, "name", "nt"), \
                mock.patch.object(H, "_win_known_folder", side_effect=OSError("no shell")):
            H._warm_known_folders()          # must not raise
        if os.name != "nt":                  # (on Windows the warm-up DOES ask: that is its job)
            with mock.patch.object(H, "_win_known_folder", side_effect=AssertionError("asked off Windows")):
                H._warm_known_folders()      # off Windows it asks nothing


class TheScratchHome(unittest.TestCase):
    def test_both_variables_name_the_scratch_home(self):
        env = C.scratch_env({"A": "1", "USERPROFILE": "C:/real"}, "/scratch/home")
        self.assertEqual("/scratch/home", env["HOME"])
        self.assertEqual("/scratch/home", env["USERPROFILE"])
        self.assertEqual("1", env["A"])

    def test_no_driven_command_builds_its_home_by_hand(self):
        src = inspect.getsource(C.drive_cli)
        self.assertNotIn("HOME=", src, "build the scratch env with scratch_env(): HOME alone is not a "
                         "home on Windows")
        self.assertGreaterEqual(src.count("scratch_env("), 3)


if __name__ == "__main__":
    unittest.main()
