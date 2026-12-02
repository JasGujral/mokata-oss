"""0.0.30 W5 F4 (T4): ONE contract for the case of a protected folder's name.

`refuse_protected_dest` asks the REFUSE question (`fs_identity.refuse_if_inside`: "on this disk or by
ANY spelling"), which folds case by component whatever the volume does. The test beside it asserted
the opposite on a case-sensitive disk (`.MOKATA/x` is a value), probed with a helper only the test
used - so a Linux runner raised where a macOS developer never could. The two sides disagreed, and
the disagreement was invisible on the developer's disk.

The contract (the function's, because refusing is the safe side and the fold costs nothing): a
destination that is a case spelling of `.mokata/` or `.claude/` is refused ON EVERY DISK - a
case-sensitive Linux mount can hold a casefolded directory (ext4 `chattr +F`) or be mounted
case-insensitively, and nothing about the folder's name tells the caller which. The probe helper had
no product caller; it is gone.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest

import _support  # noqa: F401

from mokata import human_acts as H


class OneContract(unittest.TestCase):
    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="mk-w5-case-"))
        self.addCleanup(shutil.rmtree, self.d, True)
        os.makedirs(os.path.join(self.d, ".mokata", "backups"))
        os.makedirs(os.path.join(self.d, ".claude"))

    def test_every_case_spelling_is_refused_whatever_the_disk(self):
        for rel in ((".MOKATA", "x"), (".Mokata", "Manifest.json"), (".CLAUDE", "settings.json"),
                    (".Claude", "settings.local.json"), (".mokata", "MANIFEST.JSON"),
                    ("out", "..", ".MOKATA", "x")):
            with self.subTest(rel=rel), self.assertRaises(H.ProtectedDestination):
                H.refuse_protected_dest(os.path.join(self.d, *rel), root=self.d)

    def test_a_different_name_is_still_allowed(self):
        for rel in (("MOKATA-x", "y"), (".mokatax", "y"), ("claude", "z")):
            p = os.path.join(self.d, *rel)
            with self.subTest(rel=rel):
                self.assertEqual(os.path.realpath(p), H.refuse_protected_dest(p, root=self.d))

    def test_the_containment_question_folds_case_by_itself_not_by_what_the_disk_says(self):
        """On a case-insensitive disk (macOS) the identity walk would refuse `.MOKATA` anyway, which
        hides a missing fold. Neither folder exists here, so ONLY the fold can answer."""
        from mokata import fs_identity as FI
        base = os.path.join(tempfile.gettempdir(), "mk-w5-no-such-root-xyz", ".mokata")
        self.assertFalse(os.path.exists(os.path.dirname(base)))
        self.assertTrue(FI.refuse_if_inside(os.path.join(os.path.dirname(base), ".MOKATA", "x"), base))
        self.assertFalse(FI.refuse_if_inside(os.path.join(os.path.dirname(base), "MOKATA-x", "y"), base))

    def test_the_dead_probe_is_gone(self):
        self.assertFalse(hasattr(H, "_case_insensitive"),
                         "a disk probe nothing in the product asks - a second, weaker contract")


if __name__ == "__main__":
    unittest.main()
