"""`fixture_root(p)` — the one legal spelling of "this directory is a tree a test built" (0.0.31 M0).

A test that enumerates a directory whose origin the static corpus sweep cannot trace (a helper
parameter, a root a fixture helper returned, a root a server read from its own argv) wraps it here.
The wrap is a RUNTIME claim, checked: it raises when `realpath(p)` is inside this repository, so a
repo root can never be laundered into "a fixture" by naming it one. A repo read goes through the door
(`_support.iter_files` / `_support.corpus_snapshot`), never through this function.

STDLIB-ONLY ON PURPOSE. `_fake_lsp_server.py` and `_mcp_stdio.py` run as their own processes and
must not import `_support` (its PATH scrub, env mutation and audit hook belong to a test process,
not to a fake server). Re-exported by `_support`.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import os

#: This checkout's root, as the containment test sees it (realpath + normcase).
_REPO = os.path.normcase(os.path.realpath(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


class FixtureInsideTheRepo(ValueError):
    """A directory claimed as a fixture is inside the repository: it is a corpus read, not a fixture."""


def inside_repo(path, repo=_REPO):
    """True when `path` (any spelling) resolves inside `repo`. Component-wise, never a string prefix:
    a sibling directory such as `<repo>-scratch` is outside."""
    p = os.path.normcase(os.path.realpath(os.fspath(path)))
    return p == repo or p.startswith(repo.rstrip(os.sep) + os.sep)


def fixture_root(path):
    """Return `path` unchanged when it is outside this repository; raise when it is inside."""
    if inside_repo(path):
        raise FixtureInsideTheRepo(
            "%r is inside the repository, so it is not a fixture: read the repo through the door "
            "(_support.iter_files / corpus_snapshot)." % (os.fspath(path),))
    return path
