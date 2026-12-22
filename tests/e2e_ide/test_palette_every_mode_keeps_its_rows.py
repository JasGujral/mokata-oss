"""IDE e2e — every palette mode keeps the rows it drew (0.0.32 FR, `FRESH-HAS-SIDE-EFFECTS`).

At the 0.0.31 cut the palette's `fresh()` cleared the result box a second time after the `>` list's
local rows were drawn, so every two-word command query wiped its own command rows; X1's e2e looked
only at the router's rows and stayed green. This flow asks EVERY mode (the list is read from the
page, `MK.palette.MODES`, so a new mode without a query here is a red) a one-word and a two-word
query and holds the answer to the contract:

* F1 the page finished answering (`#qo-results[data-settled]` is the query) and every node it added
  to the list since the ask is still there; the box was claimed (`data-q` written) exactly once.
* F4 a query superseded while its answer is in flight never draws, clears or claims.
* F5 a refresh of the query already shown keeps the picked row — even a row of the router's section,
  drawn after the local rows.

"Answered" is a state the page sets (`data-settled`), never a sleep; the late answer of F4 is held
behind a promise the test releases.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import json
import unittest

import _harness as H

#: mode -> (one-word query, two-word query, a row text the one-word answer must hold)
QUERIES = {
    "files": ("orders", "shop orders", "orders.py"),
    "workspace": ("#slugify", "#title slug", "slugify"),
    "symbol": ("@slugify", "@title slug", "slugify"),
    "line": (":2", ":2 3", "Go to line 2"),
    "command": (">palette", ">go symbol", "Palette"),
    "slash": ("/spec", "/spec tests", "/mokata:spec"),
}


class EveryModeKeepsItsRows(H.IdeFlow):
    FIXTURE = "shop"

    # -- helpers ---------------------------------------------------------------------------------

    def ready(self):
        p = self.page
        if getattr(type(self), "_ready", False):
            return
        self.open_file("shop/text.py")                    # `@` and `:` answer about this file
        self.until("!!(MK.nav && MK.nav.path === 'shop/text.py' && MK.nav.outline)", "the file's outline")
        # the symbol index built: no `whenSymbols` re-run may start a second run mid-assertion
        for _ in range(200):
            st = p.evaluate("MK.api('/api/quickopen', { q: '@slugify', changed: [] })"
                            ".then((r) => r && r.symbols_state)")
            if st != "building":
                break
            p.wait_for_timeout(250)
        self.assertNotEqual("building", st, "the symbol index never finished")
        p.evaluate("""(() => {
            window.__fr = { writes: [], added: [] };
            const box = document.getElementById('qo-results');
            new MutationObserver((recs) => { for (const r of recs) {
              if (r.type === 'attributes' && r.attributeName === 'data-q') window.__fr.writes.push(box.dataset.q);
              for (const n of r.addedNodes) window.__fr.added.push(n);
            } }).observe(box, { childList: true, subtree: true, attributes: true, attributeFilter: ['data-q'] });
          })()""")
        type(self)._ready = True

    def ask(self, q):
        """Ask `q` the way the palette's openers do (`MK.openPalette`: no debounce), and wait until
        the page has finished answering it. Returns the nodes-still-there verdict."""
        p = self.page
        p.evaluate("""(q) => { window.__fr.writes = []; window.__fr.added = [];
            document.getElementById('qo-results').removeAttribute('data-settled');
            MK.openPalette(q); }""", q)
        self.until("document.getElementById('qo-results').dataset.settled === %s" % json.dumps(q),
                   "the answer to %r" % q)
        return p.evaluate("""(() => {
            const box = document.getElementById('qo-results');
            return { writes: window.__fr.writes.slice(),
                     lost: window.__fr.added.filter((n) => !n.isConnected).length,
                     added: window.__fr.added.length,
                     rows: [...box.querySelectorAll('.qo-row')].map((r) => r.textContent),
                     secs: [...box.querySelectorAll('.qo-sec h2')].map((h) => h.textContent),
                     text: box.textContent };
          })()""")

    def tearDown(self):
        if getattr(self, "page", None) is not None and not self.no_browser:
            self.page.evaluate("(() => { const q = document.getElementById('qo');"
                               " if (q && !q.hidden) document.getElementById('qo-input')"
                               ".dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); })()")
        super().tearDown()

    # -- F1 --------------------------------------------------------------------------------------

    def test_1_the_mode_list_is_the_pages(self):
        self.ready()
        modes = self.page.evaluate("MK.palette.MODES")
        self.assertEqual(sorted(QUERIES), sorted(modes), "a palette mode this flow does not ask")

    def check(self, q, must=None):
        got = self.ask(q)
        self.assertEqual([q], got["writes"], "%r: the box was claimed %r" % (q, got["writes"]))
        self.assertEqual(0, got["lost"], "%r: %d of the %d nodes it drew were wiped: %r"
                         % (q, got["lost"], got["added"], got))
        self.assertTrue(got["text"].strip(), "%r: an empty answer" % q)
        if must:
            self.assertTrue(any(must in r for r in got["rows"]), "%r: no row with %r: %r" % (q, must, got["rows"]))
        return got

    def test_2_every_mode_one_word(self):
        self.ready()
        for mode, (one, _two, must) in sorted(QUERIES.items()):
            with self.subTest(mode=mode):
                self.check(one, must)

    def test_3_every_mode_two_words(self):
        self.ready()
        for mode, (_one, two, _must) in sorted(QUERIES.items()):
            with self.subTest(mode=mode):
                self.check(two)

    def test_4_two_word_commands_keep_the_local_rows_beside_the_routers(self):
        """The 0.0.31 instance, named: the local `Commands` rows AND the router's section."""
        self.ready()
        got = self.check(">go symbol", "Go to symbol")
        self.assertIn("Commands", got["secs"], got)
        self.assertTrue({"Suggested", "Nearest"} & set(got["secs"]), got)

    # -- F4 --------------------------------------------------------------------------------------

    def test_5_a_superseded_query_never_draws(self):
        self.ready()
        p = self.page
        p.evaluate("""(() => {
            const api = MK.api; window.__held = null; window.__lateDone = false;
            MK.api = (path, body, ...rest) => {
              const r = api(path, body, ...rest);
              if (String(path).startsWith('/api/quickopen') && body && body.q === 'text') {
                let release; const gate = new Promise((res) => { release = res; });
                window.__held = release;
                const late = gate.then(() => r);
                late.finally(() => setTimeout(() => { window.__lateDone = true; }, 0));
                return late;
              }
              return r;
            };
            window.__unwrap = () => { MK.api = api; };
          })()""")
        try:
            p.evaluate("MK.openPalette('text')")
            self.until("typeof window.__held === 'function'", "the first query held in flight")
            self.check("orders", "orders.py")
            p.evaluate("window.__fr.writes = []; window.__fr.added = []; window.__held()")
            self.until("window.__lateDone === true", "the late answer handled")
            after = p.evaluate("""(() => { const box = document.getElementById('qo-results');
                return { q: box.dataset.q, settled: box.dataset.settled, writes: window.__fr.writes.slice(),
                         lost: window.__fr.added.filter((n) => !n.isConnected).length,
                         added: window.__fr.added.length,
                         rows: [...box.querySelectorAll('.qo-row')].map((r) => r.textContent) }; })()""")
        finally:
            p.evaluate("window.__unwrap && window.__unwrap()")
        self.assertEqual("orders", after["q"], after)
        self.assertEqual("orders", after["settled"], "the superseded run marked itself answered: %r" % after)
        self.assertEqual([], after["writes"], "the superseded answer claimed the box: %r" % after)
        self.assertEqual(0, after["added"], "the superseded answer drew: %r" % after)
        self.assertFalse(any("text.py" in r for r in after["rows"]), after)

    # -- F5 --------------------------------------------------------------------------------------

    def test_6_a_refresh_keeps_the_picked_row_even_a_routers_row(self):
        self.ready()
        p = self.page
        got = self.check(">go symbol")
        n = len(got["rows"])
        self.assertGreaterEqual(n, 2, got)
        for _ in range(n - 1):                          # the LAST row: the router's section
            self.press("ArrowDown")
        picked = p.evaluate("document.querySelector('#qo-results .qo-row.active').textContent")
        self.assertEqual(got["rows"][-1], picked)
        self.ask(">go symbol")                          # the same query, asked again
        now = p.evaluate("(document.querySelector('#qo-results .qo-row.active') || {}).textContent")
        self.assertEqual(picked, now, "the refresh dropped the picked row")


if __name__ == "__main__":
    unittest.main()
