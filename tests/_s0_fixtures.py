"""0.0.31 S0 — the OLD SURFACE (v0.0.30) and the absorbed skills' rule units, as pinned fixtures.

Two fixtures, generated from the tag by this module and committed:

    tests/fixtures/s0_surface_v0.0.30.json   every skill dir, command template and domain id the tag
                                              shipped (the names that must still answer);
    tests/fixtures/s0_absorbed_units.json    every rule-bearing unit of the five skills the merges
                                              absorb, derived by STRUCTURE (never typed per skill).

The tag is PINNED here (`TAG`), never read from `git describe`: tagging the next release must not move
"the old surface" under the tests. Regenerate with

    python tests/_s0_fixtures.py --write      (from the repo root; needs a full clone holding TAG)

and `test_s0_merge_closure` compares the committed fixtures with what the tag gives.

Unit kinds (one per structural element):
  dont      each "Do NOT ..." sentence of the front-matter `when_to_use`
  gate      each distinct `(gate: x)` id, the activation line, each `## Gate` section paragraph
  contract  each bullet under `## Contract`
  rational  each data row of a `## Rationalizations` table
  verify    each `- [ ]` box
  numbered  each numbered list item
  bullet    each other `- ` bullet (References bullets excluded: the files are `ref`)
  table     each data row of any other table
  para      each other body paragraph (blockquotes included)
  ref       each file under the skill's `references/`
A block that appears verbatim in >= 3 SKILL.md files at the tag is shared boilerplate (grounding,
"if this appears stuck", standalone, the claims footnote, banners) and is excluded BY DERIVATION.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import ast
import collections
import json
import os
import re
import subprocess
import sys

TAG = "v0.0.30"
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures")
SURFACE_FILE = os.path.join(FIXTURES, "s0_surface_v0.0.30.json")
UNITS_FILE = os.path.join(FIXTURES, "s0_absorbed_units.json")
LEDGER_FILE = os.path.join(FIXTURES, "s0_merge_ledger.tsv")

#: The merge map (doc 114 MR-1..MR-6): absorbed unit -> (host skill, how it still answers).
#: The closure test asserts the catalog's declared `aliases` / `entry_of` equal this map.
MERGES = {
    "bug": ("debug", "entry_of"),
    "optimize": ("performance", "entry_of"),
    "frontend-perf": ("performance", "alias"),
    "frontend-security": ("security", "alias"),
    "shipping": ("ship", "alias"),
}
#: Per-skill unit counts at the tag. Literals ON PURPOSE: the units file and the ledger come from
#: the same generator, so a derivation that silently shrank would otherwise shrink both together.
UNIT_COUNTS = {"bug": 18, "optimize": 20, "frontend-perf": 41, "frontend-security": 34,
               "shipping": 34}

_ITEM = re.compile(r"^(- |\d+\. |\|)")
_SEP = re.compile(r"^\|[\s:|-]+\|$")
_SKILLS = "src/mokata/skills/"
_COMMANDS = "src/mokata/templates/commands/"


def norm(text):
    """Whitespace-collapsed text: the form a unit is compared in."""
    return re.sub(r"\s+", " ", text or "").strip()


def git(*args, cwd=REPO):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, check=True,
                          env=env, encoding="utf-8").stdout


def blocks(md):
    """(section, block) pairs: a list item / table row is one block with its indented
    continuation; any other run of non-blank lines is one paragraph."""
    body = md.split("\n---", 1)[1] if md.startswith("---") else md
    out, section, cur = [], "", []

    def flush():
        if cur:
            out.append((section, "\n".join(cur).strip()))
            cur.clear()
    for line in body.splitlines():
        if line.startswith("#"):
            flush()
            section = line.lstrip("#").strip()
        elif not line.strip():
            flush()
        elif _ITEM.match(line):
            flush()
            cur.append(line)
        else:
            if cur and _ITEM.match(cur[0]) and not line.startswith(" "):
                flush()
            cur.append(line)
    flush()
    return out


def _ls(tag, prefix):
    return [p for p in git("ls-tree", "-r", "--name-only", tag, prefix).split() if p]


def surface(tag=TAG):
    skills = sorted({p[len(_SKILLS):].split("/")[0] for p in _ls(tag, _SKILLS)
                     if p.endswith("/SKILL.md")})
    commands = sorted(os.path.basename(p)[:-3] for p in _ls(tag, _COMMANDS) if p.endswith(".md"))
    tree = ast.parse(git("show", f"{tag}:src/mokata/domains.py"))
    domains = []
    for node in ast.walk(tree):
        target = getattr(node, "target", None) or (getattr(node, "targets", None) or [None])[0]
        if getattr(target, "id", None) == "DOMAIN_REGISTRY" and isinstance(node.value, ast.Dict):
            domains = [k.value for k in node.value.keys]
    return {"tag": tag, "skills": skills, "commands": commands, "domains": domains}


def units(tag=TAG):
    """Every rule-bearing unit of the absorbed skills at `tag`, in file order."""
    paths = [p for p in _ls(tag, _SKILLS) if p.endswith("/SKILL.md")]
    texts = {p.split("/")[-2]: git("show", f"{tag}:{p}") for p in paths}
    seen = collections.Counter()
    for t in texts.values():
        for b in {norm(b) for _, b in blocks(t)}:
            seen[b] += 1
    shared = {b for b, n in seen.items() if n >= 3}
    out = []
    for name in MERGES:
        md = texts[name]
        n = collections.Counter()

        def add(kind, text):
            n[kind] += 1
            out.append({"id": f"{name}:{kind}:{n[kind]}", "skill": name, "kind": kind,
                        "host": MERGES[name][0], "text": norm(text)})
        fm = md.split("\n---", 1)[0]
        wtu = re.search(r"^when_to_use: (.*)$", fm, re.M)
        for s in re.findall(r"Do NOT[^.]*\.", wtu.group(1) if wtu else ""):
            add("dont", s)
        for g in sorted(set(re.findall(r"\(gate: ([^)…]+)\)", md))):
            add("gate", f"(gate: {g})")
        for sec, b in blocks(md):
            nb = norm(b)
            if not nb or nb in shared or _SEP.match(nb):
                continue
            if b.startswith("⛭") or sec.startswith("Gate"):
                add("gate", b)
            elif sec.startswith("Contract"):
                if b.startswith("- "):
                    add("contract", b)
            elif sec.startswith("Rationalizations") and b.startswith("|"):
                if not re.match(r"^\|\s*(Excuse|Rationalization)\s*\|", b):
                    add("rational", b)
            elif b.startswith("- [ ]"):
                add("verify", b)
            elif re.match(r"^\d+\. ", b):
                add("numbered", b)
            elif b.startswith("- "):
                if not sec.startswith("References"):
                    add("bullet", b)
            elif b.startswith("|"):
                add("table", b)
            else:
                add("para", b)
        for p in _ls(tag, f"{_SKILLS}{name}/references/"):
            add("ref", os.path.basename(p))
    return out


def load_surface():
    with open(SURFACE_FILE, encoding="utf-8") as fh:
        return json.load(fh)


def load_units():
    with open(UNITS_FILE, encoding="utf-8") as fh:
        return json.load(fh)["units"]


def write(tag=TAG):
    os.makedirs(FIXTURES, exist_ok=True)
    for path, data in ((SURFACE_FILE, surface(tag)),
                       (UNITS_FILE, {"tag": tag, "units": units(tag)})):
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
        print(path)


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        write()
    else:
        sys.exit("usage: python tests/_s0_fixtures.py --write")
