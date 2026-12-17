"""T12 (0.0.31 R1, RT-4): the always-loaded listing (every model-invocable skill's name +
description + when_to_use, which Claude Code puts in EVERY turn) never grows past its recorded
ceiling. A new skill is born `disable-model-invocation: true`; the shipped domain skills stay on
(11 since 0.0.31 S0: three domains became references of a host skill).

The ceiling is RECORDED in `router_floor.json` (`listing`), never re-read from the live listing.
"""
import os
import sys
import unittest

import _support
from mokata import catalog
from mokata.domains import shipped_domain_skills

sys.path.insert(0, os.path.join(_support.REPO, "scripts"))
import skill_evals as SE  # noqa: E402

SNAP = _support.corpus_snapshot(_support.SHIPS)


def listing_findings(now, rec):
    out = []
    if now["chars"] > rec["chars"]:
        out.append(f"listing is {now['chars']} chars, ceiling {rec['chars']}")
    new = sorted(set(now["units"]) - set(rec["units"]))
    if new:
        out.append(f"model-invocable units not in the recorded listing: {new} — a new skill "
                   "starts `disable-model-invocation: true`")
    return out


class T12_TheListingCeiling(unittest.TestCase):
    def test_the_live_listing_is_under_the_recorded_ceiling(self):
        rec = SE.load_floor(SNAP)["listing"]
        self.assertEqual([], listing_findings(SE.listing_now(SNAP), rec))

    def test_the_domain_skills_stay_model_invocable(self):
        units = catalog.load()["units"]
        self.assertEqual(11, len(shipped_domain_skills()))
        for name in shipped_domain_skills():
            with self.subTest(skill=name):
                self.assertTrue(units[name]["model_invocable"])

    def test_a_new_model_invocable_skill_reds(self):
        rec = SE.load_floor(SNAP)["listing"]
        now = {"chars": rec["chars"], "units": list(rec["units"]) + ["zz-new"]}
        self.assertEqual(1, len(listing_findings(now, rec)))
        now = {"chars": rec["chars"] + 1, "units": list(rec["units"])}
        self.assertEqual(1, len(listing_findings(now, rec)))

    def test_the_ceiling_is_recorded_not_live(self):
        rec = SE.load_floor(SNAP)["listing"]
        self.assertIsInstance(rec["chars"], int)
        self.assertTrue(rec["units"])

    def test_a_re_record_never_moves_the_ceiling(self):
        """`route --record` keeps the recorded listing: re-reading the live one would let a grown
        listing ratchet its own ceiling up."""
        from unittest import mock
        old = SE.load_floor(SNAP)
        old = dict(old, listing={"chars": 1, "units": ["api"]})
        written = []
        held = {"positives": [{"unit": "debug", "prompt": "find out why the build crashes"}],
                "off_topic": [{"prompt": "write a haiku"}],
                "confusions": [{"prompt": "find out why it crashes", "correct": "debug",
                                "rival": "bug"}]}
        with mock.patch.object(SE, "load_floor", lambda root=None: old), \
                mock.patch.object(SE, "write_json", lambda path, data: written.append(data)):
            SE.record(SNAP, heldout=held)
        self.assertEqual({"chars": 1, "units": ["api"]}, written[0]["listing"])


if __name__ == "__main__":
    unittest.main()
