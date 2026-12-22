"""IDE e2e — the accessible window (0.0.32 H5b, doc 114 §6.3). The unit half is `tests/test_h5b_accessible.py`.

  AX-6  axe-core (`_axe.gate`) runs on every screen and every sub-tab of it, on Review in all four themes, on the
        graph, with each modal dialog open, and at 320 px. Any WCAG 2.2 A/AA violation reds, and a PLANTED one
        reds through the same function.
  AX-2  the modal dialogs are DERIVED from the page (`[role=dialog][aria-modal=true]`): for each, Tab and Shift+Tab
        stay inside it, the page behind is inert (a body-level live region stays live), Esc returns focus to the
        opener. A modal over a modal: one Esc closes the top one only. The terminal chord does nothing under one.
  AX-3  at 1024 x 768, 320 x 640 and 320 x 256 (400 % zoom), every tab the wide window shows for a view (screen
        tabs, sub-tabs, side tabs, inspector tabs) is reachable: scrolled into view by its own scroller, it is the
        topmost element at its centre, inside the viewport, and focus plus Enter selects it.
  AX-5  the graph's "Nodes and edges" list holds exactly the elements Cytoscape drew; one tab stop, arrows move,
        Enter opens the same details a tap does.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import _axe
import _harness as H
import test_themes as T

WIDE = {"width": 1400, "height": 900}
NARROW = [(1024, 768), (320, 640), (320, 256)]


def build(base):
    """test_themes' repo and live session, plus an uncommitted change to slugify, a symbol with callers (the
    inspector then has a symbol, and its graph has nodes and edges to move through)."""
    repo = T.build(base)
    H._write(repo, "shop/text.py", H.SHOP["shop/text.py"].replace("title.lower().split()", "title.strip().lower().split()"))
    T.seed_session(repo)
    return repo


#: the views each screen offers, read from the page (the sub-tabs drawn for the screen in front)
SUBTABS = """() => [...document.querySelectorAll('#subtabs [data-view]')]
  .filter((b) => b.getClientRects().length).map((b) => b.dataset.view)"""

#: every tab drawn now (rendered, not under a [hidden] region), as a stable key
TABS_NOW = """() => [...document.querySelectorAll('[role="tab"]')]
  .filter((e) => e.getClientRects().length && !e.closest('[hidden]'))
  .map((e) => e.id ? '#' + e.id : e.closest('[id]').id + ' > ' + e.textContent.trim())"""

#: is the tab with this key reachable? (scrolled into view by its own scroller, topmost at its centre, in view)
REACH = """(key) => {
  const find = () => key.startsWith('#') ? document.getElementById(key.slice(1))
    : [...document.getElementById(key.split(' > ')[0]).querySelectorAll('[role="tab"]')]
        .find((e) => e.textContent.trim() === key.split(' > ').slice(1).join(' > '));
  const e = find();
  if (!e || !e.getClientRects().length) return 'not drawn';
  e.scrollIntoView({block: 'nearest', inline: 'nearest'});
  const r = e.getBoundingClientRect();
  if (r.width < 1 || r.height < 1) return 'no size';
  const x = Math.min(r.left + r.width / 2, innerWidth - 1), y = Math.min(r.top + r.height / 2, innerHeight - 1);
  if (r.right <= 0 || r.bottom <= 0 || r.left >= innerWidth || r.top >= innerHeight) return 'outside the viewport';
  const top = document.elementFromPoint(x, y);
  return top && (top === e || e.contains(top)) ? 'ok' : 'covered by ' + (top ? (top.id || top.className) : 'nothing');
}"""


def to_screen(flow, screen):
    """Bring a top screen to the front by its tab (`go` waits on a VIEW id, and Sessions is a screen whose first view
    is the timeline)."""
    flow.until("document.readyState === 'complete' && !!(window.MK && MK.VIEWS)", "the page's feature scripts")
    flow.page.click("#tab-%s" % screen)
    flow.until("document.getElementById('tab-%s').getAttribute('aria-selected') === 'true'" % screen, screen)


class AxeGateHoldsOnEverySurface(H.IdeFlow):
    FIXTURE = staticmethod(build)

    def settle(self):
        self.until("document.readyState === 'complete' && !!(window.MK && MK.VIEWS)", "the page")
        self.page.wait_for_timeout(300)

    def test_1_a_planted_violation_reds_through_the_gate(self):
        p = self.page
        self.go("review")
        self.settle()
        p.evaluate("""() => { const b = document.createElement('button'); b.id = 'h5b-plant';
                              document.getElementById('shell').append(b); }""")
        try:
            result = _axe.run(p)
            if result is None:
                _axe.gate(self, "plant")             # skips (or fails under MOKATA_REQUIRE_E2E) with the reason
            ids = [v["id"] for v in result["violations"]]
            self.assertIn("button-name", ids, "axe did not see a nameless button")
            with self.assertRaises(AssertionError):
                _axe.gate(self, "Review with a plant")
            self.assertTrue(_axe.problems({"passes": 0, "violations": [], "incomplete": []}, "nothing"),
                            "a run that checked nothing must red")
        finally:
            p.evaluate("() => document.getElementById('h5b-plant').remove()")

    def test_2_every_screen_and_every_view_of_it(self):
        p = self.page
        for screen in ("review", "sessions", "navigate"):
            to_screen(self, screen)
            self.settle()
            for view in p.evaluate(SUBTABS) or [screen]:
                if p.is_visible("#subtab-%s" % view):
                    p.click("#subtab-%s" % view)
                    self.until("MK.ui.mode === %r" % view, view)
                self.settle()
                _axe.gate(self, "%s / %s" % (screen, view))

    def test_3_review_in_all_four_themes(self):
        p = self.page
        self.go("review")
        p.wait_for_selector("#nav-list li", state="attached")
        for theme in ("dark", "light", "hc-dark", "hc-light"):
            p.evaluate("MK.theme.set(%r)" % theme)
            self.until("document.documentElement.dataset.theme === %r" % theme, theme)
            _axe.gate(self, "Review, %s theme" % theme)
        p.evaluate("MK.theme.set('dark')")

    def test_4_the_graph(self):
        draw_slugify(self)
        self.page.wait_for_selector("#g-list .g-row")
        _axe.gate(self, "the graph")

    def test_5_each_modal_dialog_open(self):
        p = self.page
        self.go("review")
        for opener, overlay, close in (("#qo-open", "#qo", "Escape"), ("#health-chip", "#hp", "Escape")):
            p.click(opener)
            p.wait_for_selector(overlay + ":not([hidden])")
            _axe.gate(self, overlay)
            self.press(close)
            p.wait_for_selector(overlay, state="hidden")
        p.focus("#tab-review")
        self.press("?")
        p.wait_for_selector("#keys-help:not([hidden])")
        _axe.gate(self, "#keys-help")
        self.press("Escape")
        p.wait_for_selector("#keys-help", state="hidden")

    def test_6_at_320_px(self):
        p = self.page
        p.set_viewport_size({"width": 320, "height": 640})
        try:
            for screen in ("review", "sessions", "navigate"):
                to_screen(self, screen)
                self.settle()
                _axe.gate(self, "%s at 320 px" % screen)
        finally:
            p.set_viewport_size(WIDE)


#: the <body> child each derived modal sits in, read from the page
MODALS = """() => [...document.querySelectorAll('[role="dialog"][aria-modal="true"]')].map((d) => {
  let o = d; while (o.parentElement && o.parentElement !== document.body) o = o.parentElement; return o.id; })"""
#: the state of the page behind the open modal `ov`
BEHIND = """(ov) => [...document.body.children].filter((c) => c.id !== ov)
  .map((c) => [c.id || c.tagName, c.inert, c.matches('[role="status"], [role="alert"], [aria-live]')])"""
INSIDE = "(ov) => !!document.activeElement && document.getElementById(ov).contains(document.activeElement)"


class DialogsHoldFocus(H.IdeFlow):
    FIXTURE = staticmethod(build)
    #: how a person opens each modal, keyed by its overlay. A modal the page gains without a row here reds.
    OPEN = {"keys-help": ("#tab-review", "?"), "hp": ("#health-chip", "Enter"), "qo": ("#qo-open", "Enter")}

    def open(self, ov):
        at, key = self.OPEN[ov]
        self.page.focus(at)
        self.press(key)
        self.page.wait_for_selector("#%s:not([hidden])" % ov)
        return at

    def test_1_the_modal_set_is_derived_and_every_one_has_an_opener_here(self):
        self.go("review")
        self.assertEqual(sorted(self.OPEN), sorted(self.page.evaluate(MODALS)))

    def test_2_tab_cycles_inside_the_page_behind_is_inert_and_esc_returns_focus(self):
        p = self.page
        self.go("review")
        for ov in sorted(self.OPEN):
            with self.subTest(ov):
                at = self.open(ov)
                behind = p.evaluate(BEHIND, ov)
                self.assertTrue(behind)
                self.assertEqual([], [b for b in behind if b[1] == b[2]],
                                 "every other <body> child is inert, and a body-level live region is not")
                n = p.evaluate("(ov) => document.getElementById(ov).querySelectorAll('button, input, a[href], "
                               "summary, select, textarea, [tabindex]').length", ov)
                for key in ["Tab"] * (n + 2) + ["Shift+Tab"] * (n + 2):
                    self.press(key)
                    self.assertTrue(p.evaluate(INSIDE, ov), "%s left %s" % (key, ov))
                self.press("Escape")
                p.wait_for_selector("#" + ov, state="hidden")
                self.assertEqual(at, "#" + p.evaluate("document.activeElement.id"), "focus did not come back")
                self.assertEqual([], [b for b in p.evaluate(BEHIND, ov) if b[1]], "inert stayed after the close")

    def test_3_a_click_that_lands_outside_is_pulled_back(self):
        p = self.page
        self.open("hp")
        p.evaluate("() => document.getElementById('qo-open').focus()")   # a script, not a person: still refused
        self.assertTrue(p.evaluate(INSIDE, "hp"))
        # A <body> child made AFTER the dialog opened (a menu, an overlay) was never made inert; the pull-back holds it.
        p.evaluate("() => { const b = document.createElement('button'); b.id = 'h5b-late'; b.textContent = 'late';"
                   " document.body.append(b); b.focus(); }")
        try:
            self.assertTrue(p.evaluate(INSIDE, "hp"), "focus stayed on a body child made after the dialog opened")
        finally:
            p.evaluate("() => document.getElementById('h5b-late').remove()")
        self.press("Escape")
        p.wait_for_selector("#hp", state="hidden")

    def test_4_a_modal_over_a_modal_one_escape_closes_the_top_one(self):
        p = self.page
        self.open("hp")
        self.press("Control+k")
        p.wait_for_selector("#qo:not([hidden])")
        self.assertTrue(p.evaluate("document.getElementById('hp').inert"), "the dialog below is inert")
        self.press("Escape")
        p.wait_for_selector("#qo", state="hidden")
        self.assertTrue(p.is_visible("#hp"), "one Escape closed both")
        self.assertTrue(p.evaluate(INSIDE, "hp"), "focus did not go back into the dialog below")
        self.press("Escape")
        p.wait_for_selector("#hp", state="hidden")
        self.assertEqual("health-chip", p.evaluate("document.activeElement.id"))

    def test_5_the_terminal_chord_does_nothing_under_a_modal(self):
        p = self.page
        self.open("hp")
        self.press("Control+Backquote")
        self.assertTrue(p.is_hidden("#term-drawer"), "the chord opened the terminal behind an open dialog")
        self.assertTrue(p.evaluate(INSIDE, "hp"))
        self.press("Escape")
        p.wait_for_selector("#hp", state="hidden")


class EveryTabIsReachableAtNarrowWidths(H.IdeFlow):
    FIXTURE = staticmethod(build)

    def mode_tabs(self):
        p = self.page
        p.set_viewport_size(WIDE)
        self.page.wait_for_timeout(150)
        return p.evaluate(TABS_NOW)

    def grade(self, where):
        p = self.page
        keys = self.mode_tabs()
        self.assertTrue(keys, "no tab drawn in %s" % where)
        bad = []
        for w, h in NARROW:
            p.set_viewport_size({"width": w, "height": h})
            p.wait_for_timeout(150)
            for key in keys:
                got = p.evaluate(REACH, key)
                if got != "ok":
                    bad.append("%s at %dx%d: %s %s" % (where, w, h, key, got))
        p.set_viewport_size(WIDE)
        return bad

    def test_1_every_view_of_every_screen(self):
        p = self.page
        bad = []
        self.go("review")
        p.wait_for_selector("#nav-list li", state="attached")
        p.locator("#nav-list li", has_text=".py").first.click()
        self.until("!document.getElementById('insp-ripple').disabled", "a symbol in the inspector")
        for screen in ("review", "sessions", "navigate"):
            to_screen(self, screen)
            for view in p.evaluate(SUBTABS) or [screen]:
                if p.is_visible("#subtab-%s" % view):
                    p.click("#subtab-%s" % view)
                    self.until("MK.ui.mode === %r" % view, view)
                bad += self.grade("%s / %s" % (screen, view))
        self.assertEqual([], bad)

    def test_2_at_320_px_the_keyboard_reaches_and_selects_each_screen(self):
        p = self.page
        p.set_viewport_size({"width": 320, "height": 640})
        try:
            for screen in ("sessions", "navigate", "review"):
                p.focus("#tab-%s" % screen)
                self.press("Enter")
                self.until("document.getElementById('tab-%s').getAttribute('aria-selected') === 'true'" % screen,
                           screen)
                self.assertEqual("ok", p.evaluate(REACH, "#tab-%s" % screen))
        finally:
            p.set_viewport_size(WIDE)

    def test_3_the_inspector_tabs_select_by_keyboard_at_320_px(self):
        p = self.page
        self.go("review")
        p.set_viewport_size({"width": 320, "height": 640})
        try:
            p.focus("#itab-history")
            self.press("Enter")
            self.until("document.getElementById('itab-history').getAttribute('aria-selected') === 'true'", "History")
            self.assertTrue(p.is_visible("#ipane-history"))
            p.focus("#itab-impact")
            self.press("Enter")
            self.until("document.getElementById('itab-impact').getAttribute('aria-selected') === 'true'", "Impact")
        finally:
            p.set_viewport_size(WIDE)

    def test_4_at_320_px_a_person_scrolls_the_page_to_the_inspector(self):
        """focus() and scrollIntoView scroll even a page that hides its overflow, so tests 1-3 cannot tell a page a
        person can scroll from one only a script can. The wheel, over the top bar (which scrolls only sideways),
        must move the page itself until the inspector is on screen."""
        p = self.page
        self.go("review")
        p.set_viewport_size({"width": 320, "height": 640})
        try:
            p.evaluate("() => window.scrollTo(0, 0)")
            p.mouse.move(160, 8)
            for _ in range(40):
                if p.evaluate("() => document.querySelector('.right').getBoundingClientRect().top < innerHeight - 40"):
                    break
                p.mouse.wheel(0, 400)
                p.wait_for_timeout(50)
            self.assertGreater(p.evaluate("() => window.scrollY"), 0, "the wheel did not move the page")
            self.assertTrue(p.evaluate("() => document.querySelector('.right').getBoundingClientRect().top < innerHeight"),
                            "the wheel never brought the inspector on screen")
        finally:
            p.evaluate("() => window.scrollTo(0, 0)")
            p.set_viewport_size(WIDE)


class FocusSurvivesARedraw(H.IdeFlow):
    """The Code inspector rebuilds its tabs and kind pills when an answer lands. A keyboard user on one of them stays
    on it (the focus-ring audit in test_themes caught focus dropping to <body> mid-probe, Firefox, 2 of 9 runs)."""
    FIXTURE = staticmethod(build)

    def test_1_a_tab_and_a_kind_keep_focus_across_the_rebuild(self):
        p = self.page
        self.open_file("shop/text.py")
        p.wait_for_selector("#rtab-impact-group")
        for sel in ("#rtab-impact-group", "#ref-kinds [data-kind='callees']", "#rtab-refs-group"):
            p.wait_for_selector(sel)
            p.focus(sel)
            self.press("Enter")   # pickGroup / the kind's click: renderTabs, now and again when the answer lands
            self.until("(() => { const a = document.activeElement; return !!a && a.matches(%r) && a.isConnected; })()"
                       % sel, "focus on %s after the rebuild" % sel)
            p.wait_for_timeout(300)   # the answer's own rebuild, which is the one that dropped focus
            self.assertTrue(p.evaluate("(s) => document.activeElement.matches(s)", sel),
                            "focus left %s when the answer landed (on %s)" % (sel, p.evaluate(
                                "document.activeElement.id || document.activeElement.tagName")))

    def test_2_delete_closes_the_focused_file_tab_and_focus_moves_to_a_neighbour(self):
        """A file tab is ONE control (axe nested-interactive), so its × is pointer-only; Delete is the key."""
        p = self.page
        self.open_file("shop/orders.py")
        self.open_file("shop/text.py")
        n = p.locator("#tabstrip .tab").count()
        self.assertGreaterEqual(n, 2)
        self.assertEqual(0, p.locator("#tabstrip .tab button").count(), "a control inside a tab")
        p.focus("#tabstrip .tab.active")
        self.press("Delete")
        self.until("document.querySelectorAll('#tabstrip .tab').length === %d" % (n - 1), "one tab fewer")
        self.until("!!document.activeElement.closest('#tabstrip [role=\"tab\"]')", "focus on a neighbour tab")


#: the ids Cytoscape drew, and the ids the list holds
DRAWN = "() => MK.graph.cy.elements().map((e) => e.id()).sort()"
LISTED = "() => [...document.querySelectorAll('#g-list .g-row')].map((b) => b.dataset.gid).sort()"
ACTIVE = "() => document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.gid : null"


DRAWN_SLUGIFY = ("() => !document.getElementById('view-graph').hidden && !!(MK.graph.cy && "
                 "MK.graph.cy.nodes().length > 1 && MK.graph.cy.edges().length)")


def draw_slugify(flow):
    """The graph of `slugify` (two callers, so nodes AND edges), opened by the call Expand graph makes
    (`MK.openGraph("ripple", symbol)`, app.js). Not by the button: it waits on the inspector's impact answer, which
    took over 20 s under load (Firefox, whole suite); what these tests grade is the list, not the inspector."""
    p = flow.page
    if p.evaluate(DRAWN_SLUGIFY):
        return
    flow.until("document.readyState === 'complete' && !!(window.MK && MK.openGraph)", "the graph script")
    p.evaluate("MK.openGraph('ripple', 'slugify')")
    flow.until(DRAWN_SLUGIFY, "slugify's graph")


class TheGraphIsAKeyboardList(H.IdeFlow):
    FIXTURE = staticmethod(build)

    def test_1_the_list_holds_exactly_what_the_picture_draws(self):
        p = self.page
        draw_slugify(self)
        p.wait_for_selector("#g-list .g-row")
        self.assertEqual(p.evaluate(DRAWN), p.evaluate(LISTED))
        self.assertEqual(1, p.locator("#g-list .g-row[tabindex='0']").count(), "one tab stop")

    def test_2_arrows_move_home_end_jump_and_enter_opens_the_details(self):
        p = self.page
        draw_slugify(self)
        rows = p.evaluate(LISTED)
        self.assertGreater(len(rows), 2, "the fixture graph is too small to move in")
        p.focus("#g-list .g-row[tabindex='0']")
        first = p.evaluate(ACTIVE)
        self.press("ArrowDown")
        second = p.evaluate(ACTIVE)
        self.assertNotEqual(first, second)
        self.assertEqual(1, p.locator("#g-list .g-row[tabindex='0']").count())
        self.press("End")
        self.press("Home")
        self.assertEqual(first, p.evaluate(ACTIVE))
        self.press("Enter")
        p.wait_for_selector("#g-sel:not([hidden])")
        self.assertIn("Open in Code", p.text_content("#g-sel"))
        self.assertEqual(first, p.evaluate(ACTIVE), "Enter kept the keyboard on the row")

    def test_3_an_edge_row_opens_the_edge_details(self):
        p = self.page
        draw_slugify(self)
        edge = p.evaluate("() => (MK.graph.cy.edges()[0] || {id: () => null}).id()")
        self.assertTrue(edge, "the fixture graph draws an edge")
        p.focus("#g-list .g-row[data-gid=%s]" % _q(edge))
        self.press("Enter")
        self.until("document.getElementById('g-sel').textContent.includes('site:')", "the edge's details")


def _q(s):
    return '"%s"' % s.replace("\\", "\\\\").replace('"', '\\"')
