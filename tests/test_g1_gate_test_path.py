"""0.0.32 G1 (`GATE-TEST-PATH-NAME-PATTERN`): the write gate asks where a file IS, not what it is called.

Business rules:
  * The gate's "is this a test file" is ONE answer, `test_roots.is_test_file(root, path)`. When the
    repo has a test root (`settings.small_route.test_roots`, else a `tests/` directory), a file is a
    test iff it lies under one. A source file under `src/` named `test_ids.py`, `tools_spec.py`,
    `x_test.go` or `y.spec.ts` is IMPLEMENTATION and is policed (TDD, spec-scope) like any other.
  * A repo that declares no test root (no setting, no `tests/`) has its runner collect beside the
    code: the runners' default forms (`test_x.py`, `x_test.go`, `x.test.ts`, `__tests__/`) decide.
  * A path in a linked worktree is judged in ITS tree (relative to its own top), not the main
    checkout's.
  * `check_write` reads no name classifier: its source calls `is_test_file` and never
    `is_test_path` / `is_implementation_path` (the class control).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

import ast
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import _support  # noqa: F401
from _split_family import source_of_file
from mokata import gate_hook as G
from mokata import test_roots as TR
from mokata.config import Surface
from mokata.govern.resume import PipelineCheckpoint
from mokata.init import init_repo

MISNAMED = ("src/pkg/test_ids.py", "src/pkg/test_runs.py", "src/pkg/tools_spec.py",
            "src/pkg/merge_spec.py", "src/pkg/x_test.py", "src/testing/helper.py", "src/spec/thing.py",
            "src/pkg/thing_spec.rb")
#: Runners that collect BESIDE the code: these stay tests even when the repo has a `tests/` root.
COLOCATED = ("pkg/a/a_test.go", "web/src/y.spec.ts", "web/src/z.test.tsx", "web/src/__tests__/c.js")


def _repo(with_tests=True, roots=None):
    d = tempfile.mkdtemp(prefix="mokata-g1-tp-")
    init_repo(root=d, profile="standard", assume_yes=True, out=lambda *_a: None)
    if with_tests:
        os.makedirs(os.path.join(d, "tests"))
    if roots is not None:
        man = os.path.join(d, ".mokata", "manifest.json")
        with open(man, encoding="utf-8") as fh:
            data = json.load(fh)
        data.setdefault("settings", {}).setdefault("small_route", {})["test_roots"] = roots
        with open(man, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
    return d


class TheOneAnswer(unittest.TestCase):
    def setUp(self):
        self.d = _repo()
        self.addCleanup(shutil.rmtree, self.d, True)

    def test_a_test_name_outside_the_root_is_not_a_test(self):
        for rel in MISNAMED:
            with self.subTest(rel=rel):
                self.assertFalse(TR.is_test_file(self.d, os.path.join(self.d, rel)))
                self.assertFalse(TR.is_test_file(self.d, rel))

    def test_a_colocated_runner_form_stays_a_test(self):
        for rel in COLOCATED:
            with self.subTest(rel=rel):
                self.assertTrue(TR.is_test_file(self.d, os.path.join(self.d, rel)))

    def test_the_root_match_ignores_case_and_spelling(self):
        self.assertTrue(TR.is_test_file(self.d, os.path.join(self.d, "Tests", "test_a.py")))
        self.assertTrue(TR.is_test_file(os.path.realpath(self.d),
                                        os.path.join(self.d, "tests", "x.py")))

    def test_anything_under_the_root_is_a_test(self):
        for rel in ("tests/test_a.py", "tests/_support.py", "tests/sub/helpers.ts"):
            with self.subTest(rel=rel):
                self.assertTrue(TR.is_test_file(self.d, os.path.join(self.d, rel)))

    def test_a_configured_root_replaces_the_default(self):
        d = _repo(with_tests=True, roots=["qa"])
        self.addCleanup(shutil.rmtree, d, True)
        self.assertTrue(TR.is_test_file(d, os.path.join(d, "qa", "check.py")))
        self.assertFalse(TR.is_test_file(d, os.path.join(d, "tests", "test_a.py")))

    def test_a_repo_with_no_root_uses_the_runner_default_forms(self):
        d = _repo(with_tests=False)
        self.addCleanup(shutil.rmtree, d, True)
        for rel in ("src/test_a.py", "pkg/a_test.go", "web/b.test.ts", "web/__tests__/c.js",
                    "tests/conftest.py"):
            with self.subTest(rel=rel):
                self.assertTrue(TR.is_test_file(d, os.path.join(d, rel)))
        self.assertFalse(TR.is_test_file(d, os.path.join(d, "src", "app.py")))

    def test_a_linked_worktree_path_is_judged_in_its_own_tree(self):
        wt = os.path.join(self.d, ".claude", "worktrees", "w1")
        os.makedirs(os.path.join(wt, "src"))
        with open(os.path.join(wt, ".git"), "w", encoding="utf-8") as fh:
            fh.write("gitdir: /nowhere\n")
        os.makedirs(os.path.join(wt, "tests"))
        self.assertTrue(TR.is_test_file(self.d, os.path.join(wt, "tests", "test_x.py")))
        self.assertFalse(TR.is_test_file(self.d, os.path.join(wt, "src", "test_x.py")))


class TheGateBlocksMisnamedImplementation(unittest.TestCase):
    """A registered run with nothing approved: an implementation write is BLOCKED (phase gate), a
    test write is allowed. Before G1, every MISNAMED path was waved through as a test."""

    def setUp(self):
        self.d = _repo()
        self.addCleanup(shutil.rmtree, self.d, True)
        PipelineCheckpoint(Surface.load(self.d).state, "rG1").ensure_registered()
        env = mock.patch.dict(os.environ, {"MOKATA_SESSION_ID": "rG1"})
        env.start()
        self.addCleanup(env.stop)

    def test_misnamed_source_is_policed(self):
        for rel in MISNAMED:
            with self.subTest(rel=rel):
                out = G.check_write(self.d, os.path.join(self.d, rel))
                self.assertFalse(out.allowed, f"{rel} was waved through: {out.reason}")

    def test_a_file_under_the_root_is_still_writable(self):
        out = G.check_write(self.d, os.path.join(self.d, "tests", "test_new.py"))
        self.assertTrue(out.allowed)
        self.assertIn("test file", out.reason)


class CheckWriteReadsNoNameClassifier(unittest.TestCase):
    def test_check_write_calls_the_one_answer(self):
        src = source_of_file(G.__file__)
        tree = ast.parse(src)
        fn = next(n for n in ast.walk(tree)
                  if isinstance(n, ast.FunctionDef) and n.name == "check_write")
        called = {getattr(c.func, "id", getattr(c.func, "attr", ""))
                  for c in ast.walk(fn) if isinstance(c, ast.Call)}
        self.assertIn("is_test_file", called)
        self.assertNotIn("is_test_path", called)
        self.assertNotIn("is_implementation_path", called)


if __name__ == "__main__":
    unittest.main()
