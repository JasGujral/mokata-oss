"""The small-change route (0.0.31 X1, SX-6 = BR-8; rulings D23, D32, D36).

"Small" is a DERIVED claim, re-measured at every point that trusts it, over the run's OWN tree.
Anything it cannot prove refuses and sends the user to the full route. Its one privilege is skipping
brainstorm (a standalone spec already may). It adds refusals only (gate id `small-route`) and changes
no gate decision: `gate_hook`, `merge_gate` and `harvest` do not read it.

* `run_tree`  — which tree is this run's: its claimant sessions' live worktree binding, never `root`.
* `resolve_base` — the older of the branch's fork point and its merge-base with the main checkout.
* `check`     — the predicate at emit and amend (scope, criteria, tasks).
* `measure`   — every changed path from `base` to the working tree, minus the test roots.

Every git call goes through `git_safe.Git` (env scrubbed, no hooks, no external diff/textconv).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import ast
import hashlib
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Union

from .errors import MokataError
from .repo_paths import as_name, name_of

ROUTE_KEY = "route"
SMALL = "small"
STANDARD = "standard"
ROUTES = (SMALL, STANDARD)
GATE_SMALL_ROUTE = "small-route"

#: D23 — the bounds are constants.
MAX_FILES = 3
MAX_CRITERIA = 3
MAX_TASKS = 1
MAX_LINES = 40
#: D32 — small-route specs per branch since its last standard spec.
STREAK_CAP = 3
WINDOW_DAYS = 7
#: An untracked file over this many bytes is refused unread.
MAX_UNTRACKED_BYTES = MAX_LINES * 4096
#: The size of the counted diff (each side). 40 lines of ordinary code is a few KiB; a one-line
#: 100 KiB minified file is not a small change (X1 rule attack, Medium).
MAX_DIFF_BYTES = 16384
RESET_PREFIX = "route_reset__"
#: The same reset keyed by the branch's base, so it holds across `git branch -m` (fix round 1, M1).
#: Its own prefix: a branch named `base__<sha>` cannot collide with it.
RESET_BASE_PREFIX = "route_reset_base__"
_SPEC_PREFIXES = ("emitted_spec__", "spec_archive__")
_REGULAR_MODES = ("100644", "100755")
_INELIGIBLE_EXTS = frozenset({".sh", ".bash", ".kts", ".sql"})
_GLOB = set("*?[]")
UNKNOWN = "unknown"


def full_route() -> str:
    """Where a refused small change goes: the full route, spelled as the user's install spells it."""
    from .plugin_runtime import slash_command
    return f"use the full route ({slash_command('brainstorm')}, then {slash_command('spec')})"


@dataclass(frozen=True)
class Tree:
    path: str
    branch: str
    head: str
    linked: bool


@dataclass(frozen=True)
class Unknown:
    reason: str


@dataclass
class Measure:
    """`held` is True, False, or "unknown" (§7g: never read as held)."""

    held: Any
    reasons: List[str] = field(default_factory=list)
    base: str = ""
    branch: str = ""
    head: str = ""
    digest: str = ""
    files: List[str] = field(default_factory=list)
    lines: int = 0

    def stamp(self) -> Dict[str, Any]:
        return {"base": self.base, "branch": self.branch, "head": self.head, "digest": self.digest,
                "files": list(self.files), "lines": self.lines, "held": self.held}

    def sentence(self) -> str:
        if self.held is True:
            return (f"small: {len(self.files)} file(s), {self.lines} line(s) since "
                    f"{self.base[:12]}")
        lead = ("cannot tell whether this change is small (unknown)" if self.held == UNKNOWN
                else "this change is not small")
        return lead + ": " + "; ".join(self.reasons or ["no reason recorded"])


#: What a read here may raise and still mean "cannot tell": an OS or git failure, an undecodable or
#: malformed record, or one of mokata's own refusals. Anything else is a bug and propagates — every
#: caller is a refusal path, so a crash writes nothing (fail-closed, never a measured number).
_CANNOT_TELL = (OSError, ValueError, MokataError)


class _GitFailed(MokataError):
    """A git read the measure needed failed. HARD inside the module: every public entry turns it
    into `Unknown` (the route is refused), never into a measured number."""


# ================================================================================ git
def _git(g: Any, cwd: str, *args: str) -> bytes:
    code, out, err = g.run(cwd, *args, read=True)
    if code != 0:
        raise _GitFailed(f"git {args[0]} failed ({code}): {str(err).strip()[:160]}")
    return out


def _txt(g: Any, cwd: str, *args: str) -> str:
    return _git(g, cwd, *args).decode("utf-8", "replace").strip()


def _open_git(path: str) -> Any:
    from .git_safe import Git
    return Git(path)


# ================================================================================ the tree
def run_tree(root: str, run_id: Optional[str], *, branch: str = "") -> Union[Tree, Unknown]:
    """The run's tree, or `Unknown(reason)`. Never `root`, never a guess (R-SX6 H3)."""
    try:
        path = _bound_path(root, run_id)
        if isinstance(path, Unknown):
            return path
        with _open_git(path) as g:
            return _tree_at(g, path, branch)
    except _CANNOT_TELL as exc:
        return Unknown(f"the run's tree could not be read ({type(exc).__name__})")


def _bound_path(root: str, run_id: Optional[str]) -> Union[str, Unknown]:
    from .repo_identity import canonical_repo_root
    from .run_intent import run_claimants
    from .session_worktrees import binding, bindings
    if not run_id:
        from .plugin_runtime import slash_command
        return Unknown(f"no run is registered — register first ({slash_command('brainstorm')} or "
                       "`session_save(register=true)`)")
    claimants = run_claimants(root, run_id)
    if not claimants:
        return Unknown(f"no session is bound to run {run_id} — register first, from the session "
                       "that will do the work")
    from .fs_identity import same_entry
    paths: List[str] = []
    for sid in sorted(claimants):
        b = binding(root, sid)
        if not b:
            continue
        p = str(b.get("path") or "")
        if not os.path.isdir(p):
            return Unknown(f"the worktree bound to this run is gone ({p})")
        if not any(same_entry(p, q) for q in paths):
            paths.append(p)
    if len(paths) > 1:
        return Unknown(f"this run's sessions work in {len(paths)} different trees")
    if paths:
        return paths[0]
    for b in bindings(root).values():
        if os.path.isdir(str(b.get("path") or "")):
            return Unknown("this run's session has no worktree binding, and another session works "
                           "in a linked worktree of this repo")
    return canonical_repo_root(root)


def _tree_at(g: Any, path: str, sealed_branch: str) -> Union[Tree, Unknown]:
    from .repo_identity import canonical_repo_root
    code, out, _ = g.run(path, "symbolic-ref", "-q", "--short", "HEAD", read=True)
    if code != 0:
        return Unknown("the run's tree is on a detached HEAD")
    branch = out.decode("utf-8", "replace").strip()
    code, out, _ = g.run(path, "rev-parse", "--verify", "-q", "HEAD^{commit}", read=True)
    if code != 0:
        return Unknown("the run's tree has no commits")
    head = out.decode("ascii", "replace").strip()
    if sealed_branch and branch != sealed_branch:
        return Unknown(f"the run's tree is on branch {branch}, not the sealed branch "
                       f"{sealed_branch}")
    from .fs_identity import same_entry
    linked = not same_entry(canonical_repo_root(path), path)
    return Tree(path=path, branch=branch, head=head, linked=linked)


# ================================================================================ the base
def resolve_base(tree: Tree) -> Union[str, Unknown]:
    """The older of the branch's fork point (its reflog's first entry) and `merge-base HEAD
    <main HEAD>` (a main-checkout session: `merge-base HEAD @{upstream}`; no upstream refuses).
    Commits made before emit, pushed or not, are then inside the diff."""
    try:
        with _open_git(tree.path) as g:
            return _base(g, tree)
    except _CANNOT_TELL as exc:
        return Unknown(f"the base could not be resolved ({type(exc).__name__})")


def _base(g: Any, tree: Tree) -> Union[str, Unknown]:
    from .repo_identity import canonical_repo_root
    cands: List[str] = []
    # The fork point, for EVERY tree: a main-checkout branch pushed with `-u` has HEAD as its
    # merge-base with its own upstream, so the upstream alone would measure an empty diff (M2).
    code, out, _ = g.run(tree.path, "reflog", "show", "--format=%H",
                         f"refs/heads/{tree.branch}", "--", read=True)
    shas = [s for s in out.decode("ascii", "replace").split()
            if re.fullmatch(r"[0-9a-f]{40,64}", s)] if code == 0 else []
    if shas:
        cands.append(shas[-1])
    if tree.linked:
        main = canonical_repo_root(tree.path)
        code, out, _ = g.run(main, "rev-parse", "--verify", "-q", "HEAD^{commit}", read=True)
        if code != 0:
            return Unknown("the main checkout has no HEAD to measure against")
        other = out.decode("ascii", "replace").strip()
    else:
        code, out, _ = g.run(tree.path, "rev-parse", "--verify", "-q", "@{upstream}", read=True)
        if code != 0:
            return Unknown("the branch has no upstream to measure against — push it with "
                           "`git push -u`, or work in a linked worktree")
        other = out.decode("ascii", "replace").strip()
    code, out, _ = g.run(tree.path, "merge-base", "HEAD", other, read=True)
    if code != 0 or not out.strip():
        return Unknown("the branch shares no history with its base")
    cands.append(out.decode("ascii", "replace").strip())
    base = cands[0]
    for c in cands[1:]:
        base = _older(g, tree.path, base, c)
        if isinstance(base, Unknown):
            return base
    return base


def _older(g: Any, path: str, a: str, b: str) -> Union[str, Unknown]:
    if a == b:
        return a
    if g.run(path, "merge-base", "--is-ancestor", a, b, read=True)[0] == 0:
        return a
    if g.run(path, "merge-base", "--is-ancestor", b, a, read=True)[0] == 0:
        return b
    code, out, _ = g.run(path, "merge-base", a, b, read=True)
    if code != 0 or not out.strip():
        return Unknown("the fork point and the merge-base share no history")
    return out.decode("ascii", "replace").strip()


# ================================================================================ eligibility
def enforcement_paths(tree: str) -> frozenset:
    """Paths that are enforcement points: every `skill_contracts.GATES` module present in `tree`,
    plus `gate_hook`/`hook_cli` and each `src/mokata` module they import (AST). Empty on a repo
    that is not mokata.

    A split family (`split_families`) is ONE file to this rule (0.0.32 SPLIT r2): a root's imports
    are those of its whole family, and a family any member of which is in the set is in it whole —
    home and every sibling. A move between members can then never take a module out of rule (d)."""
    from .skill_contracts import GATES
    fams = _family_of(tree)
    out = set()
    for ref in GATES.values():
        ep = ref.enforcement_point
        if ep and os.path.isfile(os.path.join(tree, *ep.split("/"))):
            out.add(ep)
            out |= _split_out_sources(tree, ep)
    for rel in ("src/mokata/gate_hook.py", "src/mokata/hook_cli.py"):
        if os.path.isfile(os.path.join(tree, *rel.split("/"))):
            for part in fams.get(rel, (rel,)):
                out.add(part)
                out |= _imported_modules(tree, os.path.join(tree, *part.split("/")))
    for rel in list(out):
        out.update(fams.get(rel, ()))
    return frozenset(out)


#: The one sentence a split sibling's docstring names its home in (0.0.32 SPLIT). The family
#: definition: `split_families` reads it here and the test guards read it through this function.
SPLIT_SENTENCE = re.compile(r"Split out of `([A-Za-z0-9_/]+\.py)` \(0\.0\.32 SPLIT\)\.")


def split_families(tree: str) -> Tuple[Dict[str, List[str]], List[str]]:
    """`({home: [siblings…]}, [malformed])`, names under `src/mokata`, read from every module's own
    docstring in `tree`: a sibling names its home in `SPLIT_SENTENCE`. A docstring that says
    "Split out of" and "0.0.32 SPLIT" in any other form is MALFORMED (a guard reds on it), so a
    mistyped sentence never silently drops a module out of its family. Nothing is typed."""
    fam: Dict[str, List[str]] = {}
    bad: List[str] = []
    stack = [(os.path.join(tree, "src", "mokata"), "")]
    while stack:
        here, pre = stack.pop()
        try:
            entries = list(os.scandir(here))
        except OSError:
            continue
        for e in entries:
            if e.name.startswith(".") or e.name == "__pycache__":
                continue
            if e.is_dir(follow_symlinks=False):
                stack.append((e.path, pre + e.name + "/"))
                continue
            if not e.name.endswith(".py"):
                continue
            try:
                with open(e.path, "rb") as fh:
                    text = fh.read().decode("utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if "Split out of" not in text:
                continue
            try:
                doc = ast.get_docstring(ast.parse(text)) or ""
            except (SyntaxError, ValueError):
                continue
            if "Split out of" not in doc or "0.0.32 SPLIT" not in doc:   # older splits say it otherwise
                continue
            m = SPLIT_SENTENCE.search(doc)
            if m:
                fam.setdefault(m.group(1), []).append(pre + e.name)
            else:
                bad.append(pre + e.name)
    return {h: sorted(v) for h, v in sorted(fam.items())}, sorted(bad)


def _family_of(tree: str) -> Dict[str, Tuple[str, ...]]:
    """Every member (home and sibling) of a split family -> the whole family, as `src/mokata/...`."""
    out: Dict[str, Tuple[str, ...]] = {}
    for home, sibs in split_families(tree)[0].items():
        whole = tuple("src/mokata/" + m for m in [home] + sibs)
        for m in whole:
            out[m] = whole
    return out


def _split_out_sources(tree: str, ep: str) -> set:
    """The modules a gate's enforcement point imports that are the SAME gate's sources after a
    pure-move split (fix round 1, M3: `govern/secrets_scan` is the point, its patterns stayed in
    `govern/secrets`). Two shapes, so no split blinds the set: a sibling in the point's own
    subpackage, and a module of the point's name family (`x` and `x_<part>`, either way round)."""
    d, stem = ep.rsplit("/", 1)
    stem = stem[:-len(".py")] if stem.endswith(".py") else stem
    out = set()
    for m in _imported_modules(tree, os.path.join(tree, *ep.split("/"))):
        md, ms = m.rsplit("/", 1)
        ms = ms[:-len(".py")]
        if ms == "__init__":
            continue
        if (md == d and d != "src/mokata") or ms.startswith(stem + "_") or stem.startswith(ms + "_"):
            out.add(m)
    return out


def _imported_modules(tree: str, full: str) -> set:
    try:
        with open(full, "rb") as fh:
            mod = ast.parse(fh.read())
    except (OSError, SyntaxError, ValueError):
        return set()
    out = set()
    # The importing module's package, so `from .x` inside `govern/` is `mokata.govern.x` (a
    # relative import resolved against `mokata.` alone dropped every subpackage sibling).
    src = os.path.join(tree, "src")
    pkg = str(name_of(os.path.dirname(full), src)).split("/")
    for node in ast.walk(mod):
        names: List[str] = []
        if isinstance(node, ast.ImportFrom):
            up = pkg[:len(pkg) - (node.level - 1)] if node.level else []
            base = ".".join(up + ([node.module] if node.module else []))
            names = [base] + [base + "." + a.name for a in node.names]
        elif isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        for n in names:
            if not n.startswith("mokata"):
                continue
            rel = "src/" + n.replace(".", "/")
            for cand in (rel + ".py", rel + "/__init__.py"):
                if os.path.isfile(os.path.join(tree, *cand.split("/"))):
                    out.add(cand)
    return out


def ineligible(path: str, enforcement: frozenset) -> str:
    """The clause that makes `path` ineligible, or "" (an allowlist; R-SX6)."""
    from .gate_hook import _SOURCE_EXTS
    parts = path.split("/")
    if any(p.startswith(".") for p in parts):
        return "(a) a dot path (CI, hooks, settings, .mokata)"
    ext = os.path.splitext(parts[-1])[1].lower()
    if ext != ".md" and (ext not in _SOURCE_EXTS or ext in _INELIGIBLE_EXTS):
        return "(b) not a source or Markdown file (manifests, CI, build and shell files)"
    if len(parts) == 1 and ext != ".md":
        return "(c) a source file at the repo root (setup.py, conftest.py and the like)"
    if path in enforcement:
        return "(d) a gate or hook enforcement point"
    return ""


# ================================================================================ the predicate
def _roots_at(g: Any, tree: Tree, base: str) -> Tuple[str, ...]:
    from .repo_identity import canonical_repo_root
    from .test_roots import test_roots

    def tracked_dir(name: str) -> bool:
        code, out, _ = g.run(tree.path, "ls-tree", "-d", "--name-only", base, "--", name,
                             read=True)
        return code == 0 and bool(out.strip())
    return test_roots(canonical_repo_root(tree.path), tracked_dir)


def check(tree: Union[Tree, Unknown], base: Union[str, Unknown], spec: Any) -> List[str]:
    """The predicate at emit and amend: [] when it holds, else each refusal (named)."""
    if isinstance(tree, Unknown):
        return [f"unknown: {tree.reason}"]
    if isinstance(base, Unknown):
        return [f"unknown: {base.reason}"]
    out: List[str] = []
    criteria = len(getattr(spec, "criteria", []) or [])
    tasks = len(getattr(spec, "tasks", []) or [])
    if criteria > MAX_CRITERIA:
        out.append(f"{criteria} acceptance criteria (a small change has at most {MAX_CRITERIA})")
    if tasks != MAX_TASKS:
        out.append(f"{tasks} tasks (a small change has exactly {MAX_TASKS})")
    scope = getattr(spec, "scope", None)
    auth = list(getattr(scope, "authorized", None) or [])
    if not auth:
        out.append("no authorized files (`scope.authorized` must name the files to change)")
        return out
    try:
        with _open_git(tree.path) as g:
            out += _check_paths(g, tree, base, auth)
    except _CANNOT_TELL as exc:
        out.append(f"unknown: the authorized files could not be read ({type(exc).__name__})")
    return out


def _check_paths(g: Any, tree: Tree, base: str, auth: List[str]) -> List[str]:
    from .test_roots import under
    out: List[str] = []
    roots = _roots_at(g, tree, base)
    enforcement = enforcement_paths(tree.path)
    impl = 0
    for raw in auth:
        p = str(as_name(raw))
        if any(c in _GLOB for c in p) or p.startswith("/") or ".." in p.split("/"):
            out.append(f"{raw}: not a literal file path (no globs)")
            continue
        if not under(p, roots):
            impl += 1
        why = ineligible(p, enforcement)
        if why:
            out.append(f"{p}: ineligible {why}")
            continue
        code, o, _ = g.run(tree.path, "ls-tree", base, "--", p, read=True)
        mode = o.decode("utf-8", "replace").split(" ", 1)[0] if code == 0 and o.strip() else ""
        if mode not in _REGULAR_MODES:
            out.append(f"{p}: not a regular file at the base {base[:12]} (a small change edits "
                       "existing files only)")
    if impl > MAX_FILES:
        out.append(f"{impl} authorized files outside the test roots (at most {MAX_FILES})")
    return out


# ================================================================================ the measure
def measure(tree: Union[Tree, Unknown], base: Union[str, Unknown], authorized: Any) -> Measure:
    """Every changed path from `base` to the working tree, minus the test roots (R-SX6 H1)."""
    if isinstance(tree, Unknown):
        return Measure(UNKNOWN, [tree.reason])
    if isinstance(base, Unknown):
        return Measure(UNKNOWN, [base.reason], branch=tree.branch, head=tree.head)
    m = Measure(UNKNOWN, base=base, branch=tree.branch, head=tree.head)
    try:
        with _open_git(tree.path) as g:
            _measure(g, tree, base, [str(as_name(a)) for a in authorized or []], m)
    except _CANNOT_TELL as exc:
        m.held, m.reasons = UNKNOWN, [f"git could not measure the change ({type(exc).__name__})"]
    return m


def _measure(g: Any, tree: Tree, base: str, auth: List[str], m: Measure) -> None:
    from .test_roots import under
    if g.run(tree.path, "cat-file", "-e", base + "^{commit}", read=True)[0] != 0:
        m.held, m.reasons = UNKNOWN, [f"the base {base[:12]} is not a commit in this clone"]
        return
    if g.run(tree.path, "merge-base", "--is-ancestor", base, "HEAD", read=True)[0] != 0:
        m.held, m.reasons = UNKNOWN, [f"the base {base[:12]} is not an ancestor of HEAD"]
        return
    roots = _roots_at(g, tree, base)
    enforcement = enforcement_paths(tree.path)
    # What ships is HEAD; what is being worked on is the working tree. Both are measured (base..HEAD
    # and base..working tree) and every path either touches counts, at its larger line count, so a
    # change committed and then reverted in the working tree is still seen (X1 rule attack, High).
    raw = _raw_entries(_diff(g, tree.path, "--raw", "-z", base, "HEAD"))
    raw.update(_raw_entries(_diff(g, tree.path, "--raw", "-z", base)))
    nums = _max_nums(_numstat(_diff(g, tree.path, "--numstat", "-z", base, "HEAD")),
                     _numstat(_diff(g, tree.path, "--numstat", "-z", base)))
    untracked = [p for p in _git(g, tree.path, "ls-files", "-z", "--others",
                                 "--exclude-standard").decode("utf-8", "surrogateescape")
                 .split("\0") if p]
    refusals: List[str] = []
    counted: List[str] = []
    lines = 0
    for path, (old, new, status) in sorted(raw.items()):
        if under(path, roots):
            continue
        counted.append(path)
        refusals += _tracked_rules(path, old, new, status, nums.get(path), auth, enforcement)
        lines += sum(n for n in (nums.get(path) or (0, 0)) if isinstance(n, int))
    for path in sorted(untracked):
        if under(path, roots):
            continue
        counted.append(path)
        n, why = _untracked_lines(os.path.join(tree.path, *path.split("/")))
        refusals.append(f"{path}: a new file (a small change edits existing files only)")
        if why:
            refusals.append(f"{path}: {why}")
        lines += n
    _close_measure(g, tree, base, untracked, counted, lines, refusals, m)


def _close_measure(g: Any, tree: Tree, base: str, untracked: List[str], counted: List[str],
                   lines: int, refusals: List[str], m: Measure) -> None:
    if len(counted) > MAX_FILES:
        refusals.append(f"{len(counted)} files changed (at most {MAX_FILES})")
    if lines > MAX_LINES:
        refusals.append(f"{lines} lines changed (at most {MAX_LINES})")
    tracked = [p for p in counted if p not in untracked]
    h = hashlib.sha256(b"head:" + tree.head.encode("ascii") + b"\0")
    for rng in ((base, "HEAD"), (base,)):
        h.update(_diff(g, tree.path, "--binary", "--full-index", *rng))
        if tracked and len(counted) <= MAX_FILES:
            size = len(_diff(g, tree.path, "--binary", *rng, "--",
                             *[":(literal)" + p for p in tracked]))
            if size > MAX_DIFF_BYTES:
                refusals.append(f"{size} bytes of diff (at most {MAX_DIFF_BYTES}: a line bound "
                                "is also a size bound)")
                tracked = []
    for path in sorted(untracked):
        h.update(b"\0" + path.encode("utf-8", "surrogateescape") + b"\0")
        h.update(_file_sha(os.path.join(tree.path, *path.split("/"))).encode("ascii"))
    m.digest = "sha256:" + h.hexdigest()
    m.files, m.lines = counted, lines
    m.held, m.reasons = (not refusals), refusals


def _tracked_rules(path: str, old: str, new: str, status: str, num: Any, auth: List[str],
                   enforcement: frozenset) -> List[str]:
    out: List[str] = []
    if status == "A":
        out.append(f"{path}: a new file (a small change edits existing files only)")
    for mode in (old, new):
        if mode != "000000" and mode not in _REGULAR_MODES:
            out.append(f"{path}: mode {mode} (a symlink or submodule) is not measured")
            break
    if num is None or not all(isinstance(n, int) for n in num):
        out.append(f"{path}: a binary change cannot be measured in lines")
    if path not in auth:
        out.append(f"{path}: changed but not authorized by the small spec")
    why = ineligible(path, enforcement)
    if why:
        out.append(f"{path}: ineligible {why}")
    return out


def _diff(g: Any, cwd: str, *args: str) -> bytes:
    """`git diff` with no external diff, no textconv and no rename pairing (`git_safe` blanks
    `diff.external`, so a configured one would otherwise fail every read)."""
    return _git(g, cwd, "diff", "--no-ext-diff", "--no-textconv", "--no-renames", *args)


def _max_nums(a: Dict[str, Tuple[Any, Any]],
              b: Dict[str, Tuple[Any, Any]]) -> Dict[str, Tuple[Any, Any]]:
    out = dict(a)
    for k, v in b.items():
        w = out.get(k)
        if w is None:
            out[k] = v
        elif all(isinstance(n, int) for n in v + w):
            out[k] = (max(v[0], w[0]), max(v[1], w[1]))
        else:
            out[k] = ("-", "-")                     # binary on either side: refused as binary
    return out


def _raw_entries(blob: bytes) -> Dict[str, Tuple[str, str, str]]:
    out: Dict[str, Tuple[str, str, str]] = {}
    parts = blob.decode("utf-8", "surrogateescape").split("\0")
    i = 0
    while i < len(parts) - 1:
        head = parts[i]
        if not head.startswith(":"):
            i += 1
            continue
        f = head[1:].split()
        out[parts[i + 1]] = (f[0], f[1], f[4][:1])
        i += 2
    return out


def _numstat(blob: bytes) -> Dict[str, Tuple[Any, Any]]:
    out: Dict[str, Tuple[Any, Any]] = {}
    for rec in blob.decode("utf-8", "surrogateescape").split("\0"):
        bits = rec.split("\t")
        if len(bits) == 3 and bits[2]:
            out[bits[2]] = (int(bits[0]) if bits[0].isdigit() else bits[0],
                            int(bits[1]) if bits[1].isdigit() else bits[1])
    return out


def _untracked_lines(full: str) -> Tuple[int, str]:
    try:
        if os.path.islink(full) or not os.path.isfile(full):
            return 0, "not a regular file"
        if os.path.getsize(full) > MAX_UNTRACKED_BYTES:
            return MAX_LINES + 1, f"over {MAX_UNTRACKED_BYTES} bytes, refused unread"
        with open(full, "rb") as fh:
            data = fh.read()
    except OSError:
        return 0, "unreadable"
    if b"\0" in data:
        return 0, "a binary file cannot be measured in lines"
    return data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0), ""


def _file_sha(full: str) -> str:
    h = hashlib.sha256()
    try:
        if os.path.islink(full):
            h.update(b"link:" + os.readlink(full).encode("utf-8", "surrogateescape"))
            return h.hexdigest()
        with open(full, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return "unreadable"
    return h.hexdigest()


# ================================================================================ D32 streak
def _branch_key(branch: str) -> str:
    return RESET_PREFIX + re.sub(r"[^A-Za-z0-9_.-]", "_", branch)


def _base_key(base: str) -> str:
    return RESET_BASE_PREFIX + re.sub(r"[^0-9a-f]", "_", base)


def note_standard(root: str, run_id: Optional[str]) -> None:
    """A standard-route spec was committed for `run_id`: its branch's small streak restarts (D36 b).
    The reset is written under the branch name AND the branch's base, so it survives `git branch
    -m`. Best effort; an unknown tree or base writes less (the streak then keeps counting: fail
    closed)."""
    tree = run_tree(root, run_id)
    if isinstance(tree, Unknown):
        return
    base = resolve_base(tree)
    try:
        from .state import StateStore
        from .tdd_state import state_dir
        store = StateStore(state_dir(root))
        rec = {"branch": tree.branch, "at": time.time(), "run": run_id}
        store.write(_branch_key(tree.branch), rec)
        if isinstance(base, str):
            store.write(_base_key(base), dict(rec, base=base))
    except _CANNOT_TELL:
        pass  # an unwritten reset leaves the streak counting: stricter, never looser


def _reset_at(store: Any, key: str) -> float:
    rec = store.read(key)
    return float(rec.get("at") or 0) if isinstance(rec, dict) else 0.0


def streak(root: str, branch: str, now: Optional[float] = None,
           exclude_run: str = "", base: str = "") -> Tuple[int, int]:
    """(small-route runs on this branch since its last standard spec, small-route runs in the repo
    in the last `WINDOW_DAYS`). One listing of the state dir; derived from sealed specs.

    "This branch" is the name OR the base (M1: `git branch -m` keeps the reflog, so the base
    survives a rename). A run sealed under this name counts after the name's own reset; a run
    sealed under another name counts by base after the later of the name's and the base's reset.
    The name clause is unchanged, so counting by base can only add runs, never drop one."""
    from .state import StateStore
    from .tdd_state import state_dir
    d = state_dir(root)
    store = StateStore(d)
    since = _reset_at(store, _branch_key(branch)) if branch else 0.0
    since_base = max(since, _reset_at(store, _base_key(base))) if base else since
    now = time.time() if now is None else now
    on_branch, recent = set(), set()
    try:
        names = [n for n in os.listdir(d) if n.endswith(".json") and n.startswith(_SPEC_PREFIXES)]
    except OSError:
        return 0, 0
    for n in names:
        data = store.read(n[:-len(".json")])
        r = data.get(ROUTE_KEY) if isinstance(data, dict) else None
        if not isinstance(r, dict) or r.get("name") != SMALL:
            continue
        run = n[:-len(".json")].split("__", 1)[1].split("__v", 1)[0]
        if run == exclude_run:
            continue
        at = float(r.get("at") or 0)
        if r.get("branch") == branch:
            if at > since:
                on_branch.add(run)
        elif base and r.get("base") == base and at > since_base:
            on_branch.add(run)
        if now - at <= WINDOW_DAYS * 86400:
            recent.add(run)
    return len(on_branch), len(recent)


def route_record(tree: Tree, base: str) -> Dict[str, Any]:
    """The `route` object a small spec is sealed with (D36 a)."""
    return {"name": SMALL, "base": base, "branch": tree.branch, "at": time.time()}


def preview_line(files: List[str], criteria: int, tree: Tree, base: str, n: int) -> str:
    return (f"SMALL CHANGE: no brainstorm · {len(files)} file(s): {', '.join(files)} · "
            f"{criteria} criteria · branch {tree.branch} from {base[:12]} · small changes on this "
            f"branch: {n}/{STREAK_CAP} · lands only if the whole diff stays in these files, "
            f"≤ {MAX_LINES} lines · every run-state gate applies")


# ================================================================================ emit and amend
def blocked(reason: str, refusals: List[str]) -> Dict[str, Any]:
    """The one refusal shape: gate `small-route`, nothing written, nothing proposed."""
    unknown = any(r.startswith("unknown") for r in refusals)
    return {"status": "blocked", "committed": False, "gate": GATE_SMALL_ROUTE,
            "reason": reason, "refusals": list(refusals), "held": UNKNOWN if unknown else False,
            "hint": (full_route() + ". This call stopped before its preview.")}


def _registered(root: str, run_id: Optional[str]) -> bool:
    if not run_id:
        return False
    try:
        from .govern.resume import CHECKPOINT_PREFIX
        from .state import StateStore
        from .tdd_state import state_dir
        return StateStore(state_dir(root)).read(CHECKPOINT_PREFIX + run_id) is not None
    except _CANNOT_TELL:
        return False


def _measured_refusals(tree: Any, base: Any, spec: Any) -> List[str]:
    refusals = check(tree, base, spec)
    if not refusals:
        auth = list(getattr(getattr(spec, "scope", None), "authorized", None) or [])
        m = measure(tree, base, auth)
        if m.held is not True:
            refusals = [("unknown: " if m.held == UNKNOWN else "") + r for r in m.reasons]
    return refusals


def at_emit(root: str, run_id: Optional[str], spec: Any,
            route: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """`spec_emit(route=...)`: (a refusal or None, the preview's lead line). On a small route that
    holds, `spec.route` is set to the record the commit seals."""
    if not route or route == STANDARD:
        return None, ""
    if route != SMALL:
        return blocked(f"route {route!r} is not one of {', '.join(ROUTES)}", []), ""
    if not _registered(root, run_id):
        return blocked("the small route needs a registered run — register first",
                       ["no pipeline checkpoint for this run"]), ""
    tree = run_tree(root, run_id)
    if isinstance(tree, Unknown):
        return blocked("cannot tell which tree this run is (unknown)",
                       [f"unknown: {tree.reason}"]), ""
    base = resolve_base(tree)
    n, recent = streak(root, tree.branch, exclude_run=str(run_id),
                       base=base if isinstance(base, str) else "")
    if n >= STREAK_CAP:
        return blocked(f"branch {tree.branch} already has {n}/{STREAK_CAP} small changes since its "
                       "last full-route spec", [f"small changes on this branch: {n}/{STREAK_CAP}"]), ""
    refusals = _measured_refusals(tree, base, spec)
    if refusals:
        return blocked("this change is not small, or cannot be shown to be", refusals), ""
    assert isinstance(base, str)
    spec.route = route_record(tree, base)
    auth = list(spec.scope.authorized)
    lead = preview_line(auth, len(spec.criteria), tree, base, n + 1)
    return None, lead + f" · small-route approvals in this repo, last {WINDOW_DAYS} days: {recent}"


def at_amend(root: str, run_id: Optional[str], spec: Any, route: str,
             prior: Any) -> Tuple[Optional[Dict[str, Any]], str]:
    """`spec_amend(route=...)` on a run whose approved spec is small: the route is COPIED from the
    approved spec (base and branch cannot move) and the predicate and measure re-run; an amend that
    breaks them refuses unless it says `route: "standard"`, whose preview leads "leaves the small
    route". A standard spec cannot become small by amendment."""
    old = prior.get(ROUTE_KEY) if isinstance(prior, dict) else None
    if route not in ("", SMALL, STANDARD):
        return blocked(f"route {route!r} is not one of {', '.join(ROUTES)}", []), ""
    if not isinstance(old, dict) or old.get("name") != SMALL:
        if route == SMALL:
            return blocked("a standard-route spec cannot become small by amendment",
                           ["emit a new small spec on a new run instead"]), ""
        return None, ""
    if route == STANDARD:
        spec.route = None
        return None, ("LEAVES THE SMALL ROUTE: this run becomes a standard-route run (no size "
                      "bound); every run-state gate still applies")
    spec.route = dict(old)
    tree = run_tree(root, run_id, branch=str(old.get("branch") or ""))
    refusals = _measured_refusals(tree, str(old.get("base") or ""), spec)
    if refusals:
        out = blocked("the amended spec breaks the small route", refusals)
        out["hint"] = ("send the amendment with route: \"standard\" to leave the small route "
                       "(a person approves it), or keep it small. Nothing was written.")
        return out, ""
    return None, ""


def ledger_fields(data: Any, root: str) -> Dict[str, Any]:
    """The `plan_approved` fields of a sealed small spec (D32: the count goes on the audit ledger)."""
    r = data.get(ROUTE_KEY) if isinstance(data, dict) else None
    if not isinstance(r, dict) or r.get("name") != SMALL:
        return {}
    sc = data.get("scope") if isinstance(data.get("scope"), dict) else {}
    n, _ = streak(root, str(r.get("branch") or ""), base=str(r.get("base") or ""))
    return {"route": SMALL, "branch": r.get("branch"), "base": r.get("base"),
            "files": list(sc.get("authorized") or []), "criteria": len(data.get("criteria") or []),
            "small_streak": n}


# ================================================================================ trust points
def run_route(root: str, run_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """The sealed `route` of the run's spec when it is small, else None."""
    if not run_id:
        return None
    from .plan_tasks import read_run_spec
    data = read_run_spec(root, run_id)
    r = data.get(ROUTE_KEY) if isinstance(data, dict) else None
    return dict(r) if isinstance(r, dict) and r.get("name") == SMALL else None


def remeasure(root: str, run_id: str, route: Dict[str, Any]) -> Tuple[Measure, Any]:
    """Measure the small run NOW, over its own tree on the sealed branch, from the sealed base."""
    from .plan_tasks import read_run_spec
    tree = run_tree(root, run_id, branch=str(route.get("branch") or ""))
    data = read_run_spec(root, run_id) or {}
    auth = list(((data.get("scope") or {}).get("authorized")) or [])
    return measure(tree, str(route.get("base") or ""), auth), tree


def verdict_stamp(surface: Any, run_id: Any, data: Dict[str, Any]) -> Optional[str]:
    """0.0.31 X1 (SX-6, H2) — a small run's verdict is stamped with the measure taken NOW
    (`data["route"]`), and the run's own tree is returned so the `tree` stamp names it. None for a
    standard run (the verdict is unchanged)."""
    if not run_id:
        return None
    root = getattr(surface, "root", "") or ""
    route = run_route(root, run_id)
    if route is None:
        return None
    m, tree = remeasure(root, run_id, route)
    data["route"] = m.stamp()
    try:
        from .govern.ledger import AuditLedger
        AuditLedger.from_mokata_dir(os.path.join(root, ".mokata")).record(
            "route_measured", run=run_id, at="review", held=m.held, files=m.files, lines=m.lines)
    except (OSError, ValueError, MokataError):
        pass  # the stamp is the record; the ledger line is a display aid
    return tree.path if isinstance(tree, Tree) else None
