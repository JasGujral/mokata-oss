"""Stage B4 (0.0.12) — the sandbox-disk-artifact guard for the 2 SQLite playbook tests.

`test_govern_wiring.TestPlaybookDenseSurface.{test_dense_flag_runs_clean,test_default_runs_clean}`
build a file-backed SQLiteBackend (via run_playbook → MemoryStore.from_surface). On a native
filesystem (CI + any normal dev machine) that works and the tests RUN + PASS. In the mokata
build sandbox the overlay FS raises `sqlite3.OperationalError: disk I/O error` when SQLite opens
the on-disk DB (doc 60 / doc 02 0.0.11 caveat) — a broken-disk artifact, unrelated to the code
under test.

`sqlite_disk_ok()` is the PRECISE guard: it performs the SAME create-table + write a file-backed
SQLiteBackend does, so it returns False EXACTLY (and only) when that real on-disk artifact
genuinely can't exist — the sandbox broken-disk case. On native fs it returns True, so the tests
RUN. It never weakens the tests into always-skip, and it never silently skips on an unrelated
error.

B4-FU: the probe MUST exercise the SAME on-disk location `SQLiteBackend` writes to (the repo
`.mokata/temp_local/memory` dir), NOT a system /tmp dir — a split-disk sandbox backs /tmp SQLite
fine while the repo dir raises `disk I/O error`. `TestProbeTargetsBackendLocation` locks that so
the fix can't regress to probing /tmp.
"""

import os
import sqlite3
import unittest
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)
from _support import sqlite_disk_ok


class TestSqliteDiskProbe(unittest.TestCase):
    @unittest.skipUnless(sqlite_disk_ok(), "sandbox broken-disk — the native-fs assertion runs on CI/dev")
    def test_native_fs_reports_disk_ok(self):
        # On a native fs (CI / dev) the probe must let the tests RUN. Guarded so it skips cleanly
        # on the broken-disk sandbox rather than failing there (same degrade-clean posture).
        self.assertTrue(sqlite_disk_ok())

    def test_disk_io_error_reports_not_ok(self):
        # The sandbox broken-disk case: SQLite raises OperationalError('disk I/O error').
        # The probe must report NOT ok so the 2 tests skip CLEANLY (never error).
        from _support import _probe_sqlite_disk
        with mock.patch("sqlite3.connect",
                        side_effect=sqlite3.OperationalError("disk I/O error")):
            self.assertFalse(_probe_sqlite_disk())

    def test_unrelated_operational_error_still_runs(self):
        # PRECISION: a non-disk OperationalError must NOT trigger a spurious skip — default to
        # running so a real problem surfaces as a real failure, never a silent skip.
        from _support import _probe_sqlite_disk
        with mock.patch("sqlite3.connect",
                        side_effect=sqlite3.OperationalError("near \"x\": syntax error")):
            self.assertTrue(_probe_sqlite_disk())

    def test_probe_is_cached_and_boolean(self):
        self.assertIsInstance(sqlite_disk_ok(), bool)
        self.assertEqual(sqlite_disk_ok(), sqlite_disk_ok())


class TestProbeTargetsBackendLocation(unittest.TestCase):
    """B4-FU, moved at 0.0.31 X1 (L5): the probe exercises the disk the guarded tests' SQLiteBackend
    writes to. Those tests now run under a system-temp root (`test_govern_wiring._scratch_cwd`), never
    the checkout's `.mokata/` (the store door refuses that), so the probe lives in the tests' own
    scratch (`_support.TEST_CACHE_HOME`, a system-temp `mkdtemp`) — the same disk."""

    def _scratch(self):
        return os.path.realpath(_support.TEST_CACHE_HOME)

    def test_probe_dir_is_under_the_tests_scratch(self):
        from _support import _sqlite_probe_dir
        self.assertTrue(os.path.realpath(_sqlite_probe_dir()).startswith(self._scratch() + os.sep))

    def test_the_probe_and_the_guarded_tests_share_a_disk(self):
        import tempfile
        self.assertEqual(os.stat(self._scratch()).st_dev,
                         os.stat(os.path.realpath(tempfile.gettempdir())).st_dev)

    def test_probe_connects_under_the_scratch(self):
        from _support import _probe_sqlite_disk
        seen = []
        with mock.patch("os.makedirs"), \
             mock.patch("sqlite3.connect", side_effect=lambda p, *a, **k: seen.append(p)):
            _probe_sqlite_disk()
        self.assertTrue(seen, "probe never opened a DB")
        self.assertTrue(os.path.realpath(seen[0]).startswith(self._scratch() + os.sep), seen[0])

    def test_broken_scratch_disk_still_reports_not_ok(self):
        from _support import _probe_sqlite_disk
        scratch = self._scratch()

        def split_disk(path, *a, **k):
            if os.path.realpath(path).startswith(scratch + os.sep):
                raise sqlite3.OperationalError("disk I/O error")
            return sqlite3.connect(":memory:")

        with mock.patch("os.makedirs"), \
             mock.patch("sqlite3.connect", side_effect=split_disk):
            self.assertFalse(_probe_sqlite_disk())


class TestGuardedTestsRunOnNativeFs(unittest.TestCase):
    @unittest.skipUnless(sqlite_disk_ok(), "sandbox broken-disk — the run-not-skip check is a native-fs claim")
    def test_the_two_playbook_tests_are_not_skipped_here(self):
        # On native fs the 2 guarded tests must actually RUN (not skip): load them and assert
        # each executes to a PASS under a fresh result.
        import test_govern_wiring as G
        loader = unittest.TestLoader()
        names = ["test_dense_flag_runs_clean", "test_default_runs_clean"]
        for name in names:
            case = G.TestPlaybookDenseSurface(name)
            res = unittest.TestResult()
            case.run(res)
            self.assertEqual(res.skipped, [], f"{name} was skipped on native fs")
            self.assertTrue(res.wasSuccessful(), f"{name} did not pass: {res.errors or res.failures}")


if __name__ == "__main__":
    unittest.main()
