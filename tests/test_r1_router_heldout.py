"""T11h (0.0.31 R1, RT-8): the router graded on data its author never saw.

The verifier model wrote `evals/skill_triggers/heldout/route-heldout.json.gz` before the build; this
test opens that ONE fixed path (never a tree walk) and grades it with the recorded FLOOR and MARGIN.
Its floors were recorded once by `scripts/skill_evals.py route --record` (measured − 3 points;
false-hint ceiling measured + 2) and only ratchet. Only aggregates are printed — never a prompt.
"""
import gzip
import json
import os
import sys
import unittest

import _support
from mokata import catalog

sys.path.insert(0, os.path.join(_support.REPO, "scripts"))
import skill_evals as SE  # noqa: E402

HELDOUT = os.path.join(_support.REPO, SE.HELDOUT_FILE)
SNAP = _support.corpus_snapshot(_support.SHIPS)


def load_heldout():
    with gzip.open(HELDOUT, "rt", encoding="utf-8") as fh:
        return json.load(fh)


def heldout_findings(measured, rec):
    """Every way `measured` breaks the recorded held-out floors (empty = holds)."""
    out = [f"{k} {measured[k]} < floor {rec['floors'][k]}"
           for k in ("top1", "top3", "confusion") if measured[k] < rec["floors"][k]]
    if measured["false_hint"] > rec["false_hint_ceiling"]:
        out.append(f"false_hint {measured['false_hint']} > ceiling {rec['false_hint_ceiling']}")
    return out


_MEASURED = []


def measured():
    if not _MEASURED:
        cat = catalog.load()
        h = load_heldout()
        rec = SE.load_floor(SNAP)
        _MEASURED.append(SE.grade(cat, positives=h["positives"], off_topic=h["off_topic"],
                                  confusions=h["confusions"], floor=rec["floor"],
                                  margin=rec["margin"]))
    return _MEASURED[0]


class T11h_HeldOut(unittest.TestCase):
    def test_the_held_out_set_is_whole(self):
        h = load_heldout()
        units = {catalog.resolve(p["unit"]) for p in h["positives"]}
        self.assertNotIn(None, units, "a held-out unit no longer resolves")
        self.assertEqual(set(catalog.routable()), units, "every routable unit is graded")
        self.assertGreaterEqual(len(h["off_topic"]), 100)
        self.assertGreaterEqual(len(h["confusions"]), 40)

    def test_measured_rates_hold_the_recorded_floors(self):
        m = measured()
        print(f"\nheld-out (n={m['n']}): top1={m['top1']} top3={m['top3']} "
              f"confusion={m['confusion']} false_hint={m['false_hint']} "
              f"precision={m['precision']} fire={m['fire']}", file=sys.stderr)
        self.assertEqual([], heldout_findings(m, SE.load_floor(SNAP)["heldout"]))

    def test_a_floor_edited_above_the_measured_rate_reds(self):
        m = measured()
        rec = json.loads(json.dumps(SE.load_floor(SNAP)["heldout"]))
        rec["floors"]["top1"] = round(m["top1"] + 0.01, 4)
        self.assertEqual(1, len(heldout_findings(m, rec)))
        rec = json.loads(json.dumps(SE.load_floor(SNAP)["heldout"]))
        rec["false_hint_ceiling"] = round(max(0.0, m["false_hint"] - 0.01), 4)
        self.assertTrue(heldout_findings(m, rec) or m["false_hint"] == 0.0)

    def test_floors_sit_under_the_recorded_measurement(self):
        rec = SE.load_floor(SNAP)["heldout"]
        for k in ("top1", "top3", "confusion"):
            self.assertLessEqual(rec["floors"][k], rec["measured"][k])
        self.assertGreaterEqual(rec["false_hint_ceiling"], rec["measured"]["false_hint"])


_CTX = []


def in_context():
    """The held-out set graded under every stage the live hook can stamp (R2, H3R1-CUT-LOWS)."""
    if not _CTX:
        cat = catalog.load()
        rec = SE.load_floor(SNAP)
        _CTX.append(SE.grade_in_context(cat, load_heldout(), floor=rec["floor"], margin=rec["margin"]))
    return _CTX[0]


class R2_HeldOutWithTheHookContext(unittest.TestCase):
    """The live hook adds the stage boost, so the 90% bar is graded WITH it, at the worst stage."""

    def test_every_stage_the_hook_can_stamp_is_graded(self):
        cat = catalog.load()
        stages = SE.stages_of(cat)
        self.assertEqual("", stages[0])
        self.assertGreaterEqual(len(stages), 6)
        self.assertEqual(sorted(s or "(none)" for s in stages), sorted(in_context()["stages"]))

    def test_precision_with_context_clears_the_bar_at_the_worst_stage(self):
        c = in_context()
        print(f"\nheld-out with context: worst={c['worst_stage']} precision={c['worst_precision']} "
              f"interval={c['interval']} fired={c['n_fired']} n={c['n']} sha={c['set_sha256'][:12]}",
              file=sys.stderr)
        self.assertGreaterEqual(c["worst_precision"], SE.HINT_PRECISION_MIN, c["stages"])
        self.assertLessEqual(c["worst_false_hint"], SE.HINT_FALSE_MAX)

    def test_the_recorded_context_measurement_is_the_measured_one(self):
        rec = SE.load_floor(SNAP)
        self.assertEqual(in_context(), rec["heldout_context"])
        self.assertEqual(rec["hint"]["clears"], SE.hint_clears(measured(), in_context()))

    def test_the_stage_alone_never_carries_a_unit_over_the_floor(self):
        """The mechanism, over held-out AND development prompts, every stage: a MATCH's top unit and
        every candidate it lists have a words-only score at FLOOR, whatever the stage added."""
        from mokata.skill_router import MATCH, RouteContext, route
        cat = catalog.load()
        rec = SE.load_floor(SNAP)
        model = catalog.router_model(cat)
        h = load_heldout()
        dev = SE.dev_sets(SNAP, cat)
        prompts = [c["prompt"] for c in h["positives"] + h["off_topic"] + dev["positives"] + dev["off_topic"]]
        fired = []
        for st in SE.stages_of(cat):
            for pr in prompts:
                a = route(pr, RouteContext(stage=st), cat, floor=rec["floor"], margin=rec["margin"])
                if a.status != MATCH:
                    continue
                for cand in a.candidates:
                    if model.score(pr, cand["name"]) < rec["floor"]:
                        fired.append((st, cand["name"]))
        self.assertEqual([], fired)

    def test_a_widened_stage_boost_that_clears_the_floor_reds(self):
        """Plant the defect in the mechanism: let the stage count toward FLOOR again."""
        from unittest import mock
        from mokata import skill_router as SR
        cat = catalog.load()
        rec = SE.load_floor(SNAP)
        with mock.patch.object(SR, "_phase_part", lambda unit, ctx: 0.0):
            g = SE.grade_in_context(cat, load_heldout(), floor=rec["floor"], margin=rec["margin"])
        self.assertLess(g["worst_precision"], SE.HINT_PRECISION_MIN)

    def test_the_interval_is_a_wilson_interval(self):
        lo, hi = SE.wilson(115, 127)
        self.assertLess(lo, 115 / 127)
        self.assertGreater(hi, 115 / 127)
        self.assertEqual([0.0, 0.0], SE.wilson(0, 0))


if __name__ == "__main__":
    unittest.main()
