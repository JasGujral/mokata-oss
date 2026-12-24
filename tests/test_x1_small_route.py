"""0.0.31 X1 (SX-6 = BR-8, D23, D32, D36): the small-change route end to end through the real MCP
`spec_emit` / `spec_amend`, the verdict and `ship_review_gate`.

The route only ADDS refusals (gate `small-route`): A1 bounds and literals, A2 amend recheck and the
sealed base, A3/A3b the re-measure at ship bound to the reviewed digest, A4 side doors, A6 the route is
sealed by the plan hash, A7 registration and unknown, A10 ineligible files, A13 D32's cap.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

import json
import os
import unittest
from unittest import mock

import _support
from _x1_support import Repo, git, lines, write
from mokata import small_route as SR

AUTH = ["src/pkg/a.py"]


def payload(auth=None, n_criteria=1, n_tasks=1, title="small fix"):
    auth = list(AUTH if auth is None else auth)
    crit = [{"id": f"AC-{i}", "text": f"criterion {i} holds"} for i in range(1, n_criteria + 1)]
    ids = [c["id"] for c in crit]
    tasks = [{"id": f"T{i}", "title": f"task {i}", "ac_ids": ids if i == 1 else ids[:1],
              "scope": auth or ["*"]} for i in range(1, n_tasks + 1)]
    return {"title": title, "criteria": crit,
            "tests": [{"name": "tests/test_a.py::test_a", "ac_ids": ids}],
            "tasks": tasks, "scope": {"authorized": auth}, "non_goals": []}


class _Route(unittest.TestCase):

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        self.run_id = "R1"
        env = mock.patch.dict(os.environ, {"MOKATA_SESSION_ID": self.run_id})
        env.start()
        self.addCleanup(env.stop)

    def register(self, run="R1", sid="S1", bind=True):
        from mokata.govern.resume import PipelineCheckpoint
        from mokata.state import StateStore
        from mokata.tdd_state import state_dir
        self.r.register(run, sid, bind_tree=bind)
        PipelineCheckpoint(StateStore(state_dir(self.r.main)), run).ensure_registered()

    def emit(self, route="small", **kw):
        from mokata.mcp.tools_spec import spec_emit
        return _support.mcp_commit(spec_emit, path=self.r.main, route=route, **payload(**kw))

    def amend(self, route="", reason="widen", **kw):
        from mokata.mcp.tools_spec import spec_amend
        return _support.mcp_commit(spec_amend, path=self.r.main, reason=reason, route=route,
                                   **payload(**kw))

    def spec(self):
        from mokata.plan_tasks import read_run_spec
        return read_run_spec(self.r.main, self.run_id)

    def verdict(self):
        from mokata.progress_events import record_review_verdict
        from mokata.config import Surface
        return record_review_verdict(Surface.load(self.r.main), passed=True,
                                     independent=False, run_id=self.run_id)

    def ship(self):
        from mokata.progress_events import ship_review_gate
        from mokata.config import Surface
        return ship_review_gate(Surface.load(self.r.main), self.run_id)

    def assertRefused(self, out, *words):
        self.assertEqual(out.get("gate"), SR.GATE_SMALL_ROUTE, out)
        self.assertFalse(out.get("committed"))
        self.assertNotIn("proposal_id", out)
        text = json.dumps(out)
        for w in words:
            self.assertIn(w, text)


class A1Bounds(_Route):

    def setUp(self):
        super().setUp()
        self.register()

    def test_the_small_spec_lands_and_seals_its_route(self):
        out = self.emit()
        self.assertTrue(out.get("committed"), out)
        r = self.spec()["route"]
        self.assertEqual((r["name"], r["branch"], r["base"]), ("small", "feat", self.r.base))

    def test_bounds_each_refuse(self):
        cases = {
            "4 authorized": dict(auth=["src/pkg/a.py", "src/pkg/b.py", "src/pkg/c.py",
                                       "src/pkg/d.py"]),
            "a glob": dict(auth=["src/pkg/*.py"]),
            "untracked path": dict(auth=["src/pkg/new.py"]),
            "4 criteria": dict(n_criteria=4),
            "2 tasks": dict(n_tasks=2),
        }
        words = {"4 authorized": "4 authorized files", "a glob": "no globs",
                 "untracked path": "not a regular file at the base",
                 "4 criteria": "4 acceptance criteria", "2 tasks": "2 tasks"}
        for name, kw in cases.items():
            with self.subTest(name):
                self.assertRefused(self.emit(**kw), words[name])
        self.assertIsNone(self.spec())

    def test_three_of_each_is_legal(self):
        out = self.emit(auth=["src/pkg/a.py", "src/pkg/b.py", "src/pkg/c.py"], n_criteria=3)
        self.assertTrue(out.get("committed"), out)

    def test_a10_ineligible_paths_refused_at_emit_by_name(self):
        for rel in ("pyproject.toml", ".github/workflows/ci.yml", "setup.py"):
            with self.subTest(rel=rel):
                self.assertRefused(self.emit(auth=[rel]), rel, "ineligible")

    def test_a10_a_non_source_file_below_the_root_is_clause_b(self):
        # Not a dot path, not at the root, not an enforcement point: only clause (b) refuses it.
        for rel in ("src/pkg/data.toml", "src/pkg/Makefile"):
            with self.subTest(rel=rel):
                self.assertRefused(self.emit(auth=[rel]), rel + ": ineligible (b)")

    def test_non_git_refuses_unknown(self):
        import shutil
        shutil.rmtree(os.path.join(self.r.wt, ".git"), ignore_errors=True)
        os.remove(os.path.join(self.r.wt, ".git")) if os.path.isfile(
            os.path.join(self.r.wt, ".git")) else None
        out = self.emit()
        self.assertRefused(out, "unknown")


class A7Registration(_Route):

    def test_unregistered_refuses_register_first(self):
        self.assertRefused(self.emit(), "register first")

    def test_no_bound_claimant_refuses(self):
        from mokata.govern.resume import PipelineCheckpoint
        from mokata.state import StateStore
        from mokata.tdd_state import state_dir
        PipelineCheckpoint(StateStore(state_dir(self.r.main)), "R1").ensure_registered()
        self.assertRefused(self.emit(), "register first")

    def test_a_bound_session_with_no_checkpoint_refuses(self):
        self.r.register("R1", "S1", bind_tree=True)          # a session is bound; no run started
        self.assertRefused(self.emit(), "registered run", "no pipeline checkpoint")
        self.assertIsNone(self.spec())

    def test_a8_a_measure_that_cannot_run_is_unknown_at_emit(self):
        # The predicate holds (three literal, existing files), but git cannot produce the diff: the
        # measure is unknown, and unknown is never read as small.
        self.register()
        with mock.patch.object(SR, "_diff", side_effect=OSError("git died")):
            out = self.emit()
        self.assertRefused(out, "unknown", "git could not measure the change")
        self.assertEqual(out.get("held"), SR.UNKNOWN)
        self.assertIsNone(self.spec())

    def test_a8_unreachable_base_is_unknown_at_ship(self):
        self.register()
        self.assertTrue(self.emit().get("committed"))
        from mokata.plan_tasks import seal, spec_key
        from mokata.state import StateStore
        from mokata.tdd_state import state_dir
        store = StateStore(state_dir(self.r.main))
        data = dict(self.spec())
        data["route"] = dict(data["route"], base="e" * 40)
        store.write(spec_key("R1"), seal(data))      # a person's own re-seal, base unreachable
        self.verdict()
        g = self.ship()
        self.assertTrue(g.blocks)
        self.assertIn("unknown", g.message)


class A3Ship(_Route):

    def setUp(self):
        super().setUp()
        self.register()
        self.assertTrue(self.emit().get("committed"))

    def test_small_change_ships(self):
        write(self.r.wt, "src/pkg/a.py", lines(22, "a"))
        self.verdict()
        g = self.ship()
        self.assertFalse(g.blocks, g.message)

    def test_a3_120_lines_refused_at_ship(self):
        write(self.r.wt, "src/pkg/a.py", lines(140, "a"))
        v = self.verdict()
        self.assertIs(v["data"]["route"]["held"], False)
        g = self.ship()
        self.assertTrue(g.blocks)
        self.assertIn("small-route", g.message)
        self.assertIn("lines changed", g.message)

    def test_a3b_grown_after_review_refused_inside_24h(self):
        write(self.r.wt, "src/pkg/a.py", lines(30, "a"))
        self.verdict()
        write(self.r.wt, "src/pkg/a.py", lines(530, "a"))
        g = self.ship()
        self.assertTrue(g.blocks)
        write(self.r.wt, "src/pkg/a.py", lines(31, "a"))
        g = self.ship()
        self.assertTrue(g.blocks)
        self.assertIn("changed after review", g.message)

    def test_a3b_stash_before_verdict_pop_after(self):
        write(self.r.wt, "src/pkg/a.py", lines(35, "a"))
        git(self.r.wt, "stash", "-q")
        self.verdict()
        git(self.r.wt, "stash", "pop", "-q")
        g = self.ship()
        self.assertTrue(g.blocks)
        self.assertIn("changed after review", g.message)

    def test_a4_side_door_write_refused_at_ship_naming_it(self):
        write(self.r.wt, "src/pkg/a.py", lines(21, "a"))
        write(self.r.wt, "src/pkg/b.py", lines(21, "b"))           # e.g. `sed -i` through Bash
        self.verdict()
        g = self.ship()
        self.assertTrue(g.blocks)
        self.assertIn("src/pkg/b.py: changed but not authorized", g.message)

    def test_a4_ineligible_side_door_refused_at_ship(self):
        write(self.r.wt, "pyproject.toml", "[project]\nname = 'q'\n")
        self.verdict()
        g = self.ship()
        self.assertIn("pyproject.toml", g.message)

    def test_a4_unreviewed_small_run_still_refused_as_before(self):
        g = self.ship()
        self.assertTrue(g.blocks)
        self.assertIn("review hasn't run", g.message)

    def test_a6_route_edited_on_disk_blocks_on_the_plan_hash(self):
        from mokata.plan_tasks import spec_key
        from mokata.state import StateStore
        from mokata.tdd_state import state_dir
        store = StateStore(state_dir(self.r.main))
        for key, val in (("base", "0" * 40), ("branch", "other"), ("name", "small")):
            with self.subTest(key=key):
                data = dict(self.spec())
                data["route"] = dict(data["route"], **{key: val, "at": 1.0})
                store.write(spec_key("R1"), data)
                self.verdict()
                g = self.ship()
                self.assertTrue(g.blocks)
                self.assertIn("CHANGED after approval", g.message)

    def test_merge_gate_reaches_the_route_block(self):
        import inspect
        from mokata import merge_gate
        self.assertIn("ship_review_gate", inspect.getsource(merge_gate))


class A2Amend(_Route):

    def setUp(self):
        super().setUp()
        self.register()
        self.assertTrue(self.emit().get("committed"))

    def test_amend_adding_a_file_refused_without_standard(self):
        out = self.amend(auth=["src/pkg/a.py", "src/pkg/new.py"])
        self.assertRefused(out, "route: \\\"standard\\\"")
        self.assertEqual(self.spec()["version"], 1)

    def test_amend_with_standard_leaves_the_route(self):
        from mokata.mcp.tools_spec import spec_amend
        kw = dict(path=self.r.main, reason="bigger", route="standard",
                  **payload(auth=["src/pkg/a.py", "src/pkg/b.py", "src/pkg/c.py", "src/pkg/d.py"]))
        proposed = spec_amend(**kw)
        self.assertIn("proposal_id", proposed, proposed)
        self.assertIn("LEAVES THE SMALL ROUTE", json.dumps(proposed))
        out = _support.mcp_commit(spec_amend, **kw)
        self.assertTrue(out.get("committed"), out)
        self.assertNotIn("route", self.spec())

    def test_amend_keeping_small_copies_base_and_branch(self):
        before = self.spec()["route"]
        out = self.amend(auth=["src/pkg/a.py", "src/pkg/b.py"])
        self.assertTrue(out.get("committed"), out)
        self.assertEqual(self.spec()["route"], before)

    def test_amend_changing_base_refused(self):
        from mokata.mcp.tools_spec import spec_amend
        from mokata.errors import MokataError
        p = payload()
        p["route"] = {"name": "small", "base": "0" * 40, "branch": "feat", "at": 1.0}
        with self.assertRaises((ValueError, MokataError)):
            spec_amend(path=self.r.main, reason="move base", **p)


class A13Streak(_Route):

    def test_fourth_small_spec_on_a_branch_refused(self):
        for i in range(1, 4):
            run = f"R{i}"
            with mock.patch.dict(os.environ, {"MOKATA_SESSION_ID": run}):
                self.register(run, f"S{i}")
                out = self.emit()
                self.assertTrue(out.get("committed"), out)
        self.assertEqual(SR.streak(self.r.main, "feat"), (3, 3))
        with mock.patch.dict(os.environ, {"MOKATA_SESSION_ID": "R4"}):
            self.register("R4", "S4")
            out = self.emit()
        self.assertRefused(out, "3/3", "full route")

    def test_preview_shows_count_and_seven_day_count(self):
        from mokata.mcp.tools_spec import spec_emit
        self.register()
        proposed = spec_emit(path=self.r.main, route="small", **payload())
        text = json.dumps(proposed, ensure_ascii=False)
        self.assertIn("small changes on this branch: 1/3", text)
        self.assertIn("last 7 days: 0", text)

    def test_standard_spec_restarts_the_streak(self):
        self.register()
        self.assertTrue(self.emit().get("committed"))
        self.assertEqual(SR.streak(self.r.main, "feat")[0], 1)
        with mock.patch.dict(os.environ, {"MOKATA_SESSION_ID": "R2"}):
            self.register("R2", "S2")
            out = self.emit(route="")
            self.assertTrue(out.get("committed"), out)
        self.assertEqual(SR.streak(self.r.main, "feat")[0], 0)

    # ---- fix round 1, M1: the cap is per branch, and a rename does not make a new branch.
    def small_on(self, run, sid, route="small"):
        with mock.patch.dict(os.environ, {"MOKATA_SESSION_ID": run}):
            self.register(run, sid)
            return self.emit(route=route)

    def three_small(self):
        for i in range(1, 4):
            self.assertTrue(self.small_on(f"R{i}", f"S{i}").get("committed"))

    def test_m1_a_renamed_branch_keeps_its_streak(self):
        self.three_small()
        git(self.r.wt, "branch", "-m", "feat", "feat2")
        self.assertRefused(self.small_on("R4", "S4"), "3/3", "full route")

    def test_m1_a_standard_spec_before_the_rename_still_restarts_the_streak(self):
        self.three_small()
        self.assertTrue(self.small_on("R4", "S4", route="").get("committed"))
        git(self.r.wt, "branch", "-m", "feat", "feat2")
        self.assertTrue(self.small_on("R5", "S5").get("committed"))

    def test_m1_a_standard_spec_after_the_rename_restarts_the_streak(self):
        self.three_small()
        git(self.r.wt, "branch", "-m", "feat", "feat2")
        self.assertTrue(self.small_on("R4", "S4", route="").get("committed"))
        self.assertTrue(self.small_on("R5", "S5").get("committed"))

    def test_m1_a_sibling_branchs_standard_spec_does_not_restart_this_branch(self):
        """Counting by base must never be looser than counting by branch: a standard spec on
        another branch cut from the same commit leaves this branch's own small runs counted."""
        from mokata import run_intent, session_worktrees
        self.three_small()
        other = os.path.join(self.r.tmp, "wt-sib")
        git(self.r.main, "worktree", "add", "-q", "-b", "sib", other, self.r.base)
        with mock.patch.dict(os.environ, {"MOKATA_SESSION_ID": "R8"}):
            run_intent.bind_registered(self.r.main, "S8", "R8")
            session_worktrees.bind(self.r.main, "S8", other)
            from mokata.govern.resume import PipelineCheckpoint
            from mokata.state import StateStore
            from mokata.tdd_state import state_dir
            PipelineCheckpoint(StateStore(state_dir(self.r.main)), "R8").ensure_registered()
            self.assertTrue(self.emit(route="").get("committed"))
        self.assertRefused(self.small_on("R4", "S4"), "3/3")


class M2PushedBranchInTheMainCheckout(_Route):
    """Fix round 1, M2: a branch pushed with `-u` from the main checkout has HEAD as its merge-base
    with its own upstream; the fork point from the branch's reflog must still set the base."""

    def setUp(self):
        self.r = Repo(linked=False)
        self.addCleanup(self.r.close)
        self.run_id = "R1"
        env = mock.patch.dict(os.environ, {"MOKATA_SESSION_ID": self.run_id})
        env.start()
        self.addCleanup(env.stop)
        remote = os.path.join(self.r.tmp, "remote.git")
        git(self.r.tmp, "init", "-q", "--bare", remote)
        git(self.r.main, "remote", "add", "origin", remote)
        git(self.r.main, "checkout", "-q", "-b", "feat")
        for name in ("a", "b", "c", "d"):
            write(self.r.main, f"src/pkg/{name}.py", lines(300, name + "2"))
        self.r.commit("big")
        git(self.r.main, "push", "-q", "-u", "origin", "feat")

    def test_m2_a_big_pushed_change_is_not_small(self):
        self.register(bind=False)
        tree = SR.run_tree(self.r.main, "R1")
        self.assertEqual(SR.resolve_base(tree), self.r.base)
        self.assertRefused(self.emit(), "4 files changed")


if __name__ == "__main__":
    unittest.main()
