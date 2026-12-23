"""0.0.32 H7a — the probe floor for the review window and the MCP server (ST-1, ST-3, ST-4, ST-6, ST-7).

Every probe ATTACKS or MEASURES; none asserts "it did not crash". ST-7 is the P0: the server's
protections are pinned by requests that try to get through them — a foreign Host on a GET (DNS
rebinding), a foreign or missing Origin on a write, a symlink and a `..` out of the repo, and every
GET route searched for the control token.

What cannot be probed in this tree (named in the report, never marked passed): the browser half of
ST-3 and ST-4 (`tests/e2e_ide/` needs the `playwright` package, absent from this venv; CI's `ide-e2e`
job runs it), and a resolver run that pulls a newer `mcp` (needs a network resolver). The paging
probes that RED (ST-6) are recorded findings, not in this file.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import asyncio
import json
import os
import re
import secrets
import shutil
import tempfile
import unittest

import _support  # noqa: F401  (puts src/ on the path)
import _h7a_probe as H
from _ide_pair import pair

try:
    from starlette.testclient import TestClient
    from mokata.ide.appstate import AppState
    from mokata.ide.server import build_app
    HAVE_IDE = True
except ImportError:           # the [ide] extra is not installed: every class below says so by skipping
    HAVE_IDE = False

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
HOST = "http://127.0.0.1:9999"


def _contract_routes():
    with open(os.path.join(ROOT, "src", "mokata", "ide", "api_contract.json"), encoding="utf-8") as fh:
        return json.load(fh)["routes"]


def _client(root, control):
    c = TestClient(build_app(AppState(root, control, 9999, None, False)), base_url=HOST)
    pair(c)
    return c


@unittest.skipUnless(HAVE_IDE, "the [ide] extra is not installed: cannot probe the window")
class _Window(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="h7a-ide-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo, _home = H.initialized_repo(os.path.join(self.tmp, "fx"), "standard") \
            if os.makedirs(os.path.join(self.tmp, "fx")) is None else (None, None)
        H.pin_process(self, os.path.join(self.tmp, "fx", "home"))
        self.control = secrets.token_hex(16)
        self.c = _client(self.repo, self.control)

    def write(self, rel, text):
        p = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as fh:     # the bytes the test names, on every OS
            fh.write(text)
        return p


class ServerProtectionsAreAttacked(_Window):
    """ST-7 — the three holes px0 has open, plus the token."""

    def test_a_foreign_host_on_a_get_is_refused_for_every_page_and_api_route(self):
        for path in ("/", "/api/state", "/api/tree", "/api/file?path=a.py", "/api/runs"):
            for host in ("evil.example", "evil.example:9999", "127.0.0.1.evil.example:9999"):
                r = self.c.get(path, headers={"Host": host})
                self.assertEqual(r.status_code, 403, (path, host))
                self.assertIn("unexpected Host", r.text)

    def test_a_foreign_origin_on_a_write_is_refused(self):
        r = self.c.post("/api/focus", json={"session": None}, headers={"Origin": "http://evil.example"})
        self.assertEqual(r.status_code, 403)
        self.assertIn("cross-origin", r.text)

    def test_a_write_with_no_origin_is_refused(self):
        r = self.c.post("/api/focus", json={"session": None})
        self.assertEqual(r.status_code, 403)
        self.assertIn("no Origin", r.text)

    def test_the_same_origin_write_is_the_one_that_passes(self):
        r = self.c.post("/api/focus", json={"session": None}, headers={"Origin": HOST})
        self.assertEqual(r.status_code, 200, r.text)

    def test_an_unpaired_client_gets_no_data(self):
        raw = TestClient(build_app(AppState(self.repo, self.control, 9999, None, False)), base_url=HOST)
        for path in ("/api/state", "/api/tree", "/api/file?path=a.py"):
            self.assertEqual(raw.get(path).status_code, 401, path)

    def test_a_symlink_a_linked_directory_and_dotdot_cannot_read_outside_the_repo(self):
        outside = tempfile.mkdtemp(prefix="h7a-outside-")
        self.addCleanup(shutil.rmtree, outside, True)
        marker = "TOP-SECRET-" + secrets.token_hex(8)
        with open(os.path.join(outside, "secret.txt"), "w", encoding="utf-8") as fh:
            fh.write(marker + "\n")
        try:
            os.symlink(os.path.join(outside, "secret.txt"), os.path.join(self.repo, "lnk.txt"))
            os.symlink(outside, os.path.join(self.repo, "lnkdir"))
        except OSError as exc:        # Windows without the symlink privilege: cannot probe, say so
            self.skipTest("cannot create a symlink here: %s" % exc)
        for rel in ("lnk.txt", "lnkdir/secret.txt", "lnkdir/../secret.txt",
                    "../" + os.path.basename(outside) + "/secret.txt",
                    os.path.join(outside, "secret.txt")):
            for route in ("/api/file", "/api/outline"):
                r = self.c.get(route, params={"path": rel})
                self.assertGreaterEqual(r.status_code, 400, (route, rel))
                self.assertNotIn(marker, r.text, (route, rel))
        r = self.c.get("/open", params={"path": "lnk.txt"})
        self.assertNotIn(marker, r.text)

    def test_a_symlink_that_stays_inside_the_repo_is_not_a_way_out(self):
        self.write("real.py", "inner = 1\n")
        try:
            os.symlink(os.path.join(self.repo, "real.py"), os.path.join(self.repo, "alias.py"))
        except OSError as exc:
            self.skipTest("cannot create a symlink here: %s" % exc)
        r = self.c.get("/api/file", params={"path": "alias.py"})
        # The one answer: an in-repo link is followed to its in-repo target and served as it.
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["path"], r.json()["text"]), ("real.py", "inner = 1\n"))

    def test_no_get_route_returns_the_control_token(self):
        routes = _contract_routes()
        seen = 0
        for r in routes:
            if r["method"] != "GET" or r["kind"] == "stream":
                continue
            path = re.sub(r"\{[^}]+\}", "x", r["path"])
            resp = self.c.get(path)
            seen += 1
            blob = resp.text + json.dumps(dict(resp.headers)) + json.dumps(dict(resp.cookies))
            self.assertNotIn(self.control, blob, "GET %s returned the control token" % path)
        self.assertGreater(seen, 20, "the contract walk saw too few routes to mean anything")

    def test_the_pairing_answers_never_carry_the_control_token(self):
        r = self.c.post("/api/pair-link", json={}, headers={"X-Mokata-Token": self.control})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn(self.control, r.text)


class TheWindowLoads(_Window):
    """ST-3 (the half that needs no browser) — every asset the page names is served, and CI runs the
    browser flow. The browser half is `tests/e2e_ide/`, run by CI's `ide-e2e` job."""

    def test_every_asset_the_front_page_names_is_served_and_not_empty(self):
        page = self.c.get("/")
        self.assertEqual(page.status_code, 200)
        refs = set(re.findall(r'(?:src|href)="(/[^"#?]+)"', page.text))
        self.assertTrue(refs, "the front page names no asset at all")
        for ref in sorted(refs):
            r = self.c.get(ref)
            self.assertEqual(r.status_code, 200, ref)
            self.assertGreater(len(r.content), 0, ref)

    def test_every_static_file_the_server_lists_is_in_the_package_data(self):
        static = os.path.join(ROOT, "src", "mokata", "ide", "static")
        with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as fh:
            toml = fh.read()
        subs = {os.path.dirname(rel) for rel, _abs in _support.iter_files(static, corpus=_support.SHIPS) if rel}
        self.assertTrue(subs)
        for sub in sorted("ide/static" + ("/" + d if d else "") for d in subs):
            self.assertIn('"%s/*"' % sub, toml, "package-data lacks %s — the wheel would ship a blank window" % sub)

    #: The e2e jobs and the browser each must drive (None: the harness default, Chromium).
    E2E_JOBS = {"ide-e2e": None, "ide-e2e-firefox": "firefox"}

    def test_ci_runs_the_browser_flow_in_each_browser_and_requires_it(self):
        """Per JOB, parsed — not a file-wide grep: each e2e job has a step that runs `run_e2e.py`,
        nothing can skip or forgive it (no `if:`, no `continue-on-error`, at the job or the step),
        and `MOKATA_REQUIRE_E2E=1` is set where THAT step reads it."""
        import _workflow_pins
        with open(os.path.join(ROOT, ".github", "workflows", "ci.yml"), encoding="utf-8") as fh:
            wf = _workflow_pins.safe_load(fh.read(), what="read ci.yml's e2e jobs (ST-3)")
        jobs = wf.get("jobs") or {}
        for name, browser in self.E2E_JOBS.items():
            with self.subTest(job=name):
                job = jobs.get(name)
                self.assertIsInstance(job, dict, "ci.yml has no %s job" % name)
                self.assertNotIn("if", job, "%s can be skipped by its `if:`" % name)
                self.assertFalse(job.get("continue-on-error"), "%s red is forgiven" % name)
                steps = [s for s in job.get("steps") or []
                         if "tests/e2e_ide/run_e2e.py" in str(s.get("run") or "")]
                self.assertEqual(len(steps), 1, "%s does not run run_e2e.py exactly once" % name)
                step = steps[0]
                self.assertNotIn("if", step, "%s's e2e step can be skipped" % name)
                self.assertFalse(step.get("continue-on-error"), "%s's e2e red is forgiven" % name)
                env = dict(wf.get("env") or {}, **(job.get("env") or {}), **(step.get("env") or {}))
                self.assertEqual(str(env.get("MOKATA_REQUIRE_E2E")), "1",
                                 "%s: a missing browser would read green" % name)
                self.assertEqual(env.get("MOKATA_E2E_BROWSER"), browser, name)


class AFileChangedOnDiskIsReadAgain(_Window):
    """ST-4, the server half: the window never answers from a stale copy. (The browser half — the open
    tab reloads — is `tests/e2e_ide/`.)"""

    def test_the_file_route_reflects_each_change_on_disk(self):
        self.write("w.py", "a = 1\n")
        self.assertEqual(self.c.get("/api/file", params={"path": "w.py"}).json()["text"], "a = 1\n")
        self.write("w.py", "a = 2\nb = 3\n")
        got = self.c.get("/api/file", params={"path": "w.py"}).json()
        self.assertEqual(got["text"], "a = 2\nb = 3\n")
        self.assertEqual(got["lines"], 2)

    def test_the_live_diff_reflects_each_change_on_disk(self):
        p = self.write("w.py", "a = 1\n")
        before = self.c.get("/api/live").json()
        with open(p, "a", encoding="utf-8") as fh:
            fh.write("b = 2\n")
        after = self.c.get("/api/live").json()
        self.assertGreater(after["added"], before["added"])


class ListsArePaged(_Window):
    """ST-6 — the list a long-lived repo makes long, SEEDED longer than one page. The passing half:
    the session list is bounded per page and its offsets reach every row exactly once. The lists
    that only truncate or return everything (`/api/runs`, `/api/timeline`, `/api/saved-plans`,
    `/api/sessions`) are recorded reds."""

    def test_the_session_list_is_bounded_and_paging_reaches_every_session_once(self):
        from mokata.ide.sessions import PAGE_MAX
        n = PAGE_MAX * 2 + 37
        sids, _ids = H.seed_timeline(self.repo, n)
        seen = []
        offset = 0
        for _page in range(n // PAGE_MAX + 2):          # bounded: an ignored offset cannot spin
            body = self.c.get("/api/sessions/list",
                              params={"offset": offset, "limit": PAGE_MAX}).json()
            self.assertEqual(body["total"], n)
            self.assertLessEqual(len(body["rows"]), PAGE_MAX)
            if not body["rows"]:
                break
            seen += [r["id"] for r in body["rows"]]
            offset += len(body["rows"])
        self.assertEqual(sorted(seen), sorted(sids))      # every row, and none twice
        self.assertEqual(len(seen), len(set(seen)))

    def test_the_session_list_takes_offset_and_limit_and_clamps_the_limit(self):
        from mokata.ide.sessions import PAGE_MAX
        H.seed_timeline(self.repo, PAGE_MAX + 5)
        r = self.c.get("/api/sessions/list", params={"offset": 0, "limit": PAGE_MAX + 1})
        self.assertIn(r.status_code, (200, 400), r.text)
        if r.status_code == 400:                     # refused by name is as good as clamped
            self.assertIn("note", r.json())
            r = self.c.get("/api/sessions/list", params={"offset": 0, "limit": PAGE_MAX})
        body = r.json()
        self.assertLessEqual(body["limit"], PAGE_MAX)
        self.assertEqual(body["offset"], 0)
        self.assertEqual(len(body["rows"]), PAGE_MAX)     # seeded past the limit: really clamped
        self.assertEqual(body["total"], PAGE_MAX + 5)


class TheMcpServerSurvivesItsDependencies(unittest.TestCase):
    """ST-1 — what can be pinned offline. The resolver-level case (a transitive dependency asking for a
    newer `mcp`) needs a network resolver and is not probed here."""

    def test_the_mcp_dependency_has_an_upper_bound_that_excludes_the_next_major(self):
        from mokata.mcp import sdk as MS
        with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as fh:
            toml = fh.read()
        m = re.search(r"dependencies = \['(mcp[^']+)'\]", toml)
        self.assertTrue(m, "no mcp requirement found")
        self.assertIn("<%d" % MS.SDK_MAJOR_CEILING, m.group(1))

    def test_every_install_seam_holds_the_mcp_ceiling(self):
        from mokata import install_route
        self.assertIn("mcp", install_route.HELD)

    def test_the_server_builds_and_lists_its_tools_against_the_installed_sdk(self):
        try:
            import mcp  # noqa: F401
        except ImportError:
            self.skipTest("the mcp SDK is not installed: cannot probe the server")
        from mokata.mcp import sdk as MS
        tools = asyncio.run(MS.build_server().list_tools())
        names = {t.name for t in tools}
        self.assertGreater(len(names), 20)
        self.assertIn("status", names)


if __name__ == "__main__":
    unittest.main()
