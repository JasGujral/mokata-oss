"""0.0.32 H7b — H7a's RED probe, fixed in the product and moved here with its assertions as filed
(its RED run is kept with H7a's evidence). It was: ST-12: `session_signals` hands back an octal-escaped path for a non-ASCII name.

Run: env -u GIT_CONFIG_PARAMETERS PYTHONPATH=tests <venv>/bin/python -m unittest <this file>
Cause: `memory/intentions.py` parses `git status --porcelain` without `-z` (core.quotepath escapes).
Hermetic (fix round 1): the process runs under `H.pin_process`, so a runner whose own ~/.gitconfig
sets `core.quotepath=false` no longer turns this red probe green by accident.
NFD is real (fix round 1): the fixture repo sets `core.precomposeunicode=false`, so git reports the
NFD bytes on macOS too (Linux never precomposes). Byte-exact: no normalization on either side.
"""
import os
import shutil
import tempfile
import unicodedata
import unittest

import _support  # noqa: F401
import _h7a_probe as H
from mokata.memory import intentions as I


class SignalsNonAscii(unittest.TestCase):
    def _repo(self, form):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        repo, home = os.path.join(tmp, "repo"), os.path.join(tmp, "home")
        os.makedirs(repo)
        os.makedirs(home)
        H.pin_process(self, home)
        H.git(repo, "init", "-q", "-b", "main")
        H.git(repo, "config", "core.precomposeunicode", "false")
        name = unicodedata.normalize(form, "caf\u00e9.py")
        with open(os.path.join(repo, name), "w", encoding="utf-8") as fh:
            fh.write("x = 1\n")
        return repo, name

    def test_nfc_name_arrives_byte_exact(self):
        repo, name = self._repo("NFC")
        self.assertEqual(I.session_signals(repo).paths, [name])

    def test_nfd_name_arrives_byte_exact(self):
        repo, name = self._repo("NFD")
        self.assertEqual([p.encode("utf-8") for p in I.session_signals(repo).paths],
                         [name.encode("utf-8")])


if __name__ == "__main__":
    unittest.main()
