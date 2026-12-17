"""0.0.30 D (FR-5) — unsetup removes what setup MARKED or RECORDED, and says what it left behind.

The rule under test:
  * a file mokata wrote carries mokata's mark, and unsetup removes it BY THE MARK — a command an
    older release wrote is removed too, and a user's own unmarked command survives (ByMark);
  * a JSON value mokata inserted (a permission entry, the enabled server, a hook block) is removed
    only because setup RECORDED inserting it, never because it matches — a user's identical entry
    that was there first survives (ByRecord);
  * with the record gone (`mokata reset` ran first), value entries are listed, not removed
    (LedgerGone);
  * setup then unsetup on a repo with nothing of mokata's leaves the tree byte-identical outside
    `.mokata/` (ByteIdentical);
  * every row of `WIRING` has a strip, and every path setup writes belongs to a row (BothDirections);
  * the last block names what was left behind, with its size and one command each (LeftBehind).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import _support  # noqa: F401  (puts src/ on the path)
from _support import fixture_root  # noqa: E402
from mokata.repo_paths import name_of  # noqa: E402

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mokata import harness_setup as HS
from mokata import harness_apply
from mokata import human_acts
from mokata.harness_paths import MCP_TOOL_PERMISSION

QUIET = lambda _s: None  # noqa: E731


def _clean_home(cls):
    """A clean HOME for the whole class (the left-behind walk reads `~/.mokata`)."""
    home = tempfile.mkdtemp(prefix="mokata-d-unsetup-home-")
    patcher = mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home})
    patcher.start()
    cls.addClassCleanup(patcher.stop)
    cls.addClassCleanup(shutil.rmtree, home, True)
    # Neither route's environment leaks in from the host: the plugin route is chosen per test.
    for var in ("CLAUDE_PLUGIN_ROOT", "MOKATA_VIA_PLUGIN", "CLAUDE_PLUGIN_DATA"):
        p = mock.patch.dict(os.environ)
        p.start()
        os.environ.pop(var, None)
        cls.addClassCleanup(p.stop)
    return home


def _tool_env(kind="uv"):
    d = tempfile.mkdtemp(prefix="mokata-d-toolenv-")
    marker = "uv-receipt.toml" if kind == "uv" else "pipx_metadata.json"
    Path(d, marker).write_text("x" * 100, encoding="utf-8")
    Path(d, "lib").mkdir()
    Path(d, "lib", "mod.py").write_text("y" * 300, encoding="utf-8")
    return d


class _Repo(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.home = _clean_home(cls)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.prefix = _tool_env()
        self.addCleanup(shutil.rmtree, self.prefix, True)
        no_model = mock.patch.object(harness_apply, "_model_cache_dir", return_value=None)
        no_model.start()
        self.addCleanup(no_model.stop)

    def settings(self):
        return Path(self.root, ".claude", "settings.json")

    def read_settings(self):
        p = self.settings()
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}

    def setup_claude(self):
        return harness_apply.setup_harness("claude", root=self.root, home=self.home, assume_yes=True,
                                out=QUIET)

    def unsetup(self, harness="claude", out=QUIET):
        return harness_apply.unsetup_harness(harness, root=self.root, home=self.home, assume_yes=True,
                                  out=out, env_prefix=self.prefix)


def _marked(name, desc="mokata · a command an older mokata wrote"):
    return f"---\nname: {name}\ndescription: {desc}\n---\nbody\n"


class UnsetupDerivedByMark(_Repo):

    def test_a_stale_marked_command_goes_and_the_users_own_commands_stay(self):
        self.setup_claude()
        cmds = Path(self.root, ".claude", "commands")
        stale = cmds / "retired-in-0-0-12.md"
        stale.write_text(_marked("retired-in-0-0-12"), encoding="utf-8")
        own_doctor = cmds / "doctor.md"
        own_doctor.write_text("---\ndescription: my own doctor\n---\nmine\n", encoding="utf-8")
        # a user's own file at a name mokata ALSO writes, rewritten by the user after setup: no mark
        own_spec = cmds / "spec.md"
        own_spec.write_text("my own spec command, no frontmatter\n", encoding="utf-8")
        res = self.unsetup()
        self.assertFalse(stale.exists(), "a marked command from an older release survived unsetup")
        self.assertTrue(own_doctor.is_file(), "unsetup removed the user's own doctor.md")
        self.assertTrue(own_spec.is_file(), "unsetup removed an unmarked file because of its name")
        left = sorted(p.name for p in Path(fixture_root(cmds)).iterdir())
        self.assertEqual(["doctor.md", "spec.md"], left, "a marked mokata command survived")
        self.assertIn(str(stale), res.removed)

    def test_another_harness_strips_by_mark_too(self):
        harness_apply.setup_harness("gemini", root=self.root, home=self.home, assume_yes=True, out=QUIET)
        cmds = Path(self.root, ".gemini", "commands")
        stale = cmds / "retired.toml"
        stale.write_text('description = "mokata · retired"\nprompt = \'\'\'x\'\'\'\n',
                         encoding="utf-8")
        own = cmds / "mine.toml"
        own.write_text('description = "mine"\nprompt = \'\'\'x\'\'\'\n', encoding="utf-8")
        self.unsetup("gemini")
        self.assertEqual(["mine.toml"], sorted(p.name for p in Path(fixture_root(cmds)).iterdir()))


class UnsetupDerivedByRecord(_Repo):

    def _seed_user_settings(self):
        self.user_deny = human_acts.deny_rules()[0]
        p = self.settings()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({
            "enabledMcpjsonServers": ["mokata", "other"],
            "permissions": {"allow": [MCP_TOOL_PERMISSION, "Read"],
                            "deny": [self.user_deny, "Bash(rm -rf /)"]},
        }, indent=2) + "\n", encoding="utf-8")

    def _setup_records(self):
        from mokata.govern.ledger import AuditLedger
        led = AuditLedger.from_mokata_dir(os.path.join(self.root, ".mokata"))
        return [e for e in led.entries() if e.get("kind") == "setup"
                and e.get("action") == "setup"]

    def test_setup_records_only_what_it_inserted(self):
        self._seed_user_settings()
        self.setup_claude()
        added = [tuple(a[1:]) for rec in self._setup_records() for a in rec.get("added", [])]
        self.assertNotIn(("permissions.allow", MCP_TOOL_PERMISSION), added,
                         "an entry the user had first was recorded as mokata's")
        self.assertNotIn(("permissions.deny", self.user_deny), added)
        self.assertNotIn(("enabledMcpjsonServers", "mokata"), added)
        for rule in human_acts.deny_rules()[1:]:
            self.assertIn(("permissions.deny", rule), added)
        self.assertTrue(any(path.startswith("hooks.") for path, _v in added),
                        "the hook blocks setup inserted were not recorded")
        files = {a[0] for rec in self._setup_records() for a in rec.get("added", [])}
        self.assertEqual({str(self.settings()), str(Path(self.root, ".mcp.json"))}, files)

    def test_recorded_additions_go_and_the_users_identical_entries_stay(self):
        self._seed_user_settings()
        self.setup_claude()
        self.unsetup()
        data = self.read_settings()
        self.assertEqual(["mokata", "other"], data.get("enabledMcpjsonServers"),
                         "the user's own enabled entry was removed because it matched")
        self.assertEqual([MCP_TOOL_PERMISSION, "Read"], data["permissions"]["allow"])
        self.assertEqual([self.user_deny, "Bash(rm -rf /)"], data["permissions"]["deny"],
                         "unsetup removed a deny rule the user had first, or left one mokata added")
        self.assertNotIn("hooks", data, "a recorded hook block survived unsetup")
        self.assertNotIn("statusLine", data)

    def test_a_recorded_addition_the_user_already_removed_is_no_error(self):
        self.setup_claude()
        data = self.read_settings()
        data["permissions"]["deny"] = data["permissions"]["deny"][1:]
        self.settings().write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        self.unsetup()
        self.assertFalse(self.settings().exists(), "settings.json kept mokata residue")

    def test_a_second_setup_after_an_unsetup_does_not_reuse_old_records(self):
        self.setup_claude()
        self.unsetup()
        # the user now adds the allow entry themselves; a later setup finds it present
        self._seed_user_settings()
        self.setup_claude()
        self.unsetup()
        data = self.read_settings()
        self.assertIn(MCP_TOOL_PERMISSION, data["permissions"]["allow"],
                      "a record consumed by the first unsetup removed the user's later entry")

    def test_the_plan_names_the_recorded_entries(self):
        self.setup_claude()
        text = harness_apply.render_unsetup_plan(harness_apply.plan_unsetup("claude", self.root, "project", self.home))
        self.assertIn("setup recorded adding", text)
        self.assertIn(MCP_TOOL_PERMISSION, text)


class UnsetupDerivedOwnedValues(_Repo):
    """r2 M1 — `worktree.baseRef` and the `mcpServers.mokata` entry are VALUE rows like the grant and
    the hooks: removed only because setup RECORDED adding them, never because they match. The
    verifier's repro (u1.sh): the user's own `baseRef: "head"` and own `mokata` server were deleted."""

    def _git_init(self):
        import subprocess
        git = shutil.which("git")
        if not git:
            self.skipTest("git is not on PATH")
        subprocess.run([git, "init", "-q", self.root], check=True, stdin=subprocess.DEVNULL)

    def _mcp(self):
        return Path(self.root, ".mcp.json")

    def test_the_users_own_base_ref_survives(self):
        self._git_init()
        p = self.settings()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"worktree": {"baseRef": "head"}}) + "\n", encoding="utf-8")
        self.setup_claude()
        res = self.unsetup()
        self.assertEqual({"baseRef": "head"}, self.read_settings().get("worktree"),
                         "unsetup removed a baseRef the user set before setup")
        self.assertIn(("worktree.baseRef", "head"), {(p_, v) for _f, p_, v in res.unresolved},
                      "an unrecorded mokata-shaped value is listed as left behind")

    def test_a_base_ref_setup_added_is_removed(self):
        self._git_init()
        self.setup_claude()
        self.assertEqual("head", self.read_settings().get("worktree", {}).get("baseRef"))
        self.unsetup()
        self.assertNotIn("worktree", self.read_settings())

    def test_the_users_own_mokata_server_is_not_removed(self):
        self._mcp().write_text(json.dumps({"mcpServers": {"mokata": {"command": "mokata-mcp"},
                                                          "other": {"command": "x"}}}) + "\n",
                               encoding="utf-8")
        self.setup_claude()
        res = self.unsetup()
        servers = json.loads(self._mcp().read_text(encoding="utf-8"))["mcpServers"]
        self.assertIn("mokata", servers, "unsetup removed a server entry setup never recorded adding")
        self.assertIn("other", servers)
        self.assertIn("mcpServers.mokata", {p_ for _f, p_, _v in res.unresolved})

    def test_a_server_setup_added_is_removed_and_recorded(self):
        self.setup_claude()
        recs = HS.recorded_additions(self.root)
        mine = [p_ for f, rows in recs.items() for p_, _v in rows
                if f == HS._file_key(self._mcp())]
        self.assertEqual(["mcpServers.mokata"], mine)
        self.unsetup()
        self.assertFalse(self._mcp().exists(), ".mcp.json kept the entry setup added")

    def test_a_recorded_server_the_user_since_changed_stays(self):
        """The record names a VALUE: an entry the user rewrote after setup is theirs now."""
        self.setup_claude()
        data = json.loads(self._mcp().read_text(encoding="utf-8"))
        data["mcpServers"]["mokata"] = {"command": "mokata-mcp", "args": ["--mine"]}
        self._mcp().write_text(json.dumps(data), encoding="utf-8")
        self.unsetup()
        self.assertEqual({"command": "mokata-mcp", "args": ["--mine"]},
                         json.loads(self._mcp().read_text(encoding="utf-8"))["mcpServers"]["mokata"])

    def test_a_server_named_mokata_that_runs_something_else_is_neither_removed_nor_listed(self):
        self.setup_claude()
        shutil.rmtree(os.path.join(self.root, ".mokata"))         # no record at all
        self._mcp().write_text(json.dumps({"mcpServers": {"mokata": {"command": "node",
                                                                     "args": ["srv.js"]}}}),
                               encoding="utf-8")
        res = self.unsetup()
        self.assertEqual({"command": "node", "args": ["srv.js"]},
                         json.loads(self._mcp().read_text(encoding="utf-8"))["mcpServers"]["mokata"])
        self.assertNotIn("mcpServers.mokata", {p_ for _f, p_, _v in res.unresolved},
                         "a server that is not mokata's was listed as mokata-shaped")

    def test_the_plan_names_the_recorded_server_and_base_ref(self):
        self._git_init()
        self.setup_claude()
        text = harness_apply.render_unsetup_plan(harness_apply.plan_unsetup("claude", self.root, "project", self.home))
        self.assertIn("mcpServers.mokata", text)
        self.assertIn('worktree.baseRef: "head"', text)


class SetupKeepsYourValues(_Repo):
    """r3 M6 — setup never overwrites the user's own unequal `mcpServers.mokata` or
    `worktree.baseRef`: it keeps them, and the plan the human approves says so, on project AND user
    scope (the verifier's m1b.sh / m1c.sh / us.sh)."""

    MINE = {"command": "/opt/mine/mokata-mcp", "args": ["--custom"]}

    def _git_init(self):
        import subprocess
        git = shutil.which("git")
        if not git:
            self.skipTest("git is not on PATH")
        subprocess.run([git, "init", "-q", self.root], check=True, stdin=subprocess.DEVNULL)

    def _plan_text(self, scope):
        return HS.render_setup_plan(HS.plan_setup("claude", self.root, scope, home=self.home))

    def test_project_scope_keeps_the_users_server_and_base_ref_and_says_so(self):
        self._git_init()
        mcp = Path(self.root, ".mcp.json")
        mcp.write_text(json.dumps({"mcpServers": {"mokata": self.MINE}}), encoding="utf-8")
        p = self.settings()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"worktree": {"baseRef": "main"}}), encoding="utf-8")
        text = self._plan_text("project")
        self.assertIn("Keeping your existing MCP server entry 'mokata'", text)
        self.assertIn('/opt/mine/mokata-mcp', text)
        self.assertIn('keeping your existing worktree.baseRef ("main"); mokata\'s would be "head"',
                      text)
        self.assertNotIn("Will register the MCP server", text)
        self.setup_claude()
        self.assertEqual(self.MINE, json.loads(mcp.read_text(encoding="utf-8"))["mcpServers"]["mokata"])
        self.assertEqual("main", self.read_settings()["worktree"]["baseRef"])

    def test_user_scope_keeps_the_users_server_and_says_so(self):
        cj = Path(self.home, ".claude.json")
        cj.write_text(json.dumps({"mcpServers": {"mokata": self.MINE}}), encoding="utf-8")
        self.addCleanup(lambda: cj.unlink() if cj.exists() else None)
        text = self._plan_text("user")
        self.assertIn("Keeping your existing MCP server entry 'mokata'", text)
        harness_apply.setup_harness("claude", root=self.root, scope="user", home=self.home, assume_yes=True,
                         out=QUIET)
        self.assertEqual(self.MINE, json.loads(cj.read_text(encoding="utf-8"))["mcpServers"]["mokata"])

    def test_the_plugin_routes_digest_carries_the_kept_row(self):
        import argparse
        from mokata.cli_commands.setup import plan_first_run
        self._git_init()
        args = argparse.Namespace(path=self.root, plugin=True)
        bare = plan_first_run(args, "seatbelt", "standard")
        p = self.settings()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"worktree": {"baseRef": "main"}}), encoding="utf-8")
        kept = plan_first_run(args, "seatbelt", "standard")
        self.assertIn('keeping your existing worktree.baseRef ("main")', kept.text())
        self.assertNotEqual(bare.digest(), kept.digest())

    def test_the_users_identical_entry_is_not_recorded_so_unsetup_keeps_it(self):
        mcp = Path(self.root, ".mcp.json")
        same = HS._planned_mcp_entry("claude")
        mcp.write_text(json.dumps({"mcpServers": {"mokata": same}}), encoding="utf-8")
        self.setup_claude()
        self.unsetup()
        self.assertEqual(same, json.loads(mcp.read_text(encoding="utf-8"))["mcpServers"]["mokata"],
                         "an entry the user had first was removed because it matched")

    def test_an_earlier_setups_own_entry_is_refreshed_not_kept(self):
        self.setup_claude()
        mcp = Path(self.root, ".mcp.json")
        self.assertIsNone(HS.plan_setup("claude", self.root, "project", home=self.home).mcp_kept)
        self.assertTrue(mcp.exists())


class UnsetupDerivedPlanSubtractsRecords(_Repo):
    """r3 N7 — the plan's "Will NOT remove" listing leaves out what a live record covers."""

    def test_recorded_entries_are_not_listed_as_unresolved(self):
        self.setup_claude()
        plan = harness_apply.plan_unsetup("claude", self.root, "project", self.home)
        listed = {(p, json.dumps(v, sort_keys=True)) for _f, p, v in plan.unresolved}
        self.assertNotIn(("permissions.allow", json.dumps(MCP_TOOL_PERMISSION)), listed)
        self.assertNotIn(("enabledMcpjsonServers", json.dumps("mokata")), listed)
        self.assertEqual([], plan.unresolved, plan.unresolved)


class UnsetupDerivedNoFollow(_Repo):
    """r2 M5 (V6) — the size walk counts a symlink as one entry and never walks into its target."""

    def test_a_symlinked_directory_is_one_entry(self):
        if not hasattr(os, "symlink"):
            self.skipTest("no symlinks here")
        target = Path(tempfile.mkdtemp(prefix="mokata-d-target-"))
        self.addCleanup(shutil.rmtree, str(target), True)
        for i in range(5):
            (target / f"t{i}").write_bytes(b"t" * 1000)
        d = Path(tempfile.mkdtemp(prefix="mokata-d-walk-"))
        self.addCleanup(shutil.rmtree, str(d), True)
        (d / "own").write_bytes(b"o" * 10)
        try:
            os.symlink(str(target), str(d / "link"), target_is_directory=True)
        except OSError:
            self.skipTest("symlinks are not permitted here")
        files, size = harness_apply.measure_tree(str(d))
        self.assertEqual(2, files, "the walk followed a symlink into another tree")
        self.assertLess(size, 5000)


class UnsetupDerivedNoRmOnTheInterpreter(_Repo):
    """r2 L8 — with no installer detected, the left-behind line never offers `rm -rf` on the
    environment mokata runs from: it names the env's own pip uninstall."""

    def test_no_installer_names_pip_uninstall_not_a_recursive_delete(self):
        bare = tempfile.mkdtemp(prefix="mokata-d-bare-")
        self.addCleanup(shutil.rmtree, bare, True)
        Path(bare, "lib").mkdir()
        from mokata import install_route
        with mock.patch.object(install_route, "detect_installer",
                               return_value=install_route.NO_INSTALLER):
            cmd = harness_apply._uninstall_command(bare)
        self.assertNotIn("rm -rf", cmd)
        self.assertNotIn("Remove-Item", cmd)
        self.assertIn("pip uninstall mokata", cmd)


class UnsetupDerivedLedgerGone(_Repo):

    def test_values_are_listed_not_removed(self):
        self.setup_claude()
        shutil.rmtree(os.path.join(self.root, ".mokata"))      # what `mokata reset` does
        lines = []
        res = self.unsetup(out=lines.append)
        data = self.read_settings()
        self.assertIn(MCP_TOOL_PERMISSION, data["permissions"]["allow"],
                      "with no record unsetup removed a value only because it matched")
        self.assertIn("mokata", data["enabledMcpjsonServers"])
        self.assertTrue(data.get("hooks"), "hook blocks were removed with no record of adding them")
        self.assertNotIn("statusLine", data, "the marked statusLine is still removed by its mark")
        self.assertFalse(Path(self.root, ".claude", "commands").exists(),
                         "the marked commands are still removed by their mark")
        listed = {(p, json.dumps(v, sort_keys=True)) for _f, p, v in res.unresolved}
        self.assertIn(("permissions.allow", json.dumps(MCP_TOOL_PERMISSION)), listed)
        self.assertIn(("enabledMcpjsonServers", json.dumps("mokata")), listed)
        self.assertTrue(any(p.startswith("hooks.") for p, _v in listed))
        text = "\n".join(lines)
        self.assertIn("left behind — could not tell yours from mokata's:", text)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".mokata")),
                         "unsetup re-created .mokata/ after a reset")

    def test_the_plan_says_so_before_the_yes(self):
        self.setup_claude()
        shutil.rmtree(os.path.join(self.root, ".mokata"))
        text = harness_apply.render_unsetup_plan(harness_apply.plan_unsetup("claude", self.root, "project", self.home))
        self.assertIn("could not tell yours from mokata's", text)

    def test_reset_plan_says_unsetup_first(self):
        from mokata.govern.lifecycle import RESET_ORDER_NOTE
        self.assertIn("run `mokata unsetup claude` first", RESET_ORDER_NOTE)
        seen = []
        from mokata.govern.lifecycle import reset_state
        os.makedirs(os.path.join(self.root, ".mokata"))
        reset_state(self.root, confirm=lambda text: seen.append(text) or False,
                    user_home=self.home)
        self.assertTrue(seen and RESET_ORDER_NOTE in seen[0], "reset's preview omits the order")


def _tree(root, skip=(".mokata",)):
    files, dirs = {}, set()
    for dirpath, dirnames, filenames in os.walk(fixture_root(root)):
        rel = str(name_of(dirpath, root))
        dirnames[:] = sorted(d for d in dirnames if not (rel == "." and d in skip))
        if rel != ".":
            dirs.add(rel)
        for n in filenames:
            p = os.path.join(dirpath, n)
            with open(p, "rb") as fh:
                files[str(name_of(p, root))] = fh.read()
    return files, dirs


class UnsetupDerivedByteIdentical(_Repo):

    def _round_trip(self, seed):
        for rel, data in seed.items():
            p = Path(self.root, rel)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        before = _tree(self.root)
        self.setup_claude()
        self.assertNotEqual(before, _tree(self.root), "setup wrote nothing")
        self.unsetup()
        self.assertEqual(before, _tree(self.root))

    def test_nothing_of_mokatas_before_means_nothing_after(self):
        self._round_trip({"README.md": b"# r\n", "src/app.py": b"print(1)\n"})

    def test_a_users_settings_json_comes_back_byte_for_byte(self):
        self._round_trip({".claude/settings.json":
                          b'{\n  "model": "opus",\n  "permissions": {\n    "allow": [\n'
                          b'      "Read"\n    ]\n  }\n}\n',
                          ".gitignore": b"node_modules\n"})


class UnsetupDerivedBothDirections(_Repo):

    def test_every_row_has_a_strip(self):
        self.assertTrue(harness_apply.WIRING, "WIRING is empty")
        for row in harness_apply.WIRING:
            self.assertTrue(callable(row.strip), f"WIRING row {row.id!r} has no strip")
            self.assertTrue(callable(row.write), f"WIRING row {row.id!r} has no write")
            self.assertTrue(row.routes and row.harnesses, row.id)
        self.assertEqual(len({r.id for r in harness_apply.WIRING}), len(harness_apply.WIRING), "duplicate row ids")

    def test_a_row_without_a_strip_reds(self):
        row = harness_apply.WIRING[0]
        with self.assertRaises(TypeError):
            harness_apply.WiringRow(id="no-strip", target=row.target, write=row.write, strip=None,
                         routes=row.routes, harnesses=row.harnesses, describe=row.describe)

    def test_every_path_setup_writes_belongs_to_a_row(self):
        res = self.setup_claude()
        t = res.plan.targets
        owned = [Path(p) for row in harness_apply.WIRING if "claude" in row.harnesses
                 for p in row.target(t, self.root)]
        mokata_dir = Path(self.root, ".mokata")
        for p in map(Path, res.touched):
            if p == mokata_dir or mokata_dir in p.parents:
                continue                                # init — `.mokata/` is left behind
            self.assertTrue(any(p == o or o in p.parents for o in owned),
                            f"setup wrote {p}, which no WIRING row strips")

    def test_unsetup_iterates_the_rows(self):
        calls = []
        rows = tuple(harness_apply.WiringRow(id=r.id, target=r.target, write=r.write,
                                  strip=(lambda ctx, _r=r: calls.append(_r.id) or _r.strip(ctx)),
                                  routes=r.routes, harnesses=r.harnesses, describe=r.describe)
                     for r in harness_apply.WIRING)
        self.setup_claude()
        with mock.patch.object(harness_apply, "WIRING", rows):
            self.unsetup()
        self.assertEqual([r.id for r in harness_apply.WIRING if "claude" in r.harnesses], calls)


class UnsetupDerivedLeftBehind(_Repo):

    def _graph(self):
        g = Path(self.root, ".code-review-graph")
        g.mkdir()
        (g / "graph.db").write_bytes(b"g" * 4096)
        (g / ".gitignore").write_text("*\n", encoding="utf-8")

    def test_each_item_has_a_size_and_one_command(self):
        self.setup_claude()
        self._graph()
        lines = []
        res = self.unsetup(out=lines.append)
        by_path = {os.path.realpath(i.path): i for i in res.left_behind}
        mk = by_path.get(os.path.realpath(os.path.join(self.root, ".mokata")))
        self.assertIsNotNone(mk, ".mokata/ is not listed as left behind")
        self.assertEqual("mokata reset", mk.command)
        crg = by_path.get(os.path.realpath(os.path.join(self.root, ".code-review-graph")))
        self.assertIsNotNone(crg, ".code-review-graph/ is not listed as left behind")
        self.assertEqual(2, crg.files)
        self.assertGreaterEqual(crg.size, 4096)
        self.assertTrue(crg.command)
        env = by_path.get(os.path.realpath(self.prefix))
        self.assertIsNotNone(env, "the tool env is not listed")
        self.assertEqual("uv tool uninstall mokata", env.command)
        self.assertEqual(2, env.files)
        for item in res.left_behind:
            self.assertTrue(item.command, item)
            self.assertGreater(item.files, 0, item)
        text = "\n".join(lines)
        tail = text[text.index("Left behind"):]
        for item in res.left_behind:
            self.assertIn(item.command, tail)
        self.assertIn(".code-review-graph", tail)

    def test_pipx_env_names_pipx(self):
        shutil.rmtree(self.prefix)
        self.prefix = _tool_env("pipx")
        self.setup_claude()
        res = self.unsetup()
        env = [i for i in res.left_behind
               if os.path.realpath(i.path) == os.path.realpath(self.prefix)]
        self.assertEqual(["pipx uninstall mokata"], [i.command for i in env])

    def test_model_cache_and_plugin_root_are_listed(self):
        model = Path(tempfile.mkdtemp(prefix="mokata-d-model-"))
        self.addCleanup(shutil.rmtree, str(model), True)
        (model / "model.safetensors").write_bytes(b"m" * 1000)
        Path(self.home, ".mokata").mkdir(exist_ok=True)
        Path(self.home, ".mokata", "plugin-root").write_text("/x\n", encoding="utf-8")
        self.addCleanup(os.remove, os.path.join(self.home, ".mokata", "plugin-root"))
        self.setup_claude()
        with mock.patch.object(harness_apply, "_model_cache_dir", return_value=str(model)):
            res = self.unsetup()
        paths = {os.path.realpath(i.path) for i in res.left_behind}
        self.assertIn(os.path.realpath(str(model)), paths)
        plugin_root = os.path.realpath(os.path.join(self.home, ".mokata", "plugin-root"))
        self.assertIn(plugin_root, paths)

    def test_plugin_route_removes_worktree_rows_then_names_plugin_uninstall(self):
        from mokata.cli_commands.setup import _apply_worktree_settings
        import argparse
        subprocess_git = shutil.which("git")
        if subprocess_git:
            import subprocess
            subprocess.run([subprocess_git, "init", "-q", self.root], check=True,
                           stdin=subprocess.DEVNULL)
        before = _tree(self.root)
        with mock.patch.dict(os.environ, {"MOKATA_VIA_PLUGIN": "1"}):
            _apply_worktree_settings(argparse.Namespace(path=self.root))
            self.assertNotEqual(before, _tree(self.root), "the plugin route wrote no rows")
            lines = []
            res = self.unsetup(out=lines.append)
        self.assertEqual(before, _tree(self.root), "plugin-route unsetup left worktree rows")
        plugin = [i for i in res.left_behind if "/plugin uninstall mokata@mostack" in i.command]
        self.assertEqual(1, len(plugin), [i.command for i in res.left_behind])
        self.assertEqual("uv cache clean mokata", plugin[0].then, "the second step is not named")
        text = "\n".join(lines)
        self.assertLess(text.index("/plugin uninstall mokata@mostack"),
                        text.index("uv cache clean mokata"))
        self.assertFalse(any(i.command.startswith("uv tool uninstall") for i in res.left_behind))

    def test_the_walk_reports_progress_and_exact_totals(self):
        d = Path(tempfile.mkdtemp(prefix="mokata-d-walk-"))
        self.addCleanup(shutil.rmtree, str(d), True)
        for i in range(25):
            sub = d / f"s{i % 3}"
            sub.mkdir(exist_ok=True)
            (sub / f"f{i}").write_bytes(b"z" * i)
        seen = []
        files, size = harness_apply.measure_tree(str(d), progress=lambda n, b: seen.append((n, b)),
                                       every=10)
        self.assertEqual(25, files)
        self.assertEqual(sum(range(25)), size)
        self.assertEqual([10, 20], [n for n, _s in seen])


_SCALE = os.environ.get("MOKATA_SCALE_LEFT_BEHIND", "")


@unittest.skipUnless(_SCALE, "scheduled scale leg: set MOKATA_SCALE_LEFT_BEHIND=1 (1M files)")
class UnsetupDerivedLeftBehindScale(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.home = _clean_home(cls)

    def test_a_million_file_store_is_sized_with_progress(self):
        d = Path(tempfile.mkdtemp(prefix="mokata-d-scale-"))
        self.addCleanup(shutil.rmtree, str(d), True)
        n = 1_000_000
        for i in range(n // 1000):
            sub = d / f"d{i}"
            sub.mkdir()
            for j in range(1000):
                (sub / f"f{j}").write_bytes(b"")
        seen = []
        files, _size = harness_apply.measure_tree(str(d), progress=lambda n, b: seen.append(n))
        self.assertEqual(n, files)
        self.assertTrue(seen, "a million-file walk said nothing while it ran")


if __name__ == "__main__":
    unittest.main()
