"""IDE e2e — brainstorm and review pages open in the window (0.0.31 S4 (b), IDE-VIEW-REVIEW-PAGES).

On the P46 shop: session S1's change page is saved through `explain_save`; the same checked page is
then stored as run `r1`'s REVIEW page (under `run-r1/`, sidecar `session_id` S1) and as its
brainstorm PROPOSAL page (no `session_id`), plus a page whose sidecar has no `page_kind`. In the
browser:
  * S1's timeline links the review page by its sidecar key — it sits in no `S1/` directory — and
    "Open page" shows it in the script-less frame, titled as a review page (P1);
  * Review › Proof for run r1 lists the run's review and brainstorm pages only, says the kindless
    one is "unreadable — regenerate", and opens the brainstorm page in the same frame (P2);
  * the brainstorm page with no session is on no session's timeline (P2).
Waits are on page state, never on a clock.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import json
import os
import sys
import time

import _harness as H

TESTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def build(base):
    if TESTS not in sys.path:
        sys.path.insert(0, TESTS)
    if H.SRC not in sys.path:
        sys.path.insert(0, H.SRC)
    import _explain_fixture as F
    from mokata import session_index as SI
    from mokata.explain import bundle as B
    from mokata.explain import store as ST
    from mokata.govern.resume import PipelineCheckpoint
    from mokata.session_state import scoped_store
    from mokata.state import StateStore
    from mokata.tdd_state import state_dir
    repo = os.path.join(base, "s4b-shop")
    os.makedirs(repo)
    F.build_repo(repo)
    built = B.build(repo, B.parse_target("session S1"))
    ST.cache_bundle(repo, built)
    h = built["bundle"]["content_hash"]
    pages = ST.page_view(ST.load_bundle(repo, h), 1)["pages"]
    for p in range(1, pages + 1):
        ST.mark_served(repo, h, p)
    saved = ST.save(repo, F.claude_doc(built["bundle"], pages), claude_version="2.1.0")
    sid_dir, ts = saved["review_id"].split("/")
    store = os.path.join(repo, ".mokata", "temp_local", "reviews")
    with open(os.path.join(store, sid_dir, ts + ".html"), encoding="utf-8") as fh:
        html = fh.read()
    with open(os.path.join(store, sid_dir, ts + ".json"), encoding="utf-8") as fh:
        sc = json.load(fh)
    # the run's pages: the same checked page, keyed as S3's review and S2's proposal would key it
    ids = {"change": saved["review_id"]}
    for n, (name, keys) in enumerate((
            ("review", {"session_id": "S1", "run_id": "r1", "page_kind": "review"}),
            ("proposal", {"session_id": "", "run_id": "r1", "page_kind": "proposal"}),
            ("kindless", {"session_id": "S1", "run_id": "r1", "page_kind": None}))):
        stamp = "20261207T00000%d.000000Z" % n
        rid = "run-r1/" + stamp
        row = dict(sc, id=rid, generated_ts=sc["generated_ts"] + 10 + n, **keys)
        if row["page_kind"] is None:
            row.pop("page_kind")
        H.write_mokata(repo, "temp_local/reviews/%s.html" % rid, html)
        H.write_mokata(repo, "temp_local/reviews/%s.json" % rid, json.dumps(row))
        ids[name] = rid
    PipelineCheckpoint(scoped_store(StateStore(state_dir(repo)), "r1"), "r1").ensure_registered()
    with open(os.path.join(base, "s4b-ids.json"), "w", encoding="utf-8") as fh:
        json.dump(ids, fh)
    SI.on_start(repo, "S1", "startup", repo, t=time.time(), proc=None)
    return repo


class TheRunsPagesOpenInTheWindow(H.IdeFlow):
    FIXTURE = staticmethod(build)

    @classmethod
    def _expected_console(cls, text):
        # the frame's sandbox refusing a script is the property under test (as test_explainer)
        return ("Blocked script execution" in text and "sandboxed" in text) or \
            super()._expected_console(text)

    def ids(self):
        with open(os.path.join(self.tmp, "s4b-ids.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def frame_loaded(self, rid):
        self.until("(() => { const f = document.querySelector('#view-explain iframe.xp-frame');"
                   " return !!(f && f.title === 'explainer page " + rid + "' && f.contentDocument"
                   " && f.contentDocument.querySelector('main')); })()", "the page in the frame")
        sandbox = self.page.evaluate(
            "document.querySelector('#view-explain iframe.xp-frame').getAttribute('sandbox')")
        self.assertEqual("allow-same-origin", sandbox, "the frame may run no script")

    def test_1_the_sessions_timeline_links_its_review_page_by_key(self):
        ids = self.ids()
        p = self.page
        p.evaluate("document.activeElement && document.activeElement.blur()")
        self.press("g")
        self.press("s")
        p.wait_for_selector("#view-activity:not([hidden])")
        p.locator("#s1-rows button.s1-row", has_text="S1").first.click()
        self.until("MK.activityPanel.items().some(i => i.type === 'explainer' && i.detail.review === %s)"
                   % json.dumps(ids["review"]), "the review page on S1's timeline")
        linked = p.evaluate("MK.activityPanel.items().filter(i => i.type === 'explainer')"
                            ".map(i => i.detail.review)")
        self.assertNotIn(ids["proposal"], linked, "a page with no session is linked from its run only")
        p.evaluate("MK.activityPanel.reveal(MK.activityPanel.items().findIndex(i => i.detail && "
                   "i.detail.review === %s))" % json.dumps(ids["review"]))
        p.locator("#view-activity .ap-row", has_text="review page").first.click()
        self.text_until("#view-activity .ap-detail", ids["review"], "the page's detail")
        p.locator("#view-activity .ap-detail button", has_text="Open page").click()
        self.frame_loaded(ids["review"])
        self.text_until("#view-explain .xp-head h2", "Review page", "the page titled by its kind")

    def test_2_the_runs_view_lists_its_brainstorm_and_review_pages(self):
        ids = self.ids()
        p = self.page
        p.evaluate("MK.setMode('proof')")
        p.wait_for_selector("#rv-pages li.rv-page")
        self.text_until("#rv-pages", "unreadable — regenerate", "the kindless page said, not opened")
        text = p.text_content("#rv-pages")
        self.assertIn("brainstorm page", text)
        self.assertIn("review page", text)
        self.assertEqual(3, p.locator("#rv-pages li.rv-page").count(),
                         "the run's review, brainstorm and kindless pages — not S1's change page")
        p.locator("#rv-pages button", has_text="brainstorm page").click()
        self.frame_loaded(ids["proposal"])
        self.text_until("#view-explain .xp-head h2", "Brainstorm page", "the page titled by its kind")

    def test_3_a_page_with_no_known_kind_is_never_titled_a_change(self):
        """Fix round 1: a caller that opens a kindless page by id still gets the unreadable title,
        never "Change explained" (the kind lookup has no default and no prototype keys)."""
        ids = self.ids()
        self.page.evaluate("(id) => MK.explain.open(id)", ids["kindless"])
        self.text_until("#view-explain .xp-head h2", "Page unreadable", "the unreadable title")
        self.assertNotIn("Change", self.page.text_content("#view-explain .xp-head h2"))


if __name__ == "__main__":
    import unittest
    unittest.main()
