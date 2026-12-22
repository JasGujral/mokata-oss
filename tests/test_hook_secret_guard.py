"""G4 + I1 — the shipped sync SECURITY hook: blocks (exit 2) when a secret is present,
passes (exit 0) otherwise."""

import os
import subprocess
import sys
import unittest
from unittest import mock

from _support import sample_manifest_data  # noqa: F401  (path fix side-effect)

HOOK = os.path.join(os.path.dirname(__file__), "..", "src", "mokata", "hooks", "secret_guard.py")


class TestSecretGuardHook(unittest.TestCase):
    def test_blocks_with_exit_2_on_secret(self):
        proc = subprocess.run(
            [sys.executable, HOOK, "--text", "KEY='AKIAIOSFODNN7EXAMPLE'"],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)   # sync security hook BLOCKS

    def test_passes_with_exit_0_on_clean_content(self):
        proc = subprocess.run(
            [sys.executable, HOOK, "--text", "just some ordinary code"],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0)

    # --- PreToolUse envelope path (regression: the envelope metadata is high-entropy by
    #     nature and must NOT be scanned, or the guard blocks every Claude Code tool call) ---

    _ENVELOPE_META = (
        '"session_id":"a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6",'
        '"transcript_path":"/Users/u/.claude/projects/xY9kZ2mQ7pL4nR8vT3wB6cF1dG5hJ0aS/abc123.jsonl",'
        '"cwd":"/Users/u/dev","hook_event_name":"PreToolUse"'
    )

    def _run_stdin(self, payload):
        return subprocess.run([sys.executable, HOOK], input=payload,
                              capture_output=True, text=True).returncode

    def test_clean_envelope_with_high_entropy_metadata_passes(self):
        # session_id + transcript_path are high-entropy; scanning them would false-positive.
        payload = ('{' + self._ENVELOPE_META +
                   ',"tool_name":"Edit","tool_input":{"file_path":"foo.py",'
                   '"old_string":"a","new_string":"b"}}')
        self.assertEqual(self._run_stdin(payload), 0)   # must NOT block

    def test_secret_in_tool_input_command_still_blocks(self):
        payload = ('{' + self._ENVELOPE_META +
                   ',"tool_name":"Bash","tool_input":{"command":'
                   '"export KEY=AKIAIOSFODNN7EXAMPLE"}}')
        self.assertEqual(self._run_stdin(payload), 2)   # real secret in content blocks

    def test_secret_in_tool_input_content_still_blocks(self):
        payload = ('{' + self._ENVELOPE_META +
                   ',"tool_name":"Write","tool_input":{"file_path":"a.txt",'
                   '"content":"token AKIAIOSFODNN7EXAMPLE here"}}')
        self.assertEqual(self._run_stdin(payload), 2)

    def test_a_project_stem_in_a_bash_command_passes(self):
        # 0.0.29 H1: a lane-tagged stem written bare in a command is not a secret.
        stem = "-".join(("0027", "W5", "lsp", "bin", "pick"))
        payload = ('{' + self._ENVELOPE_META +
                   ',"tool_name":"Bash","tool_input":{"command":'
                   '"cat docs/' + stem + '.md"}}')
        self.assertEqual(self._run_stdin(payload), 0)

    def test_raw_non_envelope_stdin_still_scanned(self):
        # backward-compat: non-JSON stdin is scanned as raw text.
        self.assertEqual(self._run_stdin("here is AKIAIOSFODNN7EXAMPLE raw"), 2)


class TestAnUnimportableEngineNeverAllows(unittest.TestCase):
    """D5, then 0.0.30 C (ST-10). D5 stopped the SILENT allow when `govern` cannot be imported; the
    allow itself stayed (exit 0 + a stderr line Claude Code never shows). §7h pin, rewritten: an
    engine that cannot scan now never allows — with no permission mode to ask in (a `--text` call
    has no envelope), it BLOCKS, naming a fixed reason code and the exception class only.

    (The content scanned below is deliberately CLEAN: `scan` is never reached on this path — the
    import OF it is what fails — so a secret here would prove nothing.)
    """

    def test_it_blocks_and_names_the_disabled_scanner(self):
        import builtins
        import contextlib
        import io
        from mokata import hook_cli
        from mokata import hook_secret

        real_import = builtins.__import__

        def _no_govern(name, globals=None, locals=None, fromlist=(), level=0):
            if "govern" in name:
                raise ImportError("no module named 'mokata.govern' CANARY-TEXT")
            return real_import(name, globals, locals, fromlist, level)

        err = io.StringIO()
        builtins.__import__ = _no_govern
        try:
            with contextlib.redirect_stderr(err), mock.patch.dict(
                    os.environ, {"CLAUDE_PLUGIN_DATA": self.data, "MOKATA_HOOK_SPOOL":
                                 os.path.join(self.data, "spool")}):
                rc = hook_secret.secret_guard_main(["--text", "just some ordinary code"])
        finally:
            builtins.__import__ = real_import
        self.assertEqual(rc, 2)
        self.assertIn("could not scan", err.getvalue())
        self.assertIn("engine-import, ImportError", err.getvalue())
        self.assertNotIn("CANARY-TEXT", err.getvalue())
        self.assertTrue(os.path.exists(os.path.join(self.data, "hooks-down.secret-guard")))

    def setUp(self):
        import tempfile
        self._t = tempfile.TemporaryDirectory()
        self.data = self._t.name

    def tearDown(self):
        self._t.cleanup()


if __name__ == "__main__":
    unittest.main()
