"""0.0.32 CQL — no file mokata creates is born with group or world bits from a literal mode
(CodeQL `py/overly-permissive-file`, alerts #2842 #3694 #4318 #4319 #5261 #5262).

Two halves:
  * THE CLASS: every `os.open` / `os.chmod` / `os.fchmod` / `os.lchmod` in shipped `src/` is found through the
    corpus door, and any integer literal that reaches its mode — directly, as `mode=`, or through a name bound to
    a literal in the same function or at module level — has no group or world bit. That is CodeQL's predicate
    (and stricter: `fchmod`/`lchmod` too), so a new sibling reds here before a scan sees it.
  * THE BEHAVIOUR of each fixed site: crg_build's lock and records are owner-only; git's `index.lock` is born
    owner-only and the index keeps the mode it had; a user-facing write (human_acts, a plain SafeDir) gives a new
    file what a plain `open()` would (0o666 minus the umask), with the umask applied in code by one door.
"""
import ast
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock

import _support  # first: puts this tree's src/ on the path
import _hermetic_git

from mokata import filemode
from mokata import human_acts as H
from mokata import merge_lock as ML
from mokata.explain import safedir as SD
from mokata.knowledge import crg_build as CB

SRC = os.path.join(_support.REPO, "src")
POSIX = os.name != "nt"
MODE_CALLS = {"open": 2, "chmod": 1, "fchmod": 1, "lchmod": 1}   # os.<fn> -> positional index of `mode`


def _mode_of(path):
    return os.stat(path).st_mode & 0o777


def _literal_ints(node):
    """Integer literals the expression IS (a bare literal, or a conditional choosing between them)."""
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return [node.value]
    if isinstance(node, ast.IfExp):
        return _literal_ints(node.body) + _literal_ints(node.orelse)
    return []


def _bindings(scope):
    """name -> integer literals bound to it by a plain assignment directly in `scope`."""
    out = {}
    for node in ast.walk(scope):
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    out.setdefault(t.id, []).extend(_literal_ints(node.value))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value:
            out.setdefault(node.target.id, []).extend(_literal_ints(node.value))
    return out


def permissive_literal_modes(source, rel="<src>"):
    """[(rel, line, call, mode)] for every literal mode with a group or world bit in `source`."""
    tree = ast.parse(source)
    module_names = _bindings(tree)
    parent = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parent[child] = node
    os_names, fn_names = {"os"}, {}
    for node in ast.walk(tree):                  # `import os as _os`, `from os import open as _open`
        if isinstance(node, ast.Import):
            os_names |= {a.asname or a.name for a in node.names if a.name == "os"}
        elif isinstance(node, ast.ImportFrom) and node.module == "os":
            fn_names.update({a.asname or a.name: a.name for a in node.names if a.name in MODE_CALLS})
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in os_names \
                and f.attr in MODE_CALLS:
            fn = f.attr
        elif isinstance(f, ast.Name) and f.id in fn_names:
            fn = fn_names[f.id]
        else:
            continue
        idx = MODE_CALLS[fn]
        arg = node.args[idx] if len(node.args) > idx else next(
            (k.value for k in node.keywords if k.arg == "mode"), None)
        if arg is None:
            continue
        values = _literal_ints(arg)
        if isinstance(arg, ast.Name):
            scope = node
            while scope in parent and not isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
                scope = parent[scope]
            local = _bindings(scope) if scope is not node else {}
            values = local.get(arg.id) or module_names.get(arg.id, [])
        for v in values:
            if v & 0o077:
                found.append((rel, node.lineno, f"os.{fn}", oct(v)))
    return found


class TheClassIsControlled(unittest.TestCase):
    """Every literal mode in shipped code is owner-only."""

    def test_no_shipped_os_open_or_chmod_gives_a_literal_group_or_world_bit(self):
        seen, bad = 0, []
        for rel, path in _support.iter_files(SRC, _support.SHIPS):
            if not rel.endswith(".py"):
                continue
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
            seen += 1
            bad += permissive_literal_modes(src, rel)
        self.assertGreater(seen, 400, "the corpus door handed over too few modules to mean anything")
        self.assertEqual([], bad, "a file born with group/world bits from a literal mode")

    def test_the_detector_sees_every_shape_the_class_takes(self):
        # One planted sibling per shape: direct, keyword, local name, module constant, conditional, chmod.
        cases = {
            "def f(p):\n    os.open(p, 0, 0o644)\n": 1,
            "def f(p):\n    os.open(p, 0, mode=0o666)\n": 1,
            "def f(p):\n    m = 0o640\n    os.open(p, 0, m)\n": 1,
            "M = 0o604\ndef f(p):\n    os.open(p, 0, M)\n": 1,
            "def f(p, x):\n    os.open(p, 0, 0o600 if x else 0o660)\n": 1,
            "def f(p):\n    os.chmod(p, 0o755)\n": 1,
            "def f(fd):\n    os.fchmod(fd, 0o644)\n": 1,
            "import os as _o\ndef f(p):\n    _o.open(p, 0, 0o644)\n": 1,
            "from os import chmod as ch\ndef f(p):\n    ch(p, 0o644)\n": 1,
            "def f(p):\n    os.open(p, 0, 0o600)\n    os.chmod(p, 0o700)\n": 0,
            "def f(p, st):\n    os.open(p, 0, st.st_mode & 0o777)\n": 0,
            "def f(p):\n    os.open(p, 0)\n": 0,
        }
        for src, n in cases.items():
            with self.subTest(src=src):
                self.assertEqual(n, len(permissive_literal_modes(src)))


def _current_umask():
    m = os.umask(0o077)          # the test process's own read; the door never does this at a write
    os.umask(m)
    return m


class OneDoorAppliesTheUmask(unittest.TestCase):
    """`filemode.plain_mode()` is what a plain `open()` gives; reading it never touches the umask."""

    @unittest.skipUnless(POSIX, "POSIX umask; Windows has no mode bits beyond read-only")
    def test_it_is_what_a_plain_open_gives_in_this_process(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "plain")
            with open(p, "w", encoding="utf-8"):
                pass
            self.assertEqual(_mode_of(p), filemode.plain_mode())
            self.assertEqual(0o666 & ~_current_umask(), filemode.plain_mode())
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_a_write_never_reads_or_sets_the_umask(self):
        d = tempfile.mkdtemp()
        try:
            with mock.patch.object(os, "umask", side_effect=AssertionError("umask touched at a write")):
                filemode.plain_mode()
                H.write_caller_path(os.path.join(d, "a.txt"), b"x", root=d)
                sd = SD.open_chain(d, ["q"])
                try:
                    sd.write("p.html", b"x")
                finally:
                    sd.close()
        finally:
            shutil.rmtree(d, ignore_errors=True)


class CrgBuildLockIsOwnerOnly(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.old = os.umask(0o022) if POSIX else None

    def tearDown(self):
        if POSIX:
            os.umask(self.old)
        shutil.rmtree(self.root, ignore_errors=True)

    def test_the_lock_is_born_owner_only_and_stays_so_when_its_holder_is_rewritten(self):
        self.assertTrue(CB._acquire(self.root, os.getpid(), 1.0))
        path = CB._lock_path(self.root)
        self.assertTrue(os.path.isfile(path))
        if POSIX:
            self.assertEqual(0o600, _mode_of(path))
        CB._set_holder(self.root, os.getpid(), 2.0)        # a live holder
        if POSIX:
            self.assertEqual(0o600, _mode_of(path), "the holder rewrite widened the lock")
        self.assertFalse(CB._acquire(self.root, os.getpid(), 3.0), "a held lock was taken twice")
        CB._release(self.root)
        self.assertFalse(os.path.exists(path))

    @unittest.skipUnless(POSIX and os.geteuid() != 0, "needs a lock this user cannot read (not root)")
    def test_a_lock_we_cannot_read_is_another_users_build_and_is_never_reaped(self):
        self.assertTrue(CB._acquire(self.root, os.getpid(), 1.0))
        path = CB._lock_path(self.root)
        os.chmod(path, 0o000)
        try:
            held = CB._lock_holder(self.root, time.time() + 60)   # long past the 10 s grace
            self.assertIsNotNone(held)
            self.assertTrue(os.path.exists(path), "an unreadable lock was reaped")
        finally:
            os.chmod(path, 0o600)
            CB._release(self.root)


def _git(cwd, *args):
    return subprocess.run(["git", "-C", cwd, *args], check=True, capture_output=True,
                          env=_hermetic_git.git_env(), stdin=subprocess.DEVNULL)


class IndexLockKeepsTheIndexMode(unittest.TestCase):

    def setUp(self):
        self.repo = tempfile.mkdtemp()
        self.old = os.umask(0o022) if POSIX else None
        _git(self.repo, "init", "-q")
        with open(os.path.join(self.repo, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("a\n")
        _git(self.repo, "add", "a.txt")
        self.gitdir = os.path.join(self.repo, ".git")
        self.index = os.path.join(self.gitdir, "index")
        self.temp_index = os.path.join(self.repo, "temp-index")
        shutil.copyfile(self.index, self.temp_index)

    def tearDown(self):
        if POSIX:
            os.umask(self.old)
        shutil.rmtree(self.repo, ignore_errors=True)

    def test_the_lock_is_born_owner_only(self):
        lock = ML.IndexLock(self.gitdir, "m-1").acquire()
        try:
            if POSIX:
                self.assertEqual(0o600, _mode_of(ML.lock_path(self.gitdir)))
        finally:
            lock.release()

    def test_a_committed_index_keeps_the_mode_the_index_had(self):
        for want in ((0o644, 0o640, 0o600) if POSIX else (None,)):
            with self.subTest(mode=want):
                if want is not None:
                    os.chmod(self.index, want)
                lock = ML.IndexLock(self.gitdir, "m-2").acquire()
                lock.commit_index(self.temp_index)
                self.assertFalse(os.path.exists(ML.lock_path(self.gitdir)))
                if want is not None:
                    self.assertEqual(want, _mode_of(self.index))
                _git(self.repo, "status", "--porcelain")          # git still reads the index

    def test_with_no_index_before_it_the_new_index_is_owner_only(self):
        os.unlink(self.index)
        lock = ML.IndexLock(self.gitdir, "m-3").acquire()
        lock.commit_index(self.temp_index)
        if POSIX:
            self.assertEqual(0o600, _mode_of(self.index))
        _git(self.repo, "status", "--porcelain")


class UserFacingWritesKeepThePlainContract(unittest.TestCase):
    """A new file is what `open()` would make (through the door); an existing one keeps its mode (human_acts)."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        p = mock.patch.object(filemode, "UMASK", 0o027)      # the umask the door read at import
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_human_acts_new_file_follows_the_umask_existing_keeps_its_mode(self):
        new = os.path.join(self.d, "new.txt")
        H.write_caller_path(new, b"x", root=self.d)
        with open(new, "rb") as fh:
            self.assertEqual(b"x", fh.read())
        if POSIX:
            self.assertEqual(0o640, _mode_of(new))
            old = os.path.join(self.d, "old.txt")
            with open(old, "w", encoding="utf-8") as fh:
                fh.write("o")
            os.chmod(old, 0o600)
            H.write_caller_path(old, b"y", root=self.d)
            self.assertEqual(0o600, _mode_of(old))

    def test_a_plain_safedir_page_follows_the_umask_a_private_one_is_owner_only(self):
        for private, want in ((False, 0o640), (True, 0o600)):
            with self.subTest(private=private):
                sd = SD.open_chain(self.d, ["p" if private else "q"], private=private)
                try:
                    sd.write("page.html", b"<p>x</p>")
                    self.assertEqual(b"<p>x</p>", sd.read("page.html", 1024))
                finally:
                    sd.close()
                if POSIX:
                    self.assertEqual(want, _mode_of(os.path.join(sd.path, "page.html")))


if __name__ == "__main__":
    unittest.main()
