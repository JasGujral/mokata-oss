"""0.0.27 P13 — what a recorded TEST ID names: one spelling of a test's identity, the Python AST
that locates it, and the content stamp that ties a recorded outcome to the test as it was.

A test is identified by its FULL id `path::Class::name` (pytest's node id, the parametrisation
`[…]` stripped). Every spelling of one file is one path: `\\` separators, `./`, `//` and `..`
segments are normalised here (`test_path_of`); the trace then keys the path on the spelling git
reports (case included). A dotted segment after the path (`path::TestX.test_a`) is a class
qualifier, never dropped.

`py_test_defs` reads a Python test file's AST — fresh from its text — and says, for every name
bound where a runner collects tests, how many times it is bound, whether a runner would COLLECT it
(and why not), and a content STAMP of the test as written: its own source with its decorators,
plus the non-test code of its scopes and the conftest.py files on its path (`stamp_of`). A proof
recorded under one stamp does not survive an edit that changes it (`@skip`, `assert 0`,
`__test__ = False`, a changed helper, a new autouse fixture).

`qualify_ids` turns a bare name into its full id ONLY from the test runner's own report of what it
ran (`runner_ids`), and a dotted unittest id only from the module it names — never a guess.

Light on purpose: the record path (hooks, the MCP gate, the CLI) imports it.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import ast
import hashlib
import os
import posixpath
import re
import stat
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

_PARAM = re.compile(r"\[.*\]$")
_SEG = re.compile(r"::|\.")
_SOURCE_EXT = (".py", ".ts", ".js", ".go")
#: a class-level / module-level assignment that changes what a runner collects
_COLLECT_NAMES = ("__test__", "pytestmark")


# ----------------------------------------------------------------------------------- the id itself

def test_param_of(test_id: str) -> str:
    """`test_x[a-b]` → `a-b`; "" when the id carries no parametrisation."""
    m = _PARAM.search(test_id.strip())
    return m.group(0)[1:-1] if m else ""


def _segments(test_id: str) -> Tuple[str, List[str]]:
    """`(raw path part or "", [qualifier…, name])` of an id, parametrisation stripped."""
    base = _PARAM.sub("", test_id.strip())
    head, sep, rest = base.partition("::")
    if sep and _looks_like_path(head):
        return head, [p for p in _SEG.split(rest) if p]
    return "", [p for p in re.split(r"::|\.|/|\\", base) if p]


def _looks_like_path(head: str) -> bool:
    return "/" in head or "\\" in head or head.endswith(_SOURCE_EXT)


def test_name_of(test_id: str) -> str:
    """`tests/test_x.py::TestA::test_y[case]` → `test_y`; `test_y` → `test_y`; a dotted id's last
    segment (`tests.test_x.TestA.test_y` → `test_y`)."""
    _p, segs = _segments(test_id)
    return segs[-1] if segs else _PARAM.sub("", test_id.strip())


def test_qualifier_of(test_id: str) -> str:
    """`tests/t.py::TestA::Inner::test_x[c]` (or `…::TestA.Inner.test_x`) → `TestA.Inner`; "" when
    the id names no class, or names no file."""
    p, segs = _segments(test_id)
    return ".".join(segs[:-1]) if p else ""


def test_key_of(test_id: str) -> str:
    """The QUALIFIED definition key an id names within its file: `TestA.test_x` / `test_y`."""
    q, n = test_qualifier_of(test_id), test_name_of(test_id)
    return f"{q}.{n}" if q else n


def normalise_path(head: str) -> str:
    """One spelling of a repo-relative path a person or a tool typed: `/` separators, `.` and
    empty segments dropped, `..` folded (`tests/../tests//./x.py` → `tests/x.py`). A path that
    climbs out of the repo or is absolute is returned as typed after the separator change — it
    then locates nothing."""
    from .repo_paths import as_name
    head = str(as_name(head.strip()))     # a test id crosses in: a CLI / MCP argument
    if head.startswith("/") or re.match(r"^[A-Za-z]:", head):
        return head
    norm = posixpath.normpath(head)
    return head if norm == ".." or norm.startswith("../") else norm


def test_path_of(test_id: str) -> str:
    """The file a test id names, normalised (`normalise_path`); "" for a bare / dotted id."""
    p, _segs = _segments(test_id)
    return normalise_path(p) if p else ""


def test_label_of(test_id: str, path: Optional[str] = None) -> str:
    """A test's IDENTITY — `path::Class::name` in one spelling (`path` given: the resolved file
    the trace located); a bare id is its own (non-proving) label."""
    path = test_path_of(test_id) if path is None else path
    if not path:
        return _PARAM.sub("", test_id.strip())
    return f"{path}::{test_key_of(test_id).replace('.', '::')}"


# ----------------------------------------------------------------------------- the AST locator

_COMPOUND = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try) + \
    ((ast.TryStar,) if hasattr(ast, "TryStar") else ()) + \
    ((ast.Match,) if hasattr(ast, "Match") else ())


def _bound_names(target: Any) -> List[str]:
    """The plain names an assignment / loop / with / del target binds (tuples unpacked)."""
    out: List[str] = []
    todo = [target]
    while todo:
        t = todo.pop()
        if isinstance(t, ast.Name):
            out.append(t.id)
        elif isinstance(t, (ast.Tuple, ast.List)):
            todo.extend(t.elts)
        elif isinstance(t, ast.Starred):
            todo.append(t.value)
    return out


def _is_false(node: Any) -> bool:
    return isinstance(node, ast.Constant) and node.value is False


def _deco_text(d: Any) -> str:
    return ast.unparse(d)


def _dump(node: Any) -> str:
    """A node's structure without positions — formatting, comments and blank lines never change
    it; a changed statement, decorator, docstring or helper does."""
    return ast.dump(node, include_attributes=False)


def _is_test_node(node: Any) -> bool:
    """A test def (`test*`) or a class holding tests — the parts of a scope that are OTHER tests,
    left out of a test's stamp so editing a sibling test never re-opens this one's proof."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return node.name.startswith("test")
    if isinstance(node, ast.ClassDef):
        return any(_is_test_node(n) for n in node.body)
    return False


def py_test_defs(text: Optional[str]) -> Optional[Dict[str, Any]]:
    """Every name a Python file BINDS where a test runner collects tests — the module body and
    class bodies (nested classes too), through compound statements (every arm), never inside a
    function — parsed fresh from `text` with `ast`. None when the text does not parse.

    `{"keys": {key: [line, …]}, "funcs": [(key, line, end)], "stars": {scope, …},
      "uncollected": {key: why}, "stamps": {key: sha256}}`:

      * a def, class, import, assignment, loop/with/except target and `del` each count as a
        binding — a name rebound anywhere in its scope is bound more than once, never unique;
      * `stars`: the scopes (`""` module, `TestA.`) a `from x import *` can rebind anything in;
      * `uncollected`: test functions a runner would NOT collect, with the reason — a class that
        is neither `Test*` nor derived, a class with `__init__`, `__test__ = False` (class or
        module), a `fixture` decorator, a def under `if __name__ …`;
      * `stamps`: each function's content stamp — the AST (no positions: formatting and comments
        never count) of the def with its decorators, plus every NON-test statement of its scopes:
        the module's helpers, imports, constants and `__test__` / `pytestmark`, and each enclosing
        class's header, `setUp`, helpers and marks. Sibling tests are left out.

    An explicit stack — a pathologically nested file never recurses this walk."""
    if text is None:
        return None
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    # the code a test RUNS WITH besides its own def — the module's non-test statements (helpers,
    # imports, constants, `__test__` / `pytestmark`) — as AST, so formatting and comments never
    # count but a changed helper does (K4)
    module_shared = "\n".join(_dump(n) for n in tree.body if not _is_test_node(n))

    keys: Dict[str, List[int]] = {}
    funcs: List[Tuple[str, int, int]] = []
    stars: Set[str] = set()
    uncollected: Dict[str, str] = {}
    stamps: Dict[str, str] = {}
    module_off = any(isinstance(n, ast.Assign) and "__test__" in _bound_names(n.targets[0])
                     and _is_false(n.value) for n in tree.body)
    # (body, prefix, why-not-collected-or-"", headers so far)
    stack: List[Tuple[List[Any], str, str, Tuple[str, ...]]] = [
        (list(tree.body), "", "the module sets __test__ = False" if module_off else "",
         (module_shared,))]
    while stack:
        body, prefix, why, headers = stack.pop()
        for node in body:
            line = int(getattr(node, "lineno", 0) or 0)
            names: List[str] = []
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                names = [node.name]
                key, end = prefix + node.name, int(node.end_lineno or line)
                funcs.append((key, line, end))
                stamps[key] = hashlib.sha256("\n".join(headers + (_dump(node),))
                                             .encode("utf-8")).hexdigest()
                fwhy = why
                if not fwhy and any("fixture" in _deco_text(d) for d in node.decorator_list):
                    fwhy = "a fixture, not a test"
                if fwhy:
                    uncollected[key] = fwhy
            elif isinstance(node, ast.ClassDef):
                names = [node.name]
                body_ = list(node.body)
                cwhy = why
                if not cwhy and not node.name.startswith("Test") and not node.bases:
                    cwhy = f"class {node.name} is neither Test* nor derived from a test case"
                if not cwhy and any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                                    and n.name == "__init__" for n in body_):
                    cwhy = f"class {node.name} has __init__"
                if not cwhy and any(isinstance(n, ast.Assign) and "__test__" in _bound_names(
                        n.targets[0]) and _is_false(n.value) for n in body_):
                    cwhy = f"class {node.name} sets __test__ = False"
                shared = _dump(ast.ClassDef(
                    name=node.name, bases=node.bases, keywords=node.keywords, body=[],
                    decorator_list=node.decorator_list,
                    **({"type_params": []} if "type_params" in ast.ClassDef._fields else {})
                    )) + "\n".join(
                    _dump(n) for n in body_ if not _is_test_node(n))
                stack.append((body_, f"{prefix}{node.name}.", cwhy, headers + (shared,)))
            elif isinstance(node, ast.Assign):
                names = [n for t in node.targets for n in _bound_names(t)]
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
                names = _bound_names(node.target)
            elif isinstance(node, ast.Delete):
                names = [n for t in node.targets for n in _bound_names(t)]
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for al in node.names:
                    if al.name == "*":
                        stars.add(prefix)
                    else:
                        names.append(al.asname or al.name.split(".")[0])
            if isinstance(node, _COMPOUND):
                inner = why
                if isinstance(node, ast.If) and "__name__" in _deco_text(node.test):
                    inner = why or "defined under `if __name__ …` — never collected"
                if isinstance(node, (ast.For, ast.AsyncFor)):
                    names += _bound_names(node.target)
                if isinstance(node, (ast.With, ast.AsyncWith)):
                    names += [n for it in node.items if it.optional_vars is not None
                              for n in _bound_names(it.optional_vars)]
                stack.append((list(node.body), prefix, inner, headers))
                for field in ("orelse", "finalbody"):
                    stack.append((list(getattr(node, field, None) or ()), prefix, why, headers))
                for h in getattr(node, "handlers", None) or ():
                    if getattr(h, "name", None):
                        names.append(h.name)
                    stack.append((list(h.body), prefix, why, headers))
                for c in getattr(node, "cases", None) or ():
                    stack.append((list(c.body), prefix, why, headers))
            for n in names:
                keys.setdefault(prefix + n, []).append(line)
    return {"keys": keys, "funcs": sorted(funcs), "stars": stars, "uncollected": uncollected,
            "stamps": stamps}


def file_stamp(text: str) -> str:
    """The content stamp of a non-Python test file — the whole file (no finer AST here)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def conftests_of(rel: str) -> List[str]:
    """The conftest.py files pytest loads for a test file: one per directory from the root down
    to the file's own (`a/b/test_x.py` → conftest.py, `a/conftest.py`, `a/b/conftest.py`)."""
    parts = rel.split("/")[:-1]
    return ["/".join(parts[:i] + ["conftest.py"]) for i in range(len(parts) + 1)]


def _conftest_part(text: Optional[str]) -> str:
    if text is None:
        return "-"
    try:
        return _dump(ast.parse(text))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return file_stamp(text)


def stamp_of(rel: str, text: Optional[str], key: str,
             read: Optional[Callable[[str], Optional[str]]] = None,
             defs: Optional[Dict[str, Any]] = None, real: Optional[str] = None) -> Optional[str]:
    """The stamp of `key` in file `rel` as `text` holds it now — the test's own AST, its scopes'
    non-test code, and (`read` given: how to read a file of the same tree) every conftest.py
    on its path (K4: an autouse fixture added there changes what the test runs). None when it
    cannot be named. `real` (the id's `stamp_target`) adds the conftest.py files of the directories
    the file REALLY lives in (`_conftest_union`). 0.0.30 F5: `read` given, the runner's config files
    at the repository root (`RUNNER_CONFIGS`) are in it too — an option added to `pytest.ini` between
    RED and GREEN changes what ran. OUT OF REACH, disclosed: code the test imports from other
    modules, plugins installed in the environment, and the code under test."""
    if text is None:
        return None
    if rel.endswith(".py"):
        defs = py_test_defs(text) if defs is None else defs
        own = None if defs is None else defs["stamps"].get(key)
    else:
        own = file_stamp(text)
    if own is None or read is None:
        return own
    parts = [own] + [_conftest_part(read(c)) for c in _conftest_union(rel, real)]
    parts += [f"{name}:{_config_part(read(name))}" for name in RUNNER_CONFIGS]
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


#: 0.0.30 F5 (PROOF-SYMLINK-REPOINT) — the runner's own config files at the repository root, part of
#: every stamp (`stamp_of`) and of the run bracket (`test_runs._run_bracket`).
RUNNER_CONFIGS = ("pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini")


def _config_part(text: Optional[str]) -> str:
    """A config file's bytes as they are — an ini is not Python, so no AST folding."""
    return "-" if text is None else file_stamp(text)


def _conftest_union(rel: str, real: Optional[str]) -> List[str]:
    """The conftest.py files of the TYPED path, then those of the REAL path (`stamp_target`) that
    the typed ones do not already name (by `fold_component` per component) — 0.0.28 E2 (L3): a
    link `tests/alias.py -> ../other/test_a.py` runs under `other/conftest.py` too. For a path with
    no link on it the two lists fold equal and the stamp is the one it always was."""
    typed = conftests_of(rel)
    if not real or real in TARGET_STATES:
        return typed
    seen = {_fold_path(c) for c in typed}
    return typed + [c for c in conftests_of(real) if _fold_path(c) not in seen]


def fs_folds_case(root: str) -> bool:
    """Whether THIS filesystem folds case — probed, never read from git's `core.ignorecase`
    (K3: a repo can say false on a volume that folds). 0.0.28 C3: the one probe,
    `fs_identity.folds_case` (an existing entry's flipped spelling stat-ed as the same file)."""
    from .fs_identity import folds_case
    return folds_case(root)


# ------------------------------------------------------- the target a proof is bound to (0.0.28 E2)

#: What `stamp_target` answers when there is no repo-relative real file: the path resolves outside
#: the repository's real root, or it cannot be resolved (dangling link, link loop, not a regular file,
#: any OSError, a `..` the OS walks through a link differently from the lexical spelling).
OUTSIDE, UNRESOLVED = "outside", "unresolved"
TARGET_STATES = (OUTSIDE, UNRESOLVED)


def _fold_path(rel: str) -> Tuple[str, ...]:
    from mokata_emit import fold_component
    try:
        return tuple(fold_component(c) for c in rel.split("/"))
    except (ValueError, TypeError):
        return tuple(rel.split("/"))


def raw_path_of(test_id: str) -> str:
    """The file part of a test id AS TYPED — separators made `/`, nothing else folded (a `..` is kept:
    the OS walks it through a link, `normalise_path` folds it lexically). "" for a bare id."""
    from .repo_paths import as_name
    p, _segs = _segments(test_id)
    return str(as_name(p.strip())) if p else ""


def stamp_target(root: str, rel: str) -> str:
    """THE target a recorded outcome is bound to — ONE function for the writer (`test_runs`, when
    the record is written) and the reader (`ide/proof.py`, at trace): the repo-relative REAL file
    `rel` opens, spelled as the disk spells it (`fs_identity.disk_rel`), or `OUTSIDE` / `UNRESOLVED`.
    Never an absolute path: run history leaves the machine in session bundles.

    `rel` is the path as TYPED (`raw_path_of`). It must open a regular file (`os.stat`, links
    followed); the real path is then found inside the repo's real root by file identity. A typed `..`
    must name the same file the lexical spelling names, else `UNRESOLVED`. A real file in the repo's
    private stores (`.git/`, `.mokata/`, by any folded spelling) is `OUTSIDE` (0.0.29 H3)."""
    if not rel:
        return UNRESOLVED
    base = os.path.realpath(root)
    full = rel if os.path.isabs(rel) else os.path.join(base, *rel.split("/"))
    try:
        if not stat.S_ISREG(os.stat(full).st_mode):
            return UNRESOLVED
        if ".." in rel.split("/"):
            norm = normalise_path(rel)
            lexical = norm if os.path.isabs(norm) else os.path.join(base, *norm.split("/"))
            if not os.path.samefile(full, lexical):
                return UNRESOLVED
        real = os.path.realpath(full)
    except (OSError, ValueError):
        return UNRESOLVED
    from .fs_identity import disk_rel
    got = disk_rel(base, real)
    if got is None:
        return OUTSIDE
    below, tail, _deepest = got
    if tail or not below:
        return UNRESOLVED
    from mokata_emit import is_private_name
    try:
        if is_private_name(below[0]):
            return OUTSIDE                    # a link into `.git/`/`.mokata/` is not the repo's code (H3)
    except (ValueError, TypeError):
        return OUTSIDE                        # a name that cannot be folded: fail closed
    return "/".join(below)


def same_target(root: str, a: Optional[str], b: Optional[str]) -> bool:
    """Do two recorded targets name one file? Exact, or — only where the directory that holds the
    file folds case (`fs_identity.folds_case`, probed there, never at the root alone) — equal per
    component by `fold_component`. `OUTSIDE` / `UNRESOLVED` / nothing equal nothing."""
    if not a or not b or a in TARGET_STATES or b in TARGET_STATES:
        return False
    if a == b:
        return True
    if len(a.split("/")) != len(b.split("/")) or _fold_path(a) != _fold_path(b):
        return False
    from .fs_identity import folds_case
    here = os.path.dirname(os.path.join(os.path.realpath(root), *b.split("/")))
    return folds_case(here)


# ------------------------------------------------------------------ write-time qualification

def _read(root: str, rel: str) -> Optional[str]:
    try:
        with open(os.path.join(root, *rel.split("/")), encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


def tracked_ending(root: str, rel: str) -> List[str]:
    """The tracked files whose path ENDS in `/<rel>` — a rootdir-relative path's candidates, from
    ONE pathspec query of git's index (no filesystem walk). [] without git, or for a path that
    carries glob characters (it cannot be asked literally)."""
    from . import git_parse
    import subprocess
    from .quiet_spawn import hidden
    if not rel or any(c in rel for c in "*?[]") or rel.startswith("/"):
        return []
    try:
        p = subprocess.run(git_parse.argv(root, "ls-files", "-z", "--", f":(glob)**/{rel}"),
                           env=git_parse.env(root), 
                           capture_output=True, stdin=subprocess.DEVNULL, **hidden())
    except OSError:
        return []
    if p.returncode != 0:
        return []
    return [x for x in p.stdout.decode("utf-8", "replace").split("\0") if x]


def _module_hits(root: str, dotted: str, parsed: Dict[str, Optional[Dict[str, Any]]]) -> Set[str]:
    """The full ids a dotted unittest id names: `pkg.test_mod.TestA.test_x` → `pkg/test_mod.py`
    (from the repo root, where `python -m unittest` runs) binding `TestA.test_x` once and
    collecting it. The id NAMES its module; nothing is searched for."""
    segs = [x for x in dotted.split(".") if x]
    hits: Set[str] = set()
    for i in range(1, len(segs)):
        mod = "/".join(segs[:i]) + ".py"
        if mod not in parsed:
            parsed[mod] = py_test_defs(_read(root, mod))
        d = parsed[mod]
        key = ".".join(segs[i:])
        if d and len(d["keys"].get(key, [])) == 1 and key not in d["uncollected"]:
            hits.add(f"{mod}::{key.replace('.', '::')}")
    return hits


def qualify_ids(root: str, ids: Iterable[str], reported: Iterable[str] = ()) -> Dict[str, str]:
    """`{recorded id: full id}` — K1 (coordinator ruling): an id is qualified ONLY from what names
    it outright, never from a guess about which file the runner looked in:

      * a BARE name: from the test runner's own report of what it ran (`reported`: pytest node
        ids, `runner_ids`) — exactly one reported test of that name;
      * a DOTTED unittest id: from the module it names (`_module_hits`) — exactly one split.

    An id with no such answer, or with several, keeps its spelling and never proves."""
    parsed: Dict[str, Optional[Dict[str, Any]]] = {}
    labels: Set[str] = set()
    for r in reported:
        if not isinstance(r, str) or not r.strip():
            continue
        if test_path_of(r):
            labels.add(test_label_of(r))
        else:
            got = _module_hits(root, _PARAM.sub("", r.strip()), parsed)
            labels |= got if len(got) == 1 else set()
    out: Dict[str, str] = {}
    for tid in ids:
        if not isinstance(tid, str) or test_path_of(tid) or not tid.strip():
            continue
        base = _PARAM.sub("", tid.strip())
        param = tid.strip()[len(base):]
        if "." in base:
            hits = _module_hits(root, base, parsed)
        else:
            hits = {lb for lb in labels if test_name_of(lb) == base}
        if len(hits) == 1:
            out[tid] = next(iter(hits)) + param
    return out


_NODE = re.compile(r"(?<![\w./\\-])([\w./\\-]+\.py(?:::[^\s:]+)+)")


def runner_ids(text: str) -> List[str]:
    """The test ids a runner REPORTED, read from its own output: pytest's `-rA` / `-v` /
    `--collect-only -q` text (every `path.py::…` node id in it), or a JUnit XML report (each
    `<testcase>`: its `file` + `classname` + `name`, or the dotted `classname.name`). A report
    that declares a DOCTYPE or entities is refused (nothing is read from it)."""
    t = text.lstrip()
    if not t.startswith("<"):
        return sorted({m.group(1) for m in _NODE.finditer(text)})
    if "<!DOCTYPE" in t or "<!ENTITY" in t:
        return []
    import xml.etree.ElementTree as ET   # noqa: S405 — no DOCTYPE / entities (refused above)
    try:
        tree = ET.fromstring(t)  # noqa: S314
    except ET.ParseError:
        return []
    out: Set[str] = set()
    for tc in tree.iter("testcase"):
        name, cls, fil = tc.get("name") or "", tc.get("classname") or "", tc.get("file") or ""
        if not name:
            continue
        if fil and fil.endswith(".py"):
            path = normalise_path(fil)
            mod = path[:-3].replace("/", ".")
            quals = cls[len(mod):].strip(".") if cls.startswith(mod) else ""
            out.add(f"{path}::" + "::".join([q for q in quals.split(".") if q] + [name]))
        elif cls:
            out.add(f"{cls}.{name}")
    return sorted(out)


# ============================================================================ TR-3: runner reports
#
# 0.0.30 lane B — a test is RED only when the RUNNER says so (B §3.3). One streaming scanner per
# runner reads the run's output a line at a time (bounded memory at any output size: nothing is kept
# but the verdicts of the ids asked about and a ran-count), matching an id by EXACT token — never a
# substring (`::test_x` does not match `::test_x_other`). Recorded fixture outputs of every runner
# live in `tests/fixtures/runner_reports/`.

#: The runners mokata reads a report from. Any other runner's result is recorded `basis: exit-code`
#: and never opens the TDD gate.
RUNNERS = ("pytest", "unittest", "jest", "vitest", "go", "cargo")

#: Exit codes that are the runner's own "nothing was tested" — never RED (pytest: 2 interrupted /
#: collection error, 3 internal error, 4 usage or not found, 5 no tests collected).
NOT_A_FAILURE_RC = {"pytest": (2, 3, 4, 5)}

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def runner_of(argv: Iterable[str]) -> Optional[str]:
    """Which of `RUNNERS` an argv runs, or None (`pytest`, `python -m pytest`, `python -m unittest`,
    `npx jest`, `vitest run`, `go test`, `cargo test`)."""
    words = [w for w in argv if isinstance(w, str)]
    names = [re.split(r"[\\/]", w)[-1].lower().removesuffix(".exe").removesuffix(".cmd")
             for w in words]
    for i, n in enumerate(names):
        if n in ("pytest", "py.test"):
            return "pytest"
        if n == "-m" and i + 1 < len(names):
            mod = names[i + 1]
            if mod == "pytest":
                return "pytest"
            if mod == "unittest":
                return "unittest"
        if n in ("jest", "vitest"):
            return n
        if n == "go" and i + 1 < len(names) and names[i + 1] == "test":
            return "go"
        if n == "cargo" and i + 1 < len(names) and names[i + 1] == "test":
            return "cargo"
    return None


class ReportScan:
    """Reads one runner's output line by line: which of `ids` it reported FAILED (or errored) and
    which PASSED, how many tests it says ran, and whether it reported a collection/import failure."""

    _PYTEST_LINE = re.compile(r"^(FAILED|ERROR|PASSED|XPASS|XFAIL)\s+(\S+)")
    _PYTEST_V = re.compile(r"^(\S+::\S+)\s+(PASSED|FAILED|ERROR)\b")
    _PYTEST_SUM = re.compile(r"(\d+)\s+(passed|failed|errors?)\b")
    _PYTEST_END = re.compile(r"^=*\s*\d+ \w+.* in [\d.]+s\b")
    _UT_LINE = re.compile(r"^(FAIL|ERROR):\s+(\S+)\s+\(([^)]+)\)")
    _UT_RAN = re.compile(r"^Ran\s+(\d+)\s+tests?\b")
    _UT_OK = re.compile(r"^(\S+)\s+\(([^)]+)\)\s+\.\.\.\s+ok\b")
    _JEST_FILE = re.compile(r"^\s*(FAIL|PASS)\s+(\S+)")
    _JEST_SUM = re.compile(r"^Tests:\s+.*?(\d+)\s+total")
    _VITEST_SUM = re.compile(r"^\s*Tests\s+.*?\((\d+)\)")
    _GO_LINE = re.compile(r"^\s*---\s+(FAIL|PASS):\s+(\S+)")
    _GO_PKG = re.compile(r"^(ok|FAIL)\s+(\S+)")
    _CARGO_LINE = re.compile(r"^test\s+(\S+)\s+\.\.\.\s+(ok|FAILED)\b")
    _CARGO_SUM = re.compile(r"^test result: \w+\. (\d+) passed; (\d+) failed")

    def __init__(self, runner: Optional[str], ids: Iterable[str] = ()) -> None:
        self.runner = runner
        self.ids = [i for i in ids if isinstance(i, str) and i]
        self.failed: Set[str] = set()       # ids the runner reported failed / errored
        self.passed: Set[str] = set()       # ids the runner reported passed
        self.ran: Optional[int] = None      # the runner's own count of tests run (None: not said)
        self.collection_error = False       # an import / collection failure was reported
        self.lines = 0

    # an id answers to a reported name when they are the same token, or the reported name is a
    # test UNDER the id (`path::Class` asked, `path::Class::test_a` reported; `[param]` likewise)
    def _hits(self, reported: str) -> List[str]:
        out = []
        for i in self.ids:
            if reported == i or reported.startswith(i + "::") or reported.startswith(i + "[") \
                    or (self.runner in ("unittest", "cargo") and reported.startswith(i + ".")) \
                    or (self.runner == "cargo" and reported.startswith(i + "::")):
                out.append(i)
        return out

    def _mark(self, reported: str, failed: bool) -> None:
        for i in self._hits(reported):
            (self.failed if failed else self.passed).add(i)

    def feed(self, line: str) -> None:
        self.lines += 1
        line = _ANSI.sub("", line.rstrip("\r\n"))
        r = self.runner
        if r == "pytest":
            m = self._PYTEST_LINE.match(line)
            if m:
                kind, node = m.group(1), m.group(2)
                if kind in ("FAILED", "ERROR"):
                    if "::" not in node:          # `ERROR tests/x.py` — the module did not collect
                        self.collection_error = True
                    self._mark(node, True)
                elif kind in ("PASSED", "XPASS"):
                    self._mark(node, False)
                return
            m = self._PYTEST_V.match(line)
            if m:
                self._mark(m.group(1), m.group(2) != "PASSED")
                return
            if self._PYTEST_END.search(line) and self._PYTEST_SUM.search(line):
                total = sum(int(n) for n, _k in self._PYTEST_SUM.findall(line))
                self.ran = total
        elif r == "unittest":
            m = self._UT_LINE.match(line)
            if m:
                name, where = m.group(2), m.group(3).split()[0]
                if where.startswith("unittest.loader") or where.startswith("unittest.suite"):
                    self.collection_error = True     # `_FailedTest`: the module did not import
                    return
                full = where if where.endswith("." + name) else f"{where}.{name}"
                self._mark(full, True)
                return
            m = self._UT_OK.match(line)
            if m:
                name, where = m.group(1), m.group(2).split()[0]
                self._mark(where if where.endswith("." + name) else f"{where}.{name}", False)
                return
            m = self._UT_RAN.match(line)
            if m:
                self.ran = int(m.group(1))
        elif r == "jest":
            m = self._JEST_FILE.match(line)
            if m and m.group(2) not in ("",):
                self._mark(m.group(2), m.group(1) == "FAIL")
                return
            m = self._JEST_SUM.match(line)
            if m:
                self.ran = int(m.group(1))
        elif r == "vitest":
            s = line.strip()
            for mark, failed in (("FAIL ", True), ("× ", True), ("✓ ", False), ("✗ ", True)):
                if s.startswith(mark):
                    rest = s[len(mark):].strip()
                    path = rest.split(" > ")[0].split(" (")[0].strip()
                    self._mark(path, failed)
                    return
            m = self._VITEST_SUM.match(line)
            if m:
                self.ran = int(m.group(1))
        elif r == "go":
            m = self._GO_LINE.match(line)
            if m:
                self._mark(m.group(2), m.group(1) == "FAIL")
                return
            m = self._GO_PKG.match(line)
            if m and m.group(2) not in ("",):
                self._mark(m.group(2), m.group(1) == "FAIL")
                if m.group(1) == "ok":
                    self.ran = (self.ran or 0) + 1
        elif r == "cargo":
            m = self._CARGO_LINE.match(line)
            if m:
                self._mark(m.group(1), m.group(2) == "FAILED")
                return
            m = self._CARGO_SUM.match(line)
            if m:
                self.ran = (self.ran or 0) + int(m.group(1)) + int(m.group(2))


#: A per-id verdict (B §3.3): RED / GREEN only on the runner's word; NOT_RUN otherwise.
V_RED, V_GREEN, V_NOT_RUN = "red", "green", "not-run"
BASIS_REPORT, BASIS_EXIT = "report", "exit-code"


def classify(runner: Optional[str], rc: Optional[int], test_id: str,
             scan: Optional[ReportScan]) -> Tuple[str, str, str]:
    """`(verdict, basis, note)` of ONE test run as `<command> <test_id>` (B §3.3, refute M2):
      * no exit code (never started) → not-run;
      * rc < 0 (ended by a signal — a kill is not a failure) → not-run;
      * a runner with no parser → its exit code only, `basis: exit-code` (never opens the gate);
      * the runner's own "nothing was tested" codes (pytest 2/3/4/5), a collection/import failure,
        or a run that says it ran 0 tests → not-run;
      * rc > 0 → RED only when the runner's report names THIS id failed; otherwise not-run;
      * rc == 0 → GREEN when the report names the id passed or counts at least one test run."""
    if rc is None:
        return V_NOT_RUN, BASIS_EXIT, "could not start"
    if rc < 0:
        return V_NOT_RUN, BASIS_EXIT, f"ended by a signal ({-rc}) — a killed run is not a failure"
    if runner is None or scan is None:
        return (V_GREEN if rc == 0 else V_RED), BASIS_EXIT, \
            "no report parser for this test runner — the exit code alone never opens the gate"
    if rc in NOT_A_FAILURE_RC.get(runner, ()):
        return V_NOT_RUN, BASIS_REPORT, f"{runner} exited {rc}: it found or collected nothing to run"
    if scan.collection_error and test_id not in scan.failed:
        return V_NOT_RUN, BASIS_REPORT, "the test module did not import or collect"
    if scan.ran == 0:
        return V_NOT_RUN, BASIS_REPORT, "the runner ran 0 tests"
    if rc > 0:
        if test_id in scan.failed:
            return V_RED, BASIS_REPORT, ""
        return V_NOT_RUN, BASIS_REPORT, (f"exited {rc} but the runner did not report this test "
                                         f"failed")
    if test_id in scan.passed or (scan.ran or 0) > 0:
        if test_id in scan.failed:
            return V_NOT_RUN, BASIS_REPORT, "exited 0 but the runner reported this test failed"
        return V_GREEN, BASIS_REPORT, ""
    return V_NOT_RUN, BASIS_REPORT, "exited 0 but the runner reported no test run"


__all__ = ["test_param_of", "test_name_of", "test_qualifier_of", "test_key_of", "test_path_of",
           "test_label_of", "normalise_path", "py_test_defs", "file_stamp", "stamp_of",
           "qualify_ids", "tracked_ending", "runner_ids", "conftests_of", "fs_folds_case",
           "stamp_target", "same_target", "raw_path_of", "OUTSIDE", "UNRESOLVED", "TARGET_STATES",
           "RUNNERS", "NOT_A_FAILURE_RC", "ReportScan", "runner_of", "classify", "V_RED", "V_GREEN",
           "V_NOT_RUN", "BASIS_REPORT", "BASIS_EXIT"]
