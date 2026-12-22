"""0.0.31 S4 (a, §3a) — ONE Markdown door, and the Mermaid frame in an opaque origin.

Business rules — what must be true for the person:
  * Markdown reaches the page only through `MK.render` (markdown-it `html: false` -> an inert
    DOMParser -> the allowlist rebuild -> the page CSP). There is no second parser (`mdLite` is gone)
    and no second markdown-it loader.
  * Mermaid lays out in a frame whose origin is opaque: no served script makes a frame that may both
    run script AND keep this origin (`allow-scripts` + `allow-same-origin`) — the class, not the one
    frame we have today, so a fallback branch that "helps" a browser cannot bring the pair back.
  * The frame's own two scripts are named by the frame document (derived, never typed) and served
    WITHOUT the pairing cookie — an opaque document's requests carry no SameSite cookie — while every
    other static file still needs the session. The frame's CSP names this server's two hosts, since
    an opaque document's `'self'` is not this origin in every browser.
  * A relative link that climbs above the repo root is refused (plain text, "outside the
    repository"), never clamped to a file the author did not name; only http(s)/mailto leave the
    window; `javascript:`, `data:`, `file:` and `//host` stay text.
  * Every surface that hands repo or run text to `MK.render` is found by scanning the served corpus,
    and the e2e hostile corpus (M6) runs through each one.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

import _support  # noqa: F401  (puts src/ on the path)
from _ide_pair import pair as _pair

from mokata.ide import server as S
from mokata.ide import appstate, web

STATIC = web.STATIC_DIR
FEATURES = os.path.join(STATIC, "features")
E2E_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "e2e_ide", "test_markdown_render.py")


# ---------------------------------------------------------------------------------- the corpus
def _code(text: str, html: bool = False) -> str:
    """`text` without its comments (JS `//` and `/* */`, HTML `<!-- -->`), strings kept: a rule
    reads what RUNS, so a comment that names the forbidden pair (to forbid it) is not a red."""
    if html:
        return re.sub(r"<!--.*?-->", "", text, flags=re.S)
    out, i, n, q = [], 0, len(text), None
    while i < n:
        c = text[i]
        if q:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == q:
                q = None
            i += 1
            continue
        if c in "\"'`":
            q = c
            out.append(c)
            i += 1
            continue
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def served_corpus() -> dict:
    """Every script or document the IDE serves to a browser: `STATIC_FILES`' scripts and pages
    plus every `features/*.js` (served and loaded by the page). Derived, never listed."""
    out = {}
    for name in web.STATIC_FILES:
        if name.endswith((".js", ".html")):
            with open(os.path.join(STATIC, name), encoding="utf-8") as fh:
                out[name] = _code(fh.read(), html=name.endswith(".html"))
    for name in _support.listdir(FEATURES, _support.SHIPS):
        if name.endswith(".js"):
            with open(os.path.join(FEATURES, name), encoding="utf-8") as fh:
                out["features/" + name] = _code(fh.read())
    # 0.0.32 H5c: the ES modules the page loads (`static/modules/`), from the server's own list
    for name in web.feature_assets()["modules"]:
        with open(os.path.join(web.MODULES_DIR, name), encoding="utf-8") as fh:
            out["modules/" + name] = _code(fh.read())
    return out


def frame_pair_violations(code: str) -> bool:
    """The class rule: a served script that names BOTH sandbox tokens can make (or later widen)
    a frame that runs script in this origin — in one attribute, two calls, or a `.sandbox.add`."""
    return "allow-scripts" in code and "allow-same-origin" in code


def markdown_callers(corpus: dict) -> set:
    """The surfaces that hand text to the one renderer: a served script (other than the renderer)
    calling `MK.render.markdown(` or `MK.render.diff(`."""
    pat = re.compile(r"MK\.render\.(markdown|diff|inline)\(")
    return {name for name, code in corpus.items()
            if name != "features/render.js" and pat.search(code)}


class TheClassRules(unittest.TestCase):

    def setUp(self):
        self.corpus = served_corpus()

    def test_the_corpus_is_the_served_one(self):
        self.assertIn("features/render.js", self.corpus)
        self.assertIn("mermaid-frame.js", self.corpus)
        self.assertIn("mermaid-frame.html", self.corpus)
        self.assertIn("plan.js", self.corpus)
        self.assertIn("modules/workspace.js", self.corpus)

    def test_the_rule_reds_on_every_shape_of_the_pair(self):
        for planted in ('f.setAttribute("sandbox", "allow-scripts allow-same-origin")',
                        'f.sandbox = "allow-scripts"; if (x) f.sandbox.add("allow-same-origin")',
                        '<iframe sandbox="allow-same-origin allow-scripts">'):
            self.assertTrue(frame_pair_violations(_code(planted)), planted)
        self.assertFalse(frame_pair_violations(_code(
            '// never "allow-same-origin" here\nf.setAttribute("sandbox", "allow-scripts")')))

    def test_no_served_script_makes_a_frame_with_script_and_this_origin(self):
        bad = sorted(n for n, code in self.corpus.items() if frame_pair_violations(code))
        self.assertEqual([], bad, "a frame that runs script must have an opaque origin")

    def test_the_mermaid_frame_is_sandboxed_to_scripts_only(self):
        render = self.corpus["features/render.js"]
        self.assertTrue('setAttribute("sandbox", "allow-scripts")' in render, "the frame is opaque")
        self.assertFalse("allow-same-origin" in render, "no branch widens the sandbox")

    def test_one_markdown_loader(self):
        loaders = sorted(n for n, code in self.corpus.items()
                         if ("markdownit(" in code or "markdown-it" in code) and n != "features/render.js")
        self.assertEqual([], loaders, "markdown-it is loaded by the renderer only")
        self.assertIn("markdownit(", self.corpus["features/render.js"])
        index = self.corpus["index.html"]
        for eager in ("vendor/markdown-it", "vendor/mermaid", "mermaid-frame"):
            self.assertNotIn(eager, index, "the first load names no renderer (M10)")

    def test_md_lite_is_gone(self):
        self.assertEqual([], sorted(n for n, code in self.corpus.items() if "mdLite" in code))

    def test_the_hostile_corpus_runs_through_every_surface(self):
        """M6's surfaces are derived here and must be the e2e's `SURFACES` keys exactly: a new
        caller with no hostile run reds, and so does a surface the page no longer has."""
        callers = markdown_callers(self.corpus)
        self.assertIn("plan.js", callers, "the plan/spec/AC text renders through the one door")
        with open(E2E_FILE, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        surfaces = None
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "SURFACES" for t in node.targets):
                surfaces = ast.literal_eval(node.value)
        self.assertIsNotNone(surfaces, "tests/e2e_ide/test_markdown_render.py names SURFACES")
        self.assertEqual(callers, set(surfaces))


# ---------------------------------------------------------------------------------- the links
_NODE = shutil.which("node")


def _fn(js: str, name: str) -> str:
    m = re.search(r"\n  function %s\(.*?\n  }\n" % name, js, re.S)
    if not m:
        raise AssertionError("render.js has no function %s" % name)
    return m.group(0)


@unittest.skipUnless(_NODE, "node is not on PATH — the e2e link cells (M5) cover this in the browser")
class TheLinksStayInTheRepo(unittest.TestCase):

    def _run(self, calls):
        with open(os.path.join(FEATURES, "render.js"), encoding="utf-8") as fh:
            js = fh.read()
        prog = _fn(js, "safeHref") + _fn(js, "resolve") + (
            "const out = %s;\nconsole.log(JSON.stringify(out));\n" % calls)
        p = subprocess.run(_support.node_argv(prog), capture_output=True, text=True, timeout=120,
                           stdin=subprocess.DEVNULL, encoding="utf-8")
        self.assertEqual(0, p.returncode, p.stderr)
        return json.loads(p.stdout.strip().splitlines()[-1])

    def test_M5_a_link_above_the_root_is_refused_not_clamped(self):
        got = self._run('[resolve("docs/a.md", "../../../x.md"), resolve("docs/a.md", "../../x.md"),'
                        ' resolve("a.md", "../x.md")]')
        self.assertEqual([None, None, None], got)

    def test_M5_a_link_inside_the_repo_resolves(self):
        got = self._run('[resolve("docs/a.md", "../b.md#h"), resolve("docs/a.md", "./c/d.md"),'
                        ' resolve("a.md", "docs/../b.md"), resolve("docs/x/a.md", "../../b.md")]')
        self.assertEqual(["b.md", "docs/c/d.md", "b.md", "b.md"], got)

    def test_M5_only_web_and_mail_leave_and_other_schemes_are_text(self):
        got = self._run('["javascript:alert(1)", "JaVaScRiPt:x", "data:text/html,x", "file:///etc/passwd",'
                        ' "//x.example/y", "vbscript:x", " https://e.example/", "mailto:a@b", "#h", "b.md"]'
                        '.map((h) => { const r = safeHref(h); return r && r.kind; })')
        self.assertEqual([None, None, None, None, None, None, "external", "external", "anchor", "repo"], got)


# ---------------------------------------------------------------------------------- the server
def _frame_scripts():
    with open(os.path.join(STATIC, "mermaid-frame.html"), encoding="utf-8") as fh:
        return re.findall(r'<script src="([^"]+)"></script>', _code(fh.read(), html=True))


class TheFrameIsServed(unittest.TestCase):

    def setUp(self):
        from starlette.testclient import TestClient
        self.tmp = tempfile.mkdtemp(prefix="mk-s4a-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.state = appstate.AppState(self.tmp, "tok", 9999, None, True)
        self.app = S.build_app(self.state)
        self.anon = TestClient(self.app, base_url="http://127.0.0.1:9999")
        self.paired = TestClient(self.app, base_url="http://127.0.0.1:9999")
        _pair(self.paired)

    def test_the_frame_scripts_are_derived_from_the_frame_document(self):
        self.assertEqual(["/static/vendor/mermaid.min.js", "/static/mermaid-frame.js"], _frame_scripts())
        self.assertEqual(tuple(_frame_scripts()), web.FRAME_SCRIPTS)

    def test_M7_the_frame_scripts_load_without_the_cookie(self):
        for src in _frame_scripts():
            r = self.anon.get(src)
            self.assertEqual(200, r.status_code, src)
            self.assertIn("javascript", r.headers["content-type"], src)

    def test_M7_every_other_file_still_needs_the_session(self):
        for src in ("/static/app.js", "/static/mermaid-frame.html", "/static/vendor/markdown-it.min.js",
                    "/static/features/render.js"):
            self.assertNotEqual(200, self.anon.get(src).status_code, src)
            self.assertEqual(200, self.paired.get(src).status_code, src)

    def test_M7_the_host_check_still_applies_to_the_frame_scripts(self):
        for src in _frame_scripts():
            r = self.anon.get(src, headers={"Host": "evil.example:9999"})
            self.assertNotEqual(200, r.status_code, src)

    def test_M7_the_frame_csp_names_this_servers_hosts(self):
        r = self.paired.get("/static/mermaid-frame.html")
        self.assertEqual(200, r.status_code)
        csp = {d.split()[0]: d.split()[1:] for d in r.headers["content-security-policy"].split(";") if d.split()}
        self.assertEqual(["http://127.0.0.1:9999", "http://localhost:9999"], csp["script-src"])
        self.assertEqual(["'none'"], csp["default-src"])


# ======================================================================== (b) the stored pages
#
# 0.0.31 S4 (b, §3 "(b)") — brainstorm and review pages open in the window. Business rules:
#   * a page is linked from the session its sidecar's `session_id` names, whatever store directory
#     it sits in (a run-keyed review page lives under `run-<id>/`) — never by directory name (P1);
#   * the run's view lists the run's `proposal` and `review` pages by `run_id`; a sidecar whose
#     `page_kind` is missing or unknown is "unreadable — regenerate"; a proposal with no
#     `session_id` is linked from its run only (P2);
#   * page TEXT never links a page anywhere (P3);
#   * the lookup is bounded: a warm call reads no sidecar; a new page re-reads its directory only (P4).
# The pages are planted as the store lays them out (`reviews/<dir>/<ts>.html|json`): the subject is
# the lookup, not `explain_save` (S2/S3 test that).

PAGE_HTML = ("<!doctype html><html lang=\"en\"><head><title>t</title></head><body><main><h1>%s</h1>"
             "</main></body></html>")


def _repo() -> str:
    d = os.path.realpath(tempfile.mkdtemp(prefix="mk-s4b-"))
    subprocess.run(["git", "init", "-q", d], check=True)
    os.makedirs(os.path.join(d, ".mokata"))
    return d


def _store(root: str) -> str:
    return os.path.join(root, ".mokata", "temp_local", "reviews")


def _plant(root: str, where: str, n: int, *, text: str = "a page", sidecar: bool = True, **keys):
    """One page + sidecar under `reviews/<where>/`; returns its review id. `keys` override the
    sidecar (`page_kind=None` drops the field)."""
    d = os.path.join(_store(root), where)
    os.makedirs(d, exist_ok=True)
    ts = "20261207T000000.%06dZ" % n
    with open(os.path.join(d, ts + ".html"), "w", encoding="utf-8") as fh:
        fh.write(PAGE_HTML % text)
    sc = {"schema": "explain.sidecar/1", "id": f"{where}/{ts}", "session_id": "", "run_id": "",
          "target": {"kind": "session", "spec": "session " + where, "head_sha": ""},
          "generated_at": "2026-12-07T00:00:00Z", "generated_ts": 1_000_000.0 + n, "kept": 1,
          "dropped_count": 0, "pruned": 0, "content_hash": "0" * 64, "page_kind": "change",
          "cites": [], "diagrams": [], "dropped": []}
    sc.update(keys)
    if sc.get("page_kind") is None:
        sc.pop("page_kind")
    if sidecar:
        with open(os.path.join(d, ts + ".json"), "w", encoding="utf-8") as fh:
            json.dump(sc, fh)
    return f"{where}/{ts}"


def _age(root: str, secs: float = 60.0) -> None:
    """Every store directory last written `secs` ago — past the index's racy margin."""
    import time
    t = time.time() - secs
    for n in os.listdir(_support.fixture_root(_store(root))):
        os.utime(os.path.join(_store(root), n), (t, t))


def _timeline(root: str, sid: str) -> list:
    from mokata.ide import activity as A
    return [i["detail"]["review"] for i in A.history(root, sid, types=["explainer"])["items"]]


class _Pages(unittest.TestCase):

    def setUp(self):
        from starlette.testclient import TestClient
        self.root = _repo()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.c = TestClient(S.build_app(appstate.AppState(self.root, "tok", 9999, None, False)),
                            base_url="http://127.0.0.1:9999")
        _pair(self.c)

    def listed(self, **query) -> dict:
        r = self.c.get("/api/explain/list", params=query)
        self.assertEqual(200, r.status_code, r.text)
        return {row["id"]: row for row in r.json()["reviews"]}


class P1APageIsLinkedFromItsSessionByKey(_Pages):

    def test_P1_a_run_keyed_review_page_is_on_its_sessions_timeline_and_opens_scriptless(self):
        rid = _plant(self.root, "run-r1", 1, session_id="S", run_id="r1", page_kind="review",
                     target={"kind": "run", "spec": "run r1", "head_sha": ""})
        self.assertEqual([rid], _timeline(self.root, "S"))
        self.assertIn(rid, self.listed(session="S"))
        page = self.c.get("/api/explain/page", params={"id": rid})
        self.assertEqual(200, page.status_code)
        self.assertIn("script-src 'none'", page.headers["content-security-policy"])

    def test_P1_a_directory_named_for_the_session_does_not_link_another_sessions_page(self):
        other = _plant(self.root, "S", 1, session_id="T")
        mine = _plant(self.root, "range", 2, session_id="S",
                      target={"kind": "range", "spec": "range a b", "head_sha": ""})
        self.assertEqual([mine], _timeline(self.root, "S"))
        self.assertEqual({mine}, set(self.listed(session="S")))
        self.assertEqual([other], _timeline(self.root, "T"))

    def test_P1_a_session_named_like_a_store_directory_is_matched_by_key(self):
        live_dir = _plant(self.root, "live", 1, session_id="",
                          target={"kind": "live", "spec": "live", "head_sha": ""})
        keyed = _plant(self.root, "S", 2, session_id="live")
        self.assertEqual([keyed], _timeline(self.root, "live"))
        self.assertNotIn(live_dir, _timeline(self.root, "live"))


class P2TheRunListsItsPagesOnly(_Pages):

    def test_P2_the_run_lists_its_proposal_and_review_pages_and_no_change_page(self):
        prop = _plant(self.root, "run-r1", 1, session_id="", run_id="r1", page_kind="proposal",
                      target={"kind": "proposal", "spec": "proposal r1", "head_sha": ""})
        rev = _plant(self.root, "run-r1", 2, session_id="S", run_id="r1", page_kind="review",
                     target={"kind": "run", "spec": "run r1", "head_sha": ""})
        _plant(self.root, "S", 3, session_id="S", run_id="r1", page_kind="change")
        _plant(self.root, "run-r2", 4, session_id="U", run_id="r2", page_kind="review")
        got = self.listed(run="r1")
        self.assertEqual({prop, rev}, set(got))
        self.assertEqual("proposal", got[prop]["page_kind"])
        self.assertEqual("review", got[rev]["page_kind"])

    def test_P2_a_missing_or_unknown_page_kind_is_unreadable_regenerate(self):
        gone = _plant(self.root, "run-r1", 1, session_id="S", run_id="r1", page_kind=None)
        odd = _plant(self.root, "run-r1", 2, session_id="S", run_id="r1", page_kind="bogus")
        for rows in (self.listed(run="r1"), self.listed(session="S"), self.listed()):
            for rid in (gone, odd):
                self.assertEqual("unreadable", rows[rid]["state"], rows[rid])
                self.assertIn("unreadable — regenerate", rows[rid]["why"])
                self.assertNotEqual("change", rows[rid].get("page_kind"))

    def test_P2_a_proposal_with_no_session_is_linked_from_its_run_only(self):
        prop = _plant(self.root, "run-r1", 1, session_id="", run_id="r1", page_kind="proposal",
                      target={"kind": "proposal", "spec": "proposal r1", "head_sha": ""})
        _plant(self.root, "run-r1", 2, session_id="S", run_id="r1", page_kind="review")
        self.assertIn(prop, self.listed(run="r1"))
        self.assertNotIn(prop, _timeline(self.root, "S"))
        self.assertNotIn(prop, self.listed(session="S"))
        self.assertNotIn(prop, _timeline(self.root, "run-r1"))

    def test_P2_a_bad_run_id_is_refused(self):
        self.assertEqual(400, self.c.get("/api/explain/list", params={"run": "../x"}).status_code)


class P3PageTextNeverLinks(_Pages):

    def test_P3_a_page_naming_another_session_is_not_linked_to_it(self):
        rid = _plant(self.root, "S", 1, session_id="S", text="session T did this, see T",
                     target={"kind": "session", "spec": "session S", "head_sha": "",
                             "note": "about session T"})
        self.assertEqual([], _timeline(self.root, "T"))
        self.assertNotIn(rid, self.listed(session="T"))
        self.assertEqual([rid], _timeline(self.root, "S"))


class P4TheLookupIsBounded(unittest.TestCase):
    """200 store directories x 20 pages: a warm timeline call reads 0 sidecars; one new page
    re-reads its own directory only; a directory written inside the racy margin is re-read until it
    is quiet; a directory that goes leaves the index."""

    DIRS, PER = 200, 20

    def setUp(self):
        self.root = _repo()
        self.addCleanup(shutil.rmtree, self.root, True)
        for d in range(self.DIRS):
            for n in range(self.PER):
                _plant(self.root, "d%03d" % d, n, session_id="X%03d" % d)

    def reads(self, fn):
        from unittest import mock
        from mokata.explain import store as ST
        real, seen = ST._load, []

        def counting(d, name, *a, **k):
            seen.append(name)
            return real(d, name, *a, **k)
        with mock.patch.object(ST, "_load", counting):
            out = fn()
        return len(seen), out

    def test_P4_cold_reads_every_sidecar_once_then_warm_reads_none(self):
        _age(self.root)
        cold, _ = self.reads(lambda: _timeline(self.root, "S"))
        self.assertEqual(self.DIRS * self.PER, cold)
        warm, _ = self.reads(lambda: _timeline(self.root, "S"))
        self.assertEqual(0, warm)

    def test_P4_one_new_page_rereads_its_directory_only(self):
        _age(self.root)
        self.reads(lambda: _timeline(self.root, "X007"))
        rid = _plant(self.root, "d007", 99, session_id="X007")
        n, got = self.reads(lambda: _timeline(self.root, "X007"))
        self.assertEqual(self.PER + 1, n)
        self.assertIn(rid, got)

    def test_P4_a_write_in_the_same_mtime_tick_is_still_seen(self):
        """`save` writes the page, then the sidecar: a scan between the two, and a sidecar that
        lands without moving the directory's mtime, must not hide the page."""
        _age(self.root)
        self.reads(lambda: _timeline(self.root, "X008"))
        d = os.path.join(_store(self.root), "d008")
        rid = _plant(self.root, "d008", 77, session_id="X008", sidecar=False)
        self.assertNotIn(rid, _timeline(self.root, "X008"))          # page, no sidecar yet
        st = os.stat(d)
        _plant(self.root, "d008", 77, session_id="X008")
        os.utime(d, ns=(st.st_atime_ns, st.st_mtime_ns))             # same tick
        self.assertIn(rid, _timeline(self.root, "X008"))

    def test_P4_a_directory_that_goes_leaves_the_index(self):
        _age(self.root)
        self.assertEqual(self.PER, len(_timeline(self.root, "X009")))
        shutil.rmtree(os.path.join(_store(self.root), "d009"))
        self.assertEqual([], _timeline(self.root, "X009"))
        from mokata.ide.features import explain as FX     # its rows are not held either
        self.assertNotIn("d009", FX._INDEX[os.path.realpath(self.root)])


class P2RawSidecarValuesNeverRaise(unittest.TestCase):
    """Fix round 1 (verifier M1): a sidecar is store CONTENT, so any field may hold any JSON value.
    The row is normalised once, where `list_reviews` builds it: a `page_kind` that is not one of the
    kinds (by value AND type) is unreadable; a key that is not a string links nothing; no reader —
    the store listing, S3's review floor, the IDE index or the timeline — raises on one bad page."""

    def setUp(self):
        self.root = _repo()
        self.addCleanup(shutil.rmtree, self.root, True)

    def every_reader(self):
        from mokata import independent_pass as IP
        from mokata.explain import store as ST
        from mokata.ide.features import explain as FE
        rows = ST.list_reviews(self.root, stale=True)["reviews"]
        ST.list_reviews(self.root, "run-r1", stale=False)
        IP.review_pages(self.root, "r1")
        IP.page_floor(self.root, "r1")
        FE.stored_pages(self.root)
        linked = FE.pages_for(self.root, ["S"]) + FE.pages_for(self.root, run="r1")
        return {r["id"]: r for r in rows}, {r["id"] for r in linked}, _timeline(self.root, "S")

    def test_a_page_kind_of_any_other_value_or_type_is_unreadable(self):
        for n, kind in enumerate(([], {}, 5, None, "constructor", True, ["review"])):
            with self.subTest(kind=kind):
                rid = _plant(self.root, "run-r1", n, session_id="S", run_id="r1", page_kind=kind)
                rows, _linked, _tl = self.every_reader()
                self.assertEqual("unreadable", rows[rid]["state"])
                self.assertIsNone(rows[rid]["page_kind"])

    def test_a_key_that_is_not_a_string_links_nothing(self):
        for n, sid in enumerate((["S"], {"S": 1}, 5, None)):
            with self.subTest(session_id=sid):
                rid = _plant(self.root, "run-r1", 10 + n, session_id=sid, run_id=["r1"],
                             page_kind="review")
                rows, linked, timeline = self.every_reader()
                self.assertNotIn(rid, linked)
                self.assertNotIn(rid, timeline)
                self.assertIsNone(rows[rid]["session_id"])
                self.assertIsNone(rows[rid]["run_id"])

    def test_every_other_row_field_is_normalised(self):
        odd = _plant(self.root, "run-r1", 20, session_id="S", run_id="r1", page_kind="review",
                     generated_ts="x", generated_at=5, kept="x", dropped_count=[], pruned={},
                     content_hash=7, target=["session S"])
        bad_target = _plant(self.root, "run-r1", 21, session_id="S", run_id="r1",
                            page_kind="review", target={"spec": ["x"], "refs": [1],
                                                        "head_sha": 3})
        d = os.path.join(_store(self.root), "run-r1")
        with open(os.path.join(d, "20261207T000000.000022Z.json"), "w", encoding="utf-8") as fh:
            json.dump(["not", "an", "object"], fh)
        with open(os.path.join(d, "20261207T000000.000022Z.html"), "w", encoding="utf-8") as fh:
            fh.write(PAGE_HTML % "x")
        rows, linked, timeline = self.every_reader()
        r = rows[odd]
        self.assertEqual((0, None, 0, 0, 0, None, {}),
                         (r["generated_ts"], r["generated_at"], r["kept"], r["dropped"],
                          r["pruned"], r["content_hash"], r["target"]))
        self.assertIn(odd, timeline)
        self.assertEqual({}, rows[bad_target]["target"])
        self.assertEqual("unreadable", rows["run-r1/20261207T000000.000022Z"]["state"])


class P2RawSidecarValuesReachNoReader(_Pages):
    """Fix round 1, the readers past the listing: S3's review floor reads the sidecar's `grades`, and
    the sidecar route hands the frame its keys — neither raises on a raw value, and a count that is
    not an int counts nothing."""

    def test_a_grade_that_is_not_an_int_counts_nothing(self):
        from mokata import independent_pass as IP
        _plant(self.root, "run-r1", 1, session_id="S", run_id="r1", page_kind="review",
               grades={"High": "x", "Med": 2, "Low": True})
        _plant(self.root, "run-r1", 2, session_id="S", run_id="r1", page_kind="review",
               grades=["High"])
        self.assertEqual(2, IP.page_floor(self.root, "r1"))

    def test_the_sidecar_route_answers_a_raw_sidecar_with_normalised_keys(self):
        rid = _plant(self.root, "run-r1", 3, session_id=["S"], run_id="r1",
                     page_kind="constructor", target=["x"], cites={"a": 1}, dropped=5, kept="9")
        r = self.c.get("/api/explain/sidecar", params={"id": rid})
        self.assertEqual(200, r.status_code, r.text)
        body = r.json()
        self.assertEqual((None, {}, [], [], 0),
                         (body["page_kind"], body["target"], body["cites"], body["dropped"],
                          body["kept"]))


if __name__ == "__main__":
    unittest.main()
