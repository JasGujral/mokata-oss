"""0.0.26 P38 `APPROVE-IN-IDE` — PRD G6 / R29: approve or reject a proposed durable write from the
IDE, through mokata's EXISTING approval channel (`approval.approve` / `approval.reject`), without
handing a shell-capable agent an approve door.

0.0.30 TR-1 (J15) replaced the consent this proves. The one-time code printed to the server's own
terminal is gone from the approval route (a terminal is not a person: an agent can own a pty — B
verifier H3); Approve / Reject in the window take the person's APPROVAL PASSPHRASE in a masked field
(`MK.passphraseField`), checked by `human_acts.passphrase_check` — the same secret, store and
5-wrong lock as the terminal. What still holds:
  * the pairing token is NOT consent — a client holding only the token can never approve or reject;
  * the passphrase is never in a response, on the event stream or on disk;
  * without a passphrase set the card shows the proposal in full and the `mokata approve <id>`
    command, naming the set command;
  * R29: approve in the window → the agent's redeem succeeds once; ledger rows approved (actor
    `ide:<user>`) + redeemed; a rejected proposal licenses nothing; `mokata approve --reject` is the
    CLI twin, behind the same passphrase.
The code book itself (`ide/approve_codes.CodeBook`) stays for workspace trust; its pure tests stay.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""
from __future__ import annotations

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
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)
from _ide_pair import pair as _pair  # 0.0.30 F1: a nonce -> a viewer session
import _tr_support as T  # noqa: E402  (0.0.30: a temp passphrase home)

from test_p0_ide_api_contract import BASE, ORIGIN, PORT, TOKEN, fixture

from mokata import approval
from mokata import human_acts as H
from mokata.ide import server as S
from mokata.ide import appstate
from mokata.ide import approve_codes as AC
from mokata.ide.features import approvals as FA

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
AGENT = {"X-Mokata-Token": TOKEN}          # what an agent's curl can send: the token, no browser


def boot(root, tty=False, demo=False):
    from starlette.testclient import TestClient
    from mokata.ide.server import build_app
    from mokata.ide.appstate import AppState
    state = AppState(root, TOKEN, PORT, None, demo, False, approve_here=False)
    if tty:
        state.approve_tty = (True, "")                  # as a foreground server at a human TTY
    app = build_app(state)
    page = TestClient(app, base_url=BASE, follow_redirects=False)
    _pair(page)
    agent = TestClient(app, base_url=BASE, follow_redirects=False)
    return page, agent, state


class FakeTTY(io.StringIO):
    def isatty(self):
        return True


def propose(root, n=1, tool="remember"):
    return approval.propose(root, tool=tool, args={"n": n}, run_id="R-1", target=f"memory:x{n}",
                            summary=f"remember x{n}", preview=f"line one\nline two {n}")


class _Repo(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.d = os.path.realpath(self._t.name)
        fixture(self.d)

    def tearDown(self):
        self._t.cleanup()

    def ledger(self):
        from mokata.govern.ledger import AuditLedger
        led = AuditLedger.from_mokata_dir(os.path.join(self.d, ".mokata"))
        return [e for e in led.entries() if e.get("kind") == approval.LEDGER_KIND]


# ===================================================================== the code book (pure)

class TheOneTimeCode(unittest.TestCase):

    def setUp(self):
        self.t = [1000.0]
        self.book = AC.CodeBook(clock=lambda: self.t[0])

    def test_a_code_is_single_use_bound_to_its_decision_and_expires(self):
        code, why, _ = self.book.mint("p-1", "approve")
        self.assertRegex(code, r"^[A-Z2-9]{8}$")
        self.assertEqual((False, "that code was printed to approve, not to reject"),
                         self.book.check("p-1", "reject", code))
        self.assertTrue(self.book.check("p-1", "approve", code[:4] + "-" + code[4:].lower())[0])
        self.assertFalse(self.book.check("p-1", "approve", code)[0], "a code is single-use")
        self.t[0] += 10
        code2, _, _ = self.book.mint("p-1", "approve")
        self.t[0] += AC.CODE_TTL + 1
        ok, why = self.book.check("p-1", "approve", code2)
        self.assertEqual((False, "that code has expired — ask for a new one"), (ok, why))

    def test_three_wrong_answers_void_a_code_and_mints_are_rate_limited(self):
        code, _, _ = self.book.mint("p-1", "approve")
        for _ in range(AC.MAX_TRIES):
            self.assertFalse(self.book.check("p-1", "approve", "WRONGWRONG")[0])
        self.assertIn("no code is waiting", self.book.check("p-1", "approve", code)[1],
                      "the right code after three wrong ones is too late")
        got, why, retry = self.book.mint("p-2", "approve")
        self.assertIsNone(got, "a second mint within MIN_GAP is refused")
        self.assertGreater(retry, 0)
        n = 0
        for _ in range(20):
            self.t[0] += AC.MIN_GAP
            n += self.book.mint(f"p-x{_}", "approve")[0] is not None
        self.assertLessEqual(n, AC.MAX_MINTS, "at most MAX_MINTS codes a minute")

    def test_the_terminal_test_is_the_approve_bar_and_fails_closed(self):
        tty, pipe = FakeTTY(), io.StringIO()
        self.assertEqual((True, ""), AC.human_terminal({}, tty, tty))
        self.assertFalse(AC.human_terminal({}, pipe, tty)[0], "stdin not a TTY (an agent's Bash)")
        self.assertFalse(AC.human_terminal({}, tty, pipe)[0], "nowhere to print the code")
        self.assertEqual(AC.IN_SESSION, AC.human_terminal({"CLAUDECODE": "1"}, tty, tty)[1])
        import _support                 # O15: "no stdin" must not mean "whatever the runner has"
        with _support.stdin_is(_support.NoTtyStdin()):
            self.assertFalse(AC.human_terminal({}, None, tty)[0])
        self.assertFalse(AC.say("x", pipe), "a code is never printed to a non-terminal")


# ===================================================================== the channel (reject)

class RejectIsPartOfTheChannel(_Repo):

    def test_a_rejected_proposal_licenses_nothing_and_leaves_the_pending_list(self):
        from mokata.govern.ledger import AuditLedger
        p = propose(self.d)
        led = AuditLedger.from_mokata_dir(os.path.join(self.d, ".mokata"))
        res = approval.reject(self.d, p.proposal_id, actor="human", ledger=led)
        self.assertTrue(res.ok)
        self.assertEqual([], approval.pending(self.d))
        c = approval.redeem(self.d, p.proposal_id, tool="remember", args={"n": 1}, run_id="R-1")
        self.assertEqual(approval.REFUSED_REJECTED, c.code)
        self.assertFalse(approval.approve(self.d, p.proposal_id).ok, "no approve after a reject")
        self.assertEqual(["rejected"], [e["decision"] for e in self.ledger()])

    def test_an_unredeemed_approval_can_be_taken_back_but_a_used_one_cannot(self):
        p = propose(self.d)
        approval.approve(self.d, p.proposal_id)
        self.assertTrue(approval.reject(self.d, p.proposal_id).ok)
        self.assertFalse(approval.redeem(self.d, p.proposal_id, tool="remember", args={"n": 1},
                                         run_id="R-1").granted)
        q = propose(self.d, 2)
        approval.approve(self.d, q.proposal_id)
        self.assertTrue(approval.redeem(self.d, q.proposal_id, tool="remember", args={"n": 2},
                                        run_id="R-1").granted)
        self.assertEqual(approval.REFUSED_USED, approval.reject(self.d, q.proposal_id).code)

    def test_the_cli_reject_fails_closed_off_a_tty_and_works_with_the_persons_passphrase(self):
        """0.0.30 TR-1: `mokata approve <id> --reject` is a human act — off a terminal it is refused
        (no `--yes` exists); with the person's passphrase typed it rejects."""
        from mokata.cli import main
        p = propose(self.d)
        env = dict(os.environ, PYTHONPATH=SRC)
        env.pop("CLAUDECODE", None)
        r = subprocess.run([sys.executable, "-m", "mokata.cli", "approve", p.proposal_id, "--reject",
                            "--path", self.d], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, env=_support.child_env(env), timeout=120)
        self.assertNotEqual(0, r.returncode, r.stdout + r.stderr)
        self.assertEqual("proposed", approval.load(self.d, p.proposal_id).status)
        with T.person_at_terminal(), mock.patch("sys.stdout", io.StringIO()), \
                mock.patch("sys.stderr", io.StringIO()):
            rc = main(["approve", p.proposal_id, "--reject", "--path", self.d])
        self.assertEqual(0, rc)
        self.assertEqual("rejected", approval.load(self.d, p.proposal_id).status)


# ===================================================================== the routes

class _Window(_Repo):
    """The window with the person's approval passphrase SET (in a temp home, never the real one)."""

    def setUp(self):
        super().setUp()
        cm = T.temp_home()
        self.home = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        T.set_pass(self.home)

    def decide(self, client, headers, pid, decision="approve", passphrase=T.PASS):
        body = {"id": pid, "decision": decision}
        if passphrase is not None:
            body["passphrase"] = passphrase
        return client.post("/api/approvals/decide", json=body, headers=headers)


class TheTokenIsNotConsent(_Window):
    """The firing control (0.0.30 TR-1, J15): an agent-style client holding server.json's token
    (header, no Origin) — or the paired page itself — cannot approve or reject without the person's
    approval passphrase. The one-time code printed to a terminal is gone: a terminal is not a person
    (an agent can own a pty, B verifier H3); the secret is."""

    def test_the_token_alone_never_decides(self):
        p = propose(self.d)
        page, agent, _state = boot(self.d)
        # 0.0.30 F1: server.json's CONTROL token opens four routes and this is not one — the agent
        # is refused at the door, before any passphrase is even asked (even the right one)
        for pp in (None, "not the passphrase", T.PASS):
            r = self.decide(agent, AGENT, p.proposal_id, passphrase=pp)
            self.assertIn(r.status_code, (401, 403), r.text)
            self.assertTrue(r.headers["content-type"].startswith("text/plain"), r.text)
        r = self.decide(page, ORIGIN, p.proposal_id, passphrase=None)
        self.assertEqual((400, "BadRequest"), (r.status_code, r.json()["error"]))
        r = self.decide(page, ORIGIN, p.proposal_id, passphrase="not the passphrase")
        self.assertEqual((403, "BadPassphrase"), (r.status_code, r.json()["error"]))
        self.assertEqual("proposed", approval.load(self.d, p.proposal_id).status)
        self.assertEqual([], self.ledger())

    def test_wrong_answers_here_never_lock_it_and_past_the_budget_it_asks_nothing(self):
        """0.0.30 D25: a paired page has passed no human step, so its wrong answers never reach the
        shared lock — after the window's budget it asks B nothing and names the terminal command."""
        p = propose(self.d)
        page, _agent, _state = boot(self.d)
        codes = [self.decide(page, ORIGIN, p.proposal_id, passphrase=f"guess number {i}").status_code
                 for i in range(H.MAX_WRONG)]
        self.assertEqual([403] * appstate.TERM_TRIES + [429] * (H.MAX_WRONG - appstate.TERM_TRIES), codes)
        r = self.decide(page, ORIGIN, p.proposal_id)               # even the right one, here
        self.assertEqual((429, "PassphraseRefused"), (r.status_code, r.json()["error"]))
        self.assertIn(p.proposal_id, r.json()["command"])
        self.assertFalse(H.passphrase_check(route="cli").locked_until, "the page locked B")
        self.assertEqual("proposed", approval.load(self.d, p.proposal_id).status)
        self.assertEqual([], self.ledger())

    def test_a_lock_from_elsewhere_refuses_even_the_right_one_and_spends_nothing(self):
        p = propose(self.d)
        page, _agent, state = boot(self.d)
        for i in range(H.MAX_WRONG):                                # the CLI's five wrong answers
            H.passphrase_check(f"cli guess {i}", route="cli")
        r = self.decide(page, ORIGIN, p.proposal_id)
        self.assertEqual((423, "Locked"), (r.status_code, r.json()["error"]))
        self.assertFalse(page.get("/api/approvals").json()["approve_here"]["available"])
        self.assertEqual(0, state.passphrase_door.used)
        self.assertEqual("proposed", approval.load(self.d, p.proposal_id).status)

    def test_the_passphrase_is_never_in_a_response_the_stream_or_on_disk(self):
        p = propose(self.d)
        page, _agent, _state = boot(self.d)
        r = self.decide(page, ORIGIN, p.proposal_id)
        self.assertEqual(200, r.status_code, r.text)
        listed = page.get("/api/approvals").text
        for text in (r.text, listed):
            self.assertNotIn(T.PASS, text)
        hits = []
        for top in (self.d, self.home):
            for base, _dirs, files in os.walk(_support.fixture_root(top)):
                for f in files:
                    try:
                        with open(os.path.join(base, f), "rb") as fh:
                            if T.PASS.encode() in fh.read():
                                hits.append(f)
                    except OSError:
                        pass
        self.assertEqual([], hits)

    def test_no_passphrase_set_offers_no_approve_here_and_names_the_set_command(self):
        import shutil as _sh
        _sh.rmtree(self.home)
        p = propose(self.d)
        page, _agent, _state = boot(self.d)
        here = page.get("/api/approvals").json()["approve_here"]
        self.assertFalse(here["available"])
        self.assertIn("mokata approve --set-passphrase", here["reason"])
        r = self.decide(page, ORIGIN, p.proposal_id)
        self.assertEqual((409, "NoPassphrase"), (r.status_code, r.json()["error"]))
        self.assertEqual("proposed", approval.load(self.d, p.proposal_id).status)

    def test_a_used_or_unknown_proposal_is_shown_with_its_reason(self):
        page, _a, _s = boot(self.d)
        r = self.decide(page, ORIGIN, "p-000000000000")
        self.assertEqual((409, "UnknownProposal"), (r.status_code, r.json()["error"]))
        p = propose(self.d)
        approval.approve(self.d, p.proposal_id)
        approval.redeem(self.d, p.proposal_id, tool="remember", args={"n": 1}, run_id="R-1")
        one = page.get("/api/approvals", params={"id": p.proposal_id}).json()["one"]
        self.assertEqual(("used", False), (one["status"], one["decidable"]))
        r = self.decide(page, ORIGIN, p.proposal_id)
        self.assertEqual((409, "NotDecidable"), (r.status_code, r.json()["error"]))


class R29_ApproveInTheWindowThenTheAgentRedeems(_Window):

    def test_R29_approve_with_the_passphrase_then_redeem_succeeds_once_and_the_ledger_says_who(self):
        p = propose(self.d)
        page, _agent, _state = boot(self.d)
        listed = page.get("/api/approvals").json()
        self.assertEqual([p.proposal_id], [c["proposal_id"] for c in listed["pending"]])
        card = listed["pending"][0]
        self.assertIn("line two 1", card["render"], "the write is shown in full")
        self.assertEqual(f"mokata approve {p.proposal_id}", card["command"])
        self.assertTrue(listed["approve_here"]["available"])
        r = self.decide(page, ORIGIN, p.proposal_id)
        self.assertEqual(200, r.status_code, r.text)
        self.assertEqual(["approved"], [x["decision"] for x in r.json()["ledger"]])
        self.assertTrue(r.json()["ledger"][0]["actor"].startswith("ide:"), r.json()["ledger"][0])
        # the agent's act 3 — the SAME redeem every MCP write tool calls
        c = approval.consent(self.d, tool="remember", args={"n": 1}, run_id="R-1", proposal_id=p.proposal_id)
        self.assertTrue(c.granted)
        from mokata.govern.ledger import AuditLedger
        approval.record_redemption(AuditLedger.from_mokata_dir(os.path.join(self.d, ".mokata")), c.proposal)
        self.assertFalse(approval.consent(self.d, tool="remember", args={"n": 1}, run_id="R-1",
                                          proposal_id=p.proposal_id).granted, "single-use")
        self.assertEqual(["approved", "redeemed"], [e["decision"] for e in self.ledger()])
        one = page.get("/api/approvals", params={"id": p.proposal_id}).json()["one"]
        self.assertEqual(["approved", "redeemed"], [x["decision"] for x in one["ledger"]])

    def test_R29_reject_in_the_window_and_the_redeem_is_refused(self):
        p = propose(self.d)
        page, _agent, _state = boot(self.d)
        r = self.decide(page, ORIGIN, p.proposal_id, decision="reject")
        self.assertEqual("rejected", r.json()["proposal"]["status"])
        c = approval.consent(self.d, tool="remember", args={"n": 1}, run_id="R-1", proposal_id=p.proposal_id)
        self.assertEqual(approval.REFUSED_REJECTED, c.code)

    def test_R29_the_ide_writes_through_the_channel_only(self):
        """No new write path: the routes module never opens, replaces or removes a file itself —
        every state change is approval.approve / approval.reject (registered in the SI.6 sweeps)."""
        src = open(FA.__file__, encoding="utf-8").read() + open(AC.__file__, encoding="utf-8").read()
        for bad in ("open(", "os.replace", "shutil.", "os.remove", "StateStore", ".write("):
            hits = [ln for ln in src.splitlines() if bad in ln and "out.write(" not in ln
                    and "with open(path, \"rb\")" not in ln]
            self.assertEqual([], hits, bad)
        self.assertIn("approval.approve if decision", src)

    def test_a_demo_window_never_approves(self):
        page, _a, _s = boot(self.d, demo=True)
        d = page.get("/api/approvals").json()
        self.assertEqual((True, []), (d["sample"], d["pending"]))
        r = self.decide(page, ORIGIN, "p-1")
        self.assertEqual("Sample", r.json()["error"])


# ===================================================================== the card in Chromium

def _why_no_browser():
    try:
        import starlette  # noqa: F401
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            pw.chromium.launch().close()
    except Exception as exc:                              # noqa: BLE001 — any failure skips
        return f"Playwright/Chromium unavailable: {str(exc).splitlines()[0][:120]}"
    return ""


BROWSER_SKIP = _why_no_browser()


def _serve(root, port, home):
    """`mokata ide --foreground` with the approval passphrase home pointed at `home` (a temp dir).
    Returns (proc, pairing url, diagnosis)."""
    env = T.child_env({"HOME": os.path.join(root, ".home"), "USERPROFILE": os.path.join(root, ".home")})
    argv = ["ide", "--path", root, "--no-browser", "--foreground", "--port", str(port)]
    proc = subprocess.Popen([sys.executable, "-c", T.boot(home, argv)], cwd=root, env=env,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    buf = []
    threading.Thread(target=lambda: [buf.append(x) for x in proc.stdout], daemon=True).start()
    t0 = time.time()
    url = None
    while time.time() - t0 < 60 and url is None:
        m = re.search(r"(http://127\.0\.0\.1:%d/pair\?t=[\w-]+)" % port, "".join(buf))
        url = m.group(1) if m else None
        if url is None and proc.poll() is not None:
            break
        time.sleep(0.1)
    import socket
    while url and time.time() - t0 < 60:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            break
        except OSError:
            time.sleep(0.2)
    return proc, url, lambda: "no pairing link; terminal:\n" + "".join(buf)[-2000:]


@unittest.skipIf(BROWSER_SKIP, BROWSER_SKIP)
class TheCardInTheBrowser(_Window):

    def run_page(self, fn):
        from playwright.sync_api import sync_playwright
        port = 24600 + os.getpid() % 1300
        proc, url, why = _serve(self.d, port, self.home)
        try:
            self.assertTrue(url, why())
            with sync_playwright() as pw:
                b = pw.chromium.launch()
                try:
                    pg = b.new_page(viewport={"width": 1440, "height": 900})
                    errs = []
                    pg.on("pageerror", lambda e: errs.append(str(e)))
                    pg.goto(url)
                    pg.wait_for_function("() => window.MK && MK.ui && MK.ui.state")
                    fn(pg)
                    self.assertEqual([], errs)
                finally:
                    b.close()
        finally:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()

    def test_the_card_approves_with_the_masked_passphrase_and_shows_the_ledger_row(self):
        p = propose(self.d)

        def drive(pg):
            pg.click("#wait-toggle")                  # UX-SIMPLIFY: the ONE waiting bar
            card = pg.locator(f"#approvals-bar .ap-card[data-pid='{p.proposal_id}']")
            card.wait_for()
            self.assertIn("line two 1", card.inner_text())
            card.get_by_role("button", name="Approve", exact=True).click()
            field = card.locator("input.pf-input")
            field.wait_for()
            self.assertEqual("password", field.get_attribute("type"), "the field is masked")
            field.fill("not it at all")
            field.press("Enter")
            card.locator(".pf-error:not([hidden])").wait_for()
            self.assertEqual("", field.input_value(), "the field is cleared on every answer")
            field.fill(T.PASS)
            field.press("Enter")
            pg.wait_for_function("(pid) => /approved by ide:/.test((document.querySelector(`#approvals-bar .ap-card[data-pid='${pid}']`) || {}).innerText || '')", arg=p.proposal_id)
            self.assertNotIn(T.PASS, pg.content())
        self.run_page(drive)
        self.assertEqual("approved", approval.load(self.d, p.proposal_id).status)
        self.assertTrue(approval.consent(self.d, tool="remember", args={"n": 1}, run_id="R-1",
                                         proposal_id=p.proposal_id).granted)

    def test_without_a_passphrase_the_card_shows_why_and_the_command_and_updates_live(self):
        import shutil as _sh
        _sh.rmtree(self.home)
        p = propose(self.d)

        def drive(pg):
            pg.click("#wait-toggle")                  # UX-SIMPLIFY: the ONE waiting bar
            card = pg.locator(f"#approvals-bar .ap-card[data-pid='{p.proposal_id}']")
            card.wait_for()
            txt = card.inner_text()
            self.assertIn(f"mokata approve {p.proposal_id}", txt)
            self.assertIn("--set-passphrase", txt)
            self.assertEqual(0, card.get_by_role("button", name="Approve", exact=True).count())
            pg.wait_for_function("() => MK.ui.lastFp !== undefined")
            pg.wait_for_timeout(1500)
            from mokata.govern.ledger import AuditLedger
            approval.approve(self.d, p.proposal_id, ledger=AuditLedger.from_mokata_dir(os.path.join(self.d, ".mokata")))
            pg.wait_for_function("(pid) => /approved by human/.test((document.querySelector(`#approvals-bar .ap-card[data-pid='${pid}']`) || {}).innerText || '')", arg=p.proposal_id, timeout=15000)
        self.run_page(drive)


if __name__ == "__main__":
    unittest.main()
