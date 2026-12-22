"""SPLIT-FAMILY (0.0.32 SPLIT) — the controls the four-file split leaves behind.

A split is only as good as the guards that notice it being undone or dodged. Four controls, each
derived from the tree (`_split_family.derive`, read from each sibling's own docstring sentence), none
typed:

  1. FLOOR      the four homes the split began with are still derived homes, every sibling file exists,
                and no `Split out of` sentence is malformed (a mistyped sentence would drop a module out
                of its family without anything going red).
  2. SIZE       every family member is at most 1,500 lines and no family member holds a `file` row in the
                shrink-only size ledger — a ledger row would let a sibling grow back into the monolith.
  3. NO SHIM    a home never re-exports a sibling's name: not by an import it does not use, not by an
                assignment from a sibling, not by rewriting its namespace; and nothing in `src/` or
                `tests/` reaches a sibling's name through its home. Without this the split could be
                "undone" by re-export and every call site would still work.
  4. NO PATH    no test reads a home's source by typed path. A guard that did would read a fraction of
                what it read before the split and stay green — the `SINGLE-PATH-GUARD` class. The
                door is `_split_family.family_source(home)`.

Each control is also proved able to FAIL: a planted case is fed to the same check and must red.

SPDX-License-Identifier: Apache-2.0
"""

import ast
import os
import unittest

import _support
import _split_family as F

LIMIT = 1500
TESTS = os.path.dirname(os.path.abspath(__file__))
LEDGER = os.path.join(TESTS, "_size_ledger.tsv")


def _tree(rel):
    with open(os.path.join(F.SRC, *rel.split("/")), encoding="utf-8") as fh:
        return ast.parse(fh.read())


def _lines(rel):
    with open(os.path.join(F.SRC, *rel.split("/")), encoding="utf-8") as fh:
        return sum(1 for _ in fh)


def _ledger_files():
    with open(LEDGER, encoding="utf-8") as fh:
        return {ln.split("\t")[1] for ln in fh if ln.startswith("file\t")}


def _defined(tree):
    """Top-level names a module DEFINES (def, class, assignment) — an import is not a definition."""
    out = set()
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(n.name)
        elif isinstance(n, (ast.Assign, ast.AnnAssign)):
            for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                for x in ast.walk(t):
                    if isinstance(x, ast.Name):
                        out.add(x.id)
    return out


def _dotted(rel):
    return "mokata." + rel[:-3].replace("/", ".")


def _resolves_to(node, importer_rel, target_rel):
    """True when an `ast.ImportFrom` (with its relative level) names `target_rel`'s module."""
    pkg = importer_rel.split("/")[:-1]
    if node.level:
        base = pkg[:len(pkg) - (node.level - 1)] if node.level > 1 else pkg
        mod = ".".join(["mokata"] + base + ([node.module] if node.module else []))
    else:
        mod = node.module or ""
    return mod == _dotted(target_rel)


# --- 3. no shim -----------------------------------------------------------------------------------

def _is_all(n):
    tg = n.targets if isinstance(n, ast.Assign) else [n.target]
    return any(isinstance(t, ast.Name) and t.id == "__all__" for t in tg)


def shim_findings(home_rel, home_tree, sibling_trees):
    """What in `home_tree` re-exports a sibling: [(kind, detail)]. Pure, so a planted case can be fed."""
    sib_defs = {r: _defined(t) for r, t in sibling_trees.items()}
    sib_mods = {r.rsplit("/", 1)[-1][:-3] for r in sibling_trees}
    all_sib_names = set().union(*sib_defs.values()) if sib_defs else set()
    out = []
    loads = {}
    for n in ast.walk(home_tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
            loads[n.id] = loads.get(n.id, 0) + 1
    for n in home_tree.body:                     # a name read only by `__all__` is not a use
        if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None and _is_all(n):
            for x in ast.walk(n.value):
                if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load):
                    loads[x.id] = loads.get(x.id, 0) - 1
    for n in home_tree.body:
        if isinstance(n, ast.ImportFrom):
            for sib in sibling_trees:
                if not _resolves_to(n, home_rel, sib):
                    continue
                for a in n.names:
                    if a.name in sib_defs[sib] and loads.get(a.asname or a.name, 0) <= 0:
                        out.append(("unused import of a sibling's name", a.name))
        elif isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None and not _is_all(n):
            for x in ast.walk(n.value):
                if isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name) \
                        and x.value.id in sib_mods and x.attr in all_sib_names:
                    out.append(("assignment from a sibling", x.attr))
    for x in ast.walk(home_tree):
        if isinstance(x, ast.Call) and isinstance(x.func, ast.Name) and x.func.id == "setattr" and x.args \
                and isinstance(x.args[0], ast.Call) and getattr(x.args[0].func, "id", "") == "globals":
            out.append(("namespace rewrite", "setattr(globals())"))
        if isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and x.func.attr == "update" \
                and isinstance(x.func.value, ast.Call) and getattr(x.func.value.func, "id", "") == "globals":
            out.append(("namespace rewrite", "globals().update"))
    return out


def reach_findings(rel, tree, homes_defs):
    """Reads of a sibling's name THROUGH a home: `from home import name` / `home.name`, where `name` is
    defined in a sibling and not in the home. `homes_defs` = {home: (defs_of_home, defs_of_siblings)}."""
    out = []
    alias = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            for home, (own, sib) in homes_defs.items():
                if _resolves_to(n, rel, home):
                    for a in n.names:
                        if a.name in sib and a.name not in own:
                            out.append((home, a.name))
                stem = home[:-3].rsplit("/", 1)[-1]
                parent = ".".join(["mokata"] + home.split("/")[:-1])
                if (n.module or "") == parent or (n.level and not n.module):
                    for a in n.names:
                        if a.name == stem:
                            alias[a.asname or a.name] = home
        elif isinstance(n, ast.Import):
            for a in n.names:
                for home in homes_defs:
                    if a.name == _dotted(home) and a.asname:
                        alias[a.asname] = home
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in alias:
            own, sib = homes_defs[alias[n.value.id]]
            if n.attr in sib and n.attr not in own:
                out.append((alias[n.value.id], n.attr))
    return out


# --- 4. no typed path -----------------------------------------------------------------------------

_PATH_CALLS = {"open", "read_text", "read_bytes", "join", "Path", "joinpath", "getsize", "isfile", "exists"}


def typed_path_reads(source, homes):
    """The home paths a module reads by typed path: every string a path call (or a `/` chain) is built
    from, joined by `/`, ending in a home. Pure."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    hits = []

    def strs(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return [node.value]
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Add):
                a, b = strs(node.left), strs(node.right)
                return ["".join(a + b)] if a and b else a + b
            return strs(node.left) + strs(node.right)
        if isinstance(node, ast.JoinedStr):
            return ["".join(v.value for v in node.values if isinstance(v, ast.Constant))]
        if isinstance(node, ast.Call):
            return [s for a in node.args for s in strs(a)]
        return []

    def check(parts):
        joined = "/".join(p.replace("\\", "/").strip("/") for p in parts if p)
        for h in homes:
            if joined == h or joined.endswith("/" + h):
                hits.append(h)

    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            name = getattr(n.func, "attr", None) or getattr(n.func, "id", None)
            if name in _PATH_CALLS:
                check([s for a in n.args for s in strs(a)])
        elif isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div):
            check(strs(n))
    return hits


class TheFloor(unittest.TestCase):
    def test_every_split_home_is_still_a_derived_home_and_no_sentence_is_malformed(self):
        fam, bad = F.derive()
        self.assertEqual([], bad, "a docstring says `Split out of` in a form the guard cannot read")
        for home in F.HOMES_AT_THE_SPLIT:
            self.assertTrue(fam.get(home), f"{home} has no sibling naming it: the family vanished")
            self.assertTrue(os.path.isfile(os.path.join(F.SRC, *home.split("/"))), home)
        for sibs in fam.values():
            for s in sibs:
                self.assertTrue(os.path.isfile(os.path.join(F.SRC, *s.split("/"))), s)

    def test_a_planted_malformed_sentence_is_seen(self):
        self.assertIsNone(F.SENTENCE.search("Split out of hook-cli.py (0.0.32 SPLIT)."))
        self.assertIsNotNone(F.SENTENCE.search("x. Split out of `ide/server.py` (0.0.32 SPLIT)."))


class TheSize(unittest.TestCase):
    def test_every_family_member_is_within_the_limit_and_holds_no_ledger_row(self):
        rows = _ledger_files()
        over, banked = [], []
        for home, sibs in F.families().items():
            for rel in [home] + sibs:
                if _lines(rel) > LIMIT:
                    over.append((rel, _lines(rel)))
                if "src/mokata/" + rel in rows or rel in rows:
                    banked.append(rel)
        self.assertEqual([], over)
        self.assertEqual([], banked, "a size-ledger row for a split file lets it grow back")


class TheNoShim(unittest.TestCase):
    def _homes(self):
        return {home: (_tree(home), {s: _tree(s) for s in sibs}) for home, sibs in F.families().items()}

    def test_no_home_re_exports_a_sibling(self):
        for home, (ht, sts) in self._homes().items():
            with self.subTest(home=home):
                self.assertEqual([], shim_findings(home, ht, sts))

    def test_nothing_reaches_a_siblings_name_through_its_home(self):
        homes = {h: (_defined(t), set().union(*[_defined(s) for s in sts.values()]))
                 for h, (t, sts) in self._homes().items()}
        found = []
        for base, corpus in (("src/mokata", _support.SHIPS), ("tests", _support.TRACKED)):
            root = os.path.join(_support.REPO, *base.split("/"))
            for rel, ab in _support.iter_files(root, corpus):
                if not rel.endswith(".py"):
                    continue
                with open(ab, encoding="utf-8") as fh:
                    try:
                        tree = ast.parse(fh.read())
                    except SyntaxError:
                        continue
                where = rel if base == "src/mokata" else "tests/" + rel
                for home, name in reach_findings(rel if base == "src/mokata" else "x.py", tree, homes):
                    found.append(f"{where} reaches {name} through {home}")
        self.assertEqual([], found)

    def test_a_planted_shim_is_seen(self):
        home = ast.parse("from .hook_gate import gate_guard_main\n")
        sib = {"hook_gate.py": ast.parse("def gate_guard_main():\n    pass\n")}
        self.assertEqual([("unused import of a sibling's name", "gate_guard_main")],
                         shim_findings("hook_cli.py", home, sib))
        used = ast.parse("from .hook_gate import gate_guard_main\nT = {'a': gate_guard_main}\n")
        self.assertEqual([], shim_findings("hook_cli.py", used, sib))
        alias = ast.parse("from . import hook_gate\ngate_guard_main = hook_gate.gate_guard_main\n")
        self.assertEqual([("assignment from a sibling", "gate_guard_main")],
                         shim_findings("hook_cli.py", alias, sib))
        only_all = ast.parse("from .hook_gate import gate_guard_main\n__all__ = [gate_guard_main]\n")
        self.assertEqual([("unused import of a sibling's name", "gate_guard_main")],
                         shim_findings("hook_cli.py", only_all, sib))
        rewrite = ast.parse("globals().update(vars(hook_gate))\n")
        self.assertEqual([("namespace rewrite", "globals().update")],
                         shim_findings("hook_cli.py", rewrite, sib))
        homes = {"hook_cli.py": ({"main"}, {"gate_guard_main"})}
        self.assertEqual([("hook_cli.py", "gate_guard_main")],
                         reach_findings("x.py", ast.parse("from mokata.hook_cli import gate_guard_main\n"),
                                        homes))
        self.assertEqual([("hook_cli.py", "gate_guard_main")],
                         reach_findings("x.py", ast.parse("from mokata import hook_cli as H\nH.gate_guard_main()\n"),
                                        homes))
        self.assertEqual([], reach_findings("x.py", ast.parse("from mokata import hook_cli as H\nH.main()\n"),
                                            homes))


class TheNoTypedPath(unittest.TestCase):
    def test_no_test_reads_a_home_by_typed_path(self):
        found = []
        for rel, ab in _support.iter_files(TESTS, _support.TRACKED):  # TRACKED: a guard over committed tests; an uncommitted scratch file is not a subject
            if not rel.endswith(".py") or rel in ("test_split_family.py", "_split_family.py"):
                continue
            with open(ab, encoding="utf-8") as fh:
                for h in sorted(set(typed_path_reads(fh.read(), F.HOMES_AT_THE_SPLIT))):
                    found.append(f"tests/{rel} reads {h} by typed path — use _split_family.family_source")
        self.assertEqual([], found)

    def test_a_planted_typed_path_read_is_seen(self):
        homes = F.HOMES_AT_THE_SPLIT
        for code in ('open(os.path.join(SRC, "hook_cli.py")).read()',
                     'Path(SRC) / "ide" / "server.py"',
                     'os.path.join(SRC, "mcp", "tools_read.py")',
                     'pathlib.Path("src/mokata/mcp/server.py").read_text()',
                     'os.path.join(SRC, "hook_" + "cli.py")',
                     'open(f"{SRC}/mcp/server.py")'):
            with self.subTest(code=code):
                self.assertTrue(typed_path_reads(code, homes), code)
        self.assertEqual([], typed_path_reads('open(os.path.join(SRC, "other", "server.py"))', homes))


# --- 5. no narrowed read -------------------------------------------------------------------------

_SOURCE_CALLS = {"getsource", "getsourcefile", "getsourcelines", "_src", "source_of"}


_IMPORT_MODULE = {"import_module"}


def _denotes(expr, bound):
    """The dotted `mokata…` name `expr` denotes, or None."""
    if isinstance(expr, ast.Name):
        return bound.get(expr.id)
    if isinstance(expr, ast.Attribute):
        base = _denotes(expr.value, bound)
        return base + "." + expr.attr if base else None
    if isinstance(expr, ast.Call) and expr.args and isinstance(expr.args[0], ast.Constant) \
            and isinstance(expr.args[0].value, str) \
            and (getattr(expr.func, "attr", None) or getattr(expr.func, "id", None)) in _IMPORT_MODULE \
            and expr.args[0].value.split(".")[0] == "mokata":
        return expr.args[0].value
    return None


def _bindings(nodes, inherited):
    """Names bound to a `mokata…` module in `nodes` (imports, then re-binds to a fixed point)."""
    got = dict(inherited)
    for n in nodes:
        if isinstance(n, ast.ImportFrom) and n.level == 0 and n.module \
                and n.module.split(".")[0] == "mokata":
            for a in n.names:
                got[a.asname or a.name] = n.module + "." + a.name
        elif isinstance(n, ast.Import):
            for a in n.names:
                if a.name.split(".")[0] == "mokata":
                    if a.asname:
                        got[a.asname] = a.name
                    else:
                        got[a.name.split(".")[0]] = a.name.split(".")[0]
    changed = True
    while changed:                       # re-binds, to a fixed point (`_M = hook_io`, `m = mokata.x`)
        changed = False
        for n in nodes:
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                d = _denotes(n.value, got)
                if d and got.get(n.targets[0].id) != d:
                    got[n.targets[0].id] = d
                    changed = True
    return got


def narrowed_reads(source, members):
    """What in `source` reads ONE family member's file as a subject: `<module>.__file__`,
    `inspect.getsource(<module>)` / `_src(<module>)`, or a typed path ending in a member. `members` =
    {rel path under src/mokata}. Pure. `inspect.getsource(<module>.<function>)` is a function, not a
    file, and is not a finding.

    `<module>` is any expression that DENOTES a member (r2, R1-L1): a name bound by an import (`from`,
    plain or aliased), a dotted chain from a bound package (`mokata.hook_io`, `mcp.tools_read`), an
    `importlib.import_module("mokata.<member>")` call, or a name re-bound to any of those."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    by_dotted = {_dotted(m): m for m in members}

    def own(scope):
        """The nodes of `scope` without those of a nested function (they are their own scope)."""
        stack, out = list(ast.iter_child_nodes(scope)), []
        while stack:
            n = stack.pop()
            out.append(n)
            if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                stack.extend(ast.iter_child_nodes(n))
        return out

    out = []

    def scan(scope, inherited):
        nodes = own(scope)
        bound = _bindings(nodes, inherited)
        parent = {id(c): n for n in nodes + [scope] for c in ast.iter_child_nodes(n)}

        def member(expr):
            return by_dotted.get(_denotes(expr, bound) or "")

        def only_a_directory(n):
            """`dirname(abspath(m.__file__))` locates a directory (it reads no source); `source_of_file(m.__file__)` is the family door."""
            up = parent.get(id(n))
            if isinstance(up, ast.Call) and getattr(up.func, "attr", None) == "source_of_file" \
                    or isinstance(up, ast.Call) and getattr(up.func, "id", None) == "source_of_file":
                return True       # the door itself: it answers the whole family
            while isinstance(up, ast.Call) and (getattr(up.func, "attr", None) or getattr(up.func, "id", None)) \
                    in ("abspath", "realpath"):
                up = parent.get(id(up))
            return isinstance(up, ast.Call) and (getattr(up.func, "attr", None) or getattr(up.func, "id", None)) \
                == "dirname"
        for n in nodes:
            if isinstance(n, ast.Attribute) and n.attr == "__file__" and member(n.value) \
                    and not only_a_directory(n):
                out.append((member(n.value), "__file__"))
            elif isinstance(n, ast.Call) and n.args and member(n.args[0]) \
                    and (getattr(n.func, "attr", None) or getattr(n.func, "id", None)) in _SOURCE_CALLS:
                out.append((member(n.args[0]), "source call"))
        for n in nodes:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                inner = dict(bound)
                for arg in n.args.args + n.args.kwonlyargs + n.args.posonlyargs:
                    inner.pop(arg.arg, None)          # a parameter shadows an outer binding
                scan(n, inner)

    scan(tree, {})
    for h in typed_path_reads(source, list(members)):
        out.append((h, "typed path"))
    return out


class TheNoNarrowedRead(unittest.TestCase):
    """The family-wide form of `TheNoTypedPath` (0.0.32 SPLIT r1, M1): a guard that read a home whole
    and now reads ONE sibling, by `__file__`, `getsource(module)` or a typed sibling path, reads a
    fraction of what it read and stays green. The door is `_split_family.source_of_file`."""

    def test_no_test_reads_a_family_member_alone(self):
        mem = F.members()
        found = []
        for rel, ab in _support.iter_files(TESTS, _support.TRACKED):  # TRACKED: a guard over committed tests; an uncommitted scratch file is not a subject
            if not rel.endswith(".py") or rel in ("test_split_family.py", "_split_family.py"):
                continue
            with open(ab, encoding="utf-8") as fh:
                for m, how in sorted(set(narrowed_reads(fh.read(), mem))):
                    found.append(f"tests/{rel} reads {m} alone ({how}) — use _split_family.source_of_file")
        self.assertEqual([], found)

    def test_a_planted_narrow_read_is_seen(self):
        mem = ["hook_io.py", "hook_statusline.py", "mcp/tools_read.py"]
        for code in ("from mokata import hook_io\nopen(hook_io.__file__).read()\n",
                     "from mokata import hook_statusline as S\nt = _src(S)\n",
                     "from mokata.mcp import tools_read as TR\nt = inspect.getsource(TR)\n",
                     "import mokata.hook_io as I\nt = Path(I.__file__).read_text()\n",
                     "from mokata.mcp import tools_read as T\ndef f():\n    return open(T.__file__)\n",
                     'x = (ROOT / "src" / "mokata" / "hook_io.py").read_text()\n'):
            with self.subTest(code=code):
                self.assertTrue(narrowed_reads(code, mem), code)
        for code in ("from mokata import hook_io\nt = inspect.getsource(hook_io.gate)\n",
                     "from mokata import hook_io as H\nt = F.source_of_file(H.__file__)\n",
                     "from mokata import hook_io as H\nd = os.path.dirname(os.path.abspath(H.__file__))\n",
                     "def a():\n    from mokata import hook_io as mod\ndef b(mod):\n    return inspect.getsource(mod)\n",
                     "from mokata import config\nt = open(config.__file__).read()\n"):
            with self.subTest(code=code):
                self.assertEqual([], narrowed_reads(code, mem), code)

    def test_the_dotted_dynamic_and_rebound_forms_are_seen(self):
        """r2, R1-L1: a module reached by its dotted name, by `import_module`, or through a rebound name
        is the same narrowed read. Each form reds; its function-level twin does not."""
        mem = ["hook_io.py", "mcp/tools_read.py"]
        red = {
            "dotted getsource": "import inspect, mokata.hook_io\nt = inspect.getsource(mokata.hook_io)\n",
            "dotted __file__": "import mokata.hook_io\nt = open(mokata.hook_io.__file__).read()\n",
            "dotted subpackage": "import mokata.mcp.tools_read\nt = open(mokata.mcp.tools_read.__file__).read()\n",
            "package attribute": "from mokata import mcp\nt = inspect.getsource(mcp.tools_read)\n",
            "import_module __file__": "import importlib\nt = open(importlib.import_module('mokata.hook_io').__file__)\n",
            "import_module bound": "from importlib import import_module\nM = import_module('mokata.hook_io')\n"
                                   "t = inspect.getsource(M)\n",
            "rebound alias": "from mokata import hook_io\n_M = hook_io\nt = open(_M.__file__).read()\n",
            "rebound in a function": "import mokata.hook_io\ndef f():\n    m = mokata.hook_io\n"
                                     "    return inspect.getsource(m)\n",
        }
        for label, code in red.items():
            with self.subTest(form=label):
                self.assertTrue(narrowed_reads(code, mem), label)
        quiet = {
            "dotted function": "import inspect, mokata.hook_io\nt = inspect.getsource(mokata.hook_io.gate)\n",
            "import_module of a non-member": "import importlib\nt = open(importlib.import_module('mokata.config').__file__)\n",
            "dotted directory": "import os, mokata.hook_io\nd = os.path.dirname(mokata.hook_io.__file__)\n",
            "dotted door": "import mokata.hook_io\nt = F.source_of_file(mokata.hook_io.__file__)\n",
        }
        for label, code in quiet.items():
            with self.subTest(quiet=label):
                self.assertEqual([], narrowed_reads(code, mem), label)

    def test_source_of_file_answers_the_whole_family_from_a_sibling(self):
        got = F.source_of_file(os.path.join(F.SRC, "hook_io.py"))
        self.assertEqual(F.family_source("hook_cli.py"), got)
        self.assertIn("def gate_guard_main", got)
        with open(os.path.join(F.SRC, "config.py"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), F.source_of_file(os.path.join(F.SRC, "config.py")))


def mcp_server_findings(tree):
    """What in the `mcp_server` entry module re-exports the tool surface: [(kind, detail)]. Pure. The
    module may bind exactly what `main` resolves through it, and import the tool modules for their
    registration side effect (a bare `from .mcp import tools_x`, never read, never in `__all__`)."""
    allowed = {"main", "build_server", "mcp_available", "sdk_state"}
    out = []
    for n in tree.body:
        if isinstance(n, ast.ImportFrom):
            for a in n.names:
                if a.name == "*":
                    out.append(("star import", n.module or ""))
                elif (n.module or "") not in ("", "mcp", "__future__") and (a.asname or a.name) not in allowed:
                    out.append(("a bound name beyond the entry point", a.asname or a.name))
        elif isinstance(n, (ast.Assign, ast.AnnAssign)) and _is_all(n) and n.value is not None:
            names = [e.value for e in getattr(n.value, "elts", []) if isinstance(e, ast.Constant)]
            if len(names) != len(set(names)):
                out.append(("duplicate in __all__", ",".join(sorted({x for x in names if names.count(x) > 1}))))
            for x in names:
                if x not in allowed:
                    out.append(("__all__ names beyond the entry point", x))
            if any(not isinstance(e, ast.Constant) for e in getattr(n.value, "elts", [])):
                out.append(("computed __all__", "starred or non-literal entry"))
    return out


class TheNoShimInMcpServer(unittest.TestCase):
    """0.0.32 SPLIT r1, M3: `mokata.mcp_server` is the `mokata-mcp` entry point. The lane grew it into a
    mirror of the tool modules (and dropped 19 names from its `__all__`, listing 9 twice); it is cut back to
    what the entry point needs, and this guard keeps it there."""

    def test_the_entry_module_re_exports_nothing(self):
        self.assertEqual([], mcp_server_findings(_tree("mcp_server.py")))

    def test_a_planted_re_export_is_seen(self):
        for src, kind in (("from .mcp.tools_read import *\n", "star import"),
                          ("from .mcp.tools_read import audit\n", "a bound name beyond the entry point"),
                          ("from .mcp import tools_a\n__all__ = ['main', 'main']\n", "duplicate in __all__"),
                          ("__all__ = ['main', 'audit']\n", "__all__ names beyond the entry point"),
                          ("__all__ = ['main', *tools_a.__all__]\n", "computed __all__")):
            with self.subTest(src=src):
                self.assertIn(kind, [k for k, _ in mcp_server_findings(ast.parse(src))])
        self.assertEqual([], mcp_server_findings(ast.parse(
            "from .mcp import tools_a\nfrom .mcp.sdk import build_server, sdk_state\n"
            "from .mcp.server import main\n__all__ = ['build_server', 'main', 'sdk_state']\n")))

    def test_the_star_import_surface_is_exactly_the_entry_point(self):
        ns = {}
        exec("from mokata.mcp_server import *", ns)
        self.assertEqual({"build_server", "main", "mcp_available", "sdk_state"}, set(ns) - {"__builtins__"})


if __name__ == "__main__":
    unittest.main()
