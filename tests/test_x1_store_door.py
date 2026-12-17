"""0.0.31 X1 (M6/B6, D36 d): no test writes a REAL `.mokata/` store — the store door.

Business rules:
  * A test (or product code it calls) that writes the running checkout's `.mokata/`, or from a linked
    worktree the MAIN checkout's, is refused with `StoreOutsideTempRoot` before the write happens:
    an `open` for writing, an `os.replace`/`os.rename` destination, a `sqlite3.connect` (B6).
  * Reads are not refused, and a write under the test's own temp root is not refused.
  * The refusal is latched: a test that swallows it still fails (checked here by clearing the latch
    the planted writes leave, which is the only way this module itself stays green).
  * The modules that wrote a real store before the door are on `_store_door_ledger.tsv`, one row per
    module, SHRINK-ONLY: a new row reds, a row whose module is gone reds (D36 d). Fixing them is 0.0.32.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

import os
import sqlite3
import tempfile
import unittest

import _support
import _store_door as D

#: The ledger's size when the door landed (0.0.31 X1). It may only fall.
LEDGER_AT_X1 = 22
REASON = "pre-existing store write, 0.0.31 X1"


class B6_TheDoorRefuses(unittest.TestCase):
    def setUp(self):
        self.before = len(D.LATCH)
        self.addCleanup(self._clear)
        self.main_store = os.path.join(D.main_checkout(_support.REPO), ".mokata")

    def _clear(self):
        del D.LATCH[self.before:]

    def _target(self, name):
        return os.path.join(self.main_store, "x1-store-door-probe-" + name)

    def test_b6_open_for_write_is_refused_and_nothing_is_written(self):
        p = self._target("open")
        with self.assertRaises(D.StoreOutsideTempRoot) as cm:
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("x")
        self.assertIn("test_x1_store_door.py", str(cm.exception))
        self.assertFalse(os.path.exists(p))
        self.assertEqual(len(D.LATCH), self.before + 1)

    def test_b6_os_replace_into_the_store_is_refused(self):
        d = tempfile.mkdtemp()
        self.addCleanup(_support_rm, d)
        src = os.path.join(d, "f")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write("x")
        for fn in (os.replace, os.rename):
            with self.subTest(fn=fn.__name__), self.assertRaises(D.StoreOutsideTempRoot):
                fn(src, self._target(fn.__name__))
        self.assertTrue(os.path.exists(src))

    def test_b6_sqlite_connect_in_the_store_is_refused(self):
        p = self._target("db")
        with self.assertRaises(D.StoreOutsideTempRoot):
            sqlite3.connect(p)
        self.assertFalse(os.path.exists(p))

    def test_b6_product_code_a_test_calls_is_refused(self):
        from mokata.state import StateStore
        from mokata.tdd_state import state_dir
        with self.assertRaises(D.StoreOutsideTempRoot):
            StateStore(state_dir(_support.REPO)).write("x1-store-door-probe", {"x": 1})

    def test_b6_reads_and_temp_roots_are_not_refused(self):
        with self.assertRaises(FileNotFoundError):
            open(self._target("read"), encoding="utf-8")
        d = tempfile.mkdtemp()
        self.addCleanup(_support_rm, d)
        os.makedirs(os.path.join(d, ".mokata"))
        with open(os.path.join(d, ".mokata", "f"), "w", encoding="utf-8") as fh:
            fh.write("x")
        self.assertEqual(len(D.LATCH), self.before)

    def test_b6_the_door_watches_the_main_checkout_from_a_worktree(self):
        self.assertIn(os.path.join(os.path.normcase(os.path.realpath(
            D.main_checkout(_support.REPO))), ".mokata", ""), D._DIRS)


class TheLedgerOnlyShrinks(unittest.TestCase):
    def rows(self):
        out = []
        with open(D.LEDGER, encoding="utf-8") as fh:
            for line in fh:
                if line.strip() and not line.startswith("#"):
                    out.append(line.rstrip("\n").split("\t"))
        return out

    def test_every_row_names_a_live_test_module_once_with_the_reason(self):
        rows = self.rows()
        names = [r[0] for r in rows]
        self.assertEqual(len(names), len(set(names)), "a module is listed twice")
        here = os.path.dirname(os.path.abspath(__file__))
        for r in rows:
            with self.subTest(row=r[0]):
                self.assertEqual(len(r), 2, r)
                self.assertEqual(r[1], REASON)
                self.assertTrue(os.path.isfile(os.path.join(here, r[0] + ".py")),
                                f"{r[0]} is gone: delete its row (stale)")

    def test_the_ledger_never_grows(self):
        self.assertLessEqual(len(self.rows()), LEDGER_AT_X1,
                             "a new module on the store-door ledger: fix the test (write under "
                             "tempfile.mkdtemp) instead of listing it")

    def test_the_door_reads_this_ledger(self):
        self.assertEqual(sorted(D._ALLOWED), sorted(r[0] for r in self.rows()))
        self.assertNotIn("test_x1_store_door", D._ALLOWED)


def _support_rm(d):
    import shutil
    shutil.rmtree(d, True)


if __name__ == "__main__":
    unittest.main()
