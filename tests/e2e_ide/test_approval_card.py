"""IDE e2e — the approval card after Cancel (0.0.27 PINS-UI, DEFLAKE L1; 0.0.30 TR-1 passphrase).

While the approval passphrase is being typed, or its answer is awaited, the waiting bar keeps the
card as it is: a live reload must not throw away the field under the person's fingers. So a decision
made in a terminal meanwhile is NOT drawn on that card. Cancel is where the card catches up: it shows
the proposal as it is now (approved, or gone because it was rejected), keeps its "Cancelled" note
while nothing changed, and keyboard focus stays on a control — never <body>.

0.0.30 TR-1 (J15) replaced the one-time code with the person's passphrase (`MK.passphraseField`,
`input.pf-input`): there is no "ask for a code" step any more, so the in-flight state these flows
park is the DECIDE request itself.

The decisions are real (`mokata.approval` on the fixture repo). Only the decide answer is stubbed,
because the real one checks the passphrase in the ACCOUNT home, which a test must never set. The live
event stream is held open and silent for the whole flow, so the ONLY thing that can update the card
is the card's own reload — a late push can never make a missing reload look present.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import sys

import _harness as H

if H.SRC not in sys.path:                   # the decisions below use THIS checkout's writers
    sys.path.insert(0, H.SRC)

FIELD = "input.pf-input"

# The routes every approval-card flow needs: the live stream held silent, the real proposal list with
# Approve/Reject offered here, and the decide answer stubbed (a decide can be parked, or answered).
# Module functions, not a mixin: every class here is exactly an `H.IdeFlow` (test_o9).


def _wired_setup(t, before=None):
    """Once per class: `before` adds a flow's own routes, then the shared ones and the reload."""
    if not getattr(type(t), "_routed", False):
        type(t)._routed = True
        if before:
            before()
        _wire(t)


def _wire(t):
    cls = type(t)
    cls.held_streams, cls.held_decides = [], []
    cls.park_decide = False
    cls.decide_answer = None
    p = t.page

    def approvals(route):
        url = route.request.url
        if "/api/approvals/decide" in url:
            if cls.park_decide:
                cls.held_decides.append(route)
            else:
                route.fulfill(json=cls.decide_answer or {"error": "BadPassphrase", "note": "that is not your approval passphrase"})
        else:                               # the REAL list, with Approve/Reject offered here
            body = route.fetch().json()
            body["approve_here"] = {"available": True, "reason": ""}
            route.fulfill(json=body)

    p.route("**/api/events*", lambda route: cls.held_streams.append(route))   # never answered: no live push reaches the page
    p.route("**/api/approvals**", approvals)
    p.reload()
    t.until("!!(window.MK && MK.ui && MK.ui.state && MK.reloadApprovals)", "the page, reloaded with the stream held")


def propose(t, n):
    from mokata import approval
    pr = approval.propose(t.repo, tool="remember", args={"n": n}, run_id="R-pins-%d" % n,
                          target="memory:pins%d" % n, summary="remember pins %d" % n, preview="a line")
    p = t.page
    p.evaluate("MK.reloadApprovals()")
    p.wait_for_selector("#waiting:not([hidden])")
    if p.get_attribute("#wait-toggle", "aria-expanded") != "true":
        p.click("#wait-toggle")
    card = p.locator("#approvals-bar .ap-card[data-pid='%s']" % pr.proposal_id)
    card.wait_for()
    return pr.proposal_id, card


def ledger(t):
    from mokata.govern.ledger import AuditLedger
    import os
    return AuditLedger.from_mokata_dir(os.path.join(t.repo, ".mokata"))


def focus_in(t, pid):
    return t.page.evaluate(
        "(pid) => { const a = document.activeElement; const c = a && a.closest && a.closest('.ap-card');"
        " return a && a !== document.body && !!c && c.dataset.pid === pid; }", pid)


def release_decides(t, answer):
    """Answer every parked decide (answered, never aborted: an abort logs a console error)."""
    held, type(t).held_decides = type(t).held_decides, []
    for r in held:
        r.fulfill(json=answer)


def send_parked(t, card, decision):
    """Open the field for `decision`, type, press Enter: the decide request is now in flight."""
    card.get_by_role("button", name=decision, exact=True).click()
    card.locator(FIELD).wait_for()
    card.locator(FIELD).fill("typed by the person")
    with t.page.expect_request("**/api/approvals/decide"):
        card.locator(FIELD).press("Enter")
    # A parked decide is parked when the ROUTE handler has run, which is not when the request event
    # fired: the sync API runs a handler only while the test is inside a Playwright call, and Firefox
    # delivers the request event first. Without this wait the handler ran after the test had cleared
    # `park_decide`, answered the default, and the later release found nothing held (0.0.30 W5 F6).
    if type(t).park_decide:
        for _ in range(400):
            if type(t).held_decides:
                break
            t.page.wait_for_timeout(25)
        else:
            t.fail("the decide request was never parked by the route handler")


def colour_of(t, pid, sel):
    """[the element's text colour, the theme's error colour (--del)] as the browser paints them."""
    return t.page.evaluate(
        "([pid, sel]) => { const c = document.querySelector(`#approvals-bar .ap-card[data-pid='${pid}']`);"
        " const n = c && c.querySelector(sel); const i = document.createElement('i');"
        " i.style.color = 'var(--del)'; c.append(i); const bad = getComputedStyle(i).color; i.remove();"
        " return [n ? getComputedStyle(n).color : null, bad]; }", [pid, sel])


APPROVED = ("(() => { const c = document.querySelector(\"#approvals-bar .ap-card[data-pid='%s']\");"
            " return !!c && c.textContent.includes('Approved — the agent may now commit it once'); })()")


class TheCardShowsTheCurrentStateAfterCancel(H.IdeFlow):
    FIXTURE = "shop"

    def setUp(self):
        super().setUp()
        _wired_setup(self)

    def test_1_approved_in_a_terminal_while_the_passphrase_was_typed_then_cancel(self):
        from mokata import approval
        p = self.page
        pid, card = propose(self, 1)
        card.get_by_role("button", name="Approve", exact=True).click()
        card.locator(FIELD).wait_for()
        card.locator(FIELD).fill("half typed")
        approval.approve(self.repo, pid, actor="human:test", ledger=ledger(self))   # decided in a terminal
        p.evaluate("MK.reloadApprovals()")                           # resolves after the repaint
        self.assertEqual("half typed", card.locator(FIELD).input_value(),
                         "the card being typed into is kept as it is (nothing typed is lost)")
        self.assertIn("waiting on you", card.text_content(), "…so it does not yet show the terminal's decision")
        card.get_by_role("button", name="Cancel", exact=True).click()
        self.until(APPROVED % pid, "the card to show the terminal's approval after Cancel")
        self.assertNotIn("waiting on you", card.text_content())
        self.assertNotIn("nothing was decided", card.text_content(),
                         "a note about this window's Cancel is not carried onto a decision made elsewhere")
        self.assertEqual(0, card.get_by_role("button", name="Approve", exact=True).count(),
                         "an approved write is not offered Approve again")
        self.assertEqual(1, card.get_by_role("button", name="Reject", exact=True).count(),
                         "it can still be rejected until it is used")
        self.assertTrue(focus_in(self, pid), "keyboard focus stays on the card, never <body>")

    def test_2_rejected_in_a_terminal_while_the_answer_is_awaited_drops_the_card_not_the_focus(self):
        """The rejected write leaves the bar on the next reload, even mid-decide (nothing is left to
        decide). Focus was in its field: it moves to the bar's toggle, never <body>."""
        from mokata import approval
        p = self.page
        type(self).park_decide = True
        try:
            pid, card = propose(self, 2)
            send_parked(self, card, "Reject")
            self.assertTrue(focus_in(self, pid), "focus is in the field while the answer is awaited")
            approval.reject(self.repo, pid)                            # decided in a terminal meanwhile
            p.evaluate("MK.reloadApprovals()")                         # resolves after the repaint
            self.assertEqual(0, p.locator("#approvals-bar .ap-card[data-pid='%s']" % pid).count(),
                             "a write rejected elsewhere is not offered any more")
            self.assertNotEqual("BODY", p.evaluate("document.activeElement.tagName"),
                                "its card went with focus in it: focus is not dropped to <body>")
        finally:
            type(self).park_decide = False
            release_decides(self, {"error": "NotDecidable", "note": "decided elsewhere"})

    def test_3_cancel_with_nothing_decided_keeps_its_note_through_a_reload(self):
        p = self.page
        pid, card = propose(self, 3)
        card.get_by_role("button", name="Approve", exact=True).click()
        card.locator(FIELD).wait_for()
        card.get_by_role("button", name="Cancel", exact=True).click()
        card.get_by_role("button", name="Approve", exact=True).wait_for()
        p.evaluate("MK.reloadApprovals()")                           # any later live reload
        self.assertIn("Cancelled - nothing was decided", card.text_content(),
                      "the note survives the repaint while the proposal is unchanged")
        self.assertTrue(focus_in(self, pid), "focus is on the card's control after the repaint")

    def test_4_a_decide_refused_as_already_decided_shows_the_decision(self):
        """The decide is refused because the proposal was approved in a terminal meanwhile. The card
        leaves the field AND catches up on its own: it shows the approval, not "waiting on you" with
        Approve still offered. Focus stays on the card."""
        from mokata import approval
        p = self.page
        pid, card = propose(self, 4)
        card.get_by_role("button", name="Approve", exact=True).click()
        card.locator(FIELD).wait_for()
        approval.approve(self.repo, pid, actor="human:test", ledger=ledger(self))
        type(self).decide_answer = {"error": "NotDecidable", "note": "it was already approved"}
        try:
            card.locator(FIELD).fill("typed by the person")
            card.get_by_role("button", name="Confirm approve", exact=True).click()
            self.until(APPROVED % pid, "the card to show the terminal's approval after the refusal")
        finally:
            type(self).decide_answer = None
        self.assertEqual(0, card.locator(FIELD).count(), "the field is gone")
        self.assertNotIn("waiting on you", card.text_content())
        self.assertEqual(0, card.get_by_role("button", name="Approve", exact=True).count(),
                         "an approved write is not offered Approve again")
        self.assertTrue(focus_in(self, pid), "keyboard focus stays on the card, never <body>")

    def test_5_a_lock_after_a_terminal_decision_shows_the_decision(self):
        """The decide answers Locked (five wrong answers) after the proposal was approved in a
        terminal. The field goes AND the card catches up on its own; focus stays on it."""
        from mokata import approval
        p = self.page
        type(self).park_decide = True
        try:
            pid, card = propose(self, 5)
            send_parked(self, card, "Approve")
            approval.approve(self.repo, pid, actor="human:test", ledger=ledger(self))
        finally:
            type(self).park_decide = False
            release_decides(self, {"error": "Locked", "note": "locked after 5 wrong answers — try again at 12:15"})
        self.until(APPROVED % pid, "the card to show the terminal's approval after the lock")
        self.assertEqual(0, card.locator(FIELD).count(), "no field is left open")
        self.assertEqual(0, card.get_by_role("button", name="Approve", exact=True).count())
        self.assertTrue(focus_in(self, pid), "keyboard focus stays on the card, never <body>")

    def test_6_a_wrong_passphrase_keeps_the_field_with_the_error_tied_to_it(self):
        """Nothing was decided elsewhere: a wrong passphrase leaves the field open, CLEARED, with the
        refusal shown as an ERROR (the theme's --del) in the status line the input names by
        `aria-describedby`; focus stays in the field; a live reload keeps all of it."""
        p = self.page
        pid, card = propose(self, 6)
        card.get_by_role("button", name="Approve", exact=True).click()
        card.locator(FIELD).wait_for()
        card.locator(FIELD).fill("not the passphrase")
        with p.expect_response("**/api/approvals/decide"):
            card.get_by_role("button", name="Confirm approve", exact=True).click()
        card.locator(".pf-error:not([hidden])").wait_for()
        p.evaluate("MK.reloadApprovals()")                           # the busy card is kept
        inp = card.locator(FIELD)
        self.assertEqual("", inp.input_value(), "the field is cleared on every answer")
        self.assertEqual("true", inp.get_attribute("aria-invalid"))
        err_id = inp.get_attribute("aria-describedby")
        self.assertIn("not your approval passphrase", p.text_content("#" + err_id))
        colour, bad = colour_of(self, pid, ".pf-error")
        self.assertEqual(bad, colour, "the refusal is shown as an error, not as a plain note")
        self.assertEqual("pf-input", p.evaluate("document.activeElement.className.split(' ')[0]"),
                         "focus is kept in the field after a refusal")

    def test_7_its_card_goes_while_another_waits_focus_goes_to_the_bar_toggle(self):
        """Two writes wait. Focus is in the first card (its decide in flight) when it is rejected in
        a terminal: that card goes, the bar stays for the other, and focus lands on the bar's
        Show/Hide toggle — not <body>, and not off the bar to the screen tabs."""
        from mokata import approval
        p = self.page
        type(self).park_decide = True
        try:
            pid, card = propose(self, 71)
            other, _ = propose(self, 72)
            send_parked(self, card, "Reject")
            self.assertTrue(focus_in(self, pid), "focus is in the field while the answer is awaited")
            approval.reject(self.repo, pid)
            p.evaluate("MK.reloadApprovals()")                         # resolves after the repaint
            self.assertEqual(0, p.locator("#approvals-bar .ap-card[data-pid='%s']" % pid).count())
            self.assertEqual(1, p.locator("#approvals-bar .ap-card[data-pid='%s']" % other).count(),
                             "the other write still waits in the bar")
            self.assertTrue(p.is_visible("#wait-toggle"))
            self.assertEqual("wait-toggle", p.evaluate("document.activeElement.id"),
                             "focus moves to the bar's toggle")
        finally:
            type(self).park_decide = False
            release_decides(self, {"error": "NotDecidable", "note": "decided elsewhere"})


class FocusThePersonMovedIsTheirs(H.IdeFlow):
    """0.0.29 E (`PINS-UI-SMALL-LOWS`): the card catches up after a refused decide by moving focus to
    its first action ONLY when focus was in the card (`backToIdle`'s `had`); a person who moved
    to the page header meanwhile keeps it there. And a live reload that re-attaches a card being
    typed into keeps the field's caret and selection, not only its text."""
    FIXTURE = "shop"

    def setUp(self):
        super().setUp()
        _wired_setup(self)

    def test_1_an_already_decided_answer_never_pulls_focus_back_from_the_page_header(self):
        p = self.page
        pid, card = propose(self, 11)
        card.get_by_role("button", name="Approve", exact=True).click()
        card.locator(FIELD).wait_for()
        card.locator(FIELD).fill("typed by the person")
        type(self).decide_answer = {"error": "NotDecidable", "note": "it was already approved"}
        try:
            with p.expect_response("**/api/approvals/decide"):
                card.locator(FIELD).evaluate("""(i) => {   // Enter sends; focus moves
                    i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
                    document.querySelector('#qo-open').focus(); }""")  # BEFORE the answer comes
            self.until("!document.querySelector(\"#approvals-bar .ap-card[data-pid='%s'] %s\")" % (pid, FIELD),
                       "the card to leave its field")
            p.evaluate("MK.reloadApprovals()")                       # resolves after the repaint
            self.assertEqual("qo-open", p.evaluate("document.activeElement.id"),
                             "focus the person moved out of the card stays where they put it")
        finally:
            type(self).decide_answer = None

    def test_2_a_reload_keeps_the_caret_and_selection_of_the_passphrase_being_typed(self):
        p = self.page
        _pid, card = propose(self, 12)
        card.get_by_role("button", name="Approve", exact=True).click()
        inp = card.locator(FIELD)
        inp.wait_for()
        inp.fill("ABCD-EFGH")
        inp.evaluate("(i) => { i.focus(); i.setSelectionRange(2, 6, 'backward'); }")
        p.evaluate("MK.reloadApprovals()")                           # re-attaches the busy card
        got = p.evaluate("""() => { const i = document.activeElement;
            return [i && i.classList.contains('pf-input'), i.value, i.selectionStart, i.selectionEnd,
                    i.selectionDirection]; }""")
        self.assertEqual([True, "ABCD-EFGH", 2, 6, "backward"], got)


class TheLastCardGoingHandsFocusToTheScreenTab(H.IdeFlow):
    """Its own repo: ONE write waits and nothing else, so when it is rejected in a terminal the
    whole bar goes. Focus that was in its card lands on the selected screen tab.

    The sessions' needs-you queue also lists a waiting approval, and with the live stream held it
    is never refreshed after the terminal's decision; so here it is answered empty, or its stale
    copy of THIS proposal would keep the bar up and the step would grade the wrong branch."""
    FIXTURE = "shop"

    def setUp(self):
        super().setUp()
        _wired_setup(self, self._route_sessions)   # _wire then reloads with every route in place

    def _route_sessions(self):
        from urllib.parse import urlparse

        def sessions(route):
            body = route.fetch().json()
            body["needs_you"] = []
            route.fulfill(json=body)
        self.page.route(lambda url: urlparse(url).path == "/api/sessions", sessions)

    def test_1_the_only_card_goes_focus_goes_to_the_selected_screen_tab(self):
        from mokata import approval
        p = self.page
        type(self).park_decide = True
        try:
            pid, card = propose(self, 1)
            send_parked(self, card, "Reject")
            self.assertTrue(focus_in(self, pid))
            approval.reject(self.repo, pid)
            p.evaluate("MK.reloadApprovals()")
            self.assertTrue(p.is_hidden("#waiting"), "nothing waits: the bar is gone")
            self.assertTrue(p.evaluate(
                "document.activeElement === document.querySelector('#screen-tabs [aria-selected=\"true\"]')"),
                "focus is on the selected screen tab (%s)" % p.evaluate(
                    "document.activeElement.id || document.activeElement.tagName"))
        finally:
            type(self).park_decide = False
            release_decides(self, {"error": "NotDecidable", "note": "decided elsewhere"})
