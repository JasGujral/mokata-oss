"""0.0.31 X1 (SX-7, R-SX7, M2/M3): a long-lived repo's briefing names the run that matters.

Business rules:
  * A run is retired only by a recorded finish, and a finish is durable: one state file per run
    (`run_finished__<run>`), read beside the progress log, so a finish the log's bounded backward scan
    no longer reaches stays retired, two windows finishing two runs never share a write, and a later
    `stage_enter` re-activates the run (B2).
  * The code that makes runs of its own finishes them: the playbook self-test records its run
    `discarded` whatever happens (B1). The set of such creators is derived, and is {playbook}.
  * Idle runs are retired only by a person: `mokata progress finish --idle-days N` proposes ONE
    retirement listing every run that is not self-test debris by id, a person approves it, the
    redeem re-derives the set and refuses a changed one; nothing is moved or deleted (B3). After it,
    a repo of self-test debris and one real run resolves to the real run (B4).
  * The ambiguous display names the narrowest set the ladder reached (display only).
  * The structure line ranks only modules outside the test roots and says both counts (B5).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

import ast
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

import _support
from _fixture_root import fixture_root
from mokata.quiet_spawn import hidden

SRC = os.path.join(_support.REPO, "src")


def _init(d, profile="minimal"):
    from mokata.config import Surface
    from mokata.init import init_repo
    init_repo(root=d, profile=profile, assume_yes=True, out=lambda *_: None)
    return Surface.load(d)


def _store(root):
    from mokata.state import StateStore
    from mokata.tdd_state import state_dir
    os.makedirs(state_dir(root), exist_ok=True)
    return StateStore(state_dir(root))


def _shipped(root, run_id=None):
    from mokata.progress import _shipped_run_ids
    return _shipped_run_ids(_store(root), run_id)


class _Repo(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="mokata-x1-b-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.surface = _init(self.d)


class B1_TheCreatorFinishesItsRuns(_Repo):
    def test_b1_the_playbook_finishes_its_own_run(self):
        from mokata.execmode import SEQUENTIAL, ExecutionChoice
        from mokata.playbook import run_playbook
        from mokata.session import current_run_id
        run_playbook(self.surface, ExecutionChoice(SEQUENTIAL))
        rid = current_run_id()
        data = _store(self.d).read("run_finished__" + rid)
        self.assertIsInstance(data, dict)
        self.assertEqual(data["landing"], "discarded")
        self.assertIn(rid, _shipped(self.d))

    def test_b1_the_playbook_finishes_its_run_when_it_fails(self):
        from mokata import playbook
        from mokata.session import current_run_id
        with mock.patch.object(playbook, "BrainstormSession", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                playbook.run_playbook(self.surface)
        self.assertIn(current_run_id(), _shipped(self.d))

    def test_b1_the_self_made_set_is_the_playbook(self):
        """Production callers of the two run-making writes outside the doors (MCP, CLI, the engine
        that defines them, the `session_save` tool) — derived from the source."""
        doors = ("mokata/mcp/", "mokata/cli_commands/", "mokata/engine/")
        found = set()
        for rel, ab in _support.iter_files(os.path.join(SRC, "mokata"), _support.SHIPS):
            rel = rel.replace(os.sep, "/")
            if not rel.endswith(".py") or rel.startswith(tuple(d[len("mokata/"):] for d in doors)):
                continue
            if rel == "session_save.py":
                continue
            with open(ab, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    f = node.func
                    name = f.id if isinstance(f, ast.Name) else getattr(f, "attr", "")
                    if name in ("persist_approach", "spec_commit"):
                        found.add(rel)
        self.assertEqual(found, {"playbook.py"})


class B2_TheFinishIsDurable(_Repo):
    def _finish(self, run):
        from mokata.progress_events import record_run_finished
        record_run_finished(self.surface, landing="merged", run_id=run)

    def _log(self):
        from mokata.progress_events import ProgressLog
        return ProgressLog.from_surface(self.surface)

    def test_b2_a_finish_behind_the_scan_cap_stays_retired(self):
        from mokata.progress_events import SCAN_BYTE_CAP, STAGE_ENTER
        self._finish("RUNA")
        log = self._log()
        line = json.dumps({"type": STAGE_ENTER, "stage": "develop", "run_id": "OTHER",
                           "ts": "2026-01-01T00:00:00Z", "pad": "x" * 4000}) + "\n"
        with open(log.path, "a", encoding="utf-8") as fh:
            fh.write(line * (SCAN_BYTE_CAP // len(line) + 50))
        self.assertIn("RUNA", _shipped(self.d))
        self.assertIn("RUNA", _shipped(self.d, "RUNA"))

    def test_b2_a_later_stage_enter_reactivates_the_run(self):
        from mokata.progress_events import STAGE_ENTER
        self._finish("RUNA")
        time.sleep(1.1)
        self._log().append_event(STAGE_ENTER, "develop", run_id="RUNA")
        self.assertNotIn("RUNA", _shipped(self.d))

    def test_b2_two_processes_finishing_two_runs_both_retire(self):
        code = ("import sys; sys.path.insert(0, %r)\n"
                "from mokata.config import Surface\n"
                "from mokata.progress_events import record_run_finished\n"
                "record_run_finished(Surface.load(sys.argv[1]), landing='kept', run_id=sys.argv[2])\n"
                % SRC)
        env = dict(os.environ)
        env.pop("GIT_CONFIG_PARAMETERS", None)
        procs = [subprocess.Popen([sys.executable, "-c", code, self.d, r], env=env,
                                  stdin=subprocess.DEVNULL, **hidden()) for r in ("P1", "P2")]
        for p in procs:
            self.assertEqual(p.wait(timeout=120), 0)
        st = _store(self.d)
        for r in ("P1", "P2"):
            self.assertIsInstance(st.read("run_finished__" + r), dict, r)
        self.assertTrue({"P1", "P2"} <= _shipped(self.d))

    def test_b2_an_unreadable_finish_is_unfinished(self):
        st = _store(self.d)
        with open(st.path("run_finished__BAD"), "w", encoding="utf-8") as fh:
            fh.write("{not json")
        from mokata.progress_finish import read_finish_index
        found, bad = read_finish_index(st.root)
        self.assertEqual((found, bad), ({}, ["BAD"]))
        self.assertNotIn("BAD", _shipped(self.d))


def _run(st, rid, *, approver="human", spec=False, red=None, green=None, title="real work"):
    st.write("approved_approach__" + rid, {"approver": approver, "topic": title})
    if spec:
        st.write("emitted_spec__" + rid, {"title": title})
    if red is not None or green is not None:
        st.write("tdd_phase__" + rid, {"run_id": rid, "red": red or [], "green": green or []})


def _age(st, rid, days=3):
    old = time.time() - days * 86400
    for n in os.listdir(fixture_root(st.root)):
        if n.endswith("__%s.json" % rid):
            os.utime(os.path.join(st.root, n), (old, old))


class B3_IdleRetireIsAPersons(_Repo):
    def setUp(self):
        super().setUp()
        st = _store(self.d)
        for r in ("I1", "I2", "I3"):
            _run(st, r, spec=True, title="idle " + r)
        _run(st, "DEB", approver="playbook", red=["test_lowercase_hyphenate"])
        _run(st, "LIVE", spec=True)
        _run(st, "BOUND", spec=True)
        _run(st, "CLAIMED", spec=True)
        st.write("session_run_binding__S1", {"run_id": "BOUND"})
        for r in ("I1", "I2", "I3", "DEB", "LIVE", "BOUND", "CLAIMED"):
            _age(st, r)
        self.st = st
        live = mock.patch("mokata.run_resolver.live_runs",
                          side_effect=lambda root, cands: [c for c in cands if c == "LIVE"])
        claims = mock.patch("mokata.run_intent.run_claimants",
                            side_effect=lambda root, r: frozenset({"s"}) if r == "CLAIMED"
                            else frozenset())
        live.start()
        claims.start()
        self.addCleanup(live.stop)
        self.addCleanup(claims.stop)

    def cli(self, *extra):
        from mokata.cli import main
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["progress", "finish", "--idle-days", "0", "--path", self.d, *extra])
        return rc, buf.getvalue()

    def test_b3_the_selector(self):
        from mokata.progress import idle_runs
        runs = {r.run_id: r for r in idle_runs(self.d, 0)}
        self.assertEqual(sorted(runs), ["DEB", "I1", "I2", "I3"])
        self.assertTrue(runs["DEB"].debris)
        self.assertFalse(runs["I1"].debris)

    def test_b3_propose_approve_redeem(self):
        rc, out = self.cli()
        self.assertEqual(rc, 0, out)
        for r in ("I1", "I2", "I3"):
            self.assertIn(r, out)
        self.assertNotIn("DEB ", out)
        self.assertIn("self-test debris", out)
        self.assertIn("Nothing was written", out)
        names = sorted(os.listdir(fixture_root(self.st.root)))
        self.assertFalse([n for n in names if n.startswith("run_finished__")])
        pid = out.split("--proposal ")[-1].split()[0].rstrip(".")
        from mokata import approval
        from mokata.govern.ledger import AuditLedger
        ledger = AuditLedger.from_mokata_dir(os.path.join(self.d, ".mokata"))
        approval.approve(self.d, pid, actor="test-human", ledger=ledger)
        rc, out = self.cli("--proposal", pid)
        self.assertEqual(rc, 0, out)
        done = sorted(n for n in os.listdir(fixture_root(self.st.root)) if n.startswith("run_finished__"))
        self.assertEqual(done, ["run_finished__%s.json" % r for r in ("DEB", "I1", "I2", "I3")])
        for n in names:
            self.assertTrue(os.path.exists(os.path.join(self.st.root, n)), n)   # nothing moved
        kinds = [e.get("kind") for e in AuditLedger.from_mokata_dir(
            os.path.join(self.d, ".mokata")).entries()]
        self.assertEqual(kinds.count("runs_retired"), 1)

    def test_b3_a_changed_set_is_refused_at_redeem(self):
        rc, out = self.cli()
        pid = out.split("--proposal ")[-1].split()[0].rstrip(".")
        from mokata import approval
        approval.approve(self.d, pid, actor="test-human")
        _run(self.st, "I4", spec=True)
        _age(self.st, "I4")
        rc, out = self.cli("--proposal", pid)
        self.assertEqual(rc, 1, out)
        self.assertIn("NOT done", out)
        self.assertFalse([n for n in os.listdir(fixture_root(self.st.root)) if n.startswith("run_finished__")])


class B4_DebrisThenTheRealRun(_Repo):
    def test_b4_after_retire_the_real_run_resolves(self):
        from mokata.progress import idle_runs, retire
        from mokata.run_resolver import BASIS_AMBIGUOUS, resolve_run
        st = _store(self.d)
        debris = ["D%04d" % i for i in range(2775)]
        for r in debris:
            _run(st, r, approver="playbook", red=["test_lowercase_hyphenate",
                                                   "test_strips_punctuation"])
            _age(st, r)
        _run(st, "REAL", spec=True)
        with mock.patch.dict(os.environ, {"MOKATA_SESSION_ID": ""}):
            before = resolve_run(self.d)
        self.assertEqual(before.basis, BASIS_AMBIGUOUS)
        runs = idle_runs(self.d, 1)
        self.assertEqual(len(runs), 2775)
        self.assertTrue(all(r.debris for r in runs))
        retire(self.d, [r.run_id for r in runs])
        with mock.patch.dict(os.environ, {"MOKATA_SESSION_ID": ""}):
            after = resolve_run(self.d)
        self.assertEqual(after.run_id, "REAL", after)


class B5_TheStructureLine(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="mokata-x1-b5-")
        self.addCleanup(shutil.rmtree, self.d, True)
        os.makedirs(os.path.join(self.d, "src", "pkg"))
        os.makedirs(os.path.join(self.d, "tests"))
        for i in range(3):
            with open(os.path.join(self.d, "tests", "test_big%d.py" % i), "w", encoding="utf-8") as fh:
                fh.write("".join("def t%d():\n    pass\n" % k for k in range(40)))
        with open(os.path.join(self.d, "src", "pkg", "test_runs.py"), "w", encoding="utf-8") as fh:
            fh.write("def a():\n    pass\n\ndef b():\n    pass\n")
        with open(os.path.join(self.d, "src", "pkg", "core.py"), "w", encoding="utf-8") as fh:
            fh.write("def a():\n    pass\n")
        self.surface = _init(self.d, "standard")

    def test_b5_tests_are_not_ranked_and_both_counts_are_said(self):
        from mokata.knowledge.layer import graph_structure_line
        line = graph_structure_line(self.surface)
        self.assertIsNotNone(line)
        self.assertNotIn("test_big", line)
        self.assertIn("test_runs", line)
        self.assertIn("5 Python module(s)", line)
        self.assertIn("2 outside the test roots", line)


class TheAmbiguousDisplay(_Repo):
    def test_it_names_the_narrowest_set(self):
        from mokata.run_resolver import BASIS_AMBIGUOUS, resolve_run
        st = _store(self.d)
        for r in ("A", "B", "C"):
            _run(st, r, spec=True)
        with mock.patch("mokata.run_resolver.live_runs", return_value=["A", "B"]), \
                mock.patch.dict(os.environ, {"MOKATA_SESSION_ID": ""}):
            res = resolve_run(self.d)
        self.assertEqual(res.basis, BASIS_AMBIGUOUS)
        self.assertEqual(tuple(res.candidates), ("A", "B"))


if __name__ == "__main__":
    unittest.main()
