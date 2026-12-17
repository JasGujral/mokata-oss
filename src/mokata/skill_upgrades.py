"""0.0.31 S1 — a skills upgrade is ONE footprint, so its removal is one revert.

An upgrade (SK-n or U-name) lands as a single commit carrying the trailer `Upgrade: <id>`. Its text
is a reference file whose front matter names it — `upgrade`, `host` (comma-separated skill ids),
`nearest`, `why_not`, `load_when` — under `skills/<host>/references/` or `skills/_shared/`. A host
never types its upgrade references: the rendered SKILL.md lists them FROM THESE HEADERS
(:func:`listing_lines`), so reverting the commit (and regenerating) removes the listing too.

A prose upgrade (one named constant in `skills.py`, no reference file) is found by the same id in
`UPGRADE_CONSTANTS` there; its trigger corpus and gain tasks follow the same rule.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import os
from typing import Dict, List, Optional, Tuple

from .repo_paths import name_of

#: Every upgrade reference's front matter carries exactly these keys (cell 9).
UPGRADE_KEYS = ("upgrade", "host", "nearest", "why_not", "load_when")
SHARED_DIR = "_shared"


def front_matter(text: str) -> Dict[str, str]:
    """`key: value` lines between a leading `---` pair (no YAML dependency, one line per key)."""
    if not text.startswith("---\n"):
        return {}
    head = text[4:].split("\n---", 1)[0]
    out: Dict[str, str] = {}
    for line in head.splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip() and not key.startswith((" ", "\t")):
            out[key.strip()] = value.strip()
    return out


def hosts_of(meta: Dict[str, str]) -> List[str]:
    return [h.strip() for h in meta.get("host", "").split(",") if h.strip()]


def _skills_dir(skills_dir: Optional[str]) -> str:
    if skills_dir is not None:
        return skills_dir
    from . import package_data_root
    return str(package_data_root() / "skills")


def upgrade_files(skills_dir: Optional[str] = None) -> List[Tuple[str, Dict[str, str]]]:
    """(path relative to the skills dir, front matter) for every upgrade reference, sorted."""
    root = _skills_dir(skills_dir)
    found: List[Tuple[str, Dict[str, str]]] = []
    if not os.path.isdir(root):
        return found
    for name in sorted(os.listdir(root)):
        sub = os.path.join(root, name) if name == SHARED_DIR else os.path.join(root, name,
                                                                               "references")
        if not os.path.isdir(sub):
            continue
        for fn in sorted(os.listdir(sub)):
            if not fn.endswith(".md"):
                continue
            with open(os.path.join(sub, fn), encoding="utf-8") as fh:
                meta = front_matter(fh.read())
            if meta.get("upgrade"):
                found.append((name_of(os.path.join(sub, fn), root), meta))
    return found


def for_host(skill: str, skills_dir: Optional[str] = None) -> List[Tuple[str, Dict[str, str]]]:
    """The upgrade references `skill` lists, as (path relative to the HOST dir, front matter)."""
    out = []
    for rel, meta in upgrade_files(skills_dir):
        if skill in hosts_of(meta):
            mine = rel[len(skill) + 1:] if rel.startswith(skill + "/") else "../" + rel
            out.append((mine, meta))
    return out


def listing_lines(skill: str, skills_dir: Optional[str] = None) -> List[str]:
    """The rendered reference lines for `skill`'s upgrades — one per reference, from its header."""
    return [f"- `{rel}` — load when {meta.get('load_when', '').rstrip('.')}."
            for rel, meta in for_host(skill, skills_dir)]


__all__ = ["UPGRADE_KEYS", "front_matter", "hosts_of", "upgrade_files", "for_host",
           "listing_lines"]
