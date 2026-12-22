"""The ONE answer to "which directories hold this repo's tests" (0.0.31 X1, R-SX6 H1).

`settings.small_route.test_roots` is a list of LITERAL repo-relative directories. Unset, the answer is
`["tests"]` when `tests/` is a tracked top-level directory (at the commit the caller names), else none:
then tests count like every other file. Never a name pattern: `gate_hook.is_test_path` classes four
`src/` modules as tests by their names (`GATE-TEST-PATH-NAME-PATTERN`, doc 84), and a measure that
trusted it would not count them.

0.0.32 G1: the write GATE asks the same question through `is_test_file`.

A gate reads this key, so it is human-only to write (`human_acts.GATE_TRUSTED_KEYS`, derived from the
readers; `tests/test_tr1_trusted_keys_derived.READERS` names this module).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import os
from typing import Callable, Optional, Tuple

from .errors import MokataError
from .repo_paths import as_name

#: The manifest section and key, under `settings`.
SETTINGS_SECTION = "small_route"
TEST_ROOTS_KEY = "small_route.test_roots"
DEFAULT_ROOT = "tests"
_GLOB = set("*?[]")


class TestRootsInvalid(MokataError, ValueError):
    """`settings.small_route.test_roots` is not a list of literal repo-relative directories."""

    __test__ = False


def configured(root: str) -> Optional[Tuple[str, ...]]:
    """The configured roots (normalised, posix), or None when the key is unset. Raises
    `TestRootsInvalid` on a value that is not a list of literal relative directories."""
    from .manifest import Manifest, ManifestError
    path = os.path.join(root, ".mokata", "manifest.json")
    try:
        man = Manifest.load(path)
    except ManifestError:
        return None
    section = man.setting(SETTINGS_SECTION, {})
    raw = section.get("test_roots") if isinstance(section, dict) else None
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise TestRootsInvalid(f"settings.{TEST_ROOTS_KEY} must be a list of directories")
    out = []
    for item in raw:
        out.append(_literal_dir(item))
    return tuple(out)


def _literal_dir(item: object) -> str:
    if not isinstance(item, str) or not item.strip():
        raise TestRootsInvalid(f"settings.{TEST_ROOTS_KEY}: {item!r} is not a directory name")
    p = str(as_name(item.strip())).strip("/")
    parts = p.split("/")
    if (os.path.isabs(item) or any(c in _GLOB for c in p) or any(x in ("", ".", "..") for x in parts)
            or ":" in parts[0]):
        raise TestRootsInvalid(f"settings.{TEST_ROOTS_KEY}: {item!r} must be a literal "
                               "repo-relative directory (no glob, no `..`, not absolute)")
    return p


def test_roots(root: str, has_tracked_dir: Callable[[str], bool]) -> Tuple[str, ...]:
    """The test roots for the repo at `root`. `has_tracked_dir(name)` answers whether `name` is a
    tracked top-level directory at the caller's commit (the caller owns git)."""
    conf = configured(root)
    if conf is not None:
        return conf
    return (DEFAULT_ROOT,) if has_tracked_dir(DEFAULT_ROOT) else ()


#: JS/TS: jest and vitest collect `*.test.*`, `*.spec.*` and `__tests__/` beside the code by default.
_COLOCATED_JS = frozenset({".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"})


def is_test_file(root: str, path: str) -> bool:
    """0.0.32 G1 — THE gate's answer to "is `path` a test file" (`GATE-TEST-PATH-NAME-PATTERN`).

    `path` (absolute, or relative to `root`) is judged in the working tree that holds it (the nearest
    ancestor with a `.git` entry, so a linked worktree's file is judged in its own tree) against the
    roots `settings.small_route.test_roots` names in the mokata root's manifest, else `tests` when
    that directory exists in that tree. Under a root: a test. Outside every root: a test only in a
    form a runner collects beside the code (`colocated_form`). No root at all: the runners' default
    name forms, because then the runner collects beside the code. The gate reads the WORKING tree,
    never git: it runs on every native write. Pure; never raises."""
    if not path:
        return False
    from .gate_hook import is_test_path          # the runners' default name forms
    try:
        tree, rel = _tree_rel(root, path)
    except (OSError, ValueError):                # a path no OS call can resolve: its name decides
        return is_test_path(path)
    if rel is None:
        return is_test_path(path)
    try:
        roots = test_roots(root, lambda name: os.path.isdir(os.path.join(tree, name)))
    except TestRootsInvalid:
        return is_test_path(rel)                 # an invalid declaration declares nothing
    if not roots:
        return is_test_path(rel)
    low = rel.lower()                            # the old classifier lowercased: so does the root match
    if any(low == r.lower() or low.startswith(r.lower() + "/") for r in roots):
        return True
    return colocated_form(rel)


def colocated_form(rel: str) -> bool:
    """A form a language's runner collects BESIDE the code: Go `*_test.go` (the go tool's own rule:
    never compiled into the package) and JS/TS `*.test.*`, `*.spec.*`, `__tests__/`."""
    parts = [p for p in rel.split("/") if p]
    if not parts:
        return False
    stem, ext = os.path.splitext(parts[-1].lower())
    if ext == ".go":
        return stem.endswith("_test")
    if ext in _COLOCATED_JS:
        return (stem.endswith((".test", ".spec"))
                or any(p.lower() == "__tests__" for p in parts[:-1]))
    return False


def _tree_rel(root: str, path: str) -> Tuple[str, Optional[str]]:
    """(the working tree holding `path`, `path` relative to it, posix) — the relative path is None
    when `path` lies outside that tree. The tree is the nearest ancestor of `path` with a `.git`
    entry, unless that ancestor sits strictly above `root` (a mokata root below its git top): then
    `root` is the tree. Both sides are `realpath`ed, so `/tmp/x` and `/private/tmp/x` are one place."""
    real_root = os.path.realpath(root or ".")
    p = path if os.path.isabs(path) else os.path.join(real_root, str(as_name(path)))
    p = os.path.realpath(p)
    from .fs_identity import require_inside, same_entry   # THE containment door (C2)
    tree = real_root
    d = os.path.dirname(p)
    while True:
        if os.path.lexists(os.path.join(d, ".git")):
            if same_entry(d, real_root) or not require_inside(real_root, d):
                tree = d                 # the path's own tree, unless the mokata root sits below it
            break
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    if not require_inside(p, tree):
        return tree, None
    from .repo_paths import name_of
    return tree, str(name_of(p, tree))


def under(path: str, roots: Tuple[str, ...]) -> bool:
    """Is the posix repo-relative `path` (as git reports it, never re-normalised: a file literally
    named `tests\\x.py` at the repo root is NOT under `tests`) inside one of `roots`?"""
    return any(path == r or path.startswith(r + "/") for r in roots)
