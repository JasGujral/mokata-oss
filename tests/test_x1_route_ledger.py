"""0.0.31 X1 (RT-10, R-RT10): which unit mokata suggested, which one the session used — names only.

Business rules:
  * One recorder (`route_ledger`) writes `route_decision` events straight to the event store, never
    the audit ledger (M5). A record is a unit's catalog NAME and the surface it came through: never
    the prompt, never an argument (R3).
  * A `Skill` name that is not a mokata unit records nothing and costs no catalog read (L6); an
    unreadable `Skill` input is recorded as unreadable (R2). A typed `/mokata:<unit>` then its `Skill`
    with nothing between counts once (R1).
  * `mokata audit --routes` pairs them: followed, overridden, unanswered, engaged without one, and the
    catalog units that never fired, over a dated window, with a footer of what is not observed (R4).
  * Events off → the whole report is "not observed (events disabled)"; failed event writes in the
    window → "never fired" is "not certain" (R5, R6). Nothing is inferred from silence.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

import io
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

import _support  # noqa: F401
from _x1_support import set_setting
from mokata import route_ledger as RL

PROMPT = "please find the flaky zebra-quartz test cause"


def _repo():
    from mokata.init import init_repo
    d = tempfile.mkdtemp(prefix="mokata-x1-rt-")
    init_repo(root=d, profile="minimal", assume_yes=True, out=lambda *_: None)
    return d


def _events(d):
    from mokata.events.schema import ROUTE_DECISION
    from mokata.events.store import query
    return [e for e in query(d, types=[ROUTE_DECISION], limit=1000)]


class _Repo(unittest.TestCase):
    def setUp(self):
        from mokata.events.store import reset_enabled_cache
        reset_enabled_cache()
        self.d = _repo()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.addCleanup(reset_enabled_cache)
        # The report reads the errors door's count files in the USER cache: an earlier test in the
        # same process (or machine) that swallowed an event-store write would turn "never fired (N)"
        # into "not certain" here. Each test gets its own empty cache (0.0.31 mirror shards, R4).
        cache = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, cache, True)
        env = mock.patch.dict(os.environ, {"XDG_CACHE_HOME": cache})
        env.start()
        self.addCleanup(env.stop)


class R1R2_WhatIsRecorded(_Repo):
    def test_r1_a_typed_slash_then_its_skill_counts_once(self):
        seq = [{"kind": "suggested", "unit": "spec", "session": "s"},
               {"kind": "engaged", "unit": "spec", "via": "typed", "session": "s"},
               {"kind": "engaged", "unit": "spec", "via": "skill", "session": "s"}]
        b = RL.pair(seq)
        self.assertEqual((b["engaged"], b["followed"]), (1, 1))

    def test_r2_another_plugins_skill_records_nothing_and_reads_no_catalog(self):
        with mock.patch("mokata.catalog.resolve", side_effect=AssertionError("catalog read")):
            self.assertFalse(RL.record_skill_call(self.d, {"skill": "superpowers:brainstorming"}))
        self.assertEqual(_events(self.d), [])

    def test_r2_an_unreadable_skill_input_is_recorded_as_unreadable(self):
        self.assertTrue(RL.record_skill_call(self.d, {"weird": 1}))
        (e,) = _events(self.d)
        self.assertEqual((e.data["kind"], e.data["unit"], e.data["readable"]),
                         ("engaged", "", False))

    def test_r2_a_mokata_skill_is_recorded_by_name(self):
        self.assertTrue(RL.record_skill_call(self.d, {"skill": "mokata:spec", "args": PROMPT}))
        (e,) = _events(self.d)
        self.assertEqual((e.data["unit"], e.data["via"]), ("spec", "skill"))


class R3_NamesOnly(_Repo):
    def _assert_no_prompt(self):
        db = os.path.join(self.d, ".mokata", "temp_local", "events")
        for name in os.listdir(db):
            with open(os.path.join(db, name), "rb") as fh:
                self.assertNotIn(b"zebra-quartz", fh.read(), name)

    def test_r3_the_cli_suggestion_records_units_not_words(self):
        from mokata.cli import main
        with redirect_stdout(io.StringIO()):
            main(["suggest", "--path", self.d, "write the failing tests first for the spec",
                  "zebra-quartz"])
        rows = _events(self.d)
        self.assertTrue(rows, "a confident CLI answer records its units")
        for e in rows:
            self.assertEqual(set(e.data), {"kind", "unit", "via", "readable"})
            self.assertEqual((e.data["kind"], e.data["via"]), ("suggested", "cli"))
        self._assert_no_prompt()

    def test_r3_the_mcp_suggestion_records_units_not_words(self):
        from mokata.mcp.tools_read import suggest
        suggest(path=self.d, intent="write the failing tests first for the spec zebra-quartz")
        rows = _events(self.d)
        self.assertTrue(rows)
        self.assertTrue(all(e.data["via"] == "mcp" for e in rows))
        self._assert_no_prompt()

    def test_r3_the_prompt_hook_records_a_typed_slash_by_name(self):
        from mokata.hook_cli import user_prompt_submit_main
        with redirect_stdout(io.StringIO()):
            user_prompt_submit_main(["--prompt", "/mokata:debug " + PROMPT, "--cwd", self.d])
        rows = [e.data for e in _events(self.d)]
        self.assertIn({"kind": "engaged", "unit": "debug", "via": "typed", "readable": True}, rows)
        self._assert_no_prompt()


class R4_TheReport(_Repo):
    def test_r4_a_planted_sequence_gives_exact_buckets(self):
        seq = [{"kind": "suggested", "unit": "spec", "session": "a"},
               {"kind": "engaged", "unit": "spec", "via": "skill", "session": "a"},     # followed
               {"kind": "suggested", "unit": "test", "session": "a"},
               {"kind": "engaged", "unit": "debug", "via": "typed", "session": "a"},    # overridden
               {"kind": "suggested", "unit": "review", "session": "b"},
               {"kind": "suggested", "unit": "ship", "session": "b"},                   # review unanswered
               {"kind": "engaged", "unit": "bug", "via": "skill", "session": "c"},      # no suggestion
               {"kind": "engaged", "readable": False, "via": "skill", "session": "c"}]
        b = RL.pair(seq)
        self.assertEqual((b["followed"], b["overridden"], b["unanswered"], b["engaged"],
                          b["unreadable"]), (1, 1, 2, 3, 1))

    def test_r4_the_report_is_dated_derived_and_footed(self):
        RL.record_suggested(self.d, "spec", "cli")
        RL.record_engaged(self.d, "mokata:spec", "skill")
        text = RL.report(self.d)
        self.assertIn("followed:    1", text)
        self.assertRegex(text, r"routes since \d{4}-\d\d-\d\d")
        from mokata.catalog import load
        units = load()["units"]
        self.assertIn("never fired (%d)" % (len(units) - 1), text)
        self.assertNotIn("spec,", text.split("never fired")[1].split("\n")[0])
        self.assertIn("not observed:", text)

    def test_r4_the_cli_prints_it(self):
        from mokata.cli import main
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(main(["audit", "--routes", "--path", self.d]), 0)
        self.assertIn("routes since", buf.getvalue())


class R5R6_NeverInferredFromSilence(_Repo):
    def test_r5_no_audit_ledger_write(self):
        from mokata.govern.ledger import AuditLedger
        with mock.patch.object(AuditLedger, "record", side_effect=AssertionError("ledger write")):
            RL.record_suggested(self.d, "spec", "cli")
            RL.record_skill_call(self.d, {"skill": "mokata:spec"})
            RL.report(self.d)
        self.assertEqual(len(_events(self.d)), 2)

    def test_r5_events_off_is_not_observed(self):
        from mokata.events.store import reset_enabled_cache
        set_setting(self.d, "events", "enabled", False)
        reset_enabled_cache()
        self.assertFalse(RL.record_suggested(self.d, "spec", "cli"))
        self.assertEqual(RL.report(self.d),
                         "routes: not observed (events disabled — `settings.events.enabled` is off)")

    def test_r6_failed_event_writes_make_never_fired_not_certain(self):
        import time
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        os.makedirs(os.path.join(folder, "mokata", "swallowed"))
        name = "%020d-1-1.log" % time.time_ns()
        with open(os.path.join(folder, "mokata", "swallowed", name), "w", encoding="utf-8") as fh:
            fh.write("mokata.events.store\t600\temit\tOperationalError\t3\n"
                     "mokata.other\t1\tf\tOSError\t9\n")
        with mock.patch("mokata.swallow._base", return_value=folder):
            text = RL.report(self.d)
        self.assertIn("never fired: not certain: 3 event write(s) failed", text)


if __name__ == "__main__":
    unittest.main()
