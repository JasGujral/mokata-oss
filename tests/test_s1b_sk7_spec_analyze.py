"""0.0.31 S1b — spec analyze (design cell 2).

A read-only cross-check of spec, plan and tasks between decompose and develop that grades ONLY
duplicate and ambiguous requirements. Its classes are disjoint from every other upgrade's finding
classes (derived over every reference that declares `finds`, not a typed pair: SK-8's
missing/partial/contradicted/unrequested included), and from what spec emit already refuses
(an orphan task, an uncovered criterion).
"""
import os
import unittest

import _support  # noqa: F401

from mokata import package_data_root
from mokata.skill_upgrades import upgrade_files

SKILLS = str(package_data_root() / "skills")
#: What spec emit already refuses (`plan_tasks.tasks_from_payload`): never graded a second time.
EMIT_REFUSED = ("orphan", "uncovered")


def _classes(meta):
    return [c.strip() for c in meta.get("finds", "").split(",") if c.strip()]


def _stem(cls):
    """`missing-requirement` and `missing` are one class: compare by the leading word."""
    return cls.split("-", 1)[0].lower()


def _analyze():
    hits = [(rel, meta) for rel, meta in upgrade_files(SKILLS)
            if rel == "spec/references/spec-analyze.md"]
    return hits[0] if hits else (None, {})


class Cell2_SpecAnalyzeGradesTwoClasses(unittest.TestCase):

    def test_it_is_a_spec_reference_grading_duplicate_and_ambiguous_only(self):
        rel, meta = _analyze()
        self.assertEqual("spec/references/spec-analyze.md", rel)
        self.assertEqual(["spec"], [h.strip() for h in meta["host"].split(",")])
        self.assertEqual({"duplicate", "ambiguous"}, {_stem(c) for c in _classes(meta)})

    def test_finding_classes_are_disjoint_across_every_upgrade(self):
        seen = {}
        for rel, meta in upgrade_files(SKILLS):
            for cls in _classes(meta):
                with self.subTest(rel=rel, cls=cls):
                    self.assertNotIn(_stem(cls), seen,
                                     f"{rel} and {seen.get(_stem(cls))} both find {cls!r}")
                    seen[_stem(cls)] = rel

    def test_it_does_not_regrade_what_emit_refuses_and_edits_nothing(self):
        rel, meta = _analyze()
        self.assertTrue(rel)
        self.assertFalse({_stem(c) for c in _classes(meta)} & set(EMIT_REFUSED))
        with open(os.path.join(SKILLS, rel), encoding="utf-8") as fh:
            body = fh.read()
        self.assertIn("already\nrefused when the spec is emitted", body)
        self.assertIn("Read only: it edits nothing", body)
        self.assertIn("`spec_amend`", body)
        for grade in ("**High**", "**Med**", "**Low**"):
            self.assertIn(grade, body)


if __name__ == "__main__":
    unittest.main()
