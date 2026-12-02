"""0.0.30 W5 (probe 45787891429): a read of a terminal waits for what it expects.

`test_f_pair_channels.LinkOnlyToATerminal` read the pty with ONE `os.read` and, on the Linux runner, got
only the first line of what `say` printed (a pty returns what it has so far). The CLASS: a single read
of a stream that delivers in pieces. The control is `test_f_pair_channels._read_pty_until`, and this
module pins that it really waits - with a writer that delivers the second half late.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import os
import threading
import time
import unittest

import _support  # noqa: F401

import test_f_pair_channels as PC

POSIX = os.name == "posix"


@unittest.skipUnless(POSIX, "a POSIX pty")
class ThePtyReadWaits(unittest.TestCase):
    def _pty(self):
        import pty
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        return master, slave

    def test_a_late_second_half_is_waited_for(self):
        master, slave = self._pty()
        os.write(slave, b"first line\r\n")
        threading.Timer(0.5, lambda: os.write(slave, b"second line\r\n")).start()
        got = PC._read_pty_until(master, ["first line", "second line"])
        self.assertIn("first line", got)
        self.assertIn("second line", got)

    def test_it_is_bounded_when_the_rest_never_comes(self):
        master, slave = self._pty()
        os.write(slave, b"only line\r\n")
        t0 = time.monotonic()
        got = PC._read_pty_until(master, ["only line", "never"], timeout=1.0)
        self.assertLess(time.monotonic() - t0, 5)
        self.assertIn("only line", got)
        self.assertNotIn("never", got)

    def test_the_terminal_test_does_not_use_a_single_read(self):
        with open(PC.__file__, encoding="utf-8") as fh:
            src = fh.read()
        self.assertNotIn("got = os.read(master, 65536)", src)
        self.assertIn("_read_pty_until(master", src)


if __name__ == "__main__":
    unittest.main()
