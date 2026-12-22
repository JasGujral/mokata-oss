"""0.0.32 H7a (ST-18) — the probe floor: secret-scan cost on multi-megabyte input, and escape
sequences in test output shown by the terminal.

Scan cost is graded by SCALING, not by a wall-clock cap (no small timeouts, and a slow CI box must not
red it): 8x the input must cost far less than quadratic time, and a secret at the end of a multi-MB
input must still be found — through the real hook as well as the scanner. The terminal probe asserts
that the text mokata prints for a failing suite carries no raw control byte from that suite's output.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import json
import os
import random
import re
import shutil
import string
import subprocess
import sys
import tempfile
import time
import unittest

import _support  # noqa: F401  (puts src/ on the path)
import _h7a_probe as H

from mokata.govern import secrets_scan as S

# Built at run time: a literal documented-format key in this file would trip the secret guard on the
# very commit that adds it.
KEY = "AK" + "IA" + "IOSFODNN7" + "EXAMPLE"


def _noise(nbytes, seed=1):
    rnd = random.Random(seed)
    alphabet = string.ascii_letters + string.digits
    out, size = [], 0
    while size < nbytes:
        line = "val_%d = '%s'" % (len(out), "".join(rnd.choice(alphabet) for _ in range(60)))
        out.append(line)
        size += len(line) + 1
    return "\n".join(out)


class SecretScanOnLargeInput(unittest.TestCase):
    MB = 1024 * 1024

    def setUp(self):
        home = tempfile.mkdtemp(prefix="h7a-scan-home-")
        self.addCleanup(shutil.rmtree, home, True)
        H.pin_process(self, home)

    def test_the_scan_scales_no_worse_than_near_linearly(self):
        small, large = _noise(1 * self.MB), _noise(8 * self.MB)
        t_small = float("inf")
        for _ in range(3):                      # best of three: the small run is the ratio's floor
            t0 = time.perf_counter()
            S.scan(small)
            t_small = min(t_small, time.perf_counter() - t0)
        t0 = time.perf_counter()
        S.scan(large)
        t_large = time.perf_counter() - t0
        # 8x the bytes: linear is ~8x, quadratic ~64x. 24x leaves room for a noisy box and fails a
        # real regression to superlinear cost.
        self.assertLess(t_large, t_small * 24,
                        "8 MB took %.2fs against %.2fs for 1 MB" % (t_large, t_small))

    def test_one_very_long_line_scales_too(self):
        t_small = float("inf")
        for _ in range(3):
            t0 = time.perf_counter()
            S.scan("a" * self.MB)
            t_small = min(t_small, time.perf_counter() - t0)
        t0 = time.perf_counter()
        S.scan("a" * (4 * self.MB))
        t_large = time.perf_counter() - t0
        self.assertLess(t_large, t_small * 12,
                        "4 MB line took %.2fs against %.2fs for 1 MB" % (t_large, t_small))

    def test_a_secret_at_the_end_of_four_megabytes_is_found(self):
        kinds = {f.kind for f in S.scan(_noise(4 * self.MB) + "\nAWS_KEY=" + KEY + "\n")}
        self.assertIn("aws-access-key", kinds)

    def test_the_hook_blocks_a_four_megabyte_write_with_a_secret_at_the_end(self):
        content = _noise(4 * self.MB) + "\nAWS_KEY=" + KEY + "\n"
        envelope = json.dumps({"tool_name": "Write",
                               "tool_input": {"file_path": "big.txt", "content": content}})
        r = subprocess.run([sys.executable, "-m", "mokata.hook_cli", "secret-guard"], input=envelope,
                           capture_output=True, text=True, env=H.clean_env(tempfile.gettempdir()))
        self.assertEqual(r.returncode, 2, "exit %s: %s" % (r.returncode, r.stderr[-300:]))
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("aws-access-key", r.stderr)


_ESC = re.compile("[\x00-\x08\x0b-\x1f\x7f]")     # every control byte but \t and \n


class EscapesInTestOutput(unittest.TestCase):
    """A suite's output is attacker-shaped text (a dependency, a fixture). The words mokata prints for
    a failing suite must not replay its escape sequences into the person's terminal."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="h7a-ansi-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.makedirs(os.path.join(self.tmp, "process-home"))
        H.pin_process(self, os.path.join(self.tmp, "process-home"))

    def test_the_baseline_report_for_a_failing_suite_carries_no_control_byte(self):
        repo, home = H.initialized_repo(self.tmp)
        suite = os.path.join(self.tmp, "suite.py")          # a file, not `printf`: cmd.exe runs it too
        with open(suite, "w", encoding="utf-8") as fh:
            fh.write("import sys\nsys.stderr.write('FAIL \\x1b]0;pwned\\x07\\x1b[2J\\x1b[31mx\\x1b[0m\\n')\n"
                     "sys.exit(1)\n")
        cmd = '"%s" "%s"' % (sys.executable, suite)
        rc, out = H.mokata(repo, home, "baseline", "--cmd", cmd)
        self.assertEqual(rc, 1, out)
        self.assertIn("baseline: RED", out)
        self.assertEqual(_ESC.findall(out), [], repr(out))


if __name__ == "__main__":
    unittest.main()
