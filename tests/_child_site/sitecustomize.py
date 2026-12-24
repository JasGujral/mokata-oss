"""0.0.32 T1: the test environment's `sitecustomize` — the corpus net and the line tracer in every
Python child of the test suite (`CORPUS-CHILD-PROCESS-WALKS`, `C0-TESTS-WIDEN-PROOF`).

WHY IT EXISTS. The in-process audit hook in `_support.py` and the mutation proof's tracer see only the
test process. A child the test launches (a `scripts/` program, the CLI, `python -c`) that walks the repo,
or that is the only thing reaching a mutant, was invisible to both. `_support` puts THIS directory on
`PYTHONPATH` once, at suite start, so every Python child that inherits the environment imports this file
before it runs a line of its own.

TEST ENVIRONMENT ONLY (T7). Nothing in `src/` or `scripts/` names this directory, and the file does
nothing unless `MOKATA_CHILD_SITE` names its own directory — a variable only `_support` (and the proof
tracer) sets. A real user's `mokata` run never imports it.

WHAT IT DOES, when active:
  * the CORPUS NET: an audit hook that reds a directory enumeration inside the repo that is not the
    product's own walker (`src/`), not the import system or the unittest loader, and not under a
    `mkdtemp` root made inside the repo. The violation is appended to the file named by
    `MOKATA_CHILD_LATCH` (the parent's run wrapper fails the test that was running) and raised in the
    child. Judged by the innermost frame that is not stdlib / third-party code: `src/` is green; a test,
    a `scripts/` file, `<string>` (a `-c` child) or code outside the repo is red; a stack that is ALL
    stdlib (`python -m compileall <repo>`) is red. In a child that imported `_support`, the frames that
    net grades are left to it (so a nested test run's planted probes are judged once, by the test), and
    `_child_census` writes what it catches, and what a test did not retract, to the SAME latch (r2 N1).
  * the LINE TRACER, when `MOKATA_TRACE_DIR` names a directory: records every executed line of
    `<MOKATA_TRACE_ROOT>/src/mokata/` in this process and in every thread (`threading.settrace`), and
    writes `<pid>.json` at exit.

Stdlib only. Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))


def _norm(p):
    return os.path.normcase(os.path.realpath(p))


def posix_rel(path, root):
    """`path` relative to `root`, `/`-spelled (a repo name, never an OS path). A path on another Windows drive
    has no relative spelling (`relpath` raises): it is outside the repo, so it answers as itself."""
    p = _norm(path)
    try:
        return os.path.relpath(p, root).replace(os.sep, "/")
    except ValueError:
        return p.replace(os.sep, "/")


def is_active(environ=None):
    """True only when the sentinel names THIS directory (T7: never on a real user's path)."""
    env = os.environ if environ is None else environ
    named = env.get("MOKATA_CHILD_SITE")
    return bool(named) and _norm(named) == _norm(_HERE)


class ChildCorpusWalk(Exception):
    """A Python child of a test enumerated this repo outside the door."""


# ---------------------------------------------------------------------------------------- tracer
class LineRecorder:
    """Records executed lines of one source prefix in every thread (main thread via `sys.settrace`,
    others via `threading.settrace`). A global trace function returns a local one only for a code
    object under the prefix, so unrelated frames cost one dict lookup."""

    def __init__(self, root):
        self.root = _norm(root)
        self.prefix = os.path.join(self.root, "src", "mokata") + os.sep
        self.lines = {}
        self._wanted = {}

    def _want(self, code):
        fn = code.co_filename                            # never the code: two files' codes can compare equal
        w = self._wanted.get(fn)
        if w is None:
            w = fn[:1] != "<" and _norm(fn).startswith(self.prefix)
            self._wanted[fn] = w
        return w

    def _local(self, frame, event, arg):
        if event == "line":
            self._add(frame.f_code.co_filename, frame.f_lineno)
        return self._local

    def _add(self, fn, ln):
        self.lines.setdefault(fn, set()).add(ln)

    def _global(self, frame, event, arg):
        if self._want(frame.f_code):
            return self._local
        return None

    def start(self):
        import threading
        threading.settrace(self._global)
        sys.settrace(self._global)

    def stop(self):
        import threading
        sys.settrace(None)
        threading.settrace(None)

    def result(self):
        out = {}
        for fn, lns in self.lines.items():
            rel = posix_rel(fn, self.root)
            out[rel] = sorted(lns)
        return out

    def dump(self, path):
        import json
        tmp = "%s.%d.tmp" % (path, os.getpid())
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"pid": os.getpid(), "lines": self.result()}, fh)
        os.replace(tmp, path)


# ---------------------------------------------------------------------------------------- the net
def _stdlib_dirs():
    """The stdlib and site-packages directories, from `os.__file__` and `site` (already loaded at startup):
    NO import here, because the net must not change what a child's `sys.modules` holds (the import-graph
    probes measure it)."""
    stdlib = os.path.dirname(os.__file__)
    dirs = {os.path.join(_norm(stdlib), "")}
    site = sys.modules.get("site")
    if site is not None:
        try:
            found = list(site.getsitepackages())
            user = site.getusersitepackages()
            found += [user] if isinstance(user, str) else []
        except Exception:                                # noqa: BLE001
            found = []
        dirs.update(os.path.join(_norm(p), "") for p in found if p)
    return tuple(sorted(dirs))


def _make_kind_of(in_repo, stdlib, loader_file, shutil_file, code_dirs, importlib_dir):
    """The frame classifier: exempt | skip | offend | src, cached per file and function name:
    two code objects from different files compare equal when their bodies do."""
    kinds = {}
    #: `pip install .` puts the product under site-packages, where it would read as library code
    installed = tuple(os.path.join(d, p, "") for d in stdlib for p in ("mokata", "mokata_emit"))

    def kind_of(code):
        fn = code.co_filename
        key = (fn, code.co_name)
        k = kinds.get(key)
        if k is not None:
            return k
        if fn.startswith("<frozen importlib") or fn.startswith("<frozen zipimport"):
            k = "exempt"
        elif fn.startswith("<frozen"):
            k = "skip"                                   # os.walk, genericpath ... frozen stdlib
        elif fn[:1] == "<":
            k = "offend"                                 # `-c` ("<string>"), stdin
        else:
            f = _norm(fn)
            if f == loader_file or (f == shutil_file and "rmtree" in code.co_name):
                k = "exempt"
            elif f.startswith(code_dirs):
                k = "offend"
            elif in_repo(f) or f.startswith(installed):
                k = "src"                                # the product's own walker contract
            elif f.startswith(stdlib):
                k = "exempt" if f.startswith(importlib_dir) else "skip"
            else:
                k = "offend"                             # a script outside the repo walking the repo
        kinds[key] = k
        return k
    return kind_of


def _load_declared_walkers():
    """`tests/_child_walks.tsv`: a program (repo-relative) that is a declared repo walker, with its reason."""
    declared = {}
    try:
        with open(os.path.join(_HERE, os.pardir, "_child_walks.tsv"), encoding="utf-8") as fh:
            for line in fh:
                cols = line.rstrip("\n").split("\t")
                if len(cols) >= 2 and cols[0] and not cols[0].startswith("#") and cols[1].strip():
                    declared[cols[0]] = cols[1]
    except OSError:
        pass
    return declared


def _support_judges(frame, code_dirs):
    """The frames `_support`'s own net grades (`_offending_frame`): a `tests/` file, or a `scripts/` file that a
    `tests/` frame further out reached. A `<string>` is never one, whatever the cwd."""
    def under(f, d):
        return f.f_code.co_filename[:1] != "<" and _norm(f.f_code.co_filename).startswith(d)
    if under(frame, code_dirs[0]):
        return True
    if under(frame, code_dirs[1]):
        outer = frame.f_back
        while outer is not None:
            if under(outer, code_dirs[0]):
                return True
            outer = outer.f_back
    return False


def install_corpus_net(repo, latch):
    """Install the audit hook. `repo` is the repo root; `latch` the append-only violation file."""
    repo_dir = os.path.join(_norm(repo), "")
    repo_key = _norm(repo)
    stdlib = _stdlib_dirs()
    prefixes = tuple(os.path.join(_norm(p), "") for p in {sys.prefix, sys.base_prefix, sys.exec_prefix})
    stdlib_root = os.path.dirname(os.__file__)
    loader_file = _norm(os.path.join(stdlib_root, "unittest", "loader.py"))
    shutil_file = _norm(os.path.join(stdlib_root, "shutil.py"))
    code_dirs = (os.path.join(repo_dir, "tests", ""), os.path.join(repo_dir, "scripts", ""))
    mkdtemp_roots = []
    policed = frozenset({"os.listdir", "os.scandir", "os.fwalk", "tempfile.mkdtemp"})

    def in_repo(p):
        return p == repo_key or p.startswith(repo_dir)

    def norm_event(path):
        if path is None:
            path = "."
        elif isinstance(path, int):
            return None
        try:
            path = os.fsdecode(os.fspath(path))
        except TypeError:
            return None
        return _norm(os.path.abspath(path))

    kind_of = _make_kind_of(in_repo, stdlib, loader_file, shutil_file, code_dirs,
                            os.path.join(_norm(stdlib_root), "importlib", ""))

    def verdict(frame):
        saw = False
        while frame is not None:
            k = kind_of(frame.f_code)
            if k == "exempt":
                return None
            if k == "src":
                return None
            if k == "offend":
                if getattr(sys, "_mokata_corpus_audit", False) and _support_judges(frame, code_dirs):
                    return None          # `_support`'s net judges it, and tells the parent's latch (r2 N1)
                return frame
            saw = True
            frame = frame.f_back
        return "stdlib-only" if saw else None

    allowed = _load_declared_walkers()

    def report(frame, what):
        if frame != "stdlib-only":
            rel = posix_rel(frame.f_code.co_filename, repo_key)
            if rel in allowed:
                return                                   # a reasoned row: this program is a declared repo walker
        argv = list(getattr(sys, "orig_argv", None) or sys.argv)
        if frame == "stdlib-only":
            where = "<stdlib only>"
        else:
            where = "%s:%d" % (frame.f_code.co_filename, frame.f_lineno)
        import json
        line = json.dumps({"pid": os.getpid(), "argv": argv, "where": where, "what": what}) + "\n"
        try:
            fd = os.open(latch, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                os.write(fd, line.encode("utf-8"))
            finally:
                os.close(fd)
        except OSError:
            pass
        raise ChildCorpusWalk(
            "a Python child of the test suite (%s) enumerates %s at %s, outside the door: read this "
            "repo through `_support.iter_files(root, corpus=TRACKED|SHIPS)` in the test, not in a "
            "child (0.0.32 T1)." % (" ".join(argv)[:120], what, where))

    def audit(event, args):
        if event not in policed:
            return
        try:
            if event == "tempfile.mkdtemp":
                p = norm_event(args[0])
                if p is not None and in_repo(p):
                    mkdtemp_roots.append(p)
                return
            p = norm_event(args[0] if args else None)
            if p is None or not in_repo(p) or p.startswith(prefixes):
                return
            for root in mkdtemp_roots:
                if p == root or p.startswith(os.path.join(root, "")):
                    return
            v = verdict(sys._getframe(1))
        except Exception:                                # noqa: BLE001 — a bug in the net never breaks stdlib
            return
        if v is not None:
            report(v, p)

    sys.addaudithook(audit)
    return audit


# ----------------------------------------------------------------------------------------- install
def _chain_next():
    """Run the next `sitecustomize` on the path (a venv or distro may ship one), as Python would have.
    Through the already-loaded import machinery: importing `importlib.*` here would show in a child's modules."""
    try:
        ext, boot = sys.modules["_frozen_importlib_external"], sys.modules["_frozen_importlib"]
        here = _norm(_HERE)
        rest = [p for p in sys.path if p and _norm(p) != here]
        spec = ext.PathFinder.find_spec("sitecustomize", rest)
        if spec is not None and spec.origin and _norm(spec.origin) != _norm(__file__):
            mod = boot.module_from_spec(spec)
            spec.loader.exec_module(mod)
    except (ImportError, KeyError):
        pass


def install():
    if getattr(sys, "_mokata_child_hook", False):
        return
    sys._mokata_child_hook = True
    repo = os.path.dirname(os.path.dirname(_HERE))
    latch = os.environ.get("MOKATA_CHILD_LATCH")
    if latch:
        install_corpus_net(repo, latch)
    out = os.environ.get("MOKATA_TRACE_DIR")
    if out:
        import atexit
        rec = LineRecorder(os.environ.get("MOKATA_TRACE_ROOT") or repo)
        sys._mokata_child_trace = rec
        rec.start()

        def flush():
            rec.stop()
            try:
                os.makedirs(out, exist_ok=True)
                rec.dump(os.path.join(out, "%d.json" % os.getpid()))
            except OSError:
                pass
        atexit.register(flush)


if __name__ == "sitecustomize" and is_active():
    install()
    _chain_next()
elif __name__ == "sitecustomize":
    _chain_next()
