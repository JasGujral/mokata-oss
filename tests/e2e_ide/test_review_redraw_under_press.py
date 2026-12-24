"""IDE e2e - Review is never redrawn under the person's hand (0.0.32 release).

The Firefox red of mirror run 51262801199 ("timed out waiting for a symbol in the inspector"): the click on
text.py came while the page was still being told its impact. The answer rebuilt the changed-files list between
the mouse-down and the mouse-up, so the two landed on different elements and the browser fired no click: the
person clicks a file and nothing opens. The palette had the same fault (test_palette_refresh_under_press.py).

The contract, for every answer Review draws by itself (impact, outline, a refresh, a live edit):
* a press released on what it was pressed on is a click, whatever arrived in between;
* what the press held back is drawn once the button comes up, or once the page can no longer see it come up.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import unittest

import _harness as H
import test_themes as T

ROW = "#nav-list button[data-path='%s']"
SETTLED = "['docs/arch.md', 'shop/text.py'].every((f) => MK.ui.impact[f]) && !!MK.ui.outlines['docs/arch.md']"


def build(base):
    """test_themes' repo (docs/arch.md changed), plus a changed symbol the graph can name."""
    repo = T.build(base)
    H._write(repo, "shop/text.py", H.SHOP["shop/text.py"].replace("title.lower().split()", "title.strip().lower().split()"))
    return repo


class ReviewIsNotRedrawnUnderThePress(H.IdeFlow):
    FIXTURE = staticmethod(build)

    def fresh(self, hold=None):
        """Review as it first loads; with `hold`, that route's answers wait for `let_go`."""
        p = self.page
        self.held = []
        if hold:
            p.route(hold, lambda route: self.held.append(route))
            self.addCleanup(p.unroute, hold)
        p.reload()
        p.wait_for_selector(ROW % "shop/text.py")
        self.until("MK.ui.files[MK.ui.sel].path === 'docs/arch.md'", "the first file in front")
        if not hold:
            self.until(SETTLED, "Review's own first answers")
            p.wait_for_timeout(300)

    def let_go(self):
        for route in self.held:
            self.answered(route.request.url, route.continue_)

    def answered(self, url, ask):
        """`ask`, and that answer IN the page while the button is still down: drawn, or held."""
        with self.page.expect_response(url, timeout=10000):
            ask()
        self.page.wait_for_timeout(250)

    def down_on(self, selector):
        p = self.page
        b = p.locator(selector).first.bounding_box()
        p.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
        p.mouse.down()
        self.addCleanup(p.mouse.up)

    def opened(self, why):
        self.page.mouse.up()
        self.until("MK.ui.files[MK.ui.sel].path === 'shop/text.py'", why, timeout_ms=3000)

    def test_1_a_file_clicked_as_the_impact_arrives_opens(self):
        self.fresh(hold="**/api/impact*")
        self.until("MK.ui.outlines['docs/arch.md']", "the outline")
        self.page.wait_for_timeout(200)
        self.assertTrue(self.held, "no impact was asked for")
        self.down_on(ROW % "shop/text.py")
        self.let_go()
        self.opened("the file pressed is the file opened")
        self.until("!document.getElementById('insp-ripple').disabled", "a symbol in the inspector")

    def test_2_a_file_clicked_during_a_refresh_opens(self):
        self.fresh()
        self.down_on(ROW % "shop/text.py")
        self.answered("**/api/live*", lambda: self.page.evaluate("void MK.refresh()"))
        self.opened("the file pressed is the file opened")

    def test_3_a_file_clicked_as_a_live_edit_lands_opens(self):
        self.fresh()
        self.down_on(ROW % "shop/text.py")
        self.answered("**/api/live*", lambda: self.page.evaluate("MK.deltaRefresh('shop/text.py')"))
        self.opened("the file pressed is the file opened")

    def test_4_a_hunk_menu_clicked_as_the_outline_arrives_opens(self):
        p = self.page
        self.fresh(hold="**/api/outline*")
        self.until("['docs/arch.md', 'shop/text.py'].every((f) => MK.ui.impact[f])", "both impacts")
        p.wait_for_timeout(200)
        self.assertTrue(self.held, "no outline was asked for")
        self.down_on("#diff section.hunk .hk-btn")
        self.let_go()
        p.mouse.up()
        p.wait_for_selector("#hk-menu [data-item='blame']", timeout=3000)
        self.press("Escape")

    def test_5_what_a_press_held_back_is_drawn_after_it(self):
        p = self.page
        for how, end in (("the button came up", p.mouse.up),
                         ("the window lost focus", lambda: p.evaluate("window.dispatchEvent(new Event('blur'))"))):
            with self.subTest(how):
                self.fresh()
                p.evaluate("window.__row = document.querySelector('#nav-list button')")
                self.down_on("#nav-count")                          # a press that opens nothing
                self.answered("**/api/live*", lambda: p.evaluate("void MK.refresh()"))
                self.assertTrue(p.evaluate("window.__row.isConnected"), "redrawn under the press")
                end()
                self.until("!window.__row.isConnected", "the refresh, once " + how, timeout_ms=3000)
                p.mouse.up()

    def test_6_the_diff_s_own_buttons_hold_while_the_session_s_files_arrive(self):
        p = self.page
        self.fresh()
        p.evaluate("MK.ui.focus = 'none-such'")
        self.addCleanup(p.evaluate, "MK.ui.focus = null")
        asked = "**/api/session?id=none-such"
        p.route(asked, lambda route: self.held.append(route))
        self.addCleanup(p.unroute, asked)
        p.evaluate("MK.refresh()")
        self.until("!!document.querySelector('#diff .rv-md-bar')", "the refreshed diff")
        self.assertEqual(1, len(self.held), "the session's files were not asked for")
        p.evaluate("window.__bar = document.querySelector('#diff .rv-md-bar')")
        self.down_on("#diff .rv-md-bar button")
        self.answered(asked, lambda: self.held.pop().fulfill(json={"files": []}))
        self.assertTrue(p.evaluate("window.__bar.isConnected"), "the bar was rebuilt under the press")
        p.mouse.up()
        self.until("(MK.ui.sessionPaths || {}).sid === 'none-such'", "the answer, once the button came up", timeout_ms=3000)


if __name__ == "__main__":
    unittest.main()
