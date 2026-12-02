"""0.0.30 G5 (`G3-L9-LOWS` / `CI-CHECK-SPEC-WALK-PER-SPEC`) — `mokata ci-check` reads the repo's tests ONCE.

`ci_check`'s committed-spec leg audited each committed spec with its own `scan_tests` walk of the whole
tree: 50 committed specs were 50 walks; `mokata docsync` (`spec_drift`) already walked once. Both now go
through ONE door, `docsync.audit_specs`, so:

  * the leg enters `scan_tests` once, whatever the number of specs;
  * its findings are exactly the old per-spec loop's on the same tree (same text, same order);
  * `spec_drift` and `ci_check` say the same findings;
  * at scale (500 specs x 10 ACs over a 20,000-file tree) it is still one walk.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import os
import shutil
import tempfile
import unittest
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)

from mokata import ci_check as CI
from mokata import committed_specs as CS
from mokata import docsync as D
from mokata.engine import acmapper
from mokata.init import init_repo


def _repo(n_specs, acs=3, *, filler=0, tests_for=10):
    """An initialised repo with `n_specs` committed specs of `acs` ACs each. Even specs anchor to a
    symbol that exists; odd ones to a renamed symbol (drift). The first `tests_for` specs' ACs are
    carried by tagged tests (so the AC-test rule is live); `filler` plain source files make the tree
    big."""
    root = os.path.realpath(tempfile.mkdtemp(prefix="mk-g5-walk-"))
    init_repo(root=root, profile="standard", assume_yes=True, out=lambda *a, **k: None)
    os.makedirs(os.path.join(root, "src"))
    os.makedirs(os.path.join(root, "tests"))
    with open(os.path.join(root, "src", "pay.py"), "w", encoding="utf-8") as fh:
        fh.write("def charge(card):\n    return card\n")
    for i in range(filler):
        d = os.path.join(root, "src", "f%03d" % (i // 200))
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "m%05d.py" % i), "w", encoding="utf-8") as fh:
            fh.write("X = %d\n" % i)
    lines = []
    for s in range(n_specs):
        ids = ["S%d-AC%d" % (s, a) for a in range(acs)]
        tests = []
        if s < tests_for:
            for a, aid in enumerate(ids[:-1]):          # the LAST AC of each has no test: a finding
                name = "test_s%d_ac%d" % (s, a)
                lines.append("def %s():\n    \"\"\"%s\"\"\"\n    assert True\n\n\n" % (name, aid))
                tests.append({"name": "tests/test_tagged.py::%s" % name, "ac_ids": [aid]})
        data = {"title": "spec %03d" % s, "version": 1, "tests": tests,
                "criteria": [{"id": aid, "text": "criterion %s" % aid, "anchors": [
                    {"file": "src/pay.py", "symbol": "charge" if s % 2 == 0 else "charged",
                     "kind": "impl", "source": "spec", "confidence": "high"}]} for aid in ids]}
        CS.write_committed(root, "run-%03d" % s, data)
    with open(os.path.join(root, "tests", "test_tagged.py"), "w", encoding="utf-8") as fh:
        fh.write("".join(lines))
    return root


def _old_per_spec_detail(root):
    """What the leg said before 0.0.30 G5: one `audit_spec` (one walk) per committed spec."""
    detail = []
    for spec in CS.load_committed(root).specs:
        for f in D.audit_spec(spec, root):
            detail.append(f"{spec.title} · {f.section}: {f.message}")
    return detail


class CiCheckWalksTheTestsOnce(unittest.TestCase):

    def setUp(self):
        self.root = _repo(50)
        self.addCleanup(shutil.rmtree, self.root, True)

    def test_fifty_committed_specs_enter_scan_tests_once(self):
        with mock.patch.object(acmapper, "scan_tests", wraps=acmapper.scan_tests) as spy:
            leg = CI._committed_specs_leg(self.root)
        self.assertEqual(1, spy.call_count, "one walk of the tests for every committed spec")
        self.assertEqual("block", leg.status)

    def test_the_findings_are_the_old_per_spec_loops_exactly(self):
        old = _old_per_spec_detail(self.root)
        self.assertGreater(len(old), 50, "premise: anchors AND AC tests drifted")
        self.assertTrue(any("has no test carrying its id" in d for d in old))
        self.assertTrue(any("does not resolve" in d for d in old))
        self.assertEqual(old, CI._committed_specs_leg(self.root).detail)

    def test_docsync_and_ci_check_say_the_same_findings(self):
        drift = D.spec_drift(self.root)
        leg = CI._committed_specs_leg(self.root)
        self.assertEqual([f"{f.section}: {f.message}" for f in drift.findings], leg.detail)

    def test_one_committed_spec_keeps_its_title_in_the_detail(self):
        one = _repo(1)
        self.addCleanup(shutil.rmtree, one, True)
        leg = CI._committed_specs_leg(one)
        self.assertEqual(_old_per_spec_detail(one), leg.detail)
        self.assertTrue(all(d.startswith("spec 000 · ") for d in leg.detail), leg.detail)

    def test_the_block_names_the_amend_that_works_in_a_fresh_clone(self):
        leg = CI._committed_specs_leg(self.root)
        self.assertIn("mokata spec amend --file <spec.json>", leg.unblock)


class AtScaleItIsStillOneWalk(unittest.TestCase):
    """500 committed specs x 10 ACs over a 20,000-file tree: one `scan_tests`, and the findings
    are the old loop's on a sample."""

    def test_five_hundred_specs_twenty_thousand_files_one_walk(self):
        root = _repo(500, acs=10, filler=20000, tests_for=10)
        self.addCleanup(shutil.rmtree, root, True)
        with mock.patch.object(acmapper, "scan_tests", wraps=acmapper.scan_tests) as spy:
            leg = CI._committed_specs_leg(root)
        self.assertEqual(1, spy.call_count)
        self.assertEqual("block", leg.status)
        anchors = [d for d in leg.detail if "does not resolve" in d]
        self.assertEqual(250 * 10, len(anchors), "every odd spec's every AC anchor drifted")
        missing = [d for d in leg.detail if "has no test carrying its id" in d]
        self.assertEqual(10, len(missing), "the tagged specs' last ACs, and only those")


if __name__ == "__main__":
    unittest.main()
