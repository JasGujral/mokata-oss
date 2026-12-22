"""0.0.30 TR-1 (lane B) — setup writes Claude Code deny rules for the human acts, strips exactly
them, and doctor says when they are missing (B §3.2; matrix row 9). J5: the in-chat `approve` MCP
tool is deleted, so no approve `ask` rule is written on any route and no approve tool is served.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

import _tr_support as T
from mokata import harness_merge
from mokata import harness_apply
from mokata import human_acts as H
from mokata.harness_paths import MCP_TOOL_PERMISSION


def _settings(d, data=None):
    p = Path(d) / ".claude" / "settings.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    if data is not None:
        p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return p


class SetupDenyRules(unittest.TestCase):

    def test_the_rules_are_generated_from_the_acts(self):
        rules = H.deny_rules()
        for needle in ("Bash(mokata approve *)", "Bash(mokata gate override *)",
                       "Bash(mokata progress test-run *)", "Bash(python -m mokata approve *)",
                       "Bash(uvx mokata approve *)",
                       "Bash(mokata config set settings.python *)",
                       "Bash(mokata config set settings.baseline.test_command *)",
                       "Edit(.mokata/manifest.json)"):
            self.assertIn(needle, rules)
        self.assertEqual(len(rules), len(set(rules)))

    def test_merge_writes_them_idempotently_beside_the_users_own(self):
        d = T.private_dir()
        p = _settings(d, {"permissions": {"deny": ["Bash(rm -rf /)"], "allow": ["Bash(ls)"]}})
        harness_merge._merge_grant(p)
        once = p.read_text(encoding="utf-8")
        harness_merge._merge_grant(p)
        self.assertEqual(once, p.read_text(encoding="utf-8"))
        perms = json.loads(once)["permissions"]
        self.assertEqual("Bash(rm -rf /)", perms["deny"][0])
        for r in H.deny_rules():
            self.assertIn(r, perms["deny"])
        self.assertIn(MCP_TOOL_PERMISSION, perms["allow"])

    def test_no_approve_ask_rule_and_no_approve_tool(self):
        d = T.private_dir()
        p = _settings(d, {})
        harness_merge._merge_grant(p)
        data = json.loads(p.read_text(encoding="utf-8"))
        self.assertNotIn("ask", data["permissions"])
        from mokata.mcp import registry as mcp_registry
        names = [t.name for t in mcp_registry.TOOLS]
        self.assertNotIn("approve", names)
        self.assertFalse(any(t.kind == "approve" for t in mcp_registry.TOOLS))

    def test_strip_is_byte_clean(self):
        d = T.private_dir()
        original = {"permissions": {"deny": ["Bash(rm -rf /)"], "allow": ["Bash(ls)"]},
                    "theme": "dark"}
        p = _settings(d, original)
        before = p.read_text(encoding="utf-8")
        added = harness_merge._merge_grant(p)
        data = json.loads(p.read_text(encoding="utf-8"))
        self.assertTrue(harness_merge._strip_grant(data, added))
        self.assertEqual(json.loads(before), data)

    def test_mcp_install_route_writes_them_too(self):
        d = T.make_repo()
        harness_merge.mcp_install("project", root=d, home=T.private_dir())
        data = json.loads((Path(d) / ".claude" / "settings.json").read_text(encoding="utf-8"))
        for r in H.deny_rules():
            self.assertIn(r, data["permissions"]["deny"])

    def test_no_grant_writes_no_deny(self):
        d = T.make_repo()
        harness_merge.mcp_install("project", root=d, home=T.private_dir(), grant=False)
        self.assertFalse((Path(d) / ".claude" / "settings.json").exists())


class DoctorSeesMissingDeny(unittest.TestCase):
    """Drift: wired hooks + the allow-grant without the deny set is reported, with the remedy."""

    def test_wiring_drift_names_the_missing_deny_rules(self):
        from mokata import hook_wiring as W
        d = T.make_repo()
        home = T.private_dir()
        harness_apply.setup_harness("claude", d, "project", "standard", True, assume_yes=True, home=home,
                         out=lambda *_: None)
        self.assertNotIn(W.DRIFT_DENY, W.wiring_drift(d, home).codes)
        p = Path(d) / ".claude" / "settings.json"
        data = json.loads(p.read_text(encoding="utf-8"))
        data["permissions"]["deny"] = []
        p.write_text(json.dumps(data), encoding="utf-8")
        drift = W.wiring_drift(d, home)
        self.assertIn(W.DRIFT_DENY, drift.codes)
        self.assertIn("mokata setup claude", W.wiring_drift_line(drift))


if __name__ == "__main__":
    unittest.main()
