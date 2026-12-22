"""T13 (0.0.31 R4): MCP tiers — a tier is a LISTING, never a removal.

* core is DERIVED (`mcp.tiers.derive_core`), equal both ways to the catalog's `tier: core`;
* every tool a shipped skill body or command template names is core (or that body loads its group);
* over stdio: the first `tools/list` is core ⊇ the probe tools; `tools_load all` announces
  `list_changed` and the re-list is the whole registry; a tool not yet listed is still callable;
* certification's C3 grades BOTH listings (a server that lists everything at once fails it).
"""
import json
import os
import shutil
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import _support
from _mcp_sdk import requires_mcp_sdk
from mokata import catalog
from mokata import harness_cert as hc
from mokata.mcp import tiers
from mokata.mcp.registry import TOOLS, tool_names

PKG = Path(_support.REPO) / "src" / "mokata"
_SRC = os.path.join(_support.REPO, "src")


def _env():
    env = dict(os.environ)
    env["PYTHONPATH"] = _SRC + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def _catalog_core(cat):
    return sorted(n for n, t in cat["mcp"].items() if t["tier"] == "core")


def _pkg_copy(tc):
    d = Path(tempfile.mkdtemp(prefix="r1-tiers-"))
    tc.addCleanup(shutil.rmtree, d, True)
    for sub in ("skills", "templates/commands"):
        for rel, ab in _support.iter_files(str(PKG / sub), corpus=_support.SHIPS):
            (d / sub / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ab, d / sub / rel)
    return d


class CoreIsDerived(unittest.TestCase):
    def test_catalog_core_equals_the_derivation(self):
        cat = catalog.load()
        derived = tiers.derive_core(PKG, tools=TOOLS, units=cat["units"])
        self.assertEqual(derived, _catalog_core(cat))
        self.assertEqual(derived, tiers.core_tool_names())

    def test_every_tool_a_skill_body_names_is_core(self):
        cat = catalog.load()
        groups = {t.name: cat["mcp"][t.name]["group"] for t in TOOLS}
        named = tiers.named_in_bodies(PKG, TOOLS, groups)
        by_skill = {n for n, fs in named.items() if any(f.startswith("skills/") for f in fs)}
        self.assertEqual([], sorted(by_skill - set(tiers.core_tool_names())))

    def test_a_command_template_never_makes_a_tool_core(self):
        """R2 (D28): the tool a typed command alone names is on request (core was 38, now 27 of 74)."""
        pkg = _pkg_copy(self)
        p = pkg / "templates" / "commands" / "vault.md"
        p.write_text(p.read_text(encoding="utf-8") + "\nThen call `vault_pull`.\n", encoding="utf-8")
        self.assertNotIn("vault_pull", tiers.derive_core(pkg, tools=TOOLS, units=catalog.load()["units"]))
        self.assertLessEqual(len(tiers.core_tool_names()), 27)
        self.assertGreater(len(TOOLS), 70)

    def test_every_command_naming_an_unlisted_tool_loads_that_tools_group(self):
        cat = catalog.load()
        groups = {t.name: cat["mcp"][t.name]["group"] for t in TOOLS}
        self.assertEqual([], tiers.commands_not_loading(PKG, TOOLS, groups, tiers.core_tool_names()))

    def test_a_command_loading_the_wrong_group_reds(self):
        pkg = _pkg_copy(self)
        p = pkg / "templates" / "commands" / "stacks.md"
        p.write_text(p.read_text(encoding="utf-8").replace('tools_load("team")', 'tools_load("setup")'),
                     encoding="utf-8")
        cat = catalog.load()
        groups = {t.name: cat["mcp"][t.name]["group"] for t in TOOLS}
        bad = tiers.commands_not_loading(pkg, TOOLS, groups, tiers.core_tool_names())
        self.assertIn("stacks.md: stacks_list", bad)

    def test_no_tier_is_typed_in_the_source(self):
        """The class: a tier is derived. No registry decoration or catalog source assigns one."""
        import re
        typed = re.compile(r"""["']?\btier["']?\s*[:=]\s*["'](?:core|on-request)["']""")
        found = []
        for rel, ab in _support.iter_files(str(PKG), corpus=_support.SHIPS):
            if rel.endswith(".py") and typed.search(Path(ab).read_text(encoding="utf-8")):
                found.append(rel)
        self.assertEqual([], found)

    def test_the_fixed_members_are_core(self):
        core = set(tiers.core_tool_names())
        for n in hc.PROBE_TOOLS + tiers.ROUTER_TOOLS + tiers.REVIEW_PAGE_TOOLS:
            self.assertIn(n, core)

    def test_a_tool_marked_core_by_hand_reds(self):
        import copy
        cat = copy.deepcopy(catalog.load())
        on_request = next(n for n, t in cat["mcp"].items() if t["tier"] != "core")
        cat["mcp"][on_request]["tier"] = "core"
        self.assertNotEqual(tiers.derive_core(PKG, tools=TOOLS, units=cat["units"]),
                            _catalog_core(cat))

    def test_a_body_naming_vault_pull_makes_it_core(self):
        self.assertNotIn("vault_pull", tiers.core_tool_names())
        pkg = _pkg_copy(self)
        p = pkg / "skills" / "session" / "SKILL.md"
        p.write_text(p.read_text(encoding="utf-8") + "\nThen call `vault_pull`.\n", encoding="utf-8")
        self.assertIn("vault_pull", tiers.derive_core(pkg, tools=TOOLS, units=catalog.load()["units"]))

    def test_a_body_that_loads_the_group_first_keeps_it_on_request(self):
        pkg = _pkg_copy(self)
        p = pkg / "skills" / "session" / "SKILL.md"
        p.write_text(p.read_text(encoding="utf-8") + '\nCall `tools_load("team")`, then `vault_pull`.\n',
                     encoding="utf-8")
        self.assertNotIn("vault_pull", tiers.derive_core(pkg, tools=TOOLS,
                                                         units=catalog.load()["units"]))


class TheListingInProcess(unittest.TestCase):
    def setUp(self):
        tiers.reset_loaded()
        self.addCleanup(tiers.reset_loaded)

    def test_core_first_then_a_group_then_all(self):
        self.assertEqual(tiers.core_tool_names(), tiers.listed_tools())
        out = tiers.tools_load(group="team")
        self.assertIn("vault_pull", out["added"])
        tiers.tools_load(group="all")
        self.assertEqual(sorted(tool_names()), tiers.listed_tools())

    def test_an_unknown_group_is_refused(self):
        with self.assertRaises(Exception):
            tiers.tools_load(group="nope")


@requires_mcp_sdk
class OverStdio(unittest.TestCase):
    def test_first_list_is_core_then_all_and_unlisted_tools_are_callable(self):
        d = tempfile.mkdtemp(prefix="r1-tiers-stdio-")
        self.addCleanup(shutil.rmtree, d, True)
        cl = hc.StdioMcpClient([sys.executable, "-m", "mokata.mcp_server"], d, _env(), 60.0)
        cl.start()
        try:
            first = cl.list_tools()
            self.assertEqual(sorted(tiers.core_tool_names()), sorted(first))
            self.assertTrue(set(hc.PROBE_TOOLS) <= set(first))
            self.assertNotIn("vault_list", first)
            res = cl.request("tools/call", {"name": "vault_list", "arguments": {"path": d}})
            self.assertIn("content", res, "an unlisted tool must still answer")
            seen = len(cl.notes)
            cl.call("tools_load", {"group": "all"})
            self.assertIn(hc.LIST_CHANGED, cl.notes[seen:])
            self.assertEqual(sorted(tool_names()), sorted(cl.list_tools()))
        finally:
            cl.close()


_FLAT = textwrap.dedent('''
    import json, sys
    def reply(i, result): sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": i, "result": result}) + "\\n"); sys.stdout.flush()
    ALL = json.loads(sys.argv[1])
    for line in sys.stdin:
        m = json.loads(line)
        if "id" not in m: continue
        if m["method"] == "initialize": reply(m["id"], {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "flat"}})
        elif m["method"] == "tools/list": reply(m["id"], {"tools": [{"name": n} for n in ALL]})
        else: reply(m["id"], {"content": [{"type": "text", "text": "{}"}]})
''')


class C3GradesBothListings(unittest.TestCase):
    def test_a_server_listing_everything_first_fails_c3(self):
        d = tempfile.mkdtemp(prefix="r1-c3-")
        self.addCleanup(shutil.rmtree, d, True)
        script = os.path.join(d, "flat.py")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(_FLAT)
        cl = hc.StdioMcpClient([sys.executable, script, json.dumps(tool_names())], d, None, 20.0)
        cl.start()
        try:
            r = hc._c3(cl, tool_names(), tiers.core_tool_names())
        finally:
            cl.close()
        self.assertEqual(hc.FAIL, r.status)
        self.assertIn("first (the core tier)", r.detail)


if __name__ == "__main__":
    unittest.main()
