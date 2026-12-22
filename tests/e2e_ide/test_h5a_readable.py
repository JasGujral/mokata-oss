"""IDE e2e — the readable window (0.0.32 H5a): one primary action, the proof sentence, a badge that
means something.

  A5  exactly ONE filled button in Review and in Sessions (a session picked), NONE in Proof. "Filled"
      is read from the browser's COMPUTED style, not a class: a visible button whose background is
      opaque and differs from its parent's paint. Pressed / selected toggles (aria-pressed /
      aria-selected / aria-checked = true) are a state, not an action, and are not counted.
  A6  above the diff, one line: "N of M acceptance criteria proven · K untested · gates …", each part
      a link that opens its detail (Proof); with no spec it says so, never a number.
  A7  the health badge never changes on load without a cause: every value it showed from the first
      paint is recorded, and once the first settled answer is in, a SECOND server answer (asked by
      the test, an event it controls) must give the same number. Its label names what it counts.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import unittest

import _harness as H
import test_themes as T

#: the filled buttons visible on the current screen (computed paint, toggles excluded)
FILLED = r"""
(() => {
  const opaque = (c) => { const m = /rgba?\(([^)]+)\)/.exec(c); if (!m) return false;
    const p = m[1].split(/[ ,/]+/).filter(Boolean); return p.length < 4 || parseFloat(p[3]) >= 0.99; };
  const paint = (e) => { for (let n = e; n; n = n.parentElement) { const c = getComputedStyle(n).backgroundColor;
    if (opaque(c)) return c; } return getComputedStyle(document.body).backgroundColor; };
  const out = [];
  for (const b of document.querySelectorAll('button, [role=button], summary')) {
    if (!b.getClientRects().length || b.closest('[hidden]') || getComputedStyle(b).visibility === 'hidden') continue;
    if (['aria-pressed', 'aria-selected', 'aria-checked', 'aria-current'].some((a) => b.getAttribute(a) === 'true')) continue;
    const bg = getComputedStyle(b).backgroundColor;
    if (!opaque(bg)) continue;
    if (bg === paint(b.parentElement)) continue;
    out.push((b.id ? '#' + b.id : b.className) + ' ' + (b.textContent || '').trim().slice(0, 30));
  }
  return out;
})()
"""


def build(base):
    repo = T.build(base)
    T.seed_session(repo)
    return repo


class OnePrimaryActionAndAProofSentence(H.IdeFlow):
    FIXTURE = staticmethod(build)

    def filled(self):
        self.page.mouse.move(0, 0)              # a hover is not a fill
        return self.page.evaluate(FILLED)

    def test_1_review_has_one_filled_button_explain_changes(self):
        p = self.page
        self.go("review")
        p.wait_for_selector("#nav-list li", state="attached")
        self.until("!document.getElementById('explain-changes').hidden", "Explain changes")
        for theme in ("dark", "light", "hc-dark", "hc-light"):
            p.evaluate("MK.theme.set(%r)" % theme)
            self.until("document.documentElement.dataset.theme === %r" % theme, theme)
            got = self.filled()
            self.assertEqual(1, len(got), "%s: %s" % (theme, got))
            self.assertIn("#explain-changes", got[0])
        p.evaluate("MK.theme.set('dark')")

    def test_2_the_view_options_are_one_quiet_control(self):
        p = self.page
        self.assertEqual(1, p.locator("#view-review .bar .dv-tools").count())
        self.assertFalse(p.is_visible(".dv-tools [data-mode='split']"), "the options sit behind View")
        self.view_options()
        self.assertTrue(p.is_visible(".dv-tools [data-mode='split']"))
        self.assertEqual(1, len(self.filled()), "opening View adds no filled button")
        p.focus(".dv-tools [data-mode='unified']")
        self.press("Escape")
        self.until("!document.querySelector('.dv-tools').open", "Escape closes View")
        self.assertEqual("dv-view", p.evaluate("document.activeElement.className").split()[-1])

    def test_3_the_proof_sentence_sits_above_the_diff_and_each_part_links(self):
        p = self.page
        self.go("review")
        self.until("document.getElementById('proof-line').dataset.state === 'sentence'", "the proof sentence")
        text = " ".join(p.text_content("#proof-line").split())
        self.assertRegex(text, r"^\d+ of \d+ acceptance criteria proven · \d+ untested · gates (passed|failed|not run)$")
        self.assertIn("of 1 acceptance criteria proven", text)        # the seeded spec has one AC
        line = p.evaluate("document.getElementById('proof-line').getBoundingClientRect().top")
        diff = p.evaluate("document.getElementById('review-scroll').getBoundingClientRect().top")
        self.assertLess(line, diff, "the line is above the diff")
        parts = p.evaluate("[...document.querySelectorAll('#proof-line a')].map(a => a.dataset.part)")
        self.assertEqual(["proven", "untested", "gates"], parts)
        for part in parts:
            self.go("review")
            self.until("document.getElementById('proof-line').dataset.state === 'sentence'", "the line again")
            p.click("#proof-line a[data-part=%s]" % part)
            self.until("MK.ui.mode === 'proof'", "%s opens Proof" % part)

    def test_4_proof_leads_with_the_sentence_and_has_no_filled_button(self):
        p = self.page
        self.go("proof")
        p.wait_for_selector("#view-proof .pf-line[data-state]")
        self.until("document.querySelector('#view-proof .pf-line').dataset.state !== 'loading'", "the sentence")
        self.assertFalse(p.evaluate("document.querySelector('#view-proof .pf-details').open"),
                         "the chips are one click away, behind Details")
        self.assertEqual([], self.filled())

    def test_5_sessions_has_one_filled_button_review_changes(self):
        p = self.page
        p.click("#tab-sessions")
        row = p.locator("#s1-rows li", has_text=T.SID[:8]).first
        row.wait_for()
        row.click()
        p.wait_for_selector("#s1-box:not([hidden])")
        got = self.filled()
        self.assertEqual(1, len(got), got)
        self.assertIn("#s1-review", got[0])

    def test_6_the_session_header_leads_with_one_sentence(self):
        """RD-6, second half: one plain sentence under the title; the row of facts behind Details."""
        p = self.page
        p.click("#tab-sessions")
        row = p.locator("#s1-rows li", has_text=T.SID[:8]).first
        row.wait_for()
        row.click()
        self.until("/changed/.test(document.getElementById('s1-line').textContent)", "the sentence with its files")
        line = " ".join(p.text_content("#s1-line").split())
        self.assertRegex(line, r"^(Running|Ended|Inactive|Ran|A session)\b[^·]*\. It changed (no files|\d+ files?)[^·]*\.$")
        self.assertFalse(p.evaluate("document.querySelector('.s1-details').open"), "the facts are behind Details")
        self.assertFalse(p.is_visible("#s1-meta"))

    def test_7_proof_and_code_use_the_width_they_have(self):
        """RD-10: the Proof trace box is as tall as the trace it draws (a one-row trace is not a
        560 px box with one row at the top), and Code's inspector holds no paragraph of instructions
        where results will go."""
        p = self.page
        p.set_viewport_size({"width": 1440, "height": 900})
        self.go("proof")
        p.wait_for_selector("#view-proof .pf-flow svg")
        box, drawn = p.evaluate("(() => { const f = document.querySelector('#view-proof .pf-flow');"
                                " return [f.clientHeight, f.querySelector('svg').getBoundingClientRect().height]; })()")
        self.assertLessEqual(box, drawn + 24, "the trace box is %spx for a %spx trace" % (box, drawn))
        self.go("navigate")
        p.wait_for_selector("#insp-nav:not([hidden])")
        words = p.evaluate("Math.max(0, ...[...document.querySelectorAll('#insp-nav p')]"
                           ".filter((e) => e.getClientRects().length)"
                           ".map((e) => e.textContent.trim().split(/\\s+/).length))")
        self.assertLessEqual(words, 20, "the inspector shows a paragraph of %d words" % words)
        p.set_viewport_size({"width": 1400, "height": 900})      # the harness default


class TheHealthBadgeIsStableAndSaysWhatItCounts(H.IdeFlow):
    FIXTURE = "shop"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.no_browser:
            return
        # every value the badge shows, from the first paint (installed before any page script)
        cls.page.add_init_script("""
          window.__badge = [];
          new MutationObserver(() => {
            const b = document.getElementById('health-chip');
            if (b) { const v = b.textContent.replace(/\\s+/g, ' ').trim(); if (window.__badge[window.__badge.length - 1] !== v) window.__badge.push(v); }
          }).observe(document, { subtree: true, childList: true, characterData: true, attributes: true });
        """)
        cls.page.reload()

    def test_1_the_number_never_moves_without_a_cause(self):
        p = self.page
        self.until("['ok', 'fix'].includes(document.getElementById('health-chip').dataset.state)", "a settled answer")
        settled = p.text_content("#health-chip").split()
        # a second server answer, asked by the test — the only cause on this page
        again = p.evaluate("MK.api('/api/health').then((r) => MK.jobs && r.checking && r.pending"
                           " ? MK.jobs.follow(r.pending, '/api/health') : r)")
        self.assertFalse(again.get("checking"), again)
        numbers = [v for v in p.evaluate("window.__badge") if any(ch.isdigit() for ch in v)]
        self.assertLessEqual(len(set(numbers)), 1, "the badge showed more than one number: %s" % numbers)
        n = again.get("problems") or 0
        if n:
            self.assertEqual([str(n), "to", "fix"], settled)
        else:
            self.assertEqual(["Health"], settled, "zero shows no number")

    def test_2_its_label_names_what_it_counts(self):
        label = self.page.text_content("#health-label")
        self.assertIn(label, ("Health", "to fix", "Get started"), label)
        tip = self.page.get_attribute("#health-chip", "title")
        self.assertTrue(tip, "the tooltip says what the number is")


class AnOpenTabShowsItsFile(H.IdeFlow):
    """RD-11: Code never shows "Open a file…" under an open file's tab. The way in that did: a saved
    view restored onto another screen (Sessions), then Code — nothing had opened the active tab's file."""
    FIXTURE = "shop"

    def test_1_code_reached_after_a_restore_shows_the_active_tab(self):
        p = self.page
        self.open_file("shop/text.py")
        self.until("!!(MK.ui && MK.ui.restored)", "the first restore")
        p.evaluate("MK.setMode('sessions')")
        screen = p.evaluate("document.body.dataset.mode")
        self.assertNotEqual("navigate", screen)
        p.evaluate("MK.saveView()")
        for _ in range(200):                       # the save is debounced (500 ms)
            if p.evaluate("MK.api('/api/workspace').then(w => w.mode)") == screen:
                break
            p.wait_for_timeout(50)
        else:
            self.fail("the server never held the saved screen")
        p.evaluate(H.FORGET_VIEW_STATE_JS)
        p.reload()
        self.until("!!(window.MK && MK.ui && MK.ui.restored)", "the saved view to be restored")
        self.assertEqual(screen, p.evaluate("document.body.dataset.mode"))
        name = p.text_content(".tabs-list .tab.active .tab-name")
        self.assertTrue(name, "a tab is active after the restore")
        p.evaluate("MK.setMode('navigate')")
        self.until("document.getElementById('code-empty').hidden && "
                   "document.querySelectorAll('#code .cl').length > 0", "the active tab's file in Code")
        self.assertEqual(name, p.evaluate("MK.nav.path.split('/').pop()"))


if __name__ == "__main__":
    unittest.main()
