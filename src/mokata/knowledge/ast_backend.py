"""GR.S1 — the embedded stdlib-AST graph floor.

mokata builds no parser (doc 85 §6). But Python already ships one: this backend walks the
stdlib `ast` over a repo's `.py` files into typed edges — imports (import / from-import),
defs (functions / classes / methods), and calls (Name and best-effort Attribute) — and
answers every `QUERY_KINDS` query through the SAME typed API the grep floor and the adopted
graph use. It is NOT an in-house parser: it is Python's own AST walked into an edge graph,
the permitted zero-dependency floor ABOVE grep.

Honesty (P22). An AST-answered result is `degraded=False`: mokata answers "who calls this /
what breaks if I change it" from a real AST-derived edge graph, out of the box, zero external
deps. The note names the one limit — name-resolution, not type inference — so dynamic dispatch
it cannot see is documented, never overclaimed. Grep stays the EMERGENCY floor: a query about a
target this floor CANNOT SEE (it lives only in non-`.py` code, or in a file `ast.parse` rejects)
falls through to grep with `degraded=True`, exactly as before.

D2 — "cannot see" is the test, and it is NOT "found no edges" (`SYMBOL_EDGE_KINDS` /
`_holds_definition` below). Those were the same branch until BLAST-RADIUS-LEAF-DEGRADE, and
conflating them made every LEAF — a symbol this floor holds the definition of, that nothing calls —
report as an absence of evidence. One leaf among an approach's targets then marked the whole blast
radius degraded and `spec_emit` refused it, on mokata's own primary language, for naming an entry
point. A zero this floor can account for is now an ANSWER (`BASIS_VERIFIED_EMPTY`) and only a
symbol it cannot account for is an absence. That is CRG-NAV's `refs` reasoning applied
consistently rather than a new rule: `refs` is refused because calls+imports is a PARTIAL set
dressed as structural; a leaf's zero is a COMPLETE set, and dressing THAT as absent is the same
overclaim pointed the other way.

The floor is INCREMENTAL. Per-file edges are cached under `.mokata/temp_local/` keyed by
(mtime, size); an unchanged file is never re-parsed. The cache is transient/internal (24D) —
a missing or torn cache is a silent full re-parse, never a crash — and it stores symbols /
paths / lines only, never source text.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

from ..repo_identity import tree_temp_local_dir as _tree_temp_local  # P31: one shared state
import ast
import json
import os
import threading
import time
from dataclasses import dataclass, field
from collections.abc import Mapping
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from ..repo_paths import name_of
from ..repo_walk import prune_source_dirs
from .cancel import checkpoint, report
from .grep_backend import GrepBackend
from .query import (BASIS_STRUCTURAL, BASIS_VERIFIED_EMPTY, QUERY_KINDS,
                    GraphBackend, QueryResult, Reference, mark_truncated)

# The one honest sentence an AST answer carries (P22): what it IS, and its one documented limit.
AST_NOTE = ("answered by the embedded AST floor (name-resolution, not type inference); "
            "dynamic dispatch is not resolved")

# D2 — the sentence a VERIFIED ZERO carries. It states the fact that licenses the zero (the index
# holds the definition, and no edge reaches it) and then repeats AST_NOTE's limit verbatim, because
# a verified zero is bounded by exactly the same limit as a verified non-zero: a dynamically
# dispatched caller is invisible to a 0-result answer and to a 3-result answer alike.
AST_EMPTY_NOTE = ("no references — the embedded AST floor holds this symbol's definition and found "
                  "no edge reaching it, so ZERO is the structural answer, under the same one limit "
                  "as any answer here: name-resolution, not type inference; dynamic dispatch is "
                  "not resolved")

# D2 — the kinds whose question is "what edges touch THIS DEFINITION". Only these can be answered
# by a definition-site predicate, and each excluded kind is excluded for its own reason:
#   * `imports` — the target is a MODULE TOKEN, not a definition, so a def-site predicate says
#                 nothing about it. This exclusion IS load-bearing: `cart_summary` has a definition
#                 and zero imports-of, so admitting `imports` here would certify a zero the index
#                 never checked. Mutation-pinned (stage 6 M07).
#   * `refs`    — CRG-NAV's standing ruling (see `query`): calls+imports is a PARTIAL set and must
#                 not be dressed as structural, empty or not. Never reaches this code — `query`
#                 routes it to the lexical superset before the index is consulted at all.
#   * `defs`    — "does the index hold a definition" IS the question. Listing it would be
#                 STRUCTURALLY UNREACHABLE rather than wrong, and that was measured, not assumed
#                 (stage 6 M07 survived as a GREEN and the equivalence was then proved): for
#                 `defs`, `refs` IS `_defs(target)`, so the empty branch below is reached exactly
#                 when `_defs` is empty — precisely when `_holds_definition` is False anyway. It
#                 is left out because that is what the code MEANS, not because the tuple is what
#                 stops it; `test_d2_blast_radius_leaf` pins the equivalence so a future change
#                 that makes it reachable cannot land silently.
SYMBOL_EDGE_KINDS = ("callers", "callees", "implementers", "blast_radius")

# 0.0.25 K — THE BLAST RADIUS IS BOUNDED, AND SAYS SO WHEN THE BOUND BITES. Measured on a 1.2M-line
# synthetic repo: a hub function with ~85k call sites never finished a depth-2 blast radius, and the
# IDE's Review page asks for one automatically for every changed file. Two bounds, either of which
# stops the walk: a reference cap (what a reader can use at all) and a wall-clock budget (what a
# page can wait for). A bounded answer is NEVER a silent partial: `QueryResult.truncated` is set and
# a classed `truncated —` note says which bound bit and how far the walk got (`mark_truncated`).
BLAST_RADIUS_MAX_REFS = 20000
BLAST_RADIUS_TIME_BUDGET_S = 2.0

# 0.0.26 O7 (BLAST-FULL-ON-REQUEST) — the FULL budget, spent only when a human asks for it on a
# result the default bounds cut (`mokata query blast_radius X --full`, the IDE's action on a capped
# impact). STILL BOUNDED: a hard wall-clock ceiling and a reference ceiling far past anything a
# depth-3 walk reaches on the 1.2M-line scale repo, and cancellable between steps. A full walk the
# ceiling still cuts is marked truncated exactly like a default one — never a silent partial.
BLAST_RADIUS_FULL_MAX_REFS = 1_000_000
#: 0.0.27 P4 (R2-1) — the full walk has NO wall-clock budget: a time cut is not reproducible (two
#: identical asks could stop at different references), and the human who asked for it holds
#: Cancel. Passed as `budget_s=UNTIMED`; `None` keeps meaning the DEFAULT budget. What still bounds
#: a full walk is the reference ceiling above — a count, so the same tree gives the same cut.
UNTIMED = float("inf")
#: The leading words of a full-budget cut's reason, so a reader can tell the two cuts apart.
FULL_BUDGET_CUT = "even with the full budget"

# 0.0.25 K — the sentence an EMPTY answer carries when the AST floor indexes every Python file and
# holds NO definition of the target: an external / undefined name (a builtin like `str`, a library
# call, a dynamic name). §7g: this is NOT a verified zero — the floor cannot account for a symbol it
# has no definition of — so the basis stays LEXICAL. What changed is only WHERE the lexical floor
# looks: it searches the files the AST floor could not index (non-Python sources, unparseable `.py`)
# instead of re-reading the whole repo to re-discover what the index already answered for Python.
AST_EXTERNAL_NOTE = ("not observable — the embedded AST floor indexes {py} Python file(s) here, holds "
                     "no definition of `{target}` and found no {kind} edge for it: it is external or "
                     "undefined (a builtin, a library, or a dynamic name), so this is NOT a verified "
                     "zero; the lexical floor searched only the {rest} source file(s) the AST floor "
                     "cannot index")
AST_NO_IMPORT_NOTE = ("not observable — none of the {py} Python file(s) the embedded AST floor indexes "
                      "imports `{target}`; the lexical floor searched only the {rest} source file(s) "
                      "the AST floor cannot index")

CACHE_DIRNAME = "knowledge_ast"
CACHE_FILENAME = "edges.json"
#: An import edge's KIND. 0.0.20 (doc 105 §9, G13).
#:
#: 🔴 A COMPILE-TIME CONTRACT EDGE AND A RUNTIME EDGE ARE DIFFERENT FACTS (§7g). `from x import Y`
#: inside `if TYPE_CHECKING:` creates **no runtime dependency** — the module is never imported at
#: run time — and it creates a **real contract dependency**: change `Y`'s shape and this file stops
#: type-checking. Emitting it as an ordinary import asserts a runtime edge that does not exist;
#: dropping it answers *"nothing depends on this"* about a type other modules are written against.
#:
#: ⭐ `imports(x)` answers BOTH by default — the honest superset — and a caller that needs only
#: runtime edges filters on the kind, which it could not do while the two shared a representation.
IMPORT_VALUE = "value"
IMPORT_TYPE = "type"

#: ⚠ BUMPED 1 → 2 at 0.0.20: `FileEdges.imports` gained a third element. A cache written by the
#: previous version would hydrate two-tuples into a reader expecting three, so the version is what
#: turns a silent shape mismatch into a re-parse. §7d — pre-1.0 this is a re-derive, not a
#: migration: the cache is derived data and rebuilding it costs one walk.
CACHE_SCHEMA_VERSION = 2

#: 0.0.29 E — how often an asker waiting on another asker's index walk checks its own Cancel. A
#: poll slice, never a deadline: the wait lasts as long as the walk does.
_WAIT_SLICE_S = 0.25


def parse_source(source: str) -> ast.AST:
    """Parse Python source with the stdlib parser. The single seam the incremental cache
    guards — it is called ONLY on a cache miss, so it is also the point a re-parse spy counts.
    0.0.27 P4 (R2-3): parsed in the VIEWER's line numbering (`textlines.for_parse`), so every
    `lineno` the floor hands out is the line the IDE shows."""
    from ..textlines import for_parse
    return ast.parse(for_parse(source))


# --------------------------------------------------------------------- edge extraction (pure)
@dataclass
class FileEdges:
    """The typed edges from ONE `.py` file — symbols / lines only, never source text."""

    defs: List[Tuple[str, int, str]] = field(default_factory=list)          # (name, line, kind)
    classes: List[Tuple[str, int, List[str]]] = field(default_factory=list)  # (name, line, bases)
    imports: List[Tuple[str, int, str]] = field(default_factory=list)      # (token, line, kind)
    calls: List[Tuple[str, int, str]] = field(default_factory=list)         # (callee, line, scope)

    def to_dict(self) -> Dict[str, Any]:
        return {"defs": [list(d) for d in self.defs],
                "classes": [[c[0], c[1], list(c[2])] for c in self.classes],
                "imports": [list(i) for i in self.imports],
                "calls": [list(c) for c in self.calls]}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "FileEdges":
        return cls(
            defs=[tuple(x) for x in d.get("defs", [])],
            classes=[(x[0], x[1], list(x[2])) for x in d.get("classes", [])],
            # ⚠ A two-element row is a CACHE FROM BEFORE THE KIND EXISTED. It is not migrated
            # into `value` — that would guess, and the guess would be wrong for every
            # TYPE_CHECKING import the old walker recorded. `CACHE_SCHEMA_VERSION` rejects such a
            # payload before this is reached; the guard here is so a hand-edited cache degrades
            # into a re-parse rather than into a wrong answer.
            imports=[tuple(x) for x in d.get("imports", []) if len(x) == 3],
            calls=[tuple(x) for x in d.get("calls", [])],
        )


def _name_of(node: ast.AST) -> Optional[str]:
    """The bare name a Name/Attribute reference resolves to (best-effort): `Base` for a
    `Name`, the final attribute (`Base` in `mod.Base`) for an `Attribute`, else None."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _add_module_tokens(toks: set, dotted: str) -> None:
    """Record a dotted module both whole (`a.b.c`) and per segment (`a`, `b`, `c`) so an
    `imports(<module>)` query matches whether the user names the package or a component."""
    if not dotted:
        return
    toks.add(dotted)
    for seg in dotted.split("."):
        if seg:
            toks.add(seg)


def _import_edges(node: ast.AST, kind: str = IMPORT_VALUE) -> List[Tuple[str, int, str]]:
    line = getattr(node, "lineno", 0)
    toks: set = set()
    if isinstance(node, ast.Import):
        for alias in node.names:
            _add_module_tokens(toks, alias.name)
            if alias.asname:
                toks.add(alias.asname)
    elif isinstance(node, ast.ImportFrom):
        mod = node.module or ""
        _add_module_tokens(toks, mod)
        for alias in node.names:
            if alias.name and alias.name != "*":
                toks.add(alias.name)
                if mod:
                    toks.add(f"{mod}.{alias.name}")
            if alias.asname:
                toks.add(alias.asname)
    return [(t, line, kind) for t in sorted(toks) if t]


def _is_type_checking_guard(node: ast.AST) -> bool:
    """Is `node` an `if TYPE_CHECKING:` (or `typing.TYPE_CHECKING`) statement?

    ⚠ MATCHED ON THE NAME, WHICH IS THE ONLY THING AVAILABLE and is stated rather than hidden: the
    floor does not resolve imports, so it cannot prove the `TYPE_CHECKING` in scope is typing's.
    The failure mode is bounded and one-directional — a project that binds that name to something
    else gets its imports marked `type`, which under-claims a runtime edge rather than inventing
    one, and `imports(x)` answers both kinds by default so no query loses the site."""
    if not isinstance(node, ast.If):
        return False
    test = node.test
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    if isinstance(test, ast.Attribute):
        return test.attr == "TYPE_CHECKING"
    return False


def extract_edges(tree: ast.AST) -> FileEdges:
    """Walk a parsed module into typed edges. `scope` is the nearest enclosing function name
    (call attribution); `in_class` marks a class body (so a nested function is a `method`)."""
    edges = FileEdges()

    def walk(node: ast.AST, scope: str, in_class: bool,
             import_kind: str = IMPORT_VALUE) -> None:
        for child in ast.iter_child_nodes(node):
            if _is_type_checking_guard(child):
                # ⭐ PYTHON HAS TYPE-ONLY IMPORTS TOO, and until 0.0.20 the floor did not know it.
                # `if TYPE_CHECKING:` is the language's own way of saying "this import exists for
                # the type checker and is never executed" — the same fact `import type` states in
                # TypeScript, which is where G13 was ruled. Everything inside the guard's body is a
                # TYPE edge; the `else:` branch is NOT (it runs).
                for inner in child.body:
                    walk(ast.Module(body=[inner], type_ignores=[]), scope, in_class, IMPORT_TYPE)
                for inner in child.orelse:
                    walk(ast.Module(body=[inner], type_ignores=[]), scope, in_class, import_kind)
                continue
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                edges.defs.append((child.name, child.lineno,
                                   "method" if in_class else "function"))
                walk(child, child.name, False, import_kind)
            elif isinstance(child, ast.ClassDef):
                bases = [n for n in (_name_of(b) for b in child.bases) if n]
                edges.defs.append((child.name, child.lineno, "class"))
                edges.classes.append((child.name, child.lineno, bases))
                walk(child, scope, True, import_kind)
            elif isinstance(child, (ast.Import, ast.ImportFrom)):
                edges.imports.extend(_import_edges(child, import_kind))
                walk(child, scope, in_class, import_kind)
            elif isinstance(child, ast.Call):
                callee = _name_of(child.func)
                if callee:
                    line = getattr(child.func, "lineno", child.lineno)
                    edges.calls.append((callee, line, scope))
                walk(child, scope, in_class, import_kind)
            else:
                walk(child, scope, in_class, import_kind)

    walk(tree, "", False)
    return edges


# --------------------------------------------------------------------------- the backend
class AstBackend(GraphBackend):
    """The embedded stdlib-AST floor. `is_graph` stays False: this is a FLOOR above grep, not
    the adopted structural graph — so consumers that gate on a REAL graph (`uses_graph`) are
    unchanged, while `mokata query` becomes honest (`degraded=False`) on Python."""

    is_graph = False

    def __init__(self, root: str, grep: Optional[GrepBackend] = None,
                 name: str = "ast", cache_dir: Optional[str] = None) -> None:
        self.root = root
        self.name = name
        # The grep EMERGENCY floor for per-query fallthrough (non-.py / unparseable evidence).
        self.grep = grep if grep is not None else GrepBackend(root=root)
        if cache_dir is None:
            from .. import MOKATA_DIR, TEMP_LOCAL_DIRNAME
            cache_dir = os.path.join(_tree_temp_local(root), CACHE_DIRNAME)
        self.cache_dir = cache_dir
        self._edges: Optional[Dict[str, FileEdges]] = None    # rel -> edges, built lazily
        self._generation = 0          # bumped on every index build (`index_generation`)
        # 0.0.25 K — (mtime, size) per indexed file, and the index an `invalidate()` dropped: the
        # NEXT build re-uses unchanged files from memory instead of re-reading the 30 MB JSON cache.
        self._stat: Dict[str, Tuple[float, int]] = {}
        self._prior: Optional[Tuple[Dict[str, FileEdges], Dict[str, Tuple[float, int]]]] = None
        # 0.0.26 P35 (audit A #4) — what a build that was CANCELLED (or died) part-way had already
        # parsed: rel -> ((mtime, size), FileEdges or None). The next build reuses it, so a
        # restarted index build never starts from zero.
        self._partial: Dict[str, Tuple[Tuple[float, int], Optional[FileEdges]]] = {}
        # 0.0.25 K — reverse indexes over the edges, each built ONCE per index build, on the first
        # query that needs it (`_rev`). Every query used to scan all edges (453k on the scale repo,
        # 25-100 ms each, multiplied by ripple / path / blast radius); each lookup is now a dict
        # hit. A bucket is FLAT — `[rel, edge, rel, edge, ...]` holding the edge tuples the index
        # already owns — so the index costs two pointers per edge, not a new tuple per edge.
        self._rev_maps: Dict[str, Optional[Dict[str, list]]] = {}
        self._uncovered: Optional[List[str]] = None   # grep-corpus files the index does not hold
        # 0.0.29 E (`AST-INDEX-NOT-SINGLE-FLIGHT`) — ONE walk per backend at a time. `_build` guards
        # the build state below (never held across a walk, a wait or a `checkpoint()`);
        # `_building` is the running build's Event (set when it ends, ok or not); `_epoch` counts
        # `invalidate()` calls and `_built_epoch` is the epoch the loaded index's walk STARTED at —
        # an asker is served by an index whose walk started at or after the asker arrived.
        self._build = threading.Lock()
        self._building: Optional[threading.Event] = None
        self._epoch = 0
        self._built_epoch = 0

    # --- public API ----------------------------------------------------------
    def query(self, kind: str, target: str, depth: int = 1) -> QueryResult:
        return self._answer(kind, target, depth)

    def blast_radius_full(self, target: str, depth: int = 1,
                          checkpoint: Optional[Callable[[], None]] = None) -> QueryResult:
        """0.0.26 O7 — the blast radius walked with the FULL budget: no wall-clock bound (0.0.27
        P4, `UNTIMED`), the `BLAST_RADIUS_FULL_MAX_REFS` count ceiling, Cancel between steps; same
        answer shape and honesty rules as `query`."""
        return self._answer("blast_radius", target, depth, full=True, checkpoint=checkpoint)

    def definitions(self) -> List[Tuple[str, str, int, str]]:
        """0.0.26 O8 (AST-PUBLIC-DEFS-ACCESSOR) — every definition the index holds, as
        `(name, rel_path, line, kind)` rows ordered by path then file order. Loads the index the
        usual way ((mtime, size) disk cache, re-parsing only what moved). The IDE's ⌘P symbol list
        reads this instead of reaching into the private edge dict."""
        self._ensure_index()
        edges = self._edges or {}
        return [(name, rel, int(line), kind) for rel, fe in sorted(edges.items())
                for name, line, kind in fe.defs]

    @classmethod
    def of_edges(cls, root: str, edges: Dict[str, "FileEdges"]) -> "AstBackend":
        """0.0.26 P41 — a backend whose index is exactly `edges` (already parsed): nothing is
        walked, loaded or cached. The worktree overlay's index over a worktree's changed files."""
        b = cls(root=root, cache_dir=os.path.join(root, CACHE_DIRNAME))
        b._edges, b._generation = dict(edges), 1
        return b

    @property
    def index_generation(self) -> Optional[int]:
        """0.0.26 O8 — which build of the index is loaded: a number that changes with every
        rebuild, or None while no index is loaded (never built, or dropped by `invalidate`).
        A reader holding rows from `definitions()` is current while this still equals the value it
        read alongside them."""
        return self._generation if self._edges is not None else None

    def _answer(self, kind: str, target: str, depth: int, full: bool = False,
                checkpoint: Optional[Callable[[], None]] = None) -> QueryResult:
        if kind not in QUERY_KINDS:
            raise ValueError(f"unknown query kind '{kind}'; one of {QUERY_KINDS}")
        if kind == "refs":
            # CRG-NAV (b): the AST edge index holds DEF / CALL / IMPORT edges — it carries no
            # general name-reference index, so "everywhere this is referenced" is a question it
            # cannot answer completely. Answering it from calls+imports alone would hand back a
            # PARTIAL set dressed as structural (degraded=False), which is the exact overclaim
            # this floor's honesty contract forbids. The lexical superset answers it instead,
            # marked degraded, and carries the floor note.
            return self.grep.query(kind, target, depth=depth)
        self._ensure_index()
        if kind == "callers":
            refs = self._callers(target)
        elif kind == "callees":
            refs = self._callees(target)
        elif kind == "implementers":
            refs = self._implementers(target)
        elif kind == "imports":
            refs = self._imports(target)
        elif kind == "defs":
            refs = self._defs(target)
        else:
            if full:
                refs, cut = self._blast_radius_bounded(
                    target, depth, max_refs=BLAST_RADIUS_FULL_MAX_REFS,
                    budget_s=UNTIMED, checkpoint=checkpoint)
                cut = f"{FULL_BUDGET_CUT}: {cut}" if cut else ""
            else:
                refs, cut = self._blast_radius_bounded(target, depth)
            if cut:
                res = QueryResult(kind=kind, target=target, references=refs, backend=self.name,
                                  basis=BASIS_STRUCTURAL, note=AST_NOTE)
                mark_truncated(res, None, cut)
                return res
        if not refs:
            # D2 (BLAST-RADIUS-LEAF-DEGRADE) — THE defect site. This branch used to collapse two
            # different worlds into one grep fallthrough:
            #
            #   (a) the index has never heard of `target` — it lives only in non-.py code, or in a
            #       file `ast.parse` rejected. There is no structural evidence either way, and
            #       claiming a zero WOULD overclaim. Still falls through, exactly as before.
            #   (b) the index HOLDS `target`'s definition and no edge reaches it. That is a LEAF,
            #       and zero is the structural answer — arrived at the same way, and bounded by
            #       the same documented limit, as any non-zero answer this floor gives.
            #
            # Collapsing them meant one leaf among an approach's targets marked the whole blast
            # radius degraded and refused `spec_emit`. The definition-site predicate is what tells
            # the two apart, and it is the SAME index the answer itself came from — no second
            # source of truth to drift.
            if self._holds_definition(kind, target):
                return QueryResult(kind=kind, target=target, references=[], backend=self.name,
                                   basis=BASIS_VERIFIED_EMPTY, note=AST_EMPTY_NOTE)
            return self._outside_the_index(kind, target, depth)
        return QueryResult(kind=kind, target=target, references=refs, backend=self.name,
                           basis=BASIS_STRUCTURAL, note=AST_NOTE)

    def _outside_the_index(self, kind: str, target: str, depth: int) -> QueryResult:
        """0.0.25 K — the fallthrough for an empty answer the index cannot certify.

        It used to hand the question to the grep floor over the WHOLE repo: a 3.6 s regex read of
        every source file, per query, for `str` / `append` / any library call — to re-discover, for
        the Python files, exactly what the AST index had already answered (no edge). The Python
        half of that answer is the index's; only the files the index does NOT hold (non-Python
        sources, `.py` files `ast.parse` rejected) can add anything, so only those are searched.

        ⛔ The verdict does NOT move (§7g): the answer stays LEXICAL — degraded, never a verified
        zero — because the floor holds no definition to account for the name. Only the cost and
        the honesty of the note change: the note now says WHY the zero is not observable.
        Accepted difference, stated: a lexical match inside a Python COMMENT or STRING (e.g. `foo(`
        in a docstring) is no longer reported — the index is the authority on Python call sites,
        and such a hit was never one."""
        rest = self._uncovered_files()
        res = self.grep.query(kind, target, depth=depth, files=rest)
        tmpl = AST_NO_IMPORT_NOTE if kind == "imports" else AST_EXTERNAL_NOTE
        why = tmpl.format(py=len(self._edges or {}), target=target, kind=kind, rest=len(rest))
        res.note = f"{res.note} | {why}" if res.note else why
        return res

    def _uncovered_files(self) -> List[str]:
        """The grep floor's corpus MINUS what this index holds — computed once per index build."""
        out = self._uncovered
        if out is None:
            gen = self._generation
            held = self._edges or {}
            out = [ab for ab in self.grep._walk_files() if name_of(ab, self.root) not in held]
            with self._build:                     # never stored over a newer index's reset
                if self._generation == gen:
                    self._uncovered = out
        return out

    def _holds_definition(self, kind: str, target: str) -> bool:
        """D2 — whether this floor may certify a ZERO for `kind(target)`.

        It may exactly when the question is about edges touching a definition (`SYMBOL_EDGE_KINDS`)
        AND the index holds that definition. Read off the same `defs` edges `_defs` answers from,
        so "what the floor knows" has one definition and the certification can never claim more
        than the index actually saw."""
        return bool(kind in SYMBOL_EDGE_KINDS and self._defs(target))

    # --- structure summary (GR.S4 briefing slice) ----------------------------
    def structure(self, top_n: int = 5, test_roots: tuple = ()):
        """A bounded, graph-derived structure summary for the SessionStart briefing (GR.S4):
        `(module_count, outside_count, [top-N module names])`. Top modules are ranked by symbol
        density (defs + classes) — a cheap "biggest module" proxy — over the modules OUTSIDE
        `test_roots` only (0.0.31 X1: a test module is not the code's structure; the roots are
        `test_roots.py`'s literal directories, never a name pattern). (0, 0, []) on an empty index."""
        from ..test_roots import under
        self._ensure_index()
        edges = self._edges or {}
        if not edges:
            return 0, 0, []
        outside = [(rel, e) for rel, e in edges.items()
                   if not under(name_of(os.path.join(self.root, rel), self.root), test_roots)]
        ranked = sorted(outside, key=lambda kv: (len(kv[1].defs) + len(kv[1].classes), kv[0]),
                        reverse=True)
        tops = [os.path.splitext(os.path.basename(rel))[0] for rel, _ in ranked[:max(0, top_n)]]
        return len(edges), len(outside), tops

    # --- incremental index ---------------------------------------------------
    def invalidate(self) -> None:
        """GR.S4: drop the in-memory edge index so the NEXT query re-parses. The rebuild is
        (mtime,size)-keyed, so the re-parse touches only CHANGED files (cost ∝ churn) — this
        is the AST-floor half of the freshness rebuild. 0.0.25 K: the dropped index is kept as the
        rebuild's cache, so an unchanged file costs a `stat`, not a JSON re-read of the cache.

        0.0.29 E: during a running build this only bumps the epoch — the build in flight finishes
        (its askers arrived before the change and are served by it) and the next asker walks again,
        from that build's index (a stat per unchanged file)."""
        with self._build:
            self._epoch += 1
            if self._building is None and self._edges is not None:
                self._prior = (self._edges, self._stat)
                self._edges = None

    def _ensure_index(self) -> None:
        """Load the index, at most ONE walk at a time (0.0.29 E, single flight). An asker that
        finds a walk running waits for it — `checkpoint()` between wait slices, so ITS Cancel ends
        its wait, never the walk — and is served by it. A walk that fails (cancelled, crashed)
        wakes its waiters; the first to look again owns the next walk, which resumes from what the
        failed one had parsed (`_partial`)."""
        with self._build:
            entry = self._epoch
        while True:
            with self._build:
                if self._edges is not None and self._built_epoch >= entry:
                    return
                ev = self._building
                if ev is None:
                    ev = self._building = threading.Event()
                    start = self._epoch
                    if self._edges is not None:          # loaded, but invalidated since
                        prior = (self._edges, self._stat)
                    else:
                        prior, self._prior = self._prior, None
                    partial, self._partial = self._partial, {}
                    owner = True
                else:
                    owner = False
            if not owner:
                while not ev.wait(_WAIT_SLICE_S):
                    checkpoint()
                continue
            try:
                self._build_index(prior, partial, start)
            finally:
                with self._build:
                    self._building = None
                ev.set()

    def _build_index(self, prior, partial, start: int) -> None:
        """One walk (the caller owns the build). Publishes the index under `_build` in one step."""
        disk: Dict[str, Any] = {} if prior is not None else self._load_cache()
        edges: Dict[str, FileEdges] = {}
        # (mtime, size) of EVERY source file seen — parsed or not. A file `ast.parse` rejects is
        # remembered as UNPARSED under its stat key, so an unchanged broken file is neither
        # re-parsed nor counted as a change on every build (it was both: 28 deliberately broken
        # files on the scale repo forced a 30 MB cache rewrite per build).
        stat: Dict[str, Tuple[float, int]] = {}
        unparsed: set = set()
        try:
            changed = self._walk_index(prior, disk, partial, edges, stat, unparsed)
        except BaseException:
            # Cancelled, or a crash part-way: keep what was read for the next build (P35), and the
            # index it started from (so the next walk is still a stat per unchanged file).
            kept = dict(partial)
            kept.update({rel: (key, edges.get(rel)) for rel, key in stat.items()})
            with self._build:
                self._partial = kept
                if prior is not None and self._edges is None and self._prior is None:
                    self._prior = prior
            raise
        # A file that LEFT the repo is a change too (its entry must not survive in the cache).
        held_before = prior[1] if prior is not None else disk
        if not changed and len(held_before) != len(stat):
            changed = True
        self._finish_index(edges, stat, changed, start)

    def _walk_index(self, prior, disk, partial, edges, stat, unparsed) -> bool:
        changed = False
        for n_seen, ab in enumerate(self._source_files(), 1):
            checkpoint()                          # P32: a cancelled job stops here, per file
            if n_seen % 500 == 0:
                report(done=n_seen, unit="files", note="reading the AST index")
            rel = name_of(ab, self.root)
            try:
                st = os.stat(ab)
            except OSError:
                continue
            key = (st.st_mtime, st.st_size)
            if prior is not None:
                if prior[1].get(rel) == key:
                    stat[rel] = key
                    if rel in prior[0]:
                        edges[rel] = prior[0][rel]
                    else:
                        unparsed.add(rel)
                    continue
            else:
                hit = disk.get(rel)
                if (hit is not None and hit.get("mtime") == st.st_mtime
                        and hit.get("size") == st.st_size):
                    if hit.get("unparsed") is True:
                        stat[rel] = key
                        unparsed.add(rel)
                        continue
                    try:
                        edges[rel] = FileEdges.from_dict(hit["edges"])
                        stat[rel] = key
                        continue
                    except (KeyError, TypeError, IndexError):
                        pass                      # a malformed cache entry → re-parse this file
            changed = True
            stat[rel] = key
            got = partial.get(rel)
            if got is not None and got[0] == key:
                fe = got[1]                       # read by a build that was cancelled part-way
            else:
                fe = self._parse_file(ab)
            if fe is None:
                unparsed.add(rel)                 # unparseable: a coverage gap, not a crash
                continue
            edges[rel] = fe
        return changed

    def _finish_index(self, edges, stat, changed: bool, start: Optional[int] = None) -> None:
        with self._build:                         # one step: no reader sees a torn index
            self._build_reverse()
            self._stat = stat
            self._generation += 1
            self._built_epoch = self._epoch if start is None else start
            self._edges = edges
        # 0.0.25 K — write ONLY WHEN SOMETHING CHANGED, and once. A cold reconcile used to rebuild
        # twice (cold walk → invalidate → rebuild) and rewrite the full ~30 MB cache both times,
        # ~28 s on the scale repo, the second time with byte-identical content.
        if changed:
            entries: Dict[str, Any] = {}
            for rel, key in stat.items():
                fe = edges.get(rel)
                entries[rel] = ({"mtime": key[0], "size": key[1], "unparsed": True} if fe is None
                                else {"mtime": key[0], "size": key[1], "edges": fe.to_dict()})
            self._save_cache(entries)

    def _build_reverse(self) -> None:
        """Drop the reverse indexes; each is rebuilt from the new edges on first use."""
        self._rev_maps = {}
        self._uncovered = None

    def _rev(self, which: str) -> Dict[str, list]:
        """0.0.25 K — one reverse index (`callee` / `scope` / `def` / `base` / `import`), built in
        ONE pass over the edges in the SAME order the linear scans walked them (files in index
        order, edges in file order), so every answer is element-for-element the scan's answer."""
        maps = self._rev_maps                     # captured BEFORE the edges: a map built from
        m = maps.get(which)                       # an older index lands in the older dict only
        if m is not None:
            return m
        m = {}
        get = m.get
        for rel, fe in (self._edges or {}).items():
            if which == "callee":
                rows, col = fe.calls, 0
            elif which == "scope":
                rows, col = fe.calls, 2
            elif which == "def":
                rows, col = fe.defs, 0
            elif which == "import":
                rows, col = fe.imports, 0
            else:                                     # "base": one hit per class per DISTINCT base
                for c in fe.classes:
                    for base in dict.fromkeys(c[2]):
                        bucket = get(base)
                        if bucket is None:
                            bucket = m[base] = []
                        bucket.append(rel)
                        bucket.append(c)
                continue
            for e in rows:
                k = e[col]
                bucket = get(k)
                if bucket is None:
                    bucket = m[k] = []
                bucket.append(rel)
                bucket.append(e)
        maps[which] = m
        return m

    def _hits(self, which: str, key: str):
        """`(rel, edge)` pairs of one reverse-index bucket, in scan order."""
        bucket = self._rev(which).get(key)
        if not bucket:
            return ()
        return zip(bucket[0::2], bucket[1::2])

    def _source_files(self):
        """Every file this backend can produce edges for — `.py` always, TS when the extra is in.

        ⚠ THE CORPUS IS CONDITIONAL AND THAT IS THE POINT (doc 105 §9/G14). `[graph-ts]` is an
        optional extra, so on a machine without it a repo's TypeScript is simply not in the graph
        — and `mokata doctor` says so, rather than the user discovering it at emit. Membership is
        recomputed on every walk, so installing or removing the extra takes effect immediately.
        """
        from . import ts_edges
        ts_on = ts_edges.available()
        for dirpath, dirnames, filenames in os.walk(self.root):
            # Hidden dirs, nested checkouts and package-manager install directories alike: parsing
            # a vendored dependency into THIS repo's edge graph makes every blast-radius answer
            # name a file the user does not maintain, twice.
            prune_source_dirs(dirpath, dirnames)
            checkpoint()                          # P32: per directory of the walk
            for fn in filenames:
                if fn.endswith(".py"):
                    yield os.path.join(dirpath, fn)
                elif ts_on and ts_edges.is_ts_source(fn):
                    yield os.path.join(dirpath, fn)

    def _parse_file(self, abspath: str) -> Optional[FileEdges]:
        """Edges for one file, dispatched by extension. None means COULD NOT PARSE.

        ⛔ None and an empty `FileEdges` are different answers on both paths — *this file did not
        parse* against *this file has no symbols* — and `_ensure_index` treats None as a coverage
        gap rather than as an empty file, which is why the distinction has to survive the dispatch.
        """
        from . import ts_edges
        if ts_edges.is_ts_source(abspath):
            try:
                with open(abspath, encoding="utf-8", errors="replace") as fh:
                    return ts_edges.parse_source(fh.read(), abspath)
            except (OSError, RecursionError):
                return None
        try:
            with open(abspath, encoding="utf-8", errors="replace") as fh:
                source = fh.read()
            tree = parse_source(source)           # module-level seam (re-parse spy)
            return extract_edges(tree)
        except (OSError, SyntaxError, ValueError, RecursionError):
            # P35: a pathologically nested file is UNPARSED (a coverage gap), never a dead build
            return None

    def _load_cache(self) -> Dict[str, Any]:
        if not self.cache_dir:
            return {}                             # P39: memory only (a repo mokata does not govern)
        try:
            with open(os.path.join(self.cache_dir, CACHE_FILENAME), encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return {}                             # missing OR torn cache → silent full re-parse
        entries = data.get("entries") if isinstance(data, dict) else None
        return entries if isinstance(entries, dict) else {}

    def _save_cache(self, entries: Dict[str, Any]) -> None:
        if not self.cache_dir:
            return                                # P39: memory only — nothing written
        try:
            os.makedirs(self.cache_dir, exist_ok=True)
            payload = {"schema_version": CACHE_SCHEMA_VERSION, "entries": entries}
            tmp = os.path.join(self.cache_dir, CACHE_FILENAME + ".tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(payload, fh)
            os.replace(tmp, os.path.join(self.cache_dir, CACHE_FILENAME))
        except OSError:
            pass                                  # transient cache — a write failure is never fatal

    # --- query implementations over the reverse indexes -----------------------
    def _callers(self, target: str) -> List[Reference]:
        out: List[Reference] = []
        seen: set = set()
        for rel, (_callee, line, scope) in self._hits("callee", target):
            key = (rel, line)
            if key in seen:
                continue
            seen.add(key)
            out.append(Reference(rel, line, "", scope or None))
        return out

    def _callees(self, target: str) -> List[Reference]:
        out: List[Reference] = []
        seen: set = set()
        for rel, (callee, line, _scope) in self._hits("scope", target):
            if callee == target:
                continue
            key = (rel, line, callee)
            if key in seen:
                continue
            seen.add(key)
            out.append(Reference(rel, line, "", callee))
        return out

    def _implementers(self, target: str) -> List[Reference]:
        return [Reference(rel, c[1], "", c[0]) for rel, c in self._hits("base", target)]

    def _defs(self, target: str) -> List[Reference]:
        """CRG-NAV (b) — the DEFINITION site(s) of `target`, from the def edges the walk already
        extracts (function / method / class). This is the one navigation intent the adopted graph
        has no op for, so the AST floor is the most precise answer available on a Python repo:
        exact, not lexical, and it carries the def's kind in `metadata`."""
        return [Reference(rel, d[1], "", target, metadata={"kind": d[2]})
                for rel, d in self._hits("def", target)]

    def _imports(self, target: str) -> List[Reference]:
        out: List[Reference] = []
        seen: set = set()
        for rel, (_token, line, _kind) in self._hits("import", target):
            key = (rel, line)
            if key in seen:
                continue
            seen.add(key)
            out.append(Reference(rel, line, "", None))
        return out

    def _blast_radius(self, target: str, depth: int) -> List[Reference]:
        """Transitive callers up to `depth` hops — bounded (see `_blast_radius_bounded`)."""
        return self._blast_radius_bounded(target, depth)[0]

    def _blast_radius_bounded(self, target: str, depth: int,
                              max_refs: Optional[int] = None,
                              budget_s: Optional[float] = None,
                              checkpoint: Optional[Callable[[], None]] = None,
                              ) -> Tuple[List[Reference], str]:
        """Transitive callers up to `depth` hops — the impact surface of `target` (the same
        BFS the grep floor runs, but over AST-resolved caller edges).

        0.0.25 K — BOUNDED. Returns `(refs, why)`: `why` is "" for a complete answer, else the
        sentence naming the bound that stopped the walk (`BLAST_RADIUS_MAX_REFS` references, or
        `BLAST_RADIUS_TIME_BUDGET_S` seconds) and how far it got. Within the bounds the answer is
        the unbounded BFS's prefix, in the same order. 0.0.26 O7: `checkpoint` (if given) is
        called before each frontier symbol and cancels the walk by raising."""
        from .cancel import report
        cap = BLAST_RADIUS_MAX_REFS if max_refs is None else max_refs
        budget = BLAST_RADIUS_TIME_BUDGET_S if budget_s is None else budget_s
        deadline = time.monotonic() + budget
        t_report = time.monotonic()
        expanded = 0
        seen_syms = {target}
        seen_refs: set = set()
        out: List[Reference] = []
        frontier = [target]
        for hop in range(1, max(1, depth) + 1):
            nxt: List[str] = []
            for sym in frontier:
                if checkpoint is not None:
                    checkpoint()              # O7: raises to cancel a long on-request walk
                expanded += 1
                if time.monotonic() - t_report >= 0.3:
                    # P4 (R2-1): the frontier grows as it walks, so there is no true total —
                    # the walk says what it has DONE (indeterminate), never a made-up n/N.
                    t_report = time.monotonic()
                    report(done=len(out), unit="references found",
                           note=f"blast radius of {target}: hop {hop} of {max(1, depth)}, "
                                f"{expanded} symbols expanded, {len(nxt)} queued")
                if time.monotonic() > deadline:
                    return out, (f"blast radius stopped at the {budget:g}s time budget during hop "
                                 f"{hop} of {max(1, depth)} with {len(out)} reference(s); deeper "
                                 "callers were not walked")
                for r in self._callers(sym):
                    key = (r.path, r.line)
                    if key not in seen_refs:
                        if len(out) >= cap:
                            return out, (f"blast radius stopped at the {cap}-reference cap during "
                                         f"hop {hop} of {max(1, depth)}; more callers exist and "
                                         "were not walked")
                        seen_refs.add(key)
                        out.append(r)
                    enc = r.symbol
                    if enc and enc not in seen_syms:
                        seen_syms.add(enc)
                        nxt.append(enc)
            frontier = nxt
            if not frontier:
                break
        return out, ""


# ============================================================================ P41: a worktree's floor
class _MergedEdges(Mapping):
    """0.0.26 P41 — the main index with a worktree's changed files' entries replaced (a read-only
    view: nothing is copied)."""

    def __init__(self, base: Mapping, changed: Mapping, extra: Mapping) -> None:
        self._base, self._changed, self._extra = base, changed, extra
        self._len: Optional[int] = None

    def __getitem__(self, rel: str) -> FileEdges:
        if rel in self._changed:
            return self._extra[rel]
        return self._base[rel]

    def __contains__(self, rel: object) -> bool:
        if rel in self._changed:
            return rel in self._extra
        return rel in self._base

    def __iter__(self) -> Iterator[str]:
        for rel in self._base:
            if rel not in self._changed:
                yield rel
        yield from self._extra

    def __len__(self) -> int:
        if self._len is None:
            self._len = sum(1 for r in self._base if r not in self._changed) + len(self._extra)
        return self._len


class OverlayAstBackend(AstBackend):
    """0.0.26 P41 (MCP-FOLLOWS-WORKTREE) — the AST floor of a linked WORKTREE: the main checkout's
    index with the worktree's changed files replaced by a parse of the worktree's copies (deleted
    files dropped). Every lookup goes through `_hits`, so every kind, the bounded blast radius and the
    verified-zero rules run unchanged on the merged index — the answer a fresh index of the worktree
    would give, without re-parsing the files it shares with the main checkout. `overlay.current()`
    is the worktree's changed set (`tree_overlay.Snapshot`: `version`, `changed`, `edges`, `small`).
    Read-only: the main index owns the parse cache; this never writes one."""

    def __init__(self, main: AstBackend, tree: str, overlay: Any) -> None:
        super().__init__(root=tree, grep=GrepBackend(root=tree, name=main.grep.name),
                         name=main.name, cache_dir=main.cache_dir)
        self.main, self.overlay = main, overlay
        self._key: Optional[Tuple[int, int]] = None
        self._snap: Any = None

    def _ensure_index(self) -> None:
        # 0.0.29 E — the main index is loaded OUTSIDE this backend's lock (its own single flight
        # waits there, cancellably); its (edges, generation) pair is read in one step under the
        # main's lock, and only the compare-and-merge runs under this one.
        self.main._ensure_index()
        with self.main._build:
            base, gen = self.main._edges or {}, self.main._generation
        snap = self.overlay.current()
        key = (gen, snap.version)
        with self._build:
            if self._edges is not None and self._key == key:
                return
            self._build_reverse()
            self._snap, self._key = snap, key
            self._generation += 1
            self._edges = _MergedEdges(base, snap.changed, snap.edges)

    def invalidate(self) -> None:
        self.main.invalidate()
        with self._build:
            self._epoch += 1
            self._edges, self._key = None, None

    def _hits(self, which: str, key: str):
        snap = self._snap
        changed = snap.changed if snap is not None else {}
        out = [(rel, e) for rel, e in self.main._hits(which, key) if rel not in changed]
        if snap is not None and snap.small is not None:
            out.extend(snap.small._hits(which, key))
        return out

    def _save_cache(self, entries: Dict[str, Any]) -> None:
        return None                     # read-only by construction: the main index owns the cache
