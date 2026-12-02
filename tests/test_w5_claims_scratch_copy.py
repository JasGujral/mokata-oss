"""0.0.30 W5 F3 (T3): the CLI-driving claims scan makes its scratch copy even when the last one
cannot be removed.

On Windows `claims.drive_cli` died in `setUpClass` (`FileExistsError: ... mokata-drive-xxx\\w`): the
previous scratch copy held read-only files (a repo's git objects), `shutil.rmtree(ignore_errors=True)`
swallowed the refusal, and `copytree` then met the directory it had failed to remove. The class: a
scratch directory that is REUSED by name after a best-effort removal. The control: removal clears the
read-only bits and retries (`claims.rm_tree`), and every copy is made in a NEW name (`fresh_copy`),
so a leftover can never be in its way.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

import _support  # noqa: F401

from mokata import claims as C


def _tmpl():
    d = tempfile.mkdtemp(prefix="mk-w5-claims-")
    os.makedirs(os.path.join(d, "tmpl", "repo", "objects"))
    for rel in ("repo/a.txt", "repo/objects/pack"):
        with open(os.path.join(d, "tmpl", *rel.split("/")), "w", encoding="utf-8") as fh:
            fh.write("x")
    return d


class RmTree(unittest.TestCase):
    def test_it_removes_a_tree_with_read_only_members(self):
        d = _tmpl()
        self.addCleanup(shutil.rmtree, d, True)
        tree = os.path.join(d, "tmpl")
        os.chmod(os.path.join(tree, "repo", "objects", "pack"), stat.S_IREAD)      # Windows: git objects
        os.chmod(os.path.join(tree, "repo", "objects"), stat.S_IREAD | stat.S_IEXEC)   # POSIX analogue
        C.rm_tree(tree)
        self.assertFalse(os.path.exists(tree))

    def test_a_missing_tree_is_not_an_error(self):
        C.rm_tree(os.path.join(tempfile.gettempdir(), "mk-w5-never-there-xyz"))


class FreshCopy(unittest.TestCase):
    def test_a_leftover_that_cannot_be_removed_does_not_block_the_next_copy(self):
        d = _tmpl()
        self.addCleanup(shutil.rmtree, d, True)
        tmpl = os.path.join(d, "tmpl")
        first = C.fresh_copy(tmpl, d, None)
        self.assertTrue(os.path.isfile(os.path.join(first, "repo", "a.txt")))
        with mock.patch.object(C, "rm_tree", lambda p: None):      # the removal failed, silently
            second = C.fresh_copy(tmpl, d, first)
        self.assertNotEqual(first, second)
        self.assertTrue(os.path.isfile(os.path.join(second, "repo", "a.txt")))

    def test_the_previous_copy_is_removed_when_it_can_be(self):
        d = _tmpl()
        self.addCleanup(shutil.rmtree, d, True)
        tmpl = os.path.join(d, "tmpl")
        first = C.fresh_copy(tmpl, d, None)
        second = C.fresh_copy(tmpl, d, first)
        self.assertFalse(os.path.exists(first))
        self.assertTrue(os.path.isdir(second))


if __name__ == "__main__":
    unittest.main()
