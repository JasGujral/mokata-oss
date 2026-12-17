"""0.0.30 F7 (IDE-READS-NOT-CONTAINED) — every IDE read of a repository file goes through the contained
opener (`ide.diffs.open_contained`), rows 28 and 29.

Business rules — what must be true for the person:
  * Thirteen IDE routes read repository files (R1-R13: a usage's graph node, its snippets, the lines
    a Copy with Context sends, the key state above a selection, the outline, the fallback definitions,
    the floor search, the meaning index, the text a language server is sent, call-hierarchy lines, a
    snapshot, mokata's own command files, a saved plan). For EACH of them, a file in the repo that is
    a link out of the repository, a hard link to mokata's server record or to `.git/config`, or a file
    swapped for a link after the decision to read it, is never read: its bytes reach nothing.
  * The same route DOES read a plain file holding the same bytes (each row's control), so no route
    passes by reading nothing.
  * A walk over the whole tree (the floor search, the meaning index) takes ONE pin, not one per file —
    over a generated 68,000-file tree.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import time
import unittest
from unittest import mock

import _support  # noqa: F401

from mokata import fs_identity as FI
from mokata.plugin_runtime import MOKATA_COMMAND_MARK

MARK = "leakedmarkerfn"
#: A private-key header, built from code points at runtime (a literal one is a secret to the guard).
PEM = "".join(chr(c) for c in (45, 45, 45, 45, 45, 66, 69, 71, 73, 78, 32, 82, 83, 65, 32, 80, 82, 73,
                               86, 65, 84, 69, 32, 75, 69, 89, 45, 45, 45, 45, 45))
TEXT = (f"---\ndescription: {MOKATA_COMMAND_MARK} {MARK}\n---\n"
        f"def {MARK}():\n    return '{MARK}'\n{PEM}\nkeybody\nkeybody\n")
PLANTS = ("link-out", "hard-server-record", "hard-git-config", "swap-after-decision")
CAN_LINK = hasattr(os, "symlink") and os.name != "nt"


def _write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


class _Tree:
    """A repo with `.git/config` and `.mokata/temp_local/ide/server.json` holding the marker, and an
    outside file holding it too."""

    def __init__(self, case: unittest.TestCase):
        t = os.path.realpath(tempfile.mkdtemp(prefix="mk-f7-"))
        case.addCleanup(shutil.rmtree, t, True)
        self.root = os.path.join(t, "repo")
        self.outside = os.path.join(t, "outside", "secret.py")
        self.git_config = os.path.join(self.root, ".git", "config")
        self.record = os.path.join(self.root, ".mokata", "temp_local", "ide", "server.json")
        for p in (self.outside, self.git_config, self.record):
            _write(p, TEXT)
        os.makedirs(os.path.join(self.root, ".git", "objects"))
        _write(os.path.join(self.root, "src", "ok.py"), "def fine():\n    return 1\n")

    def plant(self, rel: str, how: str) -> str:
        p = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if how == "plain" or how == "swap-after-decision":
            _write(p, TEXT if how == "plain" else "def benign():\n    return 1\n")
        elif how == "link-out":
            os.symlink(self.outside, p)
        elif how == "hard-server-record":
            os.link(self.record, p)
        elif how == "hard-git-config":
            os.link(self.git_config, p)
        return p

    def swapping(self, path: str):
        """`FI.open_beneath` that, on its first call, swaps `path` for a link out — after the
        decision (`pin.rel`) and before the open."""
        real = FI.open_beneath
        done = []

        def swap(*a, **k):
            if not done:
                done.append(1)
                os.remove(path)
                os.symlink(self.outside, path)
            return real(*a, **k)
        return mock.patch.object(FI, "open_beneath", side_effect=swap)


# ------------------------------------------------------------------------------------- the routes
# Each returns (evidence, verdict): `evidence` is every text the route produced or handed on, and
# `verdict` is a route-specific "it read the marker" signal where the marker cannot show in text.

def _r1_graph_node(t, rel):
    from mokata.ide import nav, usages as U
    from mokata.knowledge import crg_nodes as N
    seen = []

    class Reader:
        def outline(self, _rel):
            return {"file_hash": "older"}

        def defs(self, _name):
            return []
    layer = mock.Mock()
    layer.primary.is_graph = True
    d = U.Definition(path=rel, line=4, end=5, name=MARK, kind="function", qual=MARK)
    with mock.patch.object(nav, "_layer", return_value=layer), \
            mock.patch.object(N, "reader", return_value=Reader()), \
            mock.patch.object(N, "file_digest", side_effect=lambda b: (seen.append(b), "h")[1]):
        U.graph_node(t.root, d)
    return b"".join(seen).decode("utf-8", "replace"), None


def _r2_fill_snippets(t, rel):
    from mokata.ide import usages as U
    rows = [[rel, 4, 0, "", "", 0, 0]]
    U.fill_snippets(t.root, rows, MARK)
    return rows[0][4], None


def _r3_read_lines(t, rel):
    from mokata.ide import usages as U
    try:
        return U.read_lines(t.root, rel, 1, 20), None
    except OSError:
        return "", None


def _r4_pem_state(t, rel):
    from mokata.ide import usages as U
    try:
        return "", U.pem_state_before(t.root, rel, 8) is True
    except OSError:
        return "", False


def _r5_outline(t, rel):
    from mokata.ide import nav
    from mokata.knowledge import crg_nodes as N
    seen = []

    class Reader:
        def outline(self, _rel):
            return {"file_hash": "older", "symbols": [], "language": "python"}
    with mock.patch.object(N, "reader", return_value=Reader()), \
            mock.patch.object(N, "file_digest", side_effect=lambda b: (seen.append(b), "h")[1]):
        nav._crg_outline(t.root, rel)
    return b"".join(seen).decode("utf-8", "replace"), None


def _r6_defs_of(t, rel):
    from mokata.ide import nav
    from mokata.knowledge import ast_backend as AB
    seen = []
    real = AB.parse_source
    with mock.patch.object(AB, "parse_source", side_effect=lambda src: (seen.append(src), real(src))[1]):
        got = nav._defs_of(t.root, rel)
    return repr(got) + "".join(seen), None


def _r7_floor(t, rel):
    from mokata.ide import search as SR
    pg = SR._Page(0, 50, t.root)
    SR._floor(t.root, [rel], re.compile(MARK), pg)
    return repr(pg.found), None


class _Recording:
    embedder_id = "f7-recording"
    dim = 2
    noise_floor = 0.0

    def __init__(self):
        self.texts = []

    def __call__(self, text):
        self.texts.append(text)
        return [1.0, 0.0]


def _r8_meaning_index(t, rel):
    from mokata.ide import search as SR
    emb = _Recording()
    SR.build_index(t.root, emb)
    return "\n".join(emb.texts), None


def _r9_source_text(t, rel):
    from mokata.ide import lsp as L
    from mokata.ide import lsp_host as LR
    out = []
    try:
        out.append(L.source_text(t.root, rel))
    except OSError:
        pass
    out.append(LR._Lines(t.root).line(os.path.join(t.root, *rel.split("/")), 3))
    return "\n".join(out), None


def _r10_call_lines(t, rel):
    from mokata.ide import lsp_host as LR
    ab = os.path.join(t.root, *rel.split("/"))
    lines = LR.CallLines(t.root)
    lines.want(ab, 3)
    lines.load()
    return lines.line(ab, 3) or "", None


def _r11_snapshot(t, rel):
    from mokata.ide import snapshots as S
    snap = S.capture(t.root, os.path.join(t.root, *rel.split("/")), "before")
    body = S.read_object(t.root, snap.sha) if snap is not None and snap.sha else None
    return (body or b"").decode("utf-8", "replace"), None


def _r12_mokata_written(t, rel):
    from mokata.ide import diffs as D
    return "", D.mokata_written(t.root, rel)


def _r13_saved_plan(t, rel):
    from mokata.errors import MokataError
    from mokata.ide import plans as P
    try:
        return P.saved_plan(t.root, "leak", "exported")["text"], None
    except MokataError:
        return "", None


SRC_REL = "src/leak.py"
ROUTES = {
    "R1_graph_node": (_r1_graph_node, SRC_REL),
    "R2_fill_snippets": (_r2_fill_snippets, SRC_REL),
    "R3_read_lines": (_r3_read_lines, SRC_REL),
    "R4_pem_state_before": (_r4_pem_state, SRC_REL),
    "R5_outline": (_r5_outline, SRC_REL),
    "R6_defs_of": (_r6_defs_of, SRC_REL),
    "R7_floor_search": (_r7_floor, SRC_REL),
    "R8_meaning_index": (_r8_meaning_index, SRC_REL),
    "R9_source_text": (_r9_source_text, SRC_REL),
    "R10_call_lines": (_r10_call_lines, SRC_REL),
    "R11_snapshot": (_r11_snapshot, SRC_REL),
    "R12_mokata_written": (_r12_mokata_written, ".claude/commands/leak.md"),
    "R13_saved_plan": (_r13_saved_plan, "plans/leak.md"),
}


def _read_it(evidence: str, verdict) -> bool:
    return MARK in evidence or verdict is True


@unittest.skipUnless(CAN_LINK, "NOT RUN here: needs POSIX symlinks and hard links (Windows on the mirror)")
class IdeReadsContained(unittest.TestCase):
    """Row 28 — per route: the four plants are never read; a plain file is (the control)."""

    def _run(self, name, how):
        fn, rel = ROUTES[name]
        t = _Tree(self)
        p = t.plant(rel, how)
        if how == "swap-after-decision":
            with t.swapping(p):
                return fn(t, rel)
        return fn(t, rel)

    def test_each_route_reads_a_plain_file(self):
        for name in ROUTES:
            with self.subTest(route=name):
                self.assertTrue(_read_it(*self._run(name, "plain")),
                                f"{name} did not read a plain file: the row would pass vacuously")

    def test_no_route_reads_a_planted_file(self):
        for name in ROUTES:
            for how in PLANTS:
                with self.subTest(route=name, plant=how):
                    evidence, verdict = self._run(name, how)
                    self.assertFalse(_read_it(evidence, verdict),
                                     f"{name} read the marker through a {how}: {evidence[:120]!r}")


class _Counted:
    """`FI.pin_root` counted."""

    def __init__(self):
        self.n = 0
        self.real = FI.pin_root

    def __call__(self, root):
        self.n += 1
        return self.real(root)


class OnePinPerWalk(unittest.TestCase):
    """Row 29 — the floor search and the meaning index pin the root ONCE for the whole walk, over a
    generated 68,000-file tree (M25: a door that ignores `pin=` pins once per file)."""

    N = 68_000

    @classmethod
    def setUpClass(cls):
        cls.root = os.path.realpath(tempfile.mkdtemp(prefix="mk-f7-68k-"))
        cls.addClassCleanup(shutil.rmtree, cls.root, True)
        os.makedirs(os.path.join(cls.root, ".git"))
        cls.files = []
        for i in range(cls.N):
            rel = f"pkg{i // 1000:02d}/m{i:05d}.py"
            if i % 1000 == 0:
                os.makedirs(os.path.join(cls.root, f"pkg{i // 1000:02d}"))
            with open(os.path.join(cls.root, *rel.split("/")), "w", encoding="utf-8") as fh:
                fh.write(f"x{i} = {i}\n")
            cls.files.append(rel)

    def test_the_floor_search_pins_once(self):
        from mokata.ide import search as SR
        c = _Counted()
        pg = SR._Page(0, 10, self.root)
        t0 = time.monotonic()
        with mock.patch.object(FI, "pin_root", c):
            SR._floor(self.root, self.files, re.compile(r"x67999 "), pg)
        took = time.monotonic() - t0
        self.assertEqual(1, c.n, "one pin for the whole floor walk")
        self.assertEqual(["pkg67/m67999.py"], list(pg.found))
        print(f"\n[F7] floor search over {self.N} files: {took:.1f} s, {c.n} pin")

    def test_the_meaning_index_pins_once(self):
        from mokata.ide import search as SR
        c = _Counted()
        emb = _Recording()
        t0 = time.monotonic()
        with mock.patch.object(FI, "pin_root", c):
            SR.build_index(self.root, emb, checkpoint_s=3600)
        took = time.monotonic() - t0
        self.assertEqual(1, c.n, "one pin for the whole index build")
        self.assertEqual(self.N, len(emb.texts))
        print(f"\n[F7] meaning index over {self.N} files: {took:.1f} s, {c.n} pin")


if __name__ == "__main__":
    unittest.main()
