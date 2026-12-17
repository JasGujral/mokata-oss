"""T1–T3 (0.0.31 H3, SX-1): ONE catalog of every unit, generated from the routing keys at their
source, never hand-edited.

T1  the committed catalog (and every file it generates) equals a fresh build, byte for byte;
T2  every top-level CLI command is a unit with a group in the nine (a bypass of `add_command` reds);
T3  every routable unit has routing text and a group; twins agree; an alias never collides with a
    live name; a CLI twin never carries the twin's routing text.
"""
import argparse
import os
import shutil
import tempfile
import unittest
from pathlib import Path

import _support
from mokata import catalog
from mokata.cli import build_parser
from mokata.cli_commands._common import add_command

PKG = Path(_support.REPO) / "src" / "mokata"


def _subparsers(parser):
    for a in parser._actions:
        if isinstance(a, argparse._SubParsersAction):
            return a
    raise AssertionError("no subcommands")


def _pkg_copy(tc):
    """A scratch copy of the routing sources (skills + command templates) a test may break."""
    d = Path(tempfile.mkdtemp(prefix="h3-cat-"))
    tc.addCleanup(shutil.rmtree, d, True)
    for sub in ("skills", "templates/commands"):
        for rel, ab in _support.iter_files(str(PKG / sub), corpus=_support.SHIPS):
            (d / sub / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ab, d / sub / rel)
    return d


def _set_fm(path: Path, key: str, value):
    """Set (value) or drop (None) one front-matter key of a .md file."""
    text = path.read_text(encoding="utf-8")
    head, sep, body = text[4:].partition("\n---\n")
    lines = [ln for ln in head.split("\n") if not ln.startswith(key + ":")]
    if value is not None:
        lines.append(f"{key}: {value}")
    path.write_text("---\n" + "\n".join(lines) + sep + body, encoding="utf-8")


class T1_TheCatalogIsGenerated(unittest.TestCase):
    def test_every_generated_file_is_current(self):
        self.assertEqual([], catalog.check(_support.REPO),
                         "regenerate: PYTHONPATH=src python -m mokata.catalog --write")

    def test_an_edited_help_string_stales_the_catalog(self):
        real = catalog.cli_declarations

        def edited(parser=None):
            decl = dict(real(parser))
            decl["status"] = dict(decl["status"], help=decl["status"]["help"] + " (edited)")
            return decl
        cat = catalog.build(_support.REPO, pkg=PKG)
        with unittest.mock.patch.object(catalog, "cli_declarations", edited):
            moved = catalog.build(_support.REPO, pkg=PKG)
        self.assertNotEqual(catalog.render(cat), catalog.render(moved))

    def test_the_packaged_catalog_is_the_committed_one(self):
        cat = catalog.load()
        self.assertEqual(cat["schema"], catalog.SCHEMA)
        self.assertEqual(list(cat["start_here"]), list(catalog.START_HERE))
        self.assertEqual(list(cat["groups"]), list(catalog.GROUPS))


class T2_EveryCommandIsAUnit(unittest.TestCase):
    def test_every_top_level_command_has_a_group_in_the_nine(self):
        cat = catalog.load()
        for name in _subparsers(build_parser()).choices:
            with self.subTest(command=name):
                self.assertIn(name, cat["units"])
                self.assertIn(cat["units"][name]["group"], catalog.GROUPS)

    def test_a_command_that_bypasses_add_command_reds(self):
        parser = build_parser()
        _subparsers(parser).add_parser("zz", help="a planted command")
        with self.assertRaises(catalog.CatalogError) as cm:
            catalog.build(None, parser=parser, pkg=PKG)
        self.assertIn("zz: top-level CLI command registered without add_command", str(cm.exception))

    def test_add_command_without_a_group_cannot_be_written(self):
        sub = argparse.ArgumentParser().add_subparsers()
        with self.assertRaises(TypeError):
            add_command(sub, "zz", help="no group")      # group is keyword-only and required


class T3_RoutingKeysAreWhole(unittest.TestCase):
    def test_every_routable_unit_has_text_and_a_group(self):
        for name, u in catalog.load()["units"].items():
            if u["routable"]:
                with self.subTest(unit=name):
                    self.assertTrue(u["for"].strip())
                    self.assertIn(u["group"], catalog.GROUPS)

    def test_a_skill_md_without_a_group_reds(self):
        pkg = _pkg_copy(self)
        _set_fm(pkg / "skills" / "git" / "SKILL.md", "group", None)
        with self.assertRaises(catalog.CatalogError) as cm:
            catalog.build(None, pkg=pkg)
        self.assertIn("git: skills/git/SKILL.md declares no group", str(cm.exception))

    def test_twins_that_disagree_red(self):
        pkg = _pkg_copy(self)
        _set_fm(pkg / "templates" / "commands" / "brainstorm.md", "group", "status")
        with self.assertRaises(catalog.CatalogError) as cm:
            catalog.build(None, pkg=pkg)
        self.assertIn("brainstorm: twins disagree on group", str(cm.exception))

    def test_an_alias_equal_to_a_live_name_reds(self):
        pkg = _pkg_copy(self)
        _set_fm(pkg / "skills" / "git" / "SKILL.md", "aliases", "status")
        with self.assertRaises(catalog.CatalogError) as cm:
            catalog.build(None, pkg=pkg)
        self.assertIn("alias 'status' collides with a live name", str(cm.exception))

    def test_a_cli_twin_passing_engage_reds(self):
        real = catalog.cli_declarations

        def twin_engages(parser=None):
            decl = dict(real(parser))
            decl["doctor"] = dict(decl["doctor"], engage="Engage when planted")
            return decl
        with unittest.mock.patch.object(catalog, "cli_declarations", twin_engages):
            with self.assertRaises(catalog.CatalogError) as cm:
                catalog.build(None, pkg=PKG)
        self.assertIn("doctor: CLI twin passes engage/not_", str(cm.exception))

    def test_resolve_answers_every_spelling(self):
        cat = catalog.load()
        self.assertEqual(catalog.resolve("/mokata:review", cat), "review")
        self.assertEqual(catalog.resolve("mokata status", cat), "status")
        self.assertEqual(catalog.resolve("spec_show", cat), "spec-show")
        self.assertIsNone(catalog.resolve("no-such-unit", cat))


import unittest.mock  # noqa: E402  (after the classes: only the patches above use it)

if __name__ == "__main__":
    unittest.main()
