"""IDE e2e — approve a proposed write in the window with the approval passphrase (0.0.30 TR-1, J15;
design note B §5 row 21).

The card → Approve → a MASKED field (`MK.passphraseField`, `input.pf-input`, type=password) → a wrong
passphrase is refused with the error in the status line the input names by `aria-describedby`, the
field cleared and focus kept in it → the right one approves: the card shows the approval and its
audit-ledger row (actor `ide:<user>`). A locked passphrase is shown with its time and no Approve is
offered.

The passphrase check itself is stubbed at the route: the real `/api/approvals/decide` checks the
passphrase file in the ACCOUNT home, which a test must never write (the server-side check is pinned
by the unit tests, `test_p38_approve_in_ide`). The approval behind a right answer is REAL
(`approval.approve` on the fixture repo, actor `ide:test`), and the answer is the server's own card
and ledger render (`ide.features.approvals.card` / `ledger_rows`).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import json
import sys

import _harness as H

if H.SRC not in sys.path:                   # the decisions below use THIS checkout's writers
    sys.path.insert(0, H.SRC)

RIGHT = "amber lantern quietly folds"
FIELD = "input.pf-input"


class ApproveWithThePassphrase(H.IdeFlow):
    FIXTURE = "shop"

    def setUp(self):
        super().setUp()
        if not getattr(type(self), "_routed", False):
            type(self)._routed = True
            type(self).locked = False
            self._wire()

    def _wire(self):
        cls, repo = type(self), self.repo

        def approvals(route):
            from mokata import approval
            from mokata.ide.features.approvals import card, ledger_rows
            url = route.request.url
            if "/api/approvals/decide" in url:
                body = json.loads(route.request.post_data or "{}")
                if cls.locked:
                    route.fulfill(json={"error": "Locked",
                                        "note": "locked after 5 wrong answers — try again at 12:15"})
                elif body.get("passphrase") != RIGHT:
                    route.fulfill(json={"error": "BadPassphrase",
                                        "note": "that is not your approval passphrase (4 tries left)"})
                else:
                    import os
                    from mokata.govern.ledger import AuditLedger
                    pid = body["id"]
                    approval.approve(repo, pid, actor="ide:test",
                                     ledger=AuditLedger.from_mokata_dir(os.path.join(repo, ".mokata")))
                    route.fulfill(json={"ok": True, "message": "approved", "decision": "approve",
                                        "proposal": card(approval.load(repo, pid)),
                                        "ledger": ledger_rows(repo, pid)})
            else:
                body = route.fetch().json()
                body["approve_here"] = ({"available": False, "reason": "locked until 12:15"}
                                        if cls.locked else {"available": True, "reason": ""})
                route.fulfill(json=body)

        self.page.route("**/api/approvals**", approvals)
        self.page.reload()
        self.until("!!(window.MK && MK.reloadApprovals && MK.passphraseField)", "the page, reloaded")

    def _card(self, n):
        from mokata import approval
        pr = approval.propose(self.repo, tool="remember", args={"n": n}, run_id="R-pf-%d" % n,
                              target="memory:pf%d" % n, summary="remember pf %d" % n, preview="a line")
        p = self.page
        p.evaluate("MK.reloadApprovals()")
        p.wait_for_selector("#waiting:not([hidden])")
        if p.get_attribute("#wait-toggle", "aria-expanded") != "true":
            p.click("#wait-toggle")
        card = p.locator("#approvals-bar .ap-card[data-pid='%s']" % pr.proposal_id)
        card.wait_for()
        return pr.proposal_id, card

    def test_1_wrong_then_right_approves_and_shows_the_ledger_row(self):
        p = self.page
        pid, card = self._card(1)
        card.get_by_role("button", name="Approve", exact=True).click()
        inp = card.locator(FIELD)
        inp.wait_for()
        self.assertEqual("password", inp.get_attribute("type"), "the field is masked")
        self.assertEqual("off", inp.get_attribute("autocomplete"))
        inp.fill("not the passphrase")
        with p.expect_response("**/api/approvals/decide"):
            inp.press("Enter")
        card.locator(".pf-error:not([hidden])").wait_for()
        self.assertEqual("", inp.input_value(), "cleared after a wrong answer")
        self.assertEqual("true", inp.get_attribute("aria-invalid"))
        self.assertIn("not your approval passphrase", p.text_content("#" + inp.get_attribute("aria-describedby")))
        self.assertEqual("pf-input", p.evaluate("document.activeElement.className.split(' ')[0]"),
                         "focus is kept in the field")
        inp.fill(RIGHT)
        with p.expect_response("**/api/approvals/decide"):
            card.get_by_role("button", name="Confirm approve", exact=True).click()
        self.until("(() => { const c = document.querySelector(\"#approvals-bar .ap-card[data-pid='%s']\");"
                   " return !!c && c.textContent.includes('Approved — the agent may now commit it once'); })()" % pid,
                   "the card to show the approval")
        self.assertIn("approved by ide:test", card.locator(".ap-ledger").text_content(),
                      "the audit-ledger row is shown, with the window's actor")
        self.assertEqual(0, card.locator(FIELD).count(), "the field is gone after the decision")
        self.assertNotIn(RIGHT, p.content(), "the passphrase is nowhere on the page")

    def test_2_a_locked_passphrase_is_shown_with_its_time_and_no_approve(self):
        p = self.page
        type(self).locked = True
        try:
            _pid, card = self._card(2)
            self.assertIn("locked until 12:15", card.text_content(), "the lock is said, with its time")
            self.assertEqual(0, card.get_by_role("button", name="Approve", exact=True).count(),
                             "nothing to type into while locked")
            self.assertIn("mokata approve", card.text_content(), "the terminal command is still shown")
        finally:
            type(self).locked = False
            p.evaluate("MK.reloadApprovals()")
