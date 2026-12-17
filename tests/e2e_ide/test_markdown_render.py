"""IDE e2e — Markdown renders (0.0.31 S4 part a, IDE-MARKDOWN-RENDER + MERMAID-SANDBOX-NO-ISOLATION),
driven the way a person meets it: a `.md` opens rendered (headings, a table, highlighted code, a
Mermaid diagram), at a line it opens as source, a Source/Rendered toggle, relative links that stay in
the repo, Ctrl+F in the rendered view, the plan's acceptance criteria rendered the same way, and a
hostile document that runs nothing and fetches nothing through every surface that renders Markdown.

The Mermaid frame is opaque (`sandbox="allow-scripts"`): the page cannot reach into it, a message
from anything but the frame is ignored, and when the frame cannot draw (its scripts refused by a
planted CSP) the diagram stays as its source — nothing widens the sandbox to "help".

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import os
import subprocess
import sys
import textwrap
import unittest

import _harness as H

RUN = "a" * 32

#: Every served script that hands text to `MK.render` (derived by
#: `tests/test_s4_ide_markdown_one_door.py` from the served corpus) -> the surfaces this flow
#: drives the hostile corpus through (M6). A new caller with no hostile run reds there.
SURFACES = {
    "features/review.js": ["the Code view's rendered file", "a changed file's rendered diff"],
    "plan.js": ["the approved approach", "an acceptance criterion"],
}

ALPHA = textwrap.dedent("""\
    # Alpha

    Find me: zebra-needle.

    | col | val |
    |-----|-----|
    | one | 1   |

    ```python
    def f():
        return 1
    ```

    - [to b](../b.md#h)
    - [outside](../../../x.md)
    - [web](https://example.com/)
    - [js](javascript:window.__pwned=9)
    - [data](data:text/html,x)
    - [file](file:///etc/passwd)
    - [proto](//x.example/y)

    ```mermaid
    graph TD
      start --> finish
    ```
    """)

HOSTILE = textwrap.dedent("""\
    # Hostile

    <script>window.__pwned = 1</script>
    <img src=x onerror="window.__pwned = 2">

    [evil](javascript:window.__pwned=3) [evil2](JAVASCRIPT:window.__pwned=4)
    [evil3](<javascript:window.__pwned=5>) [evil4](data:text/html,<script>parent.__pwned=6</script>)

    ![remote](https://e.example/x.png) ![local](../img.png) ![proto](//x.example/i.png)

    <iframe src="javascript:window.__pwned=7"></iframe>

    plain www.e.example/linkified
    """)

TABLE_AC = "a slug table holds:\n\n| title | slug |\n|-------|------|\n| A B   | a-b  |\n"

PLANT = textwrap.dedent("""\
    import sys
    sys.path[:0] = [sys.argv[2], sys.argv[3]]
    root, run, hostile, table = sys.argv[1], sys.argv[4], sys.argv[5], sys.argv[6]
    from _plan import commit_planned
    from mokata.engine.spec import AcceptanceCriterion, Spec
    from mokata.govern.resume import PipelineCheckpoint
    from mokata.session_state import scoped_store
    from mokata.state import StateStore
    from mokata.tdd_state import state_dir
    st = scoped_store(StateStore(state_dir(root)), run)
    PipelineCheckpoint(st, run).ensure_registered()
    st.write("approved_approach", {"topic": "slugs", "approach": {"name": "Slug from title",
             "summary": hostile, "pros": [], "cons": [], "targets": [], "decisions": []},
             "answered_questions": [], "approver": "jas", "approved_at": "2026-12-01T09:00:00+00:00",
             "domains": []})
    commit_planned(st, Spec("slugs", [AcceptanceCriterion("AC-1", table),
                                      AcceptanceCriterion("AC-2", hostile)]), version=1, run_id=run)
    """)


def build(base):
    repo = H.make_repo("shop", base)
    H._write(repo, "docs/a.md", ALPHA)
    H._write(repo, "b.md", "# Bee\n\ntext of b\n\n## H\n\nthe h section\n")
    H._write(repo, "docs/long.md", "".join("line %d of the long file\n\n" % n for n in range(1, 61)))
    H._write(repo, "hostile.md", "# Hostile\n\nclean for now\n")
    H._git(repo, "add", "-A")
    H._git(repo, "commit", "-q", "-m", "docs")
    H._write(repo, "hostile.md", HOSTILE)           # a CHANGED file: Review renders its diff
    tests_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    subprocess.run([sys.executable, "-c", PLANT, repo, tests_dir, H.SRC, RUN, HOSTILE, TABLE_AC],
                   check=True, env=H._env(), stdin=subprocess.DEVNULL)
    return repo


CSP_NOISE = ("Content Security Policy", "Content-Security-Policy")


class MarkdownRenders(H.IdeFlow):
    FIXTURE = staticmethod(build)

    # ------------------------------------------------------------------ helpers
    def rendered(self):
        return self.page.evaluate(
            "(() => { const p = document.getElementById('rv-md-preview');"
            " return !!p && !p.hidden && document.getElementById('code').hidden; })()")

    def open_rendered(self, path):
        self.open_file(path)
        self.until("(() => { const p = document.getElementById('rv-md-preview');"
                   " return !!p && !p.hidden && p.dataset.path === %r && !!p.querySelector('.mk-block'); })()" % path,
                   "%s to show rendered" % path)

    # ------------------------------------------------------------------ steps
    def test_01_B2_M10_the_first_load_fetches_no_renderer(self):
        p = self.page
        self.until("document.readyState === 'complete' && !!(window.MK && MK.render)", "the page")
        ms = p.evaluate("(() => { const n = performance.getEntriesByType('navigation')[0];"
                        " return n ? Math.round(n.loadEventEnd - n.startTime) : -1; })()")
        print("\n[B2] %s first load: %s ms" % (H.BROWSER, ms))
        urls = [u for _m, u in self.requests]
        self.assertEqual([], [u for u in urls if "/static/vendor/" in u or "mermaid" in u])

    def test_02_M1_a_markdown_file_opens_rendered_and_M10_without_the_frame(self):
        p = self.page
        self.open_rendered("b.md")
        self.assertEqual("Bee", p.text_content("#rv-md-preview h1"))
        self.assertTrue(any("markdown-it" in u for _m, u in self.requests))
        self.assertFalse(any("mermaid" in u for _m, u in self.requests), "no diagram, no frame")
        self.assertEqual(0, p.evaluate("document.querySelectorAll('iframe').length"))

    def test_03_M1_headings_tables_code_and_M4_highlighted_fences(self):
        p = self.page
        self.open_rendered("docs/a.md")
        self.assertEqual("Alpha", p.text_content("#rv-md-preview h1"))
        self.assertEqual(1, p.evaluate("document.querySelectorAll('#rv-md-preview table td').length > 0 ? 1 : 0"))
        self.until("!!document.querySelector('#rv-md-preview pre [class^=\"tk-\"]')",
                   "the python fence to be highlighted by the server's lexer")

    def test_04_M7_the_diagram_draws_in_an_opaque_frame(self):
        p = self.page
        self.until("!!document.querySelector('#rv-md-preview .mk-mermaid img.mk-m-img')",
                   "the diagram to be drawn")
        got = p.evaluate("(() => { const f = document.querySelector('iframe.mk-mermaid-frame');"
                         " let reach; try { reach = !!f.contentWindow.document; } catch (e) { reach = 'threw'; }"
                         " return [f.getAttribute('sandbox'), reach]; })()")
        self.assertEqual(["allow-scripts", "threw"], got)
        src = p.get_attribute("#rv-md-preview img.mk-m-img", "src")
        self.assertTrue(src.startswith("data:image/svg+xml"), src[:40])

    def test_05_M5_links_stay_in_the_repo(self):
        p = self.page
        links = p.evaluate("""(() => {
          const out = {};
          for (const li of document.querySelectorAll('#rv-md-preview li')) {
            const a = li.querySelector('a'), s = li.querySelector('.mk-link-off');
            // the link's own words: markdown-it leaves a refused scheme as its literal `[js](...)`
            const key = li.textContent.trim().replace(/^\\[/, '').split(/[\\]]/)[0];
            out[key] = a ? [a.getAttribute('href'), a.target, a.rel, a.dataset.path || '']
                                           : s ? ['off', s.title] : ['text'];
          }
          return out; })()""")
        self.assertEqual(["off", "outside the repository"], links["outside"])
        self.assertEqual(["https://example.com/", "_blank", "noopener noreferrer", ""], links["web"])
        for k in ("js", "data", "file", "proto"):
            self.assertTrue(links[k][0] is None or links[k] == ["text"], (k, links[k]))
        self.assertEqual("b.md", links["to b"][3])
        p.locator("#rv-md-preview a", has_text="to b").click()
        self.until("MK.nav.path === 'b.md'", "the relative link to open b.md")
        self.until("(() => { const p = document.getElementById('rv-md-preview');"
                   " return !p.hidden && p.dataset.path === 'b.md' && !!p.querySelector('h1'); })()",
                   "b.md to open rendered")

    def test_06_M2_a_markdown_file_opened_at_a_line_opens_as_source_there(self):
        p = self.page
        p.evaluate("MK.openFile('docs/long.md', 40, null)")
        self.until("MK.nav.path === 'docs/long.md' && !document.getElementById('code').hidden"
                   " && document.getElementById('rv-md-preview').hidden", "long.md as source")
        self.until("""(() => {
          const r = document.querySelector('#code .cl[data-n="40"]');
          if (!r) return false;
          const a = r.getBoundingClientRect(), b = document.getElementById('code-scroll').getBoundingClientRect();
          return a.top >= b.top && a.bottom <= b.bottom; })()""", "line 40 in view")

    def test_07_M3_the_toggle_says_what_it_shows_and_keeps_focus(self):
        p = self.page
        self.open_rendered("docs/a.md")
        self.assertEqual("true", p.get_attribute("#rv-preview", "aria-pressed"))
        p.focus("#rv-preview")
        self.press("Enter")
        self.until("!document.getElementById('code').hidden && document.getElementById('rv-md-preview').hidden",
                   "the source")
        self.assertEqual("false", p.get_attribute("#rv-preview", "aria-pressed"))
        self.assertEqual("rv-preview", p.evaluate("document.activeElement && document.activeElement.id"))
        self.press("Enter")
        self.until("!document.getElementById('rv-md-preview').hidden", "rendered again")
        self.assertEqual("true", p.get_attribute("#rv-preview", "aria-pressed"))
        self.assertEqual("rv-preview", p.evaluate("document.activeElement && document.activeElement.id"))

    def test_08_M8_find_works_in_the_rendered_view(self):
        p = self.page
        self.assertTrue(self.rendered())
        p.click("#rv-md-preview h1")
        self.press("Control+F")
        p.wait_for_selector("#find-bar:not([hidden])")
        p.fill("#find-input", "zebra-needle")
        self.text_until("#find-bar .fb-count", "1 of 1", "one match in the rendered view")
        self.assertEqual(1, p.evaluate("document.querySelectorAll('#rv-md-preview mark').length"))
        self.press("Escape")
        p.wait_for_selector("#find-bar", state="hidden")

    def test_09_M6_the_hostile_corpus_runs_nothing_and_fetches_nothing(self):
        p = self.page
        before = len(self.requests)
        # surface 1: the Code view's rendered file
        self.open_rendered("hostile.md")
        self.until("document.querySelectorAll('#rv-md-preview .mk-img-off').length === 3", "3 images not loaded")
        # surface 2: the changed file's rendered diff in Review
        p.evaluate("MK.setMode('review')")
        p.wait_for_selector("#nav-list li", state="attached")
        p.locator("#nav-list li", has_text="hostile.md").first.click()
        p.wait_for_selector("#diff .rv-md-btn")
        p.click("#diff .rv-md-btn")
        p.wait_for_selector("#diff .mk-diff .mk-new .mk-img-off")
        # surfaces 3 + 4: the plan's approach and its acceptance criteria
        self.go("plan")
        p.wait_for_selector("#plan-approach .mk-img-off")
        p.wait_for_selector(".ac-text .mk-img-off")
        self.assertIsNone(p.evaluate("window.__pwned === undefined ? null : window.__pwned"))
        for host in ("#plan-approach", ".ac-list"):
            self.assertEqual(0, p.evaluate("document.querySelectorAll(%r + ' a[href^=\"javascript\" i],"
                                           " %s a[href^=\"data\" i], %s iframe, %s img:not([src^=\"data:\"])').length"
                                           % (host, host, host, host)), host)
        leaked = [u for _m, u in self.requests[before:]
                  if not u.startswith(self.server.url.rstrip("/")) or "img.png" in u or "e.example" in u]
        self.assertEqual([], leaked, "rendering made no request off the IDE")
        # the renderer itself, once loaded, makes NO request at all
        n = len(self.requests)
        p.evaluate("(t) => { const d = document.createElement('div'); document.body.append(d);"
                   " return MK.render.markdown(d, t, {basePath: 'hostile.md'}).done.then(() => d.remove()); }", HOSTILE)
        p.evaluate("0")                                  # the turn after: any request it caused is listed
        self.assertEqual([], self.requests[n:])

    def test_10_M9_an_acceptance_criterion_with_a_table_renders_one(self):
        p = self.page
        self.assertTrue(p.evaluate("!!document.querySelector('.ac-text table td')"))
        self.assertTrue(p.evaluate("typeof MK.mdLite === 'undefined'"))

    def test_11_M7b_M7c_a_frame_that_cannot_draw_leaves_the_source_and_ignores_forgeries(self):
        cls = type(self)
        ctx = self.new_context(viewport={"width": 1400, "height": 900})
        page = ctx.new_page()
        page.set_default_timeout(H.STEP_MS)
        n_err = len(cls.errors)

        planted = []

        def plant(route):                    # the page's own frame only: a second frame loads clean
            if planted:
                route.continue_()
                return
            planted.append(1)
            r = route.fetch()
            headers = dict(r.headers)
            headers["content-security-policy"] = "default-src 'none'; script-src 'none'"
            route.fulfill(response=r, headers=headers)
        page.route("**/static/mermaid-frame.html", plant)
        H.pair(page, self.server)
        page.evaluate("MK.openFile('docs/a.md', null, null)")
        flag = "(() => { const d = document.querySelector('#rv-md-preview .mk-mermaid'); return d && d.querySelector('figcaption') && d.querySelector('pre') ? d.querySelector('figcaption').textContent : ''; })()"
        self.until_on(page, "!!%s && !!document.querySelector('iframe.mk-mermaid-frame')" % flag,
                      "the diagram's source and the frame")
        cap = page.evaluate(flag)
        self.assertTrue(cap.startswith("Mermaid diagram (source)"), cap)
        # the frame has loaded (its load event fired) and the parent has asked: no answer comes
        self.until_on(page, "MK.render.asked() > 0", "the parent to have asked the frame")
        # M7c: a message from a source that is not the frame is ignored — from this page's own window
        # (a real origin), and from ANOTHER opaque frame (origin "null", a real drawing of id d1:
        # only the SOURCE check tells it from ours). Each wait is the event of the message itself
        # having been dispatched (listeners run in order; ours was added after the renderer's).
        page.evaluate("""() => new Promise((done) => {
          window.addEventListener('message', function h(e) {
            if (e.data === 'flushed') { window.removeEventListener('message', h); done(1); } });
          window.postMessage({id: 'd1', svg: '<svg xmlns="http://www.w3.org/2000/svg"><text>forged</text></svg>'}, '*');
          window.postMessage('flushed', '*'); })""")
        page.evaluate("""() => new Promise((done) => {
          const rogue = document.createElement('iframe');
          rogue.setAttribute('sandbox', 'allow-scripts');
          rogue.className = 'rogue';
          window.addEventListener('message', function h(e) {
            if (e.source === rogue.contentWindow && e.data && e.data.id === 'd1') {
              window.removeEventListener('message', h); done(1); } });
          rogue.addEventListener('load', () => rogue.contentWindow.postMessage(
            {id: 'd1', text: 'graph TD\\n  forged --> picture', theme: null}, '*'), {once: true});
          rogue.src = '/static/mermaid-frame.html';
          document.body.append(rogue); })""")
        got = page.evaluate("(() => { const d = document.querySelector('#rv-md-preview .mk-mermaid');"
                            " return [!!d.querySelector('pre'), !!d.querySelector('img'),"
                            " document.querySelector('iframe.mk-mermaid-frame').getAttribute('sandbox')]; })()")
        self.assertEqual([True, False, "allow-scripts"], got)
        self.assertIn("graph TD", page.text_content("#rv-md-preview .mk-mermaid pre"))
        ctx.close()
        cls.errors[n_err:] = [e for e in cls.errors[n_err:] if not any(c in e for c in CSP_NOISE)]

    def until_on(self, page, expr, what):
        """`until` for a second page of the flow (same polling, same step bound)."""
        page_was, self.page = self.page, page
        try:
            self.until(expr, what)
        finally:
            self.page = page_was


if __name__ == "__main__":
    unittest.main()
