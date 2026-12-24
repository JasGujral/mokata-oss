"""0.0.32 H7b — the traced defects (doc 114 §6.4, §7.1, §7.2, §7.5), each held by a test.

The H7a probes that redded live in their own `test_h7b_*` modules, moved with their assertions as
filed. This module holds the doors each fix put in place, attacked directly:

  * the git output door (`diffs.pinned_argv`): every `-c` pin on every call, and a user's prefix
    config cannot rename a file in ANY surface that parses a patch (the nav regions too);
  * the paging door (`ide.paging`): bounded, places itself, refuses a bad offset;
  * ST-11: a too-large blob never reaches `git show`; existence is asked with `cat-file -s`;
  * ST-12: the `-z` status parse keeps a rename's new path and drops its source;
  * ST-13: an atomic rewrite keeps the target's mode; a new file stays 0600 unless shared;
  * ST-15: a lock the filesystem refuses is ONE named error, never retried;
  * ST-16: a listening, owned, silent server is busy (no second start), anything else is not;
  * IE-2: the started server's stderr goes to a private log, not DEVNULL;
  * EXPLAIN-HANDOFF-NO-GRANT: no `claude` starts in a terminal without a live unlock;
  * ST-2: one tool call's hooks, summed at their ceilings, stay within the per-call cap;
  * the display door (`legibility.printable`) and the CLI door (a named error, a full disk).
"""
import errno
import io
import json
import os
import shutil
import sqlite3
import stat
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import _support  # noqa: F401
import _h7a_probe as H

from mokata import atomicfile, legibility, oslock, perf
from mokata.ide import diffs as D
from mokata.ide import launch as L
from mokata.ide import paging as P
from mokata.ide import proof_resolve as PR
from mokata.memory import backends as MB
from mokata.memory import intentions as I

POSIX = os.name != "nt"


class _Repo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="h7b-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo, self.home = os.path.join(self.tmp, "repo"), os.path.join(self.tmp, "home")
        os.makedirs(self.repo)
        os.makedirs(self.home)
        H.pin_process(self, self.home)
        H.git(self.repo, "init", "-q", "-b", "main")
        H.commit_file(self.repo, "a.py", "def f():\n    return 1\n")


# ------------------------------------------------------------------------------- git output door
class TheGitOutputDoor(_Repo):
    def test_every_pin_rides_every_call(self):
        argv = D.pinned_argv("/r", "diff", "HEAD")
        self.assertEqual(["git", "-C", "/r"], argv[:3])
        self.assertEqual(["diff", "HEAD"], argv[-2:])
        pairs = [argv[i + 1] for i in range(3, len(argv) - 2, 2)]
        self.assertEqual([f"{k}={v}" for k, v in D.OUTPUT_PINS], pairs)
        seen = []
        real = D.subprocess.run

        def spy(cmd, *a, **k):
            seen.append(cmd)
            return real(cmd, *a, **k)
        with mock.patch.object(D.subprocess, "run", spy):
            D._git(self.repo, "rev-parse", "HEAD")
        # [-1]: the parse door may first read the user's forwarded keys (`git config`, r1)
        self.assertEqual(D.pinned_argv(self.repo, "rev-parse", "HEAD"), seen[-1])

    def test_every_breaking_key_at_once_leaves_the_nav_regions_and_the_live_diff_alone(self):
        from mokata.ide import nav
        with open(os.path.join(self.repo, "a.py"), "w", encoding="utf-8") as fh:
            fh.write("def f():\n    return 2\n")
        clean = nav._changes_vs_head(self.repo, "a.py")
        self.assertTrue(clean)
        breakers = {"diff.noprefix": "true", "diff.mnemonicPrefix": "true",
                    "diff.srcPrefix": "SRC/", "diff.dstPrefix": "DST/", "color.ui": "always",
                    "diff.relative": "true", "core.quotePath": "false"}
        with H.user_gitconfig(self.home, breakers):
            self.assertEqual(clean, nav._changes_vs_head(self.repo, "a.py"))
            self.assertEqual(["a.py"], [f.path for f in D.live(self.repo).files])


# ------------------------------------------------------------------------------------ paging door
class ThePagingDoor(unittest.TestCase):
    def test_a_page_is_bounded_and_places_itself(self):
        items = list(range(450))
        shown, at = P.window(items, None, 10 ** 6)
        self.assertEqual(P.PAGE_MAX, len(shown))
        self.assertEqual({"offset": 0, "limit": P.PAGE_MAX, "total": 450, "next": P.PAGE_MAX}, at)
        shown, at = P.window(items, 400, 200)
        self.assertEqual(list(range(400, 450)), shown)
        self.assertIsNone(at["next"])
        shown, at = P.window(items, None, 100, tail=True)
        self.assertEqual(list(range(350, 450)), shown)

    def test_walking_next_reaches_every_row_once(self):
        items = list(range(1013))
        got, off = [], 0
        while off is not None:
            page, at = P.window(items, off, 97)
            got += page
            off = at["next"]
        self.assertEqual(items, got)

    def test_a_bad_offset_or_limit_is_a_400_not_a_guess(self):
        q = lambda r, k: r.get(k, "")                                          # noqa: E731
        for bad in ({"offset": "x"}, {"limit": "1.5"}, {"offset": "-"}):
            with self.subTest(bad=bad), self.assertRaises(P.BadRequest):
                P.args(bad, q)
        self.assertEqual((None, P.PAGE_MAX), P.args({}, q))
        self.assertEqual((0, P.PAGE_MAX), P.args({"offset": "-5", "limit": "99999"}, q))


# ---------------------------------------------------------------------------------- ST-11 git show
class ATooLargeBlobNeverReachesGitShow(_Repo):
    def setUp(self):
        super().setUp()
        from mokata.ide import snapshots as S
        self.cap = 64
        self.addCleanup(setattr, S, "MAX_FILE_BYTES", S.MAX_FILE_BYTES)
        S.MAX_FILE_BYTES = self.cap
        H.commit_file(self.repo, "big.txt", "x" * (self.cap * 4) + "\n", "big")
        self.calls = []
        real = D._git

        def spy(root, *args, **k):
            self.calls.append(args)
            return real(root, *args, **k)
        p = mock.patch.object(D, "_git", spy)
        p.start()
        self.addCleanup(p.stop)

    def test_head_text_asks_the_size_and_never_shows_the_blob(self):
        self.assertIsNone(PR._head_text(self.repo, "HEAD", "big.txt"))
        self.assertEqual([("cat-file", "-s", "HEAD:big.txt")], self.calls)

    def test_a_small_file_is_shown_and_existence_is_never_a_read(self):
        self.assertEqual("def f():\n    return 1\n", PR._head_text(self.repo, "HEAD", "a.py"))
        self.calls.clear()
        self.assertTrue(PR._at_head(self.repo, "HEAD", "big.txt"))
        self.assertFalse(PR._at_head(self.repo, "HEAD", "nope.txt"))
        self.assertEqual({"cat-file"}, {c[0] for c in self.calls})

    def test_the_proof_walk_names_a_too_large_file_without_reading_it(self):
        from mokata.ide import proof
        src = open(proof.__file__, encoding="utf-8").read()
        self.assertIn('if f["status"] == "deleted" or f["binary"]:', src)
        self.assertIn('"(too large)"', src)


# ------------------------------------------------------------------------------- ST-12 rename parse
class TheZStatusParse(unittest.TestCase):
    def test_a_rename_names_its_new_path_and_skips_its_source(self):
        z = "R  new.py\0old.py\0?? caf\u00e9.py\0 M a b.py\0"
        self.assertEqual(["new.py", "caf\u00e9.py", "a b.py"], I._porcelain_z_paths(z))

    def test_the_cap_holds(self):
        z = "".join(f"?? f{i}.py\0" for i in range(I.MAX_SIGNAL_PATHS + 50))
        self.assertEqual(I.MAX_SIGNAL_PATHS, len(I._porcelain_z_paths(z)))


# ------------------------------------------------------------------------------- ST-13 permissions
@unittest.skipUnless(POSIX, "mode bits are POSIX")
class AnAtomicRewriteKeepsTheMode(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="h7b-mode-")
        self.addCleanup(shutil.rmtree, self.d, True)

    def _mode(self, p):
        return stat.S_IMODE(os.stat(p).st_mode)

    def test_an_existing_file_keeps_its_mode(self):
        p = os.path.join(self.d, "spec.md")
        for mode in (0o644, 0o640, 0o600, 0o664):
            with self.subTest(mode=oct(mode)):
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write("old")
                os.chmod(p, mode)
                atomicfile.atomic_write_text(p, "new")
                self.assertEqual(mode, self._mode(p))
                with open(p, encoding="utf-8") as fh:
                    self.assertEqual("new", fh.read())

    def test_a_new_file_is_private_unless_shared(self):
        p, q = os.path.join(self.d, "state.json"), os.path.join(self.d, "committed.md")
        atomicfile.atomic_write_text(p, "{}")
        self.assertEqual(0o600, self._mode(p))
        atomicfile.atomic_write_text(q, "x", shared=True)
        self.assertEqual(0o666 & ~atomicfile._umask(), self._mode(q))

    def test_the_private_door_stays_private_over_a_readable_file(self):
        p = os.path.join(self.d, "token")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("old")
        os.chmod(p, 0o644)
        atomicfile.atomic_write_text(p, "t", private=True)
        self.assertEqual(0o600, self._mode(p) & 0o077 | 0o600)
        self.assertEqual(0, self._mode(p) & 0o077)

    def test_the_directory_is_synced_after_the_replace(self):
        synced = []
        real = os.fsync

        def spy(fd):
            synced.append(stat.S_ISDIR(os.fstat(fd).st_mode))
            return real(fd)
        with mock.patch.object(atomicfile.os, "fsync", spy):
            atomicfile.atomic_write_text(os.path.join(self.d, "f"), "x")
        self.assertEqual([False, True], synced)


# ------------------------------------------------------------------------------- ST-15 lock refused
class AnUnsupportedLockIsOneNamedError(unittest.TestCase):
    def test_a_refused_lock_raises_lock_unsupported_once(self):
        tries = []

        class Refusing:
            open = staticmethod(lambda p: 7)
            close = staticmethod(lambda h: None)
            release = staticmethod(lambda h: None)

            @staticmethod
            def try_acquire(h):
                tries.append(h)
                raise OSError(errno.ENOLCK, "No locks available")
        d = tempfile.mkdtemp(prefix="h7b-lock-")
        self.addCleanup(shutil.rmtree, d, True)
        lp = os.path.join(d, "x.lock")
        with self.assertRaises(oslock.LockUnsupported) as cm:
            with oslock._hold(lp, 5.0, 0.01, prim=Refusing, sleep=lambda s: None):
                pass
        self.assertEqual(1, len(tries))
        self.assertIn("does not support the file lock", str(cm.exception))
        self.assertIn(lp, str(cm.exception))

    def test_a_contended_lock_still_waits(self):
        n = []

        class Busy:
            open = staticmethod(lambda p: 7)
            close = staticmethod(lambda h: None)
            release = staticmethod(lambda h: None)

            @staticmethod
            def try_acquire(h):
                n.append(1)
                if len(n) < 3:
                    raise OSError(errno.EAGAIN, "busy")
        d = tempfile.mkdtemp(prefix="h7b-lock-")
        self.addCleanup(shutil.rmtree, d, True)
        with oslock._hold(os.path.join(d, "x.lock"), 5.0, 0.01, prim=Busy, sleep=lambda s: None):
            pass
        self.assertGreaterEqual(len(n), 3)


# ------------------------------------------------------------------------------- ST-16 busy server
class ABusyServerIsNotADeadOne(unittest.TestCase):
    REC = {"pid": 4242, "port": 51234, "token": "t", "demo": False}

    def test_owned_and_silent_is_busy_anything_else_is_not(self):
        for owned, pong, want in ((True, None, True), (True, {"ok": True}, False),
                                  (False, None, False), (None, None, False)):
            with self.subTest(owned=owned, pong=pong), \
                    mock.patch.object(L, "listener_owned", return_value=owned), \
                    mock.patch.object(L, "_call", return_value=pong):
                self.assertEqual(want, L.busy(dict(self.REC)))

    def test_a_busy_server_refuses_a_second_start_by_name(self):
        with mock.patch.object(L, "running", return_value=None), \
                mock.patch.object(L, "read_record", return_value=dict(self.REC)), \
                mock.patch.object(L, "busy", return_value=True), \
                mock.patch.object(L.subprocess, "Popen",
                                  side_effect=AssertionError("a second server started")):
            with self.assertRaises(L.ServerBusy) as cm:
                L._open_or_focus("/r", None, False, False, None)
        self.assertIn("busy, not dead", str(cm.exception))


# ---------------------------------------------------------------------------------- IE-2 fault log
class TheServersFaultsAreKept(unittest.TestCase):
    def test_stderr_goes_to_a_private_log_not_devnull(self):
        d = tempfile.mkdtemp(prefix="h7b-ie2-")
        self.addCleanup(shutil.rmtree, d, True)
        seen = {}
        log = os.path.join(d, "ide", "server.log")
        calls = iter([None, {"pid": 99, "port": 1, "token": "t", "demo": False}])

        def popen(cmd, **kw):
            seen["stderr"] = kw.get("stderr")
            seen["name"] = getattr(kw.get("stderr"), "name", None)
        with mock.patch.object(L, "fault_log_path", return_value=log), \
                mock.patch.object(L, "running", side_effect=lambda r: next(calls)), \
                mock.patch.object(L, "read_record", return_value=None), \
                mock.patch.object(L, "_launched", return_value="launched"), \
                mock.patch.object(L.subprocess, "Popen", popen):
            L._open_or_focus(d, None, False, False, None)
        self.assertIsNot(seen["stderr"], L.subprocess.DEVNULL)
        self.assertTrue(os.path.isfile(log))
        if POSIX:
            self.assertEqual(0o600, stat.S_IMODE(os.stat(log).st_mode))


# ----------------------------------------------------------------- EXPLAIN-HANDOFF-NO-GRANT
class AnExplainHandOffNeedsALiveUnlock(unittest.TestCase):
    def setUp(self):
        import test_p0_ide_api_contract as P0
        self.P0 = P0
        self.tmp = tempfile.mkdtemp(prefix="h7b-x-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo, home = H.initialized_repo(self.tmp)
        H.pin_process(self, home)
        self.c, _app, self.state = P0.client(self.repo)
        self.addCleanup(self.c.close)

    def _ask(self):
        r = self.c.post("/api/explain/request", json={"target": "live"}, headers=self.P0.ORIGIN)
        self.assertEqual(200, r.status_code, r.text)
        job = self.state.jobs.get(r.json()["id"])
        done = __import__("threading").Event()
        self.state.jobs.on_finish(job, done.set)
        done.wait()
        return job.snapshot()

    def test_without_an_unlock_no_terminal_starts_and_the_reason_is_named(self):
        from mokata.ide.features import explain as X
        with mock.patch.object(self.state.terminals, "open",
                               side_effect=AssertionError("claude started without a grant")):
            snap = self._ask()
        self.assertEqual("failed", snap["state"], snap)
        self.assertIn(X.NO_GRANT, snap["error"])

    def test_with_a_live_unlock_the_terminal_starts(self):
        opened = []
        self.c.cookies.set(self.state.unlock_cookie, "unlock-cookie")
        with mock.patch.object(self.state.terminals, "open",
                               lambda *a, **k: opened.append(a) or mock.Mock(id="T1")), \
                mock.patch.object(type(self.state.pairing), "live",
                                  return_value=time.time() + 60):
            snap = self._ask()
        self.assertEqual("done", snap["state"], snap)
        self.assertEqual("claude", opened[0][0])


# ------------------------------------------------------------------------------- ST-2 per-call cap
class OneToolCallsHookCostIsCapped(unittest.TestCase):
    def _wired(self, tool):
        import re
        with open(os.path.join(os.path.dirname(perf.__file__), "hooks", "hooks.json"),
                  encoding="utf-8") as fh:
            hooks = json.load(fh)["hooks"]
        subs = []
        for event in ("PreToolUse", "PostToolUse"):
            for m in hooks.get(event, ()):
                if re.fullmatch(m.get("matcher") or ".*", tool):
                    for h in m["hooks"]:
                        sub = [w for w in h["command"].split() if w in perf.HOOK_KINDS]
                        subs += sub
        return subs

    def test_every_tool_call_is_within_the_cap_on_every_os_and_fixture(self):
        for tool in perf.TOOL_CALL_TOOLS:
            subs = self._wired(tool)
            self.assertGreaterEqual(len(subs), 2, (tool, subs))
            for platform in ("darwin", "linux", "win32"):
                cap = perf.TOOL_CALL_BUDGET_MS * (1 if platform == "darwin"
                                                  else perf.OFF_DARWIN_BUFFER)
                for fixture in ("outside", "repo", "bound"):
                    with self.subTest(tool=tool, os=platform, fixture=fixture):
                        cost = perf.tool_call_cost_ms(subs, fixture, platform)
                        self.assertLessEqual(cost, cap, (subs, cost))

    def test_the_cap_is_the_number_signed_not_whatever_the_constant_says(self):
        # The cap is a decision (ST-2, 250 ms per tool call on darwin): raising the constant to make a
        # slow hook fit is the regression this test exists for, so the number lives here too.
        self.assertEqual(250.0, perf.TOOL_CALL_BUDGET_MS)

    def test_a_write_starts_the_three_hooks_the_cap_is_about(self):
        self.assertEqual(["secret-guard", "gate-guard", "dirty-track"], self._wired("Write"))


# ----------------------------------------------------------------------------- the display door
class TheDisplayDoor(unittest.TestCase):
    CONTROL = "".join(chr(c) for c in list(range(0, 9)) + list(range(11, 32)) + [127] +
                      list(range(0x80, 0xA0)))

    def test_no_control_byte_survives_and_newline_and_tab_do(self):
        out = legibility.printable("a\nb\tc" + self.CONTROL)
        self.assertEqual("a\nb\tc", out[:5])
        self.assertFalse(set(out) & set(self.CONTROL))

    def test_keep_color_keeps_sgr_and_still_neutralizes_other_escapes(self):
        painted = legibility.green("ok", color=True) + "\x1b[2J\x1b]0;t\x07"
        out = legibility.printable(painted, keep_color=True)
        self.assertTrue(out.startswith("\x1b[32mok\x1b[0m"))
        self.assertNotIn("\x1b[2J", out)
        self.assertNotIn("\x07", out)

    def test_every_display_function_neutralizes_what_it_is_given(self):
        bad = "x\x1b[2Jy"
        for out in (legibility.gate_verdict(bad, False, bad, action=bad),
                    legibility.stage_recap("spec", bad),
                    legibility.box([bad], title=bad),
                    legibility.table([bad], [[bad]])):
            self.assertNotIn("\x1b[2J", out)

    def test_baseline_render_neutralizes_the_command(self):
        from mokata.baseline import BaselineResult
        for state in ("green", "red", "not-run"):
            out = BaselineResult(state, "run \x1b[2J", "d\x1b]0;x\x07", 1).render()
            self.assertNotIn("\x1b", out, state)


# ---------------------------------------------------------------------------------- the CLI door
class TheCliDoor(unittest.TestCase):
    def _main(self, exc):
        from mokata import cli
        out, err = io.StringIO(), io.StringIO()
        parser = mock.Mock()
        parser.parse_args.return_value = mock.Mock(func=mock.Mock(side_effect=exc), path=".")
        with mock.patch.object(cli, "build_parser", return_value=parser), \
                mock.patch.object(cli, "_report_update_result"), \
                mock.patch.object(cli, "_subcommand_set", return_value={"status"}), \
                redirect_stdout(out), redirect_stderr(err):
            rc = cli.main(["status"])
        return rc, err.getvalue()

    def test_a_named_mokata_error_is_one_line(self):
        from mokata.errors import MokataError
        rc, err = self._main(MokataError("the store is \x1b[2Jforeign"))
        self.assertEqual(1, rc)
        self.assertEqual(["error: the store is \\x1b[2Jforeign"], err.splitlines())

    def test_the_machines_storage_states_are_named(self):
        for name, words in oslock_free_storage():
            with self.subTest(errno=name):
                rc, err = self._main(OSError(getattr(errno, name), "x", "/p/f"))
                self.assertEqual(1, rc)
                self.assertIn(words, err)
                self.assertIn("/p/f", err)

    def test_any_other_os_error_keeps_its_traceback(self):
        with self.assertRaises(FileNotFoundError):
            self._main(FileNotFoundError(errno.ENOENT, "gone"))


def oslock_free_storage():
    from mokata import cli
    return [(n, w) for n, w in cli.STORAGE_ERRNOS.items() if hasattr(errno, n)]


# --------------------------------------------------------------------------- a foreign memory store
class AForeignStoreIsRefusedAndUntouched(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="h7b-db-")
        self.addCleanup(shutil.rmtree, self.d, True)

    def _db(self, setup):
        p = os.path.join(self.d, "memory.db")
        c = sqlite3.connect(p)
        for sql in setup:
            c.execute(sql)
        c.commit()
        c.close()
        with open(p, "rb") as fh:
            return p, fh.read()

    def test_a_newer_generation_and_a_non_mokata_file_are_refused_byte_identical(self):
        for setup in (["create table items(z text)", "pragma user_version=99"],
                      ["create table memory(id text)",
                       f"pragma user_version={MB.LOCAL_SCHEMA_GENERATION + 1}"],
                      ["create table notes(z text)"]):
            with self.subTest(setup=setup):
                p, before = self._db(setup)
                with self.assertRaises(MB.StoreSchemaRefused):
                    MB.SQLiteBackend(p)
                with open(p, "rb") as fh:
                    self.assertEqual(before, fh.read())
                os.remove(p)

    def test_a_fresh_file_and_a_current_store_open(self):
        p = os.path.join(self.d, "memory.db")
        MB.SQLiteBackend(p)
        MB.SQLiteBackend(p)


if __name__ == "__main__":
    unittest.main()
