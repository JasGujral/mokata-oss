"""0.0.31 X1 (SX-6, R-SX6 H1/H3/M1): which tree a small run is, its base, and what the measure counts.

Every cell builds a real git repo under one mkdtemp root. The riskiest answer is `run_tree`: every
doubt it has must read as `unknown`, never as the main checkout (T1-T7). The measure counts every
changed path outside the configured test roots, never through `is_test_path` (A9), with the stated
outcome for new, renamed, deleted, binary, whitespace-only and symlinked files (A11), and from a base
that commits made before emit cannot move past (A12).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

import os
import shutil
import unittest

import _support  # noqa: F401
from _x1_support import Repo, git, lines, set_setting, write
from mokata import small_route as SR


class _Case(unittest.TestCase):
    linked = True

    def setUp(self):
        self.r = Repo(linked=self.linked)
        self.addCleanup(self.r.close)

    def tree_base(self, run="R1", branch=""):
        tree = SR.run_tree(self.r.main, run, branch=branch)
        base = SR.resolve_base(tree) if isinstance(tree, SR.Tree) else tree
        return tree, base

    def assertUnknown(self, got, words):
        self.assertIsInstance(got, SR.Unknown, got)
        self.assertIn(words, got.reason)


class FailClosedTree(_Case):
    """T1-T6: each undeterminable case is `Unknown` and the measure is `unknown`, never held."""

    def assert_measure_unknown(self, tree):
        m = SR.measure(tree, SR.resolve_base(tree) if isinstance(tree, SR.Tree) else tree,
                       ["src/pkg/a.py"])
        self.assertEqual(m.held, SR.UNKNOWN)
        self.assertIn("unknown", m.sentence())

    def test_t1_no_claimant(self):
        t = SR.run_tree(self.r.main, "R1")
        self.assertUnknown(t, "register first")
        self.assert_measure_unknown(t)

    def test_t2_two_trees(self):
        from mokata import run_intent, session_worktrees
        self.r.register("R1", "S1")
        other = os.path.join(self.r.tmp, "wt2")
        git(self.r.main, "worktree", "add", "-q", "-b", "feat2", other)
        run_intent.bind_registered(self.r.main, "S2", "R1")
        session_worktrees.bind(self.r.main, "S2", other)
        t = SR.run_tree(self.r.main, "R1")
        self.assertUnknown(t, "2 different trees")
        self.assert_measure_unknown(t)

    def test_t3_worktree_gone(self):
        self.r.register()
        shutil.rmtree(self.r.wt)
        t = SR.run_tree(self.r.main, "R1")
        self.assertUnknown(t, "gone")
        self.assert_measure_unknown(t)

    def test_t4_detached_head(self):
        self.r.register()
        git(self.r.wt, "checkout", "-q", "--detach")
        t = SR.run_tree(self.r.main, "R1")
        self.assertUnknown(t, "detached")
        self.assert_measure_unknown(t)

    def test_t4b_branch_moved_from_sealed(self):
        self.r.register()
        git(self.r.wt, "checkout", "-q", "-b", "other")
        self.assertUnknown(SR.run_tree(self.r.main, "R1", branch="feat"), "not the sealed branch")

    def test_t5_no_commits(self):
        from mokata import run_intent, session_worktrees
        empty = os.path.join(self.r.tmp, "empty")
        os.makedirs(empty)
        git(empty, "init", "-q")
        os.makedirs(os.path.join(empty, ".mokata"))
        run_intent.bind_registered(empty, "S1", "R1")
        t = SR.run_tree(empty, "R1")
        self.assertUnknown(t, "no commits")
        self.assert_measure_unknown(t)
        self.assertIsInstance(session_worktrees, object)

    def test_t6_shallow_base_missing(self):
        self.r.register()
        tree = SR.run_tree(self.r.main, "R1")
        m = SR.measure(tree, "f" * 40, ["src/pkg/a.py"])
        self.assertEqual(m.held, SR.UNKNOWN)
        self.assertIn("not a commit in this clone", m.sentence())

    def test_t6b_git_missing(self):
        self.r.register()
        tree = SR.run_tree(self.r.main, "R1")
        from unittest import mock
        with mock.patch("mokata.git_safe.resolve_git", return_value=None):
            m = SR.measure(tree, self.r.base, ["src/pkg/a.py"])
            t2 = SR.run_tree(self.r.main, "R1")
        self.assertEqual(m.held, SR.UNKNOWN)
        self.assertIsInstance(t2, SR.Unknown)


class TheRunsOwnTree(_Case):
    """T7: the MCP root is the MAIN checkout; the measure reads the worktree's diff, not main's 0."""

    def test_t7_linked_worktree_is_measured(self):
        self.r.register()
        write(self.r.wt, "src/pkg/a.py", lines(80, "a"))
        tree, base = self.tree_base()
        self.assertIsInstance(tree, SR.Tree)
        self.assertEqual(os.path.realpath(tree.path), os.path.realpath(self.r.wt))
        self.assertEqual(tree.branch, "feat")
        m = SR.measure(tree, base, ["src/pkg/a.py"])
        self.assertIs(m.held, False)
        self.assertGreater(m.lines, SR.MAX_LINES)

    def test_main_checkout_session_needs_upstream(self):
        r = Repo(linked=False)
        self.addCleanup(r.close)
        r.register(bind_tree=False)
        tree = SR.run_tree(r.main, "R1")
        self.assertIsInstance(tree, SR.Tree)
        self.assertFalse(tree.linked)
        self.assertUnknown(SR.resolve_base(tree), "no upstream")

    def test_main_checkout_session_refused_beside_a_live_worktree(self):
        from mokata import run_intent, session_worktrees
        run_intent.bind_registered(self.r.main, "S1", "R1")
        session_worktrees.bind(self.r.main, "S9", self.r.wt)
        self.assertUnknown(SR.run_tree(self.r.main, "R1"), "another session")


class WhatCounts(_Case):
    """A3, A9, A11, A12."""

    def setUp(self):
        super().setUp()
        self.r.register()

    def m(self, auth=("src/pkg/a.py",)):
        tree, base = self.tree_base()
        return SR.measure(tree, base, list(auth))

    def test_a3_120_lines_in_the_one_authorized_file(self):
        write(self.r.wt, "src/pkg/a.py", lines(140, "a"))
        m = self.m()
        self.assertIs(m.held, False)
        self.assertIn("lines changed", m.sentence())

    def test_small_holds_and_tests_do_not_count(self):
        write(self.r.wt, "src/pkg/a.py", lines(20, "a") + "y = 1\n")
        write(self.r.wt, "tests/test_a.py", lines(300, "t"))
        write(self.r.wt, "tests/test_new.py", lines(300, "t"))
        m = self.m()
        self.assertIs(m.held, True, m.reasons)
        self.assertEqual((m.files, m.lines), (["src/pkg/a.py"], 1))

    def test_a9_merge_spec_is_counted(self):
        write(self.r.wt, "src/pkg/merge_spec.py", lines(21, "m"))
        m = self.m()
        self.assertIn("src/pkg/merge_spec.py", m.files)
        self.assertIs(m.held, False)
        self.assertIn("not authorized", m.sentence())

    def test_a9_configured_roots_replace_the_default(self):
        set_setting(self.r.main, "small_route", "test_roots", ["src/pkg"])
        write(self.r.wt, "tests/test_a.py", lines(5, "t"))
        m = self.m()
        self.assertIn("tests/test_a.py", m.files)

    def test_a9_bad_roots_setting_is_unknown(self):
        set_setting(self.r.main, "small_route", "test_roots", ["tests/*"])
        self.assertEqual(self.m().held, SR.UNKNOWN)

    def test_a11_new_file_refused(self):
        write(self.r.wt, "src/pkg/new.py", "x = 1\n")
        m = self.m()
        self.assertIs(m.held, False)
        self.assertIn("src/pkg/new.py: a new file", m.sentence())

    def test_a11_rename_is_delete_plus_add(self):
        git(self.r.wt, "mv", "src/pkg/a.py", "src/pkg/z.py")
        m = self.m()
        self.assertIn("src/pkg/a.py", m.files)
        self.assertIn("src/pkg/z.py", m.files)
        self.assertIs(m.held, False)

    def test_a11_deletion_counts_its_lines(self):
        os.remove(os.path.join(self.r.wt, "src/pkg/a.py"))
        m = self.m()
        self.assertEqual(m.lines, 20)
        self.assertIs(m.held, True, m.reasons)

    def test_a11_binary_refused(self):
        write(self.r.wt, "src/pkg/a.py", b"\x00\x01binary", mode="wb")
        self.assertIn("binary", self.m().sentence())

    def test_a11_whitespace_only_counts(self):
        write(self.r.wt, "src/pkg/a.py", lines(20, "a").replace(" = ", " =  "))
        m = self.m()
        self.assertEqual(m.lines, 40)

    def test_a11_symlink_refused(self):
        if not hasattr(os, "symlink") or os.name == "nt":
            self.skipTest("symlinks need privileges on Windows")
        os.remove(os.path.join(self.r.wt, "src/pkg/a.py"))
        os.symlink("b.py", os.path.join(self.r.wt, "src/pkg/a.py"))
        self.assertIn("symlink", self.m().sentence())

    def test_a10_ineligible_paths_refused_by_name(self):
        for rel in ("pyproject.toml", ".github/workflows/ci.yml", "setup.py"):
            with self.subTest(rel=rel):
                write(self.r.wt, rel, "changed = 1\n")
                m = self.m(auth=("src/pkg/a.py", rel))
                self.assertIn(f"{rel}: ineligible", m.sentence())
                git(self.r.wt, "checkout", "-q", "--", rel)

    def test_a12_commits_before_emit_are_inside_the_diff(self):
        write(self.r.wt, "src/pkg/a.py", lines(320, "a"))
        self.r.commit("big")
        tree, base = self.tree_base()
        self.assertEqual(base, self.r.base)
        self.assertIs(SR.measure(tree, base, ["src/pkg/a.py"]).held, False)

    def test_a12_base_is_the_older_of_fork_point_and_merge_base(self):
        write(self.r.wt, "src/pkg/a.py", lines(21, "a"))
        self.r.commit("one")
        write(self.r.main, "docs/guide.md", "# moved\n")
        git(self.r.main, "commit", "-qam", "main moved")
        tree, base = self.tree_base()
        self.assertEqual(base, self.r.base)

    def test_a12_merging_main_in_does_not_move_the_base_past_the_fork_point(self):
        # The branch merges main after forking: the merge-base moves up to main's HEAD, the fork point
        # does not. The older of the two is the base, so the branch's own commits stay measured.
        write(self.r.wt, "src/pkg/a.py", lines(320, "a"))
        self.r.commit("big")
        write(self.r.main, "docs/guide.md", "# moved\n")
        git(self.r.main, "commit", "-qam", "main moved")
        git(self.r.wt, "merge", "-q", "--no-edit", git(self.r.main, "branch", "--show-current"))
        tree, base = self.tree_base()
        self.assertEqual(base, self.r.base)
        self.assertIs(SR.measure(tree, base, ["src/pkg/a.py"]).held, False)

    def test_digest_moves_with_the_diff(self):
        write(self.r.wt, "src/pkg/a.py", lines(21, "a"))
        d1 = self.m().digest
        write(self.r.wt, "src/pkg/a.py", lines(22, "a"))
        self.assertNotEqual(d1, self.m().digest)
        write(self.r.wt, "tests/test_new.py", "x\n")
        d3 = self.m().digest
        write(self.r.wt, "tests/test_new.py", "y\n")
        self.assertNotEqual(d3, self.m().digest)


class CrlfFiles(_Case):
    """A3 with CRLF (the design's W cell): a file stored with CRLF line endings, edited by one line
    and kept CRLF, is one changed line, not every line. Its fork point holds the CRLF blob."""

    def setUp(self):
        super().setUp()
        write(self.r.main, "src/pkg/crlf.py", lines(20, "w").replace("\n", "\r\n"))
        git(self.r.main, "add", "-A")
        git(self.r.main, "commit", "-qm", "a CRLF file")
        wt2 = os.path.join(self.r.tmp, "wt2")
        git(self.r.main, "worktree", "add", "-q", "-b", "feat2", wt2)
        self.r.wt = self.r.tree = wt2
        self.r.register()

    def test_a3_one_line_added_to_a_crlf_file_is_one_line(self):
        write(self.r.wt, "src/pkg/crlf.py", (lines(20, "w") + "y = 1\n").replace("\n", "\r\n"))
        tree, base = self.tree_base()
        m = SR.measure(tree, base, ["src/pkg/crlf.py"])
        self.assertIs(m.held, True, m.reasons)
        self.assertEqual((m.files, m.lines), (["src/pkg/crlf.py"], 1))


class RuleAttack(_Case):
    """The rule attack's findings (X1 evidence `x1-rule-attack.md`): what ships is HEAD, a line bound
    is also a size bound, and a path is judged as git spells it."""

    def setUp(self):
        super().setUp()
        self.r.register()

    def m(self, auth=("src/pkg/a.py",)):
        tree, base = self.tree_base()
        return SR.measure(tree, base, list(auth))

    def test_ra1_a_commit_reverted_in_the_working_tree_is_still_counted(self):
        write(self.r.wt, "src/pkg/a.py", lines(300, "a"))
        self.r.commit("big")
        git(self.r.wt, "checkout", "-q", self.r.base, "--", "src/pkg/a.py")
        m = self.m()
        self.assertIs(m.held, False, m.reasons)
        self.assertIn("lines changed", m.sentence())

    def test_ra2_one_long_line_is_refused_by_size(self):
        write(self.r.wt, "src/pkg/a.py", lines(20, "a") + "x = '" + "z" * 40000 + "'\n")
        m = self.m()
        self.assertIs(m.held, False, m.reasons)
        self.assertIn("bytes of diff", m.sentence())

    def test_ra3_a_backslash_name_at_the_root_is_not_under_tests(self):
        from mokata.test_roots import under
        self.assertFalse(under("tests\\x.py", ("tests",)))
        self.assertTrue(under("tests/x.py", ("tests",)))

    def test_ra4_the_digest_moves_with_head(self):
        write(self.r.wt, "src/pkg/a.py", lines(21, "a"))
        self.r.commit("one")
        d1 = self.m().digest
        git(self.r.wt, "commit", "-q", "--amend", "-m", "one, reworded")
        self.assertNotEqual(d1, self.m().digest)


class EnforcementPathsDerived(unittest.TestCase):
    """A10 (d): on this repo the GATES modules and gate_hook's imports are enforcement points."""

    def test_derived_on_mokata(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        got = SR.enforcement_paths(root)
        for rel in ("src/mokata/gate_hook.py", "src/mokata/hook_cli.py",
                    "src/mokata/govern/secrets.py", "src/mokata/govern/secrets_scan.py",
                    "src/mokata/git_control.py"):
            self.assertIn(rel, got)
        self.assertIn("(d)", SR.ineligible("src/mokata/gate_hook.py", got))

    def test_m3_a_split_never_blinds_the_set(self):
        """Fix round 1, M3 (SINGLE-PATH-GUARD): a gate module split by a pure move keeps its moved
        sources in the set: a sibling in its subpackage, and an `x_<part>` of a top-level one. The
        tree is planted, so the cell holds whatever the real package looks like next release."""
        r = Repo(linked=False)
        self.addCleanup(r.close)
        write(r.main, "src/mokata/govern/secrets_scan.py",
              "from mokata.govern.patterns import SIGS\nfrom mokata.state import X\n"
              "from .ignore_list import OK\n")
        write(r.main, "src/mokata/govern/patterns.py", "SIGS = 1\n")
        write(r.main, "src/mokata/govern/ignore_list.py", "OK = 1\n")
        write(r.main, "src/mokata/git_control.py", "from .git_control_rules import R\n")
        write(r.main, "src/mokata/git_control_rules.py", "R = 1\n")
        write(r.main, "src/mokata/state.py", "X = 1\n")
        got = SR.enforcement_paths(r.main)
        self.assertIn("src/mokata/govern/patterns.py", got)
        self.assertIn("src/mokata/govern/ignore_list.py", got)   # `from .x` inside the subpackage
        self.assertIn("src/mokata/git_control_rules.py", got)
        self.assertNotIn("src/mokata/state.py", got)   # a shared helper is not the gate's source

    def test_empty_on_another_repo(self):
        r = Repo(linked=False)
        self.addCleanup(r.close)
        self.assertEqual(SR.enforcement_paths(r.main), frozenset())


class EnforcementSetNeverShrinks(unittest.TestCase):
    """0.0.32 SPLIT r1, H1: a split must not blind the small-change route's rule (d). The set on the
    real tree is a superset of the frozen pre-split set, the human-act and Bash-lane modules are
    refused, and every module the hook runtime imports (lazily or not) is in it."""

    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def got(self):
        return SR.enforcement_paths(self.ROOT)

    def test_superset_of_the_frozen_pre_split_set(self):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "_enforcement_set_0031.txt"),
                  encoding="utf-8") as fh:
            frozen = [ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")]
        self.assertGreater(len(frozen), 80)
        got = self.got()
        # STRICT (r2, R1-M1): no path of the frozen set may leave it, not even for a sibling of its
        # split family. A sibling "carrying" its home let `ide/server.py` (the pairing, Host and Origin
        # guards) fall out of rule (d) unseen.
        self.assertEqual([], [rel for rel in frozen if rel not in got])

    def _frozen(self):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "_enforcement_set_0031.txt"),
                  encoding="utf-8") as fh:
            return [ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")]

    def test_a_split_family_enforces_as_one(self):
        """r2, R1-M1 (the class): every path of the frozen pre-split set, and EVERY member (home and
        siblings, from the family definition `_split_family` reads) of any family one of whose members
        is in the set, is refused with rule (d)."""
        import _split_family as F
        got = self.got()
        want = set(self._frozen())
        for home, sibs in F.families().items():
            fam = ["src/mokata/" + m for m in [home] + sibs]
            if any(m in got for m in fam):
                want.update(fam)
        self.assertTrue(any(m.startswith("src/mokata/ide/") for m in want))
        wrong = [(rel, SR.ineligible(rel, got)) for rel in sorted(want)
                 if SR.ineligible(rel, got) != "(d) a gate or hook enforcement point"]
        self.assertEqual([], wrong)
        for rel in ("src/mokata/ide/server.py", "src/mokata/ide/pairing.py", "src/mokata/ide/appstate.py",
                    "src/mokata/ide/web.py", "src/mokata/ide/serving.py"):
            self.assertEqual("(d) a gate or hook enforcement point", SR.ineligible(rel, got), rel)

    def test_the_src_family_derivation_matches_an_independent_read_of_the_shipped_tree(self):
        """`small_route.split_families` (the one derivation the gate and the guards share) against a
        second, independent read: every SHIPPED module's docstring, through `_support`'s corpus."""
        import ast
        fam, bad = {}, []
        src = os.path.join(_support.REPO, "src", "mokata")
        for rel, ab in _support.iter_files(src, _support.SHIPS):
            if not rel.endswith(".py"):
                continue
            with open(ab, encoding="utf-8") as fh:
                doc = ast.get_docstring(ast.parse(fh.read())) or ""
            if "Split out of" in doc and "0.0.32 SPLIT" in doc:
                m = SR.SPLIT_SENTENCE.search(doc)
                (fam.setdefault(m.group(1), []).append(rel) if m else bad.append(rel))
        self.assertEqual(({h: sorted(v) for h, v in fam.items()}, sorted(bad)), SR.split_families(self.ROOT))
        self.assertEqual(4, len(fam))

    def test_a_planted_family_member_brings_its_whole_family(self):
        """A runtime sibling imports ONE member of another split family (the shape that dropped
        `ide/server.py`): the home and every sibling of that family are in the set."""
        r = Repo(linked=False)
        self.addCleanup(r.close)
        S = "Split out of `{}` (0.0.32 SPLIT).\n"
        write(r.main, "src/mokata/hook_cli.py", "from .hook_prompt import p\n")
        write(r.main, "src/mokata/hook_prompt.py",
              '"""' + S.format("hook_cli.py") + '"""\ndef p():\n    from .ide.serving import LINE\n')
        write(r.main, "src/mokata/ide/__init__.py", "")
        write(r.main, "src/mokata/ide/server.py", "X = 1\n")
        write(r.main, "src/mokata/ide/serving.py", '"""' + S.format("ide/server.py") + '"""\nLINE = 1\n')
        write(r.main, "src/mokata/ide/web.py", '"""' + S.format("ide/server.py") + '"""\nW = 1\n')
        got = SR.enforcement_paths(r.main)
        for rel in ("src/mokata/hook_prompt.py", "src/mokata/ide/serving.py", "src/mokata/ide/server.py",
                    "src/mokata/ide/web.py"):
            self.assertIn(rel, got)

    def test_a_name_prefix_is_not_a_family(self):
        """r2, R1-L2: `hook_wiring` shares the `hook_` prefix but names no split home; the hook runtime
        imports it (so it is in the set), but ITS imports are not the runtime's."""
        r = Repo(linked=False)
        self.addCleanup(r.close)
        write(r.main, "src/mokata/hook_cli.py", "from .hook_wiring import w\n")
        write(r.main, "src/mokata/hook_wiring.py", "from .harness_x import h\nw = 1\n")
        write(r.main, "src/mokata/harness_x.py", "h = 1\n")
        got = SR.enforcement_paths(r.main)
        self.assertIn("src/mokata/hook_wiring.py", got)
        self.assertNotIn("src/mokata/harness_x.py", got)

    def test_human_acts_and_the_bash_lane_are_enforcement_points(self):
        got = self.got()
        for rel in ("src/mokata/human_acts.py", "src/mokata/human_acts_scan.py", "src/mokata/bash_lane.py"):
            with self.subTest(rel=rel):
                self.assertIn("(d) a gate or hook enforcement point", SR.ineligible(rel, got))

    def test_every_import_of_the_hook_runtime_is_in_the_set(self):
        import ast
        import _split_family as F
        got = self.got()
        members = ["hook_cli.py"] + [s for s in F.families().get("hook_cli.py", [])]
        self.assertGreater(len(members), 5)
        missing = []
        for rel in members:
            full = os.path.join(self.ROOT, "src", "mokata", rel)
            with open(full, "rb") as fh:
                mod = ast.parse(fh.read())
            for node in ast.walk(mod):
                if not (isinstance(node, ast.ImportFrom) and node.level == 1):
                    continue
                for n in ([node.module.split(".")[0]] if node.module else [a.name for a in node.names]):
                    cand = "src/mokata/" + n + ".py"
                    if os.path.isfile(os.path.join(self.ROOT, *cand.split("/"))) and cand not in got:
                        missing.append(f"{rel} imports {cand}")
        self.assertEqual([], missing)

    def test_a_planted_part_imported_in_the_from_x_import_form_is_followed(self):
        r = Repo(linked=False)
        self.addCleanup(r.close)
        write(r.main, "src/mokata/hook_cli.py", "from .hook_gate import gate\n")
        write(r.main, "src/mokata/hook_gate.py", '"""Split out of `hook_cli.py` (0.0.32 SPLIT)."""\n'
                                                 "def gate():\n    from .human_acts import act\n")
        write(r.main, "src/mokata/human_acts.py", "act = 1\n")
        got = SR.enforcement_paths(r.main)
        self.assertIn("src/mokata/human_acts.py", got)


if __name__ == "__main__":
    unittest.main()
