"""0.0.31 SX-5 (= SK-Q3 = RT-6) — skills load in layers.

  cell 7   no paragraph over 80 words appears verbatim in two shipped skill bodies (derived over
           every `skills/*/SKILL.md`, never a list of known repeats); each body is <= 500 lines
           and <= its recorded word ceiling (shrink-only); `_shared/grounding.md` is the one
           copy of `GROUNDING_DISCIPLINE` (byte-checked, <= 600 words); every reference a body
           names exists and every reference file is named by its body;
  cell 8   setup over an install holding the 30 v0.0.30 skill dirs leaves the 25 skills and
           `_shared/`; unsetup removes `_shared/` too (it carries the mokata marker).
"""
import json
import os
import re
import tempfile
import unittest

import _support
import _s0_fixtures as FX
from mokata import package_data_root
from mokata import skills as SK
from mokata.agent_skills import SKILL_MARKER, render_shared_layers, SHARED_DIR
from mokata.harness_apply import apply_unsetup, plan_unsetup, setup_harness

PKG = str(package_data_root())
SKILLS = os.path.join(PKG, "skills")
CEILING_FILE = os.path.join(_support.REPO, "evals", "skill_triggers", "body_ceiling.json")
PARA_MAX_WORDS = 80
BODY_MAX_LINES = 500
GROUNDING_MAX_WORDS = 600
CORE_MAX_WORDS = 60
#: A ceiling may sit at most this far above the body it bounds: a ceiling is a measurement.
CEILING_SLACK = 200


def _bodies():
    out = {}
    for name in _support.listdir(SKILLS, _support.SHIPS):
        p = os.path.join(SKILLS, name, "SKILL.md")
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as fh:
                out[name] = fh.read()
    return out


def paragraphs(md):
    body = md.split("\n---", 1)[1] if md.startswith("---") else md
    return [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", body) if p.strip()]


def repeated_paragraphs(bodies, max_words=PARA_MAX_WORDS):
    """{paragraph: [skills]} for every paragraph over `max_words` in >= 2 bodies."""
    seen = {}
    for name, md in bodies.items():
        for p in set(paragraphs(md)):
            if len(p.split()) > max_words:
                seen.setdefault(p, []).append(name)
    return {p: sorted(n) for p, n in seen.items() if len(n) >= 2}


def words(md):
    return len(md.split())


class Cell7_SharedTextLivesOnce(unittest.TestCase):

    def test_no_long_paragraph_repeats_across_bodies(self):
        rep = repeated_paragraphs(_bodies())
        self.assertEqual({}, {p[:80]: n for p, n in rep.items()})

    def test_the_derivation_catches_a_pasted_paragraph(self):
        bodies = _bodies()
        bodies["develop"] += "\n\n" + SK.FIX_BREAKER_CLAUSE.strip() + "\n"
        bodies["debug"] += "\n\n" + SK.FIX_BREAKER_CLAUSE.strip() + "\n"
        self.assertTrue(repeated_paragraphs(bodies))

    def test_bodies_fit_their_line_and_word_ceilings(self):
        with open(CEILING_FILE, encoding="utf-8") as fh:
            ceiling = json.load(fh)["words"]
        bodies = _bodies()
        self.assertEqual(sorted(bodies), sorted(ceiling), "one ceiling per shipped skill")
        for name, md in bodies.items():
            with self.subTest(skill=name):
                self.assertLessEqual(md.count("\n"), BODY_MAX_LINES)
                self.assertLessEqual(words(md), ceiling[name])
                self.assertLessEqual(ceiling[name] - words(md), CEILING_SLACK,
                                     "a ceiling is a measurement: re-record it down")

    def test_grounding_md_is_the_one_copy(self):
        with open(os.path.join(SKILLS, SHARED_DIR, "grounding.md"), encoding="utf-8") as fh:
            shipped = fh.read()
        self.assertEqual(render_shared_layers()["grounding.md"], shipped)
        self.assertIn(SK.GROUNDING_DISCIPLINE, shipped)
        self.assertIn(SKILL_MARKER, shipped)
        self.assertLessEqual(words(SK.GROUNDING_DISCIPLINE), GROUNDING_MAX_WORDS)

    def test_every_shared_layer_is_generated(self):
        rendered = render_shared_layers()
        on_disk = _support.listdir(os.path.join(SKILLS, SHARED_DIR), _support.SHIPS)
        self.assertEqual(sorted(rendered), on_disk)
        for f, text in rendered.items():
            with open(os.path.join(SKILLS, SHARED_DIR, f), encoding="utf-8") as fh:
                self.assertEqual(text, fh.read(), f)

    def test_the_core_is_short_and_points_at_the_layer(self):
        self.assertLessEqual(words(SK.GROUNDING_CORE.split("Read `")[0]), CORE_MAX_WORDS)
        self.assertIn("../_shared/grounding.md", SK.GROUNDING_CORE)

    def test_grounded_bodies_carry_the_core_not_the_paragraph(self):
        for name, md in _bodies().items():
            with self.subTest(skill=name):
                self.assertNotIn(SK.GROUNDING_DISCIPLINE, md)

    def test_typed_slash_commands_carry_the_core_literally(self):
        cmd = SK.command_markdown(SK.SKILLS["debug"])
        self.assertIn(SK.GROUNDING_CORE, cmd)
        self.assertNotIn(SK.GROUNDING_MARKER, cmd)

    def test_every_named_reference_exists_and_every_reference_is_named(self):
        for name, md in _bodies().items():
            refs_dir = os.path.join(SKILLS, name, "references")
            named = set(re.findall(r"references/([A-Za-z0-9_.-]+\.md)", md))
            have = set(_support.listdir(refs_dir, _support.SHIPS)) if os.path.isdir(refs_dir) else set()
            with self.subTest(skill=name):
                self.assertEqual(set(), named - have, "named but missing")
                self.assertEqual(set(), have - named, "present but never named")


def _plant_old_install(skills_dir):
    for name in FX.load_surface()["skills"]:
        os.makedirs(os.path.join(skills_dir, name), exist_ok=True)
        with open(os.path.join(skills_dir, name, "SKILL.md"), "w", encoding="utf-8") as fh:
            fh.write(f"---\nname: {name}\n---\n\n> {SKILL_MARKER} old\n")


class Cell8_SetupSyncsTheLayers(unittest.TestCase):

    def test_setup_over_the_old_thirty_leaves_twenty_five_and_the_shared_layer(self):
        with tempfile.TemporaryDirectory() as d:
            sk = os.path.join(d, ".claude", "skills")
            _plant_old_install(sk)
            setup_harness("claude", root=d, scope="project", profile="standard",
                          assume_yes=True, home=d, out=lambda _: None)
            dirs = sorted(n for n in os.listdir(sk) if os.path.isfile(os.path.join(sk, n, "SKILL.md")))
            self.assertEqual(25, len(dirs), dirs)
            for gone in FX.MERGES:
                self.assertFalse(os.path.exists(os.path.join(sk, gone)), gone)
            self.assertEqual(sorted(render_shared_layers()),
                             sorted(os.listdir(os.path.join(sk, SHARED_DIR))))

    def test_update_knows_the_shared_layer_is_vendored(self):
        """`mokata update` / doctor read `vendored_files` to say whether an install drifted; a shared
        layer absent from that list is a file nobody would ever notice went missing."""
        from pathlib import Path
        from mokata.harness_apply import vendored_drift, vendored_files
        from mokata.harness_setup import resolve_targets
        with tempfile.TemporaryDirectory() as d:
            t = resolve_targets("project", d, d, "claude")
            want = {t.skills_dir / SHARED_DIR / n for n in ("grounding.md", "three-fixes.md",
                                                             "verify-done.md")}
            self.assertLessEqual(want, set(vendored_files("claude", t)))
            setup_harness("claude", root=d, scope="project", profile="standard",
                          assume_yes=True, home=d, out=lambda _: None)
            proj = {r["scope"]: r for r in vendored_drift(d, home=d)}["project"]
            self.assertEqual("match", proj.get("summary"), proj)
            os.remove(Path(t.skills_dir, SHARED_DIR, "grounding.md"))
            proj = {r["scope"]: r for r in vendored_drift(d, home=d)}["project"]
            self.assertTrue(proj["drift"], proj)
            self.assertEqual(1, proj["missing"], proj)

    def test_unsetup_removes_the_shared_layer(self):
        with tempfile.TemporaryDirectory() as d:
            setup_harness("claude", root=d, scope="project", profile="standard",
                          assume_yes=True, home=d, out=lambda _: None)
            apply_unsetup(plan_unsetup("claude", root=d, scope="project"))
            self.assertFalse(os.path.exists(os.path.join(d, ".claude", "skills")))

    def test_unsetup_keeps_a_users_file_in_shared(self):
        with tempfile.TemporaryDirectory() as d:
            setup_harness("claude", root=d, scope="project", profile="standard",
                          assume_yes=True, home=d, out=lambda _: None)
            mine = os.path.join(d, ".claude", "skills", SHARED_DIR, "mine.md")
            with open(mine, "w", encoding="utf-8") as fh:
                fh.write("my own notes\n")
            apply_unsetup(plan_unsetup("claude", root=d, scope="project"))
            self.assertTrue(os.path.isfile(mine), "a file without the mokata marker is the user's")


if __name__ == "__main__":
    unittest.main()
