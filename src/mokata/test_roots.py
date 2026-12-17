"""The ONE answer to "which directories hold this repo's tests" (0.0.31 X1, R-SX6 H1).

`settings.small_route.test_roots` is a list of LITERAL repo-relative directories. Unset, the answer is
`["tests"]` when `tests/` is a tracked top-level directory (at the commit the caller names), else none:
then tests count like every other file. Never a name pattern: `gate_hook.is_test_path` classes four
`src/` modules as tests by their names (`GATE-TEST-PATH-NAME-PATTERN`, doc 84), and a measure that
trusted it would not count them.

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


def under(path: str, roots: Tuple[str, ...]) -> bool:
    """Is the posix repo-relative `path` (as git reports it, never re-normalised: a file literally
    named `tests\\x.py` at the repo root is NOT under `tests`) inside one of `roots`?"""
    return any(path == r or path.startswith(r + "/") for r in roots)
