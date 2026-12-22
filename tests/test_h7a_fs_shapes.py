"""0.0.32 H7a (ST-18) — the probe floor, filesystem shapes: schema mismatch, read-only, disk full.

Each probe asserts mokata WORKS or REFUSES WITH A NAMED MESSAGE. Only the probes that hold on today's
tree live here; the ones that red (a traceback where a refusal belongs, a foreign-schema store read as
empty) are recorded findings (ST-18) for the fixing lane, not in this file.

Disk full is a patched write layer (`os.fsync` raising ENOSPC) — an OS-provided small volume needs
root on macOS/Linux and a different tool per OS, so the failing layer is stated, not simulated by size.
Read-only is `chmod` on the `.mokata/` tree (a non-root user; skipped as 'cannot probe' when root).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import errno
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)
import _h7a_probe as H

from mokata import atomicfile, state


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="h7a-fs-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.makedirs(os.path.join(self.tmp, "process-home"))
        H.pin_process(self, os.path.join(self.tmp, "process-home"))


class SchemaMismatch(_Base):
    """A `.mokata/` written by a build with a different manifest schema is refused by name."""

    def _manifest(self, repo):
        return os.path.join(repo, ".mokata", "manifest.json")

    def _set(self, repo, **patch):
        with open(self._manifest(repo), encoding="utf-8") as fh:
            m = json.load(fh)
        m.update(patch)
        with open(self._manifest(repo), "w", encoding="utf-8") as fh:
            json.dump(m, fh)

    def test_a_manifest_from_a_newer_schema_is_refused_by_name(self):
        repo, home = H.initialized_repo(self.tmp, "minimal")
        self._set(repo, manifest_version=99)
        rc, out = H.mokata(repo, home, "status")
        self.assertEqual(H.named_outcome(rc, out), "")
        self.assertNotEqual(rc, 0)
        self.assertIn("manifest_version 99 is unsupported", out)

    def test_a_manifest_from_an_older_schema_is_refused_by_name(self):
        repo, home = H.initialized_repo(self.tmp, "minimal")
        self._set(repo, manifest_version=0)
        rc, out = H.mokata(repo, home, "status")
        self.assertEqual(H.named_outcome(rc, out), "")
        self.assertNotEqual(rc, 0)
        self.assertIn("manifest_version 0 is unsupported", out)

    def test_a_truncated_manifest_is_refused_by_name(self):
        repo, home = H.initialized_repo(self.tmp, "minimal")
        with open(self._manifest(repo), "w", encoding="utf-8") as fh:
            fh.write('{"manifest_version": 1, "profi')
        rc, out = H.mokata(repo, home, "status")
        self.assertEqual(H.named_outcome(rc, out), "")
        self.assertNotEqual(rc, 0)
        self.assertIn("not valid JSON", out)


@unittest.skipIf(sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                 "mode bits do not make a Windows tree read-only, and root ignores them: cannot probe")
class ReadOnlyFilesystem(_Base):
    """`.mokata/` is not writable (a read-only checkout, a CI cache mount)."""

    def setUp(self):
        super().setUp()
        self.repo, self.home = H.initialized_repo(self.tmp)
        restore = H.make_read_only(os.path.join(self.repo, ".mokata"))
        self.addCleanup(restore)

    def test_read_only_commands_still_work(self):
        for cmd in (("status",), ("doctor",), ("tour",)):
            rc, out = H.mokata(self.repo, self.home, *cmd)
            self.assertEqual(H.named_outcome(rc, out), "", cmd)
            self.assertEqual(rc, 0, (cmd, out))

    def test_the_session_start_hook_still_briefs(self):
        r = subprocess.run([sys.executable, "-m", "mokata.hook_cli", "session-start"], cwd=self.repo,
                           input=json.dumps({"cwd": self.repo}), capture_output=True, text=True,
                           env=H.clean_env(self.home))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("Traceback", r.stdout + r.stderr)
        self.assertIn("additionalContext", r.stdout)


class DiskFull(_Base):
    """ENOSPC at the write layer: the old bytes survive, no temp file is left, the error is the OS's."""

    def _full(self, fd):
        raise OSError(errno.ENOSPC, "No space left on device")

    def _assert_nothing_stray(self, directory):
        self.assertEqual([n for n in os.listdir(_support.fixture_root(directory)) if n.endswith(".tmp") or n.startswith(".tmp")],
                         [])

    def test_atomic_write_keeps_the_old_file_and_leaves_no_temp(self):
        d = os.path.join(self.tmp, "w")
        os.makedirs(d)
        target = os.path.join(d, "f.json")
        atomicfile.atomic_write_text(target, "old\n")
        with mock.patch("os.fsync", self._full):
            with self.assertRaises(OSError) as cm:
                atomicfile.atomic_write_text(target, "new\n")
        self.assertEqual(cm.exception.errno, errno.ENOSPC)
        with open(target, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "old\n")
        self._assert_nothing_stray(d)

    def test_a_state_update_keeps_the_old_state_and_leaves_no_temp(self):
        d = os.path.join(self.tmp, "s")
        os.makedirs(d)
        target = os.path.join(d, "s.json")
        state.rmw_json(target, lambda cur: {"n": 1}, key="h7a-probe", default={})
        with mock.patch("os.fsync", self._full):
            with self.assertRaises(OSError) as cm:
                state.rmw_json(target, lambda cur: {"n": 2}, key="h7a-probe", default={})
        self.assertEqual(cm.exception.errno, errno.ENOSPC)
        with open(target, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), {"n": 1})
        self._assert_nothing_stray(d)

    def test_a_failed_config_write_leaves_the_manifest_intact(self):
        repo, home = H.initialized_repo(self.tmp, "minimal")
        manifest = os.path.join(repo, ".mokata", "manifest.json")
        with open(manifest, "rb") as fh:
            before = fh.read()
        rc, out = H.enospc_cli(repo, home, "config", "--yes", "set", "settings.sessions.worktree", "never")
        # Only the invariant here: a failed write leaves the old bytes. HOW it refuses (today a raw
        # OSError) is the red probe's finding, not this test's: a traceback must not satisfy a passing probe.
        self.assertNotEqual(rc, 0)
        with open(manifest, "rb") as fh:
            self.assertEqual(fh.read(), before)
        self._assert_nothing_stray(os.path.join(repo, ".mokata"))


if __name__ == "__main__":
    unittest.main()
