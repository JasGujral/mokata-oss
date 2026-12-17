"""T8–T11 (0.0.31 R1): one router over the catalog, pure over (prompt, context, catalog).

T8   deterministic: the same (prompt, ctx) twice, and with the index in another order; and
     `context_for` twice on one temp repo answers the same;
T9   RT-9: an off-topic turn and a floor-clearing TIE answer `no-confident-match` with the two
     nearest units — a tie is never a match, whatever MARGIN the floor file carries;
T10  RT-11: context leads — a changed migration file puts the migration unit first; a failing test
     plus a traceback make `debug` the match;
T11  RT-8 (development): both corpus kinds pass the gate's rules and the recorded dev floors.
"""
import copy
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _support
from mokata import catalog
from mokata import skill_router as R

sys.path.insert(0, os.path.join(_support.REPO, "scripts"))
import skill_evals as SE  # noqa: E402

C = R.RouteContext
#: The scripts/ helpers read "the repo": they get the door's shipped copy, never the raw tree (M0).
SNAP = _support.corpus_snapshot(_support.SHIPS)


def _tied(cat):
    """A catalog copy whose `debug` scores exactly as `bug` does on every prompt."""
    c2 = copy.deepcopy(cat)
    c2["index"]["debug"] = copy.deepcopy(c2["index"]["bug"])
    return c2


def _reordered(cat):
    c2 = copy.deepcopy(cat)
    c2["index"] = dict(reversed(list(c2["index"].items())))
    c2["units"] = dict(reversed(list(c2["units"].items())))
    return c2


class T8_Deterministic(unittest.TestCase):
    PROMPTS = ("the login test fails with a traceback, find out why",
               "reproduce this bug with a failing test and fix the bug",
               "which mokata command should I use next",
               "add a dark mode toggle")

    def test_same_input_same_answer(self):
        cat = catalog.load()
        for p in self.PROMPTS:
            self.assertEqual(R.route(p, C(), cat).to_dict(), R.route(p, C(), cat).to_dict())

    def test_index_order_does_not_move_the_answer(self):
        for cat in (catalog.load(), _tied(catalog.load())):
            for p in self.PROMPTS:
                with self.subTest(prompt=p):
                    a = R.route(p, C(), cat)
                    b = R.route(p, C(), _reordered(cat))
                    self.assertEqual(a.to_dict(), b.to_dict())
                    self.assertEqual(a.scores, b.scores)

    def test_context_for_is_stable(self):
        d = tempfile.mkdtemp(prefix="r1-ctx-")
        self.addCleanup(shutil.rmtree, d, True)
        subprocess.run(["git", "-C", d, "init", "-q"], check=True, capture_output=True,
                       stdin=subprocess.DEVNULL)
        os.makedirs(os.path.join(d, "migrations"))
        with open(os.path.join(d, "migrations", "0001.sql"), "w", encoding="utf-8") as fh:
            fh.write("create table t (id int);\n")
        a = R.context_for(d, state=("failing-test",))
        self.assertEqual(a, R.context_for(d, state=("failing-test",)))
        self.assertIn("migrations/0001.sql", a.changed_files)


class T9_NoConfidentMatch(unittest.TestCase):
    def test_an_off_topic_turn(self):
        a = R.route("add a dark mode toggle to the settings page", C())
        self.assertEqual(R.NO_MATCH, a.status)
        self.assertEqual(2, len(a.nearest))
        self.assertEqual([], a.candidates)
        self.assertIn(" | ", a.separator)

    def test_a_floor_clearing_tie_is_never_a_match(self):
        cat = _tied(catalog.load())
        p = "reproduce this bug with a failing test and fix the bug"
        floor = cat["router"]["floor"]
        top = R.route(p, C(), cat).scores
        self.assertEqual({"bug", "debug"}, {top[0][0], top[1][0]})
        self.assertEqual(top[0][1], top[1][1])
        self.assertGreaterEqual(top[0][1], floor, "fixture: the tie must clear the floor")
        for margin in (None, 0.0):
            a = R.route(p, C(), cat, margin=margin)
            self.assertEqual(R.NO_MATCH, a.status, margin)
            self.assertEqual(["bug", "debug"], a.nearest)

    def test_the_floor_and_margin_come_from_the_floor_file(self):
        cat = catalog.load()
        rec = SE.load_floor(SNAP)
        self.assertEqual((rec["floor"], rec["margin"]),
                         (cat["router"]["floor"], cat["router"]["margin"]))
        self.assertGreater(rec["margin"], 0.0)


class T10_ContextLeads(unittest.TestCase):
    def test_a_changed_migration_puts_the_migration_unit_first(self):
        p = "help me with this change"
        bare = R.route(p, C()).scores[0][0]
        lead = R.route(p, C(changed_files=("migrations/0001.sql",))).scores[0][0]
        self.assertNotEqual("deprecation", bare)
        self.assertEqual("deprecation", lead)

    def test_failing_test_and_traceback_route_to_debug(self):
        p = "the tests are broken"
        self.assertEqual(R.NO_MATCH, R.route(p, C()).status)
        a = R.route(p, C(state=("failing-test", "stacktrace")))
        self.assertEqual(R.MATCH, a.status)
        self.assertEqual("debug", a.candidates[0]["name"])
        self.assertIn("state: failing-test, stacktrace", a.candidates[0]["why"])

    def test_answers_name_mokata_invocations_only(self):
        a = R.route("the tests are broken", C(state=("failing-test", "stacktrace")))
        for c in a.candidates:
            self.assertTrue(c["invocation"].startswith(("/mokata:", "mokata ")), c)


class T11_TheDevelopmentCorpus(unittest.TestCase):
    def test_both_kinds_pass_the_gate_and_the_dev_floors(self):
        rep = SE.Report()
        SE.check_cli_kind(SNAP, rep)
        self.assertEqual([], [f"{f.check} {f.unit}: {f.detail}" for f in rep.findings])
        self.assertIn("router_dev", rep.stats, "the dev floors were not graded")
        self.assertEqual(37, rep.stats["cli_units"])

    def test_a_dropped_cli_corpus_file_reds(self):
        real = SE.load_corpus

        def dropped(root, corpus_dir=SE.CORPUS_DIR):
            out = dict(real(root, corpus_dir))
            if corpus_dir == SE.CLI_CORPUS_DIR:
                out.pop("audit")
            return out
        rep = SE.Report()
        with mock.patch.object(SE, "load_corpus", dropped):
            SE.check_cli_kind(SNAP, rep)
        self.assertTrue([f for f in rep.findings if f.unit == "audit"], rep.findings)

    def test_a_trigger_missing_from_the_help_reds(self):
        real = SE.load_corpus

        def planted(root, corpus_dir=SE.CORPUS_DIR):
            out = copy.deepcopy(real(root, corpus_dir))
            if corpus_dir == SE.CLI_CORPUS_DIR:
                out["audit"]["triggers"].append("a phrase the help never says")
            return out
        rep = SE.Report()
        with mock.patch.object(SE, "load_corpus", planted):
            SE.check_cli_kind(SNAP, rep)
        self.assertIn("D5-trigger-removed", [f.check for f in rep.findings])


if __name__ == "__main__":
    unittest.main()
