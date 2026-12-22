"""The mutation proof's tracer (0.0.32 T1, `C0-TESTS-WIDEN-PROOF`): the executed `src/mokata` lines of a
test module or of single tests, in the main thread, in EVERY thread (`threading.settrace`) and in every
Python child that inherits the environment (the `_child_site` sitecustomize writes `<pid>.json`).

    python _proof_tracer.py <root> <out.json> module <basename>
    python _proof_tracer.py <root> <out.json> ids <dotted id>...
    python _proof_tracer.py <root> <out.json> list <basename>

`escapes` is information (a Popen / Thread / fork was seen). `unreached` is what makes a pair "not
proven": a Python child the sitecustomize could not reach (explicit `env=` without the sentinel, or
`-I`/`-E`/`-S`) or a non-Python child. Stdlib only.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _child_census  # noqa: E402  (stdlib-only; the one `reached` predicate and flag parser)
CHILD_SITE = _child_census.CHILD_SITE_DIR


def _load_site():
    spec = importlib.util.spec_from_file_location("mk_child_site", os.path.join(CHILD_SITE, "sitecustomize.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def merge(dest, other):
    for rel, lns in other.items():
        dest.setdefault(rel, set()).update(lns)


def main(argv):
    root, out, mode, args = os.path.realpath(argv[1]), argv[2], argv[3], argv[4:]
    tests = os.path.join(root, "tests")
    sys.path[:0] = [tests, os.path.join(root, "src")]
    os.chdir(tests)
    loader = unittest.TestLoader()
    if mode == "list":
        ids = []

        def walk(s):
            for t in s:
                walk(t) if isinstance(t, unittest.TestSuite) else ids.append(t.id())
        walk(loader.discover(tests, pattern=args[0], top_level_dir=tests))
        json.dump({"ids": ids}, open(out, "w", encoding="utf-8"))
        return 0
    site = _load_site()
    tdir = tempfile.mkdtemp(prefix="mk-proof-trace-")
    os.environ.update(MOKATA_CHILD_SITE=CHILD_SITE, MOKATA_TRACE_DIR=tdir, MOKATA_TRACE_ROOT=root)
    entries = [e for e in os.environ.get("PYTHONPATH", "").split(os.pathsep) if e]
    os.environ["PYTHONPATH"] = os.pathsep.join([CHILD_SITE] + entries)
    unreached = []
    import subprocess
    real_init = subprocess.Popen.__init__

    def init(self, popen_args, *a, **k):
        # ONE predicate with the census (`_child_census.traceable`): a child is proven reached only when its
        # env carries the site AND the sentinel, and no `-I`/`-E`/`-S` stops it. Anything else is "not proven".
        env = k.get("env")
        if isinstance(popen_args, (str, bytes)):
            import shlex
            text = os.fsdecode(popen_args)
            argv = ["/bin/sh", "-c", text] if k.get("shell") else shlex.split(text, posix=os.name != "nt")
        else:
            argv = [os.fsdecode(x) for x in popen_args]
        if k.get("shell") and argv and not _child_census._is_launcher(argv):
            argv = ["/bin/sh", "-c", " ".join(argv)]
        if not _child_census.traceable(argv, env):
            unreached.append(str(argv[0]) if argv else "")
        return real_init(self, popen_args, *a, **k)
    subprocess.Popen.__init__ = init
    escapes = []
    import threading
    real_start = threading.Thread.start

    def start(self):
        escapes.append("threading.Thread.start")
        return real_start(self)
    threading.Thread.start = start

    rec = site.LineRecorder(root)
    rec.start()
    try:
        suite = loader.discover(tests, pattern=args[0], top_level_dir=tests) if mode == "module" \
            else loader.loadTestsFromNames(args)
        result = unittest.TestResult()
        suite.run(result)
    finally:
        rec.stop()
    lines = {}
    merge(lines, {k: set(v) for k, v in rec.result().items()})
    for name in sorted(os.listdir(tdir)):
        if name.endswith(".json"):
            with open(os.path.join(tdir, name), encoding="utf-8") as fh:
                merge(lines, json.load(fh)["lines"])
    shutil.rmtree(tdir, True)
    json.dump({"lines": {k: sorted(v) for k, v in sorted(lines.items())},
               "escapes": sorted(set(escapes)), "unreached": sorted(set(unreached)),
               "ran": result.testsRun,
               "failures": len(result.failures) + len(result.errors) + len(result.unexpectedSuccesses),
               "skipped": len(result.skipped)}, open(out, "w", encoding="utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
