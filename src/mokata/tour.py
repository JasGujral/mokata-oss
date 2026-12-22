"""0.0.30 lane D (FR-2) — `mokata tour`: a real result from THIS repo, before any index.

The tour used to print a canned sample (two invented functions, an in-memory recall and a scan
of a sample line), whatever repo it ran in. It now answers on the user's own code:

  1. CANDIDATES — `git log --name-only --no-merges -z`, paged newest first through the process door
     (read-only). A path is skipped when it is gone at HEAD, a test (`gate_hook.is_test_path`),
     under an install/vendor directory or a nested checkout (the floor's own `prune` rule), or
     generated/minified (`.min.`, a "generated" header, a line over 10 000 characters). Its
     definitions come from the grep floor's per-language matcher, so every `SOURCE_EXTENSIONS`
     language qualifies — not only the ones the AST floor parses. Selection stops at
     `CANDIDATES` distinct names: a selection size, never a truncation of an answer.
  2. ONE STREAMED CALLER PASS for all of them (`GrepBackend.callers_stream`): no corpus held,
     exact counts, `KEEP` rows per name. The pick is the name called from the most distinct files
     other than its own (tests and vendored files never count), preferring a name defined once.
  3. THE LABEL — "code graph" when code-review-graph's index is already built; otherwise
     "lexical floor" plus what the graph is doing (building n/N, or the door's one fix).
  4. RECALL — the newest remembered decision from the repo's store, opened READ-ONLY; or "nothing
     remembered yet".
  5. GATE — the real secret scan over a planted example key, shown as if the agent wrote it to the
     picked file. `scan` is path-free, so the verdict is the same for any path, and it says so.

NEVER: a network call, an API key, a cap on files or lines, a timeout, a write, a wait on an index.
"""
from __future__ import annotations
from .swallow import swallowed

import os
import re
import sqlite3
import sys
from dataclasses import dataclass, field
from .repo_paths import name_of
from typing import Callable, Dict, Iterator, List, Optional, Tuple

#: How many distinct candidate names the history walk collects before the caller pass.
CANDIDATES = 64
#: Caller rows kept per name (the count beside them is exact).
KEEP = 10
#: A file with a line longer than this is minified/generated output, not source a user reads.
MINIFIED_LINE = 10_000
#: Commits per `git log` page — a page, not a cap: the walk pages until it has its candidates.
PAGE = 200
#: Names too generic for a lexical match to mean "this function": every repo calls a `get(`.
STOPLIST = frozenset({
    "get", "set", "run", "main", "init", "new", "call", "load", "save", "read", "write", "open",
    "close", "start", "stop", "test", "setup", "update", "create", "delete", "apply", "build",
    "parse", "make", "next", "send", "emit", "list", "keys", "items", "values", "format", "print",
    "len", "str", "int", "map", "filter", "append", "add", "remove", "clear", "copy", "join",
    "split", "find", "handle", "process", "execute", "render", "reset", "check", "validate",
})
#: The sample — used ONLY when the repo has no source file at all, and labelled "sample".
SAMPLE_NOTE = ("sample — this repository has no source file mokata can read yet, so the "
               "tour shows a two-line example instead of your code")

_SAMPLE_KEY = "AKIA" + "IOSFODNN7" + "EXAMPLE"          # fragments: no literal credential here


@dataclass
class Pick:
    """What the tour found: a name defined in a recently changed file and its callers."""
    name: str = ""
    def_path: str = ""
    def_line: int = 0
    count: int = 0
    files: int = 0
    rows: List[Tuple[str, int, str]] = field(default_factory=list)


@dataclass
class TourResult:
    """`basis` is one of "code graph", "lexical floor", "sample", "empty"."""
    text: str
    basis: str
    pick: Optional[Pick] = None


# ----------------------------------------------------------------------------- candidates
def _git_pages(root: str) -> Iterator[List[str]]:
    """Recent paths, newest first, one `PAGE` of commits at a time; nothing when not a git repo."""
    from . import git_parse
    from .quiet_spawn import run_jobbed
    skip = 0
    while True:
        try:
            rc, out, _err = run_jobbed(
                git_parse.argv(os.path.abspath(root), "-c", "core.quotepath=off", "log",
                               "--no-merges", "--name-only", "-z", "--format=%x01",
                               f"--skip={skip}", "-n", str(PAGE)),
                env=git_parse.env(os.path.abspath(root)), timeout=None)
        except OSError:
            return
        if rc != 0:
            return
        names = [t.lstrip("\n") for t in out.split("\0")]
        names = [n for n in names if n and n != "\x01"]
        commits = out.count("\x01")
        if names:
            yield names
        if commits < PAGE:
            return
        skip += PAGE


def _pruned(rel: str) -> bool:
    """Under an install dir, a hidden dir, a Python env or a nested checkout — the floor's rule."""
    from .languages import VENDOR_DIRS
    parts = rel.split("/")[:-1]                      # a NAME: git's output or `name_of`'s
    return any(p.startswith(".") or p in VENDOR_DIRS or p in ("vendor", "third_party")
               for p in parts)


def skip_path(rel: str) -> bool:
    """A path whose functions are not the user's production code."""
    from .gate_hook import is_test_path
    base = os.path.basename(rel)
    return is_test_path(rel) or _pruned(rel) or ".min." in base


def _file_defs(path: str) -> Optional[List[Tuple[str, int]]]:
    """The definitions in `path`, streamed; None when the file is generated or minified."""
    from .knowledge.grep_backend import REFS_BLOCK
    from .languages import language_for
    lang = language_for(path)
    out: List[Tuple[str, int]] = []
    try:
        fh = open(path, "rb")
    except OSError:
        return None
    with fh:
        n = 0
        while True:
            raw = fh.readline(REFS_BLOCK)
            if not raw:
                break
            n += 1
            if len(raw) > MINIFIED_LINE:
                return None
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if n <= 5 and re.search(r"\bgenerated\b", line, re.I) and \
                    re.search(r"do not edit|@generated|code generated", line, re.I):
                return None
            name = lang.func_name(line)
            if name:
                out.append((name, n))
    return out


def candidates(root: str) -> List[Tuple[str, str, int]]:
    """Up to `CANDIDATES` `(name, repo path, line)` defined in recently changed source files."""
    from .languages import SOURCE_EXTENSIONS
    seen_files, seen_names = set(), set()
    out: List[Tuple[str, str, int]] = []

    def take(rel: str) -> bool:
        if rel in seen_files or not rel.endswith(SOURCE_EXTENSIONS) or skip_path(rel):
            return False
        seen_files.add(rel)
        full = os.path.join(root, rel)
        if not os.path.isfile(full):                  # deleted (or renamed away) at HEAD
            return False
        for name, line in _file_defs(full) or ():
            if len(name) < 4 or name.lower() in STOPLIST or name.startswith("__") \
                    or name in seen_names:
                continue
            seen_names.add(name)
            out.append((name, rel, line))
            if len(out) >= CANDIDATES:
                return True
        return False

    for page in _git_pages(root):
        for rel in page:
            if take(rel):
                return out
    if not out:                                       # no history: the files on disk
        from .knowledge.grep_backend import GrepBackend
        for path in GrepBackend(root)._walk_files():
            if take(str(name_of(path, root))):
                break
    return out


def has_source(root: str) -> bool:
    from .knowledge.grep_backend import GrepBackend
    return next(iter(GrepBackend(root)._walk_files()), None) is not None


# ----------------------------------------------------------------------------- the pick
def pick(root: str, cands: List[Tuple[str, str, int]],
         progress: Optional[Callable[[int, int], None]] = None) -> Optional[Pick]:
    """The candidate called from the most distinct other files; ties go to a name defined once,
    then to the more recent. None when no candidate is called anywhere else."""
    from .knowledge.grep_backend import GrepBackend
    if not cands:
        return None
    home = {n: rel for n, rel, _ in cands}
    tallies = GrepBackend(root).callers_stream([n for n, _, _ in cands], keep=KEEP, home=home,
                                               skip=skip_path, progress=progress,
                                               tight=True)
    best, best_key = None, None
    for order, (name, rel, line) in enumerate(cands):
        t = tallies.get(name)
        if t is None or t.files == 0:
            continue
        key = (t.files, -(max(t.defs, 1)), -order)
        if best_key is None or key > best_key:
            best_key = key
            best = Pick(name, rel, line, t.count, t.files,
                        [(str(r.path), r.line, r.snippet) for r in t.rows])
    return best


# ----------------------------------------------------------------------------- the label
def _graph_built(root: str) -> bool:
    try:
        from .knowledge import crg_build
        return crg_build.index_built(root)
    except Exception:                                 # noqa: BLE001 — a label, never a lost tour
        swallowed()
        return False


def _graph_label(root: str, route: Optional[str], setup_followup: bool) -> str:
    from . import fixes
    if setup_followup:
        return ("lexical floor — setup starts the code graph's build in the background right "
                "after this tour; the closing block shows it")
    try:
        from .knowledge import crg_build
        st = crg_build.build_status(root)
        if st.state == crg_build.BUILDING:
            return f"lexical floor — {st.line()}; the tour did not wait for it"
    except Exception:                                 # noqa: BLE001 — a label, never a lost tour
        swallowed()
        pass
    return ("lexical floor — the code graph is not built; it is built by "
            + fixes.render(fixes.fix_for("code-graph", "unbuilt", route, root=root)))


def _graph_callers(root: str, name: str) -> Optional[Pick]:
    """Callers from the built code graph, or None (then the floor's answer stands)."""
    try:
        from .knowledge.layer import build_layer
        res = build_layer(root).query("callers", name)
    except Exception as exc:                          # noqa: BLE001 — see the D5 register
        swallowed()
        from .degrade import FAILURE_UNREACHABLE, note_degraded
        note_degraded("code-graph", FAILURE_UNREACHABLE,
                      fallback="the tour's callers come from the lexical floor",
                      detail=f"the built code graph did not answer: {type(exc).__name__}")
        return None
    if not getattr(res, "references", None) or res.basis == "lexical":
        return None
    refs = list(res.references)
    rows = [(str(r.path), r.line, r.snippet or "") for r in refs[:KEEP]]
    return Pick(name, "", 0, len(refs), len({str(r.path) for r in refs}), rows)


# ----------------------------------------------------------------------------- recall + gate
def _memory_db(root: str) -> str:
    """The repo's local memory store. `memory_dir_for` takes the `.mokata/` DIRECTORY, not the repo
    root (0.0.30 D r2, H1: handed the root it named `<root>/temp_local/…`, a file no store ever
    writes, and the tour said "nothing remembered" over a store full of decisions)."""
    from . import MOKATA_DIR
    from .memory.selection import memory_dir_for
    return os.path.join(memory_dir_for(os.path.join(root, MOKATA_DIR)), "memory.db")


def _recall(root: str) -> str:
    """The newest remembered decision, read through a READ-ONLY sqlite handle."""
    path = _memory_db(root)
    if not os.path.isfile(path):
        return "nothing remembered yet; the five starter guardrails are in force"
    try:
        from .memory._sqlite import connect_sqlite_readonly
        con = connect_sqlite_readonly(path)
        try:
            row = con.execute("SELECT subject, doc FROM memory WHERE mtype = 'decision' "
                              "ORDER BY seq DESC LIMIT 1").fetchone()
        finally:
            con.close()
    except (sqlite3.Error, ValueError):
        from . import fixes
        return ("the memory store could not be read here — "
                + fixes.render(fixes.fix_for("memory", "unreadable", root=root)))
    if not row:
        return "nothing remembered yet; the five starter guardrails are in force"
    return f"newest decision: {row[0]}"


def _gate(target: str, ascii_only: bool) -> str:
    from .govern.secrets_scan import scan
    from .legibility import gate_verdict, unblock_hint
    line = f'aws_key = "{_SAMPLE_KEY}"'
    findings = scan(text=line)
    kind = findings[0].kind if findings else "secret"
    verdict = gate_verdict("write-secret", False, f"a secret ({kind}) is in the change",
                           action=unblock_hint("write-secret"), ascii_only=ascii_only)
    return (f"3) Gate — if the agent wrote this line to {target}:\n\n    {line}\n\n    {verdict}\n"
            "  (the secret scan reads the text, so the verdict is the same for any path; "
            "nothing was written)")


# ----------------------------------------------------------------------------- the tour
def run_tour(root: str = ".", *, ascii_only: bool = False, route: Optional[str] = None,
             setup_followup: bool = False,
             progress: Optional[Callable[[int, int], None]] = None) -> TourResult:
    root = os.path.abspath(root)
    arrow = "->" if ascii_only else "→"
    head = "mokata · tour — on this repository (read-only; nothing is written)\n"
    if not has_source(root):
        empty = not os.listdir(root) or set(os.listdir(root)) <= {".git", ".mokata", ".claude"}
        what = "empty repository" if empty else SAMPLE_NOTE
        text = (head + f"\n1) Callers — {what}.\n"
                "    sample.py:  def load_config(path): ...\n"
                f"                main() {arrow} load_config(\"app.toml\")   (sample.py:6)\n")
        text += f"\n2) Recall — {_recall(root)}\n\n" + _gate("sample.py", ascii_only)
        return TourResult(text, "sample" if not empty else "empty")
    cands = candidates(root)
    found = pick(root, cands, progress=progress)
    basis, label = "lexical floor", _graph_label(root, route, setup_followup)
    if found is not None and _graph_built(root):
        g = _graph_callers(root, found.name)
        if g is not None:
            g.def_path, g.def_line = found.def_path, found.def_line
            found, basis, label = g, "code graph", "code graph"
    if found is None:
        newest = cands[0] if cands else None
        if newest:
            body = ("1) Callers — no function changed recently is called elsewhere in this "
                    f"repo.\n    newest definition: {newest[0]}  ({newest[1]}:{newest[2]})  "
                    f"{arrow}  0 callers\n    [{label}]")
            target = newest[1]
        else:
            body = ("1) Callers — no definition found in the recently changed source files.\n"
                    f"    [{label}]")
            target = "your source file"
    else:
        lines = [f"1) Callers — `{found.name}` ({found.def_path}:{found.def_line}), changed "
                 f"recently, is called {found.count} time(s) from {found.files} other file(s):"]
        for path, line, snip in found.rows:
            lines.append(f"    {path}:{line}  {snip}")
        if found.count > len(found.rows):
            lines.append(f"    … and {found.count - len(found.rows)} more")
        lines.append(f"    [{label}]")
        body = "\n".join(lines)
        target = found.def_path
    text = head + "\n" + body + f"\n\n2) Recall — {_recall(root)}\n\n" + _gate(target, ascii_only)
    return TourResult(text, basis, found)


def build_tour(root: str = ".", *, ascii_only: bool = False, route: Optional[str] = None,
               setup_followup: bool = False) -> str:
    """The tour text; progress (`files n/N`) goes to stderr."""
    def say(done: int, total: int) -> None:
        if total and (done == total or done % 500 == 0):
            print(f"  tour: files {done}/{total}", file=sys.stderr, flush=True)
    return run_tour(root, ascii_only=ascii_only, route=route, setup_followup=setup_followup,
                    progress=say).text


__all__ = ["CANDIDATES", "KEEP", "Pick", "TourResult", "build_tour", "candidates", "pick",
           "run_tour", "skip_path"]
