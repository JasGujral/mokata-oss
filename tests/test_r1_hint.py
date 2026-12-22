"""T15 / T15b (0.0.31 R1, RT-7): the one-line routing hint on the prompt hook.

T15   eligible only at a session's first prompt or when the bound run's stage moved; never on a
      `/` command; at most once per (session, unit); silent on `no-confident-match` and for the
      current stage's own unit; the hook exits 0 and never calls `hints.derive`; the line passes
      the strict SX-4 detector.
T15b  `settings.route.hint` ships ON only while the verifier's held-out set measures false hints
      <= 5 % of off-topic turns AND precision >= 90 % (D29).
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

import _support
from mokata import config_wizard, jargon, route_hint, session_index
from mokata import skill_router as R
from mokata.init import init_repo

sys.path.insert(0, os.path.join(_support.REPO, "scripts"))
import skill_evals as SE  # noqa: E402

SID = "S-hint-1"
HIT = "review this diff before I merge it"            # routes to `review` (match)
HIT2 = "write failing tests for the approved spec"     # routes to `test` (match)
MISS = "add a dark mode toggle to the settings page"   # no-confident-match


def _repo(tc):
    d = os.path.realpath(tempfile.mkdtemp(prefix="r1-hint-"))
    tc.addCleanup(shutil.rmtree, d, True)
    subprocess.run(["git", "-C", d, "init", "-q"], check=True, capture_output=True,
                   stdin=subprocess.DEVNULL)
    init_repo(root=d, profile="standard", assume_yes=True, out=lambda *_: None)
    return d


def _stage(stage):
    return mock.patch.object(R, "hook_context", lambda root, session: R.RouteContext(stage=stage))


def _stamp(d, sid=SID):
    rec = session_index.read_path(session_index.path_of(d, sid)) or {}
    return rec.get(route_hint.STAMP_KEY)


class T15_WhenTheHintSpeaks(unittest.TestCase):
    def setUp(self):
        self.d = _repo(self)

    def test_first_prompt_hints_once(self):
        line, ans = route_hint.hint_for(self.d, HIT, SID)
        self.assertEqual(R.MATCH, ans.status)
        self.assertTrue(line.startswith("mokata: this looks like /mokata:review — "), line)
        self.assertIn("(matched: ", line)
        self.assertEqual({"stage": "", "units": ["review"]}, _stamp(self.d))

    def test_a_second_same_stage_prompt_is_silent(self):
        route_hint.hint_for(self.d, HIT, SID)
        self.assertEqual((None, None), route_hint.hint_for(self.d, HIT2, SID))

    def test_a_stage_change_reopens_but_never_the_same_unit_twice(self):
        route_hint.hint_for(self.d, HIT, SID)
        with _stage("develop"):
            line, _a = route_hint.hint_for(self.d, HIT2, SID)
        self.assertIn("/mokata:test", line)
        with _stage("spec"):
            line, ans = route_hint.hint_for(self.d, HIT, SID)
        self.assertEqual(R.MATCH, ans.status)
        self.assertIsNone(line, "review was already hinted in this session")

    def test_never_for_the_current_stage_unit(self):
        with _stage("review"):
            line, ans = route_hint.hint_for(self.d, HIT, SID)
        self.assertEqual("review", ans.candidates[0]["name"])
        self.assertIsNone(line)

    def test_never_on_a_slash_command(self):
        self.assertEqual((None, None), route_hint.hint_for(self.d, "/mokata:review " + HIT, SID))
        self.assertIsNone(_stamp(self.d))

    def test_silent_on_no_confident_match_and_the_first_prompt_is_spent(self):
        line, ans = route_hint.hint_for(self.d, MISS, SID)
        self.assertIsNone(line)
        self.assertEqual(R.NO_MATCH, ans.status)
        self.assertEqual((None, None), route_hint.hint_for(self.d, HIT, SID))

    def test_no_session_no_hint(self):
        self.assertEqual((None, None), route_hint.hint_for(self.d, HIT, ""))

    def test_the_setting_silences_it(self):
        from mokata.config_cmd import config_set
        config_set(self.d, "settings.route.hint", "off", assume_yes=True, out=lambda *_: None)
        self.assertEqual((None, None), route_hint.hint_for(self.d, HIT, SID))

    def test_the_line_passes_strict_sx4(self):
        line, _a = route_hint.hint_for(self.d, HIT, SID)
        kinds = [k for k, _t, _c in jargon.internal_identifiers(line, strict=True)
                 if k in jargon.SX4_KINDS]
        self.assertEqual([], kinds, line)


class T15_OnTheHook(unittest.TestCase):
    def test_the_hook_carries_the_line_exits_0_and_never_derives(self):
        from mokata import hints, hook_cli
        from mokata import hook_io, hook_prompt
        d = _repo(self)
        said = []
        with mock.patch.object(hook_prompt, "_prompt_envelope", lambda args: (HIT, d, SID)), \
                mock.patch.object(hook_io, "_emit", lambda text, event=None: said.append(text)), \
                mock.patch.object(hints, "derive", side_effect=AssertionError("derive on the prompt path")), \
                mock.patch.object(hints, "derive_batch", side_effect=AssertionError("derive_batch")):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = hook_prompt.user_prompt_submit_main([])
        self.assertEqual(0, rc)
        self.assertTrue([t for t in said if "mokata: this looks like /mokata:review" in t], said)

    def test_a_slow_router_says_nothing(self):
        from mokata import hook_io
        from mokata import hook_prompt
        from mokata import hook_cli
        d = _repo(self)
        said = []

        def slow(*a, **k):
            import time
            time.sleep(route_hint.ROUTE_HINT_BUDGET_SECS * 4)
            return "mokata: this looks like late", None
        with mock.patch.object(hook_prompt, "_prompt_envelope", lambda args: (HIT, d, SID)), \
                mock.patch.object(hook_io, "_emit", lambda text, event=None: said.append(text)), \
                mock.patch.object(route_hint, "hint_for", slow):
            rc = hook_prompt.user_prompt_submit_main([])
        self.assertEqual(0, rc)
        self.assertFalse([t for t in said if "late" in t])


def default_ok(default, measured):
    """D29: the hint may ship on only when the held-out rates clear both bars."""
    if str(default).lower() != "on":
        return True
    return (measured["false_hint"] <= SE.HINT_FALSE_MAX
            and measured["precision"] >= SE.HINT_PRECISION_MIN)


class T15b_TheDefault(unittest.TestCase):
    def test_one_default_in_two_places(self):
        (s,) = [s for s in config_wizard.SETTINGS if s.rel == "route.hint"]
        self.assertEqual(route_hint.DEFAULT, s.default)

    def test_the_default_is_earned_on_held_out_data(self):
        from test_r1_router_heldout import measured
        m = measured()
        self.assertTrue(default_ok(route_hint.DEFAULT, m), m)
        rec = SE.load_floor(_support.corpus_snapshot(_support.SHIPS))
        self.assertEqual(rec["hint"]["clears"], route_hint.DEFAULT == "on")

    def test_on_with_a_failing_measurement_reds(self):
        self.assertFalse(default_ok("on", {"false_hint": 0.06, "precision": 0.95}))
        self.assertFalse(default_ok("on", {"false_hint": 0.01, "precision": 0.89}))
        self.assertTrue(default_ok("off", {"false_hint": 0.5, "precision": 0.1}))


if __name__ == "__main__":
    unittest.main()
