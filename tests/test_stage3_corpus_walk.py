"""0.0.31 M0 `CORPUS-WALKS-READ-UNTRACKED` — one door, two corpora, two nets.

The visible rule: a test that reads this repo's own tree reads TRACKED or SHIPS through
`_support.iter_files` (or `corpus_snapshot`); a stray file, a gitignored file or a parked worktree
cannot move a verdict; any other enumeration of a path inside the repo, from test code, is red at
runtime (`_support`'s audit hook) and in source (`_corpus_sweep`).

§7i: once the tree holds no offender, a guard over the real tree passes whether or not it works, so
every rule is graded on PLANTED fixtures first — fixture repos for the door, planted test modules run
in-process for the runtime net, planted sources for the static net — and the real-tree cells carry
anti-vacuity floors.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import ast
import glob
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _support
import _corpus_sweep as cs
import _mirror_bookkeeping as mb
from _support import (NotACheckout, SHIPS, TRACKED, CorpusOutsideTheDoor, corpus_snapshot,
                      fixture_root, iter_files)

REPO = _support.REPO
#: A planted module's code claims to live here, so the net classifies its frames as test code.
PLANTED = os.path.join(REPO, "tests", "_m0_planted_probe.py")


def _git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _write(root, rel, text="x\n"):
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)
    return p


class _Tmp(unittest.TestCase):
    def tmp(self):
        d = os.path.realpath(tempfile.mkdtemp(prefix="mk-m0-"))
        self.addCleanup(shutil.rmtree, d, True)
        return d

    def repo(self):
        """A one-commit checkout: tracked.py, an ignored file, an untracked file."""
        d = self.tmp()
        _write(d, "tracked.py", "x = 1\n")
        _write(d, ".gitignore", "ignored.json\n")
        _git("init", "-q", cwd=d)
        _git("config", "user.email", "t@example.invalid", cwd=d)
        _git("config", "user.name", "t", cwd=d)
        _git("add", "-A", cwd=d)
        _git("commit", "-qm", "seed", cwd=d)
        _write(d, "ignored.json", "{}\n")
        _write(d, "untracked.py", "y = 2\n")
        return d


def _rels(root, corpus, repo=None, **kw):
    return sorted(r for r, _ab in iter_files(root, corpus, repo=repo or root, **kw))


# ───────────────────────────────────────────── cell 1: the two corpora of a planted checkout

class TheTwoCorpora(_Tmp):
    def test_untracked_ships_and_is_not_tracked_ignored_is_in_neither(self):
        d = self.repo()
        self.assertEqual([".gitignore", "tracked.py"], _rels(d, TRACKED))
        self.assertEqual([".gitignore", "tracked.py", "untracked.py"], _rels(d, SHIPS))

    def test_a_nested_clone_and_a_parked_worktree_are_in_neither(self):
        d = self.repo()
        _git("clone", "-q", d, os.path.join(d, "nested"), cwd=d)
        os.makedirs(os.path.join(d, ".claude", "worktrees"))
        wt = os.path.join(d, ".claude", "worktrees", "wt")
        _git("worktree", "add", "-q", "--detach", wt, "HEAD", cwd=d)
        self.assertTrue(os.path.isfile(os.path.join(wt, ".git")), "precondition: a .git FILE")
        self.assertTrue(os.path.isfile(os.path.join(d, "nested", "tracked.py")))
        for corpus in (TRACKED, SHIPS):
            with self.subTest(corpus=corpus):
                rels = _rels(d, corpus)
                self.assertFalse([r for r in rels if r.startswith(("nested/", ".claude/"))], rels)
                # git lists a nested checkout as ONE `dir/` entry; the corpus never carries it
                self.assertFalse([r for r in _support._corpus_rels(d, corpus) if r.endswith("/")])

    def test_a_linked_worktree_reads_its_own_index(self):
        d = self.repo()
        wt = os.path.join(self.tmp(), "wt")
        _git("worktree", "add", "-q", "--detach", wt, "HEAD", cwd=d)
        self.assertEqual([".gitignore", "tracked.py"], _rels(wt, TRACKED))

    def test_a_sub_root_is_answered_relative_to_itself(self):
        d = self.repo()
        _write(d, "pkg/a.py")
        _write(d, "pkg/sub/b.py")
        _git("add", "pkg", cwd=d)
        _git("commit", "-qm", "pkg", cwd=d)
        self.assertEqual(["a.py", "sub/b.py"],
                         sorted(r for r, _ in iter_files(os.path.join(d, "pkg"), TRACKED, repo=d)))

    def test_skip_dirs_matches_a_bare_name_and_a_prefix(self):
        d = self.repo()
        _write(d, "docs/build/note.md")
        _git("add", "docs", cwd=d)
        _git("commit", "-qm", "docs", cwd=d)
        self.assertEqual([".gitignore", "tracked.py"], _rels(d, TRACKED, skip_dirs={"build"}))
        self.assertEqual([".gitignore", "tracked.py"], _rels(d, TRACKED, skip_dirs={"docs/build"}))

    def test_a_tracked_but_deleted_path_is_dropped(self):
        d = self.repo()
        os.remove(os.path.join(d, "tracked.py"))
        self.assertEqual([".gitignore"], _rels(d, TRACKED))

    def test_an_unknown_corpus_is_refused(self):
        with self.assertRaises(ValueError):
            list(iter_files(REPO, "working-tree"))

    def test_the_listing_helpers_answer_from_the_corpus(self):
        d = self.repo()
        _write(d, "pkg/a.md")
        _write(d, "pkg/sub/b.md")
        _git("add", "pkg", cwd=d)
        _git("commit", "-qm", "pkg", cwd=d)
        _write(d, "pkg/stray.md")                      # untracked
        self.assertEqual(["a.md", "sub"], _support.listdir(os.path.join(d, "pkg"), TRACKED, repo=d))
        names = [p.name for p in _support.files(os.path.join(d, "pkg"), "*.md", TRACKED, repo=d)]
        self.assertEqual(["a.md", "b.md"], names)
        top = [p.name for p in _support.files(os.path.join(d, "pkg"), "*.md", SHIPS,
                                              recursive=False, repo=d)]
        self.assertEqual(["a.md", "stray.md"], top)


# ───────────────────────────────────────────── cell 2: SHIPS applies the sync's rsync rules

_SYNC = """#!/usr/bin/env bash
rsync -a --delete \\
  --exclude='.git' \\
  --include='.env.example' \\
  --exclude='.env*' \\
  --exclude='docs/build/' \\
  --exclude='/*.mp4' \\
  --exclude='build/' \\
  --exclude='*.pyc' \\
  --exclude='scripts/release.sh' \\
  "$SRC"/ "$DEST"/
"""
_SHAPES = {
    ".env.example": True,            # the include before the exclude
    ".env": False, "sub/.envrc": False,
    "docs/build/x.md": False,        # contains-slash, dir-only
    "deep/docs/build/y.md": False,   # unanchored with a slash: matches the END at any depth
    "docs/buildx.md": True,
    "top.mp4": False,                # anchored
    "docs/assets/demo.mp4": True,
    "build/out.txt": False, "pkg/build/out.txt": False,   # dir-only bare name, any depth
    "lib/build": True,               # dir-only never matches a FILE called build
    "mod.pyc": False, "a/mod.pyc": False,
    "scripts/release.sh": False, "scripts/release.sh.txt": True,
    "keep.py": True,
}


class ShipsAppliesTheSyncRules(_Tmp):
    def _planted(self):
        d = self.repo()
        _write(d, "scripts/sync-public.sh", _SYNC)
        for rel in _SHAPES:
            _write(d, rel)
        return d

    def test_every_rule_shape_is_applied(self):
        d = self._planted()
        ships = set(_rels(d, SHIPS))
        for rel, shipped in _SHAPES.items():
            with self.subTest(rel=rel):
                self.assertEqual(shipped, rel in ships)

    def test_the_rules_are_read_in_order_from_the_rsync_block(self):
        rules = mb.exclude_rules(_SYNC)
        self.assertEqual(("include", ".env.example"), rules[1])
        self.assertEqual(("exclude", ".env*"), rules[2])
        self.assertIsNone(mb.exclude_rules("echo no rsync here\n"))

    @unittest.skipUnless(os.name == "posix" and shutil.which("rsync"), "POSIX with rsync on PATH")
    def test_ships_equals_what_rsync_copies_from_the_same_rules(self):
        d = self._planted()
        rules = mb.exclude_rules(_SYNC)
        dest = self.tmp()
        args = ["--%s=%s" % (k, p) for k, p in rules]
        out = subprocess.run([shutil.which("rsync"), "-an", "--out-format=%n", *args, d + "/", dest + "/"],
                             capture_output=True, text=True, stdin=subprocess.DEVNULL, check=True,
                             cwd=fixture_root(d)).stdout
        copied = {line for line in out.splitlines() if line and not line.endswith("/")}
        copied -= {"ignored.json"}                    # the mirror's `git add -A` drops it
        self.assertEqual(copied, set(_rels(d, SHIPS)))


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SYNC_SH = os.path.join(ROOT, "scripts", "sync-public.sh")


@unittest.skipUnless(os.path.exists(SYNC_SH), "sync-public.sh is internal-only; absent on the mirror")
class TheRealSyncRules(unittest.TestCase):
    """The dev tree's own sync script parses into rules (on the mirror SHIPS applies none)."""

    def test_the_real_scripts_rules_are_parsed(self):
        with open(SYNC_SH, encoding="utf-8") as fh:
            rules = mb.exclude_rules(fh.read())
        self.assertGreaterEqual(len(rules), 20)
        self.assertIn(("exclude", "docs/build/"), rules)
        self.assertFalse([p for _k, p in rules if "$" in p])


# ───────────────────────────────────────────── cell 3: never a walk of a non-checkout

class NeverAWalk(_Tmp):
    def test_a_copy_without_git_refuses(self):
        d = self.tmp()
        _write(d, "a.py")
        with self.assertRaises(NotACheckout):
            list(iter_files(d, TRACKED, repo=d))

    def test_a_dir_without_git_under_a_parent_repo_refuses(self):
        d = self.repo()
        plain = os.path.join(d, "plain")
        _write(plain, "x.py")
        with self.assertRaises(NotACheckout):
            list(iter_files(plain, TRACKED, repo=plain))

    def test_a_non_checkout_refuses_through_the_fixture_reader_too(self):
        d = self.tmp()
        with self.assertRaises(NotACheckout):
            list(_support.iter_tracked_files(d))


# ───────────────────────────────────────────── cell 4: the cache cannot be poisoned

class TheCache(unittest.TestCase):
    def setUp(self):
        saved = dict(_support._CORPUS_CACHE)
        _support._CORPUS_CACHE.clear()
        self.addCleanup(lambda: (_support._CORPUS_CACHE.clear(), _support._CORPUS_CACHE.update(saved)))

    def test_two_calls_one_git_spawn(self):
        calls = []
        real = _support._door_git

        def counting(repo, *args):
            calls.append(args[0])
            return real(repo, *args)
        with mock.patch.object(_support, "_door_git", counting):
            # TRACKED: a cell of the door's own cache; either corpus would do.
            a = list(iter_files(REPO, TRACKED))
            # TRACKED: the same cache key, from a sub-root.
            b = list(iter_files(os.path.join(REPO, "tests"), TRACKED))
        self.assertEqual(1, calls.count("ls-files"), calls)
        self.assertTrue(a and b)

    def test_a_patched_subprocess_cannot_feed_the_door(self):
        fake = mock.Mock(side_effect=AssertionError("the door used a patched subprocess"))
        with mock.patch("subprocess.run", fake), mock.patch("subprocess.Popen", fake):
            # TRACKED: a cell of the door's own cache; either corpus would do.
            rels = [r for r, _ in iter_files(REPO, TRACKED)]
        self.assertIn("tests/_support.py", rels)

    def test_a_failed_git_is_not_cached(self):
        def failing(repo, *args):
            return 128, b"", b"fatal: planted"
        with mock.patch.object(_support, "_door_git", failing):
            with self.assertRaises(NotACheckout):
                list(iter_files(REPO, TRACKED))  # TRACKED: a cell of the door's own cache
        self.assertEqual({}, _support._CORPUS_CACHE)
        self.assertTrue(list(iter_files(REPO, TRACKED)))  # TRACKED: the same cell

    def test_a_fixture_repo_is_never_cached(self):
        d = os.path.realpath(tempfile.mkdtemp(prefix="mk-m0-"))
        self.addCleanup(shutil.rmtree, d, True)
        _git("init", "-q", cwd=d)
        _write(d, "a.py")
        self.assertEqual(["a.py"], sorted(r for r, _ in iter_files(d, SHIPS, repo=d)))
        _write(d, "b.py")
        self.assertEqual(["a.py", "b.py"], sorted(r for r, _ in iter_files(d, SHIPS, repo=d)))
        self.assertEqual({}, _support._CORPUS_CACHE)


# ───────────────────────────────────────────── cell 5: the runtime net, planted in-process

_REDS = {
    "os.walk": "list(os.walk(ROOT))",
    "from os import walk": "from os import walk\nlist(walk(ROOT))",
    "import os as _o": "import os as _o\n_o.listdir(ROOT)",
    "os.fwalk": "next(os.fwalk(ROOT))" if hasattr(os, "fwalk") else None,
    "Path.walk": "next(pathlib.Path(ROOT).walk())" if hasattr(pathlib.Path, "walk") else None,
    "iterdir": "list(pathlib.Path(ROOT).iterdir())",
    "rglob": "next(pathlib.Path(ROOT, 'tests').rglob('*.py'))",
    "glob": "glob.glob(os.path.join(ROOT, '*'))",
    "copytree": "shutil.copytree(os.path.join(ROOT, 'assets'), os.path.join(TMP, 'copy'))",
    "listdir of the cwd": "os.listdir()",
    "grep -r": "subprocess.run(['grep', '-rl', 'zz-m0-zz', 'assets'], cwd=ROOT, capture_output=True)",
    "computed argv": "tool = ''.join(['g', 'rep'])\nsubprocess.run([tool, '-r' + 'l', 'zz', 'assets'], cwd=ROOT, capture_output=True)",
    "shell pipeline": "subprocess.run('echo x | grep -rl zz assets', shell=True, cwd=ROOT, capture_output=True)",
    "git ls-files --others": "subprocess.run(['git', 'ls-files', '--others'], cwd=ROOT, capture_output=True)",
    "a scripts/ helper": "HELPER(ROOT)",
    "a door-like name elsewhere": "def iter_files(root):\n    return os.listdir(root)\niter_files(ROOT)",
}
_GREENS = {
    "a mkdtemp": "os.listdir(TMP)\nlist(os.walk(TMP))",
    "a mkdtemp inside the repo": "d = tempfile.mkdtemp(dir=os.path.join(ROOT, 'tests'))\ntry:\n    os.listdir(d)\nfinally:\n    shutil.rmtree(d)",
    "/dev/fd": "os.listdir('/dev/fd')" if os.path.isdir("/dev/fd") else None,
    "/proc": "os.listdir('/proc')" if os.path.isdir("/proc") else None,
    "the door": "list(S.iter_files(ROOT, S.SHIPS))\nS.listdir(ROOT)\nS.files(ROOT, '*.md')",
    "corpus_snapshot": "list(os.walk(S.corpus_snapshot(S.TRACKED)))",
    "an import": "import importlib, sys\nsys.path_importer_cache.clear()\ntry:\n    importlib.import_module('_m0_no_such_module')\nexcept ImportError:\n    pass",
    "rmtree of a repo-located temp dir": "d = os.path.join(ROOT, 'tests', '.m0-rmtree-probe')\nos.makedirs(os.path.join(d, 'a'))\nshutil.rmtree(d)",
    "grep -r on a fixture": "subprocess.run(['grep', '-rl', 'zz', TMP], cwd=ROOT, capture_output=True)",
    "git status": "subprocess.run(['git', 'status', '--short'], cwd=ROOT, capture_output=True)",
}
#: A planted `scripts/` module: its frame is the innermost repo frame, and scripts/ is policed.
_SCRIPTS_HELPER = os.path.join(REPO, "scripts", "_m0_planted_helper.py")


def _helper():
    g = {"os": os}
    exec(compile("def walk_all(root):\n    return [f for _d, _s, fs in os.walk(root) for f in fs]\n",
                 _SCRIPTS_HELPER, "exec"), g)
    return g["walk_all"]


class TheRuntimeNet(unittest.TestCase):
    def setUp(self):
        self.tmpd = os.path.realpath(tempfile.mkdtemp(prefix="mk-m0-net-"))
        self.addCleanup(shutil.rmtree, self.tmpd, True)
        os.makedirs(os.path.join(self.tmpd, "sub"))
        self.latched = len(_support.CORPUS_LATCH)
        self.addCleanup(self._unlatch)

    def _unlatch(self):
        # the planted reds are this test's SUBJECT, not its violation
        del _support.CORPUS_LATCH[self.latched:]

    def _run(self, src):
        g = {"os": os, "glob": glob, "pathlib": pathlib, "shutil": shutil, "subprocess": subprocess,
             "tempfile": tempfile, "S": _support, "ROOT": REPO, "TMP": self.tmpd, "HELPER": _helper()}
        exec(compile(src, PLANTED, "exec"), g)

    def test_every_shape_is_red(self):
        for label, src in _REDS.items():
            if src is None:
                continue
            with self.subTest(shape=label):
                before = len(_support.CORPUS_LATCH)
                with self.assertRaises(CorpusOutsideTheDoor):
                    self._run(src)
                self.assertGreater(len(_support.CORPUS_LATCH), before, "red but not latched")

    def test_the_legal_forms_are_green(self):
        for label, src in _GREENS.items():
            if src is None:
                continue
            with self.subTest(form=label):
                before = len(_support.CORPUS_LATCH)
                self._run(src)
                self.assertEqual(before, len(_support.CORPUS_LATCH), _support.CORPUS_LATCH[before:])

    def test_a_swallowed_raise_is_still_latched_and_fails_the_test(self):
        """`os.walk` eats the OSError family and a test may catch Exception: the latch still holds
        the violation, and the run wrapper fails the test that caused it."""
        planted = "try:\n    list(os.walk(ROOT))\nexcept Exception:\n    pass\n"

        class Swallower(unittest.TestCase):
            def test_it(inner):
                exec(compile(planted, PLANTED, "exec"), {"os": os, "ROOT": REPO})
        result = unittest.TestResult()
        Swallower("test_it").run(result)
        self.assertEqual(1, len(result.failures), result.errors)
        self.assertIn("outside the door", result.failures[0][1])

    def test_the_import_system_exempts_only_frames_inner_to_the_test(self):
        """A module whose TOP LEVEL walks the repo is red when it is imported: the import frames are
        OUTER to the walking frame, so they cannot exempt it (only frames between the event and the
        innermost repo frame are judged)."""
        walker = compile("import os\nos.listdir(ROOT)\n", PLANTED, "exec")
        importer = "import importlib._bootstrap as b\nb._call_with_frames_removed(exec, CODE, {'ROOT': ROOT})\n"
        with self.assertRaises(CorpusOutsideTheDoor):
            exec(compile(importer, PLANTED, "exec"), {"CODE": walker, "ROOT": REPO})

    def test_the_hook_returns_at_once_for_an_unpoliced_event(self):
        """D17: every event the net does not police returns on its first comparison."""
        tree = ast.parse(open(_support.__file__, encoding="utf-8").read())
        fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_audit")
        first = fn.body[0]
        self.assertIsInstance(first, ast.If)
        self.assertEqual("event not in _POLICED", ast.unparse(first.test))
        self.assertIsInstance(first.body[0], ast.Return)

    def test_there_is_no_switch(self):
        """D17: nothing in the environment turns enforcement off."""
        src = open(_support.__file__, encoding="utf-8").read()
        start = src.index("# --- the runtime net")
        end = src.index("# --- H-1a")
        self.assertNotIn("environ", src[start:end])


# ───────────────────────────────────────────── cell 6: the static net

_ROOT_LINE = "import os\nROOT = os.path.dirname(os.path.abspath(__file__))\n"
_STATIC_REDS = {
    "os.walk": _ROOT_LINE + "def f():\n    return list(os.walk(ROOT))\n",
    "from os import walk": _ROOT_LINE + "from os import walk\ndef f():\n    return list(walk(ROOT))\n",
    "import os as _o": _ROOT_LINE + "import os as _o\ndef f():\n    return _o.listdir(ROOT)\n",
    "from glob import glob": _ROOT_LINE + "from glob import glob\ndef f():\n    return glob(ROOT + '/*')\n",
    "os.fwalk": _ROOT_LINE + "def f():\n    return list(os.fwalk(ROOT))\n",
    "Path.walk": "from pathlib import Path\nROOT = Path(__file__).resolve().parents[1]\ndef f():\n    return list(ROOT.walk())\n",
    "copytree": _ROOT_LINE + "import shutil\ndef f(d):\n    shutil.copytree(ROOT, d)\n",
    "rglob through .resolve().parents": "from pathlib import Path\nSRC = Path(__file__).resolve().parents[1] / 'src'\ndef f():\n    return list(SRC.rglob('*.py'))\n",
    "a name imported from _support": "from _support import REPO\nimport os\ndef f():\n    return os.listdir(REPO)\n",
    "grep -r with no cwd": "import subprocess\ndef f():\n    subprocess.run(['grep', '-rl', 'x', '.'])\n",
    "a helper parameter (UNRESOLVED)": "import os\ndef f(root):\n    return os.listdir(root)\n",
    "a door-like name elsewhere": "import os\ndef iter_files(root):\n    return os.listdir(root)\n",
}
_STATIC_GREENS = {
    "a mkdtemp": "import os, tempfile\ndef f():\n    return os.listdir(tempfile.mkdtemp())\n",
    "fixture_root": "import os\nfrom _support import fixture_root\ndef f(root):\n    return os.listdir(fixture_root(root))\n",
    "a system literal": "import os\ndef f():\n    return os.listdir('/proc')\n",
    "the door": "import _support\ndef f():\n    return list(_support.iter_files(_support.REPO, _support.SHIPS))\n",
    "corpus_snapshot": "import os, _support\ndef f():\n    return list(os.walk(_support.corpus_snapshot(_support.TRACKED)))\n",
    "the syntax tree": "import ast\ndef f(t):\n    return list(ast.walk(t))\n",
}


class TheStaticNet(unittest.TestCase):
    def test_every_shape_is_red(self):
        for label, src in _STATIC_REDS.items():
            with self.subTest(shape=label):
                self.assertEqual(1, len(cs.offenders({"m.py": src})), cs.render(cs.sweep({"m.py": src})))

    def test_the_legal_forms_are_green(self):
        for label, src in _STATIC_GREENS.items():
            with self.subTest(form=label):
                self.assertEqual([], cs.offenders({"m.py": src}), cs.render(cs.sweep({"m.py": src})))

    def test_the_door_is_identity_not_a_name(self):
        src = "import os\ndef iter_files(root):\n    return os.listdir(root)\n"
        self.assertEqual([], cs.offenders({cs.DOOR_MODULE: src}))
        self.assertEqual(1, len(cs.offenders({"_support_like.py": src})))

    def test_a_system_literal_and_a_fixture_keep_their_own_anchors(self):
        by = cs.by_anchor({"m.py": _STATIC_GREENS["a system literal"],
                           "n.py": _STATIC_GREENS["a mkdtemp"]})
        self.assertEqual(1, len(by[cs.SYSTEM_ANCHORED]))
        self.assertEqual(1, len(by[cs.FIXTURE_ANCHORED]))

    def test_a_self_referential_assignment_terminates(self):
        src = "import os\npath = 'a'\npath = os.path.join(path, 'b')\ndef f():\n    return os.listdir(path)\n"
        self.assertEqual([cs.UNRESOLVED], [s.anchor for s in cs.sweep({"m.py": src})])

    def test_fixture_root_raises_inside_the_repo(self):
        with self.assertRaises(_support.FixtureInsideTheRepo):
            fixture_root(os.path.join(REPO, "tests"))
        sibling = REPO + "-m0-sibling"
        self.assertEqual(sibling, fixture_root(sibling))

    def test_an_untracked_test_module_is_swept(self):
        """M4: unittest runs an untracked `test_*.py` from disk, so the control must read it. The
        corpus is SHIPS, which carries an untracked, not-ignored module."""
        d = os.path.realpath(tempfile.mkdtemp(prefix="mk-m0-"))
        self.addCleanup(shutil.rmtree, d, True)
        _git("init", "-q", cwd=d)
        _write(d, "tests/test_new.py", _ROOT_LINE + "def f():\n    return list(os.walk(ROOT))\n")
        corpus = {rel: open(p, encoding="utf-8").read()
                  for rel, p in iter_files(os.path.join(d, "tests"), SHIPS, repo=d)}
        self.assertEqual(["test_new.py"], sorted(corpus))
        self.assertEqual(1, len(cs.offenders(corpus)))


# ───────────────────────────────────────────── cell 6b: which corpus a door call reads

_DOOR_LINE = "import _support\nfrom _support import TRACKED, SHIPS, files\nROOT = _support.REPO\n"
_TRACKED_REDS = {
    "TRACKED spelled, no reason": _DOOR_LINE + "def f():\n    return list(_support.iter_files(ROOT, _support.TRACKED))\n",
    "TRACKED by omission": _DOOR_LINE + "def f():\n    return _support.files(ROOT, '*.py')\n",
    "TRACKED by keyword, imported name": _DOOR_LINE + "def f():\n    return files(ROOT, '*.py', corpus=TRACKED)\n",
    "listdir by omission": _DOOR_LINE + "def f():\n    return _support.listdir(ROOT)\n",
    "a TRACKED snapshot": _DOOR_LINE + "def f():\n    return _support.corpus_snapshot(_support.TRACKED)\n",
    "the literal 'tracked'": _DOOR_LINE + "def f():\n    return _support.listdir(ROOT, 'tracked')\n",
    "a reason in a docstring is prose": _DOOR_LINE + "def f():\n    '''TRACKED: internal'''\n    return _support.listdir(ROOT)\n",
    "an empty reason": _DOOR_LINE + "def f():\n    # TRACKED:\n    return _support.listdir(ROOT)\n",
    "a reason two statements up": _DOOR_LINE + "def f():\n    # TRACKED: internal\n    x = 1\n    return _support.listdir(ROOT)\n",
    "prose arguing against TRACKED": _DOOR_LINE + "def f():\n    # SHIPS, not TRACKED: an untracked file must be caught.\n    return _support.listdir(ROOT)\n",
    "an unresolved root":"import _support\ndef f(root):\n    return _support.listdir(root, _support.TRACKED)\n",
}
_TRACKED_GREENS = {
    "SHIPS": _DOOR_LINE + "def f():\n    return _support.listdir(ROOT, _support.SHIPS)\n",
    "SHIPS by keyword": _DOOR_LINE + "def f():\n    return files(ROOT, '*.py', corpus=SHIPS)\n",
    "a reason above": _DOOR_LINE + "def f():\n    # TRACKED: docs/build is internal; SHIPS drops it.\n    return _support.listdir(ROOT)\n",
    "a reason above a multi-line statement": _DOOR_LINE + "def f():\n    # first line\n    # TRACKED: internal.\n    return sorted(\n        _support.listdir(ROOT))\n",
    "a trailing reason": _DOOR_LINE + "def f():\n    return _support.corpus_snapshot(_support.TRACKED)  # TRACKED: release.sh is internal\n",
    "a fixture root": "import _support, tempfile\ndef f():\n    return _support.listdir(tempfile.mkdtemp())\n",
    "a caller-supplied corpus": _DOOR_LINE + "def f(corpus):\n    return _support.listdir(ROOT, corpus)\n",
    "a module's own iter_files": "ROOT = '.'\ndef iter_files(root):\n    return []\ndef f():\n    return iter_files(ROOT)\n",
}


class TheCorpusChoice(unittest.TestCase):
    """A door read of this repo that picks TRACKED says why at the site; SHIPS needs no reason."""

    def test_every_unreasoned_tracked_shape_is_red(self):
        for label, src in _TRACKED_REDS.items():
            with self.subTest(shape=label):
                self.assertEqual(1, len(cs.unreasoned_tracked({"m.py": src})), label)

    def test_the_reasoned_and_the_ships_forms_are_green(self):
        for label, src in _TRACKED_GREENS.items():
            with self.subTest(form=label):
                self.assertEqual([], cs.unreasoned_tracked({"m.py": src}),
                                 cs.render(cs.unreasoned_tracked({"m.py": src})))

    def test_the_door_itself_is_not_asked(self):
        self.assertEqual([], cs.unreasoned_tracked({cs.DOOR_MODULE: _TRACKED_REDS["TRACKED by omission"]}))


# ───────────────────────────────────────────── cell 7: the real tree

class TheRealTree(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = cs.read_corpus(os.path.join(REPO, "tests"), recursive=True)

    def test_no_test_reads_the_repo_outside_the_door(self):
        bad = cs.offenders(self.corpus)
        self.assertEqual([], bad, "repo-tree reads outside the door (convert to "
                         "`_support.iter_files`/`files`/`listdir`/`corpus_snapshot`, or wrap a "
                         "fixture root in `fixture_root`):\n" + cs.render(bad))

    def test_every_tracked_read_of_the_repo_says_why(self):
        bad = cs.unreasoned_tracked(self.corpus)
        self.assertEqual([], bad, "door reads of this repo that pick TRACKED with no `# TRACKED: "
                         "<reason>` on the statement (use SHIPS, which carries an uncommitted file, "
                         "unless the files are internal or the question is the index):\n"
                         + cs.render(bad))

    def test_the_sweep_is_not_vacuous(self):
        by = cs.by_anchor(self.corpus)
        self.assertGreater(len(self.corpus), 400, "the corpus did not load")
        self.assertGreater(len(by[cs.FIXTURE_ANCHORED]), 30, "the fixture population collapsed")
        self.assertTrue(by[cs.SYSTEM_ANCHORED], "no system read found: the SYSTEM anchor is not running")
        doors = [s for s in cs.sweep(self.corpus) if s.verdict == cs.DOOR]
        self.assertGreater(len(doors), 30, "the door is barely used: the sweep is not seeing it")

    def test_no_gitignored_python_under_tests(self):
        """The control's corpus is SHIPS ∩ tests/*.py; that equals what the runner loads only when no
        `.py` under tests/ is gitignored (an ignored module runs from disk and ships nowhere)."""
        # `git status` names the ignored paths (`!!`) without this test enumerating the tree itself
        out = subprocess.run(["git", "-C", REPO, "status", "--porcelain", "--ignored=matching",
                              "--untracked-files=all", "--", "tests"], capture_output=True, text=True,
                             stdin=subprocess.DEVNULL, check=True).stdout.splitlines()
        ignored = [line[3:] for line in out if line.startswith("!! ")]
        self.assertEqual([], [p for p in ignored if p.endswith(".py")])


if __name__ == "__main__":
    unittest.main()
