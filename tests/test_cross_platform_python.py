"""Stage 28 + Stage 53b — cross-platform hook invocation (Windows + macOS + Linux).

Stage 53b superseded the bare-`python3` / `sh launch.sh` resolution chain with the
``mokata-hook`` console entry point — resolved on PATH exactly like ``mokata-mcp``:

1. Anything mokata *writes* (the `setup claude` hook block) wires ``mokata-hook
   <subcommand>`` — no bare ``python3`` a minimal PATH (macOS GUI) or Windows
   (python/py) wouldn't resolve.
2. The shipped plugin ``hooks/hooks.json`` also wires ``mokata-hook <subcommand>``.

``hooks/launch.sh`` still ships as a last-resort fallback for a pure-plugin-without-pip
install and is exercised below as a standalone resolver, but it is no longer on the
default hook path.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import _support  # noqa: F401  (puts src/ on the path)

from mokata import harness_setup
from mokata import harness_merge
from mokata import harness_apply

ROOT = Path(__file__).resolve().parents[1]
LAUNCH = ROOT / "src" / "mokata" / "hooks" / "launch.sh"
HOOKS_JSON = ROOT / "src" / "mokata" / "hooks" / "hooks.json"

import shutil

SH = shutil.which("sh")
needs_sh = unittest.skipUnless(SH, "POSIX sh not available (e.g. Windows without git-bash)")


# ---------------------------------------------------------------------------
# Layer 1 — mokata-written commands wire the `mokata-hook` console entry point
# ---------------------------------------------------------------------------

class TestSetupUsesConsoleEntryPoint(unittest.TestCase):
    def test_hook_command_uses_mokata_hook_not_bare_python3(self):
        cmd = harness_setup._hook_command("session_start.py")
        # The `mokata-hook` console entry point — never a bare `python3` that a minimal
        # PATH (macOS GUI launch) or Windows (python/py) wouldn't find.
        self.assertIn("mokata-hook", cmd)
        self.assertIn("session-start", cmd)
        self.assertNotRegex(cmd, r'(^|\s)python3(\s|$)')

    def test_setup_writes_mokata_hook_into_settings(self):
        with tempfile.TemporaryDirectory() as d:
            harness_apply.setup_harness(
                "claude", root=d, assume_yes=True, out=lambda _: None)
            settings = json.loads(
                (Path(d) / ".claude" / "settings.json").read_text(encoding="utf-8"))
            for event in ("SessionStart", "PreToolUse"):
                for entry in settings["hooks"][event]:
                    for h in entry["hooks"]:
                        self.assertIn("mokata-hook", h["command"])
                        # the wired command must not rely on bare `python3` on PATH
                        self.assertNotRegex(
                            h["command"], r'(^|\s)python3(\s|$)')

    def test_mokata_hook_still_detected_after_change(self):
        # idempotency/unsetup rely on _is_mokata_hook matching our wired command
        cmd = harness_setup._hook_command("secret_guard.py")
        self.assertTrue(
            harness_merge._is_mokata_hook(
                {"hooks": [{"type": "command", "command": cmd}]}))


# ---------------------------------------------------------------------------
# Layer 2 — the plugin hooks.json wires the console entry point (Stage 53b)
# ---------------------------------------------------------------------------

class TestHooksJsonUsesConsoleEntryPoint(unittest.TestCase):
    def test_hooks_json_invokes_the_self_resolving_shim(self):
        # HOOK-RESOLVE amended this pin. A plugin hooks.json is STATIC — it cannot carry the
        # absolute console-script path `mokata setup` writes — so a BARE `mokata-hook` was
        # silently unresolvable on a GUI-minimal PATH and the gates never ran. It now invokes
        # the self-resolving shim under ${CLAUDE_PLUGIN_ROOT}, which runs the same ladder at
        # hook time. The pin is the NEW shape: shim-invoking, never a bare name.
        flat = json.dumps(json.loads(HOOKS_JSON.read_text(encoding="utf-8")))
        for sub in ("session-start", "secret-guard", "gate-guard", "dirty-track"):
            self.assertIn(f"mokata-hook-launch\\\" {sub}", flat,
                          f"hooks.json must invoke the shim for {sub}")
            self.assertNotIn(f"mokata-hook {sub}", flat,
                             f"{sub} must NOT be wired by bare name (silently unresolvable)")
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/src/mokata/hooks/mokata-hook-launch", flat)
        # no fragile resolution remains: no bare python3, no `sh launch.sh`
        self.assertNotRegex(flat, r'(^|\s)python3(\s|\\|$)')
        self.assertNotIn("launch.sh", flat)

    def test_launcher_still_ships_as_fallback(self):
        # launch.sh remains for the pure-plugin-without-pip last resort (it launches the
        # standalone hooks/*.py shims by script path — a different interface from the
        # HOOK-RESOLVE shim, which takes a mokata-hook SUBCOMMAND).
        self.assertTrue(LAUNCH.exists(), "hooks/launch.sh must still ship")
        # and the standalone shim scripts it would launch still exist.
        self.assertTrue((ROOT / "src" / "mokata" / "hooks" / "session_start.py").exists())
        self.assertTrue((ROOT / "src" / "mokata" / "hooks" / "secret_guard.py").exists())


# ---------------------------------------------------------------------------
# The launcher resolver (run as a real subprocess)
# ---------------------------------------------------------------------------

@needs_sh
class TestLauncherResolver(unittest.TestCase):
    def _run(self, target, *, env=None, extra_args=()):
        return subprocess.run(
            [SH, str(LAUNCH), str(target), *extra_args], stdin=subprocess.DEVNULL,
            capture_output=True, text=True, env=env)

    def _marker_script(self, d):
        p = Path(d) / "probe.py"
        p.write_text(
            "import sys\n"
            "print('MOKATA_OK ' + sys.executable)\n"
            "print('argv ' + ' '.join(sys.argv[1:]))\n", encoding="utf-8")
        return p

    def test_resolves_and_runs_target(self):
        with tempfile.TemporaryDirectory() as d:
            probe = self._marker_script(d)
            res = self._run(probe)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("MOKATA_OK", res.stdout)

    def test_forwards_extra_args(self):
        with tempfile.TemporaryDirectory() as d:
            probe = self._marker_script(d)
            res = self._run(probe, extra_args=("--flag", "value"))
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("argv --flag value", res.stdout)

    def test_mokata_python_override_is_honored(self):
        # Force resolution to depend ONLY on the override: empty PATH + empty
        # common-dirs means nothing else can satisfy it.
        with tempfile.TemporaryDirectory() as d:
            probe = self._marker_script(d)
            env = dict(os.environ)
            env["PATH"] = ""
            env["MOKATA_PYTHON_DIRS"] = ""
            env["MOKATA_PYTHON"] = sys.executable
            res = self._run(probe, env=env)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("MOKATA_OK", res.stdout)

    def test_degrades_clean_when_no_interpreter(self):
        # No PATH, no common dirs, no override → exit 0 (never block) + a clear
        # one-line message on stderr. The target is NOT run.
        with tempfile.TemporaryDirectory() as d:
            probe = self._marker_script(d)
            env = dict(os.environ)
            env["PATH"] = ""
            env["MOKATA_PYTHON_DIRS"] = ""
            env.pop("MOKATA_PYTHON", None)
            res = self._run(probe, env=env)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertNotIn("MOKATA_OK", res.stdout)
            self.assertTrue(res.stderr.strip(), "expected a clear message on stderr")
            self.assertIn("mokata", res.stderr.lower())

    def test_missing_target_arg_degrades_clean(self):
        res = subprocess.run([SH, str(LAUNCH)], stdin=subprocess.DEVNULL,
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 0)
        self.assertIn("mokata", res.stderr.lower())

    @unittest.skipIf(os.name == "nt",
                     "launch.sh empty-PATH resolution via a python3 symlink is a POSIX / "
                     "macOS-GUI path; Windows resolves the interpreter via the mokata-hook "
                     "console entry, not the bash shim.")
    def test_resolves_via_common_dir_when_path_empty(self):
        # Empty PATH, but a common dir holds a `python3` → the launcher must
        # find it there (the macOS-GUI minimal-PATH case). Build a deterministic
        # bin dir with a `python3` symlink to this interpreter.
        with tempfile.TemporaryDirectory() as d:
            probe = self._marker_script(d)
            bindir = Path(d) / "bin"
            bindir.mkdir()
            link = bindir / "python3"
            os.symlink(sys.executable, link)
            env = dict(os.environ)
            env["PATH"] = ""
            env["MOKATA_PYTHON_DIRS"] = str(bindir)
            env.pop("MOKATA_PYTHON", None)
            res = self._run(probe, env=env)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("MOKATA_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
