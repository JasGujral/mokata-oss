"""0.0.32 H7b — H7a's RED probe, fixed in the product and moved here with its assertions as filed
(its RED run is kept with H7a's evidence). It was: ST-6: a list in the window is truncated, not paged.

Each list is SEEDED longer than one page and must be bounded per answer AND reach every row by paging.
`/api/runs` answers 200 of 2000 and takes no `offset`/`limit`. Fix round 1 adds the three lists the
first round left unprobed: `/api/timeline` (the last 500 captures of 2*N, no paging params),
`/api/saved-plans` (200 of N plan files, no paging params), `/api/sessions` (every session in one
answer: unbounded). `/api/sessions/list` is the model (offset, limit, clamp, total) — its passing
probe, seeded the same way, is in tests/test_h7a_ide_server_floor.py.
Run: env -u GIT_CONFIG_PARAMETERS PYTHONPATH=tests <venv>/bin/python -W ignore -m unittest <this file>
"""
import os
import shutil
import tempfile
import unittest

import _support  # noqa: F401
import _h7a_probe as H
from _ide_pair import pair

from starlette.testclient import TestClient
from mokata import run_resolver as R
from mokata.ide.plans import _state_dir
from mokata.ide.appstate import AppState
from mokata.ide.server import build_app


def _walk(c, route, key, ident, total):
    """Every id reachable by offset/limit paging; stops when a page adds nothing (offset ignored)."""
    reached = set()
    offset = 0
    while offset < total:
        page = c.get(route, params={"offset": offset, "limit": 200}).json()
        got = set(ident(r) for r in page[key])
        if got <= reached:
            break
        reached |= got
        offset = len(reached)
    return reached


class _Seeded(unittest.TestCase):
    def setUp(self):
        from mokata.ide.sessions import PAGE_MAX
        self.page_max = PAGE_MAX
        self.tmp = tempfile.mkdtemp(prefix="h7a-st6-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo, home = H.initialized_repo(self.tmp)
        H.pin_process(self, home)
        self.c = TestClient(build_app(AppState(self.repo, "ctl", 9999, None, False)),
                            base_url="http://127.0.0.1:9999")
        pair(self.c)


class TimelineIsPaged(_Seeded):
    def test_every_capture_is_reachable_by_paging(self):
        n = self.page_max * 2 + 37
        _sids, ids = H.seed_timeline(self.repo, n, per=2)
        reached = _walk(self.c, "/api/timeline", "entries", lambda e: e["id"], len(ids))
        self.assertEqual(len(reached), len(ids), "only %d of %d timeline captures are reachable "
                         "from the window" % (len(reached), len(ids)))


class SavedPlansArePaged(_Seeded):
    def test_every_saved_plan_is_reachable_by_paging(self):
        slugs = H.seed_saved_plans(self.repo, self.page_max + 50)
        reached = _walk(self.c, "/api/saved-plans", "plans", lambda p: p["slug"], len(slugs))
        self.assertEqual(len(reached), len(slugs), "only %d of %d saved plans are reachable from "
                         "the window" % (len(reached), len(slugs)))


class SessionBrowserIsBounded(_Seeded):
    def test_one_answer_is_bounded_to_a_page(self):
        n = self.page_max * 2 + 37
        H.seed_timeline(self.repo, n)
        body = self.c.get("/api/sessions").json()
        self.assertEqual(body["count"], n)          # the seed is what the route sees
        self.assertLessEqual(len(body["sessions"]), self.page_max,
                             "/api/sessions loads all %d sessions in one answer (page max %d)"
                             % (len(body["sessions"]), self.page_max))


class RunsListIsPaged(unittest.TestCase):
    N = 2000

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="h7a-st6-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo, home = H.initialized_repo(self.tmp)
        H.pin_process(self, home)
        sd = _state_dir(self.repo)
        # `init` does not create this directory. The MCP server its connection check starts usually
        # does, from a thread the check does not wait for before it ends that server, so on a busy
        # machine the directory can be missing (0.0.32 cut, release leg `absent`).
        os.makedirs(sd, exist_ok=True)
        for i in range(self.N):
            with open(os.path.join(sd, "%srun%04d.json" % (R.RUN_STATE_PREFIXES[0], i)), "w",
                      encoding="utf-8") as fh:
                fh.write("{}")
        self.c = TestClient(build_app(AppState(self.repo, "ctl", 9999, None, False)),
                            base_url="http://127.0.0.1:9999")
        pair(self.c)

    def test_every_run_is_reachable_by_paging(self):
        body = self.c.get("/api/runs").json()
        self.assertEqual(body["counts"]["total"], self.N)
        reached = set(r["id"] if isinstance(r, dict) else r for r in body["runs"])
        offset = len(reached)
        while offset < self.N:
            page = self.c.get("/api/runs", params={"offset": offset, "limit": 200}).json()
            got = set(r["id"] if isinstance(r, dict) else r for r in page["runs"])
            if got <= reached:
                break                      # the route ignores `offset`: no progress
            reached |= got
            offset += len(got)
        self.assertEqual(len(reached), self.N,
                         "only %d of %d runs are reachable from the window" % (len(reached), self.N))


if __name__ == "__main__":
    unittest.main()
