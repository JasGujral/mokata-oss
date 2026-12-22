"""Stage 54e — full Claude-Code command parity (enforced).

Every USER-FACING mokata CLI command must be reachable from inside Claude Code — a
`/mokata:` slash command and/or a native MCP tool — OR be an explicitly exempted piece of
install/diagnostic plumbing. The coverage matrix in `mokata.parity` is the single source of
truth; this test is the CI drift guard that makes the rule self-enforcing:

  * the CLI command set is DERIVED from the live argparse parser (not hand-listed);
  * every command has a declared surface OR an explicit exemption — else the guard FAILS,
    naming the offender (proven genuinely-failing by planting a fake un-surfaced command);
  * every MCP tool the matrix references actually exists and is registered read/write as
    declared;
  * the Stage 54e new READ tools are read-only; the new WRITE tools are human-gated
    (propose-only without approval; a secret is hard-blocked even when approved);
  * each new slash template exists, is namespaced, and is marker-prefixed.
"""

import os
import tempfile
import unittest

import _support  # noqa: F401  (puts src/ on the path)
from _support import mcp_commit   # SI.3: propose -> a HUMAN approves out-of-band -> redeem by id

from mokata.mcp import tools_read, tools_sessions, tools_write
from mokata.mcp import registry as mcp_registry
from mokata import parity
from mokata.config import Surface

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMMANDS_DIR = os.path.join(ROOT, "src", "mokata", "templates", "commands")

# The install/diagnostic plumbing intentionally CLI-or-hook. `setup` was here at Stage 54e but
# gained an in-harness surface (the /mokata:setup guided wizard) at Stage 56, so it's no longer
# exempt — the rest remain shell/hook-only plumbing. `release-check` (Stage 61b) is release
# plumbing run from the shell/CI during a release cut — the version mirror of `validate`.
# `worktree` WAS here at WT.S1 (`git worktree add` is a durable git/filesystem action gated via
# the CLI's fail-closed read_yes_no path), but WT-LIST (FR-WT-1, 0.0.16) gave the command a
# read-only in-harness surface — the `worktree_list` MCP tool — so it is no longer exempt, the
# same way `setup` stopped being exempt at Stage 56. The CREATE half's rationale is unchanged and
# now lives on the matrix entry's `note`: it is disclosed, not silent.
EXEMPT = {"unsetup", "harness", "route", "detect", "validate", "bootstrap",
          "release-check", "branch-protection-check", "bench", "graph",
          # DG-7 (0.0.16) — `release-notes-check` is the disclosure twin of `release-check`:
          # a pure/offline cut preflight asserting RELEASE_NOTES.md announces the tag and
          # carries every fact CHANGELOG.md declares under `### Known limitations`. Run from
          # the shell by release.sh and by the tag-triggered workflow; there is no in-harness
          # workflow it belongs to, for the same reason `release-check` has none.
          "release-notes-check",
          # SIMP.S2 — `migrate` is one-time deprecation→canonical migration run from the shell; the
          # in-harness deprecation WARN detects+points at it (the `worktree` detect-and-offer
          # pattern), so it is disclosed, not a silent gap. Removed with the channels.
          "migrate",
          # SI.1 — `gate` (run-state gate status + P14 override) is exempt BY DESIGN, and this is
          # the one exemption that is a security property rather than plumbing: giving the override
          # an MCP tool or a slash command would let the MODEL clear the very gate that constrains
          # it, turning SI.1's structural block back into advice. It stays a human act at a
          # terminal. See parity.py's rationale.
          "gate",
          # SI.3 — `approve` (mint the out-of-band human approval for a durable MCP write) is exempt
          # for the SAME security reason as `gate`: a model-invocable approve would let the MODEL
          # approve its own writes. The old `approve=true` tool param WAS exactly that surface — a
          # consent flag the model typed itself — and closing it is the whole point of SI.3. The
          # approval must be minted by a human at a terminal; the model may only REFERENCE it by id
          # (the write tools' propose path is its in-harness surface). See parity.py's rationale.
          "approve",
          # SECRET-IGNORE — `secret` (record an entropy-layer false positive) is exempt for the
          # SAME security reason as `gate` and `approve`: a model-invocable ignore would let the
          # MODEL suppress the very secret finding that constrains it. It is also where a
          # RECOGNISED credential shape is refused by name, so the CLI being the only entry is
          # what a laundering attempt would have to route around. Not a silent gap: the block
          # message on BOTH surfaces prints the exact command, and doctor names the active count
          # (the `worktree` detect-and-offer pattern). See parity.py's rationale.
          "secret"}
# The new in-harness surfaces this stage adds.
NEW_READ_TOOLS = ("rules", "skills", "suggest", "lat_check", "index_status",
                  "baseline", "sessions", "config_get", "export_preview")
NEW_WRITE_TOOLS = ("config_set", "export_stack")
NEW_SLASH = ("enter", "exec", "chain", "playbook", "resume", "update", "skill-author")

# Assembled from fragments so no literal credential string lives in this file (mokata's own
# secret-guard hook would otherwise block writing/committing it — exactly the thing under test).
_SECRET_DSN = "postgres://app_user" + ":" + "tok3n_pw" + "@" + "db.internal:5432/app"


def _repo(d, profile="standard"):
    from mokata.init import init_repo
    init_repo(root=d, profile=profile, assume_yes=True, out=lambda _: None)
    return Surface.load(d)


def _state_snapshot(surface):
    root = surface.state.root
    return sorted(os.listdir(_support.fixture_root(root))) if os.path.isdir(root) else []


# ===================================================================== the parity guard
class TestParityGuard(unittest.TestCase):
    def test_every_cli_command_is_declared(self):
        cli = parity.cli_command_names()
        self.assertTrue(cli, "no subcommands parsed — parser shape changed?")
        missing = sorted(cli - set(parity.SURFACE_MATRIX))
        self.assertEqual(missing, [],
                         f"CLI commands with no entry in the surface matrix: {missing}")

    def test_no_stale_matrix_entries(self):
        stale = sorted(set(parity.SURFACE_MATRIX) - parity.cli_command_names())
        self.assertEqual(stale, [],
                         f"matrix entries for commands that don't exist: {stale}")

    def test_every_command_is_reachable_or_exempt(self):
        report = parity.verify_parity()
        self.assertTrue(report.ok, report.render())

    def test_report_renders_ok(self):
        self.assertIn("parity OK", parity.verify_parity().render())

    def test_exempt_set_matches_the_classified_plumbing(self):
        exempt = {n for n, s in parity.SURFACE_MATRIX.items() if s.exempt}
        self.assertEqual(exempt, EXEMPT,
                         "the exempted plumbing set drifted from the Stage 54e classification")

    def test_every_exemption_has_a_rationale(self):
        for name in EXEMPT:
            reason = parity.SURFACE_MATRIX[name].exempt
            self.assertTrue(reason and len(reason) > 20,
                            f"exemption for '{name}' lacks a real one-line rationale")

    def test_exempt_commands_have_no_in_harness_surface(self):
        # An exemption means intentionally CLI/hook-only — never also a silent surface.
        for name in EXEMPT:
            self.assertFalse(parity.SURFACE_MATRIX[name].in_harness,
                             f"'{name}' is exempt yet also declares an in-harness surface")

    # ---- the proof: the guard genuinely FAILS on an un-surfaced command, then passes ----
    def test_guard_fails_on_a_planted_unsurfaced_command(self):
        original = parity.cli_command_names
        try:
            parity.cli_command_names = lambda: original() | {"frobnicate"}
            report = parity.verify_parity()
            self.assertFalse(report.ok, "guard MUST fail on an un-surfaced CLI command")
            self.assertIn("frobnicate", report.undeclared)
            self.assertIn("frobnicate", report.render())
        finally:
            parity.cli_command_names = original
        # revert → green again (not a no-op guard)
        self.assertTrue(parity.verify_parity().ok)

    def test_guard_fails_on_a_declared_but_unreachable_command(self):
        # A matrix entry with neither a surface nor an exemption is a silent gap → caught.
        real = next(iter(parity.cli_command_names()))
        bare = parity.CommandSurface(real)          # no slash, no mcp, no exempt
        self.assertFalse(bare.covered)
        saved = parity.SURFACE_MATRIX[real]
        try:
            parity.SURFACE_MATRIX[real] = bare
            report = parity.verify_parity()
            self.assertFalse(report.ok)
            self.assertIn(real, report.uncovered)
        finally:
            parity.SURFACE_MATRIX[real] = saved
        self.assertTrue(parity.verify_parity().ok)


# ===================================================================== matrix <-> reality
class TestMatrixMatchesReality(unittest.TestCase):
    def test_declared_mcp_tools_all_exist(self):
        declared = parity.declared_mcp_tools()
        registered = set(mcp_registry.tool_names())
        missing = sorted(declared - registered)
        self.assertEqual(missing, [],
                         f"matrix references MCP tools that aren't registered: {missing}")

    def test_declared_read_tools_are_registered_read(self):
        reads = set(mcp_registry.read_tool_names())
        for s in parity.SURFACE_MATRIX.values():
            for t in s.mcp_read:
                self.assertIn(t, reads, f"{t} declared read but not a registered read tool")

    def test_declared_write_tools_are_registered_write(self):
        writes = set(mcp_registry.write_tool_names())
        for s in parity.SURFACE_MATRIX.values():
            for t in s.mcp_write:
                self.assertIn(t, writes, f"{t} declared write but not a registered write tool")

    def test_new_surfaces_are_present(self):
        for t in NEW_READ_TOOLS:
            self.assertIn(t, mcp_registry.read_tool_names())
        for t in NEW_WRITE_TOOLS:
            self.assertIn(t, mcp_registry.write_tool_names())


# ===================================================================== new READ tools
class TestNewReadTools(unittest.TestCase):
    def test_rules(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            res = tools_read.rules(path=d)
            self.assertIn("tiers", res)
            self.assertIsInstance(res["proposals"], list)

    def test_skills_catalog_and_detail(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            cat = tools_read.skills(path=d)
            self.assertTrue(cat["skills"])
            detail = tools_read.skills(path=d, name="spec")
            self.assertEqual(detail["name"], "spec")
            self.assertIn("gate", detail)

    def test_suggest_never_runs(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            res = tools_read.suggest(path=d, fresh=True)
            self.assertIn("suggestions", res)

    def test_lat_check(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            res = tools_read.lat_check(path=d)
            self.assertIn("has_drift", res)

    def test_index_status_read_only(self):
        with tempfile.TemporaryDirectory() as d:
            surface = _repo(d)
            before = _state_snapshot(surface)
            res = tools_read.index_status(path=d)
            self.assertIn("built", res)
            self.assertIn("uses_graph", res)
            # read-only: status (a diff) must NOT create/refresh the persisted index
            self.assertEqual(before, _state_snapshot(surface))

    def test_baseline_degrades_clean(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            res = tools_read.baseline(path=d)
            self.assertIn("ok", res)     # MCP-R.D1b: concise default answers with `ok` (report opt-in)

    def test_sessions_empty_state(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            res = tools_sessions.sessions(path=d)
            self.assertEqual(res["count"], 0)
            self.assertEqual(res["sessions"], [])

    def test_export_preview_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            from mokata import MOKATA_DIR
            from mokata.share import SHARE_FILENAME
            _repo(d)
            dest = os.path.join(d, MOKATA_DIR, SHARE_FILENAME)
            res = tools_sessions.export_preview(path=d)
            self.assertEqual(res["dest"], dest)
            self.assertIn("preview", res)
            self.assertFalse(os.path.exists(dest), "preview must not write the stack file")

    def test_config_get(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            res = tools_sessions.config_get(path=d, key="profile")
            self.assertTrue(res["found"])
            self.assertEqual(res["value"], "standard")


# ===================================================================== new WRITE tools
class TestConfigSetGated(unittest.TestCase):
    def test_propose_only_without_approval(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            res = tools_write.config_set(path=d, key="settings.ux.progress", value="ide")
            self.assertEqual(res["status"], "proposed")
            self.assertNotEqual(res.get("committed"), True)
            # nothing was written
            self.assertFalse(tools_sessions.config_get(path=d, key="settings.ux.progress")["found"])

    def test_approve_commits(self):
        # SI.3: only a HUMAN-minted approval commits — mcp_commit drives the real round-trip
        # (propose -> `mokata approve <id>` -> redeem by id).
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            res = mcp_commit(tools_write.config_set, path=d, key="settings.ux.progress",
                             value="ide")
            self.assertTrue(res["committed"])
            got = tools_sessions.config_get(path=d, key="settings.ux.progress")
            self.assertEqual(got["value"], "ide")

    def test_secret_is_hard_blocked_even_when_approved(self):
        # the approval is REAL (human-minted, SI.3) and still cannot license a credential — a
        # security block is not a methodology gate.
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            res = mcp_commit(tools_write.config_set, path=d, key="tools.pg.config.dsn",
                             value=_SECRET_DSN)
            self.assertFalse(res.get("committed", False))
            self.assertEqual(res["status"], "blocked")
            self.assertTrue(res["findings"])
            # the secret never reached the manifest
            self.assertFalse(tools_sessions.config_get(path=d, key="tools.pg.config.dsn")["found"])


class TestExportStackGated(unittest.TestCase):
    def _dest(self, d):
        from mokata import MOKATA_DIR
        from mokata.share import SHARE_FILENAME
        return os.path.join(d, MOKATA_DIR, SHARE_FILENAME)

    def test_propose_only_without_approval(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            res = tools_write.export_stack(path=d)
            self.assertEqual(res["status"], "proposed")
            self.assertFalse(os.path.exists(self._dest(d)))

    def test_approve_writes_the_stack(self):
        # SI.3: the write lands only under a HUMAN-minted approval (mcp_commit round-trip).
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            res = mcp_commit(tools_write.export_stack, path=d)
            self.assertTrue(res["committed"])
            self.assertTrue(os.path.exists(self._dest(d)))


# ===================================================================== new slash templates
class TestNewSlashTemplates(unittest.TestCase):
    MARKER = "mokata ·"

    def _read(self, name):
        with open(os.path.join(COMMANDS_DIR, f"{name}.md"), encoding="utf-8") as fh:
            return fh.read()

    def test_each_template_exists(self):
        for name in NEW_SLASH:
            self.assertTrue(os.path.exists(os.path.join(COMMANDS_DIR, f"{name}.md")),
                            f"{name}.md missing")

    def test_namespaced_and_marker_prefixed(self):
        for name in NEW_SLASH:
            md = self._read(name)
            self.assertIn(f"name: {name}", md)
            self.assertIn(f"description: {self.MARKER}", md)


if __name__ == "__main__":
    unittest.main()
