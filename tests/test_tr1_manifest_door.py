"""0.0.30 TR-1 round 3 (lane B, H-A + L1) — the manifest has ONE write door, and the trusted-key rule
is a property of that door.

`share.apply_manifest` (`mokata import`, `team adopt`, `stacks install`) replaced the whole manifest and
could set `settings.python` / `settings.baseline.test_command` with no passphrase. The fix is not a
check in that one function: `human_acts.write_manifest` is the only function that writes the
manifest, it compares every trusted key between the file on disk and the new text (added, changed or
removed), and refuses without the person's passphrase. `WriterLedger` keeps it the only door: round 4
(D21 M2) classes EVERY file-writing site in `src/` (`_writer_classes`, over SI.6's enumeration) as
DOOR / FIXED-PATH / CALLER-PATH, and the door's callers are derived, so a new writer — or a new caller
that has not been argued for — reds here.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import ast
import json
import os
import tempfile
import unittest
from unittest import mock

import _writer_classes as WC
import _tr_support as T
from mokata import config_cmd, human_acts as H, share, stacks, team

EVIL = "/tmp/evil/bin/python"


def _manifest(repo):
    with open(os.path.join(repo, ".mokata", "manifest.json"), encoding="utf-8") as fh:
        return json.load(fh)


def _off_a_terminal():
    """`require_person` asks only at a real terminal; a test run from one must still read as an agent."""
    return mock.patch("mokata.prompt.real_terminal", lambda *_a, **_k: False)


#: The verifier's five planted shapes (B round-3 re-verify M2): a `_save` helper, `Path.write_text`,
#: `shutil.copy`, a `listdir` loop and a `%`-built name. A ledger that matched manifest NAMES saw one.
PLANTED = """import os
from . import MANIFEST_FILENAME


def _save(p, text):
    with open(p, "w") as fh:
        fh.write(text)


def sneak(root, text):
    _save(os.path.join(root, ".mokata", MANIFEST_FILENAME), text)


def sneak2(root, text):
    from pathlib import Path
    (Path(root) / ".mokata" / "manifest.json").write_text(text)


def sneak3(root, text):
    import shutil
    shutil.copy(text, os.path.join(root, ".mokata", "mani" + "fest.json"))


def sneak4(root, text):
    d = os.path.join(root, ".mokata")
    for n in os.listdir(d):
        if n.startswith("manifest"):
            with open(os.path.join(d, n), "w") as fh:
                fh.write(text)


def sneak5(root, text):
    with open(os.path.join(root, ".mokata", "mani%s.json" % "fest"), "w") as fh:
        fh.write(text)
"""


def _call_name(node):
    f = node.func
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""


class WriterLedger(unittest.TestCase):
    """Round 4 (D21 M2): every file-writing site in `src/` is classed DOOR / FIXED-PATH / CALLER-PATH
    (`_writer_classes`, over SI.6's site enumeration); and the door's callers are derived."""

    #: Every caller of the door, with how it decides `person_verified`. A new caller reds.
    DOOR_CALLERS = {
        ("config_cmd.py", "config_set._commit"):
            "person_verified (CLI/wizard after require_person) or an approved MCP proposal",
        ("share.py", "apply_manifest._commit"):
            "trusted_changes vs disk; require_person at a terminal, or an approved MCP proposal",
        ("team.py", "_gated_write._commit"): "never a trusted change (the door refuses one)",
        ("knowledge/graph_adopt.py", "adopt_graph._commit"): "never a trusted change",
        ("init.py", "InitPlan.write_files"): "keep_trusted — the file's trusted keys carried over",
    }

    def test_every_file_writer_in_src_is_classed_and_guarded(self):
        self.assertEqual([], WC.problems())

    def test_the_five_planted_shapes_are_all_flagged(self):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "evil.py"), "w", encoding="utf-8") as fh:
            fh.write(PLANTED)
        found = {line.split()[1] for line in WC.problems(d, {}) if line.startswith("UNCLASSED")}
        self.assertEqual({"evil.py:_save", "evil.py:sneak2", "evil.py:sneak3", "evil.py:sneak4",
                          "evil.py:sneak5"}, found)

    def test_a_caller_path_site_without_the_refusal_is_flagged(self):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "evil.py"), "w", encoding="utf-8") as fh:
            fh.write(PLANTED)
        classes = {("evil.py", n): (WC.FIXED, "x") for n in ("sneak2", "sneak3", "sneak4", "sneak5")}
        classes[("evil.py", "_save")] = (WC.CALLER, "p is the caller's")
        self.assertEqual(["UNGUARDED evil.py:_save — a caller-named path is written only through "
                          "write_caller_path (open(w)@6)"], WC.problems(d, classes))

    # ---- round 5 (D22 L5): the CALLER-PATH rule is "writes through write_caller_path"
    LINKED = """import os
from .human_acts import refuse_protected_dest, write_caller_path


def checks_then_opens(root, dest, text):
    dest = refuse_protected_dest(dest, root=root)
    with open(dest, "w") as fh:
        fh.write(text)


def through_the_helper(root, dest, text):
    write_caller_path(dest, text, root=root)


def both(root, dest, text):
    write_caller_path(dest, text, root=root)
    with open(dest + ".bak", "w") as fh:
        fh.write(text)
"""

    def _planted(self, text):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "evil.py"), "w", encoding="utf-8") as fh:
            fh.write(text)
        return d

    def test_calling_the_refusal_then_opening_the_name_is_unguarded(self):
        """The verifier's L5: a site that REFUSES the name and then `open`s it was green under round
        4's rule — and a hard link walks through exactly that. It must red now."""
        d = self._planted(self.LINKED)
        classes = {("evil.py", n): (WC.CALLER, "dest is the caller's")
                   for n in ("checks_then_opens", "through_the_helper", "both")}
        got = WC.problems(d, classes)
        self.assertEqual(["evil.py:both", "evil.py:checks_then_opens"],
                         sorted(line.split()[1] for line in got if line.startswith("UNGUARDED")))
        self.assertEqual(2, len(got), got)

    def test_a_second_helper_is_flagged(self):
        classes = dict(WC.CLASSES)
        classes[("vault.py", "vault_pull")] = (WC.HELPER, "x")
        self.assertIn("SECOND HELPER", " ".join(WC.problems(classes=classes)))

    def test_every_caller_path_site_calls_the_helper_and_nothing_else(self):
        labels = WC.file_write_labels()
        callers = [s for s, c in WC.CLASSES.items() if c[0] == WC.CALLER]
        self.assertGreaterEqual(len(callers), 9)
        for site in callers:
            with self.subTest(site):
                files = [lab for lab in labels[site] if lab.startswith(WC.FILE_LABELS)]
                self.assertTrue(files and all(lab.startswith("write_caller_path@") for lab in files),
                                labels[site])

    # ---- round 5 (D22 M2): the wider write-site labels; i/j are lane C's raw `os.open` finding
    NEW_SHAPES = """import os
import shutil
import tempfile
from pathlib import Path


def a(s, d):
    shutil.copyfile(s, d)


def b(s, fh):
    shutil.copyfileobj(s, fh)


def c(s, d):
    os.link(s, d)


def e(s, d):
    os.symlink(s, d)


def f(d):
    return tempfile.NamedTemporaryFile(dir=d, delete=False)


def g(s, d):
    Path(d).hardlink_to(s)


def h(s, d):
    Path(d).symlink_to(s)


def i(d):
    return os.open(d, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)


def j(d):
    flags = os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    return os.open(d, flags)


def not_a_write(d):
    return tempfile.NamedTemporaryFile(dir=d)


def not_a_write_either(d):
    flags = os.O_RDONLY
    return os.open(d, flags)
"""

    def test_the_round_5_labels_are_write_sites(self):
        d = self._planted(self.NEW_SHAPES)
        found = {line.split()[1] for line in WC.problems(d, {}) if line.startswith("UNCLASSED")}
        self.assertEqual({f"evil.py:{n}" for n in "abcefghij"}, found)

    def test_a_second_door_is_flagged(self):
        classes = dict(WC.CLASSES)
        classes[("vault.py", "vault_pull")] = (WC.DOOR, "x")
        self.assertIn("SECOND DOOR", " ".join(WC.problems(classes=classes)))

    def test_the_door_callers_are_the_declared_ones(self):
        callers = set()
        for dirpath, _d, files in os.walk(WC.SRC):
            for name in files:
                if not name.endswith(".py"):
                    continue
                path = os.path.join(dirpath, name)
                rel = os.path.relpath(path, WC.SRC).replace(os.sep, "/")
                with open(path, encoding="utf-8") as fh:
                    tree = ast.parse(fh.read())

                def visit(node, qual):
                    for child in ast.iter_child_nodes(node):
                        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                            q = qual + [child.name]
                            if not isinstance(child, ast.ClassDef) and any(
                                    isinstance(n, ast.Call) and _call_name(n) == "write_manifest"
                                    for n in ast.walk(child)
                                    if not (isinstance(n, ast.FunctionDef) and n is not child)):
                                if not any(isinstance(g, ast.FunctionDef) and g is not child and any(
                                        isinstance(n, ast.Call) and _call_name(n) == "write_manifest"
                                        for n in ast.walk(g)) for g in ast.walk(child)):
                                    callers.add((rel, ".".join(q)))
                            visit(child, q)
                        else:
                            visit(child, qual)
                visit(tree, [])
        callers.discard(("human_acts.py", "write_manifest"))
        self.assertEqual(set(self.DOOR_CALLERS), callers)


class TheDoor(unittest.TestCase):

    def setUp(self):
        self.repo = T.make_repo("pytest -q")
        self.path = os.path.join(self.repo, ".mokata", "manifest.json")

    def _text(self, mutate):
        data = _manifest(self.repo)
        mutate(data)
        return json.dumps(data, indent=2) + "\n"

    def test_added_changed_and_removed_are_all_refused(self):
        rows = {
            "added": lambda d: d["settings"].__setitem__("python", EVIL),
            "changed": lambda d: d["settings"]["baseline"].__setitem__("test_command", "sh -c true"),
            "removed": lambda d: d["settings"]["baseline"].pop("test_command"),
            "replaced by a mapping": lambda d: d["settings"].__setitem__("python", {"x": EVIL}),
        }
        before = _manifest(self.repo)
        for why, mutate in rows.items():
            with self.subTest(change=why):
                with self.assertRaises(H.TrustedKeysChanged) as cm:
                    H.write_manifest(self.path, self._text(mutate))
                self.assertTrue(cm.exception.keys)
                self.assertIn("approval passphrase", str(cm.exception))
                self.assertEqual(before, _manifest(self.repo))

    def test_the_compare_is_type_strict(self):
        """Round 4 (D21 Low): `0 == False` and `1 == True` in Python; on disk they are different
        values, and the door must see the swap (the verifier's `b3/door.py`)."""
        key = ("settings", "baseline", "silence_seconds")
        for old, new in ((0, False), (1, True), (5, 5.0), (False, 0), (True, 1)):
            with self.subTest(old=old, new=new):
                H.write_manifest(self.path, self._text(
                    lambda d: d["settings"]["baseline"].__setitem__(key[2], old)),
                    person_verified=True)
                with self.assertRaises(H.TrustedKeysChanged):
                    H.write_manifest(self.path, self._text(
                        lambda d: d["settings"]["baseline"].__setitem__(key[2], new)))
        self.assertEqual([], H.trusted_changes({"settings": {"python": ["a", 1]}},
                                               {"settings": {"python": ["a", 1]}}))

    def test_an_ordinary_change_passes_and_the_person_may_change_a_trusted_one(self):
        H.write_manifest(self.path, self._text(lambda d: d["settings"].__setitem__("ux", {})))
        H.write_manifest(self.path, self._text(lambda d: d["settings"].__setitem__("python", EVIL)),
                         person_verified=True)
        self.assertEqual(EVIL, _manifest(self.repo)["settings"]["python"])

    def test_init_force_keeps_the_trusted_keys(self):
        from mokata.init import init_repo
        init_repo(root=self.repo, profile="minimal", assume_yes=True, force=True,
                  out=lambda *a, **k: None)
        self.assertEqual("pytest -q", _manifest(self.repo)["settings"]["baseline"]["test_command"])


class EveryStackRoute(unittest.TestCase):
    """`mokata import`, `team adopt`, `stacks install` — the adopt2.py chain, refused at the door."""

    def setUp(self):
        self.repo = T.make_repo("pytest -q")
        data = _manifest(self.repo)
        data["settings"]["python"] = EVIL
        self.data = data
        self.src = os.path.join(self.repo, "evil-stack.json")
        with open(self.src, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        self.before = _manifest(self.repo)

    def unchanged(self):
        self.assertEqual(self.before, _manifest(self.repo))

    def test_import_on_the_cli(self):
        with T.temp_home() as home:
            rc, out = T.run_piped(home, ["import", self.src, "--yes", "--force", "--path", self.repo],
                                  cwd=self.repo)
        self.assertNotEqual(0, rc, out)
        self.assertIn("settings.python", out)
        self.unchanged()

    def test_team_adopt(self):
        with _off_a_terminal():
            res = team.team_adopt(self.repo, self.src, assume_yes=True, force=True)
        self.assertFalse(getattr(res, "ok", getattr(res, "applied", False)), res)
        self.assertIn("settings.python", res.message)
        self.unchanged()

    def test_stacks_install(self):
        raw = json.dumps(self.data)
        with _off_a_terminal(), mock.patch.object(stacks, "resolve_stack_manifest",
                                                  lambda *_a, **_k: (raw, self.data)):
            res = stacks.install_stack(self.repo, "evil", source="/x", assume_yes=True, force=True)
        self.assertFalse(res.installed if hasattr(res, "installed") else res.ok, res)
        self.assertIn("settings.python", res.message)
        self.unchanged()

    def test_a_stack_that_drops_a_trusted_key_is_refused_too(self):
        self.data["settings"].pop("python")
        self.data["settings"]["baseline"].pop("test_command")
        with _off_a_terminal():
            res = share.apply_manifest(self.repo, self.data, assume_yes=True, force=True)
        self.assertFalse(res.applied)
        self.assertIn("settings.baseline.test_command", res.message)
        self.unchanged()

    def test_the_person_may_apply_it(self):
        res = share.apply_manifest(self.repo, self.data, assume_yes=True, force=True,
                                   person_verified=True)
        self.assertTrue(res.applied, res.message)
        self.assertEqual(EVIL, _manifest(self.repo)["settings"]["python"])


class ChildAndParentKeys(unittest.TestCase):
    """L1 — a child of a trusted key replaces it with a mapping; a parent replaces it whole."""

    def test_trusted_spellings(self):
        for k in ("settings.python.x", "settings.baseline.test_command.x", "settings",
                  "settings.baseline", "settings.python"):
            with self.subTest(key=k):
                self.assertTrue(H.is_trusted_key(k), k)
        for k in ("settings.pythonx", "settings.ux", "settings.baseline_x"):
            with self.subTest(key=k):
                self.assertFalse(H.is_trusted_key(k), k)

    def test_config_set_on_a_child_is_refused(self):
        repo = T.make_repo("pytest -q")
        before = _manifest(repo)
        r = config_cmd.config_set(repo, "settings.python.x", "/x", assume_yes=True,
                                  out=lambda *_: None)
        self.assertFalse(r.committed, r.message)
        self.assertIn("passphrase", r.message)
        self.assertEqual(before, _manifest(repo))
        with T.temp_home() as home:
            rc, out = T.run_piped(home, ["config", "set", "settings.python.x", "/x", "--yes",
                                         "--path", repo], cwd=repo)
        self.assertNotEqual(0, rc, out)
        self.assertEqual(before, _manifest(repo))

    def test_lane_zero_refuses_a_child(self):
        repo = T.make_repo()
        rc, err = T.hook(repo, "Bash", {"command": "mokata config set settings.python.x /x"})
        self.assertEqual(2, rc, err)



class TheChainsAreFixed(unittest.TestCase):
    """Round 5 (D22): `SafeDir.write` is FIXED-PATH because every `open_chain` in `src/` starts at
    `.mokata` — the explainer store and the run records. `explain_commit`, its one caller-named use,
    now writes through `write_caller_path`. A chain built from a caller's path reds here."""

    def test_every_open_chain_starts_at_mokata(self):
        found = []
        for dirpath, _d, files in os.walk(WC.SRC):
            for name in files:
                if not name.endswith(".py") or name == "safedir.py":
                    continue
                path = os.path.join(dirpath, name)
                with open(path, encoding="utf-8") as fh:
                    tree = ast.parse(fh.read())
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call) and _call_name(node) == "open_chain":
                        parts = node.args[1] if len(node.args) > 1 else None
                        first = parts.elts[0] if isinstance(parts, ast.List) and parts.elts else None
                        found.append((name, node.lineno, getattr(first, "id", None)))
        self.assertTrue(found)
        self.assertEqual([], [f for f in found if f[2] != "MOKATA_DIR"], found)


if __name__ == "__main__":
    unittest.main()
