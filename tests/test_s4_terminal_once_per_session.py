"""0.0.31 S4 (c) — the embedded terminal is unlocked once per window session and re-locks after
10 minutes without typing, decided on the server (J3 + J13; design `S4-ide-pages-terminal.md` §3c).

Business rules — what must be true for the person:
  * The approval passphrase, typed once, unlocks THIS window's terminal: a second open, a reload's
    re-attach and a second tab of the same browser need no passphrase while the unlock is live.
  * The unlock is a server-side grant for this paired session only, carried by an HttpOnly,
    SameSite=Strict cookie scoped to `/api/term` with no expiry date. Another pairing (a link viewer,
    a pairing an agent minted with the control token) has no grant and is asked; nothing spawns.
  * It re-locks after `UNLOCK_IDLE_S` without an accepted keystroke into a terminal of this window,
    on the server's clock (`Pairing.clock`): output polls, resizes, caps, page loads and grant-only
    opens never extend it. It re-locks too on Lock, a passphrase change, B's lock, the door's
    wrong-answer budget being spent (by anyone, through the terminal or the approvals card), the
    session's end and the server's exit.
  * A re-lock kills nothing: the program keeps running and its output keeps reaching its handle;
    typing, resizing and closing answer `TerminalLocked` until the passphrase is typed again, after
    which the same handle works.
  * Nothing about the unlock reaches the terminal's program (env, argv, pty).

The passphrase is set in a TEMP config home (`_tr_support`), never the person's real one; time moves
only through the injected `Pairing.clock`.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
import unittest
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)
import _ide_pair as IP
import _tr_support as TR
import test_f_terminal_passphrase as F

from mokata import claims as C
from mokata import human_acts as H
from mokata.ide import server as S
from mokata.ide import appstate, pairing
from mokata.ide import terminal as TM

ORIGIN = F.ORIGIN
BASE = F.BASE


def _unlock_cookie(resp):
    """The `Set-Cookie` header that carries the unlock (None when the answer set none)."""
    for raw in resp.headers.get_list("set-cookie"):
        if raw.startswith("mokata_ide_unlock_"):
            return raw
    return None


class _Clocked(F._Window):
    """The real app in-process, a paired page, the passphrase set, and the server's clock in hand."""

    def setUp(self):
        super().setUp()
        self.now = [1_900_000_000.0]
        self.state.pairing.clock = lambda: self.now[0]

    def later(self, s):
        self.now[0] += s

    def other(self):
        from starlette.testclient import TestClient
        c = TestClient(self.app, base_url=BASE, follow_redirects=False)
        IP.pair(c)
        return c

    def resize(self, handle, c=None):
        return (c or self.c).post("/api/term/resize", json={"cols": 90, "rows": 20},
                                  headers=dict(ORIGIN, **{IP.TERMINAL_HEADER: handle}))

    def out(self, handle, c=None):
        return (c or self.c).get("/api/term/out", params={"after": 0, "wait": 0},
                                 headers={IP.TERMINAL_HEADER: handle})

    def close_term(self, handle, c=None):
        return (c or self.c).post("/api/term/close", json={},
                                  headers=dict(ORIGIN, **{IP.TERMINAL_HEADER: handle}))

    def unlocked(self):
        r = self.open()
        self.assertEqual(200, r.status_code, r.text)
        return r.json()["handle"], r.json()["id"]

    def alive(self, tid):
        return self.state.terminals.get(tid).alive


# ============================================================================== T1, T2, T2b

class OncePerWindowSession(_Clocked):

    def test_T1_the_passphrase_sets_an_httponly_strict_cookie_scoped_to_the_terminal(self):
        r = self.open()
        self.assertEqual(200, r.status_code, r.text)
        raw = _unlock_cookie(r)
        self.assertIsNotNone(raw, "the right passphrase set no unlock cookie")
        low = raw.lower()
        self.assertTrue(raw.startswith(f"mokata_ide_unlock_{F.PORT}="), raw)
        self.assertIn("httponly", low)
        self.assertIn("samesite=strict", low)
        self.assertIn("path=/api/term", low)
        self.assertNotIn("max-age", low)
        self.assertNotIn("expires", low)
        token = raw.split("=", 1)[1].split(";", 1)[0]
        self.assertNotIn(token, r.text, "the unlock token is in the body")
        self.assertIs(True, r.json()["unlocked"])
        self.assertEqual(self.now[0] + pairing.UNLOCK_IDLE_S, r.json()["relocks_at"])

    def test_T1_a_second_open_needs_no_passphrase(self):
        self.unlocked()
        r = self.open(passphrase=None)
        self.assertEqual(200, r.status_code, r.text)
        self.assertEqual(2, len(self.state.terminals.list()))

    def test_T2_a_reload_reattaches_the_same_pty_without_the_passphrase(self):
        h1, tid = self.unlocked()
        pid = self.state.terminals.get(tid).proc.pid
        self.read_until(h1, "argv")
        r = self.open(passphrase=None, attach=tid)        # the reloaded page: no handle in memory
        self.assertEqual(200, r.status_code, r.text)
        self.assertEqual(tid, r.json()["id"])
        h2 = r.json()["handle"]
        self.assertNotEqual(h1, h2)
        self.assertEqual(pid, self.state.terminals.get(tid).proc.pid, "a new program was started")
        self.assertIn("argv", self.read_until(h2, "argv"), "the ring was not replayed")

    def test_T2b_a_second_tab_of_the_same_browser_shares_the_grant_and_its_clock(self):
        h, tid = self.unlocked()
        from starlette.testclient import TestClient
        tab2 = TestClient(self.app, base_url=BASE, follow_redirects=False)
        tab2.cookies = self.c.cookies                    # one cookie jar: the same browser
        tab2.headers[IP.SESSION_HEADER] = self.c.headers[IP.SESSION_HEADER]   # one localStorage
        r = self.open(passphrase=None, c=tab2)
        self.assertEqual(200, r.status_code, r.text)
        h2 = r.json()["handle"]
        self.later(pairing.UNLOCK_IDLE_S - 1)
        self.assertEqual(200, self.send(h2, "from tab two\r", c=tab2).status_code)
        self.later(pairing.UNLOCK_IDLE_S - 1)                  # past the first tab's own last key
        self.assertEqual(200, self.send(h, "from tab one\r").status_code,
                         "input in the second tab did not move the shared clock")


# ============================================================================== T3, T4

class OnlyThisSession(_Clocked):

    def test_T3_a_pairing_link_viewer_is_asked_and_nothing_spawns(self):
        self.unlocked()
        viewer = self.other()                            # a link the person shared, or an agent's
        r = self.open(passphrase=None, c=viewer)
        self.assertEqual(403, r.status_code, r.text)
        self.assertEqual("PassphraseNeeded", r.json()["error"])
        self.assertEqual(1, len(self.state.terminals.list()))

    def test_T3_an_agent_minted_pairing_with_the_persons_cookie_value_is_asked(self):
        self.unlocked()
        agent = self.other()
        agent.cookies.set(f"mokata_ide_unlock_{F.PORT}",
                          self.c.cookies.get(f"mokata_ide_unlock_{F.PORT}"), path="/api/term")
        r = self.open(passphrase=None, c=agent)
        self.assertEqual(403, r.status_code, r.text)
        self.assertEqual(1, len(self.state.terminals.list()))

    def test_T4_the_control_token_alone_opens_nothing(self):
        self.unlocked()
        from starlette.testclient import TestClient
        bare = TestClient(self.app, base_url=BASE, follow_redirects=False)
        r = bare.post("/api/term/open", json={"program": "shell"},
                      headers=dict(ORIGIN, **{"X-Mokata-Token": F.CONTROL}))
        self.assertEqual(401, r.status_code)

    def test_T4_the_sid_alone_opens_nothing(self):
        self.unlocked()
        from starlette.testclient import TestClient
        c = TestClient(self.app, base_url=BASE, follow_redirects=False)
        c.cookies = self.c.cookies                        # sid + unlock cookie, no API secret
        r = c.post("/api/term/open", json={"program": "shell"}, headers=ORIGIN)
        self.assertEqual(401, r.status_code)

    def test_T4_sid_and_secret_without_the_unlock_cookie_is_asked(self):
        self.unlocked()
        name = f"mokata_ide_unlock_{F.PORT}"
        for ck in list(self.c.cookies.jar):
            if ck.name == name:
                self.c.cookies.jar.clear(ck.domain, ck.path, ck.name)
        r = self.open(passphrase=None)
        self.assertEqual(403, r.status_code, r.text)
        self.assertEqual("PassphraseNeeded", r.json()["error"])

    def test_T4_a_forged_unlock_cookie_is_asked(self):
        self.unlocked()
        name = f"mokata_ide_unlock_{F.PORT}"
        for ck in list(self.c.cookies.jar):
            if ck.name == name:
                self.c.cookies.jar.clear(ck.domain, ck.path, ck.name)
        self.c.cookies.set(name, "not-the-token", path="/api/term")
        self.assertEqual(403, self.open(passphrase=None).status_code)


# ============================================================================== T5 …

class IdleRelock(_Clocked):

    def test_T5_live_at_599_seconds_after_the_last_key_locked_at_600(self):
        h, tid = self.unlocked()
        self.later(5)
        self.assertEqual(200, self.send(h, "k\r").status_code)
        self.later(pairing.UNLOCK_IDLE_S - 1)
        self.assertEqual(200, self.open(passphrase=None).status_code, "locked before the limit")
        self.later(1)
        r = self.open(passphrase=None)
        self.assertEqual(403, r.status_code, r.text)
        self.assertEqual("PassphraseNeeded", r.json()["error"])
        r = self.send(h, "x\r")
        self.assertEqual(403, r.status_code)
        self.assertEqual("TerminalLocked", r.json()["error"])
        o = self.out(h)
        self.assertEqual(200, o.status_code, "a locked terminal's output stopped")
        self.assertIs(False, o.json()["unlocked"])
        self.assertTrue(self.alive(tid), "the re-lock killed the program")

    def test_T5a_nothing_but_typing_moves_the_clock(self):
        h, tid = self.unlocked()
        for _ in range(6):                               # 6 x 100 s of everything but a keystroke
            self.later(100)
            self.out(h)
            self.resize(h)
            self.c.get("/api/term/caps")
            self.c.get("/")
            if self.now[0] - 1_900_000_000.0 < pairing.UNLOCK_IDLE_S:
                self.assertEqual(200, self.open(passphrase=None, attach=tid).status_code)
        r = self.open(passphrase=None, attach=tid)
        self.assertEqual(403, r.status_code, "a poll, resize, caps, page load or open moved it")

    def test_T5a_an_empty_input_does_not_move_the_clock(self):
        h, _tid = self.unlocked()
        self.later(pairing.UNLOCK_IDLE_S - 1)
        self.assertEqual(200, self.send(h, "").status_code)
        self.later(1)
        self.assertEqual(403, self.send(h, "x").status_code)

    def test_T5b_a_stolen_set_replayed_after_the_idle_period_is_refused(self):
        h, tid = self.unlocked()
        self.send(h, "k\r")
        from starlette.testclient import TestClient
        thief = TestClient(self.app, base_url=BASE, follow_redirects=False)
        thief.cookies = self.c.cookies                    # sid + unlock cookie
        thief.headers[IP.SESSION_HEADER] = self.c.headers[IP.SESSION_HEADER]
        self.later(pairing.UNLOCK_IDLE_S + 1)
        self.assertEqual(403, self.open(passphrase=None, c=thief).status_code)
        self.assertEqual(403, self.send(h, "x\r", c=thief).status_code)
        self.assertEqual(403, self.open(passphrase=None, c=thief, attach=tid).status_code)

    def test_T5c_after_a_relock_the_same_handle_types_again_once_the_passphrase_is_typed(self):
        h, tid = self.unlocked()
        self.read_until(h, "argv")
        self.later(pairing.UNLOCK_IDLE_S)
        self.assertEqual(403, self.send(h, "blocked\r").status_code)
        self.assertEqual(403, self.resize(h).status_code)
        self.assertEqual(403, self.close_term(h).status_code)
        self.assertEqual(200, self.open(attach=tid).status_code)     # the passphrase again
        self.assertEqual(200, self.send(h, "after\r").status_code, "the old handle stayed dead")
        got = self.read_until(h, "echo:after")
        self.assertNotIn("echo:blocked", got, "input reached a locked terminal")

    def test_T5e_a_lock_while_the_input_body_is_read_writes_nothing(self):
        """The check runs again right before the one pty write (rule attack #3)."""
        h, tid = self.unlocked()
        self.read_until(h, "argv")
        from mokata.ide import bus
        real = bus.read_body
        sid = self.c.cookies.get(self.state.cookie)

        async def slow(request, cap):
            self.state.pairing.lock_grant(sid)           # the Lock button, mid-request
            return await real(request, cap)
        with mock.patch.object(bus, "read_body", slow):
            r = self.send(h, "raced\r")
        self.assertEqual(403, r.status_code, r.text)
        self.assertEqual(200, self.open(attach=tid).status_code)
        self.send(h, "marker\r")
        self.assertNotIn("echo:raced", self.read_until(h, "echo:marker"))

    def test_the_answers_carry_relocks_at_on_the_server_clock(self):
        h, _ = self.unlocked()
        self.later(30)
        r = self.send(h, "k\r")
        self.assertEqual(self.now[0] + pairing.UNLOCK_IDLE_S, r.json()["relocks_at"])
        self.later(10)
        o = self.out(h).json()
        self.assertIs(True, o["unlocked"])
        self.assertEqual(self.now[0] - 10 + pairing.UNLOCK_IDLE_S, o["relocks_at"])
        caps = self.c.get("/api/term/caps").json()
        self.assertIs(True, caps["unlocked"])
        self.assertEqual(o["relocks_at"], caps["relocks_at"])
        self.later(pairing.UNLOCK_IDLE_S)
        caps = self.c.get("/api/term/caps").json()
        self.assertIs(False, caps["unlocked"])
        self.assertIsNone(caps["relocks_at"])


# ============================================================================== T6, T7, T8

class OtherRelocks(_Clocked):

    def test_T6_lock_asks_again_and_kills_nothing(self):
        h, tid = self.unlocked()
        r = self.c.post("/api/term/open", json={"lock": True}, headers=ORIGIN)
        self.assertEqual(200, r.status_code, r.text)
        self.assertIs(True, r.json()["locked"])
        raw = _unlock_cookie(r)
        self.assertIsNotNone(raw, "Lock did not clear the cookie")
        self.assertEqual(403, self.open(passphrase=None).status_code)
        self.assertEqual(403, self.send(h, "x\r").status_code)
        self.assertTrue(self.alive(tid))
        self.assertEqual(200, self.out(h).status_code)

    def test_T6_a_copy_of_the_cookie_kept_from_before_lock_opens_nothing(self):
        """Lock ends the grant ON THE SERVER: clearing the browser's cookie is not the lock (a copy
        of it, kept by anything that read it before, must be refused)."""
        h, _ = self.unlocked()
        name = f"mokata_ide_unlock_{F.PORT}"
        kept = self.c.cookies.get(name)
        self.assertTrue(kept)
        self.c.post("/api/term/open", json={"lock": True}, headers=ORIGIN)
        for ck in list(self.c.cookies.jar):
            if ck.name == name:
                self.c.cookies.jar.clear(ck.domain, ck.path, ck.name)
        self.c.cookies.set(name, kept, path="/api/term")
        self.assertEqual(403, self.open(passphrase=None).status_code)
        self.assertEqual(403, self.send(h, "x\r").status_code)

    def test_T7_a_passphrase_change_relocks(self):
        h, _ = self.unlocked()
        with mock.patch.object(H, "_config_home", lambda: self.home):   # the person changes it
            H.set_passphrase("a brand new passphrase of mine", TR.PASS, now=time.time() + 5)
        self.assertEqual(403, self.open(passphrase=None).status_code)
        self.assertEqual(403, self.send(h, "x\r").status_code)

    def test_T7_a_b_lock_relocks(self):
        h, _ = self.unlocked()
        for i in range(H.MAX_WRONG):
            H.passphrase_check(f"cli guess {i}", route="cli")
        self.assertEqual(403, self.open(passphrase=None).status_code)
        self.assertEqual(403, self.send(h, "x\r").status_code)

    def test_T8_the_budget_spent_by_another_session_kills_every_grant_for_good(self):
        h, _ = self.unlocked()
        viewer = self.other()
        for i in range(appstate.TERM_TRIES):
            self.assertEqual(403, self.open(passphrase=f"guess {i}", c=viewer).status_code)
        self.assertEqual(429, self.open(passphrase=None).status_code)
        self.assertEqual(403, self.send(h, "x\r").status_code)
        self.state.passphrase_door.restore()             # as a later right answer would
        self.assertEqual(403, self.open(passphrase=None).status_code, "a spent budget's grant came back")
        self.assertEqual(403, self.send(h, "x\r").status_code)

    def test_T8_the_budget_spent_at_the_approvals_card_kills_the_grant_too(self):
        h, _ = self.unlocked()
        from mokata import approval
        pid = approval.propose(self.d, tool="remember", args={"n": 1}, run_id="R-1",
                               target="memory:s4", summary="s4", preview="s4").proposal_id
        viewer = self.other()
        for i in range(appstate.TERM_TRIES):
            viewer.post("/api/approvals/decide", headers=ORIGIN,
                        json={"id": pid, "decision": "reject", "passphrase": f"nope {i}"})
        self.state.passphrase_door.restore()
        self.assertEqual(403, self.open(passphrase=None).status_code)
        self.assertEqual(403, self.send(h, "x\r").status_code)

    def test_T8_a_new_server_does_not_know_the_old_cookie(self):
        self.unlocked()
        st2 = appstate.AppState(self.d, F.CONTROL, F.PORT, None, False, terminal=True)
        st2.terminals = TM.TerminalHost(self.d, programs=F._programs(self.d), enabled=TM.available())
        self.addCleanup(st2.terminals.close_all)
        self.addCleanup(st2.close)
        from starlette.testclient import TestClient
        c2 = TestClient(S.build_app(st2), base_url=BASE, follow_redirects=False)
        c2.cookies = self.c.cookies
        c2.headers[IP.SESSION_HEADER] = self.c.headers[IP.SESSION_HEADER]
        r = c2.post("/api/term/open", json={"program": "shell"}, headers=ORIGIN)
        self.assertIn(r.status_code, (401, 403))
        self.assertEqual([], st2.terminals.list())

    def test_a_session_evicted_from_the_pairing_table_loses_its_grant(self):
        self.unlocked()
        sid = self.c.cookies.get(self.state.cookie)
        with mock.patch.object(pairing, "SESSION_MAX", 1):
            self.other()                                  # the oldest pairing is dropped
        self.assertFalse(self.state.pairing.known(sid))
        self.assertNotIn(pairing._digest(sid), self.state.pairing.grants)

    def test_server_exit_clears_every_grant(self):
        self.unlocked()
        self.state.pairing.close()
        self.assertEqual({}, self.state.pairing.grants)


# ============================================================================== the wrapper rule

class TheLockIsDerivedFromTheRouteKind(_Clocked):
    """Every `tier="human"` route of kind `action` but the door needs a live grant; the stream does
    not — derived from the registry, so a new human action route is locked by construction."""

    def test_every_human_action_route_refuses_without_a_grant(self):
        h, tid = self.unlocked()
        self.later(pairing.UNLOCK_IDLE_S)
        specs = [s for s in self.app.state.registry.specs() if s.tier == "human" and not s.door]
        actions = [s for s in specs if s.kind == "action"]
        self.assertGreaterEqual(len(actions), 3, [s.path for s in specs])
        for s in actions:
            r = self.c.post(s.path, json={"id": tid, "data": "x", "cols": 80, "rows": 20},
                            headers=dict(ORIGIN, **{IP.TERMINAL_HEADER: h}))
            self.assertEqual(403, r.status_code, s.path)
            self.assertEqual("TerminalLocked", r.json()["error"], s.path)
        for s in specs:
            if s.kind == "stream":
                r = self.c.get(s.path, params={"after": 0, "wait": 0},
                               headers={IP.TERMINAL_HEADER: h})
                self.assertEqual(200, r.status_code, s.path)
        self.assertTrue(self.alive(tid))


# ============================================================================== T9 (T10: test_f row 16)

class TheProgramsEnvironmentNamesOnlyTheTerminal(unittest.TestCase):
    """T9 on every platform (the pty cells below need the POSIX backend; `child_env` is the one
    environment both backends hand the program, ConPTY's included)."""

    def test_T9_the_terminal_adds_only_its_own_names(self):
        env = TM.child_env()
        added = {k for k, v in env.items() if os.environ.get(k) != v}
        self.assertLessEqual(added, {"TERM", "COLORTERM", "TERM_PROGRAM"})
        self.assertEqual([], [k for k in env if "UNLOCK" in k.upper() or k.upper().startswith("MOKATA_IDE")])


class NothingReachesTheProgram(_Clocked):

    def test_T9_the_child_env_is_the_same_before_and_after_the_unlock(self):
        before = TM.child_env()
        r = self.open()
        token = _unlock_cookie(r).split("=", 1)[1].split(";", 1)[0]
        after = TM.child_env()
        self.assertEqual(before, after)
        # what the terminal adds to your environment names the terminal and nothing else: no
        # variable says (or could leak) that it is unlocked
        added = {k for k, v in after.items() if os.environ.get(k) != v}
        self.assertLessEqual(added, {"TERM", "COLORTERM", "TERM_PROGRAM"})
        blob = json.dumps(after)
        for secret in (token, r.json()["handle"], self.c.headers[IP.SESSION_HEADER]):
            self.assertNotIn(secret, blob)
        got = self.read_until(r.json()["handle"], "argv")
        self.assertNotIn(token, got)
        term = self.state.terminals.get(r.json()["id"])
        self.assertNotIn(token, " ".join(getattr(term, "argv", []) or []))


# ============================================================================== the page sends only what a person does

class ThePageNeverAnswersAQuery(unittest.TestCase):
    """Only a person's key or paste reaches `/api/term/input`: the screen model never answers a
    program's query (DSR, DA), so no program can keep the unlock alive by asking (rule attack #2)."""

    def test_send_is_called_only_from_the_key_and_paste_handlers(self):
        js = open(os.path.join(os.path.dirname(S.__file__), "static", "terminal.js"),
                  encoding="utf-8").read()
        model = js[js.index("function Screen("):js.index("MK.TermScreen = Screen")]
        self.assertNotIn("send(", model)
        self.assertNotIn("/api/term/input", model)
        self.assertEqual(1, js.count('"/api/term/input"'), "a second writer of the pty")
        writer = js[:js.index('"/api/term/input"')].rsplit("function ", 1)[1].split("(", 1)[0]
        self.assertEqual("send", writer)
        # every call of send() sits in a function a person's key or paste reaches
        for m in re.finditer(r"(?<![\w.])(?<!function )send\(", js):
            enclosing = js[:m.start()].rsplit("function ", 1)[1].split("(", 1)[0]
            self.assertIn(enclosing, ("send", "onKey", "pasteText"), js[m.start():m.start() + 40])
        for m in re.finditer(r"(?<![\w.])(?<!function )pasteText\(", js):
            enclosing = js[:m.start()].rsplit("function ", 1)[1].split("(", 1)[0]
            self.assertIn(enclosing, ("pasteText", "onKey", "onPaste"), js[m.start():m.start() + 40])


class TheNumberHasOneHome(unittest.TestCase):

    def test_the_idle_period_is_claims_number(self):
        self.assertEqual(C.TERMINAL_UNLOCK_IDLE_MIN * 60, pairing.UNLOCK_IDLE_S)
        self.assertEqual(10, C.TERMINAL_UNLOCK_IDLE_MIN)


if __name__ == "__main__":
    unittest.main()
