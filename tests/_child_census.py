"""0.0.32 T1: the child census — the corpus net reaches Python CHILDREN (`CORPUS-CHILD-PROCESS-WALKS`).

`tests/_child_site/sitecustomize.py` carries the corpus net and the line tracer into every Python child
that inherits this environment. It is a TEST-ENV file: only `_support` (and the proof tracer) sets the
sentinel, so a real user's `mokata` run never imports it. A child the sitecustomize cannot reach is
NAMED here, not missed: an explicit `env=` without the sentinel and the site on `PYTHONPATH`, `-I`/`-E`/`-S`,
or a LAUNCHER (`shell=True`, `sh`/`bash`/`env`/`cmd`) whose environment or command line drops the site. The
way to be reached is `_support.child_env(env)`, which PREPENDS the site and the sentinel to any env dict.
A child that cannot be reached is red unless its CALL SITE (`file:Class.test_method`) has a row in
`_child_census.tsv` whose category (`entry-point`, `snippet`, `script`, `nested-unittest`, `module`,
`launcher`) is the one the spawn really has, derived from its argv. A row for a whole module does not
exist. There is no switch. r2: a row's CAUSE is checked, not trusted (`because_problem`): `builds-env:<module.func>`
names the code that builds the env (AST: it passes `env=` or drops `PYTHONPATH`; and it is on the stack at the
spawn), `verbatim:<file>` a file whose own command sets `PYTHONPATH=`; and `count` bounds the distinct SPAWN POINTS
(`file:line` of the innermost non-stdlib frame) per test, so a second spawn statement never rides on a row (R4).
r2 N1: in a child that imported `_support`, what `_support`'s net catches is told to the parent's latch.

Called from `_support._audit` on every `subprocess.Popen` event; `_support` hands in its globals once
(`bind`), the way `_store_door` does, so this module never imports `_support` a second time.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import os
import re
import sys
import atexit as _atexit
import collections
import tempfile as _tempfile

_S = {}
_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
CHILD_SITE_DIR = os.path.join(_TESTS_DIR, "_child_site")
CHILD_CENSUS = []                                        # (site, kind, category, argv) for every unreached child
_PY_NAME = re.compile(r"^pythonw?(\d+(\.\d+)*)?(\.exe)?$", re.IGNORECASE)
_ROWS = []                                               # lazily loaded: {(site, kind): Row}
_REPO = os.path.dirname(_TESTS_DIR)
_SPAWNS = {}                                             # (site, kind) -> {spawn point file:line} in this test (R4)
#: `inherited`: this process is itself a CHILD of a test (it found the sentinel and the latch already set), so
#: what its own `_support` net catches must reach the parent's latch too (r2 N1). `depth`: TestCase.run nesting.
_STATE = {"inherited": False, "depth": 0}
CATEGORIES = ("entry-point", "snippet", "script", "nested-unittest", "module", "launcher")
LAUNCHERS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "env", "cmd", "powershell", "pwsh"})
_SITE_VARS = ("MOKATA_CHILD_SITE", "MOKATA_CHILD_LATCH", "MOKATA_TRACE_DIR", "MOKATA_TRACE_ROOT")


UnreachedChild = None        # created by `install`: a `CorpusOutsideTheDoor` (the exception the net already raises)


def _audit(event, args):
    if event == "subprocess.Popen":
        census_child(args)


def child_failure(offset):
    """The failure a test earns when a Python child of it enumerated the repo outside the door, or None."""
    seen = child_latch_since(offset)
    if not seen:
        return None
    return _S["CorpusOutsideTheDoor"](
        "a Python child of this test enumerated the repo outside the door:\n" + "\n".join(
            "  pid %s  %s  at %s  (%s)" % (c.get("pid"), " ".join(c.get("argv", []))[:100],
                                           c.get("where"), c.get("what")) for c in seen[:20]))


def install(support_globals):
    """Called once by `_support` (which hands in its globals). No switch: the census hook, the child
    environment, the run wrapper that fails the test a child's violation belongs to, and (r2 N1) the
    report of this process's OWN net to its parent when this process is itself a test's child."""
    import unittest
    global UnreachedChild
    _S.update(support_globals)
    if UnreachedChild is None:
        class UnreachedChild(_S["CorpusOutsideTheDoor"]):
            """A test spawned a Python child the child-site cannot reach, and its module has no census row."""
    _STATE["inherited"] = (os.environ.get("MOKATA_CHILD_SITE") == CHILD_SITE_DIR
                           and bool(os.environ.get("MOKATA_CHILD_LATCH")))
    child_site_env()
    _report_support_net(support_globals)
    sys.addaudithook(_audit)
    if getattr(unittest.TestCase.run, "_mokata_child_census", False):
        return
    real_run = unittest.TestCase.run

    def run(self, result=None):
        if _STATE["depth"] == 0:
            _SPAWNS.clear()
        offset, latched = child_latch_size(), len(_S["CORPUS_LATCH"])
        _STATE["depth"] += 1
        try:
            out = real_run(self, result)
        finally:
            _STATE["depth"] -= 1
        bad = child_failure(offset)
        if _STATE["depth"] == 0:            # what survived the test's own cleanups (a planted probe retracts)
            tell_parent(_S["CORPUS_LATCH"][latched:])
        if bad is not None and result is not None:
            result.addFailure(self, (type(bad), bad, None))
        return out
    run._mokata_child_census = True
    unittest.TestCase.run = run


def _report_support_net(g):
    """r2 N1. In a child that imported `_support`, the site stands down for the `tests/` frames that `_support`'s
    net judges (so a nested test process's planted probes are judged once, by the test). That net raises in the
    child and latches in the child's memory, which the parent never sees. So: outside a running test, a violation
    is told to the parent at once; inside one, whatever the test did not retract is told when it ends."""
    real = g["_corpus_violation"]

    def _corpus_violation(frame, what):
        if _STATE["depth"] == 0:
            tell_parent([("%s:%d" % (frame.f_code.co_filename, frame.f_lineno), what)])
        return real(frame, what)
    g["_corpus_violation"] = _corpus_violation


def tell_parent(seen):
    """Append `seen` [(where, what)] to the parent's latch, when this process is a test's child."""
    latch = os.environ.get("MOKATA_CHILD_LATCH")
    if not (seen and latch and _STATE["inherited"]):
        return
    import json
    argv = list(getattr(sys, "orig_argv", None) or sys.argv)
    data = "".join(json.dumps({"pid": os.getpid(), "argv": argv, "where": w, "what": what,
                               "net": "_support"}) + "\n" for w, what in seen)
    fd = os.open(latch, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, data.encode("utf-8"))
    finally:
        os.close(fd)


def child_site_env():
    """Install, once per suite process, the variables every child inherits. Loud when the file is gone
    (T6): the suite must never run untraced without saying so."""
    if not os.path.isfile(os.path.join(CHILD_SITE_DIR, "sitecustomize.py")):
        raise RuntimeError("tests/_child_site/sitecustomize.py is missing: the suite would run its "
                           "Python children outside the corpus net (0.0.32 T1)")
    if os.environ.get("MOKATA_CHILD_SITE") != CHILD_SITE_DIR:
        os.environ["MOKATA_CHILD_SITE"] = CHILD_SITE_DIR
        fd, latch = _tempfile.mkstemp(prefix="mokata-child-latch-", suffix=".jsonl")
        os.close(fd)
        os.environ["MOKATA_CHILD_LATCH"] = latch
        _atexit.register(lambda p=latch: os.path.exists(p) and os.unlink(p))
    entries = [e for e in os.environ.get("PYTHONPATH", "").split(os.pathsep) if e]
    if not any(os.path.normcase(os.path.abspath(e)) == os.path.normcase(CHILD_SITE_DIR) for e in entries):
        os.environ["PYTHONPATH"] = os.pathsep.join([CHILD_SITE_DIR] + entries)


def child_latch_size():
    try:
        return os.path.getsize(os.environ.get("MOKATA_CHILD_LATCH", ""))
    except OSError:
        return 0


def child_latch_since(offset):
    """The child violations appended after `offset` bytes: a list of dicts."""
    import json
    path = os.environ.get("MOKATA_CHILD_LATCH", "")
    try:
        with open(path, "rb") as fh:
            fh.seek(offset)
            data = fh.read().decode("utf-8", "replace")
    except OSError:
        return []
    out = []
    for line in data.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            out.append({"pid": "?", "argv": [line[:80]], "where": "?", "what": "?"})
    return out


#: One census row's claims about its call site's unreached child.
Row = collections.namedtuple("Row", "category count because reason")


def rows():
    """`{(site, kind): Row}` from `_child_census.tsv`: `site, kind, category, count, because, reason` (tab-separated).
    A malformed row raises: a row dropped silently would be a child no one named."""
    if not _ROWS:
        rows = {}
        with open(os.path.join(_TESTS_DIR, "_child_census.tsv"), encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                if not line.strip() or line.startswith("#"):
                    continue
                cols = [c.strip() for c in line.rstrip("\n").split("\t")]
                if len(cols) != 6 or not cols[3].isdigit():
                    raise ValueError("tests/_child_census.tsv line %d: want site, kind, category, count, because, "
                                     "reason" % n)
                rows[(cols[0], cols[1])] = Row(cols[2], int(cols[3]), cols[4], cols[5])
        _ROWS.append(rows)
    return _ROWS[0]


# --------------------------------------------------------------- r2 N2: a row's cause is checked, not trusted
_DEFS = {}


def _find_def(dotted):
    """Cached `_resolve_def` (a spawn-time check must not re-parse a file per spawn)."""
    if dotted not in _DEFS:
        _DEFS[dotted] = _resolve_def(dotted)
    return _DEFS[dotted]


def _resolve_def(dotted):
    """`(path, node)` of `module.func` / `module.Class.method` under `src/` or the repo root, by AST, or a problem."""
    import ast
    parts = dotted.split(".")
    for i in range(len(parts) - 1, 0, -1):
        for base in (os.path.join(_REPO, "src"), _REPO):
            stem = os.path.join(base, *parts[:i])
            path = next((p for p in (stem + ".py", os.path.join(stem, "__init__.py")) if os.path.isfile(p)), None)
            if path is None:
                continue
            with open(path, encoding="utf-8") as fh:
                scope = ast.parse(fh.read()).body
            node = None
            for name in parts[i:]:
                node = next((d for d in scope if isinstance(d, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                             and d.name == name), None)
                if node is None:
                    return None, "%s: %s has no %r" % (dotted, os.path.relpath(path, _REPO), name)
                scope = node.body
            if isinstance(node, ast.ClassDef):
                return None, "%s is a class, not the function that builds the env" % dotted
            return (path, node), None
    return None, "%s: no such module under src/ or the repo root" % dotted


def _builds_env(node):
    """True when the function's own source passes a non-None `env=` to a call, or drops `PYTHONPATH`."""
    import ast
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            if any(k.arg == "env" and not (isinstance(k.value, ast.Constant) and k.value.value is None)
                   for k in n.keywords):
                return True
            if isinstance(n.func, ast.Attribute) and n.func.attr == "pop" and n.args and \
                    isinstance(n.args[0], ast.Constant) and n.args[0].value == "PYTHONPATH":
                return True
        elif isinstance(n, ast.Delete):
            if any(isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant)
                   and t.slice.value == "PYTHONPATH" for t in n.targets):
                return True
    return False


def posix_rel(path):
    p = os.path.realpath(path)
    return os.path.relpath(p, os.path.realpath(_REPO)).replace(os.sep, "/") if p.startswith(
        os.path.join(os.path.realpath(_REPO), "")) else p


def because_problem(because):
    """None when a row's cause holds; else what is false. `builds-env:<module.func>`: code the test does not own
    builds the child's env (AST: it passes `env=` to a call or drops `PYTHONPATH`). `verbatim:<file>`: the child
    is that file's own command run as written, and the file sets `PYTHONPATH=` itself."""
    how, _, what = because.partition(":")
    if how == "verbatim" and what:
        path = os.path.join(_REPO, *what.split("/"))
        if not os.path.isfile(path):
            return "verbatim:%s: no such file" % what
        with open(path, encoding="utf-8") as fh:
            return None if "PYTHONPATH=" in fh.read() else "verbatim:%s sets no `PYTHONPATH=` of its own" % what
    if how != "builds-env" or not what:
        return "%r is neither `builds-env:<module.func>` nor `verbatim:<file>`" % because
    found, problem = _find_def(what)
    if problem:
        return problem
    return None if _builds_env(found[1]) else "%s passes no `env=` to a call and drops no `PYTHONPATH`" % what


def _builder_on_stack(because, frame):
    """For a `builds-env:` row: True when the named function is on the stack of the spawn."""
    found, _problem = _find_def(because.partition(":")[2])
    if found is None:
        return False
    path, name = os.path.normcase(os.path.realpath(found[0])), found[1].name
    while frame is not None:
        if frame.f_code.co_name == name and os.path.normcase(os.path.realpath(frame.f_code.co_filename)) == path:
            return True
        frame = frame.f_back
    return False


def with_site(env=None):
    """A copy of `env` (default: this process's environment) that REACHES the child-site: the sentinel,
    the latch and the trace variables are carried over and the site directory is PREPENDED to
    `PYTHONPATH` (never replacing what `env` put there). The one helper every explicit `env=` goes
    through (`_support.child_env`), so a child with its own environment is still seen."""
    out = dict(os.environ if env is None else env)
    for var in _SITE_VARS:
        if var in os.environ:
            out[var] = os.environ[var]
    entries = [e for e in out.get("PYTHONPATH", "").split(os.pathsep) if e]
    if not _has_site(entries):
        out["PYTHONPATH"] = os.pathsep.join([CHILD_SITE_DIR] + entries)
    return out


def _has_site(entries):
    return any(os.path.normcase(os.path.abspath(e)) == os.path.normcase(os.path.abspath(CHILD_SITE_DIR))
               for e in entries)


def _parse(argv):
    """`(flags, mode, i)`: the interpreter flags before the program that stop the child-site (I, E, S),
    the program mode (`c`, `m` or None for a script) and the index in `args = argv[1:]` of the program
    word (the `-c` code, the `-m` module, the script). One parser: the census, the category and the
    proof tracer all read it, so `-Ic`, `-IS` and `-X utf8 -I -c` mean the same everywhere."""
    found, args, i = set(), [str(a) for a in argv[1:]], 0
    while i < len(args):
        a = args[i]
        if a[:1] != "-" or a == "-" or a[:2] == "--":
            return found, None, i
        j = 1
        while j < len(a):
            ch = a[j]
            if ch in "cm":
                return found, ch, i + 1
            if ch in "WX":                       # takes a value: the rest of this word, or the next word
                if j == len(a) - 1:
                    i += 1
                break
            if ch in "IES":
                found.add(ch)
            j += 1
        i += 1
    return found, None, i


def _python_flags(argv):
    return _parse(argv)[0]


def _is_python(argv):
    exe = os.path.basename(argv[0])
    return bool(_PY_NAME.match(exe)) or os.path.normcase(os.path.abspath(argv[0])) == os.path.normcase(
        os.path.abspath(sys.executable))


def _is_launcher(argv):
    stem = os.path.splitext(os.path.basename(argv[0]))[0].lower()
    return stem in LAUNCHERS


_LAUNCHER_BLOCKS = (
    re.compile(r"\b(?i:env(?:\.exe)?)\s+(?:-\S*i\b|--ignore-environment|-\s)"),                 # `env -i ...` drops everything
    re.compile(r"\b(?i:env(?:\.exe)?)\s+(?:-\S+\s+\S+\s+)*?(?:-u|--unset)[ =](?:PYTHONPATH|MOKATA_CHILD_SITE)\b"),
    re.compile(r"\bpython[\d.]*(?:\.exe)?\"?\s+(?:-\S+\s+)*?-\w*[IES]"),            # a Python inside the command with -I/-E/-S
    re.compile(r"\bunset\s+(?:MOKATA_CHILD_SITE|PYTHONPATH)\b"),
)


def _launcher_blocks(argv):
    """True when a launcher's own command line drops the site: `env -i`, `env -u`, `PYTHONPATH=x` that is
    not carrying the site, an `-I`/`-E`/`-S` Python inside a `-c` command string, `unset PYTHONPATH`."""
    text = " ".join(str(a) for a in argv)
    if any(p.search(text) for p in _LAUNCHER_BLOCKS):
        return True
    for m in re.finditer(r"\bPYTHONPATH=(\S*)", text):
        if "_child_site" not in m.group(1):
            return True
    return False


def child_kind(argv, env):
    """`None` when the child is reached (or is not a Python/launcher child at all); otherwise
    `(kind, category)`. The ONE predicate: the census and the proof tracer both ask it."""
    if not argv:
        return None
    env = os.environ if env is None else {os.fsdecode(k): os.fsdecode(v) for k, v in dict(env).items()}
    entries = [e for e in env.get("PYTHONPATH", "").split(os.pathsep) if e]
    site_ok = (os.path.normcase(os.path.realpath(env.get("MOKATA_CHILD_SITE") or "?"))
               == os.path.normcase(os.path.realpath(CHILD_SITE_DIR))) and _has_site(entries)
    if _is_python(argv):
        flags = _python_flags(argv)
        if site_ok and not flags:
            return None
        return ("isolated-flag" if flags else "explicit-env"), python_category(argv)
    if _is_launcher(argv):
        if site_ok and not _launcher_blocks(argv):
            return None
        return "launcher", "launcher"
    return None


def traceable(argv, env):
    """True when the child is a Python (or launcher) child the site reaches: what the proof tracer needs
    to call a mutant's coverage in it PROVEN. Anything else (unreached, or not Python) is "not proven"."""
    if not argv or not (_is_python(argv) or _is_launcher(argv)):
        return False
    return child_kind(argv, env) is None


def python_category(argv):
    """What the spawn really is, read from its argv: entry-point (`-m mokata*`/`mokata_emit`, or a script under
    `src/`), snippet (`-c`), nested-unittest (`-m unittest`/`pytest`), module (any other `-m`), script."""
    _flags, mode, i = _parse(argv)
    args = [str(a) for a in argv[1:]]
    word = args[i] if i < len(args) else ""
    if mode == "c":
        return "snippet"
    if mode == "m":
        top = word.split(".")[0]
        return ("entry-point" if top in ("mokata", "mokata_emit") else
                "nested-unittest" if top in ("unittest", "pytest") else "module")
    return "entry-point" if (os.sep + "src" + os.sep) in (os.sep + word.replace("/", os.sep)) else "script"


def windows_argv(line):
    """The argv a Windows command LINE means, by the C runtime's own rules (the inverse of
    `subprocess.list2cmdline`): on Windows every spawn's audit event carries the line, never the list.
    Total: a line with an odd quote is an argv too, because Windows runs it. `shlex` is not this parser: it
    raises on `\\"` inside quotes, and that broke every spawn of a snippet holding a double quote.
    For `cmd /c <command>` the command is ONE word, as written (cmd reads it itself; its outer quotes go)."""
    words, cur, started, quoted, i, n = [], [], False, False, 0, len(line)
    while i < n:
        ch = line[i]
        if ch == "\\":
            j = i
            while j < n and line[j] == "\\":
                j += 1
            run = j - i
            started = True
            if j < n and line[j] == '"':
                cur.append("\\" * (run // 2))
                if run % 2:
                    cur.append('"')
                    j += 1
            else:
                cur.append("\\" * run)
            i = j
            continue
        if ch == '"':
            started = True
            if quoted and i + 1 < n and line[i + 1] == '"':
                cur.append('"')                        # `""` inside quotes is one quote
                i += 1
            else:
                quoted = not quoted
        elif ch in " \t" and not quoted:
            if started:
                words.append("".join(cur))
                cur, started = [], False
                if words[-1].lower() in ("/c", "/k") and _is_cmd(words[0]):
                    rest = line[i:].strip()
                    if len(rest) > 1 and rest[0] == rest[-1] == '"':
                        rest = rest[1:-1]
                    return words + [rest]
        else:
            started = True
            cur.append(ch)
        i += 1
    if started:
        words.append("".join(cur))
    return words


def _is_cmd(word):
    return word.replace("\\", "/").rsplit("/", 1)[-1].lower().removesuffix(".exe") == "cmd"


def spawn_argv(argv):
    """The argv of a `subprocess.Popen` audit event: a list, or on Windows the command line."""
    if isinstance(argv, (str, bytes)):
        line = os.fsdecode(argv)
        argv = windows_argv(line) if os.name == "nt" else [line]
    return [os.fsdecode(a) if isinstance(a, bytes) else str(a) for a in (argv or [])]


def _call_site():
    """`(site, where)`: the key a row is written against, `file.py:Class.test_method` (the nearest enclosing
    test method of the spawn, so a shared helper is keyed by the TEST that used it), and `file:line` of the
    innermost tests/scripts frame, for the message."""
    f = sys._getframe(1)
    inner = None
    while f is not None:
        if _S["_kind_of"](f.f_code) in ("tests", "scripts"):
            base = os.path.basename(f.f_code.co_filename)
            if base not in ("_support.py", "_child_census.py", "_corpus_sweep.py", "_door_sweep.py"):
                inner = inner or f
                if f.f_code.co_name.startswith("test"):
                    return _site_of(f), "%s:%d" % (f.f_code.co_filename, (inner or f).f_lineno)
        f = f.f_back
    if inner is None:
        return "?", "?"
    return _site_of(inner), "%s:%d" % (inner.f_code.co_filename, inner.f_lineno)


def _site_of(frame):
    base = os.path.basename(frame.f_code.co_filename)
    owner = frame.f_locals.get("self")
    if owner is None:
        owner = frame.f_locals.get("cls")
        cls = owner.__name__ if isinstance(owner, type) else None
    else:
        cls = type(owner).__name__
    return "%s:%s%s" % (base, cls + "." if cls else "", frame.f_code.co_name)


def census_child(args):
    """Classify a spawn from its audit event `(executable, args, cwd, env)`."""
    argv = spawn_argv(args[1])
    env = args[3] if len(args) > 3 else None
    named = child_kind(argv, env)
    if named is None:
        return
    kind, category = named
    inner = sys._getframe(2)
    while inner.f_back is not None and _S["_kind_of"](inner.f_code) not in ("tests", "scripts", "src"):
        inner = inner.f_back
    if kind == "isolated-flag" and _S["_kind_of"](inner.f_code) == "src":
        return       # the product's own deliberate `-I` launcher (quiet_spawn lifeline, ide terminal): graded by its own tests
    site, where = _call_site()
    CHILD_CENSUS.append((site, kind, category, " ".join(argv)[:100]))
    row = rows().get((site, kind))
    point = "%s:%d" % (posix_rel(inner.f_code.co_filename), inner.f_lineno)
    points = _SPAWNS.setdefault((site, kind), set())
    points.add(point)
    if not (row and row.reason):
        problem = "it has no row"
    elif row.category != category:
        problem = "its row says category %r but this spawn is %r" % (row.category, category)
    elif row.because.startswith("builds-env:") and not _builder_on_stack(row.because, sys._getframe(1)):
        problem = "its row says %s builds the env, but that is not on the stack of this spawn" % row.because
    elif len(points) > row.count:
        problem = ("its row declares %d spawn point(s) of this kind and this spawn comes from another one, %s: a "
                   "second spawn does not ride on the first one's row" % (row.count, point))
    else:
        return
    _S["CORPUS_LATCH"].append((where, "an unreached Python child (%s): %s" % (kind, " ".join(argv)[:100])))
    if _STATE["depth"] == 0:
        tell_parent(_S["CORPUS_LATCH"][-1:])
    raise UnreachedChild(
        "%s spawns a child the child-site cannot reach (%s, %s): %r. Route its env through "
        "`_support.child_env(env)`, which keeps the site and the sentinel, or (a child that must be "
        "unreached) give call site %s a row (site, kind, category, count, because, reason) in "
        "tests/_child_census.tsv; %s "
        "(0.0.32 T1)." % (where, kind, category, " ".join(argv)[:100], site, problem))
