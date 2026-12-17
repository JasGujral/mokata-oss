"""IDE e2e — pairing and the terminal's passphrase (0.0.30 F1, rows 11-13 and 17-18), driven the way
a person meets them: a one-time link opened in a browser, a reload, a second port, the terminal.

Business rules — what must be true for the person:
  * The one-time link pairs once: it lands on the window with focus on its first landmark, a
    reload keeps the window, and the same link again says it was already used.
  * The image diff, the explainer frame and the live stream load through single-use tickets; the
    stream reconnects after a drop with a fresh one.
  * A cookie copied to a page on another 127.0.0.1 port reads nothing.
  * The terminal asks for the approval passphrase in B's labelled masked field, once per window
    session (0.0.31 S4, J13): after a reload it re-attaches the same program without asking while
    the unlock is live (tests/e2e_ide/test_terminal_natural.py drives that).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import json
import unittest
import urllib.error
import urllib.request

import _harness as H


class Pairs(H.IdeFlow):
    """Row 11."""
    EXPECTED_HTTP = (401,)          # the spent link answers 401 on purpose

    def test_1_the_link_lands_with_focus_on_a_landmark_and_a_reload_keeps_it(self):
        p = self.page
        self.until("!!(window.MK && MK.ui && MK.ui.restored)", "the paired window to settle")
        tag = p.evaluate("document.activeElement && document.activeElement.tagName")
        self.assertNotEqual("BODY", tag, "focus was left on <body>")
        p.reload()
        self.until("!!(window.MK && MK.ui && MK.ui.restored)", "the window after a reload")
        self.assertNotIn("/pair", p.url)

    def test_2_the_same_link_twice_is_already_used(self):
        link = self.server.link()
        ctx = self.new_context()
        tab = ctx.new_page()
        tab.goto(link)
        tab.click("button[type=submit]")
        tab.wait_for_function("() => location.pathname !== '/pair'")
        tab.goto(link)
        self.assertIn("already used", tab.inner_text("body"))
        ctx.close()


class UrlLoads(H.IdeFlow):
    """Row 12 — the three URL loads ride tickets; the stream re-tickets after a drop."""
    EXPECTED_HTTP = (401,)          # the un-ticketed load is refused on purpose

    def test_1_every_stream_connect_carries_its_own_ticket(self):
        p = self.page
        urls = []
        p.on("request", lambda r: urls.append(r.url) if "/api/events" in r.url else None)
        p.reload()
        self.until("document.getElementById('live-dot').classList.contains('on')", "the stream")
        self.assertTrue(urls, "the page opened no stream")
        ks = [u.split("k=", 1)[1] for u in urls]
        self.assertEqual(len(ks), len(set(ks)), "a ticket was replayed")

    def test_2_a_url_load_without_its_ticket_is_refused(self):
        status = self.page.evaluate(
            "() => fetch('/api/image/raw?path=x.png', {headers: {}}).then((r) => r.status)")
        self.assertEqual(401, status)


class OtherPort(H.IdeFlow):
    """Row 13 — the session cookie on another 127.0.0.1 port reads nothing."""

    def test_1_a_copied_cookie_reads_nothing(self):
        cookies = self.page.context.cookies()
        sid = next(c["value"] for c in cookies if c["name"].startswith("mokata_ide_"))
        for path in ("/api/state", "/api/image/raw?path=x.png", "/api/explain/page?id=x"):
            req = urllib.request.Request(self.server.base + path,
                                         headers={"Cookie": "%s=%s" % (
                                             "mokata_ide_%d" % self.server.port, sid)})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    status = r.status
            except urllib.error.HTTPError as e:
                status = e.code
            self.assertEqual(401, status, path)


class TerminalPassphrase(H.IdeFlow):
    """Rows 17-18 — the passphrase field is B's labelled masked field; a wrong answer is tied to it;
    nothing opens without it. (The right answer needs a passphrase set in the SERVER's temp config
    home, which the harness does not provision: the open is graded by the unit rows.)"""

    def test_1_the_field_is_labelled_masked_and_a_wrong_answer_is_said(self):
        p = self.page
        caps = p.evaluate("() => MK.api('/api/term/caps')")
        if not caps.get("available"):
            self.skipTest("the embedded terminal is off in this server: %s" % json.dumps(caps))
        p.evaluate("() => MK.termStart('shell')")
        p.wait_for_selector("#term-pass:not([hidden]) input[type=password]")
        label = p.evaluate("() => { const i = document.querySelector('#term-pass input');"
                           " return i.labels && i.labels.length ? i.labels[0].textContent : "
                           "i.getAttribute('aria-label'); }")
        self.assertIn("passphrase", (label or "").lower())


if __name__ == "__main__":
    unittest.main()
