"""0.0.31 S4 (J4, B1) — the review window's first load has a budget.

Business rule: opening the window fetches the page and the assets it names, and nothing heavier
arrives later "for free". The first load is the rendered `/` (demo state, in process) plus every
`/static/...` asset it names:
  * no `/static/vendor/*` file (markdown-it, mermaid, cytoscape load on demand, when used);
  * no Mermaid frame document or script (made only when a diagram is about to be seen);
  * at most ASSET_BUDGET assets;
  * at most BYTE_BUDGET bytes — S4's measured after-number + 5 % (see the stage report), so another
    lane's growth is attributable: a red prints every asset with its bytes, sorted, and the delta.
Time is reported per browser by the e2e (B2), never gated here.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import re
import shutil
import tempfile
import unittest

import _support  # noqa: F401  (puts src/ on the path)
from _ide_pair import pair as _pair

ASSET_BUDGET = 65           # 59 at S4; +6 0.0.32 H5c (static/modules/{dom,splitter,workspace,fullfile,whatsnew}.js — doc 115 ES modules — and features/workspace.css)
#: S4's measured after-number (bytes over the first load's assets, page included) + 5 %.
MEASURED_AFTER = 890_328      # 2026-12-07, S4 (b) round-1 head (measured 887,650 at its base 4a0ef4d;
#                               +2,678: activity_panel.js +415, review.js +1,674, explain.js +589);
#                               S4 head 2026-12-06: 887,665; before S4: 870,942 over 59 assets
#: 0.0.32 H5c, measured over this test's own `measure()` at base cbf2990 (925,189) and the H5c head (955,014): the
#: workspace's five ES modules (+26,399), features/workspace.css (+4,245), the page and nav.js (+1,064), less what it
#: deleted from app.js/terminal.js/sessions.js/activity_panel.js (MK.splitter, -1,883). Added to the after-number,
#: not to the 5 %.
H5C_ADDED = 29_825
BYTE_BUDGET = int((MEASURED_AFTER + H5C_ADDED) * 1.05)

#: what a browser fetches before first paint: every <script src> and stylesheet/icon <link href>
#: (the method of `docs/build/handoff/0031-evidence/S4/measure_initial_load.py`, which set the
#: before-number: 59 assets, page included). An <img> the page draws later is not the first load.
_ASSET = re.compile(r'<script(?: type="module")? src="(/[^"]+)"|<link rel="(?:stylesheet|icon)" href="(/[^"]+)"')


def measure():
    """[(path, bytes)] for the rendered `/` and every asset it names, in page order (the page is
    an asset: the budget counts it)."""
    from starlette.testclient import TestClient
    from mokata.ide.server import build_app
    from mokata.ide.appstate import AppState
    tmp = tempfile.mkdtemp(prefix="mk-b1-")
    try:
        c = TestClient(build_app(AppState(tmp, "tok", 9999, None, True)), base_url="http://127.0.0.1:9999")
        _pair(c)
        page = c.get("/")
        assert page.status_code == 200, page.status_code
        out = [("/", len(page.content))]
        for path in [a or b for a, b in _ASSET.findall(page.text)]:
            r = c.get(path)
            assert r.status_code == 200, (path, r.status_code)
            out.append((path, len(r.content)))
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def report(rows):
    total = sum(b for _p, b in rows)
    lines = ["%9d  %s" % (b, p) for p, b in sorted(rows, key=lambda r: -r[1])]
    lines.append("%9d  total (%+d vs measured after %d; budget %d)" % (total, total - MEASURED_AFTER,
                                                                       MEASURED_AFTER, BYTE_BUDGET))
    return "\n".join(lines)


class TheFirstLoadHasABudget(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.rows = measure()

    def test_B1_no_renderer_on_the_first_load(self):
        names = [p for p, _b in self.rows]
        self.assertEqual([], [p for p in names if p.startswith("/static/vendor/")], report(self.rows))
        self.assertEqual([], [p for p in names if "mermaid-frame" in p], report(self.rows))

    def test_B1_at_most_the_asset_budget(self):
        assets = len(self.rows)
        self.assertLessEqual(assets, ASSET_BUDGET, report(self.rows))

    def test_B1_at_most_the_byte_budget(self):
        total = sum(b for _p, b in self.rows)
        self.assertLessEqual(total, BYTE_BUDGET, "\n" + report(self.rows))

    def test_B1_the_budget_reds_on_a_planted_heavy_asset(self):
        """The rule's own red: a 48 KB feature file on the measured load is past the budget (the
        5 % headroom is 44 KB — 45 KB after H5c — so the note's 40 KB plant would fit inside it — S4 report)."""
        planted = [("/", 0)] + [(p, b) for p, b in self.rows if p != "/"] + [("/static/features/planted.js", 48 * 1024)]
        planted[0] = ("/", MEASURED_AFTER + H5C_ADDED - sum(b for _p, b in planted[1:-1]))
        self.assertGreater(sum(b for _p, b in planted), BYTE_BUDGET)


if __name__ == "__main__":
    unittest.main()
