"""0.0.30 lane D (FR-1) — the plugin route's ONE gated step: `/mokata:setup full`.

  NoDuplicateWiring  on the plugin route, init and setup write no project hooks, statusLine, MCP
                     grant, `.mcp.json`, commands or skills — only the worktree rows. No project
                     settings file names `mokata-hook` or `mokata-mcp` (M1).
  OneApproval        `--yes` asks nothing; without it the human is asked exactly once; a plan
                     digest that is not the previewed one refuses and writes nothing.
  NoDownloadInBash   the template checks the plugin env OFFLINE, and on a cold cache prints the
                     door's downloading line and stops — the download never runs inside a Bash
                     call (M19); init.md has no harness-wiring step on the plugin route (M2).
  ToldOnce           every surface names the slash command, never the uvx line (M3); the launcher's
                     reconnect line is the door's.
"""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)

from mokata import fixes

TEMPLATES = Path(__file__).resolve().parent.parent / "src" / "mokata" / "templates" / "commands"


def _run(argv, env):
    from mokata.cli import main
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, env, clear=False), redirect_stdout(out), redirect_stderr(err):
        rc = main(argv)
    return rc, out.getvalue(), err.getvalue()


class _Home(unittest.TestCase):
    """A clean HOME and repo per test; the plugin route by env, as the template runs it."""

    def setUp(self):
        home = tempfile.TemporaryDirectory()
        repo = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.addCleanup(repo.cleanup)
        self.home, self.d = os.path.realpath(home.name), os.path.realpath(repo.name)
        self.env = {"HOME": self.home, "USERPROFILE": self.home, "MOKATA_VIA_PLUGIN": "1",
                    "PATH": ""}
        from mokata.knowledge import crg_build
        p = mock.patch.object(crg_build, "ensure_building",
                              side_effect=lambda *a, **k: crg_build.BuildStatus(
                                  crg_build.BUILDING, started=0.0))
        p.start()
        self.addCleanup(p.stop)

    def setup(self, *extra):
        return _run(["setup", "claude", "--mode", "seatbelt", "--plugin", "--path", self.d,
                     *extra], self.env)


class NoDuplicateWiring(_Home):
    def test_setup_writes_only_the_worktree_rows(self):
        rc, out, err = self.setup("--yes")
        self.assertEqual(0, rc, out + err)
        self.assertTrue(os.path.isdir(os.path.join(self.d, ".mokata")))
        claude = Path(self.d, ".claude")
        for gone in ("commands", "skills"):
            self.assertFalse((claude / gone).exists(), gone)
        self.assertFalse(Path(self.d, ".mcp.json").exists())
        for name in ("settings.json", "settings.local.json"):
            p = claude / name
            if p.exists():
                text = p.read_text(encoding="utf-8")
                data = json.loads(text)
                for key in ("hooks", "statusLine", "enabledMcpjsonServers"):
                    self.assertNotIn(key, data, f"{name} carries {key}")
                self.assertNotIn("mokata-hook", text)
                self.assertNotIn("mokata-mcp", text)

    def test_init_never_wires_the_harness_on_the_plugin_route(self):
        import argparse
        from mokata.cli_commands.setup import init_wires_harness
        self.assertFalse(init_wires_harness(argparse.Namespace(plugin=True, yes=True)))
        with mock.patch.dict(os.environ, {"MOKATA_VIA_PLUGIN": "1"}):
            self.assertFalse(init_wires_harness(argparse.Namespace(yes=True)))


class OneApproval(_Home):
    def test_yes_asks_nothing(self):
        with mock.patch("mokata.harness_setup._default_confirm",
                        side_effect=AssertionError("asked under --yes")):
            rc, out, err = self.setup("--yes")
        self.assertEqual(0, rc, out + err)

    def test_without_yes_the_human_is_asked_once(self):
        asked = []
        with mock.patch("mokata.harness_setup._default_confirm",
                        side_effect=lambda prompt: asked.append(prompt) or True):
            rc, out, err = self.setup()
        self.assertEqual(0, rc, out + err)
        self.assertEqual(1, len(asked))

    def test_a_declined_plan_writes_nothing(self):
        with mock.patch("mokata.harness_setup._default_confirm", return_value=False):
            rc, _out, _err = self.setup()
        self.assertEqual(1, rc)
        self.assertEqual([], os.listdir(self.d))

    def test_a_plan_that_is_not_the_previewed_one_refuses(self):
        rc, _out, err = self.setup("--yes", "--plan", "000000000000")
        self.assertEqual(1, rc)
        self.assertIn("refused", err)
        self.assertEqual([], os.listdir(self.d))


class NoDownloadInBash(unittest.TestCase):
    def test_the_template_probes_offline_and_stops_on_a_cold_cache(self):
        text = (TEMPLATES / "setup.md").read_text(encoding="utf-8")
        probes = [ln for ln in text.splitlines() if ln.lstrip().startswith("uvx ")]
        self.assertTrue(probes, "the plugin branch probes the env")
        for ln in probes:
            self.assertIn("--offline", ln, "a uvx call in the template would download in Bash")
        self.assertGreaterEqual(text.count("`600000`"), 2, "both Bash calls lift the ceiling")

    def test_init_has_no_harness_wiring_step_on_the_plugin_route(self):
        text = (TEMPLATES / "init.md").read_text(encoding="utf-8")
        self.assertNotIn("5b", text)
        self.assertIn("/mokata:setup", text)


class ToldOnce(unittest.TestCase):
    def test_every_surface_names_the_slash_command_not_uvx(self):
        from mokata import adoption_modes as A
        cmds = A.finish_commands_for("full", packages_missing=True, mokata_on_path=False,
                                     unwired=True, via_plugin=True)
        self.assertEqual(("/mokata:setup full",), cmds)
        with mock.patch.dict(os.environ, {"MOKATA_VIA_PLUGIN": "1"}):
            self.assertEqual("/mokata:setup full", A.setup_command_for("full"))
        from mokata.bootstrap import SETUP_OFFER
        self.assertIn("`/mokata:setup full`", SETUP_OFFER)
        self.assertNotIn("uvx", SETUP_OFFER)

    def test_the_downloading_and_reconnect_lines_are_the_doors(self):
        from mokata import plugin_runtime as PR
        line = PR.first_session_line(env={"CLAUDE_PLUGIN_ROOT": "/p"}, uvx="/u/uvx")
        if line is not None:
            self.assertIn(fixes.render(fixes.fix_for("plugin-env", "downloading")), line)
        reconnect = fixes.fix_for("mcp", "reconnect", fixes.ROUTE_PLUGIN)
        self.assertEqual("/mcp", reconnect.command)
        self.assertIn("Reconnect", reconnect.cost)


class ClosingBlock(unittest.TestCase):
    """r2 — the plugin route's closing block: the reconnect line appears exactly when the plugin's
    MCP server's first start failed (V24), and no mode's block names a CLI-only `mokata` command
    there is no binary for (L4)."""

    def _closing(self, mode, failed):
        import argparse
        from mokata.cli_commands import setup as S
        with tempfile.TemporaryDirectory() as d, \
                mock.patch("mokata.tour.build_tour", return_value="TOUR"), \
                mock.patch.object(S, "_mcp_failed", return_value=failed), \
                redirect_stdout(io.StringIO()) as out:
            S._finish_first_run(argparse.Namespace(path=d, plugin=True), mode,
                                mock.Mock(graph_build_due=False, only_install_left=False,
                                          complete=True))
        return out.getvalue()

    def test_a_failed_first_connect_names_the_doors_reconnect(self):
        line = fixes.render(fixes.fix_for("mcp", "reconnect", fixes.ROUTE_PLUGIN))
        self.assertIn(line, self._closing("seatbelt", True))
        self.assertNotIn(line, self._closing("seatbelt", False))

    def test_no_mode_names_a_cli_only_command_on_the_plugin_route(self):
        import re
        for mode in ("seatbelt", "memory", "full"):
            with self.subTest(mode=mode):
                text = self._closing(mode, False)
                from mokata.cli import build_parser
                verbs = "|".join(sorted(build_parser()._subparsers._group_actions[0].choices))
                self.assertIsNone(re.search(r"(^|[\s`(])mokata (%s)\b" % verbs, text), text)
                self.assertNotRegex(text, r"(^|\s)/(brainstorm|onboard)\b",
                                    "a bare slash command does not exist on the plugin route")


if __name__ == "__main__":
    unittest.main()
