"""0.0.31 X2a — the swallowed-errors rule, its census, its ledger, and the edit tool (J16, D30, D33).

ONE module holds the rule so the test, the census and the edit tool can never disagree about what a
"broad handler", a "re-raise on every path" or a "door call" is.

THE RULE (AST, over every `.py` that ships under `src/`, both packages). A *broad handler* is an
`except` that is bare, or whose type names `Exception`/`BaseException` by name, by attribute
(`builtins.Exception`), as a member of a (nested) tuple or list, through `+` of tuples, or through a
module-level alias (alias of alias, `from builtins import Exception as E`, an annotated alias); a
type the AST cannot resolve (a call, a subscript, a conditional, a starred member) is broad too. It
is legal iff

  (R) it re-raises on every path: `terminal(body) and not escapes(body)` (below), or
  (D) its FIRST statement is the bare door call `swallowed()` (in `mokata_emit`: `_swallowed()`),
      with the name bound in the module exactly once, by a top-level `from <dots>swallow import
      swallowed` that resolves to `mokata.swallow` (in `mokata_emit`: by the module-level
      `def _swallowed`, the pinned copy).

A broad handler that is neither is PENDING: it is what the edit tool converts. Until the mechanical
commit, the ledger's `pending` line records how many there are, exactly; after it, `pending` is 0.

Also red, whatever the ledger says: a bare `except:` (even with the door); in `src/mokata`, a
bare/`BaseException` handler that does not satisfy (R) (the door does not make it legal);
`contextlib.suppress` of a broad or unresolvable type; `return`/`break`/`continue` in a `finally`
(both swallow without an `except`); a door call that is not the first statement of a broad handler;
any other binding of the door name in a module that calls it; a file that does not parse.

THE EDIT TOOL. `python tests/_x2a_codemod.py --apply PATH…` inserts the door as the first statement
of every PENDING handler (a new physical line before `body[0]`, indented like it) and one door import
after the module docstring and any `from __future__` block. It refuses (exit 1, naming the site)
rather than guess: a one-line handler, a backslash-continued header, a module that binds the door
name otherwise, a module that imports nothing from `mokata` (it is run by path or copied out of the
package — a relative import there would raise inside the handler), `mokata_emit` without its copy,
an import point shared with another statement, and every rule red above. Before it writes a byte it
proves, per file: the line diff is insert-only and every inserted line is exactly the door call or
the import; `ast.dump` of the new module minus exactly those statements equals `ast.dump` of the old;
and the new module has no PENDING handler and no new red. Run on its own output it changes nothing.

`--ledger PATH` writes `tests/_swallow_ledger.tsv` from the census of the tree it is given. It
refuses a rise in `total` over the ledger already there unless `--allow-rise` is passed: the rise is
then a visible row edit in a reviewed commit, which is the only way a swallow is added.

EXEMPTION ROWS (D34). `exempt<TAB>path<TAB>handlers<TAB>reason` names a file whose handlers cannot
take the door: `src/mokata/_updater.py` runs by path or copied out of the package and imports
nothing from mokata, so a door import would raise inside the handler it guards. Its handlers are
neither PENDING nor door calls; the row counts them and is graded both ways like any other. The
exemption holds only while its reason does: an exempt file that imports anything from mokata is
red. The edit tool skips an exempt file and carries its row (and reason) into the ledger it writes.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import ast
import os
import re
import sys

BROAD = frozenset({"Exception", "BaseException"})
INTERRUPT_NAMES = frozenset({"BaseException", "KeyboardInterrupt", "SystemExit", "GeneratorExit"})
BARE = "<bare>"
DYNAMIC = "<dynamic>"
DOOR = {"mokata": "swallowed", "mokata_emit": "_swallowed"}
DOOR_MODULE = "mokata.swallow"
LEDGER_HEAD = ("total", "pending", "reraise")

_NESTED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
_LOOPS = (ast.For, ast.AsyncFor, ast.While)
_TRY = tuple(t for t in (ast.Try, getattr(ast, "TryStar", None)) if t is not None)


class Refused(Exception):
    """The edit tool will not touch this file; `str()` names the site."""


# ============================================================================ (R) every path

def escapes(stmts) -> bool:
    """Some path leaves the statement list other than by `raise`: a `return` anywhere, or a
    `break`/`continue` not enclosed by a loop inside the list. Nested defs/lambdas/classes are opaque."""
    def rec(node, in_loop):
        for c in ast.iter_child_nodes(node):
            if isinstance(c, _NESTED):
                continue
            if isinstance(c, ast.Return):
                return True
            if isinstance(c, (ast.Break, ast.Continue)) and not in_loop:
                return True
            if rec(c, in_loop or isinstance(c, _LOOPS)):
                return True
        return False
    return rec(ast.Module(body=list(stmts), type_ignores=[]), False)


def terminal(stmts) -> bool:
    return any(is_terminal(s) for s in stmts)


def is_terminal(s) -> bool:
    """`raise` is; `if` only when both branches are; `try` when its `finally` is, or when (body or
    `else`) is and every handler is. Loops, `match` and `with` never are: a context manager's
    `__exit__` may swallow what its body raised (rule attack B6)."""
    if isinstance(s, ast.Raise):
        return True
    if isinstance(s, ast.If):
        return terminal(s.body) and terminal(s.orelse)
    if isinstance(s, _TRY):
        if terminal(s.finalbody):
            return True
        return (terminal(s.body) or terminal(s.orelse)) and all(terminal(h.body) for h in s.handlers)
    return False


def always_raises(body) -> bool:
    """THE definition of (R): every path through the handler body ends in a `raise`."""
    return terminal(body) and not escapes(body)


# ============================================================================ the matcher

def _alias_value(value, aliases):
    return type_names(value, aliases)


def module_aliases(tree) -> dict:
    """Module-level names bound to a broad/interrupt type: `E = Exception`, `E: type = Exception`,
    `E = (OSError, F)` with `F` an alias, `from builtins import Exception as E`; assignments inside a
    top-level `if`/`try` count. Resolved to a fixpoint, so an alias of an alias is seen."""
    stmts = []

    def collect(body):
        for n in body:
            stmts.append(n)
            if isinstance(n, ast.If):
                collect(n.body)
                collect(n.orelse)
            elif isinstance(n, _TRY):
                collect(n.body)
                collect(n.orelse)
                collect(n.finalbody)
                for h in n.handlers:
                    collect(h.body)
    collect(tree.body)
    aliases = {}
    for n in stmts:
        if isinstance(n, ast.ImportFrom) and n.module == "builtins" and n.level == 0:
            for a in n.names:
                if a.asname and a.name in (BROAD | INTERRUPT_NAMES):
                    aliases[a.asname] = {a.name}
    for _ in range(len(stmts) + 1):
        changed = False
        for n in stmts:
            if isinstance(n, ast.Assign):
                targets = [t for t in n.targets if isinstance(t, ast.Name)]
                value = n.value
            elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.value is not None:
                targets, value = [n.target], n.value
            else:
                continue
            names = _alias_value(value, aliases) - {DYNAMIC}
            if names & (BROAD | INTERRUPT_NAMES):
                for t in targets:
                    if aliases.get(t.id) != names:
                        aliases[t.id] = names
                        changed = True
        if not changed:
            break
    return aliases


def type_names(t, aliases) -> set:
    """The type names an `except` clause (or a `suppress(...)` argument) catches. `BARE` for a bare
    clause; `DYNAMIC` for an expression the AST cannot resolve (it is treated as broad)."""
    if t is None:
        return {BARE}
    out = set()
    if isinstance(t, (ast.Tuple, ast.List, ast.Set)):
        for e in t.elts:
            out |= type_names(e, aliases)
    elif isinstance(t, ast.Name):
        out |= aliases.get(t.id, {t.id})
    elif isinstance(t, ast.Attribute):
        out.add(t.attr)
    elif isinstance(t, ast.BinOp) and isinstance(t.op, ast.Add):
        out |= type_names(t.left, aliases) | type_names(t.right, aliases)
    elif isinstance(t, ast.Starred):
        inner = type_names(t.value, aliases)
        out |= inner if isinstance(t.value, (ast.Tuple, ast.List)) else (inner | {DYNAMIC})
    else:
        out.add(DYNAMIC)
    return out


def is_broad(names) -> bool:
    return bool(names & (BROAD | {BARE, DYNAMIC}))


# ============================================================================ per-file analysis

def package_of(rel: str) -> str:
    """`src/<pkg>/…` → `<pkg>`."""
    parts = rel.split("/")
    return parts[1] if len(parts) > 2 and parts[0] == "src" else ""


def _module_package(rel: str) -> list:
    """The dotted package a module lives in, as parts: `src/mokata/a/b.py` → [mokata, a];
    `src/mokata/a/__init__.py` → [mokata, a]."""
    parts = rel.split("/")[1:]
    return parts[:-1]


def resolve_from(rel: str, node: ast.ImportFrom) -> str:
    if node.level == 0:
        return node.module or ""
    pkg = _module_package(rel)
    if node.level - 1 > len(pkg):
        return ""
    base = pkg[:len(pkg) - (node.level - 1)]
    return ".".join(base + ([node.module] if node.module else []))


def door_dots(rel: str) -> str:
    """The relative-import dots that reach `mokata.swallow` from `rel` (inside `src/mokata`)."""
    return "." * len(_module_package(rel))


def is_door_call(stmt, name: str) -> bool:
    return (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
            and isinstance(stmt.value.func, ast.Name) and stmt.value.func.id == name
            and not stmt.value.args and not stmt.value.keywords)


def _bindings(tree, name):
    """Every node that binds `name` anywhere in the module (any scope)."""
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, (ast.Store, ast.Del)):
            out.append(n)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == name:
            out.append(n)
        elif isinstance(n, ast.arg) and n.arg == name:
            out.append(n)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                if a.name == "*" or (a.asname or a.name.split(".")[0]) == name:
                    out.append(n)
                    break
        elif isinstance(n, ast.ExceptHandler) and n.name == name:
            out.append(n)
        elif isinstance(n, (ast.Global, ast.Nonlocal)) and name in n.names:
            out.append(n)
        elif type(n).__name__ in ("MatchAs", "MatchStar") and getattr(n, "name", None) == name:
            out.append(n)
        elif type(n).__name__ == "MatchMapping" and getattr(n, "rest", None) == name:
            out.append(n)
        elif type(n).__name__ in ("TypeVar", "ParamSpec", "TypeVarTuple") and getattr(n, "name", None) == name:
            out.append(n)
    return out


def _is_door_import(rel, node) -> bool:
    return (isinstance(node, ast.ImportFrom) and resolve_from(rel, node) == DOOR_MODULE
            and len(node.names) == 1 and node.names[0].name == "swallowed"
            and node.names[0].asname is None)


def _import_style(tree) -> str:
    """How the module reaches its own package, which decides the door import's spelling:
    "relative" (it has a relative import, so it only ever runs as a package member), "absolute" (it
    imports `mokata…` by name only — it may be run by path, so `from mokata.swallow` it is), or ""
    (it imports nothing from mokata)."""
    absolute = False
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            if n.level > 0:
                return "relative"
            if (n.module or "").split(".")[0] == "mokata":
                absolute = True
        elif isinstance(n, ast.Import):
            if any(a.name.split(".")[0] == "mokata" for a in n.names):
                absolute = True
    return "absolute" if absolute else ""


def _is_script(tree) -> bool:
    """A top-level `if __name__ == "__main__":` block."""
    for n in tree.body:
        if (isinstance(n, ast.If) and isinstance(n.test, ast.Compare)
                and isinstance(n.test.left, ast.Name) and n.test.left.id == "__name__"):
            return True
    return False


class Handler:
    __slots__ = ("rel", "qual", "node", "names", "status", "line")

    def __init__(self, rel, qual, node, names, status):
        self.rel, self.qual, self.node, self.names, self.status = rel, qual, node, names, status
        self.line = node.lineno

    @property
    def site(self):
        return f"{self.rel}:{self.line} {self.qual}"


class FileReport:
    """What the rule sees in one file."""

    def __init__(self, rel, exempt=False):
        self.rel = rel
        self.exempt = exempt        # an exemption row names it (D34): no handler of it is PENDING
        self.pkg = package_of(rel)
        self.door = DOOR.get(self.pkg, "swallowed")
        self.handlers = []          # broad handlers: Handler
        self.interrupts = []        # (Handler, always_raises) for every handler that names an interrupt
        self.door_calls = 0
        self.reds = []              # rule violations, each naming its site
        self.tree = None

    @property
    def pending(self):
        return [h for h in self.handlers if h.status == "PENDING"]

    @property
    def exempted(self):
        return [h for h in self.handlers if h.status == "X"]

    @property
    def row(self):
        """The ledger row: the door calls this file carries once converted."""
        return self.door_calls + len(self.pending)


def _walk_handlers(tree):
    """(qualname, ExceptHandler) for every handler, outermost first."""
    def rec(node, stack):
        for c in ast.iter_child_nodes(node):
            if isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                yield from rec(c, stack + [c.name])
                continue
            if isinstance(c, ast.ExceptHandler):
                yield ".".join(stack) or "<module>", c
            yield from rec(c, stack)
    yield from rec(tree, [])


def _is_suppress(call) -> bool:
    f = call.func
    return ((isinstance(f, ast.Name) and f.id == "suppress")
            or (isinstance(f, ast.Attribute) and f.attr == "suppress"))


def analyze(rel: str, text: str, exempt: bool = False) -> FileReport:
    """The rule over one file's source. Never raises on bad input: a parse failure is a red.
    `exempt`: an exemption row names the file (D34) — its swallowing handlers are counted as exempt
    ("X"), not PENDING, and it is red the moment it imports anything from mokata."""
    rep = FileReport(rel, exempt)
    try:
        tree = ast.parse(text, filename=rel)
    except (SyntaxError, ValueError) as exc:
        rep.reds.append(f"{rel}: does not parse ({type(exc).__name__}) — the rule cannot read it")
        return rep
    rep.tree = tree
    aliases = module_aliases(tree)
    door = rep.door
    first_of_broad = set()
    for qual, h in _walk_handlers(tree):
        names = type_names(h.type, aliases)
        site = f"{rel}:{h.lineno} {qual}"
        if names & (INTERRUPT_NAMES | {BARE}):
            rep.interrupts.append((Handler(rel, qual, h, names, ""), always_raises(h.body)))
        if not is_broad(names):
            continue
        if always_raises(h.body):
            status = "R"
        elif h.body and is_door_call(h.body[0], door):
            status = "D"
            first_of_broad.add(id(h.body[0]))
        else:
            status = "X" if exempt else "PENDING"
        rep.handlers.append(Handler(rel, qual, h, names, status))
        if BARE in names:
            rep.reds.append(f"{site}: bare `except:` — name the exception (the door does not make it legal)")
        elif (rep.pkg == "mokata" and names & {"BaseException"} and status != "R"):
            rep.reds.append(f"{site}: catches BaseException without re-raising on every path — in "
                            f"src/mokata that is only ever cleanup-then-`raise` (the door does not make it legal)")
    # every door call is the first statement of a broad handler
    calls = [n for n in ast.walk(tree) if is_door_call(n, door)]
    rep.door_calls = len(calls)
    for c in calls:
        if id(c) not in first_of_broad:
            rep.reds.append(f"{rel}:{c.lineno}: `{door}()` is not the first statement of a broad "
                            f"`except` — the door belongs there and nowhere else")
    if calls:
        binds = _bindings(tree, door)
        if rep.pkg == "mokata_emit":
            ok = [b for b in binds if isinstance(b, ast.FunctionDef) and b in tree.body]
        else:
            ok = [b for b in binds if _is_door_import(rel, b) and b in tree.body]
        if len(binds) != 1 or len(ok) != 1:
            rep.reds.append(f"{rel}: `{door}` must be bound exactly once, by the door "
                            f"{'copy' if rep.pkg == 'mokata_emit' else 'import'} at the top level — "
                            f"found {len(binds)} binding(s) at line(s) "
                            f"{sorted(getattr(b, 'lineno', 0) for b in binds)}")
        else:
            # A call that runs at import time (not inside a def/lambda) before the binding would
            # raise NameError inside its handler.
            in_defs = {id(n) for d in ast.walk(tree)
                       if isinstance(d, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
                       for n in ast.walk(d)}
            early = [c.lineno for c in calls if id(c) not in in_defs and c.lineno < ok[0].lineno]
            if early:
                rep.reds.append(f"{rel}:{min(early)}: a door call runs at import time before the "
                                f"door is bound (line {ok[0].lineno})")
    if exempt and _import_style(tree):
        rep.reds.append(f"{rel}: has an exemption row because it imports nothing from mokata, but it "
                        f"now imports from mokata — the exemption no longer holds; delete the row and "
                        f"put the door in its handlers")
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and _is_suppress(n):
            for a in n.args:
                if is_broad(type_names(a, aliases)):
                    rep.reds.append(f"{rel}:{n.lineno}: `suppress()` of a broad or unresolvable type "
                                    f"swallows with no `except` for the door to sit in")
                    break
        if isinstance(n, _TRY) and n.finalbody and escapes(n.finalbody):
            rep.reds.append(f"{rel}:{n.lineno}: `return`/`break`/`continue` in a `finally` discards "
                            f"the exception in flight")
    return rep


# ============================================================================ the census

class Census:
    def __init__(self, reports, exempt=()):
        self.reports = {r.rel: r for r in reports}
        self.exempt = frozenset(exempt)     # the exemption rows the census was taken under

    def exempt_rows(self):
        return {rel: len(r.exempted) for rel, r in sorted(self.reports.items()) if r.exempt}

    def handlers(self):
        return [h for r in self.reports.values() for h in r.handlers]

    @property
    def total(self):
        return sum(r.row for r in self.reports.values())

    @property
    def pending(self):
        return sum(len(r.pending) for r in self.reports.values())

    @property
    def reraise(self):
        return sum(1 for h in self.handlers() if h.status == "R")

    def rows(self):
        return {rel: r.row for rel, r in sorted(self.reports.items()) if r.row}

    def reds(self):
        return [x for r in self.reports.values() for x in r.reds]

    def render(self) -> str:
        hs = self.handlers()
        lines = ["", "=" * 78, "X2a CENSUS — every broad exception handler in src/ (both packages)", "=" * 78]
        for pkg in ("mokata", "mokata_emit"):
            p = [h for h in hs if package_of(h.rel) == pkg]
            lines.append(f"{pkg}: broad {len(p)} | re-raise on every path {sum(h.status == 'R' for h in p)}"
                         f" | door {sum(h.status == 'D' for h in p)}"
                         f" | exempt {sum(h.status == 'X' for h in p)}"
                         f" | pending {sum(h.status == 'PENDING' for h in p)}")
        lines.append(f"TOTAL broad {len(hs)} | (R) {self.reraise} | (D) "
                     f"{sum(h.status == 'D' for h in hs)} | pending {self.pending} | ledger total "
                     f"{self.total} in {len(self.rows())} files")
        lines.append(f"forms: bare {sum(BARE in h.names for h in hs)} | tuple/alias/multi "
                     f"{sum(len(h.names) > 1 for h in hs)} | unresolvable {sum(DYNAMIC in h.names for h in hs)}")
        lines.append("-- handlers that can catch an interrupt (printed, not judged unless bare/BaseException):")
        for r in self.reports.values():
            for h, always in r.interrupts:
                lines.append(f"   {'ALWAYS-RAISES' if always else 'SWALLOWS     '} {h.site}  {sorted(h.names)}")
        return "\n".join(lines)


def census_of(files, exempt=()) -> Census:
    """`files`: iterable of (rel, text); `exempt`: the paths the ledger's exemption rows name."""
    exempt = frozenset(exempt)
    return Census([analyze(rel, text, rel in exempt) for rel, text in files], exempt)


# ============================================================================ the ledger

EXEMPT = "exempt"


def render_ledger(census: Census, reasons=None) -> str:
    """`reasons`: {path: reason} for the census's exempt files (each must have one)."""
    reasons = reasons or {}
    out = [f"total\t{census.total}", f"pending\t{census.pending}", f"reraise\t{census.reraise}"]
    for rel in sorted(census.exempt):
        out.append(f"{EXEMPT}\t{rel}\t{census.exempt_rows().get(rel, 0)}\t{reasons[rel]}")
    out += [f"{rel}\t{n}" for rel, n in census.rows().items()]
    return "\n".join(out) + "\n"


def _exempt_lines(text: str):
    """(path, count-text, reason) for every exemption row."""
    for line in text.split("\n"):
        if line.startswith(EXEMPT + "\t"):
            parts = line.split("\t", 3) + ["", "", ""]
            yield parts[1], parts[2], parts[3]


def parse_exempt(text: str) -> dict:
    """{path: reason} — the exemption rows (D34)."""
    return {rel: reason for rel, _n, reason in _exempt_lines(text)}


def parse_ledger(text: str):
    """(head: dict, rows: dict, problems: list)."""
    head, rows, problems = {}, {}, []
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    for i, line in enumerate(lines, 1):
        if i > len(LEDGER_HEAD) and line.startswith(EXEMPT + "\t"):
            continue                    # graded by `grade_ledger` through `_exempt_lines`
        parts = line.split("\t")
        if len(parts) != 2 or not parts[1].isdigit():
            problems.append(f"ledger line {i} is not `name<TAB>count`: {line!r}")
            continue
        key, n = parts[0], int(parts[1])
        if i <= len(LEDGER_HEAD):
            if key != LEDGER_HEAD[i - 1]:
                problems.append(f"ledger line {i} must be `{LEDGER_HEAD[i - 1]}<TAB>N`, not {key!r}")
            head[key] = n
            continue
        if key in rows:
            problems.append(f"ledger row {key} appears twice")
        rows[key] = n
    return head, rows, problems


def grade_ledger(census: Census, ledger_text: str, pending_cap: int) -> list:
    """Every way the tree and its ledger disagree, as messages. Empty means they agree."""
    head, rows, problems = parse_ledger(ledger_text)
    for k in LEDGER_HEAD:
        if k not in head:
            problems.append(f"ledger has no `{k}` line")
    actual = census.rows()
    for rel in sorted(set(rows) | set(actual)):
        want, got = rows.get(rel, 0), actual.get(rel, 0)
        if rel in rows and want == 0:
            problems.append(f"{rel}: a ledger row of 0 — delete the row")
        if got > want:
            problems.append(f"{rel}: {got} swallowing handlers, ledger says {want} — narrow the `except` "
                            f"to what you expect, or raise this row in a reviewed commit (and put "
                            f"`swallowed()` first in the new handler)")
        elif got < want:
            problems.append(f"{rel}: {got} swallowing handlers, ledger says {want} — lower the row "
                            f"(every fall is recorded)")
    if sum(rows.values()) != head.get("total"):
        problems.append(f"ledger rows sum to {sum(rows.values())}, `total` says {head.get('total')}")
    if head.get("total") is not None and head.get("total") != census.total:
        problems.append(f"`total` is {head.get('total')}, the tree has {census.total}")
    if head.get("pending") != census.pending:
        problems.append(f"`pending` is {head.get('pending')}, the tree has {census.pending} handlers "
                        f"without the door — put `swallowed()` first in each")
    if head.get("pending", 0) > pending_cap:
        problems.append(f"`pending` may never exceed {pending_cap} (the census on X2a's base); a new "
                        f"swallow carries the door from its first commit")
    if head.get("reraise") != census.reraise:
        problems.append(f"`reraise` is {head.get('reraise')}, the tree has {census.reraise} handlers "
                        f"that re-raise on every path — record the change")
    if not rows or not head.get("total"):
        problems.append("the ledger is empty — a census that sees nothing proves nothing")
    problems += _grade_exempt(census, ledger_text)
    return problems


def _grade_exempt(census: Census, ledger_text: str) -> list:
    problems, seen = [], set()
    have = census.exempt_rows()
    for rel, n, reason in _exempt_lines(ledger_text):
        if rel in seen:
            problems.append(f"exemption row {rel} appears twice")
        seen.add(rel)
        if not n.isdigit():
            problems.append(f"exemption row {rel}: the handler count {n!r} is not a number")
            continue
        if not reason.strip():
            problems.append(f"exemption row {rel} names no reason — an exemption is its reason")
        if rel not in census.reports:
            problems.append(f"exemption row {rel} is not in the corpus — delete it")
            continue
        if rel not in census.exempt:
            problems.append(f"exemption row {rel}: the census was not taken under it")
            continue
        got, want = have.get(rel, 0), int(n)
        if got == 0:
            problems.append(f"{rel}: no exempt swallowing handler left — delete the exemption row")
        elif got != want:
            problems.append(f"{rel}: {got} exempt swallowing handlers, ledger says {want} — "
                            f"{'an exempt file gains no swallow' if got > want else 'lower the row'}")
        problems += [r for r in census.reports[rel].reds if "exemption no longer holds" in r]
    for rel in sorted(census.exempt - seen):
        if rel in census.reports:
            problems.append(f"{rel} is exempt in the census but has no exemption row")
    return problems


# ============================================================================ the edit tool

_DOOR_LINE = re.compile(r"^[ \t]*_?swallowed\(\)(\r\n|\r|\n)$")


def split_lines(text: str) -> list:
    """Physical lines, keeping their ends, split exactly where Python's tokenizer splits: on `\\r\\n`,
    `\\n` and `\\r` — never on a form feed or a Unicode line separator."""
    return re.findall(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$", text)


def _first_line(stmt) -> int:
    decos = getattr(stmt, "decorator_list", None) or []
    return min([stmt.lineno] + [d.lineno for d in decos])


def plan(rel: str, text: str):
    """[(line_index_to_insert_before, line_text)] for one file, or raises Refused. Pure."""
    rep = analyze(rel, text)
    if rep.tree is None:
        raise Refused(rep.reds[0])
    if rep.reds:
        raise Refused("; ".join(rep.reds))
    pend = rep.pending
    if not pend:
        return []
    lines = split_lines(text)
    door = rep.door
    tree = rep.tree
    if rep.pkg == "mokata_emit":
        defs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == door]
        if len(defs) != 1:
            raise Refused(f"{rel}: has no module-level `def {door}` — the pinned copy of the door "
                          f"must be there before its calls")
    elif rep.pkg != "mokata":
        raise Refused(f"{rel}: not in a package the door serves")
    elif not _import_style(tree) and _is_script(tree):
        raise Refused(f"{rel}: a script that imports nothing from mokata — it is run by path or copied "
                      f"out of the package, where a door import would raise inside the handler; it "
                      f"needs a ruling (a pinned copy, as `mokata_emit` carries, or an exemption)")
    else:
        others = [b for b in _bindings(tree, door) if not (_is_door_import(rel, b) and b in tree.body)]
        if others:
            raise Refused(f"{rel}:{getattr(others[0], 'lineno', 0)}: already binds `{door}` other than "
                          f"by the door import")
    inserts = []
    for h in pend:
        node = h.node
        b0 = node.body[0]
        first = _first_line(b0)
        if first == node.lineno:
            raise Refused(f"{h.site}: one-line handler — split it by hand first")
        if any(l.rstrip("\r\n").endswith("\\") for l in lines[node.lineno - 1:first - 1]):
            raise Refused(f"{h.site}: backslash-continued header — fix it by hand first")
        body_line = lines[first - 1]
        indent = body_line[:len(body_line) - len(body_line.lstrip(" \t\f"))]
        if len(indent.encode("utf-8")) != b0.col_offset:
            raise Refused(f"{h.site}: the body's first statement does not start its own line")
        eol = re.search(r"(\r\n|\r|\n)$", lines[first - 2]).group(1)
        inserts.append((first - 1, f"{indent}{door}(){eol}"))
    if rep.pkg == "mokata" and not any(_is_door_import(rel, b) and b in tree.body
                                        for b in _bindings(tree, door)):
        body = tree.body
        i = 0
        if (body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)):
            i = 1
        while i < len(body) and isinstance(body[i], ast.ImportFrom) and body[i].module == "__future__":
            i += 1
        if i:
            end = body[i - 1].end_lineno
            if i < len(body) and _first_line(body[i]) <= end:
                raise Refused(f"{rel}:{end}: the import point shares a line with another statement")
            at = end
        else:
            at = _first_line(body[0]) - 1
        eol_src = lines[at - 1] if at else lines[0]
        m = re.search(r"(\r\n|\r|\n)$", eol_src)
        if not m:
            raise Refused(f"{rel}: the import point has no line end")
        src = ("mokata." if _import_style(tree) == "absolute" else door_dots(rel))
        inserts.append((at, f"from {src}swallow import swallowed{m.group(1)}"))
    return inserts


def _strip(tree, rel, door, inserted_lines: set):
    """Remove exactly the inserted door statements (at `inserted_lines`) and the one import."""
    removed = 0
    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody", "handlers"):
            seq = getattr(node, field, None)
            if not isinstance(seq, list):
                continue
            keep = []
            for s in seq:
                if getattr(s, "lineno", None) in inserted_lines and (
                        is_door_call(s, door) or (isinstance(s, ast.ImportFrom) and _is_door_import(rel, s))):
                    removed += 1
                    continue
                keep.append(s)
            setattr(node, field, keep)
    return removed


def convert(rel: str, text: str):
    """(new_text, inserted_line_numbers_in_new) — or raises Refused. Proves purity before returning."""
    inserts = plan(rel, text)
    if not inserts:
        return text, []
    lines = split_lines(text)
    new = list(lines)
    for at, line in sorted(inserts, key=lambda x: x[0], reverse=True):
        new.insert(at, line)
    new_text = "".join(new)
    # new line numbers of the inserted lines (1-based)
    order = sorted(inserts, key=lambda x: x[0])
    inserted = [at + k + 1 for k, (at, _l) in enumerate(order)]
    prove(rel, text, new_text, inserted)
    return new_text, inserted


def prove(rel: str, old: str, new: str, inserted: list) -> None:
    """The purity proof. Raises Refused unless all three hold (each is graded on its own by a test,
    so no one of them hides behind another):
      1. `prove_lines`: the line diff is insert-only, and every inserted line is exactly the door call
         or the door import;
      2. `prove_ast`: the new module minus exactly the statements at those lines is `ast.dump`-equal
         to the old (the design's proof);
      3. the new module has no pending handler and no red."""
    prove_lines(rel, old, new, inserted)
    prove_ast(rel, old, new, inserted)
    after = analyze(rel, new)
    if after.reds or after.pending:
        raise Refused(f"{rel}: after the edit: {len(after.pending)} pending, reds {after.reds[:3]}")


def prove_lines(rel: str, old: str, new: str, inserted: list) -> None:
    old_lines, new_lines = split_lines(old), split_lines(new)
    ins = set(inserted)
    rest = [l for i, l in enumerate(new_lines, 1) if i not in ins]
    if rest != old_lines:
        raise Refused(f"{rel}: the edit is not insert-only")
    door = DOOR.get(package_of(rel), "swallowed")
    imp = re.compile(r"^from (\.+|mokata\.)swallow import swallowed(\r\n|\r|\n)$")
    for i in inserted:
        line = new_lines[i - 1] if 0 < i <= len(new_lines) else ""
        if not (_DOOR_LINE.match(line) and line.strip() == f"{door}()") and not imp.match(line):
            raise Refused(f"{rel}:{i}: inserted line is neither the door call nor its import: {line!r}")


def prove_ast(rel: str, old: str, new: str, inserted: list) -> None:
    door = DOOR.get(package_of(rel), "swallowed")
    try:
        new_tree = ast.parse(new)
    except SyntaxError as exc:
        raise Refused(f"{rel}: the edit does not parse ({exc.msg})")
    removed = _strip(new_tree, rel, door, set(inserted))
    if removed != len(inserted):
        raise Refused(f"{rel}: {len(inserted)} lines inserted, {removed} door statements found at them")
    if ast.dump(new_tree) != ast.dump(ast.parse(old)):
        raise Refused(f"{rel}: purity proof failed — the edit changed more than the door")


# ============================================================================ CLI

def _rel_of(path: str, root: str) -> str:
    return os.path.relpath(os.path.abspath(path), root).replace(os.sep, "/")


def _src_files(root: str):
    """Every `.py` that ships under ROOT/src, through the corpus door (`_support.iter_files`): this
    checkout is answered from git (SHIPS: tracked plus not-ignored new files), a tree outside it (a
    fixture or a scratch copy) is walked with nested checkouts pruned."""
    import _support
    src = os.path.join(root, "src")
    return sorted(("src/" + rel, ab) for rel, ab in _support.iter_files(src, _support.SHIPS)
                  if rel.endswith(".py"))


def _read(p):
    with open(p, "rb") as fh:
        return fh.read().decode("utf-8")


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="X2a: put the swallow door into every pending handler.")
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    help="tree root holding src/ (default: this checkout)")
    ap.add_argument("--apply", action="store_true", help="write the edit (default: dry run)")
    ap.add_argument("--ledger", metavar="PATH", help="write the ledger from the post-edit census")
    ap.add_argument("--allow-rise", action="store_true", help="let --ledger raise `total`")
    ap.add_argument("paths", nargs="*", help="files to edit (default: every .py under ROOT/src)")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    files = ([(_rel_of(p, root), p) for p in a.paths] if a.paths else _src_files(root))
    old_ledger = _read(a.ledger) if a.ledger and os.path.exists(a.ledger) else ""
    reasons = parse_exempt(old_ledger)      # an exempt file is skipped, its row carried (D34)
    changed, refused, results = 0, [], {}
    for rel, p in files:
        text = _read(p)
        if rel in reasons:
            results[rel] = text
            continue
        try:
            new, inserted = convert(rel, text)
        except Refused as exc:
            refused.append(str(exc))
            results[rel] = text
            continue
        results[rel] = new
        if inserted:
            changed += 1
            if a.apply:
                with open(p, "wb") as fh:
                    fh.write(new.encode("utf-8"))
    for r in refused:
        print("REFUSED", r)
    print(f"{'applied' if a.apply else 'would change'}: {changed} files; refused: {len(refused)}")
    if a.ledger:
        # the ledger describes the tree as it is on disk after this run: converted with --apply,
        # as it was without
        census = census_of([(rel, results[rel] if (a.apply and rel in results) else _read(p))
                            for rel, p in _src_files(root)], reasons)
        if old_ledger and not a.allow_rise:
            head, _rows, _p = parse_ledger(old_ledger)
            if head.get("total") is not None and census.total > head["total"]:
                print(f"REFUSED --ledger: total would rise {head['total']} -> {census.total}; "
                      f"pass --allow-rise and say why in the commit")
                return 1
            old_ex = {rel: n for rel, n, _r in _exempt_lines(old_ledger)}
            for rel, n in census.exempt_rows().items():
                if old_ex.get(rel, "").isdigit() and n > int(old_ex[rel]):
                    print(f"REFUSED --ledger: exempt {rel} would rise {old_ex[rel]} -> {n}")
                    return 1
        with open(a.ledger, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(render_ledger(census, reasons))
        print(f"ledger: total {census.total}, pending {census.pending}, reraise {census.reraise}")
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
