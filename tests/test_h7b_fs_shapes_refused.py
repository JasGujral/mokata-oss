"""0.0.32 H7b — H7a's RED probe, fixed in the product and moved here with its assertions as filed
(its RED run is kept with H7a's evidence). It was: filesystem shapes (doc 114 §7.4).

Run: env -u GIT_CONFIG_PARAMETERS PYTHONPATH=tests <venv>/bin/python -m unittest <this file>
Each probe states the rule it holds: mokata WORKS or REFUSES WITH A NAMED MESSAGE — never a traceback,
and never reads a store written under another schema as if it were empty.
"""
import os
import shutil
import sqlite3
import tempfile
import unittest

import _support  # noqa: F401
import _h7a_probe as H


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="h7a-red-")
        self.addCleanup(shutil.rmtree, self.tmp, True)


@unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root ignores mode bits")
class ReadOnlyFilesystemRefusals(_Base):
    def setUp(self):
        super().setUp()
        self.repo, self.home = H.initialized_repo(self.tmp)
        self.addCleanup(H.make_read_only(os.path.join(self.repo, ".mokata")))

    def _named(self, *cmd):
        rc, out = H.mokata(self.repo, self.home, *cmd)
        self.assertEqual(H.named_outcome(rc, out), "", cmd)

    def test_memory_export_on_a_read_only_store_refuses_by_name(self):
        self._named("memory", "export", os.path.join(self.home, "bk.json"))

    def test_spec_check_on_a_read_only_store_refuses_by_name(self):
        self._named("spec-check")

    def test_config_set_on_a_read_only_store_refuses_by_name(self):
        self._named("config", "--yes", "set", "settings.sessions.worktree", "never")


class DiskFullRefusal(_Base):
    def test_config_set_with_a_full_disk_refuses_by_name(self):
        repo, home = H.initialized_repo(self.tmp, "minimal")
        rc, out = H.enospc_cli(repo, home, "config", "--yes", "set", "settings.sessions.worktree", "never")
        self.assertEqual(H.named_outcome(rc, out), "")


class ForeignSchemaStore(_Base):
    """A memory store written under another schema is the user's data: refuse by name, never read it
    as empty (and never write over it)."""

    def test_a_foreign_memory_db_is_named_not_read_as_empty(self):
        repo, home = H.initialized_repo(self.tmp)
        db = os.path.join(repo, ".mokata", "temp_local", "memory", "memory.db")
        os.makedirs(os.path.dirname(db), exist_ok=True)
        if os.path.exists(db):
            os.remove(db)
        c = sqlite3.connect(db)
        c.execute("create table items(zzz text)")
        c.execute("insert into items values ('a note written by a newer mokata')")
        c.execute("pragma user_version=99")
        c.commit()
        c.close()
        rc, out = H.mokata(repo, home, "memory", "export", os.path.join(home, "bk.json"))
        low = out.lower()
        self.assertTrue(rc != 0 and any(w in low for w in ("schema", "version", "incompatible", "unsupported")),
                        "a foreign-schema store was read as empty: rc=%s %r" % (rc, out.strip()[:200]))


if __name__ == "__main__":
    unittest.main()
