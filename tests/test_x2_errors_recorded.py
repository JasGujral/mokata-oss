"""0.0.31 X2a — every swallowed error records itself (J16, D26, D30, D33; SX-8).

Business rules — what must be true for the user and the maintainer:
  * Every broad `except` in `src/` (both packages) either re-raises on every path, or records itself
    through ONE quiet door (`mokata.swallow.swallowed()`; in `mokata_emit` its pinned copy) as its
    first statement. The rule, its census and the edit tool are one module, `tests/_x2a_codemod.py`.
  * A per-file ledger (`tests/_swallow_ledger.tsv`) of door calls moves only by a visible row edit:
    a rise reds until the row is raised in a reviewed commit, a fall reds until the row is lowered.
  * The door records the exception's TYPE and CODE LOCATION only — never the message — prints
    nothing, never raises, writes nothing on the success path, writes one new private file per
    flush outside the repo, and costs a hook nothing it did not already pay.
  * `KeyboardInterrupt`/`SystemExit` are never swallowed where they were not: in `src/mokata` a
    bare/`BaseException` handler must re-raise on every path, and the door does not make it legal
    (D5's guarantee, now checked on the code — cell E2c).

HOW THE TREE IS GRADED BEFORE AND AFTER THE MECHANICAL EDIT (D30). The edit tool runs last, on the
merged wave-2 tree. Until then the handlers it will convert are PENDING, and the ledger's `pending`
line records how many there are — exactly, and never more than `PENDING_AT_X2A`, the census on X2a's
base. Each file's row already counts the door calls the file will carry once converted (door calls
+ pending), so the rows do not move at the edit; only `pending` falls to 0. A new swallow added
before the edit must carry the door from its first commit (pending may not rise), and its row bump
is the visible review. The test cannot pass on an empty or partial corpus: the ledger must agree
row by row with a census whose corpus is checked complete against the tracked tree.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import unittest

import _support

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _x2a_codemod as X  # noqa: E402

from mokata.quiet_spawn import hidden  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
LEDGER = os.path.join(ROOT, "tests", "_swallow_ledger.tsv")
#: PENDING handlers allowed: 0 since the mechanical edit (D30; it was 542, the census on X2a's base
#: `f6f6c8a`). From here a new broad handler carries the door from its first commit.
PENDING_AT_X2A = 0


def _live_files():
    """(rel, text) for every `.py` that ships under `src/` — through the corpus door."""
    out = []
    for rel, ab in _support.iter_files(SRC, _support.SHIPS):
        if rel.endswith(".py"):
            with open(ab, "rb") as fh:
                out.append(("src/" + rel, fh.read().decode("utf-8")))
    return sorted(out)


def _live_exempt():
    """The paths the live ledger's exemption rows name (D34)."""
    with open(LEDGER, encoding="utf-8") as fh:
        return X.parse_exempt(fh.read())


def _fx(src: str) -> str:
    return textwrap.dedent(src).lstrip("\n")


def _rep(src: str, rel: str = "src/mokata/fx.py"):
    return X.analyze(rel, _fx(src))


def _status(src: str, rel: str = "src/mokata/fx.py"):
    return [h.status for h in _rep(src, rel).handlers]


# ================================================================================ E1 · the rule

class E1_TheRuleOnTheTree(unittest.TestCase):
    """Every broad handler in src/ satisfies (R) or (D), or is one of the PENDING handlers the ledger
    records; prints the census (D5's audit report, carried)."""

    @classmethod
    def setUpClass(cls):
        cls.files = _live_files()
        cls.census = X.census_of(cls.files, _live_exempt())

    def test_the_corpus_is_complete_and_not_vacuous(self):
        shipped = {rel for rel, _t in self.files}
        # TRACKED: the question is the index itself — the census (SHIPS) must equal it
        tracked = {"src/" + rel for rel, _ab in _support.iter_files(SRC, _support.TRACKED)
                   if rel.endswith(".py")}
        self.assertEqual(shipped, tracked, "the census must read every tracked .py under src/")
        pk = {X.package_of(h.rel) for h in self.census.handlers()}
        self.assertEqual(pk, {"mokata", "mokata_emit"}, "both packages carry broad handlers")
        for canary in ("src/mokata/hook_cli.py", "src/mokata_emit/__init__.py", "src/mokata/swallow.py"):
            self.assertIn(canary, shipped)
        self.assertGreater(len(self.census.handlers()), 500)

    def test_every_broad_handler_obeys_the_rule(self):
        self.assertEqual(self.census.reds(), [])

    def test_the_census_report(self):
        print(self.census.render())
        self.assertGreater(self.census.total, 0)

    def test_planted_swallow_is_pending_not_legal(self):
        self.assertEqual(_status("""
            try:
                f()
            except Exception:
                pass
        """), ["PENDING"])

    def test_door_as_second_statement_is_not_legal(self):
        rep = _rep("""
            from .swallow import swallowed
            def g():
                try:
                    f()
                except Exception:
                    x = 1
                    swallowed()
        """)
        self.assertEqual([h.status for h in rep.handlers], ["PENDING"])
        self.assertTrue(any("not the first statement" in r for r in rep.reds), rep.reds)

    def test_a_boundary_functions_partial_try_gets_no_exemption(self):
        self.assertEqual(_status("""
            def tool_main(argv):
                a = parse(argv)
                try:
                    optional_step()
                except Exception:
                    pass
                return run(a)
        """), ["PENDING"])

    def test_the_door_first_is_legal(self):
        rep = _rep("""
            from .swallow import swallowed
            def g():
                try:
                    f()
                except Exception:
                    swallowed()
                    return None
        """)
        self.assertEqual(([h.status for h in rep.handlers], rep.reds), (["D"], []))

    def test_the_door_in_a_narrow_handler_is_red(self):
        rep = _rep("""
            from .swallow import swallowed
            try:
                f()
            except OSError:
                swallowed()
        """)
        self.assertTrue(any("not the first statement of a broad" in r for r in rep.reds), rep.reds)

    def test_the_door_name_bound_otherwise_is_red(self):
        for extra in ("swallowed = print", "def swallowed():\n    pass", "import swallowed",
                      "from x import *", "from .other import swallowed"):
            rep = _rep("from .swallow import swallowed\n" + extra + "\n"
                       "try:\n    f()\nexcept Exception:\n    swallowed()\n")
            self.assertTrue(any("bound exactly once" in r for r in rep.reds), (extra, rep.reds))

    def test_the_door_import_must_resolve_to_mokata_swallow(self):
        rep = X.analyze("src/mokata/engine/fx.py",
                        "from .swallow import swallowed\ntry:\n    f()\nexcept Exception:\n    swallowed()\n")
        self.assertTrue(any("bound exactly once" in r for r in rep.reds), rep.reds)
        ok = X.analyze("src/mokata/engine/fx.py",
                       "from ..swallow import swallowed\ntry:\n    f()\nexcept Exception:\n    swallowed()\n")
        self.assertEqual(ok.reds, [])
        ok = X.analyze("src/mokata/engine/fx.py",
                       "from mokata.swallow import swallowed\ntry:\n    f()\nexcept Exception:\n    swallowed()\n")
        self.assertEqual(ok.reds, [])

    def test_the_door_import_inside_a_function_is_red(self):
        rep = _rep("""
            def g():
                from .swallow import swallowed
                try:
                    f()
                except Exception:
                    swallowed()
        """)
        self.assertTrue(any("bound exactly once" in r for r in rep.reds), rep.reds)

    def test_swallows_with_no_except_are_red(self):
        for src in ("import contextlib\nwith contextlib.suppress(Exception):\n    f()\n",
                    "from contextlib import suppress\nwith suppress(OSError, BaseException):\n    f()\n",
                    "def g():\n    try:\n        f()\n    finally:\n        return 1\n"):
            self.assertTrue(X.analyze("src/mokata/fx.py", src).reds, src)
        self.assertEqual(X.analyze("src/mokata/fx.py",
                                   "import contextlib\nwith contextlib.suppress(OSError):\n    f()\n").reds, [])

    def test_a_file_that_does_not_parse_is_red(self):
        self.assertTrue(X.analyze("src/mokata/fx.py", "def (:\n").reds)


# ================================================================================ E2 · the matcher

class E2_TheMatcherSeesEveryForm(unittest.TestCase):

    def test_every_form_is_broad(self):
        forms = {
            "tuple member": "except (OSError, Exception):",
            "attribute": "except builtins.Exception:",
            "BaseException in a tuple": "except (ValueError, BaseException):",
            "nested tuple": "except (OSError, (ValueError, Exception)):",
            "a call": "except errors():",
            "a conditional": "except (A if c else B):",
            "a starred member": "except (OSError, *ERRS):",
        }
        for label, header in forms.items():
            self.assertEqual(_status(f"try:\n    f()\n{header}\n    pass\n"), ["PENDING"], label)

    def test_module_aliases_are_followed(self):
        for prelude in ("E = Exception", "E: type = Exception", "F = Exception\nE = (OSError, F)",
                        "from builtins import Exception as E", "E = (OSError,) + (Exception,)",
                        "try:\n    E = Exception\nexcept ImportError:\n    pass"):
            st = _status(prelude + "\ntry:\n    f()\nexcept E:\n    pass\n")
            self.assertIn("PENDING", st, prelude)

    def test_narrow_handlers_are_not_counted(self):
        self.assertEqual(_status("try:\n    f()\nexcept (OSError, ValueError):\n    pass\n"
                                 "try:\n    f()\nexcept json.JSONDecodeError:\n    pass\n"), [])


class E2b_BareIsRedEvenWithTheDoor(unittest.TestCase):

    def test_bare_with_the_door_is_red(self):
        rep = _rep("from .swallow import swallowed\ntry:\n    f()\nexcept:\n    swallowed()\n")
        self.assertTrue(any("bare" in r for r in rep.reds), rep.reds)

    def test_bare_that_re_raises_is_still_red(self):
        rep = _rep("try:\n    f()\nexcept:\n    cleanup()\n    raise\n")
        self.assertTrue(any("bare" in r for r in rep.reds), rep.reds)


class E2c_InterruptsAreNeverSwallowedInMokata(unittest.TestCase):
    """D5's guarantee, carried: in src/mokata a bare/BaseException handler is cleanup-then-raise."""

    def test_door_does_not_legalise_base_exception(self):
        rep = _rep("""
            from .swallow import swallowed
            def g():
                try:
                    f()
                except BaseException:
                    swallowed()
                    return None
        """)
        self.assertTrue(any("BaseException" in r for r in rep.reds), rep.reds)

    def test_cleanup_then_raise_is_green(self):
        rep = _rep("try:\n    f()\nexcept BaseException:\n    cleanup()\n    raise\n")
        self.assertEqual(([h.status for h in rep.handlers], rep.reds), (["R"], []))

    def test_mokata_emit_floors_take_the_door(self):
        rep = X.analyze("src/mokata_emit/__init__.py",
                        "def _swallowed():\n    pass\ntry:\n    f()\nexcept BaseException:\n"
                        "    _swallowed()\n    pass\n")
        self.assertEqual(rep.reds, [])

    def test_the_live_tree_holds_it(self):
        for rel, text in _live_files():
            if X.package_of(rel) != "mokata":
                continue
            for h in X.analyze(rel, text).handlers:
                if h.names & {"BaseException", X.BARE}:
                    self.assertEqual(h.status, "R", h.site)


# ================================================================================ E3 · every path

class E3_TheEveryPathDefinition(unittest.TestCase):

    def _r(self, body):
        return _status("def g():\n    try:\n        f()\n    except Exception:\n"
                       + textwrap.indent(_fx(body), "        "))

    def test_paths_that_can_swallow_are_not_R(self):
        cases = {
            "if without else": "if bad:\n    raise\n",
            "return before raise": "if a:\n    return 1\nraise\n",
            "continue in the handler": "for x in y:\n    pass\nif a:\n    raise\n",
            "try raise / except pass": "try:\n    raise\nexcept ValueError:\n    pass\n",
            "a suppressing with": "with contextlib.suppress(RuntimeError):\n    raise\n",
            "a loop": "while True:\n    raise\n",
            "sys.exit": "sys.exit(1)\n",
        }
        for label, body in cases.items():
            self.assertEqual(self._r(body), ["PENDING"], label)

    def test_continue_out_of_an_enclosing_loop_escapes(self):
        st = _status("for i in x:\n    try:\n        f()\n    except Exception:\n        if a:\n"
                     "            continue\n        raise\n")
        self.assertEqual(st, ["PENDING"])

    def test_paths_that_always_raise_are_R(self):
        cases = {
            "if/else both raise": "if a:\n    raise X\nelse:\n    raise\n",
            "cleanup then raise": "cleanup()\nraise\n",
            "try/finally raise": "try:\n    x()\nfinally:\n    raise\n",
            "loop with its own break then raise": "for i in y:\n    break\nraise\n",
        }
        for label, body in cases.items():
            self.assertEqual(self._r(body), ["R"], label)


# ================================================================================ E4 · the ledger

class E4_TheLedger(unittest.TestCase):

    TREE = {
        "src/mokata/a.py": "from .swallow import swallowed\ntry:\n    f()\nexcept Exception:\n    swallowed()\n",
        "src/mokata/b.py": "try:\n    f()\nexcept Exception:\n    pass\n",
        "src/mokata/c.py": "try:\n    f()\nexcept OSError:\n    pass\n",
        "src/mokata/d.py": "try:\n    f()\nexcept Exception:\n    raise\n",
    }

    def _census(self, tree):
        return X.census_of(sorted(tree.items()))

    def _ledger(self, tree):
        return X.render_ledger(self._census(tree))

    def test_a_ledger_that_matches_is_green(self):
        led = self._ledger(self.TREE)
        self.assertEqual(led, "total\t2\npending\t1\nreraise\t1\nsrc/mokata/a.py\t1\nsrc/mokata/b.py\t1\n")
        self.assertEqual(X.grade_ledger(self._census(self.TREE), led, 1), [])

    def test_a_new_door_call_without_a_bump_is_red(self):
        led = self._ledger(self.TREE)
        tree = dict(self.TREE)
        tree["src/mokata/a.py"] += "try:\n    g()\nexcept Exception:\n    swallowed()\n"
        p = X.grade_ledger(self._census(tree), led, 1)
        self.assertTrue(any("src/mokata/a.py: 2 swallowing handlers, ledger says 1" in m for m in p), p)

    def test_a_removed_door_call_without_lowering_is_red(self):
        led = self._ledger(self.TREE)
        tree = dict(self.TREE)
        tree["src/mokata/a.py"] = "x = 1\n"
        p = X.grade_ledger(self._census(tree), led, 1)
        self.assertTrue(any("lower the row" in m for m in p), p)

    def test_a_row_for_a_clean_file_is_red(self):
        led = self._ledger(self.TREE) + "src/mokata/c.py\t0\n"
        p = X.grade_ledger(self._census(self.TREE), led, 1)
        self.assertTrue(any("a ledger row of 0" in m for m in p), p)
        led = self._ledger(self.TREE).replace("total\t2", "total\t3") + "src/mokata/c.py\t1\n"
        p = X.grade_ledger(self._census(self.TREE), led, 1)
        self.assertTrue(any("src/mokata/c.py: 0 swallowing handlers, ledger says 1" in m for m in p), p)

    def test_rows_must_sum_to_total(self):
        led = self._ledger(self.TREE).replace("total\t2", "total\t5")
        p = X.grade_ledger(self._census(self.TREE), led, 1)
        self.assertTrue(any("sum to 2" in m for m in p), p)

    def test_pending_may_not_rise_past_the_base(self):
        tree = dict(self.TREE)
        tree["src/mokata/e.py"] = "try:\n    f()\nexcept Exception:\n    pass\n"
        led = self._ledger(tree)
        p = X.grade_ledger(self._census(tree), led, 1)
        self.assertTrue(any("may never exceed 1" in m for m in p), p)

    def test_reraise_count_is_recorded(self):
        tree = dict(self.TREE)
        tree["src/mokata/d.py"] += "try:\n    f()\nexcept Exception:\n    raise\n"
        p = X.grade_ledger(self._census(tree), self._ledger(self.TREE), 1)
        self.assertTrue(any("`reraise` is 1" in m for m in p), p)

    def test_an_empty_ledger_and_an_empty_census_are_red(self):
        empty = X.census_of([])
        self.assertTrue(X.grade_ledger(empty, X.render_ledger(empty), 0))
        p = X.grade_ledger(self._census({}), self._ledger(self.TREE), 1)
        self.assertTrue(p)

    def test_the_live_ledger_agrees_with_the_tree(self):
        with open(LEDGER, encoding="utf-8") as fh:
            text = fh.read()
        census = X.census_of(_live_files(), X.parse_exempt(text))
        problems = X.grade_ledger(census, text, PENDING_AT_X2A)
        self.assertEqual(problems, [], "\n".join(problems))
        head, rows, _p = X.parse_ledger(text)
        self.assertGreater(len(rows), 100)
        self.assertEqual(list(rows), sorted(rows), "rows are sorted")


class E4x_TheExemption(unittest.TestCase):
    """D34: `src/mokata/_updater.py` is run by path or copied out of the package and imports nothing
    from mokata, so a door import would raise inside the handler it guards. It carries an exemption
    row (`exempt<TAB>path<TAB>handlers<TAB>reason`) instead of the door. The row holds only while the
    reason does: the ledger test reds the moment the file imports anything from mokata."""

    UPD = "src/mokata/_updater.py"
    TREE = {
        "src/mokata/a.py": "from .swallow import swallowed\ntry:\n    f()\nexcept Exception:\n    swallowed()\n",
        "src/mokata/u.py": "import os\ntry:\n    f()\nexcept Exception:\n    pass\n"
                           "if __name__ == '__main__':\n    pass\n",
    }
    REASON = {"src/mokata/u.py": "run by path; imports nothing from mokata"}

    def _grade(self, tree, ledger, exempt=None):
        ex = self.REASON if exempt is None else exempt
        return X.grade_ledger(X.census_of(sorted(tree.items()), ex), ledger, 0)

    def test_an_exempt_file_is_not_pending_and_its_row_is_its_own(self):
        census = X.census_of(sorted(self.TREE.items()), self.REASON)
        led = X.render_ledger(census, self.REASON)
        self.assertEqual(led, "total\t1\npending\t0\nreraise\t0\n"
                              "exempt\tsrc/mokata/u.py\t1\trun by path; imports nothing from mokata\n"
                              "src/mokata/a.py\t1\n")
        self.assertEqual(X.grade_ledger(census, led, 0), [])
        self.assertEqual(X.parse_exempt(led), self.REASON)

    def test_an_exempt_file_that_imports_mokata_is_red(self):
        census = X.census_of(sorted(self.TREE.items()), self.REASON)
        led = X.render_ledger(census, self.REASON)
        for imp in ("from . import x\n", "from mokata import x\n", "import mokata.paths\n"):
            tree = dict(self.TREE)
            tree["src/mokata/u.py"] = imp + tree["src/mokata/u.py"]
            p = self._grade(tree, led)
            self.assertTrue(any("src/mokata/u.py" in m and "exemption no longer holds" in m for m in p),
                            (imp, p))

    def test_the_exempt_row_is_graded_both_ways_and_needs_a_reason(self):
        census = X.census_of(sorted(self.TREE.items()), self.REASON)
        led = X.render_ledger(census, self.REASON)
        tree = dict(self.TREE)
        tree["src/mokata/u.py"] += "try:\n    g()\nexcept Exception:\n    pass\n"
        p = self._grade(tree, led)
        self.assertTrue(any("src/mokata/u.py: 2 exempt swallowing handlers, ledger says 1" in m for m in p), p)
        p = self._grade(self.TREE, led.replace("u.py\t1\t", "u.py\t2\t"))
        self.assertTrue(any("src/mokata/u.py: 1 exempt swallowing handlers, ledger says 2" in m
                            and "lower the row" in m for m in p), p)
        tree["src/mokata/u.py"] = "import os\n"
        p = self._grade(tree, led)
        self.assertTrue(any("src/mokata/u.py" in m and "delete the exemption" in m for m in p), p)
        blank = led.replace("\trun by path; imports nothing from mokata", "\t ")
        p = self._grade(self.TREE, blank, {"src/mokata/u.py": " "})
        self.assertTrue(any("names no reason" in m for m in p), p)

    def test_an_exemption_outside_the_corpus_or_unlisted_is_red(self):
        led = X.render_ledger(X.census_of(sorted(self.TREE.items()), self.REASON), self.REASON)
        p = self._grade({"src/mokata/a.py": self.TREE["src/mokata/a.py"]}, led)
        self.assertTrue(any("not in the corpus" in m for m in p), p)
        plain = X.render_ledger(X.census_of(sorted(self.TREE.items())))
        p = self._grade(self.TREE, plain)
        self.assertTrue(any("exempt in the census but has no exemption row" in m for m in p), p)

    def test_the_live_exemption_is_the_updater_alone_and_its_reason_holds(self):
        with open(LEDGER, encoding="utf-8") as fh:
            text = fh.read()
        ex = X.parse_exempt(text)
        self.assertEqual(sorted(ex), [self.UPD], "D34 exempts the updater and nothing else")
        self.assertIn("imports nothing from mokata", ex[self.UPD])

    def test_the_updater_importing_mokata_reds_the_live_ledger(self):
        with open(LEDGER, encoding="utf-8") as fh:
            text = fh.read()
        files = dict(_live_files())
        src = files[self.UPD]
        anchor = "from __future__ import annotations\n"
        self.assertIn(anchor, src)
        for imp in ("from mokata.paths import user_cache_base\n", "from .paths import user_cache_base\n"):
            planted = dict(files)
            planted[self.UPD] = src.replace(anchor, anchor + imp, 1)
            p = X.grade_ledger(X.census_of(sorted(planted.items()), X.parse_exempt(text)), text,
                               PENDING_AT_X2A)
            self.assertTrue(any(self.UPD in m and "exemption no longer holds" in m for m in p), (imp, p))


# ================================================================================ the door, live

def _env(cache):
    env = {k: v for k, v in os.environ.items()
           if k not in ("XDG_CACHE_HOME", "HOME", "USERPROFILE", "PYTHONSTARTUP")}
    env.update(PYTHONPATH=SRC, XDG_CACHE_HOME=cache, PYTHONDONTWRITEBYTECODE="1")
    return env


def _py(code, env, **kw):
    return subprocess.run([sys.executable, "-c", code], env=_support.child_env(env), capture_output=True,
                          stdin=subprocess.DEVNULL, timeout=600, **hidden(), **kw)


def _logs(cache):
    d = os.path.join(cache, "mokata", "swallowed")
    if not os.path.isdir(d):
        return {}
    out = {}
    for n in sorted(os.listdir(d)):
        with open(os.path.join(d, n), "rb") as fh:
            out[n] = fh.read()
    return out


class _Cache(unittest.TestCase):
    def setUp(self):
        self.cache = tempfile.mkdtemp(prefix="x2a-cache-")
        self.addCleanup(shutil.rmtree, self.cache, True)


class E5_ARecordHoldsTypeAndLocationOnly(_Cache):

    def test_no_message_prompt_or_home_path_reaches_the_file(self):
        home = tempfile.mkdtemp(prefix="x2a-home-")
        self.addCleanup(shutil.rmtree, home, True)
        site = os.path.join(home, "proj", "leak_site.py")
        os.makedirs(os.path.dirname(site))
        key = "AKIA" + "QX7Z" * 4
        with open(site, "w", encoding="utf-8") as fh:
            fh.write("from mokata.swallow import swallowed\n"
                     "def run(secret, prompt, where):\n"
                     "    try:\n"
                     "        raise ValueError(secret + ' ' + prompt + ' ' + where)\n"
                     "    except Exception:\n"
                     "        swallowed()\n")
        code = (f"import runpy; ns = runpy.run_path({site!r}); "
                f"ns['run']({key!r}, 'please refactor my private prompt', {home!r})")
        r = _py(code, _env(self.cache))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
        logs = _logs(self.cache)
        self.assertEqual(len(logs), 1)
        body = b"".join(logs.values()).decode("utf-8")
        for leak in (key, "private prompt", home, os.path.basename(home)):
            self.assertNotIn(leak, body)
        self.assertEqual(body, "<run_path>\t6\trun\tValueError\t1\n")

    def test_a_site_is_named_by_its_module_never_its_path(self):
        r = _py("from mokata.swallow import swallowed\n"
                "import mokata.swallow as s\n"
                "def f():\n"
                "    try:\n        raise KeyError('x')\n    except Exception:\n        swallowed()\n"
                "f()\n", _env(self.cache))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(b"".join(_logs(self.cache).values()).decode(), "__main__\t7\tf\tKeyError\t1\n")


class E6_TheDoorIsSilent(_Cache):

    def test_nothing_on_stdout_or_stderr_ever(self):
        env = _env(self.cache)
        env.update(MOKATA_DEBUG="1", PYTHONWARNINGS="always")
        for setup in ("", "import os; os.makedirs(os.path.join(os.environ['XDG_CACHE_HOME'], 'mokata'));"
                          "open(os.path.join(os.environ['XDG_CACHE_HOME'], 'mokata', 'swallowed'), 'w', encoding='utf-8').close();"):
            r = _py(setup + "\nfrom mokata.swallow import swallowed, _flush\n"
                    "for i in range(3):\n"
                    "    try:\n        raise OSError('secret words')\n    except Exception:\n        swallowed()\n"
                    "_flush()\n"
                    "try:\n    raise ValueError('more')\nexcept Exception:\n    swallowed()\n", env)
            shutil.rmtree(os.path.join(self.cache, "mokata"), True)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""), setup)


class E7_TheDoorNeverRaisesAndStaysBounded(_Cache):

    def test_outside_a_handler_records_nonetype(self):
        r = _py("from mokata.swallow import swallowed\nswallowed()\n", _env(self.cache))
        self.assertEqual((r.returncode, r.stderr), (0, b""))
        self.assertEqual(b"".join(_logs(self.cache).values()).decode(), "__main__\t2\t<module>\tNoneType\t1\n")

    def test_no_cache_base_writes_nothing(self):
        env = _env(self.cache)
        env.pop("XDG_CACHE_HOME")
        r = _py("from mokata.swallow import swallowed\ntry:\n    1/0\nexcept Exception:\n    swallowed()\n"
                "import mokata.swallow as s; print(s._base(__import__('os')))", env)
        self.assertEqual((r.returncode, r.stdout.strip(), r.stderr), (0, b"None", b""))

    def test_base_is_pycache_user_cache_base(self):
        from mokata import pycache, swallow
        cases = [{}, {"XDG_CACHE_HOME": "/x/c"}, {"XDG_CACHE_HOME": "rel", "HOME": "/h"},
                 {"HOME": "rel"}, {"HOME": "/h", "USERPROFILE": "C:\\u"},
                 {"XDG_CACHE_HOME": "C:\\c", "USERPROFILE": "\\\\srv\\share\\u"},
                 {"USERPROFILE": "\\\\srv"}, {"USERPROFILE": "\\rooted"}]
        import unittest.mock as um
        for env in cases:
            with um.patch.dict(os.environ, env, clear=True):
                self.assertEqual(swallow._base(os), pycache.user_cache_base(), env)

    def test_an_unwritable_directory_is_silent(self):
        os.makedirs(os.path.join(self.cache, "mokata"))
        open(os.path.join(self.cache, "mokata", "swallowed"), "w", encoding="utf-8").close()
        r = _py("from mokata.swallow import swallowed\ntry:\n    1/0\nexcept Exception:\n    swallowed()\n",
                _env(self.cache))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))

    def test_ten_thousand_distinct_sites_stay_bounded(self):
        code = ("import mokata.swallow as s\nfrom mokata.swallow import swallowed\n"
                "src = ''.join('try:\\n    raise KeyError\\nexcept Exception:\\n    swallowed()\\n"
                "    assert len(s._TABLE[0]) <= 257, len(s._TABLE[0])\\n' for i in range(10000))\n"
                "exec(compile(src, 'many.py', 'exec'), {'swallowed': swallowed, 's': s})\n")
        r = _py(code, _env(self.cache))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
        logs = _logs(self.cache)
        self.assertTrue(1 <= len(logs) <= 64, len(logs))
        for name, body in logs.items():
            lines = body.decode().splitlines()
            self.assertLessEqual(len(lines), 257, name)
            self.assertLessEqual(len(body), 65536, name)
        self.assertTrue(any(b"(overflow)" in b for b in logs.values()))

    def test_eight_threads(self):
        from mokata import swallow
        errors = []

        def work(n):
            try:
                for i in range(2000):
                    try:
                        raise ValueError(i)
                    except Exception:
                        swallow.swallowed()
            except BaseException as exc:      # noqa: BLE001 — the cell records any escape
                errors.append(exc)
                raise
        saved_table, saved_state = swallow._TABLE[0], list(swallow._STATE)
        swallow._TABLE[0], swallow._STATE[:] = {}, [True, float("inf"), 0]
        try:
            ts = [threading.Thread(target=work, args=(n,)) for n in range(8)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            self.assertEqual(errors, [])
            counts = list(swallow._TABLE[0].values())
            self.assertEqual(len(counts), 1)
            self.assertTrue(0 < counts[0] <= 16000)
        finally:
            swallow._TABLE[0], swallow._STATE[:] = saved_table, saved_state


def _plant(tree_src, rel, func):
    """Make `func` in `tree_src/rel` raise a planted RuntimeError as its first statement."""
    path = os.path.join(tree_src, *rel.split("/"))
    with open(path, "rb") as fh:
        text = fh.read().decode("utf-8")
    tree = ast.parse(text)
    node = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == func]
    assert len(node) == 1, (rel, func)
    b0 = node[0].body[0]
    if isinstance(b0, ast.Expr) and isinstance(b0.value, ast.Constant) and len(node[0].body) > 1:
        b0 = node[0].body[1]
    lines = X.split_lines(text)
    first = X._first_line(b0)
    indent = lines[first - 1][:b0.col_offset]
    lines.insert(first - 1, f"{indent}raise RuntimeError('planted AKIA{'Z' * 16}')\n")
    with open(path, "wb") as fh:
        fh.write("".join(lines).encode("utf-8"))


#: hook → (file, function made to raise, stdin payload). Each plant sits under a broad handler on
#: that hook's path; the cell proves it did by the door's file.
HOOK_PLANTS = {
    "secret-guard": ("mokata/hook_secret.py", "_secret_verdict",
                     '{"tool_name":"Write","tool_input":{"file_path":"a.txt","content":"x"},'
                     '"permission_mode":"default"}'),
    "gate-guard": ("mokata/selfprotect.py", "check_target",
                   '{"tool_name":"Write","tool_input":{"file_path":"a.txt","content":"x"}}'),
    "session-start": ("mokata/hook_io.py", "_payload_from_stdin", '{"source":"startup"}'),
    "user-prompt-submit": ("mokata/hook_prompt.py", "_prompt_envelope", '{"prompt":"hello"}'),
    "dirty-track": ("mokata_emit/__init__.py", "emit",
                    '{"tool_name":"Write","tool_input":{"file_path":"a.txt"}}'),
}


_DOOR_STMT = re.compile(r"^[ \t]*_?swallowed\(\)(\r\n|\r|\n)$")
_DOOR_IMPORT = re.compile(r"^from (\.+|mokata\.)swallow import swallowed(\r\n|\r|\n)$")


def _unconverted(text: str) -> str:
    """The module as it was before the mechanical edit: every door call and door import line
    removed (the edit inserted exactly those lines and nothing else — E13's purity proof)."""
    return "".join(l for l in X.split_lines(text) if not (_DOOR_STMT.match(l) or _DOOR_IMPORT.match(l)))


class E8_HooksAreUnchangedByTheDoor(unittest.TestCase):
    """The door changes no hook's answer: with a planted raise under a broad handler on each hook's
    path, the CONVERTED tree (`src/` run through the edit tool — after the mechanical commit, the live
    tree itself) and the UNCONVERTED tree (every door line removed) give the same exit code, stdout
    and stderr through the real front door; the converted run leaves exactly one record file, the
    unconverted none. The unconverted tree is proven to be the converted one's exact preimage."""

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="x2a-e8-")
        cls.trees = {}
        exempt = _live_exempt()
        cls.preimage_misses = []
        for kind in ("orig", "conv"):
            base = os.path.join(cls.work, kind, "src")
            for rel, text in _live_files():
                if rel not in exempt:
                    text, _ins = X.convert(rel, text)
                if kind == "orig":
                    conv = text
                    text = _unconverted(conv)
                    if rel not in exempt and X.convert(rel, text)[0] != conv:
                        cls.preimage_misses.append(rel)
                dest = os.path.join(cls.work, kind, *rel.split("/"))
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "wb") as fh:
                    fh.write(text.encode("utf-8"))
            for rel, func, _p in HOOK_PLANTS.values():
                _plant(base, rel, func)
            cls.trees[kind] = base

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, True)

    def _run(self, kind, sub, payload):
        run = os.path.join(self.work, "run")          # the SAME paths for both trees
        shutil.rmtree(run, True)
        home, cache, cwd = (os.path.join(run, d) for d in ("home", "cache", "cwd"))
        for d in (home, cache, cwd):
            os.makedirs(d)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("MOKATA_", "CLAUDE_")) and k not in ("HOME", "USERPROFILE", "XDG_CACHE_HOME")}
        env.update(PYTHONPATH=self.trees[kind], HOME=home, USERPROFILE=home, XDG_CACHE_HOME=cache,
                   PYTHONDONTWRITEBYTECODE="1")
        r = subprocess.run([sys.executable, "-m", "mokata_emit", sub], input=payload.encode(),
                           cwd=cwd, env=_support.child_env(env), capture_output=True, timeout=600, **hidden())
        # session-start's down line names the minute it is said in; two runs may straddle one
        stamp = lambda b: re.sub(rb"\d{4}-\d\d-\d\d \d\d:\d\d", b"<when>", b)  # noqa: E731
        return (r.returncode, stamp(r.stdout), stamp(r.stderr)), _logs(cache)

    def test_the_unconverted_tree_is_the_exact_preimage(self):
        self.assertEqual(self.preimage_misses, [])

    def test_each_hook_answers_the_same(self):
        for sub, (_rel, _func, payload) in HOOK_PLANTS.items():
            with self.subTest(sub):
                orig, orig_logs = self._run("orig", sub, payload)
                conv, conv_logs = self._run("conv", sub, payload)
                self.assertEqual(conv, orig)
                self.assertEqual(orig_logs, {})
                self.assertEqual(len(conv_logs), 1, conv_logs)
                body = b"".join(conv_logs.values())
                self.assertIn(b"\tRuntimeError\t", body)
                self.assertNotIn(b"AKIA", body)
                if sub == "secret-guard":      # it could not scan: it never allows
                    self.assertTrue(conv[0] == 2 or b'"ask"' in conv[1], conv)


class E8k_AKilledHookLeavesNoPartialFile(_Cache):

    def test_sigkill_leaves_nothing(self):
        p = subprocess.Popen(
            [sys.executable, "-c",
             "import sys\nfrom mokata.swallow import swallowed\n"
             "try:\n    raise ValueError('x')\nexcept Exception:\n    swallowed()\n"
             "print('ready', flush=True)\nsys.stdin.read()\n"],
            env=_support.child_env(_env(self.cache)), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, **hidden())
        try:
            self.assertEqual(p.stdout.readline().strip(), b"ready")
            p.kill()
            p.wait(timeout=600)
        finally:
            for f in (p.stdin, p.stdout, p.stderr):
                f.close()
        self.assertEqual(_logs(self.cache), {})


class E9_TheSuccessPathWritesNothing(_Cache):

    def test_no_swallow_no_file(self):
        r = _py("import mokata.swallow\ntry:\n    1/0\nexcept ZeroDivisionError:\n    pass\n",
                _env(self.cache))
        self.assertEqual((r.returncode, r.stderr), (0, b""))
        self.assertFalse(os.path.exists(os.path.join(self.cache, "mokata")))

    def test_an_empty_table_writes_no_file(self):
        r = _py("from mokata.swallow import swallowed, _flush\n"
                "try:\n    1/0\nexcept Exception:\n    swallowed()\n_flush()\n_flush()\n",
                _env(self.cache))
        self.assertEqual((r.returncode, r.stderr), (0, b""))
        self.assertEqual(len(_logs(self.cache)), 1)


class E10_ConcurrencyAndBounds(_Cache):
    """8 processes record and exit together → 8 intact files; 70 old files → 64 (Windows cell)."""

    def test_eight_processes_eight_intact_files(self):
        gate = os.path.join(self.cache, "go")
        code = ("import os, sys, time\nfrom mokata.swallow import swallowed\n"
                "for i in range(50):\n"
                "    try:\n        raise LookupError(i)\n    except Exception:\n        swallowed()\n"
                "print('ready', flush=True)\nsys.stdin.read()\n")
        procs = [subprocess.Popen([sys.executable, "-c", code], env=_support.child_env(_env(self.cache)),
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, **hidden()) for _ in range(8)]
        try:
            for p in procs:
                self.assertEqual(p.stdout.readline().strip(), b"ready")
            for p in procs:
                p.stdin.close()          # every child exits now, together
            for p in procs:
                self.assertEqual(p.wait(timeout=600), 0)
                self.assertEqual(p.stderr.read(), b"")
        finally:
            for p in procs:
                for f in (p.stdin, p.stdout, p.stderr):
                    f.close()
        logs = _logs(self.cache)
        self.assertEqual(len(logs), 8, sorted(logs))
        for body in logs.values():
            self.assertEqual(body.decode(), "__main__\t7\t<module>\tLookupError\t50\n")
        del gate

    def test_a_frozen_clock_and_both_copies_in_one_process_still_write_every_batch(self):
        r = _py("import time\ntime.time_ns = lambda: 7\n"
                "from mokata.swallow import swallowed, _flush\n"
                "from mokata_emit import _swallowed, _swallow_flush\n"
                "for flush in (_flush, _swallow_flush, _flush, _swallow_flush):\n"
                "    try:\n        raise OSError\n    except Exception:\n        swallowed(); _swallowed()\n"
                "    flush()\n", _env(self.cache))
        self.assertEqual((r.returncode, r.stderr), (0, b""))
        # four explicit flushes, plus `mokata.swallow`'s atexit flush of the last loop's record
        # (`mokata_emit`'s copy flushed its own last): five batches, five names, all at the same "time"
        self.assertEqual(len(_logs(self.cache)), 5, sorted(_logs(self.cache)))

    def test_prune_keeps_the_newest_sixty_four(self):
        d = os.path.join(self.cache, "mokata", "swallowed")
        os.makedirs(d)
        for i in range(70):
            with open(os.path.join(d, "%020d-1-1.log" % (i + 1)), "w", encoding="utf-8") as fh:
                fh.write("old\n")
        r = _py("from mokata.swallow import swallowed\ntry:\n    1/0\nexcept Exception:\n    swallowed()\n",
                _env(self.cache))
        self.assertEqual((r.returncode, r.stderr), (0, b""))
        logs = _logs(self.cache)
        self.assertEqual(len(logs), 64)
        self.assertIn(b"ZeroDivisionError", logs[sorted(logs)[-1]])
        self.assertNotIn("%020d-1-1.log" % 7, logs)
        self.assertIn("%020d-1-1.log" % 8, logs)


class E11_TheDoorIsLight(unittest.TestCase):

    def test_import_adds_only_itself(self):
        # Loaded by path under its own name: `import mokata` itself now imports the door (its
        # package `__init__` swallows), so the package cannot be the baseline.
        door = os.path.join(SRC, "mokata", "swallow.py")
        r = _py("import sys, importlib.util\nbefore = set(sys.modules)\n"
                f"spec = importlib.util.spec_from_file_location('x2a_door', {door!r})\n"
                "m = importlib.util.module_from_spec(spec)\nsys.modules['x2a_door'] = m\n"
                "spec.loader.exec_module(m)\n"
                "print(sorted(set(sys.modules) - before))", _env(tempfile.gettempdir()))
        self.assertEqual((r.returncode, r.stdout.decode().strip()), (0, "['x2a_door']"), r.stderr)

    def test_module_level_imports_sys_only(self):
        with open(os.path.join(SRC, "mokata", "swallow.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        self.assertEqual([ast.dump(n) for n in top], [ast.dump(ast.parse("import sys").body[0])])
        self.assertEqual([n for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler)
                          and getattr(n.type, "id", "") not in ("OSError", "FileExistsError")], [])


# ================================================================================ E12 · the copy

RENAME = {"swallowed": "_swallowed", "_flush": "_swallow_flush", "_clean": "_swallow_clean",
          "_base": "_swallow_base", "_absolute": "_swallow_absolute", "_CAP": "_SWALLOW_CAP",
          "_KEEP": "_SWALLOW_KEEP", "_PERIOD_S": "_SWALLOW_PERIOD_S",
          "_MAX_BYTES": "_SWALLOW_MAX_BYTES", "_OVERFLOW": "_SWALLOW_OVERFLOW",
          "_TABLE": "_SWALLOW_TABLE", "_STATE": "_SWALLOW_STATE"}


def _door_nodes(path, names):
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    out = []
    for n in tree.body:
        name = (n.name if isinstance(n, ast.FunctionDef) else
                n.targets[0].id if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) else None)
        if name in names:
            out.append(n)
    return out


def _undoc(node):
    """The node without its docstring: the copy carries code only (the front door's line budget)."""
    if (isinstance(node, ast.FunctionDef) and node.body and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant) and isinstance(node.body[0].value.value, str)):
        node.body = node.body[1:]
    return node


class _Renamer(ast.NodeTransformer):
    def visit_Name(self, node):
        node.id = RENAME.get(node.id, node.id)
        return node

    def visit_FunctionDef(self, node):
        node.name = RENAME.get(node.name, node.name)
        self.generic_visit(node)
        return node


class E12_TheEmitCopyIsTheDoor(_Cache):

    def test_the_copy_is_ast_equal_modulo_names(self):
        door = _door_nodes(os.path.join(SRC, "mokata", "swallow.py"), set(RENAME))
        copy = _door_nodes(os.path.join(SRC, "mokata_emit", "__init__.py"), set(RENAME.values()))
        self.assertEqual(len(door), len(RENAME))
        renamed = [ast.dump(_Renamer().visit(_undoc(n))) for n in door]
        self.assertEqual(renamed, [ast.dump(_undoc(n)) for n in copy])

    def test_the_copy_writes_the_same_line(self):
        r = _py("from mokata.swallow import swallowed, _flush\n"
                "from mokata_emit import _swallowed, _swallow_flush\n"
                "def site():\n"
                "    try:\n        raise PermissionError('nope')\n"
                "    except Exception:\n        swallowed(); _swallowed()\n"
                "site()\n_flush()\n_swallow_flush()\n", _env(self.cache))
        self.assertEqual((r.returncode, r.stderr), (0, b""))
        bodies = list(_logs(self.cache).values())
        self.assertEqual(len(bodies), 2)
        self.assertEqual(bodies[0], bodies[1])
        self.assertEqual(bodies[0], b"__main__\t7\tsite\tPermissionError\t1\n")


# ================================================================================ E13/E14 · the edit tool

FIXTURE = (
    '"""Doc."""\n'
    "from __future__ import annotations\n"
    "\n"
    "from . import other\n"
    "\n"
    "\n"
    "def f():\n"
    "    try:\n"
    "        g()\n"
    "    except Exception:\n"
    "        # a comment stays where it is\n"
    "        try:\n"
    "            h()\n"
    "        except (OSError, Exception) as exc:\n"
    "            pass\n"
    "        return None\n"
    "\n"
    "\n"
    "class C:\n"
    "    def m(self):\n"
    "        try:\n"
    "            x()\n"
    "        except BaseException:\n"
    "            raise\n"
    "        try:\n"
    "            y()\n"
    "        except Exception:\n"
    "            @deco\n"
    "            def inner():\n"
    "                pass\n"
    "            return inner\n"
)

EXPECTED = (
    '"""Doc."""\n'
    "from __future__ import annotations\n"
    "from .swallow import swallowed\n"
    "\n"
    "from . import other\n"
    "\n"
    "\n"
    "def f():\n"
    "    try:\n"
    "        g()\n"
    "    except Exception:\n"
    "        # a comment stays where it is\n"
    "        swallowed()\n"
    "        try:\n"
    "            h()\n"
    "        except (OSError, Exception) as exc:\n"
    "            swallowed()\n"
    "            pass\n"
    "        return None\n"
    "\n"
    "\n"
    "class C:\n"
    "    def m(self):\n"
    "        try:\n"
    "            x()\n"
    "        except BaseException:\n"
    "            raise\n"
    "        try:\n"
    "            y()\n"
    "        except Exception:\n"
    "            swallowed()\n"
    "            @deco\n"
    "            def inner():\n"
    "                pass\n"
    "            return inner\n"
)


class E13_TheEditToolIsPure(unittest.TestCase):

    def test_the_fixture_converts_exactly(self):
        new, inserted = X.convert("src/mokata/fx.py", FIXTURE)
        self.assertEqual(new, EXPECTED)
        self.assertEqual(inserted, [3, 13, 17, 31])

    def test_crlf_and_no_docstring(self):
        src = "import os\r\nfrom .a import b\r\ntry:\r\n    f()\r\nexcept Exception:\r\n    pass\r\n"
        new, _ins = X.convert("src/mokata/sub/fx.py", src)
        self.assertEqual(new, "from ..swallow import swallowed\r\nimport os\r\nfrom .a import b\r\n"
                              "try:\r\n    f()\r\nexcept Exception:\r\n    swallowed()\r\n    pass\r\n")

    def test_absolute_style_modules_get_the_absolute_import(self):
        src = "import sys\nfrom mokata.hook_cli import main\ntry:\n    f()\nexcept Exception:\n    pass\n"
        new, _ins = X.convert("src/mokata/hooks/fx.py", src)
        self.assertTrue(new.startswith("from mokata.swallow import swallowed\n"), new)

    def test_mokata_emit_takes_its_copy_and_no_import(self):
        src = "def _swallowed():\n    pass\n\ntry:\n    f()\nexcept BaseException:\n    pass\n"
        new, _ins = X.convert("src/mokata_emit/__init__.py", src)
        self.assertEqual(new, src.replace("BaseException:\n    pass", "BaseException:\n    _swallowed()\n    pass"))
        with self.assertRaises(X.Refused):
            X.convert("src/mokata_emit/__init__.py", "try:\n    f()\nexcept Exception:\n    pass\n")

    def test_the_purity_proof_rejects_a_dropped_statement(self):
        new, inserted = X.convert("src/mokata/fx.py", FIXTURE)
        broken = new.replace("            swallowed()\n            pass\n", "            swallowed()\n", 1)
        with self.assertRaises(X.Refused):
            X.prove("src/mokata/fx.py", FIXTURE, broken, inserted)

    def test_the_ast_proof_alone_rejects_a_dropped_statement(self):
        new, _inserted = X.convert("src/mokata/fx.py", FIXTURE)
        broken = new.replace("            swallowed()\n            pass\n", "            swallowed()\n", 1)
        with self.assertRaises(X.Refused):
            X.prove_ast("src/mokata/fx.py", FIXTURE, broken, [3, 13, 17, 30])

    def test_the_line_proof_alone_rejects_a_rewritten_comment(self):
        new, inserted = X.convert("src/mokata/fx.py", FIXTURE)
        broken = new.replace("# a comment stays where it is", "# a comment was rewritten")
        X.prove_ast("src/mokata/fx.py", FIXTURE, broken, inserted)      # the AST cannot see it
        with self.assertRaises(X.Refused):
            X.prove_lines("src/mokata/fx.py", FIXTURE, broken, inserted)

    def test_the_purity_proof_rejects_a_misplaced_door(self):
        new, inserted = X.convert("src/mokata/fx.py", FIXTURE)
        lines = X.split_lines(new)
        moved = lines[:12] + [lines[13], lines[12]] + lines[14:]     # door after `try:`
        with self.assertRaises(X.Refused):
            X.prove("src/mokata/fx.py", FIXTURE, "".join(moved), inserted)

    def test_refusals(self):
        cases = {
            "one-line handler": "from .a import b\ntry:\n    f()\nexcept Exception: pass\n",
            "binds the name": "from .a import b\nswallowed = 1\ntry:\n    f()\nexcept Exception:\n    pass\n",
            "backslash header": "from .a import b\ntry:\n    f()\nexcept Exception: \\\n\n    pass\n",
            "a by-path script": "import os\ntry:\n    f()\nexcept Exception:\n    pass\n"
                                "if __name__ == '__main__':\n    pass\n",
            "a bare handler": "from .a import b\ntry:\n    f()\nexcept:\n    pass\n",
            "BaseException swallow": "from .a import b\ntry:\n    f()\nexcept BaseException:\n    pass\n",
            "import point shares a line": '"""d"""; import os\nfrom .a import b\ntry:\n    f()\n'
                                          "except Exception:\n    pass\n",
        }
        for label, src in cases.items():
            try:
                ast.parse(src)
            except SyntaxError:
                continue
            with self.assertRaises(X.Refused, msg=label):
                X.convert("src/mokata/fx.py", src)

    def test_the_cli_writes_nothing_when_a_file_is_refused(self):
        d = tempfile.mkdtemp(prefix="x2a-cli-")
        self.addCleanup(shutil.rmtree, d, True)
        os.makedirs(os.path.join(d, "src", "mokata"))
        good = os.path.join(d, "src", "mokata", "good.py")
        bad = os.path.join(d, "src", "mokata", "bad.py")
        with open(good, "w", encoding="utf-8") as fh:
            fh.write("from .a import b\ntry:\n    f()\nexcept Exception:\n    pass\n")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("from .a import b\ntry:\n    f()\nexcept Exception: pass\n")
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "_x2a_codemod.py"),
                            "--root", d, "--apply", "--ledger", os.path.join(d, "ledger.tsv")],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=600, **hidden())
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("REFUSED src/mokata/bad.py", r.stdout)
        with open(bad, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "from .a import b\ntry:\n    f()\nexcept Exception: pass\n")
        with open(good, encoding="utf-8") as fh:
            self.assertIn("    swallowed()\n", fh.read())
        with open(os.path.join(d, "ledger.tsv"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "total\t2\npending\t1\nreraise\t0\n"
                                        "src/mokata/bad.py\t1\nsrc/mokata/good.py\t1\n")
        with open(good, "a", encoding="utf-8") as fh:
            fh.write("try:\n    f()\nexcept Exception:\n    pass\n")
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "_x2a_codemod.py"),
                            "--root", d, "--ledger", os.path.join(d, "ledger.tsv"), good],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=600, **hidden())
        self.assertIn("REFUSED --ledger: total would rise 2 -> 3", r.stdout)


class E14_TheEditToolIsIdempotent(unittest.TestCase):

    def test_on_its_own_output(self):
        new, _ins = X.convert("src/mokata/fx.py", FIXTURE)
        again, ins2 = X.convert("src/mokata/fx.py", new)
        self.assertEqual((again, ins2), (new, []))


class E13E14_OnACopyOfTheRealTree(unittest.TestCase):
    """The edit tool over an in-memory copy of the live `src/` (it writes nothing): every file it
    changes passes the purity proof, a second run changes zero bytes, it skips only the exempt files
    (and would refuse each of them), and the converted census equals the ledger rows. After the
    mechanical commit (D30) the live tree is already converted, so the first run is the no-op."""

    @classmethod
    def setUpClass(cls):
        cls.files = _live_files()
        cls.exempt = _live_exempt()
        cls.out, cls.refused, cls.inserted = {}, {}, 0
        for rel, text in cls.files:
            if rel in cls.exempt:
                cls.out[rel] = text
                continue
            try:
                new, ins = X.convert(rel, text)
            except X.Refused as exc:
                cls.refused[rel] = str(exc)
                new, ins = text, []
            cls.out[rel] = new
            cls.inserted += len(ins)

    def test_purity_held_for_every_file_and_the_second_run_is_a_no_op(self):
        census = X.census_of(sorted(self.out.items()), self.exempt)
        self.assertGreater(sum(h.status == "D" for h in census.handlers()), 500, "not vacuous")
        for rel, text in self.files:
            again, ins = X.convert(rel, self.out[rel]) if rel not in self.exempt else (text, [])
            self.assertEqual((again == self.out[rel], ins), (True, []), rel)

    def test_it_refuses_nothing_and_would_refuse_each_exempt_file(self):
        self.assertEqual(self.refused, {})
        for rel in self.exempt:
            text = dict(self.files)[rel]
            with self.assertRaises(X.Refused, msg=rel):
                X.convert(rel, text)

    def test_the_converted_census_matches_the_ledger_rows(self):
        census = X.census_of(sorted(self.out.items()), self.exempt)
        before = X.census_of(self.files, self.exempt)
        self.assertEqual(census.rows(), before.rows())
        self.assertEqual(census.total, before.total)
        self.assertEqual(census.exempt_rows(), before.exempt_rows())
        self.assertEqual(census.pending, 0)
        self.assertEqual(census.reds(), [])


class E15_TheDoorHoldsAtItsEdges(unittest.TestCase):
    """0.0.31 X2a verifier Lows 1-2, closed at the merge: the door never raises, even at interpreter
    shutdown, and the write-graph walk stops at the door and nowhere else."""

    def test_the_closure_stops_only_at_the_door(self):
        # A second stop would drop every caller of a real writer from si_6/h1 unseen (verifier
        # mutant: ("plans.py", "write_plan_file") added, 284 tests stayed green).
        import _writegraph
        self.assertEqual(_writegraph.CLOSURE_STOPS, frozenset({("swallow.py", "swallowed")}))

    def test_a_handler_at_shutdown_is_silent(self):
        # `__del__` runs during finalization, when `sys.meta_path` is None and an import raises.
        code = ("import sys\nsys.path.insert(0, %r)\nfrom mokata.swallow import swallowed\n"
                "class Late:\n    def __del__(self):\n        try:\n            raise ValueError('x')\n"
                "        except ValueError:\n            swallowed()\n"
                "keep = Late()\n" % SRC)
        for _ in range(3):
            r = _py(code, _env(tempfile.mkdtemp()))
            self.assertEqual((r.returncode, r.stderr.decode()), (0, ""))


if __name__ == "__main__":
    unittest.main()
