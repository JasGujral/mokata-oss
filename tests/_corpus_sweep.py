"""The STATIC net of 0.0.31 M0 (`CORPUS-WALKS-READ-UNTRACKED`): every repo-tree read in test SOURCE.

THE RULE. A test that reads this repo's own tree reads one of two declared corpora — TRACKED (what
git tracks) or SHIPS (what the mirror sync copies) — through ONE door, `_support.iter_files(root,
corpus=...)` (or `_support.corpus_snapshot(corpus)` when it needs a directory). A stray file, a
gitignored file or a parked worktree cannot move a verdict, because neither corpus contains one.

TWO NETS, ONE RULE. The runtime net is the audit hook in `_support` (it sees every shape, every
alias, a `scripts/` callee, a computed argv, at the moment it runs). THIS module is the half for
code no platform runs here — a test skipped on this OS still ships and still runs somewhere — so it
reads source, and it is deliberately the stricter of the two:

    REPO-anchored  the walk root traces to `__file__` / `os.getcwd()`        red outside the door
    UNRESOLVED     the trace did not bottom out (a parameter, a helper's     red unless the root is
                   return value, two origins)                                `fixture_root(p)` or the
                                                                             site is inside the door
    FIXTURE        traces to `mkdtemp` / `TemporaryDirectory` / a fixture    green
                   builder, `fixture_root(p)` or `corpus_snapshot(...)`
    SYSTEM         an absolute literal outside the repo (`/proc`, `/dev/fd`)  green

"UNRESOLVED is red" is what makes the static net an ALLOWLIST rather than a list of known-bad
forms: a root nobody can trace must SAY it is a fixture, and `fixture_root` checks that claim at
runtime (it raises when the path is inside the repo). The stage-3 version of this module kept
`# CORPUS:` comments and checked them against the code; the comment and the check are gone because
the door's `corpus=` argument is the claim and the code at once (pre-1.0: delete).

WHAT IT SEES. Calls by dotted name THROUGH import aliases (`from os import walk`, `import os as
_o`, `from glob import glob`, `from shutil import copytree`): `os.walk`, `os.fwalk`, `os.listdir`,
`os.scandir`, `glob.glob`/`iglob`, `shutil.copytree`; the methods `.rglob`, `.glob`, `.iterdir` and
a zero-argument `.walk()` (`Path.walk`); the readers `iter_files`/`iter_tracked_files`; and a
`subprocess` call whose LITERAL argv runs a recursive tree tool (the same predicate the runtime net
uses, `_support._tree_tool_argv`).

WHAT IT CANNOT SEE (bounded, said, and counted in the stage report): a shape no static name covers
(`getattr(os, "walk")`) in code skipped on every CI leg. A Python CHILD that enumerates the repo is no
longer outside the net (0.0.32 T1): `tests/_child_site/sitecustomize.py` carries the audit hook into
every child, and a child it cannot reach is a census row (`tests/_child_census.tsv`) or a red.

WHICH CORPUS (M0 fix round 1). A door call over this repo that reads TRACKED — spelled, or by
omitting `corpus=` — carries a `# TRACKED: <reason>` comment on its statement (`tracked_sites`).
SHIPS is what a working-tree read became; TRACKED misses an uncommitted module, so choosing it is a
narrowing that must be said where it is made.

PURE FUNCTIONS OVER A SUPPLIED CORPUS (doc 85 §7i): `tests/test_stage3_corpus_walk.py` feeds planted
sources, one per shape, including the shapes that must NOT be flagged.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import ast
import os
import re
import _support

# --- where the walk's root came from -------------------------------------------------------
REPO_ANCHORED = "repo-anchored"            # traces back to __file__ / os.getcwd()
FIXTURE_ANCHORED = "fixture-anchored"      # traces back to mkdtemp / a fixture builder / fixture_root
SYSTEM_ANCHORED = "system"                 # an absolute literal outside this repo
UNRESOLVED = "unresolved"                  # the trace did not bottom out — red unless wrapped

# --- the verdict ---------------------------------------------------------------------------
OFFENDER = "offender"
DOOR = "door"                              # the door's own read, or a call OF the door
GREEN = "green"

# --- the idioms, named so a failure says WHICH shape it found ------------------------------
WALK = "os.walk"
FWALK = "os.fwalk"
LISTDIR = "os.listdir"
SCANDIR = "os.scandir"
GLOB = "glob"
RGLOB = "rglob"
ITERDIR = "iterdir"
PATH_WALK = "Path.walk"
COPYTREE = "shutil.copytree"
TREE_TOOL = "tree-tool subprocess"
DOOR_READER = "iter_files"
INDEX_READER = "iter_tracked_files"

# Calls that read a directory's contents off the disk, by CANONICAL dotted name (aliases resolved
# first). `ast.walk` is deliberately absent — it walks a syntax tree, not a filesystem.
_DIR_CALLS = {
    "os.walk": WALK,
    "os.fwalk": FWALK,
    "os.listdir": LISTDIR,
    "os.scandir": SCANDIR,
    "glob.glob": GLOB,
    "glob.iglob": GLOB,
    "shutil.copytree": COPYTREE,
}
_DIR_METHODS = {"rglob": RGLOB, "glob": GLOB, "iterdir": ITERDIR}
_READERS = {"iter_files": DOOR_READER, "iter_tracked_files": INDEX_READER}
_SPAWNS = {"subprocess.run", "subprocess.Popen", "subprocess.check_output", "subprocess.call",
           "subprocess.check_call"}
_ALIASABLE = ("os", "glob", "shutil", "subprocess", "_support")

#: The door: these functions of `_support.py`, by identity of (module, name) — a helper elsewhere
#: whose name merely starts like one is not the door.
DOOR_MODULE = "_support.py"
DOOR_SCOPES = frozenset({"iter_files", "files", "listdir", "_walk_fixture", "corpus_snapshot",
                         "_corpus_rels", "iter_tracked_files"})
#: A CALL of the door (resolved through `import _support as S` / `from _support import files`): a door
#: read whatever its root.
_DOOR_CALLS = {"_support.iter_files", "_support.files", "_support.listdir",
               "_support.corpus_snapshot", "_support.iter_tracked_files"}

_REPO = os.path.normcase(os.path.realpath(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


class Site:
    """One corpus read, with enough provenance to name it in a failure message."""

    __slots__ = ("module", "line", "idiom", "anchor", "scope", "verdict")

    def __init__(self, module, line, idiom, anchor, scope="", verdict=GREEN):
        self.module = module
        self.line = line
        self.idiom = idiom
        self.anchor = anchor
        self.scope = scope
        self.verdict = verdict

    def __repr__(self):
        return "%s:%d %s (%s, %s)" % (self.module, self.line, self.verdict, self.idiom, self.anchor)

    def __eq__(self, other):
        return isinstance(other, Site) and repr(self) == repr(other)

    def __hash__(self):
        return hash(repr(self))


def _dotted(node):
    """Best-effort dotted name for a call target: `os.path.exists`, `p.rglob`, `helper`."""
    parts, cur = [], node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
    else:
        parts.append("?")
    parts.reverse()
    return ".".join(parts)


def _aliases(tree):
    """{local name: canonical dotted prefix} for `import os as X` / `from os import walk as w`."""
    out = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name in _ALIASABLE:
                    out[a.asname or a.name] = a.name
        elif isinstance(node, ast.ImportFrom) and node.module in _ALIASABLE:
            for a in node.names:
                out[a.asname or a.name] = "%s.%s" % (node.module, a.name)
    return out


def _canonical(name, aliases):
    head, _, rest = name.partition(".")
    if head in aliases:
        return aliases[head] + ("." + rest if rest else "")
    return name


# ─────────────────────────────────────────────────────── 1. where did the root come from?

_FIXTURE_ORIGINS = {
    "mkdtemp", "TemporaryDirectory", "TemporaryFile", "NamedTemporaryFile",
    "mkstemp", "tmp", "tmp_path", "make_repo", "_make_repo", "write_sample_repo",
    "write_polyglot_repo", "fixture_root", "corpus_snapshot",
}
# Traversals that keep you inside whatever tree you started in, so the origin is unchanged.
_TRANSPARENT = {
    "dirname", "abspath", "realpath", "normpath", "join", "relpath", "expanduser",
    "resolve", "parent", "parents", "absolute", "Path", "PurePath", "as_posix", "rstrip", "strip",
    "fspath", "fsdecode", "str",
}


def _assignments(tree):
    """{name: [value_expr, …]} for every simple assignment anywhere in one module.

    Deliberately scope-BLIND: being blind can only widen what a name might mean, and a widened trace
    that reaches two different origins reports UNRESOLVED rather than picking one.
    """
    out = {}
    for node in ast.walk(tree):
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets = [node.target]
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            targets = [node.optional_vars]
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            targets = [node.target]
        for t in targets:
            value = getattr(node, "value", None) or getattr(node, "iter", None) \
                or getattr(node, "context_expr", None)
            if value is None:
                continue
            if isinstance(t, ast.Name):
                out.setdefault(t.id, []).append(value)
            elif isinstance(t, ast.Attribute):        # self.td = tempfile.mkdtemp()
                out.setdefault(t.attr, []).append(value)
    return out


def _support_assignments():
    """`_support.py`'s own assignments — the names (`REPO`, `ROOT`, `SRC`) test modules import."""
    global _SUPPORT_ASSIGNS
    if _SUPPORT_ASSIGNS is None:
        with open(_support.__file__, encoding="utf-8") as fh:
            _SUPPORT_ASSIGNS = _assignments(ast.parse(fh.read()))
    return _SUPPORT_ASSIGNS


_SUPPORT_ASSIGNS = None


def _is_system_literal(value):
    if not os.path.isabs(value) or len(value) < 2:
        return False
    p = os.path.normcase(os.path.realpath(value))
    return not (p == _REPO or p.startswith(_REPO + os.sep))


def anchor_of(expr, assigns, _depth=0, fallback=None):
    """REPO / FIXTURE / SYSTEM / UNRESOLVED for a walk-root expression, by data flow, never by name.

    `fallback` is a second assignment table (`_support`'s) for names not assigned in this module.
    `_depth` is the only termination guard: the name graph is scope-blind, so
    `path = os.path.join(path, name)` is a real cycle."""
    if _depth > 12:
        return UNRESOLVED
    if fallback is None:
        fallback = _support_assignments()

    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return SYSTEM_ANCHORED if _is_system_literal(expr.value) else UNRESOLVED

    if isinstance(expr, ast.Name):
        if expr.id == "__file__":
            return REPO_ANCHORED
        values = assigns.get(expr.id)
        table = assigns
        if not values and fallback is not assigns:
            values, table = fallback.get(expr.id, []), fallback
        found = {anchor_of(v, table, _depth + 1, fallback) for v in values or ()}
        found.discard(UNRESOLVED)
        if len(found) == 1:
            return found.pop()
        return UNRESOLVED                          # unknown, or two origins — never a coin flip

    if isinstance(expr, ast.Attribute):
        if expr.attr == "__file__":                # mokata.__file__ — inside the package
            return REPO_ANCHORED
        if expr.attr in _TRANSPARENT:
            return anchor_of(expr.value, assigns, _depth + 1, fallback)
        return anchor_of(ast.Name(id=expr.attr, ctx=ast.Load()), assigns, _depth + 1, fallback)

    if isinstance(expr, ast.Call):
        name = _dotted(expr.func)
        tail = name.split(".")[-1]
        if tail in _FIXTURE_ORIGINS:
            return FIXTURE_ANCHORED
        if name in ("os.getcwd", "getcwd", "Path.cwd", "pathlib.Path.cwd"):
            return REPO_ANCHORED                   # the process CWD IS a checkout under test
        if tail in _TRANSPARENT:
            if expr.args:
                found = {anchor_of(a, assigns, _depth + 1, fallback) for a in expr.args}
                found.discard(UNRESOLVED)
                if len(found) == 1:
                    return found.pop()
                return UNRESOLVED
            if isinstance(expr.func, ast.Attribute):   # `ROOT.resolve()` — follow the receiver
                return anchor_of(expr.func.value, assigns, _depth + 1, fallback)
        return UNRESOLVED

    if isinstance(expr, ast.Subscript):            # Path(__file__).parents[1]
        return anchor_of(expr.value, assigns, _depth + 1, fallback)

    if isinstance(expr, ast.BinOp):                # ROOT / "docs"  and  ROOT + "/docs"
        left = anchor_of(expr.left, assigns, _depth + 1, fallback)
        return left if left != UNRESOLVED else anchor_of(expr.right, assigns, _depth + 1, fallback)

    if isinstance(expr, ast.JoinedStr):            # f"{ROOT}/docs"
        for v in expr.values:
            if isinstance(v, ast.FormattedValue):
                return anchor_of(v.value, assigns, _depth + 1, fallback)
        return UNRESOLVED

    return UNRESOLVED


# ─────────────────────────────────────────────────────── 2. the sweep itself

def _enclosing_scope_name(tree, lineno):
    best, best_line = "<module>", -1
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            end = getattr(node, "end_lineno", None) or lineno
            if node.lineno <= lineno <= end and node.lineno > best_line:
                best, best_line = node.name, node.lineno
    return best


def _literal_argv(node):
    """The literal string words of a spawn's first argument, or None."""
    if not node.args:
        return None
    a = node.args[0]
    if isinstance(a, (ast.List, ast.Tuple)):
        words = [e.value for e in a.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
        return words or None
    if isinstance(a, ast.Constant) and isinstance(a.value, str):
        return ["sh", "-c", a.value]
    return None


def _spawn_is_tree_tool(words):
    return any(_support._tree_tool_argv(seg) for seg in _support._segments(words))


def _spawn_root(node):
    for kw in node.keywords:
        if kw.arg == "cwd":
            return kw.value
    return None


def _verdict(module, scope, idiom, anchor):
    if module == DOOR_MODULE and scope in DOOR_SCOPES:
        return DOOR
    if idiom in (DOOR_READER, INDEX_READER):
        return DOOR
    if anchor in (FIXTURE_ANCHORED, SYSTEM_ANCHORED):
        return GREEN
    return OFFENDER


def corpus_sites(module, source):
    """Every corpus read in one module's source, classified. Pure; touches no filesystem."""
    tree = ast.parse(source, filename=module)
    assigns = _assignments(tree)
    aliases = _aliases(tree)
    sites = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        raw = _dotted(node.func)
        name = _canonical(raw, aliases)
        tail = raw.split(".")[-1]

        idiom = root = None
        anchor = None
        if name in _DIR_CALLS:
            idiom = _DIR_CALLS[name]
            root = node.args[0] if node.args else None
            if root is None and idiom in (LISTDIR, SCANDIR):
                anchor = REPO_ANCHORED             # `os.listdir()` is the process cwd
        elif name in _DOOR_CALLS or tail in _READERS:
            idiom = _READERS.get(tail, DOOR_READER)
            root = node.args[0] if node.args else None
        elif isinstance(node.func, ast.Attribute) and tail in _DIR_METHODS \
                and _canonical(_dotted(node.func.value), aliases) not in ("glob", "os"):
            idiom = _DIR_METHODS[tail]
            root = node.func.value
        elif isinstance(node.func, ast.Attribute) and tail == "walk" and not node.args \
                and _canonical(_dotted(node.func.value), aliases) not in ("os", "ast"):
            idiom = PATH_WALK
            root = node.func.value
        elif name in _SPAWNS:
            words = _literal_argv(node)
            if not words or not _spawn_is_tree_tool(words):
                continue
            idiom = TREE_TOOL
            root = _spawn_root(node)
            if root is None:
                anchor = REPO_ANCHORED             # no cwd: the process cwd, a checkout under test
        if idiom is None:
            continue

        if anchor is None:
            anchor = anchor_of(root, assigns) if root is not None else UNRESOLVED
        scope = _enclosing_scope_name(tree, node.lineno)
        sites.append(Site(module, node.lineno, idiom, anchor, scope,
                          _verdict(module, scope, idiom, anchor)))

    return sorted(sites, key=lambda s: (s.module, s.line))


def sweep(corpus):
    """corpus: {module_name: source_text} -> every corpus read across it, classified."""
    out = []
    for module in sorted(corpus):
        out.extend(corpus_sites(module, corpus[module]))
    return out


def offenders(corpus):
    """The red sites: a repo-anchored or unresolved read outside the door."""
    return [s for s in sweep(corpus) if s.verdict == OFFENDER]


# ─────────────────────────────────────────────────────── 4. which corpus a door call reads

#: A door call over THIS repo that reads TRACKED must say why, in a comment on the call's statement
#: (the comment lines directly above it, or a trailing comment on any of its lines). SHIPS — the
#: index plus what is untracked and not ignored, minus the mirror's rules — is what a working-tree
#: read became; TRACKED is the narrower answer: it misses an uncommitted test module, workflow or
#: source file. So TRACKED is for a reason SHIPS cannot serve (the file is internal and SHIPS drops
#: it; the question is about the index by design; a cell that grades the door itself). M0 fix
#: round 1: nine-plus sites whose base comment said "an uncommitted file must be caught" were
#: converted to TRACKED with that sentence deleted; the reason marker is what makes the silent
#: narrowing red instead of a reviewer's catch.
#: Anchored at the comment's start: prose such as "SHIPS, not TRACKED: asking the index would ..."
#: (the restored b4 rationale) argues AGAINST TRACKED and must not read as a reason for it.
TRACKED_REASON = re.compile(r"^#\s*TRACKED:\s*\S")
UNREASONED_TRACKED = "unreasoned-tracked"

#: The positional index of each door form's `corpus` argument.
_CORPUS_POS = {"iter_files": 1, "files": 2, "listdir": 1, "corpus_snapshot": 0}


def _corpus_of(node, tail, aliases):
    """TRACKED / SHIPS for a door call's corpus, or None when the site does not decide it (a
    parameter the CALLER supplies). Omitting the argument is TRACKED: the default is a choice."""
    if tail == "iter_tracked_files":
        return _support.TRACKED
    expr = next((kw.value for kw in node.keywords if kw.arg == "corpus"), None)
    if expr is None:
        i = _CORPUS_POS[tail]
        if len(node.args) <= i:
            return _support.TRACKED
        expr = node.args[i]
    if isinstance(expr, ast.Constant) and expr.value in _support.CORPORA:
        return expr.value
    leaf = _canonical(_dotted(expr), aliases).split(".")[-1]
    return {"TRACKED": _support.TRACKED, "SHIPS": _support.SHIPS}.get(leaf)


def _comment_lines(source):
    """{lineno: comment text} — real comments only, never a string that merely contains '#'."""
    import io
    import tokenize
    out = {}
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type == tokenize.COMMENT:
                out[tok.start[0]] = tok.string
    except (tokenize.TokenError, IndentationError):
        pass
    return out


def _statement_start(tree, lineno):
    """First line of the innermost statement whose span holds `lineno`."""
    best = lineno
    best_span = None
    for node in ast.walk(tree):
        if isinstance(node, ast.stmt):
            end = getattr(node, "end_lineno", None) or node.lineno
            if node.lineno <= lineno <= end and (best_span is None or end - node.lineno < best_span):
                best, best_span = node.lineno, end - node.lineno
    return best


def _has_tracked_reason(comments, lines, start, end):
    for n in range(start, end + 1):
        if TRACKED_REASON.search(comments.get(n, "")):
            return True
    n = start - 1
    while n >= 1 and lines[n - 1].strip().startswith("#"):
        if TRACKED_REASON.search(comments.get(n, "")):
            return True
        n -= 1
    return False


def tracked_sites(module, source):
    """Every door call over this repo (any anchor but FIXTURE / SYSTEM) that reads TRACKED with no
    `# TRACKED: <reason>` on its statement. Pure; touches no filesystem."""
    if module == DOOR_MODULE:
        return []
    tree = ast.parse(source, filename=module)
    assigns = _assignments(tree)
    aliases = _aliases(tree)
    comments = _comment_lines(source)
    lines = source.splitlines()
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        raw = _dotted(node.func)
        name = _canonical(raw, aliases)
        tail = raw.split(".")[-1]
        # The door by import, never by name: a module's own `iter_files` is not the door.
        if name not in _DOOR_CALLS:
            continue
        if tail not in _CORPUS_POS and tail != "iter_tracked_files":
            continue
        if _corpus_of(node, tail, aliases) != _support.TRACKED:
            continue
        if tail == "corpus_snapshot":
            anchor = REPO_ANCHORED
        else:
            root = node.args[0] if node.args else None
            anchor = anchor_of(root, assigns) if root is not None else UNRESOLVED
        if anchor in (SYSTEM_ANCHORED, FIXTURE_ANCHORED):
            continue
        end = getattr(node, "end_lineno", None) or node.lineno
        if _has_tracked_reason(comments, lines, _statement_start(tree, node.lineno), end):
            continue
        out.append(Site(module, node.lineno, tail, anchor,
                        _enclosing_scope_name(tree, node.lineno), UNREASONED_TRACKED))
    return sorted(out, key=lambda s: (s.module, s.line))


def unreasoned_tracked(corpus):
    """corpus: {module_name: source_text} -> every TRACKED door read that does not say why."""
    out = []
    for module in sorted(corpus):
        out.extend(tracked_sites(module, corpus[module]))
    return out


def by_anchor(corpus):
    """{anchor: [site, …]} — every population reported separately, never folded."""
    out = {REPO_ANCHORED: [], FIXTURE_ANCHORED: [], SYSTEM_ANCHORED: [], UNRESOLVED: []}
    for s in sweep(corpus):
        out[s.anchor].append(s)
    return out


def read_corpus(directory, recursive=False):
    """{rel: source} for every .py under `directory`. The ONLY function here that touches disk, and
    it reads through the door: inside this repo it is what SHIPS (an untracked, not-ignored test
    module ships AND runs, so it must be swept); outside it, the fixture a test planted."""
    corpus = {}
    for rel, path in _support.iter_files(directory, _support.SHIPS):
        if not rel.endswith(".py") or "__pycache__" in rel.split("/"):
            continue
        if not recursive and "/" in rel:
            continue
        with open(path, encoding="utf-8") as fh:
            corpus[rel] = fh.read()
    return corpus


def render(sites):
    """One line per site, for a failure message or the stage report."""
    return "\n".join("  %s  in %s" % (s, s.scope or "<module>") for s in sites)
