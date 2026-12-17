"""0.0.31 S1b — the assumptions audit (design cell 3).

Before planning a change to existing code, each technical assumption carries its `path:line`
evidence, a confidence and what breaks if it is wrong. Spec emit refuses a HIGH-confidence
assumption with no evidence ("a guess"); the three fields are optional, so a clarify-cap assumption
with none of them — a stored spec included — reads back and serialises to the same bytes.
"""
import json
import unittest

import _support  # noqa: F401

from mokata.engine.emit import spec_for_emit
from mokata.engine.spec import Spec
from mokata.plan_tasks import clarify_from_payload, seal


def _payload(assumptions):
    return {"title": "t", "criteria": [{"id": "AC-1", "text": "x"}],
            "tests": [{"name": "test_x", "ac_ids": ["AC-1"]}],
            "tasks": [{"id": "T1", "title": "t", "ac_ids": ["AC-1"], "scope": ["*"]}],
            "assumptions": assumptions}


class Cell3_AHighAssumptionNeedsEvidence(unittest.TestCase):

    def test_emit_refuses_high_confidence_with_no_evidence(self):
        for ev in (None, [], ["  "]):
            a = {"id": "A1", "text": "parse() never returns None", "confidence": "high"}
            if ev is not None:
                a["evidence"] = ev
            with self.subTest(evidence=ev):
                with self.assertRaisesRegex(ValueError, r"assumption A1: .*no evidence is a guess"):
                    spec_for_emit(_payload([a]))

    def test_emit_accepts_high_confidence_with_path_line_evidence(self):
        a = {"id": "A1", "text": "parse() never returns None", "confidence": "high",
             "evidence": ["src/parse.py:42", "tests/test_parse.py:9"],
             "breaks": "the None branch in report() goes untested"}
        spec, _tests = spec_for_emit(_payload([a]))
        (got,) = spec.assumptions
        self.assertEqual(("src/parse.py:42", "tests/test_parse.py:9"), got.evidence)
        self.assertEqual("high", got.confidence)
        self.assertEqual("the None branch in report() goes untested", got.breaks)

    def test_medium_and_low_may_stand_on_no_evidence(self):
        for conf in ("medium", "low"):
            with self.subTest(conf=conf):
                (_q, (a,)) = clarify_from_payload([], [{"id": "A1", "text": "t",
                                                        "confidence": conf}])
                self.assertEqual(conf, a.confidence)

    def test_a_confidence_outside_the_three_is_refused(self):
        for conf in ("High", "certain", 3):
            with self.subTest(conf=conf):
                with self.assertRaisesRegex(ValueError, r"assumption A1: `confidence`"):
                    clarify_from_payload([], [{"id": "A1", "text": "t", "confidence": conf}])

    def test_evidence_that_is_not_path_line_is_refused(self):
        for ev in (["src/parse.py"], ["src/parse.py:"], [":12"], ["see parse"], "src/a.py:1",
                   [42]):
            with self.subTest(evidence=ev):
                with self.assertRaisesRegex(ValueError, r"assumption A1: `evidence`"):
                    clarify_from_payload([], [{"id": "A1", "text": "t", "confidence": "low",
                                               "evidence": ev}])


class Cell3_OldAssumptionsReadUnchanged(unittest.TestCase):

    def test_a_clarify_cap_assumption_keeps_its_bytes_and_hash(self):
        stored = {"title": "t", "criteria": [{"id": "AC-1", "text": "x"}], "approach": None,
                  "domains": [], "tasks": [], "clarifications": [],
                  "assumptions": [{"id": "A1", "text": "proceed on UTC", "for": ""}]}
        sealed = seal(dict(stored))
        back = seal(Spec.from_dict(stored).to_dict())
        self.assertEqual(json.dumps(sealed, sort_keys=True), json.dumps(back, sort_keys=True))
        (_q, (a,)) = clarify_from_payload([], [{"id": "A1", "text": "proceed on UTC"}])
        self.assertEqual({"id": "A1", "text": "proceed on UTC", "for": ""}, a.to_dict())

    def test_the_audit_fields_survive_a_re_read(self):
        """A stored audited assumption read back (an amend re-reads the spec) keeps every field."""
        a = {"id": "A1", "text": "t", "for": "", "evidence": ["src/a.py:3"],
             "confidence": "high", "breaks": "b"}
        stored = {"title": "t", "criteria": [{"id": "AC-1", "text": "x"}], "approach": None,
                  "domains": [], "tasks": [], "clarifications": [], "assumptions": [a]}
        self.assertEqual([a], Spec.from_dict(stored).to_dict()["assumptions"])


if __name__ == "__main__":
    unittest.main()
