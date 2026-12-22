"""0.0.30 G5 (E-Q3, D14) — `mokata spec amend --file` works in a FRESH CLONE, where no run has state.

CI blocks a PR on a stale committed spec and its message says how to fix it: amend the spec. The
developer who reads that message is in a clone — CI's checkout or their own — with the tracked
`.mokata/specs/<run>.json` and no run state. Before G5 the command refused there ("no mokata run has
state in this repo"), so the one fix CI named could not be run where CI is read.

Business rules:
  * In a clone with no run state, `spec amend --file <spec.json>` amends the COMMITTED spec whose
    title the amended spec carries, written back to that file's own path.
  * The write is human-gated (P2): no TTY and no `--yes` writes nothing; a declining human writes
    nothing; `--yes` or a TTY "y" writes the file.
  * After the amend, `ci-check` passes the spec-drift leg it blocked before.
  * Nothing else in `.mokata/` changes: no run state is fabricated in a clone (M13).
  * The amended file keeps the committed copy's run id, is sealed, carries version N+1 and the
    declared AC -> test map; an edited committed copy round-trips with its anchors kept.
  * No committed spec carries the title: refused, naming the title. Two do: refused, naming both.
  * The committed copy changing between the plan and the approved write: refused, nothing written.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest

import _support

from mokata import cli
from mokata.ci_check import run_ci_check
from mokata.init import init_repo

SPEC = {
    "title": "calc add",
    "criteria": [{"id": "AC-1", "text": "add returns the sum"},
                 {"id": "AC-2", "text": "add handles negatives"}],
    "tests": [{"name": "tests/test_calc.py::test_add", "ac_ids": ["AC-1"]},
              {"name": "tests/test_calc.py::test_neg", "ac_ids": ["AC-2"]}],
    "tasks": [{"id": "T1", "title": "add", "ac_ids": ["AC-1", "AC-2"],
               "scope": ["src/**", "tests/**"]}],
    "non_goals": [],                                     # 0.0.32 G1 — a stated "none"
}
TESTS_V1 = (
    "import unittest\n"
    "class T(unittest.TestCase):\n"
    "    def test_add(self):\n"
    "        'AC-1: add returns the sum'\n"
    "        self.assertEqual(1 + 2, 3)\n"
    "    def test_neg(self):\n"
    "        'AC-2: add handles negatives'\n"
    "        self.assertEqual(-1 + -2, -3)\n")
# The PR: a third criterion's test lands; the committed spec still says two criteria, and the new
# test carries an id no committed criterion has. Then AC-2's test is renamed — the spec is stale.
TESTS_V2 = TESTS_V1.replace("def test_neg", "def test_negative")


def _write(root, rel, text):
    path = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def _git(d, *a):
    return subprocess.run(["git", "-C", d, *a], check=True, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL).stdout


def _run(argv, *, cwd, stdin):
    here = os.getcwd()
    os.chdir(cwd)
    out = io.StringIO()
    try:
        with _support.stdin_is(stdin), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(out):
            code = cli.main(argv)
    finally:
        os.chdir(here)
    return code, out.getvalue()


def _files(root):
    """Every file under `.mokata/` except the committed specs: what an amend must not create."""
    base = os.path.join(root, ".mokata")
    found = set()
    for dirpath, _dirs, names in os.walk(base):
        for n in names:
            rel = _support.posix_rel(os.path.join(dirpath, n), base)
            if not rel.startswith("specs/"):
                found.add(rel)
    return found


#: The keys THE resolver counts as "a run has state", plus the amend's own; none may appear.
from mokata.run_resolver import RUN_STATE_PREFIXES  # noqa: E402
RUN_KEYS = tuple(RUN_STATE_PREFIXES) + ("spec_amend", "spec_corpus")


def _run_key(rel):
    name = rel.rsplit("/", 1)[-1].lstrip(".")
    return rel.startswith("temp_local/state/") and name.startswith(RUN_KEYS)


def _resolved_run(root):
    """The run `spec amend` would bind to — None when no run has state (THE resolver's answer)."""
    from mokata.cli_commands.spec import _run_scoped_store
    from mokata.config import Surface
    _store, run_id, _err = _run_scoped_store(Surface.load(root))
    return run_id


class _Clone:
    """An origin repo whose spec was emitted and committed, made stale by a later commit, and a
    FRESH `git clone` of it: tracked files only, no run state."""

    def __init__(self, testcase):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="mk-g5-amend-"))
        testcase.addCleanup(shutil.rmtree, self.tmp, True)
        origin = os.path.join(self.tmp, "origin")
        os.makedirs(origin)
        init_repo(root=origin, profile="standard", assume_yes=True, out=lambda *_a: None)
        manifest = os.path.join(origin, ".mokata", "manifest.json")
        with open(manifest, encoding="utf-8") as fh:
            data = json.load(fh)
        data.setdefault("settings", {}).setdefault("specs", {})["commit"] = True
        _write(origin, ".mokata/manifest.json", json.dumps(data, indent=2))
        _write(origin, "src/calc.py", "def add(a, b):\n    return a + b\n")
        _write(origin, "tests/test_calc.py", TESTS_V1)
        spec_file = os.path.join(self.tmp, "spec.json")
        _write(self.tmp, "spec.json", json.dumps(SPEC))
        code, out = _run(["spec", "emit", "--file", spec_file, "--yes"], cwd=origin,
                         stdin=_support.NoTtyStdin())
        testcase.assertEqual(0, code, out)
        _git(origin, "init", "-q")
        _git(origin, "config", "user.email", "t@example.invalid")
        _git(origin, "config", "user.name", "t")
        _git(origin, "add", "-A")
        _git(origin, "commit", "-qm", "spec v1")
        _write(origin, "tests/test_calc.py", TESTS_V2)
        _git(origin, "commit", "-qam", "rename AC-2's test")
        self.root = os.path.join(self.tmp, "clone")
        _git(self.tmp, "clone", "-q", origin, self.root)
        testcase.assertFalse(os.path.isdir(os.path.join(self.root, ".mokata", "temp_local")),
                             "premise: a fresh clone has no run state")
        names = os.listdir(os.path.join(self.root, ".mokata", "specs"))
        testcase.assertEqual(1, len(names), "premise: the committed spec is tracked")
        self.committed = os.path.join(self.root, ".mokata", "specs", names[0])

    def read(self):
        with open(self.committed, "rb") as fh:
            return fh.read()

    def amended(self, **over):
        spec = dict(SPEC, tests=[{"name": "tests/test_calc.py::test_add", "ac_ids": ["AC-1"]},
                                 {"name": "tests/test_calc.py::test_negative",
                                  "ac_ids": ["AC-2"]}])
        spec.update(over)
        path = os.path.join(self.tmp, "amended.json")
        _write(self.tmp, "amended.json", json.dumps(spec))
        return path

    def drift(self):
        return next(leg for leg in run_ci_check(self.root, ["tests/test_calc.py"]).legs
                    if leg.name == "spec-drift")


class AmendInAFreshClone(unittest.TestCase):

    def setUp(self):
        self.c = _Clone(self)

    def test_ci_blocks_and_names_the_amend(self):
        leg = self.c.drift()
        self.assertEqual("block", leg.status, leg.detail)
        self.assertIn("mokata spec amend --file <spec.json>", leg.unblock)

    def test_no_tty_and_no_yes_writes_nothing(self):
        before, state = self.c.read(), _files(self.c.root)
        code, out = _run(["spec", "amend", "--file", self.c.amended()], cwd=self.c.root,
                         stdin=_support.NoTtyStdin())
        self.assertEqual(1, code, out)
        self.assertNotIn("no mokata run has state in this repo", out)
        self.assertIn("v1 -> v2", out, "the plan is shown before the human is asked")
        self.assertEqual(before, self.c.read())
        self.assertEqual("block", self.c.drift().status)
        self.assertEqual(None, _resolved_run(self.c.root))
        self.assertEqual(set(), {p for p in _files(self.c.root) - state if _run_key(p)})

    def test_a_declining_human_writes_nothing(self):
        before = self.c.read()
        code, out = _run(["spec", "amend", "--file", self.c.amended()], cwd=self.c.root,
                         stdin=_support.TtyStdin("n"))
        self.assertEqual(1, code, out)
        self.assertEqual(before, self.c.read())

    def test_yes_writes_the_committed_copy_and_ci_passes(self):
        state = _files(self.c.root)
        old = json.loads(self.c.read())
        code, out = _run(["spec", "amend", "--file", self.c.amended(), "--yes"],
                         cwd=self.c.root, stdin=_support.NoTtyStdin())
        self.assertEqual(0, code, out)
        rel = ".mokata/specs/" + os.path.basename(self.c.committed)
        self.assertIn(f"Commit {rel}", out)
        new = json.loads(self.c.read())
        self.assertEqual(2, new["version"])
        self.assertEqual(old["run_id"], new["run_id"], "the file keeps its own run id")
        self.assertTrue(new.get("plan_hash"), "the amended spec is sealed")
        self.assertIn({"name": "tests/test_calc.py::test_negative", "ac_ids": ["AC-2"]},
                      new["tests"])
        self.assertTrue(self.c.read().endswith(b"}\n") and b"\r\n" not in self.c.read())
        self.assertNotEqual("block", self.c.drift().status, self.c.drift().detail)
        added = _files(self.c.root) - state
        self.assertFalse([p for p in added if _run_key(p)],
                         f"an amend in a clone fabricated run state: {sorted(added)}")
        self.assertEqual(None, _resolved_run(self.c.root), "the clone still has no run")
        # ...so the NEXT amend in the same clone still takes the committed path: v2 -> v3.
        code, out = _run(["spec", "amend", "--file", self.c.amended(), "--yes"],
                         cwd=self.c.root, stdin=_support.NoTtyStdin())
        self.assertEqual(0, code, out)
        self.assertEqual(3, json.loads(self.c.read())["version"])

    def test_a_tty_yes_writes_it_too(self):
        code, out = _run(["spec", "amend", "--file", self.c.amended()], cwd=self.c.root,
                         stdin=_support.TtyStdin("y"))
        self.assertEqual(0, code, out)
        self.assertEqual(2, json.loads(self.c.read())["version"])

    def test_an_edited_committed_copy_round_trips_with_its_anchors(self):
        data = json.loads(self.c.read())
        data["criteria"][0]["anchors"] = [{"file": "src/calc.py", "symbol": "add", "kind": "impl",
                                           "source": "spec", "confidence": "high"}]
        for t in data["tests"]:
            t["name"] = t["name"].replace("::test_neg", "::test_negative")
        path = os.path.join(self.c.tmp, "edited.json")
        _write(self.c.tmp, "edited.json", json.dumps(data))
        code, out = _run(["spec", "amend", "--file", path, "--yes"], cwd=self.c.root,
                         stdin=_support.NoTtyStdin())
        self.assertEqual(0, code, out)
        new = json.loads(self.c.read())
        self.assertEqual("add", new["criteria"][0]["anchors"][0]["symbol"])
        self.assertNotEqual("block", self.c.drift().status, self.c.drift().detail)

    def test_no_committed_spec_with_the_title_is_refused_by_name(self):
        before = self.c.read()
        code, out = _run(["spec", "amend", "--file", self.c.amended(title="calc sub"), "--yes"],
                         cwd=self.c.root, stdin=_support.NoTtyStdin())
        self.assertEqual(1, code, out)
        self.assertIn("'calc sub'", out)
        self.assertEqual(before, self.c.read())

    def test_two_committed_specs_with_the_title_are_refused_naming_both(self):
        twin = os.path.join(os.path.dirname(self.c.committed), "twin.json")
        shutil.copyfile(self.c.committed, twin)
        before = self.c.read()
        code, out = _run(["spec", "amend", "--file", self.c.amended(), "--yes"],
                         cwd=self.c.root, stdin=_support.NoTtyStdin())
        self.assertEqual(1, code, out)
        self.assertIn("twin.json", out)
        self.assertIn(os.path.basename(self.c.committed), out)
        self.assertEqual(before, self.c.read())

    def test_the_file_changing_while_the_human_decides_is_refused(self):
        from mokata.engine import amend as A
        from mokata.engine.emit import spec_for_emit
        from mokata.config import Surface
        surface = Surface.load(self.c.root)
        with open(self.c.amended(), encoding="utf-8") as fh:
            spec, tests = spec_for_emit(json.load(fh), self.c.root)
        plan = A.begin_amend(surface, spec, tests, run_id="", store=surface.state)
        self.assertTrue(plan.ok, plan.reason_text)
        moved = self.c.read().replace(b'"version": 1', b'"version": 7')
        with open(self.c.committed, "wb") as fh:
            fh.write(moved)
        outcome = A.finish_amend(plan, store=surface.state, assume_yes=True)
        self.assertFalse(outcome.committed)
        self.assertIn("changed on disk", outcome.reason)
        self.assertEqual(moved, self.c.read())


if __name__ == "__main__":
    unittest.main()
