"""SPLIT-FAMILY (0.0.32 SPLIT) — the one derivation of which module is a home and which are its siblings.

A split names its home in the sibling's own docstring, in one exact sentence:

    Split out of `<path under src/mokata>` (0.0.32 SPLIT).

Nothing here is typed: the families are READ from the tree. A guard that must know "is this file part
of a split" asks `families()`; a guard that reads a home's source whole asks `family_source(home)`,
which answers the home AND every sibling, so a moved function cannot make the guard read less than it
did before the split.

A sentence that says "Split out of" and does not match the exact form is returned as MALFORMED and the
guard reds on it: a mistyped sentence must not silently drop a module out of its family.

SPDX-License-Identifier: Apache-2.0
"""

from __future__ import annotations

import os
from typing import Dict, List, Tuple

import _support
from mokata.small_route import SPLIT_SENTENCE, split_families

SRC = os.path.join(_support.REPO, "src", "mokata")
SENTENCE = SPLIT_SENTENCE
#: The floor: the four homes this split began with. A guard asserts each is still a derived home, so a
#: mistyped sentence (or a deleted one) can never make the whole family vanish unseen.
HOMES_AT_THE_SPLIT = ("hook_cli.py", "ide/server.py", "mcp/server.py", "mcp/tools_read.py")


def derive() -> Tuple[Dict[str, List[str]], List[str]]:
    """({home: [siblings…]}, [malformed paths]) — read from every module's docstring under src/mokata,
    by THE src-side derivation the small-change route enforces with (`small_route.split_families`):
    the guards and the gate can never disagree about which file is in which family."""
    return split_families(_support.REPO)


def families() -> Dict[str, List[str]]:
    return derive()[0]


def family_paths(home: str) -> List[str]:
    """The home plus its siblings, relative to src/mokata, home first."""
    return [home] + families().get(home, [])


def family_source(home: str) -> str:
    """The whole family's source as one text: what a guard reads when it used to read the home."""
    out = []
    for rel in family_paths(home):
        with open(os.path.join(SRC, *rel.split("/")), encoding="utf-8") as fh:
            out.append(fh.read())
    return "\n".join(out)


def home_of(rel: str) -> str:
    """The home a family member belongs to (a home is its own); "" when `rel` is in no family."""
    for home, sibs in families().items():
        if rel == home or rel in sibs:
            return home
    return ""


def members() -> List[str]:
    """Every family member (homes and siblings), relative to src/mokata."""
    return sorted({h for h in families()} | {s for sibs in families().values() for s in sibs})


def source_of_file(path: str) -> str:
    """The source a guard that reads module file `path` must read: the WHOLE family when `path` is a
    member of one (home or sibling), the file alone when it is not. This is the one door for a guard
    that reads a module by `__file__` or `inspect.getsource(module)` — a sibling is a fraction of the
    file the guard read before the split."""
    ab = os.path.abspath(path)
    pre = SRC + os.sep
    if ab.startswith(pre):
        home = home_of(ab[len(pre):].replace(os.sep, "/"))
        if home:
            return family_source(home)
    with open(ab, encoding="utf-8") as fh:
        return fh.read()
