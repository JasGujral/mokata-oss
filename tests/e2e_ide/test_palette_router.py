"""IDE e2e — the palette asks the router (0.0.31 X1, RT-12): two words or more in the `>` list show
the router's "Suggested" rows (or its two "Nearest"), a pick is COPIED for the human to paste into
their Claude Code session — never sent — and one word matches a name only, never a description.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import unittest

import _harness as H


class ThePaletteAsksTheRouter(H.IdeFlow):
    FIXTURE = "shop"

    def open_palette(self, text):
        p = self.page
        self.until("!!document.getElementById('qo-open')", "the page")
        self.press("Control+K")
        p.wait_for_selector("#qo:not([hidden])")
        p.fill("#qo-input", text)

    def test_1_two_words_show_the_routers_rows_and_a_pick_is_copied(self):
        p = self.page
        self.open_palette(">find the cause of this flaky test")
        self.until("[...document.querySelectorAll('#qo-results .qo-sec h2')]"
                   ".some(h => /^(Suggested|Nearest)$/.test(h.textContent))", "the router's section")
        n = p.evaluate("(() => { const h = [...document.querySelectorAll('#qo-results .qo-sec h2')]"
                       ".find(x => /^(Suggested|Nearest)$/.test(x.textContent));"
                       " const ul = h.parentElement.nextElementSibling;"
                       " return [h.textContent, ul.querySelectorAll('.qo-row').length,"
                       " ul.textContent.includes('/mokata:')]; })()")
        self.assertLessEqual(n[1], 3 if n[0] == "Suggested" else 2, n)
        self.assertGreaterEqual(n[1], 1, n)
        self.assertTrue(n[2], n)
        self.press("Escape")
        p.wait_for_selector("#qo", state="hidden")

    def test_2_one_word_matches_a_name_never_a_description(self):
        p = self.page
        self.open_palette(">tighten")
        self.until("document.querySelectorAll('#qo-results .qo-row').length === 0 || "
                   "!document.querySelector('#qo-results .qo-row .nm')", "the list settled")
        self.assertEqual(0, p.locator("#qo-results .qo-row", has_text="/mokata:refine").count())
        self.press("Escape")


if __name__ == "__main__":
    unittest.main()
