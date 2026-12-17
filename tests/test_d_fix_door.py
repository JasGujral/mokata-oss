"""0.0.30 lane D (FR-4) — the ONE fix-and-cost door, `mokata.fixes`.

Every degraded or "not ready" message names ONE command valid on the user's route and what running
it costs. The door is the only place such a pair is spelled; this module proves it:

  Table          every (capability, state) renders on both routes as exactly one backticked command
                 and one `costs:` clause (`fixes.parse`), and the plugin route never names a
                 `mokata` binary it does not have.
  Render         `render` keeps the cost; a Fix cannot be built without one (M7).
  Light          `fixes` imports the standard library only at import — the hooks import it (M14).
  Sweep          the STRUCTURAL sweep: every fix-shaped value in src/ — a `fix=` keyword, a
                 `Hint(...)` third argument, an assignment to `.fix`, a `{"fix": ...}` literal, a
                 `note_degraded(fix=...)` — is built by the door. Sites the door does not reach yet
                 are a DECLARED, COUNTED residue that may only shrink: a new site, or one more in a
                 listed scope, reds; a listed scope that no longer has its sites reds too (no rot).
                 The detector is proven on planted sources of every shape (M8).
  Surfaces       the degraded strings real surfaces return pass `fixes.parse`; a planted string with
                 two commands does not.
  StaticHasNoFix the IDE's static files type no size and no backticked `mokata` command.
"""
from __future__ import annotations

import ast
import re
import os
import sys
import unittest
from collections import Counter
from pathlib import Path
from typing import Dict, Iterator, Optional, Tuple

import _support  # noqa: F401  (puts src/ on the path)

from mokata import fixes

SRC = Path(__file__).resolve().parent.parent / "src" / "mokata"

#: A value is built by the door when it is a call to one of these (or `.command` of one).
_DOOR_CALLS = {"fix_for", "Fix", "_door_fix", "_door_model_fix"}


def _callee(node: ast.AST) -> str:
    if isinstance(node, ast.Call):
        f = node.func
        return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
    return ""


def _door_built(v: ast.AST, bound: Dict[str, list]) -> bool:
    if isinstance(v, ast.Constant) and v.value in ("", None):
        return True                                        # "no fix" is not a fix
    if isinstance(v, ast.Call) and _callee(v) in _DOOR_CALLS:
        return True
    if isinstance(v, ast.Attribute) and v.attr == "command" and _door_built(v.value, bound):
        return True
    if isinstance(v, ast.IfExp):
        return _door_built(v.body, bound) and _door_built(v.orelse, bound)
    if isinstance(v, ast.Name) and bound.get(v.id):
        return all(_door_built(x, {}) for x in bound[v.id])
    return False


def _scopes(tree: ast.AST) -> Iterator[Tuple[str, ast.AST]]:
    """(qualname, node) for the module and every function/class, outermost first."""
    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                q = f"{prefix}.{child.name}" if prefix else child.name
                yield q, child
                yield from walk(child, q)
            else:
                yield from walk(child, prefix)
    yield "<module>", tree
    yield from walk(tree, "")


def _own_nodes(scope: ast.AST) -> Iterator[ast.AST]:
    """The nodes of `scope` that are not inside a nested function/class."""
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        n = stack.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        yield n
        stack.extend(ast.iter_child_nodes(n))


def fix_sites(source: str) -> Counter:
    """`Counter((qualname, shape))` of every fix-shaped value in `source` NOT built by the door."""
    out: Counter = Counter()
    tree = ast.parse(source)
    for qual, scope in _scopes(tree):
        own = list(_own_nodes(scope))
        bound: Dict[str, list] = {}
        for n in own:
            if isinstance(n, ast.Assign):
                for t in n.targets:
                    if isinstance(t, ast.Name):
                        bound.setdefault(t.id, []).append(n.value)
        for n in own:
            found = []
            if isinstance(n, ast.Call):
                for kw in n.keywords:
                    if kw.arg == "fix":
                        found.append(("note_degraded" if _callee(n) == "note_degraded"
                                      else "kw", kw.value))
                if _callee(n) == "Hint" and len(n.args) >= 3:
                    found.append(("hint", n.args[2]))
            elif isinstance(n, (ast.Assign, ast.AnnAssign)):
                targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                for t in targets:
                    if isinstance(t, ast.Attribute) and t.attr == "fix" and n.value is not None:
                        found.append(("attr", n.value))
            elif isinstance(n, ast.Dict):
                for k, v in zip(n.keys, n.values):
                    if isinstance(k, ast.Constant) and k.value == "fix":
                        found.append(("dict", v))
            for shape, value in found:
                if not _door_built(value, bound):
                    out[(qual, shape)] += 1
    return out


def tree_sites() -> Dict[Tuple[str, str, str], int]:
    sites: Dict[Tuple[str, str, str], int] = {}
    for p in _support.files(SRC, "*.py", _support.SHIPS):
        rel = p.relative_to(SRC).as_posix()
        if rel == "fixes.py":
            continue
        for (qual, shape), n in fix_sites(p.read_text(encoding="utf-8")).items():
            sites[(rel, qual, shape)] = n
    return sites


def _load_residue(static: bool = False) -> Dict[Tuple[str, str, str], int]:
    """The declared residue: the Python sites (default), or the `static` page rows."""
    path = Path(__file__).resolve().parent / "data" / "fix_door_residue.txt"
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        rel, qual, shape, n = line.split("\t")
        if (shape == "static") == static:
            out[(rel, qual, shape)] = int(n)
    return out


class Table(unittest.TestCase):
    def test_every_row_is_one_command_and_its_cost_on_both_routes(self):
        for cap, state in fixes.TABLE:
            for route in fixes.ROUTES:
                with self.subTest(cap=cap, state=state, route=route):
                    fix = fixes.fix_for(cap, state, route)
                    parsed = fixes.parse(fixes.render(fix))
                    self.assertIsNotNone(parsed, fixes.render(fix))
                    self.assertEqual(fix.command, parsed[0])
                    # r2 M2 — the cost round-trips too, not just the command
                    self.assertTrue(parsed[1].startswith(fix.cost.rstrip(".")), parsed)
                    if route == fixes.ROUTE_PLUGIN:
                        self.assertFalse(fix.command.startswith("mokata "),
                                         "the plugin route has no `mokata` binary")

    def test_an_unknown_pair_is_a_missing_row_not_a_string(self):
        with self.assertRaises(KeyError):
            fixes.fix_for("code-graph", "no-such-state", fixes.ROUTE_CLI)

    def test_the_graph_build_command_follows_the_route(self):
        self.assertEqual("mokata graph build",
                         fixes.fix_for("code-graph", "unbuilt", fixes.ROUTE_CLI).command)
        self.assertEqual("/mokata:setup full",
                         fixes.fix_for("code-graph", "unbuilt", fixes.ROUTE_PLUGIN).command)


class CostsAreRouteTrue(unittest.TestCase):
    """r2 M3 — a cost never says where a build runs falsely: `mokata graph build` holds the terminal
    (`cmd_graph_build`: "in the foreground"), setup STARTS the build and does not wait."""

    def test_where_a_build_runs_matches_its_command(self):
        from mokata.cli_commands import graph
        self.assertIn("in the foreground", " ".join(graph.cmd_graph_build.__doc__.split()))
        for cap, state in fixes.TABLE:
            for route in fixes.ROUTES:
                with self.subTest(cap=cap, state=state, route=route):
                    fix = fixes.fix_for(cap, state, route)
                    if fix.command == "mokata graph build":
                        self.assertIn("foreground", fix.cost)
                        self.assertNotIn("background", fix.cost)
                    if "in the background" in fix.cost or fix.cost.startswith(fixes.BACKGROUND):
                        self.assertEqual(fixes.setup_line("full", route), fix.command,
                                         "only setup starts a background build")

    def test_the_tour_label_on_the_cli_says_foreground(self):
        from mokata import tour
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            label = tour._graph_label(d, fixes.ROUTE_CLI, False)
        self.assertIn("`mokata graph build`", label)
        self.assertNotIn("background", label)
        self.assertIsNotNone(fixes.parse(label), label)


class Render(unittest.TestCase):
    def test_render_keeps_the_cost_and_the_restart(self):
        fix = fixes.Fix("mokata x", "seconds", restart=True)
        self.assertEqual("`mokata x` — costs: seconds; then restart Claude Code", fixes.render(fix))
        self.assertEqual(fixes.render(fix), str(fix))

    def test_a_fix_without_a_cost_or_with_two_commands_cannot_be_built(self):
        with self.assertRaises(ValueError):
            fixes.Fix("mokata x", "")
        with self.assertRaises(ValueError):
            fixes.Fix("a` or `b", "seconds")


class Light(unittest.TestCase):
    def test_fixes_imports_the_standard_library_only_at_import(self):
        tree = ast.parse((SRC / "fixes.py").read_text(encoding="utf-8"))
        top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        names = set()
        for n in top:
            if isinstance(n, ast.ImportFrom):
                self.assertEqual(0, n.level, "a relative import at module level is not stdlib")
                names.add((n.module or "").split(".")[0])
            else:
                names.update(a.name.split(".")[0] for a in n.names)
        names.discard("__future__")
        self.assertTrue(names <= set(sys.stdlib_module_names), names - set(sys.stdlib_module_names))


class Sweep(unittest.TestCase):
    PLANTED = {
        "kw": "def f():\n    report(fix='run x')\n",
        "hint": "def f():\n    return Hint('r', 'text', 'mokata doctor', ())\n",
        "attr": "def f(e):\n    e.fix = 'run x'\n",
        "dict": "def f():\n    return {'fix': 'run x'}\n",
        "note_degraded": "def f():\n    note_degraded('s', 'c', fix='run `mokata doctor`')\n",
    }

    def test_every_shape_is_seen_when_planted(self):
        for shape, src in self.PLANTED.items():
            with self.subTest(shape=shape):
                self.assertEqual({("f", shape): 1}, dict(fix_sites(src)))

    def test_a_door_built_value_is_not_a_site(self):
        src = ("def f(x):\n    fix = fixes.fix_for('a', 'b')\n    report(fix=fix)\n"
               "    e.fix = _fixes().fix_for('a', 'b') if x else ''\n"
               "    return Hint('r', 't', fixes.fix_for('a', 'b').command, ())\n")
        self.assertEqual({}, dict(fix_sites(src)))

    def test_no_fix_shaped_value_outside_the_declared_residue(self):
        residue = _load_residue()
        sites = tree_sites()
        new = {k: n for k, n in sites.items() if n > residue.get(k, 0)}
        self.assertEqual({}, new, "a fix-shaped value not built by `fixes.fix_for`/`fixes.Fix` — "
                         "add a row to the door's TABLE and build it there:\n"
                         + "\n".join(f"  {k[0]}  {k[1]}  [{k[2]}] x{n}" for k, n in new.items()))

    def test_the_residue_only_shrinks(self):
        residue = _load_residue()
        sites = tree_sites()
        stale = {k: n for k, n in residue.items() if sites.get(k, 0) < n}
        self.assertEqual({}, stale, "these residue rows were converted (or moved): lower or "
                         "delete them in tests/data/fix_door_residue.txt so the count cannot "
                         "grow back:\n" + "\n".join(f"  {k} listed {n}, found {sites.get(k, 0)}"
                                                      for k, n in stale.items()))


class Surfaces(unittest.TestCase):
    def test_a_planted_two_command_string_does_not_parse(self):
        self.assertIsNone(fixes.parse("run `mokata doctor`, then `mokata setup claude`"))
        self.assertIsNone(fixes.parse("run `mokata doctor`"))           # no cost

    def test_the_converted_surfaces_parse(self):
        from mokata.crg_resolve import CrgResolution
        from mokata.memory import embed, tier_report
        texts = [embed.not_cached_message("m"), tier_report._off_but_installed(),
                 tier_report._hashing_model_not_loaded(), tier_report._not_downloaded_note()]
        for t in texts:
            with self.subTest(text=t[:60]):
                self.assertIsNotNone(fixes.parse(t), t)
        self.assertTrue(hasattr(CrgResolution, "__init__"))

    def test_every_table_row_parses_as_the_surfaces_print_it(self):
        """r2 M2 — beyond the four strings: every TABLE row on both routes, set inside a sentence
        the way a surface prints it (`… — <fix>.`), parses back to that row's command."""
        for cap, state in fixes.TABLE:
            for route in fixes.ROUTES:
                with self.subTest(cap=cap, state=state, route=route):
                    fix = fixes.fix_for(cap, state, route)
                    line = f"  mokata: {cap} is {state} — {fixes.render(fix)}."
                    self.assertEqual(fix.command, (fixes.parse(line) or ("",))[0], line)

    def test_the_graph_required_refusal_names_the_doors_fix_on_both_routes(self):
        """r2 M2 (§3d) — `graph_required`: road 1 of every refusal, the one-time notice's off
        switch, and the machine hint are each ONE door command with its cost, valid on the route."""
        from mokata import brainstorm_impact as BI
        from mokata.govern import graph_required as GR
        import itertools
        vocab = (BI.DEGRADE_CHAIN_IS_LEXICAL, BI.DEGRADE_GRAPH_FAILED, BI.DEGRADE_QUERY_FAULT,
                 BI.DEGRADE_FLOOR_FOUND_NOTHING, BI.DEGRADE_NO_LAYER,
                 BI.DEGRADE_GRAPH_UNAVAILABLE)
        for route in fixes.ROUTES:
            notice = GR.upgrade_notice(route)
            off = [ln for ln in notice.splitlines() if "costs:" in ln]
            self.assertEqual(1, len(off), notice)
            self.assertEqual(fixes.fix_for("graph-required", "on", route).command,
                             fixes.parse(off[0])[0])
            for n in range(len(vocab) + 1):
                for reasons in itertools.combinations(vocab, n):
                    with self.subTest(route=route, reasons=reasons):
                        text = GR.check_graph_required(
                            degraded=True, required=True, overridden=False, consumer="spec emit",
                            targets=["sym"], reasons=reasons, route=route).render()
                        road = [ln for ln in text.splitlines() if ln.strip().startswith("1.")]
                        self.assertEqual(1, len(road), text)
                        want = GR.remedy_fix(reasons, route)
                        self.assertEqual(want.command, (fixes.parse(road[0]) or ("",))[0], road)
                        self.assertIn(fixes.render(want), GR.hint_for(reasons, route))
                        if route == fixes.ROUTE_PLUGIN:
                            self.assertNotRegex(text + GR.hint_for(reasons, route),
                                                r"`mokata (doctor|graph|query|config)\b",
                                                "the plugin route has no `mokata` binary")

    def test_the_degrade_class_default_names_one_door_command(self):
        from mokata import degrade
        for cls in (degrade.FAILURE_LOCAL_IO, degrade.FAILURE_ENGINE, degrade.FAILURE_CORRUPT,
                    degrade.FAILURE_TIMEOUT, degrade.FAILURE_DOC_SCHEMA, "other"):
            with self.subTest(cls=cls):
                self.assertIsNotNone(fixes.parse(degrade._capability_fix(cls)))


class StaticHasNoFix(unittest.TestCase):
    SIZE = re.compile(r"~\s?\d+\s?[MG]B")

    def test_static_types_no_cost_size(self):
        """A download size is the door's (`fixes.MODEL_SIZE`, served as `fetch_label`); a file
        size the page computes (`(f.size / 1048576)… MB`) is a measurement, not a cost."""
        bad = []
        for p in _support.files(SRC / "ide" / "static", "*.js", _support.SHIPS):
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if self.SIZE.search(line):
                    bad.append(f"{p.name}:{n}  {line.strip()[:90]}")
        self.assertEqual([], bad)

    def test_the_search_card_types_no_command(self):
        """The search card (§4: `search.js`) prints the payload's door fix, never its own."""
        text = (SRC / "ide" / "static" / "search.js").read_text(encoding="utf-8")
        self.assertNotIn("`mokata ", text)
        self.assertNotIn("pip install", text)

    CMD = re.compile(r"`mokata |pip install")

    @classmethod
    def static_sites(cls) -> Dict[str, int]:
        """Per static file: CODE lines (not `//` comments) that type a backticked `mokata` command
        or a `pip install` line — text the page shows that the door did not build."""
        out: Dict[str, int] = {}
        for p in _support.files(SRC / "ide" / "static", "*.js", _support.SHIPS):
            n = sum(1 for line in p.read_text(encoding="utf-8").splitlines()
                    if cls.CMD.search(line) and not line.lstrip().startswith("//"))
            if n:
                out[p.relative_to(SRC).as_posix()] = n
        return out

    def test_every_static_file_is_inside_the_declared_residue(self):
        """r2 M2 — every `ide/static/*.js`, not only `search.js`: a typed command is a DECLARED,
        COUNTED residue row (shape `static`) that may only shrink; `search.js` is held at zero."""
        residue = {k[0]: n for k, n in _load_residue(static=True).items()}
        sites = self.static_sites()
        self.assertNotIn("ide/static/search.js", residue)
        grown = {f: n for f, n in sites.items() if n > residue.get(f, 0)}
        self.assertEqual({}, grown, "a static page types a command the door did not build")
        stale = {f: n for f, n in residue.items() if sites.get(f, 0) < n}
        self.assertEqual({}, stale, "lower these static residue rows: they shrank")


if __name__ == "__main__":
    unittest.main()
