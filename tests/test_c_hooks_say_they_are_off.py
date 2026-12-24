"""0.0.30 lane C — ST-9: when a mokata hook cannot run, it says so through a channel that still runs,
per hook, until that same hook has run again; first run says "installing", not "broken"; every hook has
an explicit timeout and the secret guard fails closed on its own.

Spec: `docs/build/handoff/0030-design/C-fail-loud.md` §3b/§3d with §9 (rows 13, 13b, 14, 15, 16, 17, 18,
19, 20), rule note `0030-evidence/C/C.rule.md` (fold: H2, H3, H4, M6, M7, M9). The launcher is run the
way Claude Code runs it (`sh`/`bash` with a stripped PATH); fake `uvx` binaries stand in for uv.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import _support  # noqa: F401

import contextlib
import glob
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import mokata_emit as E
from mokata import __version__, perf
from mokata import hook_cli as H
from mokata import hook_gate, hook_statusline
from mokata import plugin_runtime as PR

ROOT = Path(__file__).resolve().parents[1]
SRC = str(ROOT / "src")
HOOKS = ROOT / "src" / "mokata" / "hooks"
SHIM = HOOKS / "mokata-hook-launch"
SHELLS = [s for s in (shutil.which("sh"), shutil.which("bash")) if s]
needs_sh = unittest.skipUnless(SHELLS and os.name != "nt", "POSIX shells (Windows: mirror probe)")
SECRET = "AKIA" + "IOSFODNN7" + "EXAMPLE"


def _payload(mode="default", tool="Write", content="x = 1\n"):
    data = {"session_id": "s1", "cwd": "/tmp", "permission_mode": mode,
            "hook_event_name": "PreToolUse", "tool_name": tool,
            "tool_input": {"file_path": "/tmp/a.py", "content": content}}
    if mode is None:
        data.pop("permission_mode")
    return json.dumps(data)


def _exe(path, body):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return str(path)


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="mk-c-off-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.data = os.path.join(self.d, "data")
        os.makedirs(self.data)
        self.env = {"CLAUDE_PLUGIN_DATA": self.data,
                    "MOKATA_HOOK_SPOOL": os.path.join(self.d, "spool")}

    def marker(self, sub):
        p = os.path.join(self.data, "hooks-down." + sub)
        return json.loads(Path(p).read_text(encoding="utf-8")) if os.path.exists(p) else None

    def launch(self, args, stdin="", shell=None, **extra):
        env = {k: v for k, v in os.environ.items()
               if k not in ("PATH", "MOKATA_PYTHON", "MOKATA_HOOK", "PYTHONPATH",
                            "CLAUDE_PLUGIN_DATA", "CLAUDE_CONFIG_DIR", "MOKATA_LAUNCHED_VIA")}
        env.update(PATH="", MOKATA_PYTHON_DIRS="", MOKATA_UV_DIRS="", **self.env)
        env.update(extra)
        return subprocess.run([shell or SHELLS[0], str(SHIM)] + args, input=stdin,
                              capture_output=True, text=True, env=_support.child_env(env), cwd=self.d, timeout=300)


@needs_sh
class Rung4(_Tmp):
    """Row 13 — no Python ≥ 3.12 and no uv: what still runs is the launcher, and it says so."""

    def test_session_start_tells_the_user_and_the_model_at_exit_0(self):
        for shell in SHELLS:
            with self.subTest(shell=shell):
                r = self.launch(["session-start", "--via-plugin"], shell=shell)
                self.assertEqual(0, r.returncode, r.stderr)
                out = json.loads(r.stdout)
                self.assertIn("no-runtime", out["systemMessage"])
                self.assertEqual(out["systemMessage"], out["hookSpecificOutput"]["additionalContext"])
                self.assertEqual({"sub": "session-start", "code": "no-runtime", "class": ""},
                                 self.marker("session-start"))

    def test_the_secret_guard_answers_by_permission_mode_and_never_allows(self):
        for shell in SHELLS:
            for mode, want in (("default", 0), ("plan", 0), ("bypassPermissions", 2),
                               ("dontAsk", 2), (None, 2)):
                with self.subTest(shell=shell, mode=mode):
                    r = self.launch(["secret-guard", "--via-plugin"], stdin=_payload(mode),
                                    shell=shell)
                    self.assertEqual(want, r.returncode, r.stderr)
                    expect = E.cannot_scan_message("Write", "no-runtime", "", mode)
                    if want == 0:
                        dec = json.loads(r.stdout)["hookSpecificOutput"]
                        self.assertEqual(("ask", expect), (dec["permissionDecision"],
                                                           dec["permissionDecisionReason"]))
                    else:
                        self.assertEqual(expect, r.stderr.strip())

    def test_a_mode_forged_inside_the_tool_input_is_never_believed(self):
        # Round 2 (L2): a mode inside a string VALUE is JSON-escaped and can never match the pattern,
        # so that shape proved nothing. The forgery that WOULD match is an unescaped KEY nested
        # under `tool_input` — only the prefix before `"tool_input"` may be searched.
        for top in ({}, {"permission_mode": "bypassPermissions"}):
            for sep in ((",", ":"), (", ", ": ")):
                with self.subTest(top=top, sep=sep):
                    data = {"session_id": "s", **top, "hook_event_name": "PreToolUse",
                            "tool_name": "Write",
                            "tool_input": {"permission_mode": "default", "file_path": "/tmp/a.py",
                                           "content": "x"}}
                    r = self.launch(["secret-guard"], stdin=json.dumps(data, separators=sep))
                    self.assertEqual(2, r.returncode, r.stdout)
                    self.assertNotIn('"ask"', r.stdout)

    def test_every_other_hook_fails_non_zero_on_stderr_and_leaves_its_marker(self):
        for sub in ("gate-guard", "stop", "user-prompt-submit"):
            r = self.launch([sub, "--via-plugin"])
            self.assertEqual(1, r.returncode)
            self.assertIn("NOT firing", r.stderr)
            self.assertEqual("no-runtime", self.marker(sub)["code"])

    def test_the_marker_is_written_once_and_keeps_its_since(self):
        self.launch(["gate-guard"])
        p = os.path.join(self.data, "hooks-down.gate-guard")
        os.utime(p, (1_000_000, 1_000_000))
        self.launch(["gate-guard"])
        self.assertEqual(1_000_000, int(os.stat(p).st_mtime))


@needs_sh
class Installing(_Tmp):
    """Row 13b (unit half) — uv present, the package not yet in uv's cache: first run is
    "installing", not "down"; only the secret guard waits on the network (J4's one exception)."""

    def fake_uvx(self, online_ok=True):
        state = os.path.join(self.d, "uvstate")
        os.makedirs(state, exist_ok=True)
        if not online_ok:
            Path(state, "fail_online").write_text("", encoding="utf-8")
        bindir = os.path.join(self.d, "uvbin")
        _exe(os.path.join(bindir, "uvx"), f"""
S='{state}'
off=0
for a in "$@"; do [ "$a" = --offline ] && off=1; done
while [ $# -gt 0 ] && [ "$1" != python ]; do shift; done
shift
if [ "$1" = -c ]; then
  if [ $off = 1 ]; then [ -e "$S/installed" ] && exit 0; exit 1; fi
  echo online >> "$S/log"
  [ -e "$S/fail_online" ] && exit 1
  : > "$S/installed"; exit 0
fi
[ $off = 1 ] || {{ echo "RUN-WAS-ONLINE" >> "$S/log"; exit 9; }}
[ -e "$S/installed" ] || exit 1
echo "child via=${{MOKATA_LAUNCHED_VIA:-}} spent=${{MOKATA_HOOK_SPENT_S:-}}" >> "$S/log"
PYTHONPATH='{SRC}' exec '{sys.executable}' "$@"
""")
        self.uvstate = state
        return bindir

    def log(self):
        p = os.path.join(self.uvstate, "log")
        return Path(p).read_text(encoding="utf-8") if os.path.exists(p) else ""

    def test_session_start_says_installing_and_leaves_no_marker(self):
        b = self.fake_uvx()
        r = self.launch(["session-start", "--via-plugin"], MOKATA_UV_DIRS=b)
        self.assertEqual(0, r.returncode)
        out = json.loads(r.stdout)
        self.assertIn("installing (first run)", out["systemMessage"])
        self.assertIn(f"mokata[full]=={__version__}", out["systemMessage"])
        self.assertIsNone(self.marker("session-start"))
        self.assertNotIn("online", self.log(), "session start never fetches")

    def test_other_hooks_are_silent_and_never_fetch(self):
        b = self.fake_uvx()
        for sub in ("gate-guard", "stop", "dirty-track"):
            r = self.launch([sub, "--via-plugin"], MOKATA_UV_DIRS=b)
            self.assertEqual((0, "", ""), (r.returncode, r.stdout, r.stderr), sub)
        self.assertNotIn("online", self.log())

    def test_the_secret_guard_joins_the_install_then_scans_everything(self):
        b = self.fake_uvx()
        r = self.launch(["secret-guard", "--via-plugin"], stdin=_payload(content=f"k='{SECRET}'"),
                        MOKATA_UV_DIRS=b)
        self.assertEqual(2, r.returncode, r.stderr)          # 73 from the child → 2
        self.assertNotIn("could not scan", r.stderr)
        self.assertIn("online", self.log())
        self.assertIn("child via=uvx spent=", self.log())
        r = self.launch(["secret-guard"], stdin=_payload(), MOKATA_UV_DIRS=b)
        self.assertEqual(0, r.returncode, r.stderr)          # installed now: a clean scan allows
        self.assertEqual(1, self.log().count("online"), "the second call is an offline hit")

    def test_an_install_that_fails_is_the_cannot_scan_verdict(self):
        b = self.fake_uvx(online_ok=False)
        r = self.launch(["secret-guard"], stdin=_payload("bypassPermissions"), MOKATA_UV_DIRS=b)
        self.assertEqual(2, r.returncode)
        self.assertIn("(uv-failed)", r.stderr)
        self.assertEqual("uv-failed", self.marker("secret-guard")["code"])
        r = self.launch(["secret-guard"], stdin=_payload("default"), MOKATA_UV_DIRS=b)
        self.assertEqual(0, r.returncode)
        self.assertEqual("ask", json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"])


@needs_sh
class Rung3(_Tmp):
    """Row 14 — uv's own exit 2 can never block; mokata's own block still does (73 → 2); the
    launcher's marker never leaks to a grandchild or to rungs 0-2."""

    def test_uvs_own_exit_2_never_blocks(self):
        bindir = os.path.join(self.d, "uv2")
        _exe(os.path.join(bindir, "uvx"), 'echo "error: No interpreter found" >&2; exit 2')
        for sub in ("gate-guard", "stop", "session-start", "stop-gate", "user-prompt-submit"):
            r = self.launch([sub], MOKATA_UV_DIRS=bindir)
            self.assertNotEqual(2, r.returncode, sub)
        r = self.launch(["secret-guard"], stdin=_payload("default"), MOKATA_UV_DIRS=bindir)
        self.assertEqual(0, r.returncode, "cannot scan in default mode is an ask, not uv's block")
        self.assertIn('"ask"', r.stdout)

    def test_an_installed_child_that_crashes_is_never_read_as_installing(self):
        bindir = os.path.join(self.d, "uvcrash")
        _exe(os.path.join(bindir, "uvx"),
             'for a in "$@"; do [ "$a" = -c ] && exit 0; done\necho Traceback >&2; exit 1')
        r = self.launch(["session-start"], MOKATA_UV_DIRS=bindir)
        self.assertEqual(0, r.returncode)
        self.assertIn("uv-failed", json.loads(r.stdout)["systemMessage"])
        self.assertNotIn("installing", r.stdout)
        self.assertEqual("uv-failed", self.marker("session-start")["code"])

    def test_an_installed_secret_guard_child_that_dies_gets_the_mode_verdict(self):
        # Round 2 (M1): the offline probe passes, then the child exits with something that is not
        # mokata's own code (uv's error, a 2 that must not pass through, a SIGKILL) → the cannot-scan
        # verdict by mode (ask in default, block in dontAsk), the marker, and never an allow.
        for rc_child in (1, 2, 137):
            bindir = os.path.join(self.d, f"uvdie{rc_child}")
            _exe(os.path.join(bindir, "uvx"),
                 f'for a in "$@"; do [ "$a" = -c ] && exit 0; done\nexit {rc_child}')
            for mode, want_rc in (("default", 0), ("dontAsk", 2)):
                with self.subTest(child=rc_child, mode=mode):
                    for f in glob.glob(os.path.join(self.data, "hooks-down.*")):
                        os.unlink(f)
                    r = self.launch(["secret-guard"], stdin=_payload(mode), MOKATA_UV_DIRS=bindir)
                    self.assertEqual(want_rc, r.returncode, r.stderr)
                    if mode == "default":
                        self.assertEqual("ask", json.loads(r.stdout)["hookSpecificOutput"][
                            "permissionDecision"])
                    else:
                        self.assertIn("could not scan", r.stderr)
                    self.assertIn("(uv-failed)", r.stdout + r.stderr)
                    self.assertEqual("uv-failed", self.marker("secret-guard")["code"])

    def test_a_child_that_ate_stdin_then_died_blocks_even_in_default(self):
        # The launcher cannot re-read a payload its child consumed: the mode is then unknown and
        # the verdict is the strict one (block). Stricter, never an allow — stated, not hidden.
        bindir = os.path.join(self.d, "uveat")
        _exe(os.path.join(bindir, "uvx"),
             'for a in "$@"; do [ "$a" = -c ] && exit 0; done\n/bin/cat >/dev/null\nexit 137')
        r = self.launch(["secret-guard"], stdin=_payload("default"), MOKATA_UV_DIRS=bindir)
        self.assertEqual(2, r.returncode, r.stdout)
        self.assertIn("current permission mode", r.stderr)

    def test_an_ambient_install_time_never_shrinks_a_direct_scan(self):
        # Round 2 (L7): only rung 3 may hand its child `MOKATA_HOOK_SPENT_S`. An ambient 90 s would
        # leave a rung-1 scan no budget at all (cannot scan) — the launcher unsets it.
        r = self.launch(["secret-guard", "--text", "clean = 1"],
                        MOKATA_PYTHON=sys.executable, MOKATA_HOOK_SPENT_S="90")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertNotIn("could not scan", r.stdout + r.stderr)

    def test_an_ambient_launched_marker_never_turns_a_block_into_73(self):
        r = self.launch(["secret-guard", "--text", f"k='{SECRET}'"],
                        MOKATA_PYTHON=sys.executable, MOKATA_LAUNCHED_VIA="uvx")
        self.assertEqual(2, r.returncode, r.stderr)

    def test_the_front_door_pops_the_marker_and_maps_its_exits(self):
        with mock.patch.dict(os.environ, {E.LAUNCHED_VIA_ENV: "uvx", **self.env}), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = E.main(["secret-guard", "--text", f"k='{SECRET}'"])
            self.assertNotIn(E.LAUNCHED_VIA_ENV, os.environ)
        self.assertEqual(E.LAUNCHED_BLOCK_EXIT, rc)
        with mock.patch.dict(os.environ, {E.LAUNCHED_VIA_ENV: "uvx", **self.env}), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(E.LAUNCHED_ERROR_EXIT, E.main(["no-such-sub"]))
        with mock.patch.dict(os.environ, {E.LAUNCHED_VIA_ENV: "uvx", **self.env}):
            self.assertEqual(0, E.main(["secret-guard", "--text", "clean"]))

    def test_the_launcher_never_execs_uvx(self):
        text = SHIM.read_text(encoding="utf-8") + (HOOKS / "mokata-plugin-env.sh").read_text(
            encoding="utf-8")
        self.assertNotIn('exec "$_mk_uvx"', text)
        self.assertIn("unset MOKATA_LAUNCHED_VIA", SHIM.read_text(encoding="utf-8"))


class TheBudgetStartsAtTheCall(_Tmp):
    """0.0.30 W1 — the watchdog's clock starts at THIS invocation's `main`, not at the import of
    `mokata_emit`. An in-process caller that imported it long ago (the full unit suite does, ~45 min
    before these tests run) used to start every scan already over budget: a clean write read as
    `scan-budget` → exit 2 (73 under the launcher) and a marker that never cleared."""

    def test_an_import_made_long_ago_never_starts_a_scan_over_budget(self):
        stale = E.ENTERED_AT - 10 * E.SECRET_SCAN_BUDGET_S
        with mock.patch.object(E, "ENTERED_AT", stale), mock.patch.dict(os.environ, self.env), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(0, E.main(["secret-guard", "--text", "clean = 1"]), err.getvalue())
        self.assertNotIn("could not scan", err.getvalue())
        self.assertIsNone(self.marker("secret-guard"))


class FrontDoor(_Tmp):
    """Row 15 — the engine cannot import, or raises: the stdlib front door says so."""

    def run_front(self, argv, stdin="", modules=None, patch=None):
        out, err = io.StringIO(), io.StringIO()
        mods = {"mokata.hook_cli": None} if modules is None else modules
        with mock.patch.dict(os.environ, self.env), mock.patch.dict(sys.modules, mods), \
                mock.patch.object(sys, "stdin", io.StringIO(stdin)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            if patch:
                with patch:
                    rc = E.main(argv)
            else:
                rc = E.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_the_secret_guard_gets_its_mode_verdict(self):
        rc, out, err = self.run_front(["secret-guard"], _payload("default"))
        self.assertEqual(0, rc)
        self.assertEqual("ask", json.loads(out)["hookSpecificOutput"]["permissionDecision"])
        rc, out, err = self.run_front(["secret-guard"], _payload("acceptEdits"))
        self.assertEqual(2, rc)
        self.assertEqual("engine-import", self.marker("secret-guard")["code"])

    def test_session_start_says_it_to_the_user_and_the_model(self):
        rc, out, err = self.run_front(["session-start", "--via-plugin"], "{}")
        self.assertEqual(0, rc)
        obj = json.loads(out)
        self.assertIn("engine-import", obj["systemMessage"])
        self.assertIn("engine-import", obj["hookSpecificOutput"]["additionalContext"])

    def test_an_engine_that_raises_is_said_not_a_traceback(self):
        boom = mock.patch.object(H, "main", side_effect=RuntimeError("x"))
        rc, out, err = self.run_front(["gate-guard"], "{}", modules={}, patch=boom)
        self.assertEqual(0, rc)
        self.assertIn("engine-error, RuntimeError", json.loads(out)["systemMessage"])
        self.assertEqual("engine-error", self.marker("gate-guard")["code"])

    def test_run_bind_failing_is_said_with_a_marker(self):
        boom = mock.patch.object(E, "run_bind", side_effect=ValueError("x"))
        rc, out, err = self.run_front(["run-bind"], "{}", modules={}, patch=boom)
        self.assertEqual(0, rc)
        self.assertIn("run-bind", json.loads(out)["systemMessage"])
        self.assertEqual("engine-error", self.marker("run-bind")["code"])

    def test_mokata_emit_imports_no_mokata_at_load(self):
        p = subprocess.run([sys.executable, "-c",
                            "import sys, mokata_emit; print(sorted(m for m in sys.modules "
                            "if m == 'mokata' or m.startswith('mokata.')))"],
                           env=_support.child_env(dict(os.environ, PYTHONPATH=SRC)), capture_output=True, text=True,
                           timeout=120)
        self.assertEqual("[]", p.stdout.strip(), p.stderr)


class PerSub(_Tmp):
    """Row 16 (§9 M4) — a marker is cleared ONLY by a successful run of the SAME hook."""

    def front(self, argv, stdin="{}", engine_main=None):
        out = io.StringIO()
        patches = [mock.patch.dict(os.environ, self.env),
                   mock.patch.object(sys, "stdin", io.StringIO(stdin)),
                   contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO())]
        if engine_main is not None:
            patches.append(mock.patch.object(H, "main", side_effect=engine_main))
        with contextlib.ExitStack() as st:
            for p in patches:
                st.enter_context(p)
            rc = E.main(argv)
        return rc, out.getvalue()

    def test_a_broken_secret_guard_survives_working_session_starts(self):
        with mock.patch.dict(os.environ, self.env):
            E.note_hooks_down("secret-guard", "scan-error", "RuntimeError")

        def fake_start(argv):
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                                     "additionalContext": "briefing"}}))
            return 0

        for _ in range(3):
            rc, out = self.front(["session-start"], engine_main=fake_start)
            obj = json.loads(out)
            self.assertIn("secret-guard hook is not running", obj["systemMessage"])
            self.assertTrue(obj["hookSpecificOutput"]["additionalContext"].endswith("briefing"))
            self.assertIn("scan-error, RuntimeError", obj["hookSpecificOutput"]["additionalContext"])
        self.assertIsNotNone(self.marker("secret-guard"))

    def test_a_failed_scan_does_not_clear_and_a_completed_one_does(self):
        with mock.patch.dict(os.environ, self.env):
            E.note_hooks_down("secret-guard", "scan-error", "RuntimeError")
        with mock.patch("mokata.govern.scan", side_effect=RuntimeError("x")):
            self.front(["secret-guard"], _payload("bypassPermissions"))
        self.assertIsNotNone(self.marker("secret-guard"))
        rc, out = self.front(["secret-guard"], _payload("bypassPermissions"))
        self.assertEqual(0, rc)
        self.assertIsNone(self.marker("secret-guard"))
        msg = json.loads(out)["systemMessage"]
        self.assertIn("secret-guard is running again", msg)
        self.assertIn("at least once between", msg)

    def test_one_hooks_success_never_clears_another(self):
        with mock.patch.dict(os.environ, self.env):
            E.note_hooks_down("gate-guard", "engine-error", "")
            self.assertIsNone(E.clear_hooks_down("secret-guard"))
        self.assertIsNotNone(self.marker("gate-guard"))

    def test_a_marker_from_the_launcher_reads_back_and_bad_names_are_refused(self):
        Path(self.data, "hooks-down.stop").write_text(
            '{"sub": "stop", "code": "no-runtime", "class": ""}\n', encoding="utf-8")
        Path(self.data, "hooks-down.evil$(x)").write_text("{}", encoding="utf-8")
        with mock.patch.dict(os.environ, self.env):
            recs = E.read_hooks_down()
        self.assertEqual([("stop", "no-runtime")], [(r["sub"], r["code"]) for r in recs])

    def test_markers_fall_back_to_the_spool_base_when_the_data_dir_is_unwritable(self):
        env = {"CLAUDE_PLUGIN_DATA": os.path.join(self.d, "file-not-dir"),
               "MOKATA_HOOK_SPOOL": os.path.join(self.d, "spool")}
        Path(env["CLAUDE_PLUGIN_DATA"]).write_text("", encoding="utf-8")
        self.assertTrue(E.note_hooks_down("stop", "engine-error", "", env=env))
        self.assertTrue(os.path.exists(os.path.join(self.d, "hooks-down.stop")))
        self.assertEqual(["stop"], [r["sub"] for r in E.read_hooks_down(env)])


class StatusLine(_Tmp):
    """Row 17 — the CLI route's status line says which hook is failing while any marker exists."""

    def test_any_marker_outranks_the_badge(self):
        with mock.patch.dict(os.environ, self.env):
            self.assertNotIn("hook failing", hook_statusline._mokata_segment(self.d, None))
            E.note_hooks_down("gate-guard", "engine-error", "")
            seg = hook_statusline._mokata_segment(self.d, None)
        self.assertIn("gate-guard hook failing", seg)
        self.assertIn("doctor", seg)


class DoctorReportsThePluginRoute(_Tmp):
    """Row 18 — a marker newer than the SessionStart stamp means the hooks are not firing."""

    def _report(self, now):
        root = os.path.join(self.d, "plugin")
        os.makedirs(os.path.join(root, ".claude-plugin"), exist_ok=True)
        Path(root, ".claude-plugin", "plugin.json").write_text(json.dumps({
            "name": "mokata", "version": __version__, "mcpServers": {"mokata": {
                "command": "uvx", "args": ["--from", PR.pin_spec(), "mokata-mcp"]}}}),
            encoding="utf-8")
        return PR.plugin_route_report(root, env=self.env, uvx="/u/uvx", now=now)

    def test_a_stale_stamp_is_not_firing_when_a_hook_failed_since(self):
        PR.record_hook_seen("session-start", self.env, now=time.time() - 7200)
        fired = [c for c in self._report(time.time()).checks if c.label == "hooks firing"][0]
        self.assertTrue(fired.ok)
        self.assertIn("2 h ago", fired.detail)
        E.note_hooks_down("secret-guard", "scan-budget", "", env=self.env)
        fired = [c for c in self._report(time.time()).checks if c.label == "hooks firing"][0]
        self.assertFalse(fired.ok)
        self.assertIn("secret-guard could not run since", fired.detail)
        self.assertIn("scan-budget", fired.detail)

    def test_a_marker_older_than_the_stamp_does_not_flip_it(self):
        E.note_hooks_down("stop", "engine-error", "", env=self.env)
        os.utime(os.path.join(self.data, "hooks-down.stop"), (1000, 1000))
        PR.record_hook_seen("session-start", self.env)
        fired = [c for c in self._report(time.time()).checks if c.label == "hooks firing"][0]
        self.assertTrue(fired.ok, fired.detail)


class Timeouts(unittest.TestCase):
    """Row 19 — one table of timeouts on both routes; only the secret guard fails closed on it."""

    def test_every_plugin_hook_carries_its_timeout_and_only_the_secret_guard_blocks(self):
        data = json.loads((HOOKS / "hooks.json").read_text(encoding="utf-8"))
        seen = set()
        for blocks in data["hooks"].values():
            for block in blocks:
                for h in block["hooks"]:
                    sub = h["command"].split()[1]
                    seen.add(sub)
                    self.assertEqual(perf.HOOK_TIMEOUT_S[sub], h.get("timeout"), sub)
                    self.assertEqual("block" if sub == "secret-guard" else None,
                                     h.get("onFailure"), sub)
        self.assertEqual(set(perf.HOOK_TIMEOUT_S), seen)

    def test_the_settings_route_carries_the_same(self):
        from mokata import harness_setup as HS
        from mokata import harness_merge
        d = tempfile.mkdtemp(prefix="mk-c-set-")
        self.addCleanup(shutil.rmtree, d, True)
        settings = Path(d, "settings.json")
        settings.write_text("{}", encoding="utf-8")
        wiring = {}
        for event, specs in HS._EXPECTED_HOOK_WIRING.items():
            wiring[event] = [dict(HS._hook_exec(str(s["script"])),
                                  **({"matcher": s["matcher"]} if s["matcher"] else {}))
                             for s in specs]
        harness_merge._merge_hooks(settings, wiring)
        written = json.loads(settings.read_text(encoding="utf-8"))["hooks"]
        n = 0
        for blocks in written.values():
            for block in blocks:
                for h in block["hooks"]:
                    sub = h["args"][0]
                    n += 1
                    self.assertEqual(perf.HOOK_TIMEOUT_S[sub], h["timeout"], sub)
                    self.assertEqual("block" if sub == "secret-guard" else None,
                                     h.get("onFailure"), sub)
        self.assertGreaterEqual(n, len(perf.HOOK_TIMEOUT_S) - 1)

    def test_each_timeout_is_far_above_the_worst_measured_p95(self):
        measured = json.loads((ROOT / "tests" / "data" / "hook_budget_measured.json").read_text(
            encoding="utf-8"))["measured"]
        for key, per_os in measured.items():
            sub = key.split("@")[0]
            if sub in perf.HOOK_TIMEOUT_S:
                worst_s = max(per_os.values()) / 1000.0
                self.assertGreaterEqual(perf.HOOK_TIMEOUT_S[sub], 60 * worst_s, key)

    def test_the_copies_match_the_table_and_every_timeout_is_under_the_default(self):
        self.assertEqual(perf.HOOK_TIMEOUT_S, E.HOOK_TIMEOUT_S)
        self.assertEqual(set(perf.HOOK_TIMEOUT_S), set(E.HOOK_SUBS))
        self.assertEqual(set(perf.HOOK_KINDS) - {"statusline"}, set(E.HOOK_SUBS))
        self.assertTrue(all(0 < t < 600 for t in perf.HOOK_TIMEOUT_S.values()))
        self.assertLess(perf.HOOK_STDIN_IDLE_S, min(perf.HOOK_TIMEOUT_S.values()))

    def test_the_floor_is_derived_from_the_manifest(self):
        from mokata import claude_code_version as CC
        self.assertEqual((2, 1, 295), CC.MIN_VERSION)
        self.assertEqual(CC.since("hook.onFailure"), CC.MIN_VERSION)


class GateGuardSays(_Tmp):
    """Row 20 — the gate guard's fail-open floor is SHOWN (systemMessage, code + class only) and
    leaves a marker; the http door carries it."""

    def test_an_internal_error_is_a_system_message_and_a_marker(self):
        canary = "/secret/path/CANARY"
        out = io.StringIO()
        payload = json.dumps({"session_id": "s", "cwd": self.d, "tool_name": "Write",
                              "tool_input": {"file_path": os.path.join(self.d, "a.py"),
                                             "content": "x"}})
        with mock.patch.dict(os.environ, self.env), \
                mock.patch("mokata.gate_hook.find_mokata_root", side_effect=OSError(canary)), \
                mock.patch.object(sys, "stdin", io.StringIO(payload)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = hook_gate.gate_guard_main([])
        self.assertEqual(0, rc, "still fails open, as ruled")
        msg = json.loads(out.getvalue())["systemMessage"]
        self.assertIn("engine-error, OSError", msg)
        self.assertNotIn("CANARY", msg)
        self.assertEqual({"sub": "gate-guard", "code": "engine-error", "class": "OSError"},
                         self.marker("gate-guard"))
        with mock.patch.dict(os.environ, self.env), \
                mock.patch("mokata.gate_hook.find_mokata_root", side_effect=OSError(canary)):
            code, message, decision = hook_gate.pretooluse_verdict({"tool_name": "NotebookEdit",
                                                            "cwd": self.d, "tool_input": {
                                                                "notebook_path": "n.ipynb"}})
        from mokata.ide import gate_door as G
        self.assertEqual((0, "allow"), (code, decision))
        self.assertEqual({"systemMessage": message}, G.http_answer((code, message, decision))[1])
        self.assertIn("failing open", message)


if __name__ == "__main__":
    unittest.main()
