"""0.0.30 F1b (J17) — the embedded terminal opens only with the person's approval passphrase
(rows 15-18).

Business rules — what must be true for the person:
  * The one road from a viewer to a terminal is the approval passphrase (B's, `human_acts.verify`):
    nothing on disk, in the record, the pairing page, the API or the browser's stored credentials
    opens or types into a terminal.
  * The passphrase is sent in the request body only and is never echoed — not in a response, the
    event stream, the ledger, the record or a URL.
  * A right answer returns a HANDLE for that page's session and that terminal; another session and a
    closed terminal refuse it. Wrong answers count toward B's lock (shared with the CLI), but the
    door alone can never reach it (D25): after `TERM_TRIES` wrong answers — for the server's whole
    life, every session together, no clock — it asks B nothing until a restart; only a right answer
    through the door restores the budget.
  * A reload keeps the program running; the handle is gone, and the window's live unlock (0.0.31 S4)
    or, once locked, the passphrase re-attaches it.

The passphrase is set in a TEMP config home (`_tr_support`), never the person's real one.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)
import _ide_pair as IP
import _tr_support as TR

from mokata import human_acts as H
from mokata.ide import server as S
from mokata.ide import appstate, pairing
from mokata.ide import terminal as TM

POSIX = os.name != "nt"
PORT = 9977
BASE = f"http://127.0.0.1:{PORT}"
ORIGIN = {"Origin": BASE}
CONTROL = "control-token-for-the-terminal-passphrase-tests-0123"
FAKE = "import sys\nprint('argv', ' '.join(sys.argv[1:]) or '-', flush=True)\n" \
       "for line in sys.stdin:\n    print('echo:' + line.strip(), flush=True)\n"


def _repo(d):
    from mokata.init import init_repo
    init_repo(root=d, profile="minimal", assume_yes=True, out=lambda *a, **k: None)


def _programs(d):
    script = os.path.join(d, "fake_prog.py")
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(FAKE)
    return {"shell": lambda _r: [sys.executable, script],
            "claude": lambda r: [sys.executable, script] + (["--resume", r] if r else [])}


@unittest.skipUnless(POSIX, "the stdlib pty backend (Windows ConPTY: test_o5 + the mirror leg)")
class _Window(unittest.TestCase):
    """A real repo, the real app in-process with the terminal on, a paired page, and the person's
    passphrase set in a temp home."""

    set_passphrase = True

    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.d = os.path.realpath(self._t.name)
        _repo(self.d)
        cm = TR.temp_home()
        self.home = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        if self.set_passphrase:
            TR.set_pass(self.home)
        from starlette.testclient import TestClient
        self.state = appstate.AppState(self.d, CONTROL, PORT, None, False, terminal=True)
        self.state.terminals = TM.TerminalHost(self.d, programs=_programs(self.d),
                                               enabled=TM.available())
        self.addCleanup(self.state.terminals.close_all)
        self.addCleanup(self.state.close)
        self.app = S.build_app(self.state)
        self.c = TestClient(self.app, base_url=BASE, follow_redirects=False)
        IP.pair(self.c)
        self.answers = []

    def open(self, passphrase=TR.PASS, c=None, **body):
        c = c or self.c
        r = c.post("/api/term/open", json={"program": "shell", "cols": 80, "rows": 24,
                                           "passphrase": passphrase, **body}, headers=ORIGIN)
        self.answers.append(r)
        return r

    def send(self, handle, data, c=None, tid=None):
        body = {"data": data} if tid is None else {"id": tid, "data": data}
        r = (c or self.c).post("/api/term/input", json=body,
                               headers=dict(ORIGIN, **{IP.TERMINAL_HEADER: handle or ""}))
        self.answers.append(r)
        return r

    def read_until(self, handle, marker, timeout=10.0):
        got, after, end = b"", 0, time.time() + timeout
        import base64
        while time.time() < end:
            r = self.c.get("/api/term/out", params={"after": after, "wait": 1},
                           headers={IP.TERMINAL_HEADER: handle})
            self.answers.append(r)
            self.assertEqual(200, r.status_code, r.text)
            j = r.json()
            got += base64.b64decode(j["data"])
            after = j["next"]
            if marker.encode() in got:
                return got.decode("utf-8", "replace")
        self.fail(f"{marker!r} never arrived; got {got!r}")


# ============================================================================== row 15

class NeverEchoed(_Window):
    """Row 15 — the passphrase is in no response, event, ledger row, record or URL."""

    def test_the_passphrase_appears_nowhere_after_an_open(self):
        r = self.open()
        self.assertEqual(200, r.status_code, r.text)
        self.assertEqual("no-store", r.headers["cache-control"])
        h = r.json()["handle"]
        self.read_until(h, "argv")
        self.open(passphrase="a wrong guess of mine")
        self.c.get("/api/term/caps")
        needle = TR.PASS.encode()
        for resp in self.answers:
            self.assertNotIn(needle, resp.content, resp.request.url)
            self.assertNotIn(TR.PASS, str(resp.request.url))
            self.assertNotIn(TR.PASS, json.dumps(dict(resp.headers)))
        events, _ = self.state.bus.after(0)
        self.assertNotIn(TR.PASS, json.dumps(events))
        hits = []
        for top in (self.d, self.home):
            for dirpath, _dirs, files in os.walk(_support.fixture_root(top)):
                for f in files:
                    p = os.path.join(dirpath, f)
                    try:
                        with open(p, "rb") as fh:
                            if needle in fh.read():
                                hits.append(p)
                    except OSError:
                        pass
        self.assertEqual([], hits, "the passphrase was written in the clear")

    def test_the_passphrase_is_read_from_the_body_only(self):
        r = self.c.post("/api/term/open?passphrase=" + TR.PASS.replace(" ", "+"),
                        json={"program": "shell"}, headers=ORIGIN)
        self.assertEqual(403, r.status_code)
        self.assertEqual("PassphraseNeeded", r.json()["error"])
        r = self.c.post("/api/term/open", json={"program": "shell"},
                        headers=dict(ORIGIN, **{"X-Mokata-Passphrase": TR.PASS}))
        self.assertEqual(403, r.status_code)
        self.assertEqual([], self.state.terminals.list())


# ============================================================================== row 16

_INTRUDER = r'''
import json, os, sys, urllib.request, urllib.error
port, control, nonce, cookie, secret, tid, out = sys.argv[1:8]
base = "http://127.0.0.1:%s" % port

def call(path, body=None, headers=None, method=None):
    h = {"Content-Type": "application/json", "Origin": base}
    h.update(headers or {})
    req = urllib.request.Request(base + path, method=method or ("POST" if body is not None else "GET"),
                                 data=json.dumps(body).encode() if body is not None else None, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code

stolen = {"Cookie": cookie, "X-Mokata-Session": secret}
got = {}
got["open-control"] = call("/api/term/open", {"program": "shell"}, {"X-Mokata-Token": control})
got["open-stolen"] = call("/api/term/open", {"program": "shell"}, stolen)
got["attach-stolen"] = call("/api/term/open", {"attach": tid}, stolen)
got["open-guess"] = call("/api/term/open", {"program": "shell", "passphrase": control}, stolen)
got["input-stolen"] = call("/api/term/input", {"id": tid, "data": "x\r"}, stolen)
got["input-control"] = call("/api/term/input", {"id": tid, "data": "x\r"}, {"X-Mokata-Token": control})
got["input-nonce-as-handle"] = call("/api/term/input", {"id": tid, "data": "x\r"},
                                     dict(stolen, **{"X-Mokata-Terminal": nonce}))
got["input-secret-as-handle"] = call("/api/term/input", {"id": tid, "data": "x\r"},
                                      dict(stolen, **{"X-Mokata-Terminal": secret}))
got["resize-stolen"] = call("/api/term/resize", {"id": tid, "cols": 90}, stolen)
got["close-stolen"] = call("/api/term/close", {"id": tid}, stolen)
got["out-stolen"] = call("/api/term/out?id=%s" % tid, None, stolen)
with open(out + ".tmp", "w") as fh:
    json.dump(got, fh)
os.replace(out + ".tmp", out)
'''


class _LiveWindow(unittest.TestCase):
    """The real app on a real socket, so another process can try its doors."""

    def setUp(self):
        import uvicorn
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.d = os.path.realpath(self._t.name)
        _repo(self.d)
        cm = TR.temp_home()
        self.home = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        TR.set_pass(self.home)
        self.port = IP_free_port()
        self.state = appstate.AppState(self.d, CONTROL, self.port, None, False, terminal=True)
        self.state.terminals = TM.TerminalHost(self.d, programs=_programs(self.d),
                                               enabled=TM.available())
        self.addCleanup(self.state.terminals.close_all)
        cfg = uvicorn.Config(S.build_app(self.state), host="127.0.0.1", port=self.port,
                             log_level="warning", lifespan="off")
        self.server = uvicorn.Server(cfg)
        t = threading.Thread(target=lambda: asyncio.run(self.server.serve()), daemon=True)
        t.start()
        self.addCleanup(t.join, 5)
        self.addCleanup(setattr, self.server, "should_exit", True)
        self.addCleanup(self.state.close)
        end = time.monotonic() + 30
        while not self.server.started and time.monotonic() < end:
            time.sleep(0.02)


def IP_free_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@unittest.skipUnless(POSIX and hasattr(os, "fork"), "a double-fork reparent needs POSIX")
class FilesAndApiNeverOpen(_LiveWindow):
    """Row 16 — a same-user process holding the record's control token, a live pairing nonce and
    the browser's own stored cookie + API secret, reparented away from this process with
    `CLAUDECODE` removed, can neither open nor type into a terminal: every `/api/term/*` refuses."""

    def test_an_intruder_with_every_stored_credential_gets_no_terminal(self):
        import urllib.request
        sess = IP.session_headers(self.port, CONTROL)
        base = f"http://127.0.0.1:{self.port}"
        req = urllib.request.Request(base + "/api/term/open", method="POST", data=json.dumps(
            {"program": "shell", "passphrase": TR.PASS}).encode(),
            headers=dict(sess, **{"Content-Type": "application/json", "Origin": base}))
        with urllib.request.urlopen(req, timeout=60) as r:        # the person opens one
            mine = json.loads(r.read().decode())
            # 0.0.31 S4 (T10): the person's window is now UNLOCKED; the intruder holds every
            # stored credential but the unlock cookie (HttpOnly, never in the page's storage)
            unlock = [c for c in r.headers.get_all("Set-Cookie") or ()
                      if c.startswith("mokata_ide_unlock_")]
        self.assertEqual(1, len(unlock), "the person's open did not unlock the window")
        self.assertIs(True, mine["unlocked"])
        tid = mine["id"]
        term = self.state.terminals.get(tid)
        nonce = IP.nonce_live(self.port, CONTROL)
        work = tempfile.mkdtemp(prefix="mk-f-intruder-")
        self.addCleanup(__import__("shutil").rmtree, work, True)
        script = os.path.join(work, "intruder.py")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(_INTRUDER)
        out = os.path.join(work, "got.json")
        env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
        args = [sys.executable, script, str(self.port), CONTROL, nonce, sess["Cookie"],
                sess[IP.SESSION_HEADER], tid, out]
        # double fork: the intruder's parent exits at once, so it is reparented (init/launchd)
        launcher = ("import os, subprocess, sys\n"
                    "if os.fork() == 0:\n"
                    "    os.setsid()\n"
                    "    subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL,\n"
                    "                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
                    "    os._exit(0)\n")
        subprocess.run([sys.executable, "-c", launcher, *args], env=env, timeout=120,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        end = time.monotonic() + 120
        while not os.path.exists(out) and time.monotonic() < end:
            time.sleep(0.05)
        with open(out, encoding="utf-8") as fh:
            got = json.load(fh)
        self.assertEqual(11, len(got), got)
        for what, status in got.items():
            self.assertIn(status, (401, 403, 429), f"{what} answered {status}")
        self.assertEqual([tid], [t["id"] for t in self.state.terminals.list()])
        # an event, not a clock: the person's own line, echoed after anything sent before it
        term.write(b"mine\r")
        end, data = time.monotonic() + 30, b""
        while b"echo:mine" not in data and time.monotonic() < end:
            data = term.read(0, 1)["data"]
        self.assertIn(b"echo:mine", data)
        self.assertNotIn(b"echo:x", data, "the intruder's bytes reached the terminal")


# ============================================================================== row 17

class Open(_Window):
    """Row 17 — the right passphrase returns a handle for this session and this terminal only."""

    def test_the_handle_is_this_sessions_and_dies_with_its_terminal(self):
        r = self.open()
        self.assertEqual(200, r.status_code, r.text)
        h, tid = r.json()["handle"], r.json()["id"]
        self.assertEqual(200, self.send(h, "hi\r").status_code)
        self.read_until(h, "echo:hi")
        from starlette.testclient import TestClient
        other = TestClient(self.app, base_url=BASE, follow_redirects=False)
        IP.pair(other)
        self.assertEqual(403, self.send(h, "x\r", c=other).status_code, "another session used it")
        self.assertEqual(404, self.send(h, "x\r", tid="someone-else").status_code)
        self.assertEqual({"closed": True}, self.c.post(
            "/api/term/close", json={"id": tid},
            headers=dict(ORIGIN, **{IP.TERMINAL_HEADER: h})).json())
        self.assertEqual(403, self.send(h, "x\r").status_code, "a closed terminal's handle works")

    def test_the_cookie_alone_opens_nothing_even_with_the_right_passphrase(self):
        """The door is cookie AND API secret: a cookie-only page with the RIGHT passphrase gets
        401 and no terminal (a POST, never the output stream: a wrongly opened door must red)."""
        self.c.headers.pop(IP.SESSION_HEADER)
        r = self.open()
        self.assertEqual(401, r.status_code, r.text[:200])
        self.assertEqual([], self.state.terminals.list())

    def test_a_wrong_answer_is_refused_and_counts_toward_b_lock_shared_with_the_cli(self):
        r = self.open(passphrase="not it at all")
        self.assertEqual(403, r.status_code)
        self.assertEqual("PassphraseRefused", r.json()["error"])
        self.assertNotIn("handle", r.json())
        for i in range(H.MAX_WRONG - 2):                  # the CLI's wrong answers, same lock
            H.passphrase_check(f"cli guess {i}", route="cli")
        r = self.open(passphrase="the fifth wrong one")
        self.assertEqual(403, r.status_code)
        r = self.open()                                   # even the right one, now
        self.assertIn(r.status_code, (403, 429))
        self.assertTrue(r.json()["passphrase"]["locked_until"], r.json())
        self.assertIn("locked", r.json()["note"].lower())
        self.assertEqual([], self.state.terminals.list())

    def test_the_door_stops_asking_after_its_budget_without_asking_b(self):
        from unittest import mock
        for _ in range(appstate.TERM_TRIES):
            self.assertEqual(403, self.open(passphrase="wrong wrong wrong").status_code)
        boom = AssertionError("B was asked past the budget")
        with mock.patch.object(H, "verify", side_effect=boom), \
                mock.patch.object(H, "passphrase_check", side_effect=boom):
            r = self.open()                                   # even the right one
            self.assertEqual(429, r.status_code, r.text)
            self.assertEqual(429, self.open(passphrase="").status_code, "the state read asked B")
        self.assertIn("restart", r.json()["note"])
        self.assertIn("approvals are not affected", r.json()["note"])
        self.assertNotIn("minutes", r.json()["note"])


# ============================================================================== D25 (round 2, V1)

class NeverLocksBOnItsOwn(_Window):
    """D25 — the terminal door's wrong answers never reach B's lock on their own: at any clock,
    across any number of pairings and sessions the control token mints, and under concurrency. Past
    its budget it calls B for nothing; only a RIGHT answer through the door restores the budget."""

    def b_fails(self):
        rec = H._read()
        return int(rec.get("fails") or 0), float(rec.get("locked_until") or 0)

    def test_the_budget_is_below_b_lock(self):
        self.assertLess(appstate.TERM_TRIES, H.MAX_WRONG)

    def test_the_budget_itself_refuses_past_its_tries_under_contention(self):
        """The reservation is the control the door's concurrency rests on, so it is bound
        directly: 64 threads released together take exactly `tries`; then give-back and restore."""
        b = pairing.PassphraseBudget(appstate.TERM_TRIES)
        gate = threading.Barrier(64)
        got = []

        def take():
            gate.wait()
            got.append(b.take())
        ts = [threading.Thread(target=take) for _ in range(64)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(appstate.TERM_TRIES, got.count(True))
        self.assertTrue(b.spent())
        self.assertFalse(b.take())
        b.give_back()
        self.assertTrue(b.take())
        self.assertFalse(b.take())
        b.restore()
        self.assertFalse(b.spent())
        self.assertEqual(0, b.used)

    def test_no_clock_and_no_new_session_restores_the_budget(self):
        """probe6 as a test: 3 wrong, then a day passes and a new pairing is minted, then more."""
        for i in range(appstate.TERM_TRIES):
            self.assertEqual(403, self.open(passphrase=f"nope {i}").status_code)
        later = time.time() + 86400
        self.state.pairing.clock = lambda: later               # every clock the server reads
        with mock.patch("time.time", return_value=later), \
                mock.patch("time.monotonic", return_value=later):
            from starlette.testclient import TestClient
            for n in range(4):                                 # sessions the control token mints
                other = TestClient(self.app, base_url=BASE, follow_redirects=False)
                IP.pair(other)
                for _ in range(2):
                    self.assertEqual(429, self.open(passphrase=f"more {n}", c=other).status_code)
        fails, until = self.b_fails()
        self.assertEqual(appstate.TERM_TRIES, fails)
        self.assertEqual(0, until)
        self.assertIs(True, H.verify(TR.PASS, route="cli-approve").ok, "B was locked")

    def test_concurrent_guesses_never_pass_more_than_the_budget_to_b(self):
        from starlette.testclient import TestClient
        clients = []
        for _ in range(12):
            c = TestClient(self.app, base_url=BASE, follow_redirects=False)
            IP.pair(c)
            clients.append(c)
        gate = threading.Barrier(len(clients))
        codes = []

        def guess(c):
            gate.wait()
            codes.append(self.open(passphrase="a concurrent wrong guess", c=c).status_code)
        ts = [threading.Thread(target=guess, args=(c,)) for c in clients]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(appstate.TERM_TRIES, codes.count(403), codes)
        self.assertEqual(len(clients) - appstate.TERM_TRIES, codes.count(429), codes)
        self.assertEqual((appstate.TERM_TRIES, 0.0), self.b_fails())

    def test_a_right_answer_through_the_door_restores_the_budget(self):
        for _ in range(appstate.TERM_TRIES - 1):
            self.assertEqual(403, self.open(passphrase="typo").status_code)
        self.assertEqual(200, self.open().status_code)
        self.assertEqual(0, self.b_fails()[0])
        for _ in range(appstate.TERM_TRIES):
            self.assertEqual(403, self.open(passphrase="typo again").status_code)
        self.assertEqual(429, self.open().status_code)

    def test_an_already_locked_b_spends_nothing_and_is_not_asked_the_text(self):
        for i in range(H.MAX_WRONG):                          # the person's CLI locks B
            H.passphrase_check(f"cli {i}", route="cli")
        self.assertTrue(self.b_fails()[1])
        calls = []
        real = H.verify

        def spy(*a, **k):
            calls.append(a)
            return real(*a, **k)
        with mock.patch.object(H, "verify", spy):
            for _ in range(appstate.TERM_TRIES + 2):
                r = self.open(passphrase="while locked")
                self.assertIn(r.status_code, (403, 423), r.text)
                self.assertIn("locked", r.json()["note"].lower())
        self.assertEqual([], calls, "the text was passed to B while it was locked")
        self.assertEqual(0, self.state.passphrase_door.used)

    def test_the_caps_say_set_and_lock_state_never_the_passphrase(self):
        caps = self.c.get("/api/term/caps").json()
        self.assertIs(True, caps["passphrase"]["set"])
        self.assertNotIn(TR.PASS, json.dumps(caps))

    def test_the_page_keeps_the_handle_in_memory_and_uses_b_field(self):
        js = open(os.path.join(os.path.dirname(S.__file__), "static", "terminal.js"),
                  encoding="utf-8").read()
        self.assertIn("MK.passphraseField(", js)
        self.assertIn('label: "Approval passphrase"', js)
        self.assertIn('"X-Mokata-Terminal": (t && t.handle)', js)    # each tab's own (0.0.31 S4)
        for bad in ("MK.handle", "MK.termHandle", "window.handle", "localStorage.setItem(ATTACH_KEY",
                    'fetch("/api/term/close"'):
            self.assertNotIn(bad, js, bad)
        self.assertNotIn("handle", "".join(l for l in js.splitlines() if "Storage" in l))


class NotSet(_Window):
    """Row 17 — no passphrase set: B's set-it-first line, and nothing opens."""
    set_passphrase = False

    def test_no_passphrase_says_set_it_first(self):
        caps = self.c.get("/api/term/caps").json()
        self.assertIs(False, caps["passphrase"]["set"])
        self.assertIn("--set-passphrase", caps["passphrase"]["reason"])
        r = self.open(passphrase="anything at all here")
        self.assertEqual(403, r.status_code)
        self.assertIn("--set-passphrase", r.json()["note"])
        self.assertEqual([], self.state.terminals.list())


# ============================================================================== row 18

class ReloadReattaches(_Window):
    """Row 18 (0.0.31 S4, J3) — a reload keeps the program; while the window's unlock is live it
    re-attaches the SAME pty with no passphrase, newly bound; once it is locked, the passphrase
    re-attaches it."""

    def test_reload_reattaches_the_same_pty_while_the_unlock_is_live(self):
        r = self.open()
        h1, tid = r.json()["handle"], r.json()["id"]
        pid = self.state.terminals.get(tid).proc.pid
        self.read_until(h1, "argv")
        # the reload: the page's memory is gone — no handle, the input is refused
        self.assertEqual(403, self.send(None, "x\r", tid=tid).status_code)
        r = self.open(passphrase=None, attach=tid)
        self.assertEqual(200, r.status_code, r.text)
        self.assertEqual(tid, r.json()["id"])
        self.assertEqual(pid, self.state.terminals.get(tid).proc.pid, "a new program was started")

    def test_reload_reattaches_the_same_pty_with_the_passphrase_once_locked(self):
        r = self.open()
        h1, tid = r.json()["handle"], r.json()["id"]
        pid = self.state.terminals.get(tid).proc.pid
        self.read_until(h1, "argv")
        self.c.post("/api/term/open", json={"lock": True}, headers=ORIGIN)
        self.assertEqual(403, self.send(None, "x\r", tid=tid).status_code)
        self.assertEqual(403, self.open(passphrase=None, attach=tid).status_code)
        r = self.open(attach=tid)
        self.assertEqual(200, r.status_code, r.text)
        self.assertEqual(tid, r.json()["id"])
        h2 = r.json()["handle"]
        self.assertNotEqual(h1, h2)
        self.assertEqual(pid, self.state.terminals.get(tid).proc.pid, "a new program was started")
        self.assertEqual(200, self.send(h2, "again\r").status_code)
        self.read_until(h2, "echo:again")

    def test_another_session_cannot_attach_a_terminal_it_did_not_open(self):
        r = self.open()
        tid = r.json()["id"]
        from starlette.testclient import TestClient
        other = TestClient(self.app, base_url=BASE, follow_redirects=False)
        IP.pair(other)
        r = self.open(c=other, attach=tid)
        self.assertEqual(404, r.status_code)
        self.assertNotIn("handle", r.json())


# ============================================================================== D25 (round 2b)

class DecideSharesTheBudget(_Window):
    """D25 — the review window's approve card (`/api/approvals/decide`) is the same door for B as
    the terminal: one non-decaying budget, so a paired viewer's wrong answers across BOTH never
    lock B, and past the budget decide calls B for nothing and names the terminal command."""

    def setUp(self):
        super().setUp()
        from mokata import approval
        self.pid = approval.propose(self.d, tool="remember", args={"n": 1}, run_id="R-1",
                                    target="memory:d25", summary="d25", preview="d25").proposal_id

    def decide(self, passphrase, c=None, decision="reject"):
        return (c or self.c).post("/api/approvals/decide", headers=ORIGIN, json={
            "id": self.pid, "decision": decision, "passphrase": passphrase})

    def b_fails(self):
        rec = H._read()
        return int(rec.get("fails") or 0), float(rec.get("locked_until") or 0)

    def test_wrong_answers_across_decide_and_the_terminal_never_lock_b(self):
        from starlette.testclient import TestClient
        codes = []
        for n in range(4):                                     # fresh pairings, both doors
            c = TestClient(self.app, base_url=BASE, follow_redirects=False)
            IP.pair(c)
            codes.append(self.decide(f"decide guess {n}", c=c).status_code)
            codes.append(self.open(passphrase=f"terminal guess {n}", c=c).status_code)
        self.assertEqual(appstate.TERM_TRIES, sum(1 for x in codes if x == 403), codes)
        self.assertTrue(all(x in (403, 429) for x in codes), codes)
        fails, until = self.b_fails()
        self.assertEqual(appstate.TERM_TRIES, fails)
        self.assertEqual(0, until, "a paired viewer locked B")
        self.assertIs(True, H.verify(TR.PASS, route="cli-approve").ok)

    def test_past_the_budget_decide_asks_b_nothing_and_names_the_command(self):
        for _ in range(appstate.TERM_TRIES):
            self.assertEqual(403, self.decide("wrong").status_code)
        boom = AssertionError("B was asked past the budget")
        with mock.patch.object(H, "passphrase_check", side_effect=boom), \
                mock.patch.object(H, "verify", side_effect=boom):
            r = self.decide(TR.PASS, decision="approve")       # even the right one
        self.assertEqual(429, r.status_code, r.text)
        self.assertIn("mokata approve", r.json()["command"])
        self.assertIn(self.pid, r.json()["command"])
        self.assertEqual(429, self.open().status_code, "the terminal kept its own budget")

    def test_a_right_answer_at_decide_restores_the_shared_budget(self):
        for _ in range(appstate.TERM_TRIES - 1):
            self.assertEqual(403, self.open(passphrase="typo").status_code)
        r = self.decide(TR.PASS)
        self.assertEqual(200, r.status_code, r.text)
        self.assertEqual(0, self.state.passphrase_door.used)

    def test_an_already_locked_b_spends_nothing_at_decide(self):
        for i in range(H.MAX_WRONG):
            H.passphrase_check(f"cli {i}", route="cli")
        for _ in range(appstate.TERM_TRIES + 2):
            self.assertEqual(423, self.decide("while locked").status_code)
        self.assertEqual(0, self.state.passphrase_door.used)


if __name__ == "__main__":
    unittest.main()
