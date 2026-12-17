"""0.0.30 lane D (FR-1) — the plan the human approves IS the plan that runs.

  SameRows   `setup --preview` prints the plan `--yes` executes, row for row, and names its digest;
             the run prints the same plan text first (M17).
  WritesNothing  a preview leaves the tree byte-identical.
  CliPreview the CLI route's preview lists the harness plan, the mode's actions with their costs
             and the tour, and writes nothing.
"""
from __future__ import annotations

import io
import os
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)


def _snapshot(d):
    out = {}
    for dirpath, _dirs, files in os.walk(_support.fixture_root(d)):
        for n in files:
            p = os.path.join(dirpath, n)
            with open(p, "rb") as fh:
                out[p] = fh.read()
    return out


class _Repo(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        repo = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.addCleanup(repo.cleanup)
        self.home, self.d = os.path.realpath(home.name), os.path.realpath(repo.name)
        with open(os.path.join(self.d, "app.py"), "w", encoding="utf-8") as fh:
            fh.write("def main():\n    return 1\n")
        from mokata.knowledge import crg_build
        p = mock.patch.object(crg_build, "ensure_building",
                              side_effect=lambda *a, **k: crg_build.BuildStatus(
                                  crg_build.BUILDING, started=0.0))
        p.start()
        self.addCleanup(p.stop)

    def run_cli(self, *argv, plugin=True):
        from mokata.cli import main
        env = {"HOME": self.home, "USERPROFILE": self.home}
        if plugin:
            env["MOKATA_VIA_PLUGIN"] = "1"
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env), redirect_stdout(out), redirect_stderr(err):
            rc = main(list(argv))
        return rc, out.getvalue(), err.getvalue()


class SameRows(_Repo):
    def test_the_previewed_plan_is_the_executed_plan(self):
        base = ("setup", "claude", "--mode", "seatbelt", "--plugin", "--path", self.d)
        rc, preview, _err = self.run_cli(*base, "--preview")
        self.assertEqual(0, rc)
        digest = re.search(r"plan ([0-9a-f]{12}) — nothing was written", preview).group(1)
        plan_text = preview.split(f"\nplan {digest}")[0].rstrip("\n")
        rc, run, err = self.run_cli(*base, "--yes", "--plan", digest)
        self.assertEqual(0, rc, run + err)
        self.assertTrue(run.startswith(plan_text), "the run printed a different plan")
        for row in ("Initialize mokata in this repo:", "The seatbelt mode:", "Then:",
                    "run the tour on this repo"):
            self.assertIn(row, plan_text)


class WritesNothing(_Repo):
    def test_a_plugin_preview_writes_nothing(self):
        before = _snapshot(self.d)
        rc, _out, _err = self.run_cli("setup", "claude", "--mode", "full", "--plugin",
                                      "--path", self.d, "--preview")
        self.assertEqual(0, rc)
        self.assertEqual(before, _snapshot(self.d))

    def test_a_cli_preview_writes_nothing_and_shows_the_whole_run(self):
        before = _snapshot(self.d)
        rc, out, err = self.run_cli("setup", "claude", "--mode", "full", "--path", self.d,
                                    "--scope", "project", "--preview", plugin=False)
        self.assertEqual(0, rc, out + err)
        self.assertEqual(before, _snapshot(self.d))
        self.assertIn("run the tour on this repo", out)
        self.assertNotIn("meaning-search index", out, "setup builds no meaning index (J14)")


if __name__ == "__main__":
    unittest.main()
