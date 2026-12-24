"""0.0.32 H7b round 1, F2 — paging `/api/sessions` must not cut what its callers COUNT.

Round 0 paged the session model (`session_views.browser`) itself, 200 rows sorted risk-first then
newest. Three callers read it as if it were every session:
  * the Sessions tab badge (`static/sessions.js` `loadBrowser`) counted live sessions on page 1;
  * the Activity panel (`activity.live`) showed every LIVE session — of page 1;
  * the MCP tool `ide_sessions` paged its own way — over page 1 ("limit 0 returns all" did not).

The fix: the MODEL answers every session plus `live`, the count of every live one; only the HTTP
route pages (`Source.browser`), and the badge reads `live`, never a page's rows.

The seed: `ENDED` sessions that ended a minute ago (newest, so first in the order) and `LIVE`
sessions active ten minutes ago with no end — every live one sorts past page 1.
RED on 9b40d82: `0032-evidence/H7b/r1-F2-red-on-9b40d82.txt`. The badge's browser half is
`tests/e2e_ide/test_h7b_live_badge.py`.
"""
import os
import shutil
import tempfile
import time
import unittest

import _support  # noqa: F401
import _h7a_probe as H
from _ide_pair import pair

from starlette.testclient import TestClient
from mokata import session_index as SI
from mokata.ide.appstate import AppState
from mokata.ide.paging import PAGE_MAX
from mokata.ide.server import build_app

ENDED, LIVE = PAGE_MAX + 50, 3


class _Seeded(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="h7b-r1-live-")
        cls.repo, cls.home = H.initialized_repo(cls.tmp)
        now = time.time()
        cls.live_ids = ["live-%02d" % i for i in range(LIVE)]
        for i in range(ENDED):
            sid = "ended-%04d" % i
            SI.on_start(cls.repo, sid, "startup", None, t=now - 120, proc=None)
            SI.on_end(cls.repo, sid, "logout", t=now - 60)
        for sid in cls.live_ids:
            SI.on_start(cls.repo, sid, "startup", None, t=now - 600, proc=None)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def setUp(self):
        H.pin_process(self, self.home)


class TheRouteCountsEveryLiveSession(_Seeded):
    def test_page_one_holds_no_live_row_and_live_counts_them_all(self):
        c = TestClient(build_app(AppState(self.repo, "ctl", 9999, None, False)),
                       base_url="http://127.0.0.1:9999")
        pair(c)
        body = c.get("/api/sessions").json()
        self.assertEqual(body["count"], ENDED + LIVE, "the seed is what the route sees")
        self.assertLessEqual(len(body["sessions"]), PAGE_MAX)
        on_page = [r["id"] for r in body["sessions"] if r["status"] == "live"]
        self.assertEqual(on_page, [], "premise: every live session sorts past page 1")
        self.assertEqual(body["live"], LIVE, "`live` counts every live session, not one page's")


class TheModelIsNotPaged(_Seeded):
    def test_activity_panel_shows_every_live_session(self):
        from mokata.ide import activity
        shown = {r["id"] for r in activity.live(self.repo)["sessions"]}
        self.assertTrue(set(self.live_ids) <= shown, sorted(set(self.live_ids) - shown))

    def test_mcp_ide_sessions_limit_zero_returns_every_session(self):
        from mokata.mcp.tools_ide import ide_sessions
        rows = ide_sessions(self.repo, limit=0)["sessions"]
        self.assertEqual(len(rows), ENDED + LIVE, "`limit=0 returns all`")
        self.assertTrue(set(self.live_ids) <= {r["id"] for r in rows})

    def test_the_model_counts_live_on_every_session(self):
        from mokata.ide import session_views as SV
        data = SV.browser(self.repo)
        self.assertEqual((len(data["sessions"]), data["live"]), (ENDED + LIVE, LIVE))


if __name__ == "__main__":
    unittest.main()
