"""0.0.32 G1 (`SPEC-NON-GOALS-KEY`, D37, mutant M11): a spec states its non-goals, or it is not emitted.

Business rules:
  * Every emit surface goes through ONE door, `engine.emit.emit_door` (the parse `spec_for_emit`,
    then the policy): a payload with no `non_goals` key is refused, naming the key; the parse
    (`spec_from_payload`) refuses a `non_goals` that is not a list of non-empty strings. `[]` is a
    stated answer ("none"); absent is not one. The parse alone accepts an absent key (a parse is
    not a policy), so no `src/` surface may call it except the door.
  * The committer (`spec_commit`) is the floor: a `Spec` built in code with no non-goals is refused.
  * The emit surfaces are DERIVED (every `src/` caller of the door), and a non-goal-less payload is
    refused through each one that a test can drive: MCP `spec_emit`, MCP `spec_amend`, CLI emit.
  * The spec carries the list; a spec persisted before G1 (no key) keeps its bytes.
  * The human sees the non-goals in the emit preview, and the proposal's saved args carry them so a
    bare `proposal_id` redeem commits exactly what was approved.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

import ast
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import _support  # noqa: F401
from _plan import one_task
from mokata import session
from mokata.engine.emit import emit_door, spec_for_emit, spec_from_payload
from mokata.engine.spec import Spec
from mokata.init import init_repo

SRC = os.path.join(_support.REPO, "src", "mokata")


def _payload(**over):
    crit = [{"id": "AC1", "text": "slugify keeps unicode"}]
    out = {"title": "slugify", "criteria": crit,
           "tests": [{"name": "test_slugify", "ac_ids": ["AC1"]}],
           "tasks": one_task(crit), "non_goals": ["no ascii transliteration"]}
    out.update(over)
    return out


def _without_non_goals():
    p = _payload()
    del p["non_goals"]
    return p


class TheDoorRefuses(unittest.TestCase):
    def test_absent_key_is_refused_by_name(self):
        with self.assertRaises(ValueError) as cm:
            emit_door(_without_non_goals())
        self.assertIn("non_goals", str(cm.exception))

    def test_the_parse_alone_is_not_the_policy(self):
        spec, _tests = spec_for_emit(_without_non_goals())
        self.assertIsNone(spec.non_goals)

    def test_a_value_that_is_not_a_list_of_strings_is_refused(self):
        for bad in ("none", None, {"a": 1}, [1], [""], ["  "], ["ok", 2]):
            with self.subTest(bad=bad), self.assertRaises(ValueError) as cm:
                spec_from_payload(_payload(non_goals=bad))
            self.assertIn("non_goals", str(cm.exception))

    def test_an_empty_list_is_a_stated_answer(self):
        spec, _tests = spec_from_payload(_payload(non_goals=[]))
        self.assertEqual(spec.non_goals, [])
        self.assertEqual(spec.to_dict()["non_goals"], [])

    def test_stated_non_goals_ride_on_the_spec(self):
        spec, _tests = emit_door(_payload(non_goals=["no ascii", " no CJK romaji "]))
        self.assertEqual(spec.non_goals, ["no ascii", "no CJK romaji"])
        self.assertEqual(Spec.from_dict(spec.to_dict()).non_goals, ["no ascii", "no CJK romaji"])


class TheCommitterIsTheFloor(unittest.TestCase):
    def test_a_spec_built_in_code_without_non_goals_is_not_committed(self):
        from _plan import with_tasks
        from mokata.engine.emit import spec_commit
        from mokata.engine.spec import AcceptanceCriterion
        spec = with_tasks(Spec("t", [AcceptanceCriterion("AC1", "x")]))
        spec.non_goals = None
        with self.assertRaises(ValueError) as cm:
            spec_commit(object(), spec, tree=".")
        self.assertIn("non_goals", str(cm.exception))


class APersistedSpecKeepsItsBytes(unittest.TestCase):
    def test_a_spec_with_no_key_on_disk_reads_none_and_writes_no_key(self):
        old = {"title": "t", "criteria": [{"id": "AC1", "text": "x"}], "approach": None,
               "domains": [], "tasks": one_task([{"id": "AC1"}]), "clarifications": [],
               "assumptions": []}
        spec = Spec.from_dict(old)
        self.assertIsNone(spec.non_goals)
        self.assertNotIn("non_goals", spec.to_dict())


def _callers(names):
    """Every `src/mokata` function that calls one of `names`, derived from the shipped corpus."""
    found = set()
    for rel, ab in _support.iter_files(SRC, _support.SHIPS):
        if not rel.endswith(".py"):
            continue
        with open(ab, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(fn):
                if (isinstance(node, ast.Call)
                        and getattr(node.func, "id", getattr(node.func, "attr", "")) in names):
                    found.add((rel, fn.name))
    return found


class TheSurfacesAreDerived(unittest.TestCase):
    """The class control: a surface that parses a spec payload is one of the driven surfaces below,
    or this list reds naming it."""

    DRIVEN = {("mcp/tools_spec.py", "spec_emit"), ("mcp/tools_spec.py", "spec_amend"),
              ("cli_commands/spec.py", "cmd_spec_emit"), ("cli_commands/spec.py", "cmd_spec_amend"),
              ("cli_commands/spec.py", "_amend_committed")}

    PARSE = {("engine/emit.py", "spec_for_emit"),           # the parse's own wrapper
             ("engine/emit.py", "emit_door")}               # the door

    def test_only_the_door_calls_the_parse(self):
        self.assertEqual(sorted(_callers(("spec_for_emit", "spec_from_payload")) - self.PARSE), [],
                         "a surface parses a spec payload without the door: call `emit_door`, "
                         "or the non-goals policy is skipped there")

    def test_every_caller_of_the_door_is_a_known_surface(self):
        callers = _callers(("emit_door",))
        self.assertTrue(callers, "the derivation found no caller: the walk is broken")
        self.assertEqual(sorted(callers - self.DRIVEN), [],
                         "a new surface parses spec payloads: drive a non-goal-less payload "
                         "through it below and add it to DRIVEN")


class _Repo(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="mokata-g1-ng-")
        self.addCleanup(__import__("shutil").rmtree, self.d, True)
        init_repo(root=self.d, profile="standard", assume_yes=True, out=lambda *_a: None)
        env = mock.patch.dict(os.environ, {session.SESSION_ID_ENV: "run-g1-ng"})
        env.start()
        self.addCleanup(env.stop)
        session.reset_for_test()
        self.addCleanup(session.reset_for_test)


class EachSurfaceRefuses(_Repo):
    def _mcp(self, tool, **extra):
        from mokata.mcp.validation import ValidationError
        p = _without_non_goals()
        with self.assertRaises(ValidationError) as cm:
            tool(path=self.d, **p, **extra)
        return str(cm.exception)

    def test_mcp_spec_emit(self):
        from mokata.mcp.tools_spec import spec_emit
        self.assertIn("non_goals", self._mcp(spec_emit))

    def test_mcp_spec_amend(self):
        from mokata.mcp.tools_spec import spec_amend
        self.assertIn("non_goals", self._mcp(spec_amend, reason="widen"))

    def test_cli_emit(self):
        from mokata.cli import main
        f = os.path.join(self.d, "spec.json")
        with open(f, "w", encoding="utf-8") as fh:
            json.dump(_without_non_goals(), fh)
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            rc = main(["spec", "emit", "--path", self.d, "--file", f])
        self.assertNotEqual(rc, 0)
        self.assertIn("non_goals", err.getvalue())


class TheHumanSeesThemAndTheRedeemKeepsThem(_Repo):
    def test_the_preview_lists_the_non_goals(self):
        from mokata.config import Surface
        from mokata.engine.emit import preview_content
        spec, _t = spec_for_emit(_payload(non_goals=["no ascii transliteration"]))
        body = json.loads(preview_content(Surface.load(self.d).state, spec))
        self.assertEqual(body["non_goals"], ["no ascii transliteration"])

    def test_an_empty_answer_is_shown_as_none(self):
        from mokata.config import Surface
        from mokata.engine.emit import preview_content
        spec, _t = spec_for_emit(_payload(non_goals=[]))
        body = json.loads(preview_content(Surface.load(self.d).state, spec))
        self.assertEqual(body["non_goals"], [])

    def test_the_saved_args_carry_them(self):
        from mokata.mcp import tools_spec as TS
        self.assertIn("non_goals", TS.EMIT_REQUIRED)
        self.assertIn("non_goals", TS._EMIT_SAVED)


if __name__ == "__main__":
    unittest.main()
