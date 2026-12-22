"""IDE e2e - 0.0.32 H7b round 1, F2: the Sessions tab's live badge counts EVERY live session.

`/api/sessions` answers one page (200 rows, riskiest then newest first) plus `live`, the count of
every live session. The badge counted the live rows of the page, so a live session past row 200 was
never counted. Here the route answers a page with NO live row and `live: 3`: the badge must say 3.
The server half (more than 200 seeded sessions, live ones past page 1) is
`tests/test_h7b_r1_live_count.py`.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import _harness as H


class TheLiveBadgeCountsPastPageOne(H.IdeFlow):
    FIXTURE = "shop"

    def test_1_the_badge_reads_the_answers_live_count(self):
        from urllib.parse import urlparse
        p = self.page
        self.until("MK.ui.restored === true", "the first view")

        def sessions(route):
            body = route.fetch().json()
            body["sessions"] = [dict(r, status="inactive") for r in body.get("sessions", [])]
            body["live"] = 3
            route.fulfill(json=body)
        p.route(lambda url: urlparse(url).path == "/api/sessions", sessions)
        p.evaluate("MK.onRefreshSessions()")
        self.text_until("#tab-sessions-n", "3", "the badge counts the answer's `live`")
        self.assertEqual("3", p.text_content("#tab-sessions-n").strip())
        self.assertEqual("3 live session(s)", p.get_attribute("#tab-sessions-n", "title"))
