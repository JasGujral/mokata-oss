"""0.0.29 D6 `E2E-HARNESS-LOWS`: the IDE e2e harness's pure doors, graded without a browser.

Every class under tests/e2e_ide/ must be a harness flow (test_o9_ide_e2e_in_ci), so the checks that
need no page live here, in the unit suite, and run on every leg:

- no flow opens a browser context around `IdeFlow.new_context` (the door that pins the locale and
  attaches the listeners);
- the Firefox `/api/events` "interrupted while the page was loading" exemption holds ONLY while a
  harness-started navigation is in flight.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import ast
import json
import os
import sys
import time
import unittest
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)

_HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "e2e_ide")
sys.path.insert(0, _HERE)
try:
    import _harness as H  # noqa: E402  (imports without playwright: the flows skip, this needs none)
finally:
    sys.path.remove(_HERE)

_EVENTS_MSG = ("The connection to http://127.0.0.1:1/api/events was interrupted while the page "
               "was loading.")


def direct_contexts(source):
    """Line numbers in `source` that open a browser context or page around the harness door:
    `<anything>.browser.new_context(` / `.new_page(` and bare `browser.new_context(` / `.new_page(`."""
    out = []
    for node in ast.walk(ast.parse(source)):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("new_context", "new_page")):
            recv = node.func.value
            name = recv.attr if isinstance(recv, ast.Attribute) else getattr(recv, "id", "")
            if name == "browser":
                out.append(node.lineno)
    return sorted(out)


class NoFlowBypassesTheContextDoor(unittest.TestCase):
    """A flow's own context comes from `IdeFlow.new_context` (locale pin + listeners), never from
    the browser directly: a direct one is how `test_image_diff`'s second context ran unpinned and
    unheard. FIRING CONTROL: the planted bypasses in the second test."""

    def test_no_flow_opens_a_context_around_the_door(self):
        found, flows = [], 0
        # The flows ci.yml's e2e jobs run from the checkout, committed or not: SHIPS.
        for name in _support.listdir(_HERE, _support.SHIPS):
            if name.startswith("test_") and name.endswith(".py"):
                flows += 1
                with open(os.path.join(_HERE, name), encoding="utf-8") as fh:
                    found += ["%s:%d" % (name, n) for n in direct_contexts(fh.read())]
        self.assertGreaterEqual(flows, 20, "the sweep read the flows")
        self.assertEqual([], found, "use self.new_context(...), the harness door")

    def test_the_sweep_convicts_a_planted_bypass_and_passes_the_door(self):
        self.assertEqual([2], direct_contexts("x = 1\nother = self.browser.new_context()\n"))
        self.assertEqual([1], direct_contexts("tab = cls.browser.new_page(locale='x')\n"))
        self.assertEqual([1], direct_contexts("tab = browser.new_context()\n"))
        self.assertEqual([], direct_contexts("other = self.new_context()\ntab = other.new_page()\n"))

    def test_the_harness_opens_its_own_page_through_the_door(self):
        with open(os.path.join(_HERE, "_harness.py"), encoding="utf-8") as fh:
            src = fh.read()
        # the ONE direct call is inside the door itself
        self.assertEqual(1, len(direct_contexts(src)))
        self.assertTrue("cls.browser.new_context(**kw)" in src, "the door opens the context")


class TheFirefoxFilterExemptsOnlyTheHarnessNavigation(unittest.TestCase):
    """The Firefox "interrupted while the page was loading" message about `/api/events` is the
    browser's own abort ONLY while the harness navigates; from a navigation the PAGE started it is
    a product bug and reds. FIRING CONTROL: drop the `_navigating > 0` term (row 2 reds)."""

    def _flow(self, navigating):
        return type("F", (H.IdeFlow,), {"_navigating": navigating})

    def test_exempt_while_a_harness_navigation_is_in_flight(self):
        with mock.patch.object(H, "BROWSER", "firefox"):
            self.assertTrue(self._flow(1)._expected_console(_EVENTS_MSG))

    def test_a_page_initiated_navigation_abort_is_not_exempt(self):
        with mock.patch.object(H, "BROWSER", "firefox"):
            self.assertFalse(self._flow(0)._expected_console(_EVENTS_MSG))

    def test_chromium_never_exempts_it(self):
        with mock.patch.object(H, "BROWSER", "chromium"):
            self.assertFalse(self._flow(1)._expected_console(_EVENTS_MSG))

    def test_another_route_is_never_exempt(self):
        with mock.patch.object(H, "BROWSER", "firefox"):
            self.assertFalse(self._flow(1)._expected_console(
                _EVENTS_MSG.replace("/api/events", "/api/tree")))


class TheNavigationCounterClosesBehindItself(unittest.TestCase):
    """`_counted` holds the Firefox exemption open ONLY while a harness navigation is in flight: up
    by one around the call, back down after it — returned or raised. A counter that never comes
    down leaves the exemption open for the rest of the flow (verifier D36 L-a). FIRING CONTROL:
    drop the `finally` decrement (both rows red)."""

    class _Page:
        def __init__(self):
            self.drained = 0

        def evaluate(self, _js):
            self.drained += 1

    def _flow(self):
        return type("F", (H.IdeFlow,), {"_navigating": 0})

    def test_counted_while_in_flight_and_closed_after_a_return(self):
        flow, page, seen = self._flow(), self._Page(), []
        run = flow._counted(page, lambda: seen.append(flow._navigating) or "done")
        self.assertEqual("done", run())
        self.assertEqual(([1], 0, 1), (seen, flow._navigating, page.drained))

    def test_closed_after_a_raise(self):
        flow = self._flow()

        def boom():
            raise RuntimeError("navigation failed")
        with self.assertRaises(RuntimeError):
            flow._counted(self._Page(), boom)()
        self.assertEqual(0, flow._navigating)


class TheTraceTakesNoDomSnapshots(unittest.TestCase):
    """CI traces every e2e flow (the evidence of a red run). DOM snapshots made it ~45% slower and
    turned `test_explorer_locator` test_16 red 3/3 on the mirror (probe 43416006107); without them
    0/3. The setting is pinned here, not by a comment (verifier D36 L-e)."""

    def test_the_harness_starts_tracing_with_snapshots_off(self):
        with open(os.path.join(_HERE, "_harness.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        starts = [n for n in ast.walk(tree)
                  if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                  and n.func.attr == "start" and isinstance(n.func.value, ast.Attribute)
                  and n.func.value.attr == "tracing"]
        self.assertEqual(1, len(starts), "one place starts the trace")
        kw = {k.arg: k.value for k in starts[0].keywords}
        self.assertIn("snapshots", kw, "snapshots must be stated (Playwright's default varies)")
        self.assertIs(False, getattr(kw["snapshots"], "value", None))


# ===================================================================== 0.0.30 G1 (D12)
#: What a path expression mentions when it names mokata's own files: the dir, the manifest, the
#: run-state dir (`tdd_state.state_dir(...)`), or the package constant for the dir.
_MOKATA_MARKS = (".mokata", "manifest", "state_dir(", "MOKATA_DIR")
#: Calls whose PATH argument (by index) is written: `open`-likes take a mode (write when it holds
#: w/a/x/+ or is not a literal); the rest always write their destination.
_OPEN_LIKE = {"open", "io.open", "codecs.open"}
_ALWAYS_WRITES = {"os.open": 0, "os.truncate": 0, "shutil.copy": 1, "shutil.copy2": 1,
                  "shutil.copyfile": 1, "shutil.copytree": 1, "shutil.move": 1,
                  "os.replace": 1, "os.rename": 1}
_RECEIVER_WRITES = {"write_text", "write_bytes", "touch"}
#: A helper called `write` / `_write` (the harness's own `_write`, `_explain_fixture.write`) writes
#: its second argument under its first: non-atomic, so a `.mokata` path through it is a bypass.
_HELPER_WRITES = {"write", "_write"}
#: THE door, and its read-modify-write sibling. Nothing else in an e2e module writes `.mokata/`.
_DOORS = {"write_mokata", "edit_manifest"}


def _dotted(fn):
    if isinstance(fn, ast.Name):
        return fn.id
    if isinstance(fn, ast.Attribute):
        return _dotted(fn.value) + "." + fn.attr
    return "?"                        # a computed receiver: `(Path(r) / x).open`


def _is_write_mode(node):
    if node is None:
        return False
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return any(c in node.value for c in "wax+")
    return True                       # a mode computed at run time: assume the worst


class _Scope(ast.NodeVisitor):
    """Assignments a path expression can be resolved through: names per function (and module
    level), and `self.x` / `cls.x` attributes anywhere in the module."""

    def __init__(self, tree):
        self.module, self.attrs, self.funcs = {}, {}, {}
        for node in tree.body:
            self._collect(node, self.module)
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                names = {}
                for node in ast.walk(fn):
                    self._collect(node, names)
                self.funcs[fn] = names

    def _collect(self, node, names):
        targets = []
        if isinstance(node, ast.Assign):
            targets = [(t, node.value) for t in node.targets]
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and node.value is not None:
            targets = [(node.target, node.value)]
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            targets = [(i.optional_vars, i.context_expr) for i in node.items if i.optional_vars]
        elif isinstance(node, ast.For):
            targets = [(node.target, node.iter)]
        for t, v in targets:
            if isinstance(t, ast.Name):
                names.setdefault(t.id, []).append(v)
            elif isinstance(t, ast.Attribute):
                self.attrs.setdefault(t.attr, []).append(v)


def _mentions(expr, scope, local, seen=None):
    """Does `expr` (or anything it is assigned from) name mokata's own files?"""
    seen = set() if seen is None else seen
    if expr is None or id(expr) in seen:
        return False
    seen.add(id(expr))
    if any(m in ast.unparse(expr) for m in _MOKATA_MARKS):
        return True
    for node in ast.walk(expr):
        sources = []
        if isinstance(node, ast.Name):
            sources = local.get(node.id, []) + scope.module.get(node.id, [])
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
                and node.value.id in ("self", "cls"):
            sources = scope.attrs.get(node.attr, [])
        if any(_mentions(s, scope, local, seen) for s in sources):
            return True
    return False


def mokata_writes(source):
    """Line numbers in `source` that WRITE a file under `.mokata/` around the harness door."""
    tree = ast.parse(source)
    scope = _Scope(tree)
    owner = {}
    # a nested function starts on a later line than its parent, so the innermost owner wins
    for fn in sorted(scope.funcs, key=lambda f: f.lineno):
        for node in ast.walk(fn):
            owner[id(node)] = fn
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _dotted(node.func)
        last = name.rsplit(".", 1)[-1]
        if last in _DOORS:
            continue
        local = scope.funcs.get(owner.get(id(node)), {})
        kw = {k.arg: k.value for k in node.keywords}
        path = None
        if name in _OPEN_LIKE:
            mode = node.args[1] if len(node.args) > 1 else kw.get("mode")
            if _is_write_mode(mode):
                path = node.args[0] if node.args else kw.get("file")
        elif name in _ALWAYS_WRITES:
            i = _ALWAYS_WRITES[name]
            path = node.args[i] if len(node.args) > i else None
        elif isinstance(node.func, ast.Attribute) and last == "open":       # Path(...).open(mode)
            mode = node.args[0] if node.args else kw.get("mode")
            if _is_write_mode(mode):
                path = node.func.value
        elif isinstance(node.func, ast.Attribute) and last in _RECEIVER_WRITES:
            path = node.func.value
        elif last in _HELPER_WRITES and len(node.args) >= 2:
            path = ast.Tuple(elts=node.args[:2], ctx=ast.Load())
        if path is not None and _mentions(path, scope, local):
            out.append(node.lineno)
    return sorted(set(out))


class NoFlowWritesMokataFilesAroundTheDoor(unittest.TestCase):
    """0.0.30 G1 (`E2E-HEALTH-409-ONCE`, D12): the stray 409 was an e2e seed rewriting the manifest
    with `open(man, "w")` + `json.dump` while the page's load reads ran — a reader caught the file
    truncated. Every write of mokata's own files from a flow goes through ONE harness door,
    `write_mokata` (atomic) / `edit_manifest` (locked read-modify-write through it). FIRING CONTROL:
    one planted bypass per shape in the second test."""

    def test_no_e2e_module_writes_mokata_files_around_the_door(self):
        found, read = [], 0
        # Every module under tests/e2e_ide/ except the door's own, committed or not: SHIPS.
        for name in _support.listdir(_HERE, _support.SHIPS):
            if name.endswith(".py") and name != "_harness.py":
                read += 1
                with open(os.path.join(_HERE, name), encoding="utf-8") as fh:
                    found += ["%s:%d" % (name, n) for n in mokata_writes(fh.read())]
        self.assertGreaterEqual(read, 25, "the sweep read the flows")
        self.assertEqual([], found, "write .mokata/ files through H.write_mokata / H.edit_manifest")

    PLANTED = {
        "open-w through a local": (
            "def seed(repo):\n    man = os.path.join(repo, '.mokata', 'manifest.json')\n"
            "    with open(man, 'w') as fh:\n        json.dump({}, fh)\n", [3]),
        "open-a": ("def f(r):\n    open(os.path.join(r, '.mokata', 'x.log'), 'a').write('x')\n", [2]),
        "open-x": ("def f(r):\n    open(r + '/.mokata/x', mode='x')\n", [2]),
        "open r+": ("def f(r):\n    open(r + '/.mokata/x', 'r+')\n", [2]),
        "open with a computed mode": ("def f(r, m):\n    open(r + '/.mokata/x', m)\n", [2]),
        "io.open wb": ("def f(r):\n    io.open(os.path.join(r, '.mokata', 'x'), 'wb')\n", [2]),
        "state_dir": ("def f(r):\n    p = os.path.join(state_dir(r), 'k.json')\n"
                      "    with open(p, 'w') as fh:\n        fh.write('{torn')\n", [3]),
        "MOKATA_DIR constant": ("D = os.path.join('r', MOKATA_DIR)\n\n\ndef f():\n"
                                "    open(D + '/x', 'w')\n", [5]),
        "a module constant path": ("MAN = '.mokata/manifest.json'\n\n\ndef f(r):\n"
                                   "    open(os.path.join(r, MAN), 'w')\n", [5]),
        "an attribute set elsewhere": (
            "class T:\n    def setUp(self):\n        self.man = os.path.join(self.repo, '.mokata', 'm')\n"
            "    def test(self):\n        with open(self.man, 'w') as fh:\n            pass\n", [5]),
        "Path.open": ("def f(r):\n    (Path(r) / '.mokata' / 'x').open('w')\n", [2]),
        "Path.write_text": ("def f(r):\n    Path(r, '.mokata', 'x').write_text('t')\n", [2]),
        "Path.touch": ("def f(r):\n    Path(r, '.mokata', 'x').touch()\n", [2]),
        "os.open": ("def f(r):\n    os.open(os.path.join(r, '.mokata', 'x'), os.O_WRONLY)\n", [2]),
        "os.truncate": ("def f(r):\n    os.truncate(r + '/.mokata/manifest.json', 0)\n", [2]),
        "shutil.copyfile": ("def f(r, s):\n    shutil.copyfile(s, os.path.join(r, '.mokata', 'm'))\n",
                            [2]),
        "shutil.move": ("def f(r, s):\n    shutil.move(s, r + '/.mokata/m')\n", [2]),
        "os.replace": ("def f(r, s):\n    os.replace(s, r + '/.mokata/m')\n", [2]),
        "the harness's non-atomic _write": (
            "def f(repo):\n    H._write(repo, '.mokata/temp_local/ide/workspace.json', '{}')\n", [2]),
        "a helper module's write": ("def f(repo):\n    F.write(repo, '.mokata/x.json', '{}')\n", [2]),
    }

    def test_the_sweep_convicts_every_planted_bypass(self):
        for label, (src, lines) in self.PLANTED.items():
            with self.subTest(label):
                self.assertEqual(lines, mokata_writes(src), label)

    def test_the_door_and_ordinary_writes_pass(self):
        ok = ("def f(repo, data):\n"
              "    H.write_mokata(repo, 'manifest.json', json.dumps(data))\n"
              "    H.edit_manifest(repo, lambda d: d)\n"
              "    with open(os.path.join(repo, '.mokata', 'manifest.json')) as fh:\n"
              "        json.load(fh)\n"
              "    with open(os.path.join(repo, 'runner.py'), 'w') as fh:\n"
              "        fh.write('x')\n"
              "    H._write(repo, 'shop/a.py', 'x')\n"
              "    store.write('k', {})\n")
        self.assertEqual([], mokata_writes(ok))


class TheMokataDoorIsAtomic(unittest.TestCase):
    """The door is what makes the writer honest: a reader that reads the manifest while it is
    rewritten never sees a torn file. FORCED CONTROL: a two-chunk non-atomic writer, held between
    its chunks on an Event the reader is released by, is caught torn EVERY time — so the reading
    of the door is a reading, not a reader that could not have seen a torn file anyway."""

    def setUp(self):
        import tempfile
        self.repo = tempfile.mkdtemp(prefix="mk-g1-door-")
        self.addCleanup(__import__("shutil").rmtree, self.repo, True)
        os.makedirs(os.path.join(self.repo, ".mokata"))
        self.man = os.path.join(self.repo, ".mokata", "manifest.json")
        self.body = json.dumps({"settings": {"pad": "x" * 4096}})
        with open(self.man, "w", encoding="utf-8") as fh:
            fh.write(self.body)

    def _parse_errors(self):
        try:
            with open(self.man, encoding="utf-8") as fh:
                json.load(fh)
            return 0
        except ValueError:
            return 1

    def test_a_reader_never_sees_a_torn_file_through_the_door(self):
        import threading
        stop, torn, reads = threading.Event(), [0], [0]

        def reader():
            while not stop.is_set():
                try:
                    torn[0] += self._parse_errors()
                    reads[0] += 1
                except OSError:          # Windows: the name is mid-replace; not a torn read
                    pass
                # Yield between reads. A reader that re-opens the file with no pause holds it open
                # almost continuously, and on a slow Windows runner it starved the door's ~1 s
                # replace-retry budget (WinError 5 on mirror run 45959818332, shard 4) — a stall the
                # test made, not a torn read. Reads still overlap the 1000 writes many times over.
                time.sleep(0.001)
        t = threading.Thread(target=reader)
        t.start()
        try:
            for i in range(1000):
                H.write_mokata(self.repo, "manifest.json",
                               json.dumps({"settings": {"i": i, "pad": "x" * 4096}}))
        finally:
            stop.set()
            t.join()
        self.assertGreater(reads[0], 0, "the reader read")
        self.assertEqual(0, torn[0], "a reader saw a torn manifest through the door")

    def test_FORCED_CONTROL_a_non_atomic_writer_is_caught_torn_every_time(self):
        import threading
        caught = 0
        for _ in range(20):
            half, done = threading.Event(), threading.Event()

            def writer():
                with open(self.man, "w", encoding="utf-8") as fh:
                    fh.write(self.body[: len(self.body) // 2])
                    fh.flush()
                    half.set()
                    done.wait()
                    fh.write(self.body[len(self.body) // 2:])
            t = threading.Thread(target=writer)
            t.start()
            half.wait()
            caught += self._parse_errors()
            done.set()
            t.join()
        self.assertEqual(20, caught, "the control must see the torn file every time")

    def test_edit_manifest_reads_changes_and_writes_through_the_door(self):
        H.edit_manifest(self.repo, lambda d: d["settings"].update(added=1))
        with open(self.man, encoding="utf-8") as fh:
            self.assertEqual(1, json.load(fh)["settings"]["added"])

    def test_the_door_writes_only_under_the_repos_mokata_dir(self):
        for rel in ("../escape.json", "/abs.json", "a/../../escape.json", ""):
            with self.subTest(rel):
                with self.assertRaises(ValueError):
                    H.write_mokata(self.repo, rel, "{}")


if __name__ == "__main__":
    unittest.main()
