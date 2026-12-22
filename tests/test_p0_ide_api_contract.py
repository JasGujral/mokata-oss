"""0.0.26 P0 — ID-API-CONTRACT: the IDE's route registry, its versioned HTTP contract, and the
frontend feature registry (commands, panels, keybindings).

Business rules — what must be true for the people building on the IDE (and so for its users):
  * The contract IS the app: every route the server answers is in the contract and every contract
    entry is answered — a route added without its contract entry (or the reverse) fails here.
  * Every answer matches its declared shape: each entry's probes are sent to the app booted on a
    real fixture repo (or the SAMPLE, where a real call would go online or start work), and the
    status, the media type and the JSON body are held to the entry.
  * A feature adds routes with ONE new module — and those routes sit behind the very same doors
    (Host check, pairing, Origin check on a POST) as the core's. Two owners of one path+method are
    refused when the app is built, naming both.
  * A feature adds frontend with ONE new file under static/features/: the page loads it (after the
    core views, before boot), only whitelisted names are served, and it meets the same no-markup
    bar as every other script.
  * Commands and keys are a registry: a key two owners want — or one the core already handles —
    is refused at registration, naming both, and nothing is half-registered. ⌘P and Ctrl+P are
    one key.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

import _support  # noqa: F401  (puts src/ on the path)
from _ide_pair import pair as _pair  # 0.0.30 F1: a nonce -> a viewer session
from _ide_follow import Following

from mokata.ide import contract as C
from mokata.ide import snapshots as S
from mokata.init import init_repo

STATIC = Path(__file__).resolve().parents[1] / "src" / "mokata" / "ide" / "static"
TOKEN, PORT = "tok", 9999
BASE = f"http://127.0.0.1:{PORT}"
ORIGIN = {"Origin": BASE}
_MEDIA = {"json": "application/json", "html": "text/html", "text": "text/plain",
          "js": "text/javascript", "css": "text/css", "svg": "image/svg+xml", "image": "image/",
          "sse": "text/event-stream"}

CORE = ("def parse(text):\n    if not text:\n        return []\n"
        "    return [p.strip() for p in text.split(',')]\n\n\ndef total(text):\n"
        "    return len(parse(text))\n")


def _png(w, h, fill=True):
    import struct
    import zlib

    def chunk(t, body):
        return struct.pack(">I", len(body)) + t + body + struct.pack(">I", zlib.crc32(t + body))
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    if fill:
        out += chunk(b"IDAT", zlib.compress((b"\0" + b"\x20\xc0\x60" * w) * h))
    return out + chunk(b"IEND", b"")


#: assets/huge.png is a header for a 20000x20000 image (a few dozen bytes on disk): "too large to diff".
_IMAGES = {"assets/dot.png": _png(4, 4), "assets/huge.png": _png(20000, 20000, fill=False),
           "assets/fake.png": b"<html><script>alert(1)</script></html>"}


def _silent(*_a, **_k):
    pass


def _git(d, *a):
    subprocess.run(["git", "-C", d, *a], check=True, capture_output=True, stdin=subprocess.DEVNULL)


def _write(d, rel, text):
    p = os.path.join(d, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def fixture(d: str) -> None:
    """A small git repo with mokata initialised, one test, and one session (S-1) that edited a
    file — enough for every route to answer with data rather than an empty shape."""
    _git(d, "init", "-q", "-b", "main")
    _git(d, "config", "user.email", "t@t")
    _git(d, "config", "user.name", "t")
    init_repo(root=d, profile="standard", assume_yes=True, out=_silent)
    _write(d, "src/app/core.py", CORE)
    _write(d, "tests/test_core.py",
           "from app.core import parse\n\n\ndef test_parse():\n    assert parse('a') == ['a']\n")
    for rel, data in _IMAGES.items():                # P9: the image routes' probes need real files
        os.makedirs(os.path.join(d, "assets"), exist_ok=True)
        with open(os.path.join(d, *rel.split("/")), "wb") as fh:
            fh.write(data)
    _git(d, "add", "-A")
    _git(d, "commit", "-qm", "init")
    path = os.path.join(d, "src", "app", "core.py")
    S.capture_before_first_write(d, path, "S-1", "R-1")
    _write(d, "src/app/core.py", CORE + "\n\ndef extra():\n    return total('a')\n")
    S.capture(d, path, S.AFTER, "S-1", "R-1")


def client(root: str, demo: bool = False, features=None):
    from starlette.testclient import TestClient
    from mokata.ide.server import build_app
    from mokata.ide.appstate import AppState
    state = AppState(root, TOKEN, PORT, None, demo)
    app = build_app(state) if features is None else build_app(state, features=features)
    c = TestClient(app, base_url=BASE, follow_redirects=False)
    _pair(c)
    # 0.0.29 D5 `CI-TIMING-LOWS-0028`: a jobbed route is read the way the PAGE reads it — through
    # its 202 handle to the final answer (`_ide_follow.Following`). A probe that means to see the
    # 202 sets `sync_ms` itself, which `Following` honours. Before, a slow runner answered
    # `/api/impact` with 202 and the probe graded the box's speed, not the contract.
    return Following(c), app, state


@contextlib.contextmanager
def unlocked(c, state):
    """0.0.32 H7b (EXPLAIN-HANDOFF-NO-GRANT): `c` holds a LIVE terminal unlock for the block — the
    unlock cookie, and the pairing's grant judged live — then neither (a class-level client)."""
    from unittest import mock
    import time
    c.cookies.set(state.unlock_cookie, "unlock-cookie")
    try:
        with mock.patch.object(type(state.pairing), "live", return_value=time.time() + 60):
            yield
    finally:
        c.cookies.delete(state.unlock_cookie)


def send(c, entry, probe):
    """Send one probe of a contract entry; returns the response (the SSE stream: its head)."""
    path = entry["path"]
    for k, v in probe.get("path", {}).items():
        path = path.replace("{" + k + "}", v)
    if entry["path"] == "/pair":
        # 0.0.30 F1: `{nonce}` is a fresh one-time nonce, `{control}` the record's control token
        # (which must open nothing here). A probe runs as a fresh browser, then re-pairs.
        from _ide_pair import nonce, state_of, unpair
        fill = {"{nonce}": nonce(c), "{control}": state_of(c).control}
        unpair(c)
        try:
            if entry["method"] == "GET":
                return c.get(path, params={k: fill.get(v, v)
                                           for k, v in probe.get("query", {}).items()})
            raw = probe["raw"]
            for k, v in fill.items():
                raw = raw.replace(k, v)
            hdr = {"Content-Type": "application/x-www-form-urlencoded",
                   "Origin": probe.get("origin", ORIGIN["Origin"])}
            return c.post(path, content=raw.encode(), headers=hdr)
        finally:
            _pair(c)           # leave the client paired for the next probe
    if probe.get("control"):
        # a control-token call (the launcher, the MCP tools): the header, no session, no Origin
        from _ide_pair import SESSION_HEADER, state_of
        saved_cookies, saved = dict(c.cookies), c.headers.pop(SESSION_HEADER, None)
        c.cookies.clear()
        try:
            hdr = {"X-Mokata-Token": state_of(c).control}
            if entry["method"] == "GET":
                return c.get(path, params=probe.get("query"), headers=hdr)
            return c.post(path, json=probe.get("body", {}), headers=hdr)
        finally:
            c.cookies.update(saved_cookies)
            if saved is not None:
                c.headers[SESSION_HEADER] = saved
    if entry.get("kind") == "stream" and entry["path"] == "/api/events":
        with c.stream("GET", path, params=probe.get("query")) as r:
            first = next(r.iter_lines())
            r.status_line, r.first_line = r.status_code, first
            return r
    if entry["method"] == "GET":
        return c.get(path, params=probe.get("query"))
    if "raw" in probe:
        return c.post(path, content=probe["raw"].encode(), headers=ORIGIN)
    return c.post(path, json=probe.get("body", {}), headers=ORIGIN)


@contextlib.contextmanager
def person_state(probe, root, server=None):
    """The person's side a probe needs (`contract.py`: `person`), in a temporary home — never the
    real one — with `"{proposal}"` in its body replaced by a pending proposal made for it. A probe
    with no `person` is yielded unchanged. 0.0.30 W1: lane B's passphrase made 403 (a wrong answer)
    and 423 (locked out) answers of `POST /api/approvals/decide`; neither is reachable from the repo
    alone, so they were declared and never probed. 0.0.30 D25: `window-budget-spent` — the window's
    one passphrase budget (`AppState.passphrase_door`, the `server` here) spent, so decide answers
    429 and asks B nothing; the budget is given back after the probe."""
    state = probe.get("person")
    if not state:
        yield probe
        return
    if state not in ("passphrase-set", "passphrase-locked", "window-budget-spent"):
        raise AssertionError(f"unknown person state {state!r} in a contract probe")
    import _tr_support as T
    from mokata import approval
    from mokata import human_acts as H
    with T.temp_home() as home:
        T.set_pass(home)
        if state == "passphrase-locked":
            for i in range(H.MAX_WRONG):
                H.passphrase_check(f"probe guess {i}", route="ide")
            assert H.passphrase_check(route="ide").locked_until, "the lockout did not take"
        door = server.passphrase_door if server is not None else None
        if state == "window-budget-spent":
            assert door is not None, "a window-budget probe needs the server's state"
            used, door.used = door.used, door.tries
        p = approval.propose(root, tool="remember", args={"n": 1}, run_id="R-1",
                             target="memory:probe", summary="a contract probe",
                             preview="a contract probe")
        body = {k: (p.proposal_id if v == "{proposal}" else v)
                for k, v in probe.get("body", {}).items()}
        try:
            yield dict(probe, body=body)
        finally:
            if state == "window-budget-spent":
                door.used = used


def check(resp, entry, probe, schemas):
    """Every way an answer breaks its contract entry ([] = it holds)."""
    want = probe["status"]
    where = f"{entry['method']} {entry['path']} {probe}"
    if resp.status_code != want:
        return [f"{where}: status {resp.status_code} (contract says {want}): "
                f"{getattr(resp, 'text', '')[:200] if entry['kind'] != 'stream' else ''}"]
    spec = entry["responses"].get(str(want))
    if spec is None:
        return [f"{where}: status {want} is not declared in `responses`"]
    media = spec["media"]
    if media == "redirect":
        return [] if resp.headers.get("location") else [f"{where}: a redirect with no Location"]
    if media == "empty":
        return [] if not resp.content else [f"{where}: expected an empty body"]
    ctype = resp.headers.get("content-type", "")
    if not ctype.startswith(_MEDIA[media]):
        return [f"{where}: content-type {ctype!r}, contract says {media}"]
    if media == "sse":
        return [] if resp.first_line.startswith(("event:", "id:", "data:", ":")) else \
            [f"{where}: not an event stream: {resp.first_line!r}"]
    if media != "json":
        return []
    return [f"{where}: {e}" for e in C.validate(resp.json(), spec.get("schema", {}), schemas)]


def app_routes(app):
    """{(path, method)} the starlette app actually answers (HEAD is starlette's GET twin)."""
    out = set()
    for r in app.routes:
        for m in r.methods or ():
            if m != "HEAD":
                out.add((r.path, m))
    return out


class _Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._t = tempfile.TemporaryDirectory()
        cls.d = os.path.realpath(cls._t.name)
        fixture(cls.d)
        cls.contract = C.load()

    @classmethod
    def tearDownClass(cls):
        cls._t.cleanup()


# ===================================================================== the contract is the app

class TheContractIsTheApp(_Fixture):

    def test_every_served_route_is_in_the_contract_and_every_entry_is_served(self):
        _c, app, _s = client(self.d)
        served = app_routes(app)
        listed = set(C.route_index(self.contract))
        self.assertEqual(set(), served - listed, "routes served with no contract entry")
        self.assertEqual(set(), listed - served, "contract entries no route answers")
        self.assertGreaterEqual(len(listed), 55)

    def test_the_registry_table_is_what_starlette_mounted(self):
        _c, app, _s = client(self.d)
        table = {(r["path"], r["method"]) for r in app.state.registry.table()}
        self.assertEqual(app_routes(app), table)

    def test_every_entry_declares_kind_params_responses_and_a_probe_per_status(self):
        idx = C.route_index(self.contract)
        for (path, method), e in idx.items():
            with self.subTest(route=f"{method} {path}"):
                self.assertIn(e["kind"], ("page", "static", "json", "read", "action", "stream",
                                          "hook"))
                self.assertIsInstance(e.get("params"), dict)
                self.assertTrue(e.get("probes"), "a route nobody probes is a route nobody checks")
                probed = {str(p["status"]) for p in e["probes"]}
                self.assertEqual(set(e["responses"]), probed,
                                 "every declared status is probed, every probed status declared")

    def test_the_doors_in_the_contract_are_the_doors_registered(self):
        """0.0.30 F1: which routes the CONTROL token opens and which are the person's (`human`)
        tier are declared in the contract and are exactly what the registry mounted."""
        from mokata.ide.routes import TICKET_PATHS
        _c, app, _s = client(self.d)
        table = app.state.registry.table()
        idx = C.route_index(self.contract)
        for r in table:
            e = idx[(r["path"], r["method"])]
            with self.subTest(route=f"{r['method']} {r['path']}"):
                self.assertEqual(bool(e.get("control")), r["control"])
                self.assertEqual(e.get("tier", "viewer"), r["tier"])
        self.assertEqual({"/api/ping", "/api/focus", "/api/open", "/api/pair-link"},
                         {r["path"] for r in table if r["control"]})
        self.assertEqual(set(TICKET_PATHS), {r["path"] for r in table if r["ticket"]})
        self.assertEqual({"/api/term/open", "/api/term/input", "/api/term/resize",
                          "/api/term/close", "/api/term/out"},
                         {r["path"] for r in table if r["tier"] == "human"})

    def test_the_kinds_in_the_contract_are_the_kinds_registered(self):
        _c, app, _s = client(self.d)
        reg = {(r["path"], r["method"]): r["kind"] for r in app.state.registry.table()}
        for key, e in C.route_index(self.contract).items():
            self.assertEqual(reg[key], e["kind"], key)

    def test_the_contract_is_versioned_and_says_how_to_add_a_route(self):
        with open(C.CORE_FILE, encoding="utf-8") as fh:
            core = json.load(fh)
        self.assertIsInstance(core["version"], int)
        how = " ".join(core["how_to_add_a_route"])
        for needle in ("features/", "routes(reg, ctx)", ".contract.json", "probe"):
            self.assertIn(needle, how)


class EveryAnswerMatchesItsShape(_Fixture):

    def test_every_probe_answers_as_the_contract_says(self):
        real, _a, real_state = client(self.d)
        demo, _a2, _s2 = client(tempfile.gettempdir(), demo=True)
        errs = []
        n = 0
        for e in self.contract["routes"]:
            for p in e["probes"]:
                with person_state(p, self.d, real_state) as p:
                    resp = send(demo if p.get("demo") else real, e, p)
                    errs.extend(check(resp, e, p, self.contract["schemas"]))
                n += 1
        self.assertEqual([], errs)
        self.assertGreaterEqual(n, 70)

    def test_a_jobbed_probe_that_answers_202_first_still_validates_against_the_200_shape(self):
        """0.0.29 D5: the impact computation is HELD until the client has been told 202 (an event
        the test controls, never a clock), so the first reply is the job handle on every box —
        and the probe still grades the 200 contract, because it follows the handle like the page."""
        import threading
        from unittest import mock
        c, _a, state = client(self.d)
        entry = next(e for e in self.contract["routes"] if e["path"] == "/api/impact")
        probe = next(p for p in entry["probes"] if p["status"] == 200)
        told_202, statuses = threading.Event(), []
        inner = c._c
        real_get = inner.get

        def spy_get(url, *a, **kw):
            r = real_get(url, *a, **kw)
            statuses.append(r.status_code)
            if r.status_code == 202:
                told_202.set()
            return r
        real_impact = state.source.impact

        def held_impact(*a, **kw):
            told_202.wait(120)
            return real_impact(*a, **kw)
        with mock.patch.object(inner, "get", spy_get), \
                mock.patch.object(state.source, "impact", held_impact):
            resp = send(c, entry, probe)
        self.assertEqual(202, statuses[0], statuses)
        self.assertEqual(200, resp.status_code, statuses)
        self.assertEqual([], check(resp, entry, probe, self.contract["schemas"]))

    def test_a_changed_answer_shape_is_caught(self):
        """The validator is not a rubber stamp: a dropped key and a wrong type are named."""
        s = {"type": "object", "required": ["files"], "properties": {
            "files": {"type": "array", "items": {"type": "object", "required": ["path"],
                                                 "properties": {"path": {"type": "string"}}}}}}
        self.assertEqual([], C.validate({"files": [{"path": "a"}]}, s, {}))
        self.assertTrue(C.validate({}, s, {}))
        self.assertTrue(C.validate({"files": [{"path": 3}]}, s, {}))
        self.assertTrue(C.validate({"files": [{}]}, s, {}))
        self.assertTrue(C.validate({"x": 1}, {"$ref": "#/schemas/Error"}, self.contract["schemas"]))


# ===================================================================== a feature is one module

def _feature(name, path, kind="json", methods=None, handler=None):
    mod = types.ModuleType(f"fake_{name}")

    def routes(reg, ctx):
        h = handler or (lambda r: {"feature": name, "q": ctx.q(r, "x")})
        reg.register(path, h, kind=kind, feature=name, **({"methods": methods} if methods else {}))
    mod.routes = routes
    return mod


class AFeatureIsOneModuleBehindTheSameDoors(_Fixture):

    def test_a_feature_route_is_served_with_no_edit_to_the_server(self):
        from mokata.ide.routes import feature_modules
        c, app, _s = client(self.d, features=feature_modules() + [_feature("demo-x", "/api/x")])
        self.assertEqual({"feature": "demo-x", "q": "1"}, c.get("/api/x?x=1").json())
        self.assertIn(("/api/x", "GET"), app_routes(app))

    def test_a_feature_route_is_paired_host_checked_and_origin_checked(self):
        from starlette.responses import JSONResponse

        async def act(_r):
            return JSONResponse({"did": True})
        feats = [_feature("r", "/api/x"), _feature("w", "/api/y", kind="action", handler=act)]
        c, _app, _s = client(self.d, features=feats)
        self.assertEqual(200, c.get("/api/x").status_code)
        self.assertEqual(403, c.get("/api/x", headers={"Host": "evil.example:9999"}).status_code)
        self.assertEqual(403, c.post("/api/y", json={},
                                     headers={"Origin": "https://evil.example"}).status_code)
        self.assertEqual(403, c.post("/api/y", json={}).status_code, "no Origin, no token")
        self.assertEqual(200, c.post("/api/y", json={}, headers=ORIGIN).status_code)
        c.cookies.clear()
        self.assertEqual(401, c.get("/api/x").status_code, "a feature route skipped pairing")

    def test_a_json_feature_read_gets_the_core_error_discipline(self):
        def bad(r):
            from mokata.ide.web import BadRequest
            raise BadRequest("give me an x")
        c, _a, _s = client(self.d, features=[_feature("b", "/api/bad", handler=bad)])
        r = c.get("/api/bad")
        self.assertEqual((400, "BadRequest"), (r.status_code, r.json()["error"]))

    def test_two_owners_of_one_route_are_refused_naming_both(self):
        from mokata.ide.routes import RouteConflict, feature_modules
        cases = (([_feature("thief", "/api/state")], "'core'"),
                 (feature_modules() + [_feature("thief", "/api/manifest")], "'manifest'"),
                 ([_feature("a", "/api/z"), _feature("thief", "/api/z")], "'a'"))
        for feats, first in cases:
            with self.subTest(first=first), self.assertRaises(RouteConflict) as cm:
                client(self.d, features=feats)
            self.assertIn(first, str(cm.exception))
            self.assertIn("'thief'", str(cm.exception))

    def test_a_route_registered_off_the_kind_rules_is_refused(self):
        from mokata.ide.routes import Registry, RouteConflict
        reg = Registry()
        for kw in ({"kind": "json", "methods": ("POST",)}, {"kind": "nope"},
                   {"kind": "action", "hook": True}, {"kind": "action", "job": "graph.view"},
                   {"kind": "json", "job": "no.such.kind"}, {"kind": "json", "job_label": str}):
            with self.subTest(kw=kw), self.assertRaises(RouteConflict):
                reg.register("/api/q", lambda r: {}, feature="f", **kw)
        with self.assertRaises(RouteConflict):
            reg.register("api/q", lambda r: {}, kind="json", feature="f")

    def test_discovery_finds_the_shipped_features_and_refuses_one_without_routes(self):
        from mokata.ide import routes as R
        names = [m.__name__.rsplit(".", 1)[1] for m in R.feature_modules()]
        self.assertIn("manifest", names)
        self.assertEqual(sorted(names), names, "load order is name order")
        with tempfile.TemporaryDirectory() as d:
            pkg = os.path.join(d, "p0fakefeat")
            os.makedirs(pkg)
            Path(pkg, "__init__.py").write_text("", encoding="utf-8")
            Path(pkg, "nothing.py").write_text("X = 1\n", encoding="utf-8")
            sys.path.insert(0, d)
            try:
                with self.assertRaises(R.RouteConflict):
                    R.feature_modules("p0fakefeat")
            finally:
                sys.path.remove(d)
                sys.modules.pop("p0fakefeat", None)
                sys.modules.pop("p0fakefeat.nothing", None)

    def test_the_manifest_lists_every_route_and_the_feature_assets(self):
        c, app, _s = client(self.d)
        m = c.get("/api/manifest").json()
        self.assertEqual(self.contract["version"], m["contract"])
        self.assertEqual(app_routes(app), {(r["path"], r["method"]) for r in m["routes"]})
        self.assertIn("core-commands.js", m["scripts"])


class TheContractFilesAreOnePerFeature(unittest.TestCase):

    def test_a_route_listed_twice_across_files_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            shutil.copy(C.CORE_FILE, os.path.join(d, "api_contract.json"))
            feats = os.path.join(d, "features")
            os.makedirs(feats)
            dup = {"routes": [{"path": "/api/state", "method": "GET", "kind": "json",
                               "params": {}, "responses": {}, "probes": []}]}
            Path(feats, "dup.contract.json").write_text(json.dumps(dup), encoding="utf-8")
            old = (C.CORE_FILE, C.FEATURES_DIR)
            C.CORE_FILE, C.FEATURES_DIR = os.path.join(d, "api_contract.json"), feats
            try:
                with self.assertRaises(C.ContractError):
                    C.load()
            finally:
                C.CORE_FILE, C.FEATURES_DIR = old

    def test_every_feature_module_ships_its_contract_file(self):
        here = os.path.dirname(C.__file__)
        # SHIPS: the feature modules that SHIP (the package directory as rsync'd), each of which
        # must ship its contract beside it; an untracked one counts.
        shipped = _support.listdir(os.path.join(here, "features"), _support.SHIPS)
        mods = {n[:-3] for n in shipped if n.endswith(".py") and not n.startswith("_")}
        files = {n[: -len(".contract.json")] for n in shipped if n.endswith(".contract.json")}
        self.assertEqual(mods, files)


# ===================================================================== the page loads features

class ThePageLoadsFeatureFiles(_Fixture):

    def test_index_carries_each_feature_script_after_the_views_and_before_boot(self):
        c, _a, _s = client(self.d)
        html = c.get("/").text
        tag = '<script src="/static/features/core-commands.js"></script>'
        self.assertIn(tag, html)
        self.assertLess(html.index("/static/health.js"), html.index(tag))
        self.assertLess(html.index(tag), html.index("/static/boot.js"))
        self.assertLess(html.index("/static/registry.js"), html.index("/static/app.js"),
                        "the registry exists before any view registers")
        self.assertNotIn("mokata:feature-", html, "a marker was left in the served page")

    def test_a_new_feature_file_is_loaded_and_served_and_nothing_else_is(self):
        from mokata.ide import server
        from mokata.ide import web
        with tempfile.TemporaryDirectory() as d:
            for n in ("zz-new.js", "zz-new.css", "Bad Name.js", "notes.txt"):
                Path(d, n).write_text("/* x */\n", encoding="utf-8")
            old = web.FEATURES_DIR
            web.FEATURES_DIR = d
            try:
                got = web.feature_assets()
                self.assertEqual({"scripts": ["zz-new.js"], "styles": ["zz-new.css"]},
                                 {k: got[k] for k in ("scripts", "styles")})
                c, _a, _s = client(self.d)
                html = c.get("/").text
                self.assertIn('<script src="/static/features/zz-new.js"></script>', html)
                self.assertIn('<link rel="stylesheet" href="/static/features/zz-new.css">', html)
                self.assertEqual(200, c.get("/static/features/zz-new.js").status_code)
                for bad in ("notes.txt", "Bad%20Name.js", "..%2Fapp.js", "..%2F..%2Fserver.py"):
                    self.assertEqual(404, c.get("/static/features/" + bad).status_code, bad)
            finally:
                web.FEATURES_DIR = old

    def test_a_lost_marker_is_loud(self):
        from mokata.errors import MokataError
        from mokata.ide.web import render_index
        with self.assertRaises(MokataError):
            render_index("<html></html>", {"scripts": ["a.js"], "styles": [], "modules": []})

    def test_feature_scripts_meet_the_no_markup_no_network_bar(self):
        feats = STATIC / "features"
        names = [p.name for p in _support.files(feats, "*.js", _support.SHIPS, recursive=False)]
        self.assertTrue(names)
        for name in names + ["../registry.js"]:
            js = (feats / name).read_text(encoding="utf-8")
            for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(",
                        "new Function", "http://", "https://"):
                self.assertNotIn(bad, js, f"{name}: {bad}")


# ===================================================================== commands + keys (node)

_HARNESS = r"""
const ev = (o) => Object.assign({ ctrlKey: false, metaKey: false, altKey: false, shiftKey: false,
  code: "", key: "", target: null, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } }, o);
const out = {};
const R = globalThis.mokataIDE;
const N = R.keys.normalize;
out.same = [N("Ctrl+P"), N("Cmd+p"), N("mod+P"), N("Meta+P")];
out.order = N("shift+alt+ctrl+k");
out.sym = [N("Shift+>"), N(">")];
out.alt1 = R.keys.fromEvent(ev({ altKey: true, code: "Digit1", key: "¡" }));
const tryReg = (spec) => { try { R.register(spec); return "ok"; } catch (e) { return e.message; } };
let ran = 0;
out.ok = tryReg({ id: "a", commands: [{ id: "a.go", title: "A go", run: () => { ran++; }, keys: "Ctrl+K" }],
                  keybindings: [{ keys: "Alt+1", command: "a.go" }] });
out.dupKey = tryReg({ id: "b", commands: [{ id: "b.go", title: "B go", run() {}, keys: "Cmd+K" }] });
out.bAtomic = R.commands().some((c) => c.id === "b.go");
out.reserved = tryReg({ id: "c", commands: [{ id: "c.go", title: "C", run() {}, keys: "j" }] });
out.dupCmd = tryReg({ id: "d", commands: [{ id: "a.go", title: "again", run() {} }] });
out.dupFeature = tryReg({ id: "a" });
out.unknownCmd = tryReg({ id: "e", keybindings: [{ keys: "Alt+2", command: "nope" }] });
out.badKey = tryReg({ id: "f", commands: [{ id: "f.go", title: "F", run() {}, keys: "Hyper+Q" }] });
out.list = R.commands().map((c) => [c.id, c.keys.sort().join(",")]);
out.conflicts = R.conflicts().length;
out.owner = R.keys.owner("Mod+K");
out.run = R.run("a.go"); out.ran = ran;
"""


@unittest.skipUnless(shutil.which("node"), "node is not on PATH — the page logic runs in a browser")
class CommandsAndKeysAreARegistry(unittest.TestCase):

    def _node(self, js):
        src = (STATIC / "registry.js").read_text(encoding="utf-8")
        p = subprocess.run(_support.node_argv(src + "\n" + js +
                            "\nprocess.stdout.write(JSON.stringify(out));"),
                           capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                           encoding="utf-8")
        self.assertEqual(0, p.returncode, p.stderr)
        return json.loads(p.stdout)

    def test_conflicts_are_refused_naming_both_owners_and_nothing_is_half_added(self):
        o = self._node(_HARNESS)
        self.assertEqual(["Mod+P"] * 4, o["same"], "Ctrl and Cmd are one modifier")
        self.assertEqual("Mod+Alt+Shift+K", o["order"])
        self.assertEqual([">", ">"], o["sym"])
        self.assertIn("Alt+1", o["alt1"], "macOS Alt+1 (¡) still reads as Alt+1")
        self.assertEqual("ok", o["ok"])
        self.assertIn("Mod+K", o["dupKey"])
        self.assertIn("a (a.go)", o["dupKey"])
        self.assertIn("b (b.go)", o["dupKey"])
        self.assertFalse(o["bAtomic"], "a refused registration left its command behind")
        self.assertIn("core app.js", o["reserved"])
        self.assertIn("registered twice", o["dupCmd"])
        self.assertIn("registered twice", o["dupFeature"])
        self.assertIn("unknown command", o["unknownCmd"])
        self.assertIn("unknown modifier", o["badKey"])
        self.assertEqual([["a.go", "Alt+1,Mod+K"]], o["list"])
        self.assertEqual(6, o["conflicts"])
        self.assertEqual("a (a.go)", o["owner"])
        self.assertEqual((True, 1), (o["run"], o["ran"]))

    def test_a_bound_key_runs_its_command_and_respects_fields(self):
        js = r"""
const listeners = [];
globalThis.document = { body: {}, addEventListener: (t, f) => listeners.push(f),
  querySelector: () => null, getElementById: () => null };
""" + (STATIC / "registry.js").read_text(encoding="utf-8") + r"""
const out = {};
let n = 0, m = 0;
mokataIDE.register({ id: "x", commands: [
  { id: "x.k", title: "K", run: () => { n++; }, keys: "Ctrl+K" },
  { id: "x.p", title: "P", run: () => { m++; }, keys: "Ctrl+Shift+P", inFields: true }] });
const ev = (o) => Object.assign({ ctrlKey: false, metaKey: false, altKey: false, shiftKey: false,
  code: "", key: "", target: document.body, defaultPrevented: false,
  preventDefault() { this.defaultPrevented = true; } }, o);
const fire = (o) => { const e = ev(o); listeners.forEach((f) => f(e)); return e.defaultPrevented; };
out.k = fire({ metaKey: true, code: "KeyK", key: "k" });
out.kField = fire({ ctrlKey: true, code: "KeyK", key: "k", target: { tagName: "INPUT" } });
out.pField = fire({ ctrlKey: true, shiftKey: true, code: "KeyP", key: "P", target: { tagName: "TEXTAREA" } });
out.taken = (() => { const e = ev({ ctrlKey: true, code: "KeyK", key: "k" }); e.defaultPrevented = true;
  listeners.forEach((f) => f(e)); return n; })();
out.n = n; out.m = m;
process.stdout.write(JSON.stringify(out));
"""
        p = subprocess.run(_support.node_argv(js), capture_output=True, text=True,
                           timeout=60, stdin=subprocess.DEVNULL, encoding="utf-8")
        self.assertEqual(0, p.returncode, p.stderr)
        o = json.loads(p.stdout)
        self.assertTrue(o["k"], "⌘K did not reach the Ctrl+K command")
        self.assertFalse(o["kField"], "a key typed into a field ran a command")
        self.assertTrue(o["pField"], "an inFields command did not run from a field")
        self.assertEqual((1, 1), (o["n"], o["m"]))
        self.assertEqual(1, o["taken"], "a key a focused widget took was run again")

    def test_the_core_commands_feature_owns_quick_open_and_the_modes(self):
        js = (STATIC / "features" / "core-commands.js").read_text(encoding="utf-8")
        o = self._node(r"""
globalThis.window = globalThis;
MK.TABS = [["review", "r"], ["sessions", "s"], ["navigate", "c"]].map(([id, chord]) => ({ id, title: id, chord }));
let opened = 0; MK.openQuick = () => { opened++; };
""" + js + r"""
const out = { list: mokataIDE.commands().map((c) => [c.id, c.keys.join(",")]) };
mokataIDE.run("quickopen.open"); out.opened = opened;
""")
        got = dict(map(tuple, o["list"]))
        self.assertEqual("Mod+P", got["quickopen.open"])
        # UX-SIMPLIFY: one command per top tab ("Go to: …"), none for a view; ⌘⇧F is Code's search.
        self.assertEqual(["screen.navigate", "screen.review", "screen.sessions"],
                         sorted(k for k in got if k.startswith("screen.")))
        self.assertEqual("Mod+Shift+F", got["code.search"])
        self.assertEqual(1, o["opened"])
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        self.assertNotIn('ev.key === "p"', app, "⌘P is handled twice (app.js and the registry)")

    def test_every_key_the_core_handles_itself_is_reserved(self):
        """A drift guard: a single-key case in app.js's onKey that the registry does not reserve
        would let a feature bind a key the core already acts on."""
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        handler = re.search(r"function onKey\(ev\) \{(.*?)\n\}", app, re.S).group(1)
        o = self._node("const out = mokataIDE.reserved();")
        for key in re.findall(r'case "(.)":', handler):
            self.assertIn(key.upper(), o, key)
        sessions = (STATIC / "sessions.js").read_text(encoding="utf-8")
        for key in re.findall(r'ev\.key === "(.)"', sessions):
            self.assertIn(key, o, key)


if __name__ == "__main__":
    unittest.main()
