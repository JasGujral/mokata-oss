"""0.0.30 F1a — the review window's three credentials and the channels they travel (rows 1-10, 14).

Business rules — what must be true for the person:
  * Nothing that opens the window is on a command line, in a URL left in history, in a cookie
    another port could replay, or in what the model is told. The record's CONTROL token opens four
    routes (ping, focus, open, pair-link) and nothing else.
  * A pairing link is a one-time NONCE that makes a VIEWER session: used once (a GET never burns
    it), dead after 15 minutes or at exit, at most 64 outstanding. The browser launcher is handed an
    owner-only `file://` page under the temp dir; a person's terminal is shown a separate link.
  * A session is an HttpOnly cookie AND an API secret the page holds: the cookie alone reads
    nothing. The three loads a page makes by URL carry a single-use ticket for that exact URL.
  * `/open` decides nothing (no containment oracle); the page's contained read does.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import stat
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import _support  # noqa: F401  (puts src/ on the path)
import _ide_pair as IP

from mokata.ide import launch as L
from mokata.ide import server as S
from mokata.ide import appstate, pairing, web

POSIX = os.name != "nt"
PORT = 9988
BASE = f"http://127.0.0.1:{PORT}"
ORIGIN = {"Origin": BASE}
CONTROL = "control-token-for-the-pair-channel-tests-0123456789"


def _repo(d):
    from mokata.init import init_repo
    init_repo(root=d, profile="minimal", assume_yes=True, out=lambda *a, **k: None)
    os.makedirs(os.path.join(d, "src"), exist_ok=True)
    with open(os.path.join(d, "src", "a.py"), "w", encoding="utf-8") as fh:
        fh.write("a = 1\n")


def _client(root, port=PORT):
    from starlette.testclient import TestClient
    state = appstate.AppState(root, CONTROL, port, None, False)
    app = S.build_app(state)
    return TestClient(app, base_url=f"http://127.0.0.1:{port}", follow_redirects=False), state


class _Repo(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.d = os.path.realpath(self._t.name)
        _repo(self.d)
        self.c, self.state = _client(self.d)
        self.addCleanup(self.state.close)
        self.addCleanup(self._t.cleanup)


class _Live:
    """The real app on a real socket (the launcher talks HTTP to it)."""

    def __init__(self, root):
        import uvicorn
        self.port = IP_free_port()
        self.state = appstate.AppState(root, CONTROL, self.port, None, False)
        cfg = uvicorn.Config(S.build_app(self.state), host="127.0.0.1", port=self.port,
                             log_level="warning", lifespan="off")
        self.server = uvicorn.Server(cfg)
        self.thread = threading.Thread(target=lambda: asyncio.run(self.server.serve()),
                                       daemon=True)
        self.thread.start()
        end = time.monotonic() + 30
        while not self.server.started and time.monotonic() < end:
            time.sleep(0.02)
        self.rec = {"port": self.port, "token": CONTROL}

    def stop(self):
        self.state.close()
        self.server.should_exit = True
        self.thread.join(5)


def IP_free_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# ============================================================================== row 1

@unittest.skipUnless(POSIX, "a BROWSER recorder script needs a POSIX exec; Windows: the mirror leg")
class ArgvClean(unittest.TestCase):
    """Row 1 — the browser launcher's argv (what `ps` shows) holds a temp path: no nonce, no
    control token, no sid, no ticket, no handle — and not the repo's path."""

    def test_the_launcher_argv_is_a_temp_path_and_nothing_else(self):
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            _repo(d)
            live = _Live(d)
            self.addCleanup(live.stop)
            rec_dir = tempfile.mkdtemp(prefix="mk-f-argv-")
            self.addCleanup(__import__("shutil").rmtree, rec_dir, True)
            log = os.path.join(rec_dir, "argv.json")
            rec = os.path.join(rec_dir, "recorder")
            with open(rec, "w", encoding="utf-8") as fh:
                fh.write(f"#!{sys.executable}\nimport json, sys\n"
                         f"json.dump(sys.argv, open({log!r}, 'w'))\n")
            os.chmod(rec, 0o700)
            import webbrowser
            with mock.patch.dict(os.environ, {"BROWSER": rec}), \
                    mock.patch.object(webbrowser, "_tryorder", None), \
                    mock.patch.object(webbrowser, "_browsers", {}), \
                    mock.patch.object(L, "headless", return_value=False):
                opened = L._open(live.rec, {"focus": "S1", "open": "src/a.py", "line": 1},
                                 browser=True)
            self.assertTrue(opened)
            with open(log, encoding="utf-8") as fh:
                argv = json.load(fh)
            joined = " ".join(argv[1:])
            self.assertTrue(joined.startswith("file://"), argv)
            path = urlsplit(joined).path
            self.assertTrue(os.path.realpath(path).startswith(
                os.path.realpath(tempfile.gettempdir())), path)
            self.assertNotIn(d, joined, "the repo's path is in the launcher's argv")
            self.assertNotIn(CONTROL, joined)
            with live.state.pairing.lock:
                live_nonces = list(live.state.pairing.nonces)
            self.assertEqual(1, len(live_nonces))
            for bad in ("n=", "k=", "token", "mokata_ide_", "S1", "src/a.py"):
                self.assertNotIn(bad, joined, bad)


# ============================================================================== row 2

class FileIsPrivateAndOnce(unittest.TestCase):
    """Row 2 — the pairing page: its own 0700 dir, a 0600 file born private, a random name that is
    not the nonce, a proper `file://` URI; gone on use and at exit."""

    def test_the_page_is_private_randomly_named_and_a_valid_uri(self):
        nonce = "n" * 43
        d, uri = pairing.write_pair_page(PORT, nonce)
        self.addCleanup(pairing._remove_page_dir, d)
        self.assertTrue(os.path.basename(d).startswith(pairing.PAIR_DIR_PREFIX))
        path = urlsplit(uri).path
        from urllib.request import url2pathname
        f = url2pathname(path)
        self.assertTrue(os.path.isfile(f))
        self.assertNotIn(nonce, os.path.basename(f))
        self.assertNotIn(nonce, uri)
        if POSIX:
            self.assertEqual(0o700, stat.S_IMODE(os.stat(d).st_mode))
            self.assertEqual(0o600, stat.S_IMODE(os.stat(f).st_mode))
        else:
            from mokata import winacl
            self.assertEqual(1, winacl.acl_sddl(f).count("(A;"), winacl.acl_sddl(f))
        with open(f, encoding="utf-8") as fh:
            page = fh.read()
        self.assertIn(f'value="{nonce}"', page)
        self.assertIn('method="post"', page)
        self.assertNotIn("fetch(", page, "a pairing page navigates; it never fetches")

    def test_the_file_is_born_through_the_private_door(self):
        """POSIX mode bits cannot tell the private door from a plain 0600 temp (both are 0600);
        what differs is the ACL the door strips (a macOS inheritable allow entry, a Windows folder
        ACL). So the binding is on the door itself: the page's bytes are created by
        `winacl.create_private_file`, on every OS."""
        from mokata import winacl
        made = []
        real = winacl.create_private_file

        def spy(name, *a, **k):
            made.append(name)
            return real(name, *a, **k)
        with mock.patch.object(winacl, "create_private_file", spy):
            d, _uri = pairing.write_pair_page(PORT, "m" * 43)
        self.addCleanup(pairing._remove_page_dir, d)
        self.assertEqual(1, len(made), "the pairing page was not born through the private door")
        self.assertEqual(os.path.realpath(d), os.path.realpath(os.path.dirname(made[0])))

    def test_a_uri_with_a_space_and_a_drive_letter_round_trips(self):
        from pathlib import PureWindowsPath
        from urllib.request import url2pathname
        win = PureWindowsPath("C:/Users/a b/AppData/Local/Temp/mokata-pair-x/f.html").as_uri()
        self.assertEqual("file:///C:/Users/a%20b/AppData/Local/Temp/mokata-pair-x/f.html", win)
        with tempfile.TemporaryDirectory(prefix="mk f ") as spaced:
            with mock.patch.object(tempfile, "tempdir", spaced):
                d, uri = pairing.write_pair_page(PORT, "x" * 43)
            self.assertIn("%20", uri)
            self.assertTrue(os.path.isfile(url2pathname(urlsplit(uri).path)))
            pairing._remove_page_dir(d)

    def test_the_page_goes_on_use_and_at_exit(self):
        p = pairing.Pairing()
        used = p.mint({})
        d1, _ = pairing.write_pair_page(PORT, used)
        p.attach_page(used, d1)
        kept = p.mint({})
        d2, _ = pairing.write_pair_page(PORT, kept)
        p.attach_page(kept, d2)
        self.assertIsNotNone(p.redeem(used))
        self.assertFalse(os.path.exists(d1), "a used page stays on disk")
        self.assertTrue(os.path.exists(d2))
        p.close()
        self.assertFalse(os.path.exists(d2), "a page outlived its server")

    def test_a_sweep_removes_only_old_pages_of_ours(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = os.path.join(tmp, pairing.PAIR_DIR_PREFIX + "old")
            new = os.path.join(tmp, pairing.PAIR_DIR_PREFIX + "new")
            other = os.path.join(tmp, "someone-else")
            for x in (old, new, other):
                os.mkdir(x)
            past = time.time() - pairing.NONCE_TTL_S - 60
            os.utime(old, (past, past))
            os.utime(other, (past, past))
            self.assertEqual(1, pairing.sweep_pair_pages(tmp))
            self.assertEqual([False, True, True], [os.path.exists(x) for x in (old, new, other)])


# ============================================================================== row 3

class Once(_Repo):
    """Row 3 — a nonce is used once (even under a concurrent double POST), dies after 15 minutes,
    at most 64 are outstanding (the oldest dropped), and it only ever makes a viewer."""

    def test_a_concurrent_double_redeem_pairs_once(self):
        n = self.state.pairing.mint({})
        got, gate = [], threading.Barrier(8)

        def go():
            gate.wait()
            got.append(self.state.pairing.redeem(n))
        ts = [threading.Thread(target=go) for _ in range(8)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(1, sum(1 for g in got if g is not None))

    def test_the_second_post_of_one_nonce_is_refused(self):
        n = IP.nonce(self.c)
        self.assertEqual(200, IP.redeem(self.c, n).status_code)
        r = IP.redeem(self.c, n)
        self.assertEqual(401, r.status_code)
        self.assertIn("already used, has expired", r.text)

    def test_a_nonce_dies_after_fifteen_minutes(self):
        now = [1000.0]
        self.state.pairing.clock = lambda: now[0]
        n = self.state.pairing.mint({})
        now[0] += pairing.NONCE_TTL_S - 1
        self.assertTrue(self.state.pairing.peek(n))
        now[0] += 2
        self.assertFalse(self.state.pairing.peek(n))
        self.assertEqual(401, IP.redeem(self.c, n).status_code)

    def test_at_most_sixty_four_outstanding_the_oldest_dropped_memory_flat(self):
        first = self.state.pairing.mint({})
        for _ in range(10_000):
            self.state.pairing.mint({})
        self.assertEqual(pairing.NONCE_MAX, len(self.state.pairing.nonces))
        self.assertIsNone(self.state.pairing.redeem(first))

    def test_a_nonce_makes_a_viewer_never_a_terminal(self):
        IP.pair(self.c)
        for path in ("/api/term/input", "/api/term/resize", "/api/term/close"):
            r = self.c.post(path, json={"id": "x", "data": "a"}, headers=ORIGIN)
            self.assertEqual(403, r.status_code, path)
            self.assertEqual("TerminalLocked", r.json()["error"])
        self.assertEqual(403, self.c.get("/api/term/out", params={"id": "x"}).status_code)


# ============================================================================== row 4

class GetDoesNotBurn(_Repo):
    """Row 4 — a printed link's GET renders one button and never consumes; the POST does."""

    def test_get_twice_then_post_once(self):
        n = IP.nonce(self.c)
        for _ in range(2):
            r = self.c.get("/pair", params={"n": n})
            self.assertEqual(200, r.status_code)
            self.assertIn('<button type="submit" autofocus>', r.text)
            self.assertIn('method="post"', r.text)
            self.assertEqual("no-store", r.headers["cache-control"])
            self.assertEqual("no-referrer", r.headers["referrer-policy"])
            self.assertEqual("DENY", r.headers["x-frame-options"])
            self.assertNotIn("set-cookie", r.headers)
        self.assertEqual(200, IP.redeem(self.c, n).status_code)
        self.assertEqual(401, self.c.get("/pair", params={"n": n}).status_code)

    def test_origin_null_absent_and_ours_pair_another_is_refused(self):
        for origin in ("null", None, BASE):
            with self.subTest(origin=origin):
                self.assertEqual(200, IP.redeem(self.c, IP.nonce(self.c), origin=origin).status_code)
        n = IP.nonce(self.c)
        self.assertEqual(403, IP.redeem(self.c, n, origin="https://evil.example").status_code)
        self.assertTrue(self.state.pairing.peek(n), "a refused cross-origin post burned the nonce")

    def test_the_paired_answer_sets_a_strict_httponly_cookie_and_carries_the_secret(self):
        r = IP.pair(self.c)
        cookie = r.headers["set-cookie"]
        self.assertTrue(cookie.startswith(f"mokata_ide_{PORT}="), cookie)
        low = cookie.lower()
        for want in ("httponly", "samesite=strict", "path=/"):
            self.assertIn(want, low)
        self.assertTrue(IP.secret_of(r))
        self.assertNotIn(IP.secret_of(r), cookie, "the API secret is never the cookie")
        self.assertIn('<script src="/pair.js">', r.text)
        self.assertEqual("no-store", r.headers["cache-control"])


# ============================================================================== row 5

def _concrete(path):
    return re.sub(r"\{[^}]+\}", "x", path)


async def _stub_handler(_request):
    from starlette.responses import PlainTextResponse
    return PlainTextResponse("stub")


class _Stubbed(_Repo):
    """Every handler but the pairing door's (`/pair`, `/pair.js`, `/api/pair-link`) is a stub
    behind the REAL guard. A row that judges the DOOR route by route must red when a door is
    wrongly opened — never run the route (a stream that never ends hangs the test instead of
    failing it; a health action or an update check acts)."""

    def setUp(self):
        from mokata.ide import routes as R
        real = R.Registry.register

        def stubbed(reg, path, handler, **kw):
            keep = path in ("/pair", "/pair.js", "/api/pair-link")   # pairing must really pair
            return real(reg, path, handler if keep else _stub_handler, **kw)
        with mock.patch.object(R.Registry, "register", stubbed):
            super().setUp()


class ControlTierIsClosed(_Stubbed):
    """Row 5 — the control token opens the four control routes, and is refused (401) on every other
    route the registry mounts (the set is derived, not typed). Judged on stubs (`_Stubbed`)."""

    def test_the_control_token_opens_exactly_the_control_routes(self):
        table = self.c.app.state.registry.table()
        control = {r["path"] for r in table if r["control"]}
        self.assertEqual(set(web.CONTROL_ROUTES), control)
        hdr = {"X-Mokata-Token": CONTROL}
        seen = 0
        for r in table:
            # 0.0.31 S4: the opaque Mermaid frame's scripts (derived from its document) are code
            # served with no credential at all, like `/pair.js`
            if r["path"] in ("/pair", "/pair.js") + web.FRAME_SCRIPTS:
                continue                                       # no credential at all: the nonce is
            path = _concrete(r["path"])
            with self.subTest(route=f"{r['method']} {r['path']}"):
                if r["method"] == "GET":
                    resp = self.c.get(path, headers=hdr)
                else:
                    resp = self.c.post(path, json={}, headers=dict(hdr, **ORIGIN))
                if r["path"] in control:
                    self.assertNotIn(resp.status_code, (401, 403), resp.text[:200])
                elif r["kind"] == "hook" and r["method"] == "POST":
                    self.assertIn(resp.status_code, (401, 403), resp.text[:200])
                else:
                    self.assertEqual(401, resp.status_code, resp.text[:200])
                seen += 1
        self.assertGreater(seen, 50)


class ControlTokenIsHeaderOnly(_Repo):
    """Row 5, the real handlers — the control token is never a cookie or a query, and a viewer
    session cannot mint pairing links."""

    def test_the_control_token_is_never_a_cookie_or_a_query(self):
        self.c.cookies.set(self.state.cookie, CONTROL)
        self.assertEqual(401, self.c.get("/api/state").status_code)
        self.c.cookies.clear()
        self.assertEqual(401, self.c.get("/api/state", params={"t": CONTROL}).status_code)
        self.assertEqual(401, self.c.get("/pair", params={"t": CONTROL}).status_code)

    def test_a_viewer_session_cannot_mint_pairing_links(self):
        IP.pair(self.c)
        r = self.c.post("/api/pair-link", json={"file": True}, headers=ORIGIN)
        self.assertEqual(401, r.status_code)


# ============================================================================== row 6

class CookieAloneIsRefused(_Stubbed):
    """Row 6 — the cookie without the API secret reads nothing, on every `/api/*` route the registry
    mounts. Judged on stubs (`_Stubbed`): an admitted `/api/events` would otherwise never end."""

    def test_the_cookie_alone_is_refused_on_every_api_route(self):
        IP.pair(self.c)
        self.c.headers.pop(IP.SESSION_HEADER)
        table = self.c.app.state.registry.table()
        n = 0
        for r in table:
            if not r["path"].startswith("/api/") or r["path"] == "/api/pair-link":
                continue
            path = _concrete(r["path"])
            with self.subTest(route=f"{r['method']} {r['path']}"):
                resp = (self.c.get(path) if r["method"] == "GET"
                        else self.c.post(path, json={}, headers=ORIGIN))
                if r["kind"] == "hook":
                    self.assertIn(resp.status_code, (401, 403))
                else:
                    self.assertEqual(401, resp.status_code, resp.text[:200])
                n += 1
        self.assertGreater(n, 40)

    def test_a_wrong_or_borrowed_secret_is_refused_on_every_api_route(self):
        # The cookie with a secret of the right shape that is not ITS secret reads nothing: a
        # made-up value, and a second session's real secret. (F verify round 2, L3: dropping the
        # compare of the secret's value survived every test while dropping the secret did not.)
        IP.pair(self.c)
        other = self.c.app.state.ide.pairing.new_session()[1]
        made_up = "x" * len(other)
        table = self.c.app.state.registry.table()
        for label, secret in (("made-up", made_up), ("borrowed", other)):
            self.c.headers[IP.SESSION_HEADER] = secret
            n = 0
            for r in table:
                if not r["path"].startswith("/api/") or r["path"] == "/api/pair-link":
                    continue
                path = _concrete(r["path"])
                with self.subTest(secret=label, route=f"{r['method']} {r['path']}"):
                    resp = (self.c.get(path) if r["method"] == "GET"
                            else self.c.post(path, json={}, headers=ORIGIN))
                    if r["kind"] == "hook":
                        self.assertIn(resp.status_code, (401, 403))
                    else:
                        self.assertEqual(401, resp.status_code, resp.text[:200])
                    n += 1
            self.assertGreater(n, 40)


class CookieAloneAndTickets(_Repo):
    """Row 6 — a ticket is for one exact URL, one session, once, for ten minutes."""

    def _ticket(self, c, url):
        r = c.post("/api/ticket", json={"path": url}, headers=ORIGIN)
        self.assertEqual(200, r.status_code, r.text)
        return r.json()["ticket"]

    def test_a_ticket_is_bound_to_its_url_its_session_and_one_use(self):
        IP.pair(self.c)
        url = "/api/image/raw?client=t1"          # never the stream: admitted, it never ends
        k = self._ticket(self.c, url)
        secret = self.c.headers.pop(IP.SESSION_HEADER)
        # another path, same session → refused (and the ticket is spent by the try). The other
        # path is another TICKET route with the same query, so only the path binding refuses it
        # (`/api/state` takes no ticket at all and would refuse with or without the binding).
        self.assertEqual(401, self.c.get("/api/explain/page",
                                         params={"client": "t1", "k": k}).status_code)
        self.assertEqual({}, self.state.pairing.tickets,
                         "the try on another path did not spend the ticket")
        k = self._ticket_with(secret, url)
        self.assertEqual(401, self.c.get("/api/state", params={"k": k}).status_code)
        k = self._ticket_with(secret, url)
        self.assertEqual(401, self.c.get("/api/image/raw",
                                         params={"client": "t2", "k": k}).status_code)
        # another session's cookie → refused
        k = self._ticket_with(secret, url)
        from starlette.testclient import TestClient
        other = TestClient(self.c.app, base_url=BASE, follow_redirects=False)
        IP.pair(other)
        other.headers.pop(IP.SESSION_HEADER)
        self.assertEqual(401, other.get("/api/image/raw",
                                         params={"client": "t1", "k": k}).status_code)
        # expired → refused
        now = [time.time()]
        self.state.pairing.clock = lambda: now[0]
        k = self._ticket_with(secret, url)
        now[0] += pairing.TICKET_TTL_S + 1
        self.assertEqual(401, self.c.get("/api/image/raw",
                                         params={"client": "t1", "k": k}).status_code)
        self.state.pairing.clock = time.time

    def _ticket_with(self, secret, url):
        r = self.c.post("/api/ticket", json={"path": url},
                        headers=dict(ORIGIN, **{IP.SESSION_HEADER: secret}))
        return r.json()["ticket"]

    def test_a_ticket_works_once_on_its_url(self):
        IP.pair(self.c)
        with open(os.path.join(self.d, "src", "p.svg"), "w", encoding="utf-8") as fh:
            fh.write('<svg xmlns="http://www.w3.org/2000/svg"/>')
        url = "/api/image/raw?path=src/p.svg"
        k = self._ticket(self.c, url)
        secret = self.c.headers.pop(IP.SESSION_HEADER)
        first = self.c.get(url + "&k=" + k)
        self.assertNotEqual(401, first.status_code, first.text[:200])
        self.assertEqual(401, self.c.get(url + "&k=" + k).status_code, "a ticket was used twice")
        self.assertTrue(secret)

    def test_a_ticket_is_only_for_the_three_url_loads(self):
        IP.pair(self.c)
        for bad in ("/api/state", "http://evil.example/api/events", "/api/term/out?id=x"):
            r = self.c.post("/api/ticket", json={"path": bad}, headers=ORIGIN)
            self.assertEqual(400, r.status_code, bad)


# ============================================================================== row 7

class OpenIsNoOracle(_Repo):
    """Row 7 — `/open` answers an inside, an outside and an absent path the same way."""

    def test_the_same_redirect_for_inside_outside_and_absent(self):
        IP.pair(self.c)
        shapes = set()
        for p in ("src/a.py", "/etc/passwd", "../../outside.py", "no/such/file.py"):
            r = self.c.get("/open", params={"path": p, "line": "3"})
            self.assertEqual(303, r.status_code, p)
            loc = r.headers["location"]
            q = parse_qs(urlsplit(loc).query)
            self.assertEqual(p, q["open"][0])
            shapes.add((r.status_code, urlsplit(loc).path, tuple(sorted(q)), len(r.content)))
        self.assertEqual(1, len(shapes), shapes)


# ============================================================================== row 8

class NoCredentialToTheModel(unittest.TestCase):
    """Row 8 — what the review-window hook hands the model names the window's address only."""

    def test_line_carries_no_link_and_the_hook_context_no_credential(self):
        from mokata import hook_cli
        from mokata import hook_io, hook_prompt
        minted = []

        def link():
            minted.append("http://127.0.0.1:1/pair?n=" + "N" * 43)
            return minted[-1]
        launched = L.Launched("http://127.0.0.1:1/", True, False, False, link=link)
        line = launched.line()
        self.assertEqual("mokata ide opened: http://127.0.0.1:1/ — if no window appeared, run "
                         "`mokata ide` in your own terminal", line)
        self.assertEqual([], minted, "line() minted a link")
        self.assertNotIn("link", repr(launched))
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            out = io.StringIO()
            with mock.patch("mokata.ide.launch.open_or_focus", return_value=launched), \
                    mock.patch.object(hook_io, "_read_stdin_bounded", return_value=json.dumps(
                        {"cwd": d, "session_id": "S7", "prompt": "/mokata:review-window"})), \
                    redirect_stdout(out):
                self.assertEqual(0, hook_prompt.user_prompt_submit_main([]))
            ctx = json.loads(out.getvalue())["hookSpecificOutput"]["additionalContext"]
        self.assertIn("http://127.0.0.1:1/", ctx)
        for bad in ("/pair", "n=", "N" * 20, "file://", "token"):
            self.assertNotIn(bad, ctx, bad)
        self.assertEqual([], minted, "the hook path minted a link for the model")


# ============================================================================== row 9

def _read_pty_until(master, needles, timeout=10.0):
    """Everything a pty's master end yields until each of `needles` has been seen (or `timeout`)."""
    import select
    import time
    got, end = b"", time.monotonic() + timeout
    while time.monotonic() < end:
        text = got.decode("utf-8", "replace")
        if all(n in text for n in needles):
            break
        ready, _w, _x = select.select([master], [], [], 0.2)
        if ready:
            try:
                chunk = os.read(master, 65536)
            except OSError:
                break
            if not chunk:
                break
            got += chunk
    return got.decode("utf-8", "replace")


class LinkOnlyToATerminal(unittest.TestCase):
    """Row 9 — `say` prints a separate one-time link only to a person's terminal; to a pipe, the
    command to run."""

    def _launched(self, minted):
        def link():
            minted.append(f"http://127.0.0.1:1/pair?n=L{len(minted)}" + "x" * 40)
            return minted[-1]
        return L.Launched("http://127.0.0.1:1/", True, False, True, link=link)

    def test_a_pipe_gets_the_command_and_no_link(self):
        minted, out = [], io.StringIO()
        self._launched(minted).say(out)
        text = out.getvalue()
        self.assertEqual([], minted)
        self.assertNotIn("/pair", text)
        self.assertIn("run `mokata ide` in your own terminal", text)

    @unittest.skipUnless(POSIX, "a POSIX pty; the Windows ConPTY leg needs pywinpty (mirror)")
    def test_a_terminal_gets_a_separate_one_time_link(self):
        import pty
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        out = os.fdopen(slave, "w", encoding="utf-8")
        self.addCleanup(out.close)
        minted = []
        self._launched(minted).say(out)
        out.flush()
        # A pty hands a reader what it has so far: ONE read returned only the first line on the Linux
        # runner (0.0.30 W5, probe 45787891429). Read until everything expected has arrived, bounded.
        got = _read_pty_until(master, ["mokata ide opened: http://127.0.0.1:1/",
                                       "If your browser shows an error or a blank page"] + minted)
        self.assertEqual(1, len(minted))
        self.assertIn(minted[0], got)
        self.assertIn("If your browser shows an error or a blank page", got)
        self.assertIn("mokata ide opened: http://127.0.0.1:1/", got)


# ============================================================================== row 10

class Encoded(_Repo):
    """Row 10 (ST-14) — a target with URL metacharacters rides the nonce and lands exactly."""

    def test_metacharacters_round_trip(self):
        # `?` is illegal in a Windows file name; every other URL metacharacter stays
        rel = "src/a b&c#d%e" + ("" if os.name == "nt" else "?") + "f+g é.py"
        with open(os.path.join(self.d, *rel.split("/")), "w", encoding="utf-8") as fh:
            fh.write("x = 1\n")
        r = IP.pair(self.c, open=rel, line=4, col=2)
        target = IP.target_of(r)
        q = parse_qs(urlsplit(target).query)
        self.assertEqual([rel], q["open"])
        self.assertEqual((["4"], ["2"]), (q["line"], q["col"]))
        loc = self.c.get("/open", params={"path": rel, "line": "4"}).headers["location"]
        self.assertEqual([rel], parse_qs(urlsplit(loc).query)["open"])


# ============================================================================== row 14

@unittest.skipUnless(POSIX and hasattr(os, "getuid") and os.getuid() != 0,
                     "an unreadable dir needs POSIX modes and a non-root user")
class FallbackLink(_Repo):
    """Row 14 — the pairing page cannot be read (a sandboxed browser, a declined folder prompt):
    the terminal's separate link is the way in, and it works."""

    def test_an_unreadable_page_and_the_terminal_link_that_works(self):
        n = self.state.pairing.mint({})
        d, uri = pairing.write_pair_page(PORT, n)
        self.state.pairing.attach_page(n, d)
        os.chmod(d, 0)
        self.addCleanup(os.chmod, d, 0o700)
        from urllib.request import url2pathname
        with self.assertRaises(PermissionError):
            open(url2pathname(urlsplit(uri).path), encoding="utf-8").read()
        link = IP.nonce(self.c)                       # what `say` prints at a terminal
        r = IP.redeem(self.c, link)
        self.assertEqual(200, r.status_code)
        self.c.headers[IP.SESSION_HEADER] = IP.secret_of(r)
        self.assertEqual(200, self.c.get("/api/state").status_code)


if __name__ == "__main__":
    unittest.main()
