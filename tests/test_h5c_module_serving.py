"""0.0.32 H5c (doc 115 §4.1): the IDE serves ES modules, and THE DIRECTORY decides the loader.

Business rule: new front-end code is a native ES module (`import`/`export`, `// @ts-check`), loaded by the browser with
no bundler. `static/modules/<name>.js` is the ES-module door: the page writes `<script type="module" src=…>` for each
(derived from the directory, never typed), `/static/modules/{name}` serves it as JavaScript under the same CSP as every
other script (`default-src 'self'`, `script-src 'self'`), and a module imports its siblings by relative URL. Nothing
sniffs a file to pick a loader:

  M1  the rendered page names every module under `static/modules/` once, as `type="module"`, and never as a classic tag;
      the module tags come after the classic feature tags (a module may use what they registered).
  M2  a module is served 200 as `text/javascript` with `default-src 'self'`, `script-src 'self'` and `nosniff`.
  M3  a name the directory does not hold is 404 — an unlisted name, a traversal, a classic file named through the
      module route.
  M4  every `modules/*.js` IS a module (a classic file there would load in module scope: strict, no globals) and every
      `features/*.js` is classic (a module there would be a SyntaxError as a classic script). Both are derived through
      `_js_lex`, and fed a planted corpus so they keep grading.
  M5  the classic-script ledger does not grow: no `modules/` file is a ledger row (doc 115 §4.4's ratchet holds).
  M6  the initial-load budget counts module tags: a loader the budget's pattern cannot see is a budget bypass.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import unittest

import _js_lex
import _support  # noqa: F401  (puts src/ on the path)
from _ide_pair import pair as _pair

STATIC = os.path.join(_support.REPO, "src", "mokata", "ide", "static")
LEDGER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_classic_script_ledger.tsv")


def _shipped(sub):
    """{name: text} of the shipped `.js` files directly under static/<sub>/."""
    out = {}
    base = os.path.join(STATIC, sub)
    for rel, ab in _support.iter_files(base, corpus=_support.SHIPS):
        if rel.endswith(".js") and "/" not in rel:
            with open(ab, encoding="utf-8") as fh:
                out[rel] = fh.read()
    return out


def wrong_loader(modules, features):
    """The files whose directory names the wrong loader: (classic files in modules/, module files in features/)."""
    bad_mod = sorted(n for n, t in modules.items() if _js_lex.is_classic(_js_lex.tokens(t)))
    bad_feat = sorted(n for n, t in features.items() if not _js_lex.is_classic(_js_lex.tokens(t)))
    return bad_mod, bad_feat


class _Served(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from starlette.testclient import TestClient
        from mokata.ide.appstate import AppState
        from mokata.ide.server import build_app
        cls.tmp = tempfile.mkdtemp(prefix="mk-h5c-esm-")
        cls.c = TestClient(build_app(AppState(cls.tmp, "tok", 9999, None, True)), base_url="http://127.0.0.1:9999")
        _pair(cls.c)
        cls.page = cls.c.get("/").text
        cls.modules = _shipped("modules")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)


class M1_ThePageLoadsEachModuleAsAModule(_Served):
    def test_m1_there_is_a_module_to_load(self):
        self.assertTrue(self.modules, "static/modules/ holds no module: the door graded nothing")

    def test_m1_every_module_is_one_type_module_tag_and_never_a_classic_tag(self):
        for name in self.modules:
            with self.subTest(name):
                self.assertEqual(1, self.page.count(f'<script type="module" src="/static/modules/{name}"></script>'))
                self.assertNotIn(f'<script src="/static/modules/{name}"', self.page)

    def test_m1_the_tags_name_nothing_the_directory_does_not_hold(self):
        named = re.findall(r'src="/static/modules/([^"]+)"', self.page)
        self.assertEqual(sorted(self.modules), sorted(named))

    def test_m1_modules_come_after_the_classic_feature_tags(self):
        last_classic = self.page.rfind('<script src="/static/features/')
        first_module = self.page.find('<script type="module"')
        self.assertGreater(last_classic, 0)
        self.assertGreater(first_module, last_classic)


class M2_ServedAsJavaScriptUnderTheCsp(_Served):
    def test_m2_mime_csp_and_nosniff(self):
        for name in self.modules:
            with self.subTest(name):
                r = self.c.get(f"/static/modules/{name}")
                self.assertEqual(200, r.status_code)
                self.assertTrue(r.headers["content-type"].startswith("text/javascript"), r.headers["content-type"])
                csp = r.headers["content-security-policy"]
                self.assertIn("default-src 'self'", csp)
                self.assertIn("script-src 'self'", csp)
                self.assertNotIn("unsafe", csp)
                self.assertEqual("nosniff", r.headers["x-content-type-options"])


class M3_OnlyWhatTheDirectoryHolds(_Served):
    def test_m3_unknown_traversal_and_classic_names_are_404(self):
        for name in ("nope.js", "..%2Fapp.js", "%2E%2E%2Fapp.js", "app.js", "registry.js", "palette.js"):
            with self.subTest(name):
                self.assertEqual(404, self.c.get(f"/static/modules/{name}").status_code)


class M4_TheDirectoryNamesTheRightLoader(unittest.TestCase):
    def test_m4_the_real_tree(self):
        self.assertEqual(([], []), wrong_loader(_shipped("modules"), _shipped("features")))

    def test_m4_planted_wrong_loaders_red(self):
        mod, classic = 'export const a = 1;\n', '"use strict";\nwindow.x = 1;\n'
        self.assertEqual((["c.js"], ["m.js"]),
                         wrong_loader({"ok.js": mod, "c.js": classic}, {"ok.js": classic, "m.js": mod}))


class M5_TheClassicLedgerDoesNotGrow(unittest.TestCase):
    def test_m5_no_module_is_a_ledger_row(self):
        with open(LEDGER, encoding="utf-8") as fh:
            rows = {ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")}
        self.assertEqual([], sorted(r for r in rows if "/static/modules/" in r))


class M6_TheLoadBudgetSeesModules(unittest.TestCase):
    def test_m6_the_budget_pattern_matches_a_module_tag(self):
        import test_s4_ide_initial_load_budget as B
        tag = '<script type="module" src="/static/modules/dom.js"></script>'
        self.assertEqual(["/static/modules/dom.js"], [a or b for a, b in B._ASSET.findall(tag)])


if __name__ == "__main__":
    unittest.main()
