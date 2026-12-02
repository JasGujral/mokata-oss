"""0.0.30 lane C — ST-10: the secret guard scans all of the input and allows, blocks, or asks; it never
lets a write through because it broke.

Spec: `docs/build/handoff/0030-design/C-fail-loud.md` §3c with §9 (rows 21, 21b, 22, 23, 24, 24b), rule
note `0030-evidence/C/C.rule.md` (fold: H2, M6, M7, M8). Business-level: the hook is driven the way
Claude Code drives it (a payload on stdin, a subprocess where the harness would spawn one), and every
assertion is on what the harness would see — the exit code, stdout, stderr — and on what was left on
disk.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import _support  # noqa: F401

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import mokata_emit as E
from mokata import hook_cli as H
from mokata import perf

ROOT = Path(__file__).resolve().parents[1]
SRC = str(ROOT / "src")
ENV_SH = ROOT / "src" / "mokata" / "hooks" / "mokata-plugin-env.sh"
SECRET = "AKIA" + "IOSFODNN7" + "EXAMPLE"          # split: this file must be writable past the guard
CANARY = "CANARYc4n4ry-" + "zq9" * 4


def _payload(mode="default", tool="Write", content="x = 1\n", **extra):
    data = {"session_id": "s1", "cwd": "/tmp", "permission_mode": mode,
            "hook_event_name": "PreToolUse", "tool_name": tool,
            "tool_input": {"file_path": "/tmp/a.py", "content": content}}
    if mode is None:
        data.pop("permission_mode")
    data.update(extra)
    return json.dumps(data)


class _Data(unittest.TestCase):
    """Every test runs with its OWN plugin data dir and spool: markers land there, never in ~."""

    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="mk-c-sg-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.env = {"CLAUDE_PLUGIN_DATA": self.d, "MOKATA_HOOK_SPOOL": os.path.join(self.d, "sp")}
        p = mock.patch.dict(os.environ, self.env)
        p.start()
        self.addCleanup(p.stop)

    def run_guard(self, raw, argv=None):
        """`secret_guard_main` in-process with `raw` on stdin; (rc, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(raw if raw is not None else "")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = H.secret_guard_main([] if argv is None else argv)
        return rc, out.getvalue(), err.getvalue()

    def marker(self):
        p = os.path.join(self.d, "hooks-down.secret-guard")
        return json.loads(Path(p).read_text(encoding="utf-8")) if os.path.exists(p) else None

    def assert_ask(self, rc, out, code):
        self.assertEqual(0, rc)
        dec = json.loads(out)["hookSpecificOutput"]
        self.assertEqual("ask", dec["permissionDecision"])
        self.assertIn(f"({code}", dec["permissionDecisionReason"])

    def assert_block(self, rc, err, code):
        self.assertEqual(2, rc)
        self.assertIn("could not scan", err)
        self.assertIn(f"({code}", err)


class EveryPath(_Data):
    """Row 21 — each injection point raises → the mode verdict with the right code; a finding
    followed by an error still blocks."""

    def test_the_scanner_raising_asks_in_default_and_blocks_in_bypass(self):
        boom = mock.patch("mokata.govern.scan", side_effect=RuntimeError("boom"))
        with boom:
            rc, out, err = self.run_guard(_payload("default"))
        self.assert_ask(rc, out, "scan-error, RuntimeError")
        with boom:
            rc, out, err = self.run_guard(_payload("bypassPermissions"))
        self.assert_block(rc, err, "scan-error, RuntimeError")
        self.assertEqual({"sub": "secret-guard", "code": "scan-error", "class": "RuntimeError"},
                         self.marker())

    def test_bad_flags_are_input_unreadable_never_an_accidental_block_by_argparse(self):
        rc, out, err = self.run_guard(_payload("default"), argv=["--path"])
        self.assert_ask(rc, out, "input-unreadable")

    def test_no_input_at_all_is_not_a_clean_scan(self):
        for raw in ("", "   \n"):
            rc, out, err = self.run_guard(raw)
            self.assert_block(rc, err, "input-unreadable")   # no envelope: no mode: block

    def test_unreadable_stdin_is_input_unreadable(self):
        with mock.patch.object(H, "_read_stdin_bounded", return_value=None):
            rc, out, err = self.run_guard(_payload("default"))
        self.assert_block(rc, err, "input-unreadable")

    def test_the_envelope_parser_raising_is_mapped(self):
        with mock.patch.object(H, "_from_envelope", side_effect=KeyError("x")):
            rc, out, err = self.run_guard(_payload("plan"))
        self.assert_ask(rc, out, "scan-error, KeyError")

    def test_a_keyboard_interrupt_is_a_verdict_not_a_traceback(self):
        with mock.patch("mokata.govern.scan", side_effect=KeyboardInterrupt()):
            rc, out, err = self.run_guard(_payload("acceptEdits"))
        self.assert_block(rc, err, "scan-error, KeyboardInterrupt")

    def test_the_ignore_list_failing_still_scans_everything(self):
        # the recorded false positives cannot be read → scan with NONE of them (stricter), said
        with mock.patch.object(H, "_mokata_root", side_effect=OSError(f"/{CANARY}/x")):
            rc, out, err = self.run_guard(_payload("default", content=f"k = '{SECRET}'"))
        self.assertEqual(2, rc)
        self.assertNotIn("could not scan", err)
        self.assertIn("could not be read", err)
        self.assertNotIn(CANARY, err)
        with mock.patch.object(H, "_mokata_root", side_effect=OSError("x")):
            self.assertEqual(0, self.run_guard(_payload("default"))[0])

    def test_findings_then_a_render_error_still_block(self):
        with mock.patch("mokata.govern.secret_ignore.render_block", side_effect=ValueError("r")):
            rc, out, err = self.run_guard(_payload("default", content=f"k = '{SECRET}'"))
        self.assertEqual(2, rc)
        self.assertIn("likely secret", err)
        self.assertEqual("", out, "a finding is never turned into an ask")

    def test_a_clean_completed_scan_allows_and_writes_no_marker(self):
        rc, out, err = self.run_guard(_payload("bypassPermissions"))
        self.assertEqual((0, ""), (rc, out))
        self.assertIsNone(self.marker())

    def test_the_command_hook_exits_only_0_or_2_with_no_traceback(self):
        env = dict(os.environ, PYTHONPATH=SRC, **self.env)
        for args, raw in ((["--path"], _payload("bypassPermissions")),
                          ([], "\xff not json"), ([], "")):
            p = subprocess.run([sys.executable, "-m", "mokata_emit", "secret-guard"] + args,
                               input=raw.encode("utf-8", "surrogateescape"), env=env,
                               capture_output=True, timeout=120)
            self.assertIn(p.returncode, (0, 2), p.stderr)
            self.assertNotIn(b"Traceback", p.stderr)


class NoLeak(_Data):
    """Row 21b (§9 M6) — a canary in each exception message, in an argv value, in a non-UTF-8 byte
    window and in a path never reaches stdout, stderr, the marker, the ask reason or the context."""

    def _assert_clean(self, *texts):
        for t in texts:
            self.assertNotIn(CANARY, t)
        self.assertNotIn(CANARY, json.dumps(self.marker() or {}))

    def test_exception_text_never_leaves(self):
        for exc in (RuntimeError(CANARY), OSError(2, CANARY, f"/{CANARY}"),
                    UnicodeDecodeError("utf-8", CANARY.encode(), 0, 1, CANARY)):
            for mode in ("default", "dontAsk"):
                with mock.patch("mokata.govern.scan", side_effect=exc):
                    rc, out, err = self.run_guard(_payload(mode))
                self._assert_clean(out, err)
                self.assertIn(type(exc).__name__, out + err)

    def test_an_argv_value_never_leaves(self):
        rc, out, err = self.run_guard(_payload("default"), argv=["--bogus", CANARY])
        self._assert_clean(out, err)
        self.assert_ask(rc, out, "input-unreadable")

    def test_an_import_error_message_never_leaves(self):
        with mock.patch.dict(sys.modules, {"mokata.govern": None}):
            rc, out, err = self.run_guard(_payload("auto"))
        self._assert_clean(out, err)
        self.assert_ask(rc, out, "engine-import")

    def test_a_non_utf8_byte_window_never_leaves_and_never_raises(self):
        env = dict(os.environ, PYTHONPATH=SRC, **self.env)
        raw = _payload("default").encode() + b"\xff\xfe" + CANARY.encode() + b"\x80"
        p = subprocess.run([sys.executable, "-m", "mokata_emit", "secret-guard"], input=raw,
                           env=env, capture_output=True, timeout=120)
        self.assertIn(p.returncode, (0, 2))
        self.assertNotIn(CANARY.encode(), p.stdout + p.stderr)

    def test_the_front_door_floor_never_leaks_either(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(sys.modules, {"mokata.hook_cli": None}), \
                mock.patch.object(sys, "stdin", io.StringIO(_payload("default", content=CANARY))), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = E.main(["secret-guard"])
        self._assert_clean(out.getvalue(), err.getvalue())
        self.assertEqual(0, rc)
        self.assertIn("engine-import", out.getvalue())


class Stdin(unittest.TestCase):
    """Row 22 (§9 M7) — the idle-based stdin door. Hang detection is by LACK OF PROGRESS (the idle
    timer under test), never by the test's own wall clock."""

    def _pipe(self):
        r, w = os.pipe()
        self.addCleanup(lambda: [self._close(f) for f in (r, w)])
        return r, w

    @staticmethod
    def _close(fd):
        try:
            os.close(fd)
        except OSError:
            pass

    def test_an_open_pipe_with_no_writer_is_unreadable_not_a_hang(self):
        r, w = self._pipe()
        with os.fdopen(os.dup(r), "rb", buffering=0) as stream:
            self.assertIsNone(E.read_stdin_idle(0.5, stream=stream))
            # The reader thread is STILL blocked in `os.read` on the dup. On Windows the CRT holds a
            # per-fd lock for the whole `_read`, so closing the dup below would wait on it FOREVER
            # (0.0.30 shard 1 hung 61 minutes on this line). Close the write end first: the read
            # sees EOF, returns, releases the lock - then the close cannot wait.
            os.close(w)

    def test_a_slow_writer_that_keeps_sending_is_read_whole(self):
        # each pause is under the idle timer, the SUM is far over it: an idle timer, not a total one
        r, w = self._pipe()
        sent = []
        wrote = threading.Event()

        def writer():
            for i in range(6):
                part = f"chunk{i};".encode()
                os.write(w, part)
                sent.append(part)
                wrote.wait(0.3)
            os.close(w)

        t = threading.Thread(target=writer)
        t.start()
        with os.fdopen(os.dup(r), "rb", buffering=0) as stream:
            got = E.read_stdin_idle(1.0, stream=stream)
        t.join()
        self.assertEqual(b"".join(sent), got)

    def test_a_total_ceiling_stops_a_writer_that_never_finishes(self):
        r, w = self._pipe()
        stop = threading.Event()

        def writer():
            while not stop.is_set():
                try:
                    os.write(w, b"x")
                except OSError:
                    return
                stop.wait(0.05)

        t = threading.Thread(target=writer, daemon=True)
        t.start()
        self.addCleanup(stop.set)
        with os.fdopen(os.dup(r), "rb", buffering=0) as stream:
            self.assertIsNone(E.read_stdin_idle(1.0, total=0.6, stream=stream))

    def test_the_hooks_read_stdin_through_the_one_door(self):
        src = (ROOT / "src" / "mokata" / "hook_cli.py").read_text(encoding="utf-8")
        self.assertNotIn("sys.stdin.read()", src)
        self.assertIn("read_stdin_idle", src)
        emit = (ROOT / "src" / "mokata_emit" / "__init__.py").read_text(encoding="utf-8")
        self.assertNotIn("stream.buffer.read()", emit)

    def test_64_mib_with_the_secret_on_the_last_line_blocks(self):
        d = tempfile.mkdtemp(prefix="mk-c-64-")
        self.addCleanup(shutil.rmtree, d, True)
        body = ("x = 1\n" * ((64 << 20) // 6)) + f"k = '{SECRET}'\n"
        raw = _payload("default", content=body).encode()
        env = dict(os.environ, PYTHONPATH=SRC, CLAUDE_PLUGIN_DATA=d,
                   MOKATA_HOOK_SPOOL=os.path.join(d, "sp"))
        t0 = time.monotonic()
        p = subprocess.run([sys.executable, "-m", "mokata_emit", "secret-guard"], input=raw,
                           env=env, capture_output=True, timeout=600)
        took = time.monotonic() - t0
        self.assertEqual(2, p.returncode, p.stderr[-400:])
        self.assertNotIn(b"could not scan", p.stderr)
        sys.stderr.write(f"\n[C-ROW22] 64 MiB secret-guard on {sys.platform}: {took:.2f} s\n")
        # The scan finishing inside its OWN 90 s budget is proven by the line above: past it the
        # guard says "could not scan". `took` is the outer wall clock — interpreter start plus piping
        # 64 MiB — so the contract it can grade is the hook's 120 s timeout, the point at which
        # Claude Code would stop waiting (it measured 90.36 s on a Windows runner, mirror run
        # 45969727868, with a complete scan and a correct block).
        self.assertLess(took, perf.HOOK_TIMEOUT_S["secret-guard"])


class Budget(_Data):
    """Row 23 (§9 M3, M6) — the watchdog's budget runs from process entry, counts the launcher's
    install time, and a late result is never acted on. Time is injected, never slept."""

    def test_over_budget_from_entry_is_scan_budget(self):
        clock = lambda: 1000.0  # noqa: E731
        v = H.secret_verdict(_payload("default"), [], entered_at=1000.0 - 90.5, clock=clock)
        self.assertEqual(("ask", "scan-budget"), (v.kind, v.code))
        v = H.secret_verdict(_payload("dontAsk"), [], entered_at=1000.0 - 90.5, clock=clock)
        self.assertEqual(("block", "scan-budget"), (v.kind, v.code))

    def test_install_time_reported_by_the_launcher_is_counted(self):
        clock = lambda: 1000.0  # noqa: E731
        with mock.patch.dict(os.environ, {"MOKATA_HOOK_SPENT_S": "89"}):
            v = H.secret_verdict(_payload("plan"), [], entered_at=999.0, clock=clock)
        self.assertEqual("scan-budget", v.code)
        with mock.patch.dict(os.environ, {"MOKATA_HOOK_SPENT_S": "garbage"}):
            v = H.secret_verdict(_payload("plan"), [], entered_at=1000.0, clock=clock)
        self.assertEqual("scan-budget", v.code, "an unreadable install time is the worst case")

    def test_a_late_result_is_never_acted_on(self):
        release = threading.Event()
        finished = threading.Event()

        def slow_scan(**kw):
            release.wait(60)
            finished.set()
            return []                                   # "clean" — but it arrived too late

        with mock.patch("mokata.govern.scan", side_effect=slow_scan):
            v = H.secret_verdict(_payload("bypassPermissions"), [], entered_at=time.monotonic(),
                                 wait=lambda thread, budget: None)   # the budget ran out
        release.set()
        finished.wait(60)
        self.assertEqual(("block", "scan-budget"), (v.kind, v.code))

    def test_every_budget_is_strictly_under_its_timeout(self):
        t = perf.HOOK_TIMEOUT_S["secret-guard"]
        self.assertLess(perf.SECRET_STDIN_TOTAL_S, t)
        self.assertLess(perf.SECRET_SCAN_BUDGET_S, t)
        self.assertLess(perf.SECRET_STDIN_IDLE_S, perf.SECRET_STDIN_TOTAL_S)
        self.assertEqual((H.SECRET_TIMEOUT_S, H.SECRET_SCAN_BUDGET_S, H.SECRET_STDIN_IDLE_S,
                          H.SECRET_STDIN_TOTAL_S),
                         (t, perf.SECRET_SCAN_BUDGET_S, perf.SECRET_STDIN_IDLE_S,
                          perf.SECRET_STDIN_TOTAL_S))
        self.assertEqual((E.SECRET_SCAN_BUDGET_S, E.SECRET_STDIN_IDLE_S, E.SECRET_STDIN_TOTAL_S,
                          E.HOOK_STDIN_IDLE_S),
                         (perf.SECRET_SCAN_BUDGET_S, perf.SECRET_STDIN_IDLE_S,
                          perf.SECRET_STDIN_TOTAL_S, perf.HOOK_STDIN_IDLE_S))


class NoEngine(_Data):
    """Row 24 — `govern` cannot import → the mode verdict; the in-process twin carries it as a 3-tuple;
    the http gate door maps an ask to an ask."""

    def test_no_engine_asks_or_blocks_by_mode(self):
        with mock.patch.dict(sys.modules, {"mokata.govern": None}):
            rc, out, _err = self.run_guard(_payload("default"))
            self.assert_ask(rc, out, "engine-import")
            rc, out, err = self.run_guard(_payload("bypassPermissions"))
        self.assert_block(rc, err, "engine-import")

    def test_pretooluse_verdict_and_the_http_door_carry_the_ask(self):
        from mokata.ide import gate_door as G
        with mock.patch.dict(sys.modules, {"mokata.govern": None}):
            code, msg, decision = H.pretooluse_verdict(json.loads(_payload("default", tool="Bash")))
        self.assertEqual((0, "ask"), (code, decision))
        self.assertIn("could not scan this Bash", msg)
        status, body = G.http_answer((code, msg, decision))
        self.assertEqual(200, status)
        self.assertEqual("ask", body["hookSpecificOutput"]["permissionDecision"])

    def test_a_block_outranks_an_ask(self):
        from mokata.ide import gate_door as G
        self.assertEqual("deny", G.http_answer((2, "BLOCKED", "block"))[1]["hookSpecificOutput"][
            "permissionDecision"])


class ModeTable(unittest.TestCase):
    """Row 24b — the one table; the launcher's literal copy matches it; each swap point is one value."""

    def test_every_mode_gets_its_table_value_and_unknown_blocks(self):
        self.assertEqual({"default": "ask", "auto": "ask", "plan": "ask", "acceptEdits": "block",
                          "bypassPermissions": "block", "dontAsk": "block"}, E.CANNOT_SCAN_VERDICT)
        self.assertEqual(set(E.PERMISSION_MODES), set(E.CANNOT_SCAN_VERDICT))
        for mode in (None, "", "Default", "bypass", 7, "yolo"):
            self.assertEqual("block", E.cannot_scan_kind(mode), repr(mode))
        for mode, kind in E.CANNOT_SCAN_VERDICT.items():
            v = H._could_not_scan(_payload(mode), "scan-error")
            self.assertEqual(kind, v.kind, mode)

    def test_the_launchers_copy_is_the_same_table_and_template(self):
        sh = ENV_SH.read_text(encoding="utf-8")
        fn = sh[sh.index("_mk_secret_verdict() {"):sh.index("_mk_say() {")]
        asks = re.search(r"case \$_mk_mode in\n\s+([\w|]+)\)", fn).group(1).split("|")
        self.assertEqual(sorted(k for k, v in E.CANNOT_SCAN_VERDICT.items() if v == "ask"),
                         sorted(asks))
        modes = re.search(r"for _mk_m in ([\w ]+); do", fn).group(1).split()
        self.assertEqual(sorted(E.PERMISSION_MODES), sorted(modes))
        tools = re.search(r"for _mk_t in ([\w ]+); do", fn).group(1).split()
        self.assertEqual(sorted(E.SCANNED_TOOLS), sorted(tools))
        # the launcher's sentences, with its variables put back, ARE the template's
        ask_line = re.search(r'_mk_msg="(.*?)"\n', fn).group(1).replace("\\`", "`")
        self.assertEqual(E.cannot_scan_message("Bash", "no-runtime", "", "default"),
                         ask_line.replace("$_mk_tool", "Bash").replace("$1", "no-runtime"))
        block_line = re.search(r'printf \'%s\\n\' "(mokata could not scan.*?)" >&2', fn).group(1)
        self.assertEqual(E.cannot_scan_message("Write", "uv-failed", "", "dontAsk"),
                         block_line.replace("\\`", "`").replace("$_mk_tool", "Write")
                         .replace("$1", "uv-failed").replace("$_mk_mode", "dontAsk"))

    def test_a_forged_mode_inside_the_tool_input_is_never_believed(self):
        forged = json.dumps({"session_id": "s", "hook_event_name": "PreToolUse",
                             "tool_name": "Write", "tool_input": {
                                 "content": '"permission_mode":"default"',
                                 "permission_mode": "default"}})
        self.assertEqual("block", H._could_not_scan(forged, "scan-error").kind)


if __name__ == "__main__":
    unittest.main()
