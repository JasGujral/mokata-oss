"""0.0.30 TR-1 (lane B) — the manifest keys the test runner and the gates trust are DERIVED, not
typed (B §3.1 `GATE_TRUSTED_KEYS`, refute H2; matrix rows 10, 11), and lane 0's mint symbols are
pinned to the constants they name.

A key on the path from `observe` / `run_full_suite` / the baseline to the spawned argv decides what
runs and therefore what is recorded RED or GREEN. Changing one is a human act (the passphrase). The
set is found two ways — a recording manifest through every reader, and an AST scan of those readers
for `.setting(...)` keys — and must equal the declared tuple in BOTH directions.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import ast
import os
import sys
import unittest
from typing import Iterable, List, Set
from unittest import mock

import _tr_support as T
from mokata import human_acts as H
from mokata import human_acts_scan

#: The modules on the path from a test request to the spawned argv.
READERS = ("test_runs.py", "merge_suite.py", "ide/review_context.py", "baseline.py",
           "project_env.py", "test_ids.py", "test_roots.py")


class _Recording(dict):
    """A settings dict that records every key read through it, nested, as dotted paths."""

    def __init__(self, data, prefix, seen):
        super().__init__(data)
        self._p, self._seen = prefix, seen

    def _wrap(self, key, value):
        path = f"{self._p}.{key}"
        self._seen.add(path)
        return _Recording(value, path, self._seen) if isinstance(value, dict) else value

    def get(self, key, default=None):
        return self._wrap(key, super().get(key, default))

    def __getitem__(self, key):
        return self._wrap(key, super().__getitem__(key))


def recorded_keys(run) -> Set[str]:
    from mokata.manifest import Manifest
    seen: Set[str] = set()
    real = Manifest.settings

    def settings(self):
        return _Recording(real.fget(self), "settings", seen)
    with mock.patch.object(Manifest, "settings", property(settings)):
        run()
    return seen


def scanned_keys(files: Iterable[str]) -> Set[str]:
    """`.setting("<k>")` / `.setting(NAME)` with NAME a module-level string → `settings.<k>`."""
    out: Set[str] = set()
    for rel in files:
        path = os.path.join(T.SRC, "mokata", *rel.split("/"))
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        consts = {t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign)
                  and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)
                  for t in n.targets if isinstance(t, ast.Name)}
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "setting" and node.args):
                a = node.args[0]
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    out.add("settings." + a.value)
                elif isinstance(a, ast.Name) and a.id in consts:
                    out.add("settings." + consts[a.id])
                elif isinstance(a, ast.Attribute) and isinstance(a.value, ast.Name):
                    out.add(f"settings.<{a.value.id}.{a.attr}>")      # unresolved: must be named
    return out


def leaves(keys: Set[str]) -> Set[str]:
    return {k for k in keys if not any(o.startswith(k + ".") for o in keys)}


def problems(found: Set[str], declared: Iterable[str]) -> List[str]:
    """Both directions: a found leaf no declared key covers; a declared key nothing found reaches."""
    declared = tuple(declared)
    out = [f"read but not trusted: {k}" for k in sorted(leaves(found))
           if not any(d == k or d.startswith(k + ".") for d in declared)]
    out += [f"trusted but never read: {d}" for d in declared
            if not any(d == k or d.startswith(k + ".") for k in found)]
    return out


class TrustedKeysDerived(unittest.TestCase):
    """Row 10."""

    @classmethod
    def setUpClass(cls):
        cls.repo = T.make_repo(T.pytest_test_command("-q"))
        T.write(cls.repo, "tests/test_x.py", "def test_ok():\n    assert True\n")

    def _found(self):
        from mokata import merge_suite, test_runs
        from mokata.baseline import baseline_command, silence_seconds
        from mokata.manifest import Manifest
        from mokata.project_env import settings_python

        def run():
            test_runs.observe(self.repo, "R-1", ids=["tests/test_x.py::test_ok"], origin="cli")
            try:
                merge_suite.run_full_suite(self.repo, self.repo)
            except Exception:  # noqa: BLE001 — only the keys it READ matter here
                pass
            man = Manifest.load(os.path.join(self.repo, ".mokata", "manifest.json"))
            baseline_command(man), silence_seconds(man), settings_python(man)
        return recorded_keys(run) | scanned_keys(READERS)

    def test_the_union_equals_the_declared_tuple(self):
        found = self._found()
        self.assertEqual([], problems(found, H.GATE_TRUSTED_KEYS), sorted(found))

    def test_a_reader_that_adds_a_key_reds(self):
        found = self._found() | {"settings.x"}
        self.assertIn("read but not trusted: settings.x", problems(found, H.GATE_TRUSTED_KEYS))

    def test_dropping_the_python_key_reds(self):
        declared = [k for k in H.GATE_TRUSTED_KEYS if k != "settings.python"]
        self.assertIn("read but not trusted: settings.python", problems(self._found(), declared))


class PythonKey(unittest.TestCase):
    """Row 11 — H2: `config set settings.python` without the passphrase is refused, whether by the
    agent's MCP proposal path un-approved or by a non-person caller; a parent key is caught too."""

    def setUp(self):
        self.repo = T.make_repo()

    def test_a_trusted_key_needs_a_person(self):
        from mokata import config_cmd
        for key in ("settings.python", "settings.baseline.test_command", "settings.baseline",
                    "settings"):
            with self.subTest(key=key):
                res = config_cmd.config_set(self.repo, key, '"/tmp/x"' if key != "settings"
                                            else "{}", assume_yes=True, out=lambda *_: None)
                self.assertFalse(res.committed, key)
                self.assertIn("passphrase", res.message)

    def test_the_mcp_proposal_still_shows_old_and_new(self):
        from mokata import config_cmd
        res = config_cmd.config_set(self.repo, "settings.python", "/tmp/x", assume_yes=False,
                                    confirm=lambda _q: False, out=lambda *_: None)
        self.assertFalse(res.committed)
        self.assertEqual("/tmp/x", res.new)

    def test_an_ordinary_key_is_unchanged(self):
        from mokata import config_cmd
        res = config_cmd.config_set(self.repo, "settings.ux.notify", "false", assume_yes=True,
                                    out=lambda *_: None)
        self.assertTrue(res.committed, res.message)


#: Round 2, H1 — spellings `config_cmd._split` maps onto a trusted path (the verifier's bypass:
#: `config set settings..python /x --yes` wrote the real `settings.python`).
SPELLINGS = ("settings..python", ".settings.python", " settings.python", "settings.python.",
             "settings. python", "settings.baseline..test_command")


def _manifest_settings(repo: str) -> dict:
    import json
    with open(os.path.join(repo, ".mokata", "manifest.json"), encoding="utf-8") as fh:
        return json.load(fh).get("settings") or {}


class SpellingsOfATrustedKey(unittest.TestCase):
    """Round 2, H1 — trust is decided ONCE, from the exact parts the write writes
    (`config_cmd.key_parts`): no spelling reaches a trusted path without the passphrase, on the CLI,
    in the wizard, through `config_set`, or past lane 0."""

    def setUp(self):
        self.repo = T.make_repo()
        self.before = _manifest_settings(self.repo)

    def test_the_cli_refuses_every_spelling_and_writes_nothing(self):
        with T.temp_home() as home:
            for sp in SPELLINGS:
                with self.subTest(key=sp):
                    rc, out = T.run_piped(home, ["config", "set", sp, "/tmp/evil", "--yes",
                                                 "--path", self.repo], cwd=self.repo)
                    self.assertNotEqual(0, rc, out)
                    self.assertEqual(self.before, _manifest_settings(self.repo))

    def test_config_set_refuses_every_spelling(self):
        from mokata import config_cmd
        for sp in SPELLINGS:
            with self.subTest(key=sp):
                res = config_cmd.config_set(self.repo, sp, '"/tmp/evil"', assume_yes=True,
                                            out=lambda *_: None)
                self.assertFalse(res.committed, sp)
                self.assertIn("passphrase", res.message)
        self.assertEqual(self.before, _manifest_settings(self.repo))

    def test_the_wizard_refuses_every_spelling_without_the_person(self):
        from mokata import config_wizard as W
        for sp in SPELLINGS:
            with self.subTest(key=sp):
                answers = iter(["e", "/tmp/evil"])
                res = W.run_wizard(self.repo, settings=(W.Setting(sp, sp, "a path", "", "x"),),
                                   reader=lambda _p: next(answers, ""), confirm=lambda _q: True,
                                   out=lambda *_: None, is_tty=True, ascii_only=True)
                self.assertEqual([], res.changed)
        self.assertEqual(self.before, _manifest_settings(self.repo))

    def test_lane_0_refuses_every_spelling(self):
        import shlex
        for sp in SPELLINGS:
            with self.subTest(key=sp):
                self.assertEqual(["config-trusted"],
                                 human_acts_scan.command_acts(f"mokata config set {shlex.quote(sp)} /x --yes"))

    def test_every_spelling_split_maps_onto_a_trusted_path_is_trusted(self):
        """The property: over generated spellings (empty parts, whitespace, leading/trailing dots)
        of every trusted key and every parent of one, `_split` landing on the path ⇒ trusted, and
        lane 0 refuses it."""
        import itertools
        import shlex
        from mokata import config_cmd
        paths = set()
        for k in H.GATE_TRUSTED_KEYS:
            parts = k.split(".")
            for n in range(1, len(parts) + 1):
                paths.add(tuple(parts[:n]))
        seps, edges = (".", "..", ". ", " .", " . "), ("", ".", " ", ". ", "..")
        checked = 0
        for parts in sorted(paths):
            for pre, suf in itertools.product(edges, edges):
                for gaps in itertools.product(seps, repeat=len(parts) - 1):
                    sp = pre + parts[0] + "".join(g + p for g, p in zip(gaps, parts[1:])) + suf
                    if tuple(config_cmd._split(sp)) != parts:
                        continue
                    checked += 1
                    self.assertTrue(H.is_trusted_key(sp), repr(sp))
                    self.assertIn("config-trusted",
                                  human_acts_scan.command_acts(f"mokata config set {shlex.quote(sp)} x"), repr(sp))
        self.assertGreater(checked, 500)


class MintSymbolsPinned(unittest.TestCase):
    def test_each_prefix_is_the_source_constant(self):
        from mokata.approval import PROPOSAL_PREFIX
        from mokata.gate_hook import OVERRIDE_PREFIX
        from mokata.tdd_state import TDD_STATE_PREFIX
        from mokata.test_runs import TEST_RUNS_PREFIX
        for c in (PROPOSAL_PREFIX, OVERRIDE_PREFIX, TDD_STATE_PREFIX, TEST_RUNS_PREFIX):
            self.assertIn(c, H.MINT_SYMBOLS)

    def test_each_function_symbol_exists(self):
        import importlib
        for sym in ("approval.approve", "approval.reject", "test_runs.record_test_run",
                    "tdd_state.record", "config_cmd.config_set", "human_acts.verify",
                    "human_acts.set_passphrase"):
            mod, name = sym.rsplit(".", 1)
            self.assertTrue(callable(getattr(importlib.import_module("mokata." + mod), name)), sym)


if __name__ == "__main__":
    unittest.main()
