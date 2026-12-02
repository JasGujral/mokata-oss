"""0.0.30 lane D (FR-2) — `mokata tour` shows a real result from THIS repository.

  Languages   Python, TypeScript, Go, Java, Rust, Ruby: the tour names the function defined in the
              most recently changed file and a caller whose `path:line`, re-read from disk, holds
              the call (M4: canned callers red here).
  Targets     tests, vendored and minified files are not callers; a symbol only they call gets the
              zero-caller wording, never a sample; an empty repository says so; the sample is
              labelled "sample" (M6b).
  ReadOnly    the tour writes nothing (M5): the tree is byte-identical after it.
  Labels      the floor's label names the route's build command — `mokata graph build` on the CLI,
              `/mokata:setup full` on the plugin route — and never claims the code graph (M6).
  BeforeIndex setup runs the tour FIRST, then starts the code graph's build once, without waiting
              (M15); setup builds no meaning index.
  Offline     the tour opens no socket.
"""
from __future__ import annotations

import io
import os
import shutil
import socket
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)

from mokata import fixes, tour

GIT = shutil.which("git")

#: (extension, definition, call) per language; `NAME` is the symbol under test.
NAME = "compute_ledger_total"
LANGS = {
    "py": ("def compute_ledger_total(rows):\n    return sum(rows)\n",
           "from lib import compute_ledger_total\n\n\ndef main():\n    return compute_ledger_total([1])\n"),
    "ts": ("export function compute_ledger_total(rows: number[]): number {\n  return 0;\n}\n",
           "import { compute_ledger_total } from './lib';\n\nconst x = compute_ledger_total([1]);\n"),
    "go": ("package lib\n\nfunc compute_ledger_total(rows []int) int {\n\treturn 0\n}\n",
           "package lib\n\nfunc main() {\n\t_ = compute_ledger_total(nil)\n}\n"),
    "java": ("class Lib {\n    static int compute_ledger_total(int[] rows) {\n        return 0;\n    }\n}\n",
             "class App {\n    void run() {\n        int x = Lib.compute_ledger_total(null);\n    }\n}\n"),
    "rs": ("pub fn compute_ledger_total(rows: &[i32]) -> i32 {\n    0\n}\n",
           "fn main() {\n    let x = compute_ledger_total(&[1]);\n}\n"),
}
#: Ruby is in the design's matrix row 6 but NOT in `languages.SOURCE_EXTENSIONS`, which is the
#: rule's own scope (§3c: "any SOURCE_EXTENSIONS language"); a Ruby-only repo gets the LABELLED
#: sample — `Targets.test_a_language_mokata_does_not_read_gets_the_labelled_sample`.
RUBY = ("def compute_ledger_total(rows)\n  rows.sum\nend\n",
        "require_relative 'lib'\n\nx = compute_ledger_total([1])\n")


def _git(d: str, *args: str) -> None:
    env = {k: v for k, v in os.environ.items() if k != "GIT_CONFIG_PARAMETERS"}
    subprocess.run([GIT, "-C", d, "-c", "user.name=t", "-c", "user.email=t@t",
                    "-c", "commit.gpgsign=false", *args], check=True, env=env,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _write(d: str, rel: str, text: str) -> None:
    p = os.path.join(d, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)


def _snapshot(d: str) -> dict:
    out = {}
    for dirpath, _dirs, files in os.walk(d):
        for n in files:
            p = os.path.join(dirpath, n)
            with open(p, "rb") as fh:
                out[p] = fh.read()
    return out


class _Repo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = os.path.realpath(tmp.name)

    def commit(self, files: dict, msg: str = "c") -> None:
        for rel, text in files.items():
            _write(self.d, rel, text)
        _git(self.d, "add", "-A")
        _git(self.d, "commit", "-q", "-m", msg)

    def tour(self, **kw):
        with redirect_stderr(io.StringIO()):
            return tour.run_tour(self.d, **kw)


@unittest.skipUnless(GIT, "git is not on PATH")
class Languages(_Repo):
    def test_a_real_symbol_and_a_caller_reread_from_disk(self):
        root = self.d
        for ext, (lib, app) in LANGS.items():
            with self.subTest(lang=ext):
                # a fresh repo per language, removed with the TemporaryDirectory (which clears the
                # read-only bit Git for Windows puts on loose objects; a bare rmtree does not)
                self.d = os.path.join(root, ext)
                os.makedirs(self.d)
                _git(self.d, "init", "-q")
                self.commit({f"src/app.{ext}": app}, "app")
                self.commit({f"src/lib.{ext}": lib}, "lib")         # the newest change
                res = self.tour(route=fixes.ROUTE_CLI)
                self.assertEqual("lexical floor", res.basis)
                self.assertIsNotNone(res.pick, res.text)
                self.assertEqual(NAME, res.pick.name)
                self.assertEqual(f"src/lib.{ext}", res.pick.def_path)
                self.assertEqual(1, res.pick.count)
                path, line, _snip = res.pick.rows[0]
                with open(os.path.join(self.d, path), encoding="utf-8") as fh:
                    held = fh.read().splitlines()[line - 1]
                self.assertIn(NAME + "(", held, f"{path}:{line} does not hold the call")
                self.assertIn(f"`{NAME}`", res.text)


@unittest.skipUnless(GIT, "git is not on PATH")
class Targets(_Repo):
    def test_callers_only_in_tests_vendor_or_minified_files_are_not_callers(self):
        _git(self.d, "init", "-q")
        lib, app = LANGS["py"]
        self.commit({"tests/test_app.py": app, "vendor/x/app.py": app,
                     "web/app.min.js": "compute_ledger_total(1);\n"})
        self.commit({"src/lib.py": lib})
        res = self.tour(route=fixes.ROUTE_CLI)
        self.assertIsNone(res.pick)
        self.assertIn("no function changed recently is called elsewhere in this repo", res.text)
        self.assertIn("0 callers", res.text)
        self.assertNotIn("sample", res.basis)

    def test_a_language_mokata_does_not_read_gets_the_labelled_sample(self):
        _git(self.d, "init", "-q")
        self.commit({"app.rb": RUBY[1], "lib.rb": RUBY[0]})
        res = self.tour()
        self.assertEqual("sample", res.basis)
        self.assertIn(tour.SAMPLE_NOTE, res.text)

    def test_an_empty_repository_says_so(self):
        res = self.tour()
        self.assertEqual("empty", res.basis)
        self.assertIn("empty repository", res.text)

    def test_the_sample_is_labelled_sample(self):
        _write(self.d, "README.txt", "no source here\n")
        res = self.tour()
        self.assertEqual("sample", res.basis)
        self.assertIn(tour.SAMPLE_NOTE, res.text)


@unittest.skipUnless(GIT, "git is not on PATH")
class ReadOnly(_Repo):
    def test_the_tour_writes_nothing(self):
        _git(self.d, "init", "-q")
        # git's own background maintenance after a commit rewrites .git/objects on its own clock;
        # it is not the tour, so it is switched off before the snapshot is taken.
        _git(self.d, "config", "maintenance.auto", "false")
        _git(self.d, "config", "gc.auto", "0")
        self.commit({"src/app.py": LANGS["py"][1]})
        self.commit({"src/lib.py": LANGS["py"][0]})
        before = _snapshot(self.d)
        self.tour()
        self.assertEqual(before, _snapshot(self.d))


@unittest.skipUnless(GIT, "git is not on PATH")
class Labels(_Repo):
    def setUp(self):
        super().setUp()
        _git(self.d, "init", "-q")
        self.commit({"src/app.py": LANGS["py"][1]})
        self.commit({"src/lib.py": LANGS["py"][0]})

    def test_the_floor_label_names_the_routes_build_command(self):
        cli = self.tour(route=fixes.ROUTE_CLI)
        self.assertIn("lexical floor", cli.text)
        self.assertIn(fixes.render(fixes.fix_for("code-graph", "unbuilt", fixes.ROUTE_CLI)),
                      cli.text)
        self.assertIn("`mokata graph build`", cli.text)
        plug = self.tour(route=fixes.ROUTE_PLUGIN)
        self.assertIn("`/mokata:setup full`", plug.text)
        self.assertNotIn("[code graph]", cli.text + plug.text)

    def test_during_setup_the_label_says_the_build_starts_after_the_tour(self):
        res = self.tour(route=fixes.ROUTE_CLI, setup_followup=True)
        self.assertIn("setup starts the code graph's build in the background right after this "
                      "tour", res.text)

    def test_a_running_build_is_named_with_its_progress(self):
        from mokata.knowledge import crg_build
        st = crg_build.BuildStatus(crg_build.BUILDING, started=0.0)
        with mock.patch.object(crg_build, "build_status", return_value=st):
            res = self.tour(route=fixes.ROUTE_CLI)
        self.assertIn(st.line(), res.text)
        self.assertIn("the tour did not wait for it", res.text)


class BeforeIndex(unittest.TestCase):
    def test_setup_runs_the_tour_then_starts_the_build_once(self):
        import argparse
        from mokata.adoption_modes import ModeWiringResult
        from mokata.cli_commands import setup as S
        from mokata.knowledge import crg_build
        order = []
        outcome = mock.Mock(spec=ModeWiringResult)
        outcome.graph_build_due = True
        with tempfile.TemporaryDirectory() as d, \
                mock.patch("mokata.tour.build_tour",
                           side_effect=lambda *a, **k: order.append("tour") or "TOUR"), \
                mock.patch.object(crg_build, "ensure_building",
                                  side_effect=lambda *a, **k: order.append("build")
                                  or crg_build.BuildStatus(crg_build.BUILDING, started=0.0)), \
                mock.patch.object(crg_build, "build_now",
                                  side_effect=AssertionError("setup waited for the build")), \
                mock.patch.object(S, "render_quickstart", return_value="TABLE"), \
                redirect_stdout(io.StringIO()) as out:
            S._finish_first_run(argparse.Namespace(path=d, plugin=False), "full", outcome)
        self.assertEqual(["tour", "build"], order)
        text = out.getvalue()
        self.assertLess(text.index("TOUR"), text.index("TABLE"))
        self.assertIn("building in the background", text)

    def test_no_build_is_started_when_none_is_due(self):
        import argparse
        from mokata.cli_commands import setup as S
        from mokata.knowledge import crg_build
        outcome = mock.Mock(graph_build_due=False)
        with tempfile.TemporaryDirectory() as d, \
                mock.patch("mokata.tour.build_tour", return_value="TOUR"), \
                mock.patch.object(crg_build, "ensure_building",
                                  side_effect=AssertionError("no build is due")), \
                mock.patch.object(S, "render_quickstart", return_value="TABLE"), \
                redirect_stdout(io.StringIO()):
            S._finish_first_run(argparse.Namespace(path=d, plugin=False), "seatbelt", outcome)

    def test_setup_builds_no_meaning_index(self):
        from mokata import adoption_modes as A
        for gone in ("ACT_SEARCH_INDEX", "_build_search_index", "_search_index_row",
                     "_build_index", "_index_row"):
            self.assertFalse(hasattr(A, gone), gone)


@unittest.skipUnless(GIT, "git is not on PATH")
class Recall(_Repo):
    """r2 H1 — the tour reads the repo's REAL store (`<root>/.mokata/temp_local/memory/memory.db`),
    the one every mokata write lands in; V14 (the repo root handed to `memory_dir_for`) reds."""

    def _seed_decision(self, subject):
        import sqlite3
        from mokata.memory.backends import SQLiteBackend
        from mokata.memory.selection import memory_dir_for
        path = os.path.join(memory_dir_for(os.path.join(self.d, ".mokata")), "memory.db")
        SQLiteBackend(path)                                 # the store's own schema
        con = sqlite3.connect(path)
        con.execute("INSERT INTO memory(id, mtype, subject, status, doc) "
                    "VALUES ('d1', 'decision', ?, 'active', '{}')", (subject,))
        con.commit()
        con.close()
        return path

    def test_the_newest_stored_decision_is_recalled(self):
        _git(self.d, "init", "-q")
        self.commit({"src/app.py": LANGS["py"][1]})
        self.commit({"src/lib.py": LANGS["py"][0]})
        path = self._seed_decision("use postgres for the ledger")
        self.assertTrue(path.startswith(os.path.join(self.d, ".mokata") + os.sep), path)
        res = self.tour()
        self.assertIn("2) Recall — newest decision: use postgres for the ledger", res.text)
        self.assertNotIn("nothing remembered yet", res.text)


    def test_recall_reads_a_live_wal_store_without_changing_it(self):
        """r3 N8 — the store is opened READ-ONLY: a decision that lives only in the `-wal` file is
        read, and the store's files are byte-identical afterwards (a read-write open checkpoints
        the WAL into the main file and deletes it on close)."""
        import sqlite3
        from mokata.memory.backends import SQLiteBackend
        from mokata.memory.selection import memory_dir_for
        _git(self.d, "init", "-q")
        self.commit({"src/app.py": LANGS["py"][1]})
        self.commit({"src/lib.py": LANGS["py"][0]})
        stage = tempfile.mkdtemp(prefix="d-wal-")
        self.addCleanup(shutil.rmtree, stage, True)
        src = os.path.join(stage, "memory.db")
        SQLiteBackend(src)
        writer = sqlite3.connect(src)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("INSERT INTO memory(id, mtype, subject, status, doc) "
                       "VALUES ('w1', 'decision', 'only in the wal', 'active', '{}')")
        writer.commit()
        dest = memory_dir_for(os.path.join(self.d, ".mokata"))
        os.makedirs(dest, exist_ok=True)
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(src + suffix):
                shutil.copyfile(src + suffix, os.path.join(dest, "memory.db" + suffix))
        writer.close()
        if not os.path.exists(os.path.join(dest, "memory.db-wal")):
            self.skipTest("this SQLite left no WAL to read")
        def data():                     # the DATA files (the -shm index is readers' shared memory)
            out = {}
            for name in ("memory.db", "memory.db-wal"):
                p = os.path.join(dest, name)
                if os.path.exists(p):
                    with open(p, "rb") as fh:
                        out[name] = fh.read()
            return out
        before = data()
        res = self.tour()
        self.assertIn("newest decision: only in the wal", res.text)
        self.assertEqual(before, data(), "recall changed the store it only reads")


@unittest.skipUnless(GIT, "git is not on PATH")
class Candidates(_Repo):
    """r2 M5 — the candidate filters, each by behaviour: a minified file with no `.min.` in its name
    (V3), a stoplisted name (V4), a path deleted at HEAD (V16), a hidden directory (V20)."""

    def setUp(self):
        super().setUp()
        _git(self.d, "init", "-q")

    def names(self):
        with redirect_stderr(io.StringIO()):
            return {(n, rel) for n, rel, _line in tour.candidates(self.d)}

    def test_a_file_with_a_minified_line_offers_no_candidate(self):
        long_line = "var pad = '" + "x" * (tour.MINIFIED_LINE + 10) + "';\n"
        self.commit({"web/bundle.js": "function bundled_helper_fn(a) { return a; }\n" + long_line,
                     "web/app.js": "bundled_helper_fn(1);\n"})
        got = {n for n, _r in self.names()}
        self.assertNotIn("bundled_helper_fn", got, "a minified bundle's function was offered")

    def test_a_stoplisted_name_is_never_a_candidate(self):
        self.commit({"src/lib.py": "def process(rows):\n    return rows\n\n\n"
                                   "def compute_ledger_total(rows):\n    return 0\n",
                     "src/app.py": "from lib import process\nprocess([1])\nprocess([2])\n"})
        got = {n for n, _r in self.names()}
        self.assertIn("compute_ledger_total", got)
        self.assertNotIn("process", got)
        res = self.tour(route=fixes.ROUTE_CLI)
        self.assertNotEqual("process", getattr(res.pick, "name", None))

    def test_a_path_deleted_at_head_is_not_read(self):
        self.commit({"src/gone.py": "def vanished_helper(x):\n    return x\n",
                     "src/app.py": LANGS["py"][1]})
        _git(self.d, "rm", "-q", "src/gone.py")
        _git(self.d, "commit", "-q", "-m", "rm")
        self.commit({"src/lib.py": LANGS["py"][0]})
        seen = []
        real = tour._file_defs
        with mock.patch.object(tour, "_file_defs",
                               side_effect=lambda p: seen.append(p) or real(p)):
            self.names()
        self.assertFalse([p for p in seen if p.endswith("gone.py")],
                         "a path gone at HEAD was opened as a candidate source")

    def test_a_hidden_directory_offers_no_candidate(self):
        self.commit({".tooling/gen.py": "def hidden_tool_fn(x):\n    return x\n",
                     "src/app.py": "from gen import hidden_tool_fn\nhidden_tool_fn(1)\n"})
        self.assertFalse([r for _n, r in self.names() if r.startswith(".tooling/")],
                         "a hidden directory's file was offered")


@unittest.skipUnless(GIT, "git is not on PATH")
class Offline(_Repo):
    def test_the_tour_opens_no_socket(self):
        _git(self.d, "init", "-q")
        self.commit({"src/app.py": LANGS["py"][1]})
        self.commit({"src/lib.py": LANGS["py"][0]})
        with mock.patch.object(socket, "socket", side_effect=AssertionError("network")), \
                mock.patch.object(socket, "create_connection",
                                  side_effect=AssertionError("network")):
            res = self.tour()
        self.assertEqual(NAME, res.pick.name)


if __name__ == "__main__":
    unittest.main()
