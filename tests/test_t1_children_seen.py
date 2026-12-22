"""0.0.32 T1: the test tooling sees Python children and threads (matrix T1-T7)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

import _child_census
import _support

REPO = _support.REPO
SITE = _child_census.CHILD_SITE_DIR
SH, BASH, ENV = (shutil.which(n) for n in ("sh", "bash", "env"))
TRACER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_proof_tracer.py")


def _run(code_args, env=None, latch=None):
    env = dict(os.environ if env is None else env)
    if latch is not None:
        env["MOKATA_CHILD_LATCH"] = latch
    return subprocess.run([sys.executable] + code_args, env=env, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL)


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="mk-t1-"))
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        self.latch = os.path.join(self.tmp, "latch.jsonl")
        n = len(_support.CORPUS_LATCH)
        self.addCleanup(lambda: _support.CORPUS_LATCH.__delitem__(slice(n, None)))   # planted reds are the SUBJECT

    def site(self, method=None):
        return "test_t1_children_seen.py:%s.%s" % (type(self).__name__, method or self._testMethodName)

    def plant(self, kind, category, method=None, count=1):
        """A census row for THIS test method only: the planted unreached child is the subject, not a leak."""
        return mock.patch.object(_child_census, "rows", return_value={
            (self.site(method), kind): _child_census.Row(category, count, "verbatim:.github/workflows/release.yml",
                                                         "planted: the unreached child is the subject of this test")})

    def none(self):
        return mock.patch.object(_child_census, "rows", return_value={})


class TheCorpusNetInChildren(_Base):
    def test_T1_a_child_that_walks_the_repo_is_red_and_named(self):
        r = _run(["-c", "import os;list(os.walk(%r))" % REPO], latch=self.latch)
        self.assertNotEqual(r.returncode, 0, r.stderr)
        rows = [json.loads(x) for x in open(self.latch, encoding="utf-8")]
        self.assertEqual(len(rows), 1)
        self.assertIn("-c", rows[0]["argv"])
        self.assertEqual(rows[0]["where"], "<string>:1")

    def test_T1_the_run_wrapper_fails_the_test_that_launched_it(self):
        class Inner(unittest.TestCase):
            def test_it(self):
                subprocess.run([sys.executable, "-c", "import os;list(os.listdir(%r))" % REPO], check=False)
        res = unittest.TestResult()
        saved = os.environ["MOKATA_CHILD_LATCH"]
        os.environ["MOKATA_CHILD_LATCH"] = self.latch          # the planted red is the SUBJECT, not this test's
        try:
            # the wrapper reads the latch named in the environment, so point both at the planted file
            Inner("test_it").run(res)
        finally:
            os.environ["MOKATA_CHILD_LATCH"] = saved
        self.assertEqual(len(res.failures), 1, res.errors)
        self.assertIn("Python child", res.failures[0][1])

    def test_a_stdlib_only_child_walk_is_red(self):
        r = _run(["-m", "compileall", "-q", os.path.join(REPO, "scripts")], latch=self.latch)
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue(os.path.exists(self.latch))

    def test_the_legal_children_are_green(self):
        fx = os.path.join(self.tmp, "fx")
        os.makedirs(fx)
        for label, code in {
            "a fixture outside the repo": "import os;list(os.walk(%r))" % fx,
            "a read of one file, no enumeration": "open(%r, 'rb').close()" % os.path.join(REPO, "README.md"),
            "the import system listing the repo": "import sys;sys.path.insert(0,%r);import mokata" % os.path.join(REPO, "src"),
        }.items():
            with self.subTest(label):
                r = _run(["-c", code], latch=self.latch)
                self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(self.latch))

    def test_a_nested_test_process_is_judged_by_its_own_net_not_twice(self):
        """`python -m unittest ...` as a child (test_b1's nested suite) loads `_support`: the planted probes of
        `test_stage3_corpus_walk` there walk the repo ON PURPOSE and are graded by the in-process net. The
        child-site must not also red them, or the nested run's verdict is the child-site's, not the test's.
        r2 N1: the in-process net that judged it still writes the PARENT's latch, exactly once."""
        probe = os.path.join(self.tmp, "probe_mod.py")
        with open(probe, "w", encoding="utf-8") as fh:
            fh.write("import os\nos.listdir(%r)\n" % REPO)
        tests = os.path.dirname(os.path.abspath(__file__))
        code = "import sys;sys.path[:0]=[%r, %r];import _support;_support.CORPUS_LATCH.clear()" % (tests, self.tmp)
        r = _run(["-c", code + ";import probe_mod"], latch=self.latch)       # `<string>` + a tmp module: still red
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(self.latch), r.stderr)
        planted = os.path.join(tests, "_t1_nested_probe.py")
        with open(planted, "w", encoding="utf-8") as fh:
            fh.write("import os\nos.listdir(%r)\n" % REPO)
        self.addCleanup(lambda: os.path.exists(planted) and os.unlink(planted))
        latch2 = os.path.join(self.tmp, "latch2.jsonl")
        r = _run(["-c", "import sys;sys.path.insert(0, %r);import _support\ntry:\n import _t1_nested_probe\n"
                  "except BaseException as e:\n print(type(e).__name__)" % tests], latch=latch2)
        self.assertEqual(r.stdout.strip(), "CorpusOutsideTheDoor", r.stderr)    # the in-process net judged it
        with open(latch2, encoding="utf-8") as fh:                                # ... and told the parent (r2 N1),
            self.assertEqual(len(fh.read().splitlines()), 1, "one net, one line")  # the site stood down: once

    def test_the_door_still_answers_in_the_parent(self):
        self.assertTrue(list(_support.iter_files(REPO, _support.SHIPS))[:1])


class TheCensus(_Base):
    def test_T2_an_explicit_env_without_the_variable_is_named(self):
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "MOKATA_CHILD_SITE")}
        with self.none(), self.assertRaises(_child_census.UnreachedChild):
            subprocess.run([sys.executable, "-c", "pass"], env=env)
        self.assertEqual(_child_census.CHILD_CENSUS[-1][:3], (self.site(), "explicit-env", "snippet"))

    def test_T3_isolated_flags_are_named(self):
        for flag in ("-I", "-E", "-S", "-IS", "-Ic"):
            args = [flag, "pass"] if flag == "-Ic" else [flag, "-c", "pass"]
            with self.subTest(flag=flag), self.none(), self.assertRaises(_child_census.UnreachedChild):
                subprocess.run([sys.executable] + args)
        self.assertEqual(_child_census.CHILD_CENSUS[-1][1], "isolated-flag")

    def test_a_row_for_this_call_site_with_the_true_category_allows_it(self):
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        with self.plant("explicit-env", "snippet"):
            self.assertEqual(subprocess.run([sys.executable, "-c", "pass"], env=env).returncode, 0)
        rows = {(self.site(), "explicit-env"): _child_census.Row("snippet", 9, "verbatim:.github/workflows/release.yml", "")}
        with mock.patch.object(_child_census, "rows", return_value=rows), self.assertRaises(_child_census.UnreachedChild):
            subprocess.run([sys.executable, "-c", "pass"], env=env)

    def test_M1_a_row_names_a_call_site_not_a_module(self):
        """The verifier's plant: a module with a row for ONE test must not let another test's child through."""
        env = {}
        elsewhere = {("test_t1_children_seen.py:TheCensus.test_some_other_test", "explicit-env"):
                     _child_census.Row("snippet", 1, "verbatim:.github/workflows/release.yml",
                                       "a true reason for ANOTHER call site")}
        walk = "import os;print(sum(1 for _ in os.walk(%r)))" % REPO
        with mock.patch.object(_child_census, "rows", return_value=elsewhere):
            with self.assertRaises(_child_census.UnreachedChild) as cm:
                subprocess.run([sys.executable, "-c", walk], env=env)
        self.assertIn(self.site(), str(cm.exception))

    def test_M1_a_row_whose_category_is_not_the_spawns_is_refused(self):
        env = {}
        for wrong in ("entry-point", "script", "nested-unittest", "module", "launcher"):
            with self.subTest(wrong), self.plant("explicit-env", wrong), \
                    self.assertRaisesRegex(_child_census.UnreachedChild, "its row says category"):
                subprocess.run([sys.executable, "-c", "pass"], env=env)

    def test_M1_the_category_is_read_from_the_argv(self):
        py = sys.executable
        for argv, want in (([py, "-c", "pass"], "snippet"), ([py, "-B", "-c", "x"], "snippet"),
                           ([py, "-m", "mokata", "doctor"], "entry-point"),
                           ([py, "-m", "mokata_emit", "stop"], "entry-point"),
                           ([py, "-m", "mokata.hook_cli", "x"], "entry-point"),
                           ([py, "-m", "unittest", "t"], "nested-unittest"),
                           ([py, "-m", "bench.ab", "run"], "module"),
                           ([py, "scripts/x.py"], "script"),
                           ([py, "src/mokata/hooks/x.py"], "entry-point"),
                           ([py, "-X", "utf8", "-I", "-c", "x"], "snippet"),
                           ([py, "-Ic", "x"], "snippet")):
            with self.subTest(argv=argv):
                self.assertEqual(_child_census.python_category(argv), want)

    def test_M1_an_env_made_by_child_env_is_reached_and_a_walk_in_it_is_caught(self):
        """The explicit-env child that used to be silent now loads the site: no row, and a walk is red."""
        env = _support.child_env({"PATH": os.environ.get("PATH", ""), "PYTHONPATH": os.path.join(REPO, "src")})
        self.assertEqual(env["PYTHONPATH"].split(os.pathsep)[0], SITE)
        self.assertIn(os.path.join(REPO, "src"), env["PYTHONPATH"].split(os.pathsep))
        before = len(_child_census.CHILD_CENSUS)
        with self.none():
            r = _run(["-c", "import os;list(os.walk(%r))" % REPO], env=env, latch=self.latch)
        self.assertNotEqual(r.returncode, 0, "a walk in a child with an explicit env must now be caught")
        self.assertEqual(before, len(_child_census.CHILD_CENSUS))
        self.assertEqual(len(open(self.latch, encoding="utf-8").read().splitlines()), 1)

    def test_a_reached_child_and_a_non_launcher_non_python_child_are_not_named(self):
        before = len(_child_census.CHILD_CENSUS)
        subprocess.run([sys.executable, "-c", "pass"])
        subprocess.run(["git", "--version"], capture_output=True)
        self.assertEqual(before, len(_child_census.CHILD_CENSUS))

    def test_M3_a_launcher_that_drops_the_site_is_named(self):
        bare = {"PATH": os.environ.get("PATH", "")}
        py = sys.executable
        cases = {
            "shell=True, env without the site": {"args": "%s -c pass" % py, "shell": True, "env": bare},
            "sh -c with the python isolated": dict(args=[SH, "-c", "%s -I -c pass" % py]),
            "env -i": dict(args=[ENV, "-i", py, "-c", "pass"]),
            "env -u PYTHONPATH": dict(args=[ENV, "-u", "PYTHONPATH", py, "-c", "pass"]),
            "bash -c env -i": dict(args=[BASH, "-c", "env -i %s -c pass" % py]),
            "sh -c PYTHONPATH replaced": dict(args=[SH, "-c", "PYTHONPATH=/x %s -c pass" % py]),
        }
        for label, kw in cases.items():
            with self.subTest(label), self.none(), self.assertRaises(_child_census.UnreachedChild) as cm:
                subprocess.run(capture_output=True, stdin=subprocess.DEVNULL, **kw)
            self.assertIn("launcher", str(cm.exception), label)
            self.assertEqual(_child_census.CHILD_CENSUS[-1][1:3], ("launcher", "launcher"), label)

    def test_M3_a_launcher_that_keeps_the_site_is_reached_and_a_walk_through_it_is_caught(self):
        import shlex
        before = len(_child_census.CHILD_CENSUS)
        for label, kw in {
            "shell=True, inherited env": {"args": "%s -c pass" % sys.executable, "shell": True},
            "shell=True, child_env": {"args": "%s -c pass" % sys.executable, "shell": True,
                                          "env": _support.child_env({"PATH": os.environ.get("PATH", "")})},
            "sh -c": dict(args=[SH, "-c", "%s -c pass" % shlex.quote(sys.executable)]),
        }.items():
            with self.subTest(label), self.none():
                self.assertEqual(subprocess.run(capture_output=True, stdin=subprocess.DEVNULL, **kw).returncode, 0)
        self.assertEqual(before, len(_child_census.CHILD_CENSUS))
        env = _support.child_env({"PATH": os.environ.get("PATH", "")})
        env["MOKATA_CHILD_LATCH"] = self.latch
        walk = [sys.executable, "-c", "import os;list(os.walk(%r))" % REPO]
        r = subprocess.run(subprocess.list2cmdline(walk) if os.name == "nt" else shlex.join(walk),
                           shell=True, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue(os.path.exists(self.latch), r.stderr)

    def test_env_unsetting_an_unrelated_variable_keeps_the_site(self):
        with self.none():
            self.assertEqual(subprocess.run([ENV, "-u", "CLAUDECODE", sys.executable, "-c", "pass"],
                                            stdin=subprocess.DEVNULL).returncode, 0)

    def test_a_row_for_a_launcher_must_say_launcher(self):
        with self.plant("launcher", "launcher"):
            self.assertEqual(subprocess.run([ENV, "-i", sys.executable, "-c", "pass"],
                                            stdin=subprocess.DEVNULL).returncode, 0)

    def test_the_committed_census_is_call_site_keyed_and_true(self):
        import ast
        tests = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(tests, "_child_census.tsv"), encoding="utf-8") as fh:
            lines = [l for l in fh.read().splitlines() if l.strip() and not l.startswith("#")]
        seen = set()
        for n, line in enumerate(lines, 1):
            cols = line.split("\t")
            self.assertEqual(len(cols), 6, "row %d" % n)
            site, kind, category, _count, _because, reason = cols
            self.assertIn(kind, ("explicit-env", "isolated-flag", "launcher"), site)
            self.assertIn(category, _child_census.CATEGORIES, site)
            self.assertGreater(len(reason.strip()), 10, "row %d has no reason" % n)
            self.assertNotIn((site, kind), seen, "duplicate row")
            seen.add((site, kind))
            self.assertRegex(site, r"^[\w.]+\.py:(?:\w+\.)?\w+$", "a row names a call site, never a module")
            fname, _, func = site.partition(":")
            func = func.rsplit(".", 1)[-1]
            with open(os.path.join(tests, fname), encoding="utf-8") as src:
                names = {f.name for f in ast.walk(ast.parse(src.read()))
                         if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))}
            self.assertIn(func, names, "row %d names a function that is gone: %s" % (n, site))


class AWindowsCommandLineIsAnArgv(unittest.TestCase):
    """0.0.32 release: on Windows the audit event carries the command LINE. `shlex` read it and raised on the
    first snippet with a double quote in it, so every such spawn died with "No closing quotation" (52 tests of
    the release PR's Windows cells). The parser is graded here on every OS."""

    HARD = ['', 'a b', '"', 'print("x")', "it's", 'odd " quote', 'C:\\Program Files\\py.exe', 'ends\\', 'ends sp\\',
            '\\"', '\\\\"', 'a\tb', '\n', '{"k": "v w"}', "import os;os.walk('D:\\\\a')", 'é', '%PATH%', '^&|']

    def test_it_is_the_inverse_of_list2cmdline(self):
        import random
        rng = random.Random(32)
        cases = [["py.exe", w] for w in self.HARD] + [["py.exe", *self.HARD]]
        cases += [["py.exe", *("".join(rng.choice('ab "\\\'\t') for _ in range(rng.randrange(9)))
                               for _ in range(rng.randrange(1, 5)))] for _ in range(4000)]
        for argv in cases:
            self.assertEqual(_child_census.windows_argv(subprocess.list2cmdline(argv)), argv)

    def test_no_line_raises(self):
        for line in ('"', 'py -c "x', "cmd /c '", '\\', '', '   ', 'cmd /c', 'cmd.exe /c "'):
            with self.subTest(line=line):
                self.assertIsInstance(_child_census.windows_argv(line), list)

    def test_a_cmd_line_keeps_its_command_whole(self):
        inner = 'python -I -c "print(1)" > out.txt'
        for head in ("cmd /c ", "C:\\Windows\\system32\\cmd.exe /c ", "cmd.exe /d /s /c "):
            for body in ('"%s"' % inner, inner):
                argv = _child_census.windows_argv(head + body)
                self.assertEqual(argv[-1], inner)
                self.assertEqual(argv[-2], "/c")
        self.assertTrue(_child_census._launcher_blocks(["cmd.exe", "/c", inner]), "an isolated Python is named")

    def test_a_quoted_isolated_python_under_cmd_is_named(self):
        self.assertTrue(_child_census._launcher_blocks(["cmd.exe", "/c", '"C:\\x y\\python.exe" -I -c pass']))
        self.assertFalse(_child_census._launcher_blocks(["cmd.exe", "/c", '"C:\\x y\\python.exe" -c pass']))

    def test_the_tree_tool_net_reads_a_cmd_command_with_its_paths_whole(self):
        for head in (["cmd.exe", "/c"], ["cmd.exe", "/d", "/s", "/c"]):
            self.assertEqual(_support._segments(head + [r'"C:\g it\grep.exe" -r x C:\tmp\fx && dir']),
                             [[r"C:\g it\grep.exe", "-r", "x", r"C:\tmp\fx"], ["dir"]])

    def test_a_pip_installed_mokata_is_the_product_not_a_library(self):
        """`windows-probe.yml` runs `pip install .`: the product's own walk was named as `<stdlib only>`."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("_t1_site2", os.path.join(SITE, "sitecustomize.py"))
        site = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(site)
        lib = os.path.join(site._norm(tempfile.gettempdir()), "site-packages", "")
        kind = site._make_kind_of(lambda p: False, (lib,), "", "", ("/no-tests/", "/no-scripts/"), "/no-importlib/")
        for rel, want in (("mokata/detect.py", "src"), ("mokata_emit/x.py", "src"), ("mokata_other/x.py", "skip"), ("rich/x.py", "skip")):
            code = compile("0", os.path.join(lib, *rel.split("/")), "exec")
            self.assertEqual(kind(code), want, rel)

    def test_two_files_with_the_same_code_are_judged_apart(self):
        here = compile("def f(): pass", __file__, "exec")
        away = compile("def f(): pass", os.path.join(tempfile.gettempdir(), "away.py"), "exec")
        self.assertEqual(here, away, "the premise: Python calls these two code objects equal")
        self.assertEqual([_support._kind_of(here), _support._kind_of(away)], ["tests", "other"])

    def test_a_file_on_another_drive_is_outside_the_repo_not_a_crash(self):
        """The runner's temp is on C: and the checkout on D:. `relpath` raises between the two, so the child's
        net died before it wrote the latch, and the walk it had caught was told to no one."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("_t1_site", os.path.join(SITE, "sitecustomize.py"))
        site = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(site)
        tmp = tempfile.mkdtemp(prefix="mk-t1-drive-")
        self.addCleanup(shutil.rmtree, tmp, True)
        latch = os.path.join(tmp, "latch.jsonl")
        with mock.patch.object(site.sys, "addaudithook"):
            audit = site.install_corpus_net(REPO, latch)
        walker = {}
        exec(compile("def walk(audit, repo):\n    audit('os.listdir', (repo,))\n",       # a file outside the repo
                     os.path.join(tmp, "probe_mod.py"), "exec"), walker)
        with mock.patch.object(site.os.path, "relpath", side_effect=ValueError("path is on mount 'C:'")):
            with self.assertRaises(site.ChildCorpusWalk):
                walker["walk"](audit, REPO)
        self.assertTrue(os.path.exists(latch))

    def test_env_exe_that_drops_the_site_is_named(self):
        for exe in ("/usr/bin/env", r"C:\Program Files\Git\usr\bin\env.EXE"):
            self.assertTrue(_child_census._launcher_blocks([exe, "-i", "python", "-c", "pass"]), exe)
            self.assertTrue(_child_census._launcher_blocks([exe, "-u", "PYTHONPATH", "python"]), exe)
            self.assertFalse(_child_census._launcher_blocks([exe, "-u", "CLAUDECODE", "python"]), exe)


class TheSiteFailsLoudAndStaysTestOnly(_Base):
    def test_T6_a_missing_sitecustomize_reds_the_suite(self):
        with mock.patch.object(_child_census, "CHILD_SITE_DIR", self.tmp):
            with self.assertRaisesRegex(RuntimeError, "sitecustomize.py is missing"):
                _child_census.child_site_env()

    def test_T6_the_hook_is_live_in_a_probe_child(self):
        r = _run(["-c", "import sys;print(getattr(sys,'_mokata_child_hook',False))"])
        self.assertEqual(r.stdout.strip(), "True", r.stderr)

    def test_T6_a_broken_sitecustomize_is_not_swallowed(self):
        d = os.path.join(self.tmp, "broken")
        os.makedirs(d)
        with open(os.path.join(d, "sitecustomize.py"), "w", encoding="utf-8") as fh:
            fh.write("raise RuntimeError('planted')\n")
        env = dict(os.environ, PYTHONPATH=d)
        with self.plant("explicit-env", "snippet"):
            r = _run(["-c", "pass"], env=env)
        self.assertIn("planted", r.stderr)

    def test_the_active_site_adds_no_module_to_a_childs_import_graph(self):
        """The import-graph probes (`test_hb_hook_budget`, `test_r6_*`, `test_si_1_*` ...) count a child's
        `sys.modules`: loading the site must add `sitecustomize` and nothing else."""
        code = "import sys,json;print(json.dumps(sorted(sys.modules)))"
        bare = {"PATH": os.environ.get("PATH", "")}
        with self.plant("explicit-env", "snippet"):
            off = set(json.loads(_run(["-c", code], env=bare).stdout))
        on = set(json.loads(_run(["-c", code], env=_support.child_env(bare)).stdout))
        self.assertEqual(on - off, {"sitecustomize"})

    def test_T7_without_the_sentinel_nothing_is_installed(self):
        for label, extra in (("absent", None), ("stale", os.path.join(self.tmp, "other"))):
            with self.subTest(label):
                env = {k: v for k, v in os.environ.items() if k != "MOKATA_CHILD_SITE"}
                if extra:
                    env["MOKATA_CHILD_SITE"] = extra
                with self.plant("explicit-env", "snippet", count=2):
                    r = _run(["-c", "import sys,os;print(getattr(sys,'_mokata_child_hook',False));list(os.walk(%r))" % REPO],
                             env=env)
                self.assertEqual(r.stdout.split()[0], "False", r.stderr)
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_T7_no_shipped_file_names_the_child_site(self):
        needle = "_child_" + "site"
        hits = []
        for rel, ab in _support.iter_files(REPO, _support.SHIPS):
            if rel.startswith(("src/", "scripts/")) and rel.endswith((".py", ".sh", ".toml", ".json")):
                with open(ab, encoding="utf-8", errors="replace") as fh:
                    if needle in fh.read():
                        hits.append(rel)
        self.assertEqual(hits, [])


_FIX_SRC = textwrap.dedent('''\
    def only_in_child():
        return 1


    def only_in_thread():
        return 2


    def in_process():
        return 3
''')
_FIX_TEST = textwrap.dedent('''\
    import os, subprocess, sys, threading, unittest


    class T(unittest.TestCase):
        def test_child(self):
            r = subprocess.run([sys.executable, "-c", "import kid;kid.only_in_child()"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

        def test_thread(self):
            import kid
            t = threading.Thread(target=kid.only_in_thread)
            t.start()
            t.join()

        def test_main(self):
            import kid
            kid.in_process()
''')


class TheTracer(_Base):
    def _trace(self, *args):
        root = os.path.join(self.tmp, "root")
        os.makedirs(os.path.join(root, "src", "mokata"))
        os.makedirs(os.path.join(root, "tests"))
        open(os.path.join(root, "src", "mokata", "__init__.py"), "w", encoding="utf-8").close()
        with open(os.path.join(root, "src", "mokata", "kid.py"), "w", encoding="utf-8") as fh:
            fh.write(_FIX_SRC)
        with open(os.path.join(root, "tests", "test_kid.py"), "w", encoding="utf-8") as fh:
            fh.write(_FIX_TEST.replace("import kid", "from mokata import kid").replace('"import kid;kid', '"from mokata import kid;kid'))
        out = os.path.join(self.tmp, "out.json")
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([os.path.join(root, "src"), os.environ["PYTHONPATH"]]))
        r = subprocess.run([sys.executable, TRACER, root, out, *args], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(out, encoding="utf-8") as fh:
            return json.load(fh)

    def _lines(self, res):
        return set(res["lines"].get("src/mokata/kid.py", []))

    def test_T4_a_line_reached_only_in_a_child_is_traced(self):
        res = self._trace("ids", "test_kid.T.test_child")
        self.assertEqual(res["failures"], 0, res)
        self.assertIn(2, self._lines(res))          # only_in_child's body
        self.assertNotIn(6, self._lines(res))

    def test_T5_a_line_reached_only_in_a_thread_is_traced(self):
        res = self._trace("ids", "test_kid.T.test_thread")
        self.assertIn(6, self._lines(res))
        self.assertNotIn(2, self._lines(res))
        self.assertIn("threading.Thread.start", res["escapes"])

    def test_the_main_thread_is_still_traced(self):
        res = self._trace("ids", "test_kid.T.test_main")
        self.assertIn(10, self._lines(res))

    # -- M2: the tracer's "reached" is the census's, one predicate ------------------------------------
    def _child_trace(self, name, env_expr, flag):
        root = os.path.join(self.tmp, "root_" + name)
        os.makedirs(os.path.join(root, "src", "mokata"))
        os.makedirs(os.path.join(root, "tests"))
        open(os.path.join(root, "src", "mokata", "__init__.py"), "w", encoding="utf-8").close()
        with open(os.path.join(root, "src", "mokata", "kid.py"), "w", encoding="utf-8") as fh:
            fh.write(_FIX_SRC)
        with open(os.path.join(root, "tests", "test_kid.py"), "w", encoding="utf-8") as fh:
            fh.write("import os, subprocess, sys, unittest\nsys.path.insert(0, %r)\nimport _child_census as _c\n"
                     "SRC = %r\n\n\nclass T(unittest.TestCase):\n    def test_child(self):\n"
                     "        subprocess.run([sys.executable, %s, 'from mokata import kid;kid.only_in_child()'], %s,\n"
                     "                       capture_output=True)\n" % (os.path.dirname(TRACER), os.path.join(root, "src"),
                                                                        flag, env_expr))
        out = os.path.join(self.tmp, name + ".json")
        r = subprocess.run([sys.executable, TRACER, root, out, "ids", "test_kid.T.test_child"],
                           env=dict(os.environ, PYTHONPATH=os.path.join(root, "src") + os.pathsep + os.environ["PYTHONPATH"]),
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(out, encoding="utf-8") as fh:
            return json.load(fh)

    def test_M2_a_child_whose_env_replaces_pythonpath_is_not_proven_never_silently_empty(self):
        res = self._child_trace("a", 'env=dict(os.environ, PYTHONPATH=SRC)', "'-c'")
        self.assertTrue(self._lines(res) or res["unreached"], "neither covered lines nor an unreached entry: %r" % res)
        self.assertTrue(res["unreached"], res)

    def test_M2_a_combined_flag_child_is_not_proven(self):
        res = self._child_trace("b", 'env=dict(os.environ)', "'-Ic'")
        self.assertTrue(res["unreached"], res)
        self.assertFalse(self._lines(res), res)

    def test_M2_a_child_whose_env_went_through_child_env_is_traced(self):
        res = self._child_trace("c", 'env=_c.with_site(dict(os.environ, PYTHONPATH=SRC))', "'-c'")
        self.assertIn(2, self._lines(res), res)
        self.assertEqual(res["unreached"], [], res)

    def test_M2_the_tracer_and_the_census_share_one_predicate(self):
        src = open(TRACER, encoding="utf-8").read()
        self.assertIn("_child_census.traceable", src)
        env_ok = _support.child_env({})
        env_no_site = {k: v for k, v in env_ok.items() if k != "PYTHONPATH"}
        py = sys.executable
        for argv, env, reached in (([py, "-c", "x"], env_ok, True), ([py, "-c", "x"], env_no_site, False),
                                   ([py, "-Ic", "x"], env_ok, False), ([py, "-X", "utf8", "-I", "-c", "x"], env_ok, False),
                                   (["git", "x"], env_ok, False), (["sh", "-c", "x"], env_ok, True),
                                   (["env", "-i", py], env_ok, False)):
            with self.subTest(argv=argv, site=env is env_ok):
                self.assertEqual(_child_census.traceable(argv, env), reached)
                self.assertEqual(_child_census.child_kind(argv, env) is None
                                 and (_child_census._is_python(argv) or _child_census._is_launcher(argv)), reached)


    def test_an_unreachable_child_is_reported_not_proven(self):
        root = os.path.join(self.tmp, "root2")
        os.makedirs(os.path.join(root, "src", "mokata"))
        os.makedirs(os.path.join(root, "tests"))
        with open(os.path.join(root, "tests", "test_iso.py"), "w", encoding="utf-8") as fh:
            fh.write("import subprocess, sys, unittest\nclass T(unittest.TestCase):\n"
                     "    def test_it(self):\n        subprocess.run([sys.executable, '-I', '-c', 'pass'])\n")
        out = os.path.join(self.tmp, "o2.json")
        r = subprocess.run([sys.executable, TRACER, root, out, "module", "test_iso.py"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(json.load(open(out, encoding="utf-8"))["unreached"]), 1)


# ------------------------------------------------------------------------------------------ round 2
_WALKER = "import os, sys\n%s\ntry:\n    print('walked', sum(1 for _ in os.walk(%r)))\nexcept Exception as e:\n    print('swallowed', type(e).__name__)\n"
_NESTED = textwrap.dedent('''\
    import os, unittest, _support


    class T(unittest.TestCase):
        def test_a_planted_probe_that_retracts(self):
            n = len(_support.CORPUS_LATCH)
            with self.assertRaises(_support.CorpusOutsideTheDoor):
                os.listdir(_support.REPO)
            del _support.CORPUS_LATCH[n:]
''')
_NESTED_REAL = '''
    def test_a_real_walk_the_test_swallows(self):
        try:
            os.listdir(_support.REPO)
        except Exception:
            pass
'''


class EveryNetThatCatchesAChildTellsTheParent(_Base):
    """N1 (r2): whichever net catches a walk inside a child (the site's, or `_support`'s in a child that imported it),
    the parent's latch is written, so the PARENT test is red even when it ignores the child's return code."""

    def planted(self, where, body):
        path = os.path.join(REPO, where, "_zz_t1r2_%d_%s.py" % (os.getpid(), self._testMethodName[-12:]))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)
        self.addCleanup(lambda: os.path.exists(path) and os.unlink(path))
        return path

    def judged(self, body):
        """Run `body` as a test whose child latch is this test's planted one; the planted red is the SUBJECT."""
        class Inner(unittest.TestCase):
            def test_it(inner):
                body()
        res = unittest.TestResult()
        saved = os.environ["MOKATA_CHILD_LATCH"]
        os.environ["MOKATA_CHILD_LATCH"] = self.latch
        try:
            Inner("test_it").run(res)
        finally:
            os.environ["MOKATA_CHILD_LATCH"] = saved
        return res

    def latched(self):
        return open(self.latch, encoding="utf-8").read().splitlines() if os.path.exists(self.latch) else []

    def test_N1_a_tests_helper_that_imports_support_and_walks_reds_the_parent_that_ignores_rc(self):
        walker = self.planted("tests", _WALKER % ("import _support", REPO))
        out = []
        res = self.judged(lambda: out.append(subprocess.run([sys.executable, walker], capture_output=True, text=True,
                                                            stdin=subprocess.DEVNULL, check=False)))
        self.assertIn("swallowed", out[0].stdout, out[0].stderr)            # the child hid it and exited 0
        self.assertEqual(out[0].returncode, 0, out[0].stderr)
        self.assertEqual(len(res.failures), 1, "the parent stayed green: %r" % (res.errors,))
        self.assertEqual(len(self.latched()), 1, "judged once, by one net")

    def test_N1_a_scripts_program_that_imports_support_and_walks_reds_the_parent(self):
        tests = os.path.dirname(os.path.abspath(__file__))
        walker = self.planted("scripts", _WALKER % ("sys.path.insert(0, %r)\nimport _support" % tests, REPO))
        res = self.judged(lambda: subprocess.run([sys.executable, walker], capture_output=True,
                                                 stdin=subprocess.DEVNULL, check=False))
        self.assertEqual(len(res.failures), 1, "the parent stayed green: %r" % (res.errors,))
        self.assertEqual(len(self.latched()), 1)

    def _nested(self, body):
        mod = self.planted("tests", body)
        name = os.path.basename(mod)[:-3]
        out = []
        res = self.judged(lambda: out.append(subprocess.run(
            [sys.executable, "-m", "unittest", name], cwd=os.path.dirname(mod), capture_output=True, text=True,
            stdin=subprocess.DEVNULL, check=False)))
        return res, out[0]

    def test_N1_a_nested_unittest_planted_probe_is_judged_by_its_own_net_only(self):
        res, r = self._nested(_NESTED)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.latched(), [], "a retracted planted probe reached the parent")
        self.assertEqual((res.failures, res.errors), ([], []))

    def test_N1_a_nested_unittest_real_walk_is_judged_exactly_once_in_the_parent(self):
        res, r = self._nested(_NESTED + _NESTED_REAL)
        self.assertNotEqual(r.returncode, 0, "the nested run graded its own test")
        self.assertEqual(len(self.latched()), 1, "one line per walk, never two nets: %r" % self.latched())
        self.assertEqual(len(res.failures), 1, res.errors)


class ARowsReasonIsCheckedAgainstWhatItNames(_Base):
    """N2 (r2): a row names what makes its child unreachable: `builds-env:<module.func>` (code the test does not own
    builds the env: AST-checked to pass `env=` to a call or drop `PYTHONPATH`, and on the stack at the spawn), or
    `verbatim:<file>` (a file's command run as written, which sets `PYTHONPATH=` itself). R4: `count` bounds the distinct
    spawn points (a loop is one point; a second spawn statement is another)."""

    def test_N2_every_committed_row_names_a_checkable_cause_and_it_holds(self):
        tests = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(tests, "_child_census.tsv"), encoding="utf-8") as fh:
            lines = [l for l in fh.read().splitlines() if l.strip() and not l.startswith("#")]
        self.assertTrue(lines)
        for line in lines:
            cols = line.split("\t")
            with self.subTest(site=cols[0]):
                self.assertEqual(len(cols), 6, "site, kind, category, count, because, reason")
                self.assertRegex(cols[3], r"^[1-9]\d*$")
                self.assertRegex(cols[4], r"^(builds-env|verbatim):\S+$")
                self.assertEqual(_child_census.because_problem(cols[4]), None)

    def test_N2_a_builder_that_builds_no_env_is_refused(self):
        for false in ("builds-env:mokata.project_env.describe",     # builds nothing
                      "builds-env:mokata.project_env.activated",    # drops PYTHONHOME only: the r1 false reason
                      "builds-env:mokata.ide.handoff._spawn",       # passes no env=: the other r1 false reason
                      "builds-env:mokata.no_such_module.f", "builds-env:mokata.claims.no_such_function",
                      "verbatim:.github/workflows/no-such.yml", "verbatim:README.md", "because:anything"):
            with self.subTest(false):
                self.assertIsNotNone(_child_census.because_problem(false))
        for true in ("builds-env:mokata.claims.drive_cli", "builds-env:bench.ab.harness.score_workdir",
                     "builds-env:bench.g2.agent.ClaudeCodeAgent.run", "verbatim:.github/workflows/release.yml"):
            with self.subTest(true):
                self.assertIsNone(_child_census.because_problem(true))

    def _row(self, because, count=1):
        return mock.patch.object(_child_census, "rows", return_value={
            (self.site(), "explicit-env"): _child_census.Row("snippet", count, because, "planted: the subject")})

    def test_N2_a_builder_that_is_not_on_the_stack_at_the_spawn_is_refused(self):
        with self._row("builds-env:mokata.claims.drive_cli"), \
                self.assertRaisesRegex(_child_census.UnreachedChild, "not on the stack"):
            subprocess.run([sys.executable, "-c", "pass"], env={})

    def test_R4_a_second_spawn_point_beyond_the_rows_count_is_red_and_a_loop_is_one_point(self):
        with self._row("verbatim:.github/workflows/release.yml", count=1):
            for _ in range(3):
                self.assertEqual(subprocess.run([sys.executable, "-c", "pass"], env={}).returncode, 0)
            with self.assertRaisesRegex(_child_census.UnreachedChild, "declares 1 spawn point"):
                subprocess.run([sys.executable, "-c", "pass"], env={})

    def test_R3_no_t1_module_defines_a_top_level_name_twice(self):
        """A second definition shadows the first: a mutant that hits the dead copy is a no-op read as SURVIVED."""
        import ast
        tests = os.path.dirname(os.path.abspath(__file__))
        for rel in ("_child_census.py", os.path.join("_child_site", "sitecustomize.py"), "_proof_tracer.py"):
            with open(os.path.join(tests, rel), encoding="utf-8") as fh:
                names = [d.name for d in ast.parse(fh.read()).body
                         if isinstance(d, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
            with self.subTest(rel):
                self.assertEqual(sorted(n for n in set(names) if names.count(n) > 1), [])


if __name__ == "__main__":
    unittest.main()
