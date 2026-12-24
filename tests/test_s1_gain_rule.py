"""0.0.31 S1-0 — the gain harness (J14): every skills upgrade earns its place or is reverted.

Cell 12: the `minus:<id>` arm installs mokata from a revert tree and is otherwise byte-equal to the
`mokata` arm. Cell 13: the verdict is a pure function — gain, tie, regression, token-only win,
non-inferiority. Cell 16: every gain task is a real discriminator, and a `finding` task is scored
from the recorded review verdict, never from the chat. No model call anywhere.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import _support  # noqa: F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bench.ab import gain as G               # noqa: E402
from bench.ab import harness as H            # noqa: E402
from bench.g2 import conditions as C         # noqa: E402


def _row(task, arm, solved, tokens=None):
    usage = {"context_tokens": tokens, "output_tokens": 0} if tokens is not None else {}
    return {"task": task, "arm": arm, "solved": solved, "usage": usage, "contamination": []}


def _runs(task, arm, solves, tokens=1000, n=3):
    return [_row(task, arm, i < solves, tokens) for i in range(n)]


class S1MinusArmIsTheOnlyDelta(unittest.TestCase):           # cell 12

    def test_minus_differs_from_mokata_only_in_where_mokata_is_installed(self):
        on, off = C.mokata_on(), C.minus("SK-1", tree="/nowhere/minus-SK-1")
        self.assertEqual(on.claude_md, off.claude_md)
        self.assertEqual(on.disallowed_tools, off.disallowed_tools)
        self.assertEqual(on.surface, off.surface)
        self.assertTrue(off.expect_mokata)
        self.assertEqual(2, len(off.setup))           # setup from the tree, then worktrees off
        self.assertIn(os.path.join("/nowhere/minus-SK-1", "src"), off.setup[0])
        self.assertIn("{workdir}", off.setup[0])

    def test_gain_arms_are_mokata_and_its_minus(self):
        tasks, ups = H.load_gain()
        self.assertIn("SX-5", ups)
        for t in tasks:
            self.assertEqual(["mokata", G.minus_arm(t.upgrade)], H.gain_arms(t))

    def test_upgrade_commit_refuses_zero_or_many_trailers_and_reverts_the_one(self):
        repo = tempfile.mkdtemp(prefix="s1-up-")
        self.addCleanup(shutil.rmtree, repo, ignore_errors=True)
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", "-C", repo]

        def commit(path, text, msg):
            with open(os.path.join(repo, path), "w", encoding="utf-8") as fh:
                fh.write(text)
            subprocess.run(git + ["add", "-A"], check=True, capture_output=True)
            subprocess.run(git + ["commit", "-qm", msg], check=True, capture_output=True)

        subprocess.run(["git", "init", "-q", repo], check=True, capture_output=True)
        commit("a.txt", "base\n", "base")
        with self.assertRaises(ValueError):
            C.upgrade_commit("SK-9", repo)
        commit("a.txt", "upgraded\n", "the upgrade\n\nUpgrade: SK-9")
        sha = C.upgrade_commit("SK-9", repo)
        base = tempfile.mkdtemp(prefix="s1-minus-")
        self.addCleanup(shutil.rmtree, base, ignore_errors=True)
        tree = C.revert_tree("SK-9", repo, base)
        self.addCleanup(subprocess.run, ["git", "-C", repo, "worktree", "remove", "--force", tree],
                        capture_output=True)
        with open(os.path.join(tree, "a.txt"), encoding="utf-8") as fh:
            self.assertEqual("base\n", fh.read(), "the minus tree is HEAD with the upgrade reverted")
        self.assertTrue(sha)
        commit("b.txt", "x\n", "again\n\nUpgrade: SK-9")
        with self.assertRaises(ValueError):
            C.upgrade_commit("SK-9", repo)

    def test_the_dry_run_records_both_arms_per_gain_task(self):
        tasks, _ups = H.load_gain()
        out = tempfile.mkdtemp(prefix="s1-run-")
        self.addCleanup(shutil.rmtree, out, ignore_errors=True)
        rows = H.run_matrix(tasks, repeats=1, agent=H.DryAgent(), out_dir=out, prepare=False,
                            arms_for=H.gain_arms)
        self.assertEqual({(t.id, a) for t in tasks for a in H.gain_arms(t)},
                         {(r.task, r.arm) for r in rows})
        # an arm is named `minus:<id>`; Windows refuses `:` in a path, so no run dir may carry one
        bad = [d for _r, dirs, _f in os.walk(out) for d in dirs if set(d) & set('<>:"|?*')]
        self.assertEqual([], bad, "a run directory named with a character Windows refuses")


class S1EachArmRunsItsOwnTree(unittest.TestCase):
    """The hooks and MCP server run whatever `mokata` the interpreter imports. An editable install
    of another checkout answered for every arm at the 0.0.31 cut (the mokata arm ran 0.0.30, the
    minus arms kept the runtime code their revert removed), so each arm names its `src/` and the
    agent process carries it."""

    def test_the_mokata_arm_sets_up_and_runs_from_the_benchmarked_tree(self):
        on = H._condition("mokata")
        self.assertEqual(os.path.join(ROOT, "src"), on.runtime_src)
        self.assertEqual({"PYTHONPATH": os.path.join(ROOT, "src")}, on.run_env())
        self.assertIn(os.path.join(ROOT, "src"), on.setup[0])
        self.assertNotIn("mokata.cli", on.setup[0], "never the interpreter's own mokata")

    def test_a_minus_arm_runs_from_its_revert_tree(self):
        off = C.minus("SK-1", tree="/nowhere/minus-SK-1")
        src = os.path.join("/nowhere/minus-SK-1", "src")
        self.assertEqual({"PYTHONPATH": src}, off.run_env())
        self.assertIn(src, off.setup[0])

    def test_both_arms_switch_session_worktrees_off_in_the_graded_workdir(self):
        """The first live run: mokata sent the agent into a worktree, the fix landed there, and the
        hidden suite (which grades the workdir) scored 0 on both arms. Both arms set it off."""
        work = tempfile.mkdtemp(prefix="s1-wt-")
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        subprocess.run(["git", "init", "-q", work], check=True, capture_output=True)
        on = H._condition("mokata")
        off = C.minus("SK-1", tree=ROOT)                    # the same tree: setup must still apply it
        for arm in (on, off):
            self.assertEqual(["{python}", "-c", C._WORKTREES_OFF_FROM_TREE, arm.runtime_src], arm.setup[1])
        on.prepare(work, tempfile.mkdtemp(prefix="s1-run-"))
        from mokata import session_worktrees as SW
        self.assertIsNone(SW.briefing_line(work, work, "sess-1"),
                          "the agent is still told to enter a worktree before editing")

    def test_the_live_agent_can_run_its_tests_headless(self):
        argv = H.LiveAgent()._agent.argv("p", 5, [])
        self.assertEqual("bypassPermissions", argv[argv.index("--permission-mode") + 1],
                         "under acceptEdits a headless agent is denied every shell command")

    def test_the_bare_arm_and_g2s_default_carry_no_runtime(self):
        self.assertEqual({}, H._condition("bare").run_env())
        self.assertEqual({}, C.mokata_on().run_env())

    def test_prepare_pins_the_mcp_server_to_the_arm_tree(self):
        work, run = tempfile.mkdtemp(prefix="s1-w-"), tempfile.mkdtemp(prefix="s1-r-")
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        self.addCleanup(shutil.rmtree, run, ignore_errors=True)

        def fake_setup(_argv, cwd):
            with open(os.path.join(cwd, ".mcp.json"), "w", encoding="utf-8") as fh:
                json.dump({"mcpServers": {"mokata": {"command": "mokata-mcp", "args": []}}}, fh)
            return 0
        off = C.minus("SK-1", tree="/nowhere/minus-SK-1")
        off.prepare(work, run, runner=fake_setup)
        with open(os.path.join(work, ".mcp.json"), encoding="utf-8") as fh:
            server = json.load(fh)["mcpServers"]["mokata"]
        self.assertEqual(os.path.join("/nowhere/minus-SK-1", "src"), server["env"]["PYTHONPATH"])

    def test_the_live_agent_hands_each_arm_its_env(self):
        """The one link that puts the arm's tree on the `claude` process (the hooks inherit it):
        dropping `env=` from LiveAgent.run, or bypassing `_condition`, reds here."""
        from bench.g2.agent import AgentResult
        base = tempfile.mkdtemp(prefix="s1-base-")
        self.addCleanup(shutil.rmtree, base, ignore_errors=True)
        os.makedirs(os.path.join(base, "minus-SK-1"))          # revert_tree reuses an existing tree
        saved = dict(C.MINUS_BASE)
        self.addCleanup(lambda: (C.MINUS_BASE.clear(), C.MINUS_BASE.update(saved)))
        C.MINUS_BASE.update(repo=ROOT, base=base)
        seen = {}

        def stub(_workdir, _prompt, **kw):
            seen[kw["condition"]] = kw.get("env")
            return AgentResult(lines=[], exit_code=0)
        live = H.LiveAgent()
        live._agent.run = stub
        task = H.load_gain()[0][0]
        for arm in ("mokata", "minus:SK-1"):
            live.run(base, task, arm, [])
        self.assertEqual({"PYTHONPATH": os.path.join(ROOT, "src")}, seen["mokata"])
        self.assertEqual({"PYTHONPATH": os.path.join(base, "minus-SK-1", "src")}, seen["minus:SK-1"])

    def test_the_hook_interpreter_imports_the_arm_tree(self):
        env = dict(os.environ, **H._condition("mokata").run_env())
        out = subprocess.run([sys.executable, "-c", "import mokata, os; print(os.path.realpath(mokata.__file__))"],
                             env=_support.child_env(env), capture_output=True, text=True, cwd=tempfile.gettempdir()).stdout.strip()
        self.assertEqual(os.path.realpath(os.path.join(ROOT, "src", "mokata", "__init__.py")), out)

    def test_a_live_run_refuses_another_cwd_or_a_dirty_tree(self):
        from bench.ab import __main__ as M
        self.assertIn("refused", M.live_tree_problem("/elsewhere", "") or "")
        self.assertIn("refused", M.live_tree_problem(os.path.dirname(H.TREE_SRC), " M x.py\n") or "")
        self.assertIsNone(M.live_tree_problem(os.path.dirname(H.TREE_SRC), ""))

    def test_the_agent_process_carries_the_arm_env(self):
        from bench.g2.agent import ClaudeCodeAgent
        d = tempfile.mkdtemp(prefix="s1-a-")
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        fake = os.path.join(d, "fake_claude.py")
        with open(fake, "w", encoding="utf-8") as fh:
            fh.write("import os\nprint(os.environ.get('PYTHONPATH', ''))\n")
        agent = ClaudeCodeAgent(claude_bin=sys.executable)
        agent.argv = lambda *_a: [sys.executable, fake]
        res = agent.run(d, "p", max_turns=1, extra=[], condition="minus:SK-1", repeat=0,
                        env={"PYTHONPATH": "/nowhere/minus-SK-1/src"})
        self.assertEqual(["/nowhere/minus-SK-1/src"], res.lines)


class S1ExceptionsAreARecordedRuling(unittest.TestCase):
    """Jas, 2026-12-16: a no-gain upgrade may ship only when exceptions.json names it with a reason."""
    R = {"A": {"verdict": G.GAIN}, "B": {"verdict": G.NO_GAIN}, "C": {"verdict": G.NO_GAIN}}
    WHY = "confounded: the lost run was stopped by the headless human gate"

    def test_a_shipped_no_gain_upgrade_without_an_exception_refuses(self):
        refusals, kept = G.check_shipped(self.R, ["B", "C"], {"B": self.WHY})
        self.assertEqual(["C: no gain and still shipped"], refusals)
        self.assertEqual([f"B: kept by exception — {self.WHY}"], kept)

    def test_every_shipped_no_gain_upgrade_excepted_passes(self):
        self.assertEqual(([], [f"B: kept by exception — {self.WHY}", f"C: kept by exception — {self.WHY}"]),
                         G.check_shipped(self.R, ["B", "C"], {"B": self.WHY, "C": self.WHY}))

    def test_a_reverted_upgrade_needs_no_exception(self):
        self.assertEqual(([], []), G.check_shipped(self.R, [], {}))

    def test_a_short_reason_is_not_a_reason(self):
        refusals, kept = G.check_shipped(self.R, ["B"], {"B": "noise"})
        self.assertEqual([], kept)
        self.assertTrue(refusals and refusals[0].startswith("B: an exception needs a reason"))

    def test_an_exception_for_a_gain_or_unknown_upgrade_is_stale(self):
        for uid in ("A", "Z"):
            refusals, _ = G.check_shipped(self.R, [], {uid: self.WHY})
            self.assertEqual([f"{uid}: an exception for an upgrade not graded no gain (stale record)"], refusals)


class S1AReleaseWithNoNewUpgradeKeepsTheLastVerdict(unittest.TestCase):
    """0.0.32 cut: a release that adds no `Upgrade:` commit is governed by the newest earlier verdict;
    an upgrade that verdict never graded refuses, and so does a missing verdict with nothing before it."""

    def setUp(self):
        from bench.ab.__main__ import _verdict
        self.verdict = _verdict
        self.repo = tempfile.mkdtemp(prefix="s1-carry-")
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        self.git = ["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", "-C", self.repo]
        subprocess.run(["git", "init", "-q", self.repo], check=True, capture_output=True)
        self.commit("a.txt", "base\n", "the upgrade\n\nUpgrade: SK-1")
        self.results = os.path.join(self.repo, "results")
        self.out = os.path.join(self.results, "0.0.32-gain")

    def commit(self, path, text, msg):
        with open(os.path.join(self.repo, path), "w", encoding="utf-8") as fh:
            fh.write(text)
        subprocess.run(self.git + ["add", "-A"], check=True, capture_output=True)
        subprocess.run(self.git + ["commit", "-qm", msg], check=True, capture_output=True)

    def record(self, version, result):
        d = os.path.join(self.results, f"{version}-gain")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "verdict.json"), "w", encoding="utf-8") as fh:
            json.dump(result, fh)

    def run_check(self):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = self.verdict(self.out, self.repo, True)
        return rc, buf.getvalue()

    def test_no_new_upgrade_is_governed_by_the_newest_earlier_verdict(self):
        self.record("0.0.30", {"SK-1": {"verdict": G.NO_GAIN}})
        self.record("0.0.31", {"SK-1": {"verdict": G.GAIN}})
        rc, said = self.run_check()
        self.assertEqual(0, rc, said)
        self.assertIn("0.0.31-gain", said, "it names the verdict that governs")

    def test_the_carried_verdict_still_refuses_a_shipped_no_gain_upgrade(self):
        self.record("0.0.31", {"SK-1": {"verdict": G.NO_GAIN}})
        rc, said = self.run_check()
        self.assertEqual(1, rc, said)

    def test_an_upgrade_the_earlier_verdict_never_graded_refuses(self):
        self.record("0.0.31", {"SK-1": {"verdict": G.GAIN}})
        self.commit("b.txt", "x\n", "new upgrade\n\nUpgrade: SK-2")
        rc, said = self.run_check()
        self.assertEqual(1, rc, said)
        self.assertIn("SK-2", said)

    def test_no_verdict_anywhere_refuses(self):
        rc, said = self.run_check()
        self.assertEqual(1, rc, said)
        self.assertIn("missing", said)


class S1TheVerdictIsPure(unittest.TestCase):                 # cell 13

    def v(self, rows, kind="capability"):
        return G.verdict(rows, "U", ["t1", "t2"], kind)["verdict"]

    def test_gain_needs_two_more_solves_and_no_regression(self):
        rows = _runs("t1", "mokata", 3) + _runs("t1", "minus:U", 1) \
            + _runs("t2", "mokata", 2) + _runs("t2", "minus:U", 2)
        self.assertEqual(G.GAIN, self.v(rows))

    def test_a_tie_is_no_gain(self):
        rows = _runs("t1", "mokata", 2) + _runs("t1", "minus:U", 2) \
            + _runs("t2", "mokata", 1) + _runs("t2", "minus:U", 1)
        self.assertEqual(G.NO_GAIN, self.v(rows))

    def test_one_more_solve_is_no_gain(self):
        rows = _runs("t1", "mokata", 3) + _runs("t1", "minus:U", 2) \
            + _runs("t2", "mokata", 1) + _runs("t2", "minus:U", 1)
        self.assertEqual(G.NO_GAIN, self.v(rows))

    def test_a_regression_vetoes_a_net_gain(self):
        rows = _runs("t1", "mokata", 3) + _runs("t1", "minus:U", 0) \
            + _runs("t2", "mokata", 1) + _runs("t2", "minus:U", 2)
        self.assertEqual(G.NO_GAIN, self.v(rows))

    def test_a_token_only_win_needs_equal_solves_and_ten_percent(self):
        def rows(tok):
            return _runs("t1", "mokata", 2, tok) + _runs("t1", "minus:U", 2, 1000) \
                + _runs("t2", "mokata", 2, tok) + _runs("t2", "minus:U", 2, 1000)
        self.assertEqual(G.GAIN, self.v(rows(900)))
        self.assertEqual(G.NO_GAIN, self.v(rows(901)))

    def test_missing_or_unequal_runs_are_never_a_gain(self):
        self.assertEqual(G.NO_GAIN, self.v(_runs("t1", "mokata", 3)))
        rows = _runs("t1", "mokata", 3) + _runs("t1", "minus:U", 0, n=2) \
            + _runs("t2", "mokata", 3) + _runs("t2", "minus:U", 0)
        self.assertEqual(G.NO_GAIN, self.v(rows))

    def test_non_inferiority_needs_equal_or_more_solves_on_fewer_tokens(self):
        same = _runs("t1", "mokata", 2, 800) + _runs("t1", "minus:U", 2, 1000) \
            + _runs("t2", "mokata", 2, 800) + _runs("t2", "minus:U", 2, 1000)
        self.assertEqual(G.GAIN, self.v(same, "non-inferiority"))
        inferior = _runs("t1", "mokata", 1, 800) + _runs("t1", "minus:U", 2, 1000) \
            + _runs("t2", "mokata", 2, 800) + _runs("t2", "minus:U", 2, 1000)
        self.assertEqual(G.NO_GAIN, self.v(inferior, "non-inferiority"))
        dearer = _runs("t1", "mokata", 2, 1000) + _runs("t1", "minus:U", 2, 1000) \
            + _runs("t2", "mokata", 2, 1000) + _runs("t2", "minus:U", 2, 1000)
        self.assertEqual(G.NO_GAIN, self.v(dearer, "non-inferiority"))

    def test_an_unknown_kind_refuses(self):
        with self.assertRaises(ValueError):
            G.verdict([], "U", ["t1"], "vibes")

    def test_no_gain_ids_names_every_non_gain(self):
        self.assertEqual(["B"], G.no_gain_ids({"A": {"verdict": G.GAIN},
                                               "B": {"verdict": G.NO_GAIN}}))


class S1GainCorpusDiscriminates(unittest.TestCase):          # cell 16

    def test_every_gain_task_fails_on_repo_and_passes_on_reference(self):
        tasks, ups = H.load_gain()
        self.assertTrue(tasks)
        self.assertEqual([], H.check_corpus(tasks))
        for uid, u in ups.items():
            self.assertIn(u["kind"], G.KINDS, uid)

    def test_a_finding_task_reads_the_recorded_verdict_line(self):
        work = tempfile.mkdtemp(prefix="s1-find-")
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        task = H.Task("f", "f", "p", 10, work, "finding", "app.py:12")
        self.assertFalse(H.score_task(work, task).solved)
        os.makedirs(os.path.join(work, ".mokata", "events"))
        path = os.path.join(work, ".mokata", "events", "e.jsonl")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"kind": "chat", "text": "app.py:12"}) + "\n")
        self.assertFalse(H.score_task(work, task).solved, "only a review_verdict line counts")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"kind": "review_verdict", "findings": ["app.py:12 swallowed"]})
                     + "\n")
        self.assertTrue(H.score_task(work, task).solved)

    def test_no_gain_task_file_hides_behind_gitignore(self):
        """A corpus file git ignores exists only on the machine that wrote it (a finding task's
        `reference/.mokata/` did: green here, missing in every clone)."""
        tasks, _ups = H.load_gain()
        work = tempfile.mkdtemp(prefix="s1-ref-")
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        for t in tasks:
            if t.score == "finding":
                H.apply_reference(t, work)
        self.assertTrue(H.finding_cited(work, next(t.finding for t in tasks
                                                   if t.score == "finding")))
        # TRACKED: the question is what a clone gets, i.e. the index
        committed = os.path.join(_support.corpus_snapshot(_support.TRACKED), "bench", "ab", "gain")
        tracked, _ = H.load_gain(committed)
        self.assertEqual(sorted(t.id for t in tasks), sorted(t.id for t in tracked))
        self.assertEqual([], H.check_corpus(tracked), "the COMMITTED gain corpus must discriminate")

    def test_a_finding_task_must_name_its_finding(self):
        d = tempfile.mkdtemp(prefix="s1-bad-")
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        os.makedirs(os.path.join(d, "x"))
        with open(os.path.join(d, "x", "task.json"), "w", encoding="utf-8") as fh:
            json.dump({"id": "x", "title": "x", "prompt": "x", "score": "finding"}, fh)
        with self.assertRaises(H.CorpusError):
            H.load_tasks(d)


if __name__ == "__main__":
    unittest.main()
