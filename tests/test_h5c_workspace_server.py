"""0.0.32 H5c — the workspace's server side: session titles (RD-8), git-ignored paths hidden (RD-9), the layout store
(IDE-14, `IDE-SPLIT-WORKSPACE`), "what's new" once (REL-6), and the split half of `IDE-TERMINAL-LOCK-LOWS`.

  T   a session's TITLE is a short readable summary: harness markup never shows (paired or cut), leading Markdown marks
      go, it is cut on a word at TITLE_CHARS, nothing readable is "" (the page names the session by its id), and the secret scan runs on every title
      (a flagged prompt's title says it is hidden — never a cut of it). Every session row the window reads carries it.
  I   the explorer hides what git ignores, by git's answer: a `.DS_Store`, an ignored directory and its files are gone
      by default, counted, and listed with `ignored=1`; a tracked file matching an ignore rule stays. Not a repo:
      nothing hidden, state `not_a_repo`. Git cannot answer: nothing hidden, state `unreadable` (never a guess).
      Git runs through `git_safe.Git`: a `GIT_DIR`/`GIT_WORK_TREE`/`GIT_INDEX_FILE` naming another repo decides nothing.
  L   the layout store is per workspace and bounded: absent → defaults; a save merges sizes key by key and clamps them;
      a hostile body is refused; a file mokata cannot read is moved aside (state `refused`), never overwritten.
  W   "what's new" shows the running version's Releases-page entry until dismissed, then `seen`; a memory-only repo
      never shows it (`not_saved`, it would repeat); an unreadable copy says so; the shipped copy IS docs/releases.md.
  K   a terminal resize or close from a page with no live unlock is refused (`TerminalLocked`): the route kind the
      `ide/server` split had to keep.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import _support
from _ide_pair import pair as _pair

from mokata import session_index as SI
from mokata.ide import layout as L
from mokata.ide import nav


class T_SessionTitles(unittest.TestCase):
    def test_t1_harness_markup_never_shows(self):
        cases = {
            "<system-reminder>\n## The user forked the conversation": "",
            "<command-name>/clear</command-name> <command-message>clear</command-message> refactor the loader":
                "refactor the loader",
            "<local-command-stdout></local-command-stdout>": "",
            "## Fix the parser crash": "Fix the parser crash",
            "> quoted ask": "quoted ask",
            "": "",
        }
        for raw, want in cases.items():
            with self.subTest(raw):
                got = SI.title_of(raw)
                self.assertEqual(want, got)
                self.assertNotIn("<", got)

    def test_t1_ordinary_text_with_an_angle_bracket_is_kept(self):
        self.assertEqual("fix the <div> layout", SI.title_of("fix the <div> layout"))

    def test_t2_a_long_prompt_is_cut_on_a_word(self):
        t = SI.title_of("word " * 60)
        self.assertLessEqual(len(t), SI.TITLE_CHARS)
        self.assertTrue(t.endswith("…"))
        self.assertTrue(t[:-1].endswith("word"))

    def test_t3_the_secret_scan_runs_on_every_title(self):
        self.assertEqual(SI.HIDDEN_TITLE, SI.title_of(SI.WITHHELD))
        with mock.patch.object(SI, "label_of", return_value=SI.WITHHELD) as scan:
            self.assertEqual(SI.HIDDEN_TITLE, SI.title_of("any prompt at all"))
        scan.assert_called_once()

    def test_t4_every_session_row_carries_a_title(self):
        from mokata.ide.source import DemoSource
        src = DemoSource()
        rows = src.browser([])["sessions"]
        self.assertTrue(rows)
        for r in rows:
            self.assertEqual(SI.title_of(r["prompt"]), r["title"])


def _git(d, *a):
    subprocess.run(["git", "-C", d, *a], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   env=_support.child_env(dict(os.environ)) if hasattr(_support, "child_env") else None)


class I_IgnoredPathsAreHidden(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="mk-h5c-rd9-")
        self.addCleanup(shutil.rmtree, self.d, True)
        for rel, text in {"src/app.py": "x = 1\n", ".DS_Store": "\0", "build/out.txt": "o\n",
                          "build/deep/more.txt": "m\n", "keep.log": "tracked\n", ".gitignore": ".DS_Store\nbuild/\n*.log\n"}.items():
            p = os.path.join(self.d, *rel.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(text)
        nav.note_change(self.d)

    def _repo(self):
        _git(self.d, "init", "-q")
        _git(self.d, "add", "-f", "keep.log", "src/app.py", ".gitignore")

    def _all(self, **kw):
        out = nav.tree(self.d, filter="", **kw)
        names = []
        for e in out["entries"]:
            names.append(e["path"])
            if e["kind"] == "dir":
                names += [x["path"] for x in nav.tree(self.d, dir=e.get("compact_path", e["path"]), **kw)["entries"]]
        return out, names

    def test_i1_hidden_by_default_counted_and_shown_on_ask(self):
        self._repo()
        out, names = self._all()
        self.assertEqual("hidden", out["ignored"]["state"])
        self.assertNotIn(".DS_Store", names)
        self.assertFalse([n for n in names if n.startswith("build")])
        self.assertIn("keep.log", names, "a tracked file matching an ignore rule is your code")
        self.assertIn("src/app.py", [x["path"] for x in nav.tree(self.d, filter="app")["entries"]])
        self.assertEqual(3, out["ignored"]["count"])
        shown, names2 = self._all(ignored=True)
        self.assertEqual("shown", shown["ignored"]["state"])
        self.assertIn(".DS_Store", names2)

    def test_i1_a_filter_hides_them_too(self):
        self._repo()
        self.assertEqual([], nav.tree(self.d, filter="out.txt")["entries"])
        self.assertEqual(1, len(nav.tree(self.d, filter="out.txt", ignored=True)["entries"]))

    def test_i3_no_git_to_run_hides_nothing_and_says_so(self):
        self._repo()
        from mokata.git_safe import GitSafeError
        with mock.patch("mokata.git_safe.Git.__enter__", side_effect=GitSafeError("no-git", "git was not found")):
            out, names = self._all()
        self.assertEqual("unreadable", out["ignored"]["state"])
        self.assertIn(".DS_Store", names)

    def test_i4_a_hostile_git_environment_hides_no_tracked_file(self):
        self._repo()
        other = tempfile.mkdtemp(prefix="mk-h5c-rd9-other-")
        self.addCleanup(shutil.rmtree, other, True)
        _git(other, "init", "-q")
        for rel, text in {".gitignore": "src/\n", "src/app.py": "y\n"}.items():
            os.makedirs(os.path.dirname(os.path.join(other, rel)), exist_ok=True)
            with open(os.path.join(other, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        hostile = {"GIT_DIR": os.path.join(other, ".git"), "GIT_WORK_TREE": other,
                   "GIT_INDEX_FILE": os.path.join(other, ".git", "index")}
        with mock.patch.dict(os.environ, hostile):
            out, names = self._all()
        self.assertEqual("hidden", out["ignored"]["state"])
        self.assertIn("src/app.py", [x["path"] for x in nav.tree(self.d, filter="app")["entries"]],
                      "another repo's GIT_DIR/GIT_WORK_TREE/GIT_INDEX_FILE must not decide this tree")
        self.assertNotIn(".DS_Store", names)
        self.assertEqual(3, out["ignored"]["count"])

    def test_i2_not_a_repo_hides_nothing_and_says_so(self):
        with mock.patch.object(nav, "_git_read", return_value=(128, "fatal: not a git repository")):
            out, names = self._all()
        self.assertEqual("not_a_repo", out["ignored"]["state"])
        self.assertIn(".DS_Store", names)

    def test_i3_git_that_cannot_answer_hides_nothing_and_says_so(self):
        self._repo()
        answers = iter([(0, "true\n"), (128, "fatal: broken")])
        with mock.patch.object(nav, "_git_read", side_effect=lambda *a: next(answers)):
            out, names = self._all()
        self.assertEqual("unreadable", out["ignored"]["state"])
        self.assertIn("broken", out["ignored"]["note"])
        self.assertIn(".DS_Store", names)


class L_TheLayoutStore(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="mk-h5c-lay-")
        self.addCleanup(shutil.rmtree, self.d, True)
        os.makedirs(os.path.join(self.d, ".mokata"))
        p = mock.patch("mokata.ide.statedir.governed", return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def test_l1_absent_then_saved_merged_and_clamped(self):
        doc, st, _ = L.load(self.d)
        self.assertEqual((L.empty(), L.STATE_ABSENT), (doc, st))
        L.save(self.d, L.merge(doc, {"sizes": {"left": 280, "insp": 99999}}))
        L.save(self.d, L.merge(L.load(self.d)[0], {"sizes": {"term": 5}, "layout": "side"}))
        doc, st, _ = L.load(self.d)
        self.assertEqual(L.STATE_SAVED, st)
        self.assertEqual({"left": 280, "insp": L.MAX_PX, "term": L.MIN_PX}, doc["sizes"])
        self.assertEqual("side", doc["layout"])

    def test_l2_unknown_keys_and_bad_values_are_dropped(self):
        got = L.normalize({"sizes": {"left": "300", "evil": 5, "insp": True, "term": float("nan")},
                           "layout": "sideways", "seen": "<script>", "x": 1})
        self.assertEqual(L.empty(), got)

    def test_l3_a_file_mokata_cannot_read_is_moved_aside_never_overwritten(self):
        path = L.layout_path(self.d)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        doc, st, note = L.load(self.d)
        self.assertEqual((L.empty(), L.STATE_REFUSED), (doc, st))
        self.assertIn("moved aside", note)
        names = os.listdir(_support.fixture_root(os.path.dirname(path)))
        self.assertTrue([n for n in names if n.startswith("layout.json") and n != "layout.json"], names)

    def test_l4_an_ungoverned_repo_writes_nothing(self):
        with mock.patch("mokata.ide.statedir.governed", return_value=False):
            L.save(self.d, {"sizes": {"left": 200}})
            self.assertFalse(os.path.exists(L.layout_path(self.d)))
            self.assertEqual(200, L.load(self.d)[0]["sizes"]["left"])
            self.assertFalse(L.persisted(self.d))


class W_WhatsNewOnce(unittest.TestCase):
    PAGE = ("# Releases\n\n## 9.9.9 — 2027-01-02\n**Big news.**\n\n- **New thing.**\n\n"
            "## 9.9.8 — 2026-12-30\n**Older.**\n")

    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="mk-h5c-wn-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.page = os.path.join(self.d, "releases.md")
        with open(self.page, "w", encoding="utf-8") as fh:
            fh.write(self.PAGE)
        p = mock.patch("mokata.ide.statedir.governed", return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def test_w1_shown_until_dismissed_then_seen(self):
        got = L.whats_new(self.d, "9.9.9", self.page)
        self.assertEqual("show", got["state"])
        self.assertEqual("2027-01-02", got["entry"]["date"])
        self.assertIn("New thing", got["entry"]["markdown"])
        self.assertNotIn("Older", got["entry"]["markdown"])
        L.save(self.d, L.merge(L.load(self.d)[0], {"seen": "9.9.9"}))
        self.assertEqual("seen", L.whats_new(self.d, "9.9.9", self.page)["state"])
        self.assertEqual("show", L.whats_new(self.d, "9.9.8", self.page)["state"], "an upgrade shows the new note")

    def test_w2_no_entry_unreadable_and_memory_only_each_say_so(self):
        self.assertEqual("none", L.whats_new(self.d, "1.0.0", self.page)["state"])
        self.assertEqual("unreadable", L.whats_new(self.d, "9.9.9", self.page + ".gone")["state"])
        with mock.patch("mokata.ide.statedir.governed", return_value=False):
            self.assertEqual("not_saved", L.whats_new(self.d, "9.9.9", self.page)["state"])

    def test_w3_the_shipped_copy_is_the_releases_page(self):
        with open(os.path.join(_support.REPO, "docs", "releases.md"), "rb") as a, open(L.RELEASES_COPY, "rb") as b:
            self.assertEqual(a.read(), b.read(), "refresh src/mokata/ide/releases.md from docs/releases.md")


class _App(unittest.TestCase):
    def setUp(self):
        from starlette.testclient import TestClient
        from mokata.ide.appstate import AppState
        from mokata.ide.server import build_app
        self.d = tempfile.mkdtemp(prefix="mk-h5c-app-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.c = TestClient(build_app(AppState(self.d, "tok", 9999, None, False)), base_url="http://127.0.0.1:9999")
        _pair(self.c)
        self.hdr = {"origin": "http://127.0.0.1:9999"}


class R_Routes(_App):
    def test_r1_layout_round_trip_and_hostile_bodies(self):
        self.assertIn(self.c.get("/api/layout", headers=self.hdr).json()["state"], ("absent", "saved"))
        r = self.c.post("/api/layout", json={"sizes": {"left": 333, "nope": 1}, "layout": "side"}, headers=self.hdr)
        self.assertEqual(200, r.status_code, r.text)
        got = self.c.get("/api/layout", headers=self.hdr).json()
        self.assertEqual(({"left": 333}, "side"), (got["sizes"], got["layout"]))
        for bad in ({"layout": "sideways"}, {"x": 1}, "a string", {"sizes": "x" * 5000}):
            with self.subTest(bad=str(bad)[:30]):
                self.assertEqual(400, self.c.post("/api/layout", json=bad, headers=self.hdr).status_code)

    def test_k1_resize_and_close_need_a_live_unlock(self):
        for path in ("/api/term/resize", "/api/term/close"):
            with self.subTest(path):
                r = self.c.post(path, json={"cols": 80, "rows": 24}, headers=self.hdr)
                self.assertNotEqual(200, r.status_code)
                self.assertEqual("TerminalLocked", r.json().get("error"), r.text)


if __name__ == "__main__":
    unittest.main()
