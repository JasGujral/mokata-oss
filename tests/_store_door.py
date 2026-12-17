"""The store door (0.0.31 X1, M6/B6, D36 d): no test writes a REAL `.mokata/` store.

A test that writes the running checkout's (or, from a linked worktree, the MAIN checkout's) `.mokata/`
leaves debris every later run reads as user state (2775 self-test runs in one briefing). An `open` with
a write mode or flag, an `os.rename`/`os.replace` destination, or a `sqlite3.connect` whose path is under
one of those stores and not under a root `tempfile.mkdtemp` made, raises `StoreOutsideTempRoot` when a
test module is on the stack (product code the test called included), and is latched so a swallowed
raise still fails the test. Installed by `_support` (`install`, after its own audit hook); there is
no switch.

The test modules that wrote a real store before the door sit on `_store_door_ledger.tsv`, one row per
module, SHRINK-ONLY (`test_x1_store_door` reds on a new row or a stale one); fixing them is a 0.0.32 row.
A child process is not seen (`TEST-STORE-CHILD-PROCESS-WRITES`, doc 84).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import os
import sys

#: The test support module (`_support`), handed in by `install`: never imported here, so a second
#: import name can never run its side effects twice.
S = None
LEDGER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_store_door_ledger.tsv")
EVENTS = frozenset({"open", "os.rename", "os.replace", "sqlite3.connect"})
LATCH = []
# Bound at import: a test that patches os.path.realpath (test_h2 swaps files inside it) must not
# have its patch run from inside an audit event.
_REALPATH = os.path.realpath
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC


class StoreOutsideTempRoot(AssertionError):
    pass


def main_checkout(repo):
    """The main checkout of `repo` (itself unless `repo` is a linked worktree). File reads only."""
    dot = os.path.join(repo, ".git")
    try:
        if os.path.isfile(dot):
            with open(dot, encoding="utf-8") as fh:
                line = fh.readline().strip()
            if line.startswith("gitdir:"):
                gd = os.path.normpath(os.path.join(repo, line[len("gitdir:"):].strip()))
                common = os.path.dirname(os.path.dirname(gd))      # <main>/.git/worktrees/<n>
                if os.path.basename(common) == ".git":
                    return os.path.dirname(common)
    except OSError:
        pass
    return repo


def store_dirs(repo):
    return tuple(sorted({os.path.join(os.path.normcase(os.path.realpath(r)), ".mokata", "")
                         for r in (repo, main_checkout(repo))}))


def read_ledger(path=LEDGER):
    """The module names on the ledger (`<module>\\t<reason>`; `#` lines are comments)."""
    out = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if line.strip() and not line.startswith("#"):
                    out.append(line.split("\t", 1)[0].strip())
    except OSError:
        pass
    return out


_DIRS = ()
_ALLOWED = frozenset()


def write_path(event, args):
    """The path an event WRITES, or None (a read, an fd, an in-memory database)."""
    if event == "open":
        path, mode, flags = (tuple(args) + (None, None, 0))[:3]
        if isinstance(mode, str):
            if not any(c in mode for c in "wax+"):
                return None
        elif not (isinstance(flags, int) and flags & _WRITE_FLAGS):
            return None
        return path
    if event in ("os.rename", "os.replace"):
        return args[1] if len(args) > 1 else None
    db = args[0] if args else None
    if isinstance(db, (str, bytes)) and os.fsdecode(db).startswith(("file:", ":memory:")):
        return None
    return db


def test_module():
    """(the OUTERMOST `tests/test_*.py` module on the stack, its file:line), or (None, "")."""
    f = sys._getframe(1)
    found = (None, "")
    while f is not None:
        if S._kind_of(f.f_code) == "tests":
            base = os.path.basename(f.f_code.co_filename)
            if base.startswith("test_") and base.endswith(".py"):
                found = (base[:-3], "%s:%d" % (f.f_code.co_filename, f.f_lineno))
        f = f.f_back
    return found


def _audit(event, args):
    if event not in EVENTS:
        return
    try:
        path = write_path(event, args)
        if path is None:
            return
        p = S._norm_event_path(path)
        if p is None:
            return
        p = os.path.normcase(_REALPATH(p))
        if not p.startswith(_DIRS) or S._under_mkdtemp(p):
            return
        mod, where = test_module()
        if mod is None or mod in _ALLOWED:
            return
    except Exception:  # noqa: BLE001 — a bug in the door must never break an arbitrary open
        return
    LATCH.append((where, p))
    raise StoreOutsideTempRoot(
        "%s writes the real mokata store %s: a test writes only under its own temp root "
        "(tempfile.mkdtemp) (0.0.31 X1 store door)" % (where, p))


class _Lazy:
    """Attribute access over a module's globals dict, read at use time."""

    def __init__(self, names):
        self._names = names

    def __getattr__(self, name):
        try:
            return self._names[name]
        except KeyError:
            raise AttributeError(name) from None


def install(support):
    """Install the door: called once by `_support`, which passes its globals (the integration suite
    loads `_support` by path under another name, so it is not in `sys.modules` yet). Names are read
    at use time, so helpers `_support` defines after this call still resolve."""
    import unittest
    global S, _DIRS, _ALLOWED
    if getattr(unittest.TestCase.run, "_mokata_store_door", False):
        return
    S = _Lazy(support) if isinstance(support, dict) else support
    _DIRS = store_dirs(S.REPO)
    _ALLOWED = frozenset(read_ledger())
    real_run = unittest.TestCase.run

    def run(self, result=None):
        before = len(LATCH)
        out = real_run(self, result)
        if len(LATCH) > before and result is not None:
            exc = StoreOutsideTempRoot("this test wrote a real mokata store (the raise may have been "
                                       "swallowed):\n" + "\n".join(
                                           "  %s  %s" % w for w in LATCH[before:][:20]))
            result.addFailure(self, (StoreOutsideTempRoot, exc, None))
        return out
    run._mokata_store_door = True
    unittest.TestCase.run = run
    sys.addaudithook(_audit)
