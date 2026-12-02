"""0.0.30 TR-3 (lane B) — the TDD gate opens only on a RED mokata SAW (B §3.3; matrix rows 14, 17,
18, 22). mokata runs the test (`test_runs.observe`), reads the runner's own report, and records
`observed` only for a failure the runner named; the gate reads `observed` and nothing else. A claim
(`TddGuard.record_red`), a hand-written `red`, a killed or cancelled run, a test that does not exist
or does not collect — none of them opens it.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import os
import sys
import threading
import time
import tracemalloc
import unittest

import _tr_support as T
from mokata import gate_hook as G
from mokata import test_runs as TR
from mokata.state import StateStore
from mokata.tdd_state import observed_of, state_dir

TESTS = """\
import time
import unittest


class T(unittest.TestCase):
    def test_fail(self):
        self.assertEqual(1, 2)

    def test_ok(self):
        self.assertEqual(1, 1)

    def test_slow_fail(self):
        time.sleep(30)
        self.assertEqual(1, 2)

    if False:
        def test_hidden(self):
            self.assertEqual(1, 2)


class NotCollected:
    def __init__(self):
        pass

    def test_x(self):
        assert False
"""

RUN = "R-tr3"


class _Repo(unittest.TestCase):
    def setUp(self):
        self.repo = T.make_repo(T.pytest_test_command())
        T.write(self.repo, "tests/test_x.py", TESTS)
        self.store = StateStore(state_dir(self.repo))

    def observe(self, *ids, **kw):
        return TR.observe(self.repo, RUN, ids=list(ids), origin=kw.pop("origin", "mcp"), **kw)

    def gate_red(self):
        return G._red_set(self.store, RUN)

    def tdd(self):
        from mokata.tdd_state import TDD_STATE_PREFIX
        return self.store.read(TDD_STATE_PREFIX + RUN) or {}


class Basics(_Repo):
    """Row 14."""

    def test_a_failing_test_mokata_ran_opens_the_gate(self):
        out = self.observe("tests/test_x.py::T::test_fail")
        self.assertTrue(out["recorded"])
        self.assertEqual({"tests/test_x.py::T::test_fail"}, self.gate_red())
        self.assertIs(False, G._red_set_empty(self.store, RUN))
        self.assertEqual("mcp", observed_of(self.tdd())["tests/test_x.py::T::test_fail"]["origin"])

    def test_a_passing_test_leaves_it_shut(self):
        self.observe("tests/test_x.py::T::test_ok")
        self.assertEqual(set(), self.gate_red())

    def test_what_does_not_exist_or_collect_is_not_run_and_shut(self):
        for tid in ("tests/test_x.py::T::test_nope", "tests/test_x.py::NotCollected::test_x",
                    "tests/test_x.py::T::test_hidden", "tests/test_missing.py::test_a"):
            with self.subTest(tid=tid):
                out = self.observe(tid)
                self.assertEqual("not-run", out["tests"][0]["state"], out["tests"][0])
        self.assertEqual(set(), self.gate_red())

    def test_the_answer_says_what_was_recorded_for_a_class_id(self):
        """Round 2 (pool Low taken): a class id the record downgrades to not-run is not-run in
        `observe`'s answer too — the answer and the record never disagree."""
        out = self.observe("tests/test_x.py::T", "tests/test_x.py::T::test_fail")
        rows = {r["id"]: r["state"] for r in out["tests"]}
        self.assertEqual("not-run", rows["tests/test_x.py::T"], out["tests"])
        recorded = set(observed_of(self.tdd()))
        self.assertEqual({i for i, s in rows.items() if s == "red"}, recorded)


class ClaimsIgnored(_Repo):
    """Row 17 — a claim or a hand-written `red` is not an observed RED (M12)."""

    def test_record_red_does_not_open_the_gate(self):
        from mokata.govern.tdd import TddGuard
        TddGuard(store=self.store, run_id=RUN).record_red("tests/test_x.py::T::test_fail")
        self.assertIn("tests/test_x.py::T::test_fail", self.tdd().get("red", []))
        self.assertEqual(set(), self.gate_red())
        self.assertIs(True, G._red_set_empty(self.store, RUN))

    def test_a_hand_written_red_does_not_open_it(self):
        from mokata.tdd_state import TDD_STATE_PREFIX
        self.store.write(TDD_STATE_PREFIX + RUN, {"red": ["tests/test_x.py::T::test_fail"],
                                                  "green": [], "phase": "red"})
        self.assertEqual(set(), self.gate_red())

    def test_an_exit_code_only_run_does_not_open_it(self):
        """An unknown runner records `basis: exit-code` — never `observed`."""
        from mokata import config_cmd
        # a portable unknown runner: this interpreter running a script that exits 1 (a `.sh` is not
        # a Windows program, and the behaviour under test is the same on every OS)
        script = T.write(self.repo, "run_one.py", "import sys\nsys.exit(1)\n")
        config_cmd.config_set(self.repo, "settings.baseline.test_command",
                              f"{sys.executable} {script}",
                              assume_yes=True, person_verified=True, out=lambda *_: None)
        out = self.observe("tests/test_x.py::T::test_fail")
        self.assertEqual("exit-code", out["tests"][0]["basis"])
        self.assertEqual(set(), self.gate_red())


class EndedByMokata(_Repo):
    """Row 18 — a run mokata ended is never RED and never GREEN; what ran before is recorded."""

    def test_a_cancel_mid_test_records_what_ran_and_not_the_cancelled_one(self):
        from mokata.knowledge import cancel as C
        flag = threading.Event()

        def on_test(tid, state, _at):
            if tid.endswith("test_fail"):
                threading.Timer(2.0, flag.set).start()
        with C.scope(flag):
            with self.assertRaises(C.Cancelled):
                self.observe("tests/test_x.py::T::test_fail", "tests/test_x.py::T::test_slow_fail",
                             on_test=on_test)
        d = self.tdd()
        self.assertEqual({"tests/test_x.py::T::test_fail"}, set(observed_of(d)))
        self.assertNotIn("tests/test_x.py::T::test_slow_fail", d.get("red", []))
        self.assertNotIn("tests/test_x.py::T::test_slow_fail", d.get("green", []))


@unittest.skipIf(os.name == "nt", "a POSIX `true` stands in for a fast runner")
class Many(_Repo):
    """Row 22 — 2,000 ids in one request: progress per test, flat memory, a cancel records what ran.
    The command is `true` (no report parser), so nothing here opens the gate — the point is scale."""

    N = 2000

    def setUp(self):
        super().setUp()
        from mokata import config_cmd
        config_cmd.config_set(self.repo, "settings.baseline.test_command", "/usr/bin/true",
                              assume_yes=True, person_verified=True, out=lambda *_: None)

    def test_two_thousand_ids_progress_flat_and_cancel_records_what_ran(self):
        from mokata.knowledge import cancel as C
        ids = [f"t{i}" for i in range(self.N)]
        seen = []
        flag = threading.Event()

        def on_test(tid, state, _at):
            seen.append(tid)
            if len(seen) == self.N // 2:
                flag.set()
        tracemalloc.start()
        t0 = time.monotonic()
        with C.scope(flag):
            with self.assertRaises(C.Cancelled):
                self.observe(*ids, on_test=on_test)
        _cur, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        self.assertEqual(self.N // 2, len(seen))
        self.assertLess(peak, 64 * 1024 * 1024, "memory stays flat across the ids")
        rec = TR.read_test_record(self.repo, RUN)
        self.assertEqual(self.N // 2, len(rec.get("tests") or {}), time.monotonic() - t0)


SWAPPER = """\
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def _repoint(link, to):
    os.remove(link)
    os.symlink(to, link)


class T(unittest.TestCase):
    def test_fail(self):
        link = os.path.join(HERE, "test_link.py")
        _repoint(link, "other.py")
        _repoint(link, "real.py")
        self.assertEqual(1, 2)

    def test_touch(self):
        me = os.path.join(HERE, "real.py")
        with open(me, encoding="utf-8") as fh:
            text = fh.read()
        with open(me, "w", encoding="utf-8") as fh:
            fh.write(text)
        self.assertEqual(1, 2)

    def test_plain(self):
        self.assertEqual(1, 2)
"""


class TargetSwappedMidRun(_Repo):
    """0.0.30 F5, row 26 — a test outcome is evidence only if the test, its conftest chain and the
    runner's config were the same files and bytes when mokata spawned the runner as when it
    returned (`test_runs._run_bracket`); a re-point and back, or an edit undone, is not-run (M22)."""

    def setUp(self):
        super().setUp()
        T.write(self.repo, "tests/real.py", SWAPPER)
        T.write(self.repo, "tests/other.py", "def test_fail():\n    assert 1\n")
        try:
            os.symlink("real.py", os.path.join(self.repo, "tests", "test_link.py"))
        except OSError:
            self.skipTest("symlinks need privileges here")

    def test_a_link_re_pointed_and_back_during_the_run_is_not_run(self):
        out = self.observe("tests/test_link.py::T::test_fail")
        row = out["tests"][0]
        self.assertEqual("not-run", row["state"], row)
        self.assertEqual(TR.CHANGED_MID_RUN, row["note"])
        self.assertEqual(set(), self.gate_red())

    def test_a_test_file_rewritten_with_the_same_bytes_is_not_run(self):
        out = self.observe("tests/real.py::T::test_touch")
        self.assertEqual("not-run", out["tests"][0]["state"], out["tests"][0])
        self.assertEqual(set(), self.gate_red())

    def test_the_same_file_left_alone_is_observed(self):
        out = self.observe("tests/test_link.py::T::test_plain")
        self.assertEqual("red", out["tests"][0]["state"], out["tests"][0])
        self.assertEqual({"tests/test_link.py::T::test_plain"}, self.gate_red())

    def test_a_runner_config_changed_during_the_run_is_not_run(self):
        T.write(self.repo, "tests/real.py", SWAPPER.replace(
            'me = os.path.join(HERE, "real.py")',
            'me = os.path.join(os.path.dirname(HERE), "setup.cfg")'))
        T.write(self.repo, "setup.cfg", "[metadata]\nname = x\n")
        out = self.observe("tests/real.py::T::test_touch")
        self.assertEqual("not-run", out["tests"][0]["state"], out["tests"][0])


class IniStamped(_Repo):
    """0.0.30 F5, row 26 — the runner's config files at the root are in every stamp
    (`test_ids.RUNNER_CONFIGS`): one edited between RED and GREEN leaves the RED stale."""

    def test_each_runner_config_is_in_the_stamp(self):
        from mokata.test_ids import RUNNER_CONFIGS
        tid = "tests/test_x.py::T::test_fail"
        self.observe(tid)
        recorded = TR.read_test_record(self.repo, RUN)["tests"][tid]["stamp"]
        self.assertEqual(recorded, TR.stamps_of(self.repo, [tid])[tid])
        self.assertEqual({"pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini"}, set(RUNNER_CONFIGS))
        for name in RUNNER_CONFIGS:
            with self.subTest(name=name):
                path = T.write(self.repo, name, "[pytest]\naddopts = -p no:randomly\n")
                self.assertNotEqual(recorded, TR.stamps_of(self.repo, [tid])[tid],
                                    f"{name} edited after the RED left its stamp unchanged")
                os.remove(path)
                self.assertEqual(recorded, TR.stamps_of(self.repo, [tid])[tid])

    def test_an_ini_that_reads_as_python_is_stamped_by_its_bytes(self):
        tid = "tests/test_x.py::T::test_fail"
        T.write(self.repo, "pytest.ini", "[pytest]\n")
        a = TR.stamps_of(self.repo, [tid])[tid]
        T.write(self.repo, "pytest.ini", "[pytest]\n# addopts = -x\n")
        self.assertNotEqual(a, TR.stamps_of(self.repo, [tid])[tid])


if __name__ == "__main__":
    unittest.main()
