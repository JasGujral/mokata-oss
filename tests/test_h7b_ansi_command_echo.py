"""0.0.32 H7b — H7a's RED probe, fixed in the product and moved here with its assertions as filed
(its RED run is kept with H7a's evidence). It was: escape sequences: `baseline: RED — `<command>`` echoes the configured command raw.

Severity Low: the command is the repo's own `settings.baseline.test_command` (or `--cmd`), not test
output — the suite's OUTPUT is already kept out of the report (passing probe in
tests/test_h7a_scan_and_terminal.py). A manifest cloned from a stranger, though, replays its bytes into
the terminal on the next `mokata baseline`.
Run: env -u GIT_CONFIG_PARAMETERS PYTHONPATH=tests <venv>/bin/python -m unittest <this file>
"""
import re
import shutil
import tempfile
import unittest

import _support  # noqa: F401
import _h7a_probe as H

_CTRL = re.compile("[\x00-\x08\x0b-\x1f\x7f]")


class CommandEcho(unittest.TestCase):
    def test_a_command_with_an_escape_is_not_replayed_into_the_terminal(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        repo, home = H.initialized_repo(tmp)
        rc, out = H.mokata(repo, home, "baseline", "--cmd", "/no/such/\x1b[2Jrunner")
        self.assertEqual(_CTRL.findall(out), [], repr(out))


if __name__ == "__main__":
    unittest.main()
