"""PATCH-TARGETS-LIVE (0.0.32 SPLIT r1, M2) — a `mock.patch` on a split family names a name that LIVES there.

A split moves a function; its callers' `mock.patch("mokata.<old>.<name>")` still imports and still
"works" — it patches a binding nothing reads any more, the real dependency runs, and the test passes
on the machine that happens to have it. 0.0.32 SPLIT left two (`tools_read._surface`, read now by
`tools_review.spec_show` through its own binding). The control is derived, over every test, for every
patch whose target is a module of a split family (`_split_family.members()`):

  1. EXISTS   the patched attribute is defined or bound at the module's top level.
  2. READ     where the module only IMPORTS the name, some function of the module reads it (a name bound
              and never read is a patch nothing looks up).
  3. CALLEE   when the same test calls a function of ANOTHER family module that binds the same name
              itself, the patch on this module is not the one that call looks up.

Each check is proved able to FAIL on a planted source.

SPDX-License-Identifier: Apache-2.0
"""

import ast
import os
import unittest

import _support
import _split_family as F

TESTS = os.path.dirname(os.path.abspath(__file__))
_PATCH = ("patch", "patch.object")


def _dotted(rel):
    return "mokata." + rel[:-3].replace("/", ".")


def module_names(tree):
    """(defined, imported, read): top-level names a module defines, those it only imports, and every
    name any code in it reads. Top-level `try`/`if` bodies count as top level."""
    defined, imported = set(), set()

    def top(nodes):
        for n in nodes:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                defined.add(n.name)
            elif isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                    for x in ast.walk(t):
                        if isinstance(x, ast.Name):
                            defined.add(x.id)
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                for a in n.names:
                    imported.add((a.asname or a.name).split(".")[0])
            elif isinstance(n, ast.Try):
                top(n.body + n.orelse + n.finalbody + [s for h in n.handlers for s in h.body])
            elif isinstance(n, ast.If):
                top(n.body + n.orelse)
    top(tree.body)
    read = {x.id for x in ast.walk(tree) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load)}
    return defined, imported - defined, read


def _name(node):
    return getattr(node, "attr", None) or getattr(node, "id", None)


def _patch_calls(scope_nodes):
    """[(module-ish, attr)] for each patch call in `scope_nodes`: ("mokata.x.y", None) for a dotted
    string target (split on the last dot), or (alias-name, attr) for `patch.object(alias, "attr")`."""
    out = []
    for n in scope_nodes:
        if not isinstance(n, ast.Call) or not n.args:
            continue
        f = ast.unparse(n.func)
        a0 = n.args[0]
        if f.endswith("patch.object") and len(n.args) >= 2 and isinstance(a0, ast.Name) \
                and isinstance(n.args[1], ast.Constant) and isinstance(n.args[1].value, str):
            out.append((a0.id, n.args[1].value))
        elif (f == "patch" or f.endswith(".patch")) and isinstance(a0, ast.Constant) \
                and isinstance(a0.value, str) and a0.value.startswith("mokata.") and "." in a0.value[7:]:
            mod, attr = a0.value.rsplit(".", 1)
            out.append((mod, attr))
    return out


def findings(source, facts):
    """Dead or misdirected patches in `source`. `facts` = {rel: (defined, imported, read)}."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    by_dotted = {_dotted(r): r for r in facts}
    out = []

    def aliases(nodes):
        got = {}
        for n in nodes:
            if isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
                for a in n.names:
                    if n.module + "." + a.name in by_dotted:
                        got[a.asname or a.name] = by_dotted[n.module + "." + a.name]
            elif isinstance(n, ast.Import):
                for a in n.names:
                    if a.name in by_dotted and a.asname:
                        got[a.asname] = by_dotted[a.name]
        return got

    def scopes():
        yield tree, list(ast.walk(tree))
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                yield fn, list(ast.walk(fn))

    module_alias = aliases(list(ast.walk(tree)))        # an import anywhere is the alias of its name
    seen = set()
    for scope, nodes in scopes():
        alias = dict(module_alias)
        alias.update(aliases(nodes))
        callees = set()
        for n in nodes:
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) \
                    and isinstance(n.func.value, ast.Name) and n.func.value.id in alias:
                callees.add(alias[n.func.value.id])
        for mod, attr in _patch_calls(nodes):
            rel = by_dotted.get(mod) or alias.get(mod)
            if rel is None or (rel, attr, getattr(scope, "name", "")) in seen:
                continue
            seen.add((rel, attr, getattr(scope, "name", "")))
            defined, imported, read = facts[rel]
            if attr not in defined and attr not in imported:
                out.append(f"{rel} has no `{attr}`")
            elif attr in imported and attr not in read:
                out.append(f"{rel} imports `{attr}` and nothing in it reads it")
            for other in sorted(callees - {rel}):
                od, oi, _ = facts[other]
                if attr in od or attr in oi:
                    out.append(f"patched on {rel}, but the test calls {other}, which binds its own `{attr}`")
    return list(dict.fromkeys(out))


def _facts():
    out = {}
    for rel in F.members():
        with open(os.path.join(F.SRC, *rel.split("/")), encoding="utf-8") as fh:
            out[rel] = module_names(ast.parse(fh.read()))
    return out


class ThePatchTargetsAreLive(unittest.TestCase):
    def test_every_patch_on_a_family_module_names_a_live_attribute(self):
        facts = _facts()
        found = []
        for rel, ab in _support.iter_files(TESTS, _support.TRACKED):  # TRACKED: a guard over committed tests; an uncommitted scratch file is not a subject
            if not rel.endswith(".py") or rel in ("test_patch_targets_live.py",):
                continue
            with open(ab, encoding="utf-8") as fh:
                for f in findings(fh.read(), facts):
                    found.append(f"tests/{rel}: {f}")
        self.assertEqual([], found)

    def test_a_planted_dead_patch_is_seen(self):
        facts = {"mcp/tools_read.py": ({"query"}, {"_surface"}, set()),
                 "mcp/tools_review.py": ({"spec_show"}, {"_surface"}, {"_surface"})}
        pre = "from unittest import mock\nfrom mokata.mcp import tools_read as T, tools_review\n"
        self.assertEqual(["mcp/tools_read.py has no `gone`"],
                         findings(pre + "def t():\n    mock.patch.object(T, 'gone')\n", facts))
        self.assertEqual(["mcp/tools_read.py has no `gone`"],
                         findings("from unittest import mock\n"
                                  "def t():\n    mock.patch('mokata.mcp.tools_read.gone')\n", facts))
        self.assertEqual(["mcp/tools_read.py imports `_surface` and nothing in it reads it"],
                         findings(pre + "def t():\n    mock.patch.object(T, '_surface')\n", facts))
        live = dict(facts, **{"mcp/tools_read.py": ({"query"}, {"_surface"}, {"_surface"})})
        self.assertEqual(["patched on mcp/tools_read.py, but the test calls mcp/tools_review.py, which "
                          "binds its own `_surface`"],
                         findings(pre + "def t():\n    mock.patch.object(T, '_surface')\n"
                                  "    tools_review.spec_show()\n", live))
        self.assertEqual([], findings(pre + "def t():\n    mock.patch.object(tools_review, '_surface')\n"
                                      "    tools_review.spec_show()\n", live))


if __name__ == "__main__":
    unittest.main()
