"""0.0.31 X1 (RT-12): the IDE palette asks the router "what handles this" — the same answer as
`mokata suggest` — and copies the pick, never sends it.

Business rules:
  * `GET /api/palette/route?q=` answers `skill_router.route(q, context_for(<the window's repo>))`,
    byte-for-byte the router's own answer for that repo (P1).
  * In the `>` and `/` lists a description is no longer matched: one word matches a NAME (or slash);
    two words or more ask the router, which shows at most 3 "Suggested" rows when it is sure, else
    its two nearest (P2). A pick is copied to the clipboard; the page never sends it (P2).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

import shutil
import tempfile
import unittest
from pathlib import Path

import _support  # noqa: F401
from test_p0_ide_api_contract import client, fixture
from test_p3_ide_palette_and_find import _node

FEATURES = Path(_support.REPO) / "src" / "mokata" / "ide" / "static" / "features"
PROMPTS = ("find the cause of this flaky test", "write the failing tests first",
           "review my diff before I merge", "make this endpoint faster",
           "turn the approved approach into acceptance criteria", "zzqx plorb")


class P1_TheRouteIsTheRouters(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._d = tempfile.TemporaryDirectory()
        cls.root = cls._d.name
        fixture(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls._d.cleanup()

    def test_p1_each_prompt_answers_as_the_router_does_for_this_repo(self):
        from mokata.skill_router import context_for, route
        c, _app, _st = client(self.root)
        for q in PROMPTS:
            with self.subTest(q=q):
                r = c.get("/api/palette/route", params={"q": q})
                self.assertEqual(200, r.status_code)
                self.assertEqual(route(q, context_for(self.root)).to_dict(), r.json())

    def test_p1_the_answer_reads_the_windows_repo_not_the_server_cwd(self):
        from unittest import mock
        seen = []
        import mokata.skill_router as SR
        real = SR.context_for

        def spy(root, *a, **k):
            seen.append(root)
            return real(root, *a, **k)
        c, _app, _st = client(self.root)
        with mock.patch.object(SR, "context_for", side_effect=spy):
            c.get("/api/palette/route", params={"q": PROMPTS[0]})
        self.assertTrue(seen)
        self.assertTrue(all(str(Path(s).resolve()) == str(Path(self.root).resolve()) for s in seen),
                        seen)

    def test_p1_it_needs_the_session_cookie(self):
        c, _app, _st = client(self.root)
        c.cookies.clear()
        self.assertIn(c.get("/api/palette/route", params={"q": "x y"}).status_code, (401, 403))


@unittest.skipUnless(shutil.which("node"), "node is not on PATH — the page logic runs in a browser")
class P2_ThePage(unittest.TestCase):
    def test_p2_a_description_only_match_is_not_a_row(self):
        js = "globalThis.window = globalThis; globalThis.MK = {};\n" + \
             (FEATURES / "palette.js").read_text(encoding="utf-8") + r"""
const P = MK.palette, out = {};
const slash = [{ name: "refine", slash: "/mokata:refine", description: "Tighten a spec", kind: "command" },
               { name: "debug", slash: "/mokata:debug", description: "Find the cause", kind: "skill" }];
out.tighten = P.rankCommands("tighten", [], slash).length;
out.cause = P.rankCommands("cause", [], slash).length;
out.name = P.rankCommands("refine", [], slash).length;
"""
        o = _node(js)
        self.assertEqual((0, 0, 1), (o["tighten"], o["cause"], o["name"]))

    def test_p2_the_page_copies_and_never_sends(self):
        src = (FEATURES / "palette.js").read_text(encoding="utf-8")
        self.assertIn('"/api/palette/route?q="', src)
        body = src.split("async function suggested(", 1)[1].split("\n  }\n", 1)[0]
        self.assertIn("copySlash(", body)
        for verb in ("POST", "method:", "/api/context", "sendPrompt"):
            self.assertNotIn(verb, body)
        self.assertIn("slice(0, 3)", body)
        self.assertIn("slice(0, 2)", body)
        self.assertIn("words.length < 2", body)


if __name__ == "__main__":
    unittest.main()
