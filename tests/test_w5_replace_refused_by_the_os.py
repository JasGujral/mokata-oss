"""0.0.30 W5 F3.2 (T3): `write_caller_path` when the OS refuses the replace.

The wave-5 Windows run showed `os.replace` -> `WinError 5` for a destination another handle held
open (a test held it open to prove "replaced, never written through"). That is Windows' own rule, not
a gap in the door: the replace is refused, nothing is written through the name. What the door owes is
the same on every OS - the refusal is LOUD (it propagates, never a silent half-write), the destination
keeps its old bytes, and no temp file is left behind. This pins that with a refusal injected on every
OS, so a POSIX run exercises the Windows outcome.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from unittest import mock

import _support  # noqa: F401

from mokata import human_acts as H


class ReplaceRefused(unittest.TestCase):
    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="mk-w5-rep-"))
        self.addCleanup(shutil.rmtree, self.d, True)
        self.dest = os.path.join(self.d, "a.txt")
        with open(self.dest, "w", encoding="utf-8") as fh:
            fh.write("old")

    def _refuse(self, *a, **k):
        raise PermissionError(13, "[WinError 5] Access is denied")

    def test_the_refusal_is_loud_the_old_bytes_stay_and_no_temp_is_left(self):
        with mock.patch.object(H.os, "replace", self._refuse):
            with self.assertRaises(PermissionError):
                H.write_caller_path(self.dest, b"new", root=self.d)
        with open(self.dest, encoding="utf-8") as fh:
            self.assertEqual("old", fh.read())
        self.assertEqual(["a.txt"], os.listdir(self.d), "a temp file was left behind")

    def test_the_same_through_the_path_form_without_dir_fds(self):
        with mock.patch.object(H.os, "replace", self._refuse), \
                mock.patch.object(H.os, "supports_dir_fd", set()):
            with self.assertRaises(PermissionError):
                H.write_caller_path(self.dest, b"new", root=self.d)
        self.assertEqual(["a.txt"], os.listdir(self.d))

    def test_a_replace_the_os_allows_still_writes(self):
        H.write_caller_path(self.dest, b"new", root=self.d)
        with open(self.dest, encoding="utf-8") as fh:
            self.assertEqual("new", fh.read())


if __name__ == "__main__":
    unittest.main()
