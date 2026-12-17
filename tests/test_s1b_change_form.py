"""0.0.31 S1b — the spec change form, read as a living view (design cells 4 and 5; ruling D31).

A criterion of a change to existing behaviour is `added`, `modified` or `removed`; a modified/removed
one names the landed criterion it replaces (`supersedes: <run_id>/<ac_id>`). Emit refuses a name
that resolves to nothing. Once the superseding run lands `merged`/`pr`/`kept`, the old criterion
stops binding for every reader of prior specs (they all read through `engine/spec_living.py`);
a `discarded` landing, or none, changes nothing. Nothing on disk is rewritten.
"""
import ast
import json
import os
import shutil
import tempfile
import unittest

import _support  # noqa: F401

from mokata.config import Surface
from mokata.engine import spec_living
from mokata.engine.emit import spec_for_emit
from mokata.engine.spec import AcceptanceCriterion, Spec
from mokata.engine.spec_awareness import SPEC_CORPUS_KEY, ChangeSet, check_change
from mokata.init import init_repo
from mokata.progress_events import RUN_FINISHED, ProgressLog

ROOT = _support.REPO
#: The two raw loaders of prior specs, and the only modules that may name them: their definitions,
#: the engine's lazy export table, and the one door.
LOADERS = ("load_spec_corpus", "load_committed")
DOOR_ALLOWED = ("src/mokata/engine/spec_living.py", "src/mokata/engine/spec_awareness.py",
                "src/mokata/committed_specs.py", "src/mokata/engine/__init__.py")


def _crit(i, text, **kw):
    return dict({"id": i, "text": text}, **kw)


def _spec(title, run, criteria):
    return {"title": title, "criteria": criteria, "approach": None, "domains": [], "tasks": [],
            "clarifications": [], "assumptions": [], "run_id": run}


OLD = _spec("Export", "R1", [_crit("AC-1", "export writes legacy_csv rows"),
                              _crit("AC-2", "export names the file report.out")])
NEW = _spec("Export as JSON", "R2", [_crit("AC-1", "export writes JSON only", change="removed",
                                           supersedes="R1/AC-1")])


def _payload(**crit):
    return {"title": "t", "criteria": [dict({"id": "AC-1", "text": "x"}, **crit)],
            "tests": [{"name": "test_x", "ac_ids": ["AC-1"]}],
            "tasks": [{"id": "T1", "title": "t", "ac_ids": ["AC-1"], "scope": ["*"]}]}


class _Repo(unittest.TestCase):
    """A real initialised repo whose run-state corpus holds OLD (run R1) and NEW (run R2)."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="s1b-cf-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        init_repo(root=self.root, profile="standard", assume_yes=True, out=lambda _: None)
        self.surface = Surface.load(self.root)
        self.state = self.surface.state
        self.write_corpus([OLD, NEW])

    def write_corpus(self, entries):
        os.makedirs(self.state.root, exist_ok=True)
        with open(self.state.path(SPEC_CORPUS_KEY), "w", encoding="utf-8") as fh:
            json.dump(entries, fh)

    def finish(self, run, landing):
        ProgressLog.from_state_dir(self.state.root).append_event(
            RUN_FINISHED, "ship", run_id=run, data={"landing": landing})

    def binding(self):
        return {(sp.run_id, c.id) for sp in spec_living.corpus(self.state) for c in sp.criteria}

    def flags_old(self):
        report = check_change(ChangeSet(symbols=["legacy_csv"]), spec_living.corpus(self.state),
                              [])
        return [c.ref for c in report.conflicts]


class Cell4_TheChangeFormParses(unittest.TestCase):

    def test_an_unknown_change_or_a_missing_or_stray_supersedes_is_refused(self):
        for crit, msg in (({"change": "renamed"}, "is not one of added, modified, removed"),
                          ({"change": "modified"}, "names the criterion it replaces"),
                          ({"change": "removed", "supersedes": ""}, "names the criterion"),
                          ({"supersedes": "R1/AC-1"}, "an added criterion replaces nothing"),
                          ({"change": "modified", "supersedes": "AC-1"}, "<run_id>/<criterion"),
                          ({"change": "modified", "supersedes": "R1/"}, "<run_id>/<criterion"),
                          ({"change": "modified", "supersedes": " R1/AC-1"}, "<run_id>/"),
                          ({"change": "modified", "supersedes": ["R1/AC-1"]}, "must be")):
            with self.subTest(crit=crit):
                with self.assertRaisesRegex(ValueError, msg):
                    spec_for_emit(_payload(**crit))

    def test_an_added_criterion_keeps_todays_bytes_and_the_form_round_trips(self):
        self.assertEqual({"id": "AC-1", "text": "x"},
                         AcceptanceCriterion.from_dict({"id": "AC-1", "text": "x"}).to_dict())
        d = {"id": "AC-1", "text": "x", "change": "modified", "supersedes": "run/a/AC-9"}
        self.assertEqual(d, AcceptanceCriterion.from_dict(d).to_dict())
        self.assertEqual(("run/a", "AC-9"), spec_living.split_ref("run/a/AC-9"))
        self.assertNotIn("run_id", Spec.from_dict(OLD).to_dict(), "the run is never sealed")


class Cell4_EmitResolvesTheName(_Repo):

    def test_a_supersedes_naming_no_criterion_on_record_is_refused(self):
        for ref in ("R9/AC-1", "R1/AC-7", "r1/AC-1", "R1//AC-1"):
            with self.subTest(ref=ref):
                with self.assertRaisesRegex(ValueError, "names no criterion of a prior spec"):
                    spec_for_emit(_payload(change="modified", supersedes=ref), self.root)

    def test_a_supersedes_naming_a_criterion_on_record_is_accepted(self):
        spec, _t = spec_for_emit(_payload(change="modified", supersedes="R1/AC-2"), self.root)
        self.assertEqual("R1/AC-2", spec.criteria[0].supersedes)

    def test_a_committed_spec_on_record_resolves_too(self):
        self.write_corpus([])
        d = os.path.join(self.root, ".mokata", "specs")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "anything.json"), "w", encoding="utf-8") as fh:
            json.dump(dict(OLD, run_id="R1"), fh)
        spec_for_emit(_payload(change="removed", supersedes="R1/AC-1"), self.root)


class Cell4_TheOldCriterionStopsBindingOnceTheRunLands(_Repo):

    def test_before_landing_the_old_criterion_binds(self):
        self.assertIn(("R1", "AC-1"), self.binding())
        self.assertEqual(["Export"], self.flags_old())

    def test_merged_pr_and_kept_drop_it(self):
        for landing in ("merged", "pr", "kept"):
            with self.subTest(landing=landing):
                os.remove(ProgressLog.from_state_dir(self.state.root).path) \
                    if os.path.exists(ProgressLog.from_state_dir(self.state.root).path) else None
                self.finish("R2", landing)
                self.assertNotIn(("R1", "AC-1"), self.binding())
                self.assertIn(("R1", "AC-2"), self.binding(), "only the named criterion goes")
                self.assertEqual([], self.flags_old())

    def test_a_discarded_landing_does_not(self):
        self.finish("R2", "discarded")
        self.assertIn(("R1", "AC-1"), self.binding())
        self.assertEqual(["Export"], self.flags_old())

    def test_the_newest_landing_decides(self):
        self.finish("R2", "merged")
        self.finish("R2", "discarded")
        self.assertIn(("R1", "AC-1"), self.binding())

    def test_another_runs_landing_does_not(self):
        self.finish("R1", "merged")
        self.finish("R3", "merged")
        self.assertIn(("R1", "AC-1"), self.binding())

    def test_a_supersede_from_the_criterions_own_run_is_ignored(self):
        self.write_corpus([OLD, _spec("Export", "R1", [_crit("AC-3", "x", change="removed",
                                                             supersedes="R1/AC-1")])])
        self.finish("R1", "merged")
        self.assertIn(("R1", "AC-1"), self.binding())

    def test_nothing_on_disk_is_rewritten(self):
        path = self.state.path(SPEC_CORPUS_KEY)
        with open(path, "rb") as fh:
            before = fh.read()
        self.finish("R2", "merged")
        spec_living.corpus(self.state)
        spec_living.committed(self.root)
        with open(path, "rb") as fh:
            self.assertEqual(before, fh.read())

    def test_every_reader_sees_the_living_view(self):
        """The readers' own doors, not the helper: the MCP spec_check tool and docsync."""
        from mokata.docsync import spec_drift
        from mokata.mcp.tools_spec import spec_check
        self.assertTrue(spec_check(path=self.root, symbols="legacy_csv")["conflicts"])
        self.finish("R2", "merged")
        self.assertEqual([], spec_check(path=self.root, symbols="legacy_csv")["conflicts"])
        self.assertIsNotNone(spec_drift(self.root).status)


class Cell4_ACloneWithNoRunState(unittest.TestCase):
    """A CI checkout carries the committed specs and no event log: a superseder in the tree landed."""

    def _committed(self, root, entries):
        d = os.path.join(root, ".mokata", "specs")
        os.makedirs(d, exist_ok=True)
        for i, e in enumerate(entries):
            with open(os.path.join(d, f"spec-{i}.json"), "w", encoding="utf-8") as fh:
                json.dump(e, fh)

    def test_a_committed_superseder_drops_the_old_criterion_when_no_log_exists(self):
        root = tempfile.mkdtemp(prefix="s1b-ci-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        self._committed(root, [OLD, NEW])
        got = {(sp.run_id, c.id) for sp in spec_living.committed(root).specs for c in sp.criteria}
        self.assertNotIn(("R1", "AC-1"), got)
        self.assertIn(("R1", "AC-2"), got)

    def test_with_a_log_present_only_the_event_decides(self):
        root = tempfile.mkdtemp(prefix="s1b-ci-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        self._committed(root, [OLD, NEW])
        from mokata.tdd_state import state_dir
        ProgressLog.from_state_dir(state_dir(root)).append_event("stage_enter", "spec",
                                                                 run_id="R2")
        got = {(sp.run_id, c.id) for sp in spec_living.committed(root).specs for c in sp.criteria}
        self.assertIn(("R1", "AC-1"), got)


def loader_names(source):
    """Every place a module names a raw prior-spec loader: a name, an attribute, an import alias,
    or a string equal to it (`getattr(mod, "...")`, a lazy export table)."""
    hits = []
    for node in ast.walk(ast.parse(source)):
        name = (node.id if isinstance(node, ast.Name) else
                node.attr if isinstance(node, ast.Attribute) else
                node.name if isinstance(node, ast.alias) else
                node.value if isinstance(node, ast.Constant) and isinstance(node.value, str)
                else None)
        if name in LOADERS:
            hits.append((getattr(node, "lineno", 0), name))
    return hits


def src_modules():
    """Every `src/` module that ships, through the corpus door (0.0.31 M0). SHIPS, not TRACKED:
    a new reader not yet committed is still a reader the door must own."""
    return ["src/" + rel for rel, _ab in
            _support.iter_files(os.path.join(ROOT, "src"), corpus=_support.SHIPS)
            if rel.endswith(".py")]


@unittest.skipUnless(os.path.isdir(os.path.join(ROOT, ".git")) or
                     os.path.isfile(os.path.join(ROOT, ".git")), "needs the source checkout")
class Cell5_EveryReaderGoesThroughTheDoor(unittest.TestCase):

    def test_no_module_but_the_door_names_a_raw_loader(self):
        bad = []
        for rel in src_modules():
            if rel in DOOR_ALLOWED or not os.path.isfile(os.path.join(ROOT, rel)):
                continue
            with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
                bad += [f"{rel}:{ln} {name}" for ln, name in loader_names(fh.read())]
        self.assertEqual([], bad, "read prior specs through engine/spec_living.py")

    def test_the_scan_sees_every_spelling(self):
        for src in ("from .engine import load_spec_corpus\n",
                    "import mokata.committed_specs as c\nc.load_committed('.')\n",
                    "x = getattr(m, 'load_spec_corpus')\n",
                    "from x import load_committed as lc\n"):
            with self.subTest(src=src):
                self.assertTrue(loader_names(src))
        self.assertEqual([], loader_names('"""reads `load_spec_corpus` (prose)."""\n'))

    def test_the_allowed_modules_exist(self):
        listed = set(src_modules())
        self.assertEqual([], [m for m in DOOR_ALLOWED if m not in listed])


if __name__ == "__main__":
    unittest.main()
