"""T3b (0.0.31 H3, F4): routing keys live at their SOURCE and every rendered file carries exactly
those keys — both directions.

  `Skill` fields (`skills.py`)       -> the generated command template (`command_markdown`)
  a command template's front matter  -> the curated SKILL.md (`render_skill_md`)

A key in a rendered file the source does not declare (a hand-added `aliases:` in a curated
SKILL.md) reds, and so does a source key the renderer drops.
"""
import unittest
from pathlib import Path

import _support
from mokata import agent_skills as AS
from mokata.catalog import ROUTING_KEYS
from mokata.skills import _SKILLS, command_markdown, routing_lines

PKG = Path(_support.REPO) / "src" / "mokata"
TEMPLATES = PKG / "templates" / "commands"


def keys_of(md: str) -> dict:
    """The routing keys in one rendered file's front matter."""
    fm = AS.parse_frontmatter(md)
    return {k: fm[k].strip() for k in ROUTING_KEYS if fm.get(k)}


def skill_keys(skill) -> dict:
    return {ln.split(":", 1)[0]: ln.split(":", 1)[1].strip()
            for ln in routing_lines(skill).splitlines() if ln}


def mismatches(pairs):
    """[(where, source keys, rendered keys)] for every pair that differs."""
    return [(w, s, r) for w, s, r in pairs if s != r]


def _generated_template_pairs(read):
    for s in _SKILLS:
        if s.hand_authored_template is None:
            rel = f"templates/commands/{s.name}.md"
            yield rel, skill_keys(s), keys_of(read(rel))


def _skill_md_pairs(read, render=AS.render_skill_md):
    for name in AS.CURATED_SKILLS:
        src = AS.load_skill_source(name, TEMPLATES)
        want = {k: v.strip() for k, v in src.routing}
        yield f"skills/{name}/SKILL.md (committed)", want, keys_of(read(f"skills/{name}/SKILL.md"))
        yield f"skills/{name}/SKILL.md (rendered)", want, keys_of(render(src))


def _read(rel):
    return (PKG / rel).read_text(encoding="utf-8")


class RoutingKeysAtSource(unittest.TestCase):
    def test_generated_templates_carry_exactly_the_skill_keys(self):
        self.assertEqual([], mismatches(_generated_template_pairs(_read)))

    def test_curated_skill_md_carry_exactly_the_template_keys(self):
        self.assertEqual([], mismatches(_skill_md_pairs(_read)))

    def test_the_generator_renders_what_the_skill_declares(self):
        for s in _SKILLS:
            if s.hand_authored_template is None:
                with self.subTest(skill=s.name):
                    self.assertEqual(skill_keys(s), keys_of(command_markdown(s)))

    def test_every_curated_skill_declares_a_group(self):
        for name in AS.CURATED_SKILLS:
            with self.subTest(skill=name):
                self.assertIn("group", dict(AS.load_skill_source(name, TEMPLATES).routing))


class ThePlantedCases(unittest.TestCase):
    def test_an_alias_hand_added_to_a_curated_skill_md_reds(self):
        def read(rel):
            text = _read(rel)
            if rel == "skills/review/SKILL.md":     # ship declares `aliases` since 0.0.31 S0-5
                text = text.replace("\ngroup: ", "\naliases: land\ngroup: ", 1)
            return text
        bad = mismatches(_skill_md_pairs(read))
        self.assertEqual(["skills/review/SKILL.md (committed)"], [w for w, _s, _r in bad])

    def test_a_renderer_that_drops_group_reds(self):
        import dataclasses

        def dropping(src):
            return AS.render_skill_md(dataclasses.replace(
                src, routing=tuple(kv for kv in src.routing if kv[0] != "group")))
        bad = mismatches(_skill_md_pairs(_read, render=dropping))
        self.assertTrue(bad)
        self.assertTrue(all(w.endswith("(rendered)") for w, _s, _r in bad))


if __name__ == "__main__":
    unittest.main()
