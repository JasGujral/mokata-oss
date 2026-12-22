"""Every diff the review window shows, in ONE model, whatever its source (0.0.22 E2).

    live(root)                       the working tree against HEAD — uncommitted and untracked too
    session_diff(root, session)      what ONE session wrote: each file's BEFORE (its first write)
                                     against its latest AFTER — "what is coded by session"
    between(root, a, b)              two snapshots of one file — the diff at any point in time
    refs(root, base, head)           two commits / branches (`base...head`, merge-base semantics)
    pr(root, url)                    a GitHub PR by URL, fetched with the USER's own git login

Each returns a `DiffSet`: files, each with hunks of typed lines, plus a `note` saying plainly when a
source could not answer (not a git repo, git missing, a fetch refused). An empty DiffSet with no
note means "nothing changed"; one WITH a note means "could not tell" — never the same thing (§7g).

Git is called with a timeout, `--no-ext-diff` and `--no-color`, never through a shell. Read-only
except `pr`, which runs `git fetch` — the user's explicit request, and the one network call here.
"""

from __future__ import annotations
from ..swallow import swallowed

import difflib
import os
import re
import subprocess
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .. import git_parse
from ..quiet_spawn import hidden
from . import snapshots as S
from ..repo_paths import is_private_name
from ..repo_walk import under_python_env

GIT_TIMEOUT = 10.0
FETCH_TIMEOUT = 60.0
MAX_DIFF_BYTES = 4 * 1024 * 1024
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")
_PR_URL = re.compile(r"^https?://github\.com/([\w.-]+)/([\w.-]+)/pull/(\d+)(?:[/?#].*)?$")


@dataclass
class Line:
    op: str              # " " context · "+" added · "-" removed
    old: Optional[int]
    new: Optional[int]
    text: str


@dataclass
class Hunk:
    header: str
    lines: List[Line] = field(default_factory=list)
    # 0.0.27 P5: the line, on each side, that has NO newline at the end of the file (git's
    # "\ No newline at end of file"): [old line no | None, new line no | None]. Without it a
    # change that only adds or drops the final newline would show two identical lines.
    noeol: List[Optional[int]] = field(default_factory=lambda: [None, None])


@dataclass
class FileDiff:
    path: str
    status: str          # added | modified | deleted | renamed
    hunks: List[Hunk] = field(default_factory=list)
    binary: bool = False
    old_path: str = ""
    too_large: bool = False        # P33 (R10): changed, but over the snapshot cap — never dropped
    size: int = 0                  # bytes of the newest side, when known
    writes: int = 0                # how many recorded writes made this change (snapshots)
    # 0.0.27 P5: where the NEW side's full text is read from, for an expanded context page:
    # {"work": "1"} the working tree, {"rev": ref}, {"snap": id}, {"session": sid} (its worktree);
    # {} = nowhere (a deleted file, the SAMPLE) — the page says why it cannot expand.
    ctx: Dict[str, str] = field(default_factory=dict)

    @property
    def added(self) -> int:
        return sum(1 for h in self.hunks for ln in h.lines if ln.op == "+")

    @property
    def removed(self) -> int:
        return sum(1 for h in self.hunks for ln in h.lines if ln.op == "-")


@dataclass
class DiffSet:
    title: str
    files: List[FileDiff] = field(default_factory=list)
    note: str = ""       # set when the source could not answer — never confused with "no changes"
    meta: Dict[str, Any] = field(default_factory=dict)   # how a session's changes were attributed

    def facts(self) -> Dict[str, Any]:
        return {"title": self.title, "note": self.note, **self.meta,
                "added": sum(f.added for f in self.files),
                "removed": sum(f.removed for f in self.files),
                "files": [{"path": f.path, "old_path": f.old_path, "status": f.status,
                           "binary": f.binary, "added": f.added, "removed": f.removed,
                           "too_large": f.too_large, "size": f.size, "writes": f.writes,
                           "ctx": dict(f.ctx),
                           "hunks": [dict({"header": h.header,
                                           "lines": [[ln.op, ln.old, ln.new, ln.text]
                                                     for ln in h.lines]},
                                          **({"noeol": list(h.noeol)} if any(
                                              x is not None for x in h.noeol) else {}))
                                     for h in f.hunks]}
                          for f in self.files]}


# ------------------------------------------------------------------------------------------ git

#: 0.0.32 H7b — the config that shapes the text `parse_unified` reads, pinned on EVERY call through
#: this door. Command-line `-c` beats every config file, so a user's `diff.noprefix`,
#: `diff.mnemonicPrefix` or `diff.srcPrefix`/`dstPrefix` can no longer rename every file
#: (`a.txt a.txt`, `c/a.txt w/a.txt`); colour and relative paths are pinned for the same reason.
OUTPUT_PINS: Tuple[Tuple[str, str], ...] = (
    ("diff.noprefix", "false"),
    ("diff.mnemonicPrefix", "false"),
    ("diff.srcPrefix", "a/"),
    ("diff.dstPrefix", "b/"),
    ("diff.relative", "false"),
    ("color.ui", "never"),
    ("core.quotePath", "true"),
)


def pinned_argv(root: str, *args: str) -> List[str]:
    """`git -C <root> -c k=v ... <args>`: the one argv shape every parse call in this module uses —
    the parse door's argv (`git_parse`: the user's and system config are not read at all, r1 F1),
    plus `OUTPUT_PINS` against the same keys in the REPO's own config."""
    pins: List[str] = []
    for key, value in OUTPUT_PINS:
        pins += ["-c", f"{key}={value}"]
    return git_parse.argv(root, *pins, *args)


def _run(argv: List[str], timeout: float, env: Optional[Dict[str, str]]) -> Tuple[int, str]:
    try:
        p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, env=env,
                           **hidden())
    except FileNotFoundError:
        return 127, "git is not installed"
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)
    return p.returncode, p.stdout if p.returncode == 0 else (p.stderr or p.stdout)


def _git(root: str, *args: str, timeout: float = GIT_TIMEOUT) -> Tuple[int, str]:
    """A parse call: through the parse door (`git_parse.env`)."""
    return _run(pinned_argv(root, *args), timeout, git_parse.env(root))


def _git_user(root: str, *args: str, timeout: float = GIT_TIMEOUT) -> Tuple[int, str]:
    """A call made AS the user (a PR fetch, the `origin` URL): their config, login and rewrites
    (`git_parse.USER_FACING`)."""
    return _run(["git", "-C", root, *args], timeout, None)


def blob_size(root: str, rev: str, rel: str) -> Optional[int]:
    """The size in bytes of `rel` AT `rev` (`git cat-file -s`), None when it is not there. Asks
    git for a number, never for the content (0.0.32 H7b, ST-11: existence at a revision)."""
    code, out = _git(root, "cat-file", "-s", f"{rev}:{rel}")
    try:
        return int(out.strip()) if code == 0 else None
    except ValueError:
        return None


def show_text(root: str, rev: str, rel: str) -> Optional[str]:
    """`rel` as it is AT `rev`, or None when it is not there OR is over the snapshot cap
    (`S.MAX_FILE_BYTES`): the size is asked first, so a too-large blob never reaches `git show`
    (0.0.32 H7b, ST-11). Callers that must tell "absent" from "too large" ask `blob_size`."""
    size = blob_size(root, rev, rel)
    if size is None or size > S.MAX_FILE_BYTES:
        return None
    code, out = _git(root, "show", "--end-of-options", f"{rev}:{rel}")
    return out if code == 0 else None


def is_git(root: str) -> bool:
    code, out = _git(root, "rev-parse", "--is-inside-work-tree")
    return code == 0 and out.strip() == "true"


_C_ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def _unquote_c(s: str) -> str:
    """0.0.29 E (`IDE-DIFF-CONTEXT-LOWS`) — a path as git prints it, made the real path. git
    C-quotes a path holding a byte outside printable ASCII, `"`, `\\` or a control character:
    `"a/\\303\\251.txt"` is `a/é.txt` (octal escapes are the UTF-8 BYTES). Unquoted: as is."""
    if len(s) < 2 or not (s.startswith('"') and s.endswith('"')):
        return s
    body, out, i = s[1:-1], bytearray(), 0
    while i < len(body):
        ch = body[i]
        if ch != "\\" or i + 1 >= len(body):
            out += ch.encode("utf-8")
            i += 1
            continue
        nxt = body[i + 1]
        if nxt in "01234567" and i + 4 <= len(body) and all(c in "01234567"
                                                          for c in body[i + 1:i + 4]):
            out.append(int(body[i + 1:i + 4], 8) & 0xFF)
            i += 4
        elif nxt in _C_ESCAPES:
            out.append(_C_ESCAPES[nxt])
            i += 2
        else:
            out += ("\\" + nxt).encode("utf-8")
            i += 2
    return out.decode("utf-8", errors="replace")


def _header_paths(rest: str) -> Optional[tuple]:
    """`a/<old> b/<new>` after `diff --git `, either side possibly C-quoted."""
    if rest.startswith('"'):
        end = 1
        while end < len(rest):
            if rest[end] == "\\":
                end += 2
                continue
            if rest[end] == '"':
                break
            end += 1
        old, tail = rest[:end + 1], rest[end + 2:]
        return _unquote_c(old), _unquote_c(tail)
    if rest.endswith('"'):
        at = rest.rfind(' "')
        if at > 0:
            return rest[:at], _unquote_c(rest[at + 1:])
    m = re.match(r"(a/.*) (b/.*)$", rest)
    return (m.group(1), m.group(2)) if m else None


def parse_unified(text: str) -> List[FileDiff]:
    """`git diff` output → FileDiffs. Tolerant: an unexpected line is skipped, never raised on.

    Lines are split on "\n" ONLY (0.0.27 P5): a CRLF line keeps its "\r" (so a CRLF<->LF change
    is a visible change, not two identical lines), and a bare "\r" inside a line stays inside it
    (`str.splitlines` split there and lost the rest of the line and the numbering after it)."""
    files: List[FileDiff] = []
    cur: Optional[FileDiff] = None
    hunk: Optional[Hunk] = None
    old_no = new_no = left = 0           # left: lines the current hunk's header still owes
    raws = text.split("\n")
    if raws and raws[-1] == "":
        raws.pop()
    for raw in raws:
        if raw.startswith("diff --git "):
            got = _header_paths(raw[11:])
            path = got[1][2:] if got and got[1].startswith("b/") else raw[11:]
            cur = FileDiff(path=path, status="modified")
            files.append(cur)
            hunk, left = None, 0
            continue
        if cur is None:
            continue
        if raw.startswith("new file mode"):
            cur.status = "added"
        elif raw.startswith("deleted file mode"):
            cur.status = "deleted"
        elif raw.startswith("rename from "):
            cur.old_path, cur.status = _unquote_c(raw[12:]), "renamed"
        elif raw.startswith("Binary files ") or raw.startswith("GIT binary patch"):
            cur.binary = True
        elif raw.startswith("@@") and left <= 0:
            m = _HUNK.match(raw)
            if not m:
                continue
            old_no, new_no = int(m.group(1)), int(m.group(3))
            left = int(m.group(2) or 1) + int(m.group(4) or 1)
            hunk = Hunk(header=raw)
            cur.hunks.append(hunk)
        elif hunk is not None and raw.startswith("\\") and hunk.lines:
            last = hunk.lines[-1]               # "\ No newline at end of file": the line before
            if last.op in (" ", "-"):
                hunk.noeol[0] = last.old
            if last.op in (" ", "+"):
                hunk.noeol[1] = last.new
        elif hunk is not None and left > 0 and raw[:1] in ("", " ", "+", "-"):
            # Inside a hunk its header's counts decide what a line is (r1 F1): a BARE empty line
            # is a blank context line (`diff.suppressBlankEmpty`, in any config scope), and a
            # removed `-- x` or added `++ x` line is a hunk line, not a `---`/`+++` header.
            op, body = (raw[0], raw[1:]) if raw else (" ", "")
            if op == " ":
                hunk.lines.append(Line(" ", old_no, new_no, body))
                old_no += 1
                new_no += 1
                left -= 2
            elif op == "-":
                hunk.lines.append(Line("-", old_no, None, body))
                old_no += 1
                left -= 1
            else:
                hunk.lines.append(Line("+", None, new_no, body))
                new_no += 1
                left -= 1
    return files


def _split_lines(s: str) -> Tuple[List[str], bool]:
    """`s` as lines split on "\n" only ("\r" kept), and whether the last line ends in "\n"."""
    if not s:
        return [], True
    parts = s.split("\n")
    if parts[-1] == "":
        parts.pop()
        return parts, True
    return parts, False


def _rng(start: int, stop: int) -> str:
    """A unified-diff range, as `difflib.unified_diff` writes it."""
    beginning, length = start + 1, stop - start
    if length == 1:
        return str(beginning)
    if not length:
        beginning -= 1
    return f"{beginning},{length}"


def text_diff(path: str, old: Optional[str], new: Optional[str], status: str = "") -> FileDiff:
    """Two texts → one FileDiff. None on either side = not text (binary / too large).

    0.0.27 P5: line endings are compared as they are — a CRLF<->LF change and a dropped or added
    final newline are changes (`str.splitlines` made both invisible: the two texts differed and
    the diff showed nothing)."""
    st = status or ("added" if old == "" and new else "deleted" if new == "" and old
                    else "modified")
    if old is None or new is None:
        return FileDiff(path=path, status=status or "modified", binary=True)
    a, a_eol = _split_lines(old)
    b, b_eol = _split_lines(new)
    ka: List[Any] = list(a)
    kb: List[Any] = list(b)
    if a and not a_eol:
        ka[-1] = (a[-1], "noeol")
    if b and not b_eol:
        kb[-1] = (b[-1], "noeol")
    fd = FileDiff(path=path, status=st)
    for group in difflib.SequenceMatcher(None, ka, kb).get_grouped_opcodes(3):
        i1, i2, j1, j2 = group[0][1], group[-1][2], group[0][3], group[-1][4]
        h = Hunk(header=f"@@ -{_rng(i1, i2)} +{_rng(j1, j2)} @@")
        for tag, x1, x2, y1, y2 in group:
            if tag == "equal":
                for k in range(x2 - x1):
                    h.lines.append(Line(" ", x1 + k + 1, y1 + k + 1, a[x1 + k]))
                continue
            for k in range(x1, x2):
                h.lines.append(Line("-", k + 1, None, a[k]))
            for k in range(y1, y2):
                h.lines.append(Line("+", None, k + 1, b[k]))
        if a and not a_eol and i1 < len(a) <= i2:
            h.noeol[0] = len(a)
        if b and not b_eol and j1 < len(b) <= j2:
            h.noeol[1] = len(b)
        fd.hunks.append(h)
    return fd


def open_contained(root: str, rel: str, *, pin: Any = None):
    """Open the file as it is now — CONTAINED (0.0.29 H2; round 2: one pin, no second sampling). The FIRST
    thing done is `fs_identity.pin_root`: the private stores' identities (`.git` stat-ed first), the root's
    identity and the root's DESCRIPTOR, held to the end. The decision is then made ONCE, on one resolved name:
    `pin.rel` finds the repo-relative name of `realpath(native)` under the PINNED root identity (outside,
    dangling, the root itself -> None), and the private rule (`is_private_name` + `aliases_private`) is asked
    of that name. The bytes come only from `fs_identity.open_beneath(..., pin=pin)`, which walks from the
    pinned descriptor without following a link and judges every directory and the file against the PINNED
    stores — so a `.git` renamed to another name after the pin, a directory, file, hard link or root swapped
    in after the decision, is never read, and a FIFO never blocks. Returns `(binary file object, stat)` — the
    caller closes it — or None when not readable, or "" when gone. Shared by `_read_text` and the windowed
    highlighter (0.0.26 P1).

    0.0.30 F7: `pin` given (a `fs_identity.pin_root(root)` the CALLER holds), it is used as is and left
    open — one pin for a whole walk (the floor search, the meaning index); the caller closes it."""
    from .. import fs_identity as FI
    from ..repo_paths import aliases_private, path_of
    native = path_of(root, rel)
    own = pin is None
    if own:
        pin = FI.pin_root(root)
    if pin is None:
        return None if os.path.lexists(native) else ""
    with (pin if own else _Held()):
        if not os.path.lexists(native):
            return ""                               # gone: the "now" side of a delete
        try:
            got = pin.rel(native)
            if got is None:
                return None
            below, tail, _deepest = got
            if tail or not below:
                return None
            name = "/".join(below)
            if is_private_name(name) or aliases_private(pin.real_root, name):
                return None
        except (OSError, ValueError, TypeError):
            return None                             # undecidable: fail closed
        fd = FI.open_beneath(root, below, pin=pin)
    if fd is None:
        return None
    try:
        st = os.fstat(fd)
        return os.fdopen(fd, "rb"), st
    except OSError:
        try:
            os.close(fd)
        except OSError:
            pass
        return None


def _read_text(root: str, rel: str) -> Optional[str]:
    """The file as it is now, read through `open_contained` and bounded. Not readable → None;
    gone → ""."""
    got = open_contained(root, rel)
    if not got:
        return got
    fh, _st = got
    try:
        with fh:
            data = fh.read(S.MAX_FILE_BYTES + 1)
    except OSError:
        return None
    if len(data) > S.MAX_FILE_BYTES or b"\0" in data[:8192]:
        return None
    return data.decode("utf-8", errors="replace")


class _Held:
    """A caller's pin is the caller's to close: `with` over it here does nothing."""

    def __enter__(self) -> None:
        return None

    def __exit__(self, *exc: Any) -> None:
        return None


def contained_fh(root: str, rel: str, *, pin: Any = None) -> Any:
    """0.0.30 F7 (IDE-READS-NOT-CONTAINED) — `open_contained`'s binary file object for a site whose
    unreadable and gone answers are its OSError branch: not readable (outside, private, a hard link
    to a store, swapped after the decision) raises PermissionError, gone raises FileNotFoundError."""
    got = open_contained(root, rel, pin=pin)
    if got == "":
        raise FileNotFoundError(rel)
    if not got:
        raise PermissionError(rel)
    return got[0]


def contained_text(root: str, rel: str, *, pin: Any = None) -> Any:
    """`contained_fh` as text: UTF-8, undecodable bytes replaced, universal newlines (as `open(...,
    encoding="utf-8", errors="replace")` read it)."""
    import io
    return io.TextIOWrapper(contained_fh(root, rel, pin=pin), encoding="utf-8", errors="replace")


# ------------------------------------------------------------------------------------ sources

# P33 (G23) — what `mokata setup` writes into a repo. The Live view hides these by default (its
# first diff after setup was 122 files, 114 of them mokata's own) and SAYS how many it hid; the
# page's toggle shows them. A command/skill counts only when it is mokata's (its marker / name),
# so a user's own `.claude/commands/x.md` is never hidden.
MOKATA_FILES = (".mcp.json", ".claude/settings.json", ".worktreeinclude")
MOKATA_DIRS = (".mokata/", ".code-review-graph/", ".claude/worktrees/")


def mokata_written(root: str, rel: str) -> bool:
    """Is `rel` a file `mokata setup` (or mokata's own state) wrote? Read-only, bounded."""
    if rel in MOKATA_FILES or rel.startswith(MOKATA_DIRS):
        return True
    if rel.startswith(".claude/commands/") and rel.endswith(".md"):
        try:
            with contained_text(root, rel) as fh:
                head = fh.read(600)
            from ..harness_setup import MOKATA_COMMAND_MARK, _frontmatter_description
            return _frontmatter_description(head).startswith(MOKATA_COMMAND_MARK)
        except Exception:  # noqa: BLE001 — unreadable: shown, never hidden by a guess
            swallowed()
            return False
    if rel.startswith(".claude/skills/"):
        parts = rel.split("/")
        if len(parts) > 3:
            try:
                from ..harness_setup import installed_skill_names
                return parts[2] in set(installed_skill_names())
            except Exception:  # noqa: BLE001 — unknown: shown, never hidden by a guess
                swallowed()
                return False
    return False


def live(root: str, mokata_files: bool = False) -> DiffSet:
    """The working tree against HEAD, uncommitted and untracked included. mokata's own setup files
    are left out unless `mokata_files` (G23) — the answer says how many were hidden."""
    ds = _live(root)
    if mokata_files or not ds.files:
        ds.meta["hidden_mokata"] = 0
        return ds
    keep = [f for f in ds.files if not mokata_written(root, f.path)]
    hidden = len(ds.files) - len(keep)
    ds.files = keep
    ds.meta["hidden_mokata"] = hidden
    return ds


def _live(root: str) -> DiffSet:
    """The working tree against HEAD, uncommitted and untracked included."""
    if not is_git(root):
        return DiffSet("Live changes", note="not a git repository — there is no HEAD to diff "
                                            "against (snapshots still work)")
    code, has_head = _git(root, "rev-parse", "--verify", "HEAD")
    base = "HEAD" if code == 0 else "4b825dc642cb6eb9a060e54bf8d69288fbee4904"   # empty tree
    code, out = _git(root, "diff", base, "--no-color", "--no-ext-diff", "-U3", "-M")
    if code != 0:
        return DiffSet("Live changes", note=f"git diff failed: {out.strip()[:200]}")
    files = parse_unified(out[:MAX_DIFF_BYTES])
    code, untracked = _git(root, "ls-files", "--others", "--exclude-standard", "-z")
    if code == 0:
        for rel in [u for u in untracked.split("\0") if u]:
            if is_private_name(rel):                 # 0.0.27: the one folded rule, any spelling
                continue
            if under_python_env(root, rel):          # 0.0.23 B1: an un-ignored venv/ is not a change
                continue
            files.append(text_diff(rel, "", _read_text(root, rel), status="added"))
    return DiffSet("Live changes (working tree vs HEAD)", _sided(files, {"work": "1"}))


def _sided(files: List[FileDiff], ctx: Dict[str, str]) -> List[FileDiff]:
    """Name where each file's new side is read for an expanded context page (P5) — a deleted
    file has no new side."""
    for f in files:
        if not f.ctx and f.status != "deleted" and not f.binary:
            f.ctx = dict(ctx)
    return files


def _chain(root: str, session: str) -> List[str]:
    from .sessions import chain
    try:
        return chain(root, session)
    except Exception:  # noqa: BLE001 — an unreadable claim store is a chain of one
        swallowed()
        return [session]


def _too_large(path: str, size: int, writes: int, status: str = "modified") -> FileDiff:
    return FileDiff(path=path, status=status, binary=True, too_large=True, size=size,
                    writes=writes)


def session_diff(root: str, session: str) -> DiffSet:
    """What ONE session changed — the ONE diff source every view uses (P33, G1/G17):

      * in a Claude Code worktree (P31 binding): EXACT — `git diff <base>` + untracked in its
        worktree, so Bash-made changes are in it;
      * otherwise: per file, the BEFORE of its first write against its latest AFTER (snapshots),
        plus the paths its Bash calls changed (P31's call-window attribution), basis "approximate".

    A resumed chain is ONE diff across its segments (R11). A file over the snapshot cap is a
    "too large to diff" row, never dropped (R10)."""
    from .. import session_worktrees as SW
    ids = _chain(root, session)
    for sid in ids:
        b = SW.binding(root, sid)
        if b:
            return _worktree_diff(root, session, b)
    snaps = sorted((x for sid in ids for x in S.timeline(root, session=sid)), key=lambda x: x.t)
    first: Dict[str, S.Snapshot] = {}
    last: Dict[str, S.Snapshot] = {}
    writes: Dict[str, int] = {}
    for s in snaps:
        if s.kind == S.BEFORE and s.path not in first:
            first[s.path] = s
        if s.kind == S.AFTER:
            last[s.path] = s
            writes[s.path] = writes.get(s.path, 0) + 1
    files: List[FileDiff] = []
    for path in sorted(set(first) | set(last)):
        a, b2 = first.get(path), last.get(path)
        if (a is not None and a.state == S.TOO_LARGE) or (b2 is not None and b2.state == S.TOO_LARGE):
            files.append(_too_large(path, max(a.size if a else 0, b2.size if b2 else 0),
                                    writes.get(path, 0),
                                    "added" if a is None or a.state == S.ABSENT else
                                    "deleted" if b2 is not None and b2.state == S.ABSENT else
                                    "modified"))
            continue
        old = S.content_of(root, a) if a is not None else ""   # no BEFORE recorded — new
        new = S.content_of(root, b2) if b2 is not None else _read_text(root, path)
        if old == new:
            continue
        fd = text_diff(path, old, new)
        fd.writes = writes.get(path, 0)
        if fd.status != "deleted":
            fd.ctx = {"snap": b2.id} if b2 is not None else {"work": "1"}
        files.append(fd)
    have = {f.path for f in files}
    shared: List[str] = []
    bash = 0
    for sid in ids:
        for rel, v in sorted(SW.attribution(root, sid).items()):
            if v.get("shared"):
                shared.append(rel)
            if rel in have:
                continue
            have.add(rel)
            bash += 1
            files.extend(_sided(_working_tree_file(root, rel, v.get("status") == "A"),
                                {"work": "1"}))
    title = f"What session {session[:8]} changed" + (" (resumed chain)" if len(ids) > 1 else "")
    note = ""
    if bash:
        note = ("not in a worktree — Bash changes attributed by call window (approximate)"
                + (f"; {len(shared)} path(s) SHARED with an overlapping session: "
                   + ", ".join(shared[:10]) if shared else ""))
    return DiffSet(title, files, note, meta={"mode": "fallback", "basis": "approximate" if bash
                                             else "snapshots", "session": session,
                                             "chain": ids, "worktree": "", "branch": "",
                                             "base": "", "shared": shared})


def _working_tree_file(root: str, rel: str, added: bool) -> List[FileDiff]:
    """One path as the working tree holds it now, against HEAD (a Bash-attributed change)."""
    from ..repo_paths import path_of
    try:
        size = os.path.getsize(path_of(root, rel))
    except OSError:
        size = 0
    if size > S.MAX_FILE_BYTES:
        return [_too_large(rel, size, 0, "added" if added else "modified")]
    code, out = _git(root, "diff", "HEAD", "--no-color", "--no-ext-diff", "-U3", "--", rel)
    parsed = parse_unified(out[:MAX_DIFF_BYTES]) if code == 0 else []
    if parsed:
        return parsed
    if added:
        return [text_diff(rel, "", _read_text(root, rel), status="added")]
    return []


def _worktree_diff(root: str, session: str, b: Dict[str, Any]) -> DiffSet:
    """EXACT attribution: the session's worktree since its base — committed, staged, unstaged,
    untracked. Files over the cap are rows marked too large (never in the text diff)."""
    from .. import session_worktrees as SW
    from ..repo_paths import path_of
    tree, base = str(b["path"]), str(b.get("base") or "")
    meta = {"mode": "worktree", "basis": "exact", "session": session, "chain": [session],
            "worktree": tree, "branch": b.get("branch", ""), "base": base, "shared": []}
    if not os.path.isdir(tree):
        return DiffSet(f"Session {session[:8]} (worktree)",
                       note=f"the worktree {tree} no longer exists (merged or deleted)", meta=meta)
    listed = SW.worktree_changes(tree, base)
    if not listed.get("ok"):
        return DiffSet(f"Session {session[:8]}", note=str(listed.get("note") or ""), meta=meta)
    big: List[FileDiff] = []
    untracked: List[str] = []
    for f in listed["files"]:
        try:
            size = os.path.getsize(path_of(tree, f["path"]))
        except OSError:
            size = 0
        if size > S.MAX_FILE_BYTES:
            big.append(_too_large(f["path"], size, 0, "added" if f["status"] in ("A", "?")
                                  else "modified"))
        elif f["status"] == "?":
            untracked.append(f["path"])
    skip = [":(exclude,literal)" + f.path for f in big]
    code, out = _git(tree, "diff", base or "HEAD", "--no-color", "--no-ext-diff", "-U3", "-M",
                     "--", ".", *skip)
    if code != 0:
        return DiffSet(f"Session {session[:8]}", note=f"git diff failed: {out[:200]}", meta=meta)
    files = parse_unified(out[:MAX_DIFF_BYTES]) + big
    for rel in untracked:
        files.append(text_diff(rel, "", _read_text(tree, rel), status="added"))
    _sided(files, {"session": session})
    title = (f"Session {session[:8]} — worktree {b.get('branch') or tree} since "
             f"{(base or 'HEAD')[:10]}")
    note = "" if base else "base unknown — against HEAD"
    if listed.get("truncated"):
        note = (note + "; " if note else "") + f"first {SW.MAX_CHANGED_FILES} files listed"
    return DiffSet(title, sorted(files, key=lambda f: f.path), note, meta=meta)


def write_diff(root: str, snap_id: str) -> DiffSet:
    """ONE write (R9, B-F2): the previous capture of the same file by the same session (chain) →
    this capture. Never "→ the working tree", which mixed in every later write by anyone."""
    snap = S.get(root, snap_id)
    if snap is None:
        return DiffSet("One write", note=f"no snapshot {snap_id}")
    ids = set(_chain(root, snap.session)) if snap.session else {""}
    prev: Optional[S.Snapshot] = None
    n = total = 0
    for s in S.timeline(root, path=snap.path):
        if s.session not in ids:
            continue
        if s.kind == S.AFTER:
            total += 1
        if s.id == snap.id:
            n = total
            break
        prev = s
    for s in S.timeline(root, path=snap.path):          # count the writes after it too
        if s.session in ids and s.kind == S.AFTER and s.t > snap.t:
            total += 1
    title = f"{snap.path}: write {n} of {total}" if snap.kind == S.AFTER else \
        f"{snap.path}: as the session found it"
    if snap.state == S.TOO_LARGE or (prev is not None and prev.state == S.TOO_LARGE):
        return DiffSet(title, [_too_large(snap.path, snap.size, 1)],
                       meta={"write": n, "writes": total, "prev": prev.id if prev else ""})
    old = S.content_of(root, prev) if prev is not None else ""
    fd = text_diff(snap.path, old, S.content_of(root, snap))
    _sided([fd], {"snap": snap.id})
    note = "" if prev is not None else "no earlier capture of this file by this session — " \
                                        "shown as created by this write"
    return DiffSet(title, [fd], note, meta={"write": n, "writes": total,
                                           "prev": prev.id if prev else ""})


def regions(old: str, new: str) -> List[Dict[str, Any]]:
    """Changed regions of `new` against `old` on the NEW side's line numbers (the Code gutter's
    shape): `add`, `mod`, `del` (marked at the line the removed lines preceded)."""
    a, b = old.splitlines(), new.splitlines()
    out: List[Dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        if j2 > j1:
            out.append({"start": j1 + 1, "end": j2, "kind": "add" if tag == "insert" else "mod"})
        else:
            out.append({"start": max(1, j1 + 1), "end": max(1, j1 + 1), "kind": "del",
                        "removed": i2 - i1})
    return out


def session_regions(root: str, session: str, rel: str, text: str,
                    code_root: Optional[str] = None) -> Optional[List[Dict[str, Any]]]:
    """R28 — the Code gutter under "Viewing: session X": `rel`'s regions against what the session
    found (its base commit in its worktree, or its first BEFORE snapshot). None when the session
    did not change this file."""
    from .. import session_worktrees as SW
    ids = _chain(root, session)
    for sid in ids:
        b = SW.binding(root, sid)
        if b and os.path.isdir(str(b["path"])):
            tree = str(b["path"])
            rev = b.get('base') or 'HEAD'
            if (blob_size(tree, rev, rel) or 0) > S.MAX_FILE_BYTES:
                return None                       # too large to diff by region (ST-11)
            out = show_text(tree, rev, rel)
            if out is None:
                code2, untracked = _git(tree, "ls-files", "--others", "--exclude-standard",
                                        "--", rel)
                return [{"start": 1, "end": 10 ** 9, "kind": "add"}] \
                    if code2 == 0 and untracked.strip() else None
            return regions(out, text) if out != text else None
    befores = [s for sid in ids for s in S.timeline(root, session=sid, path=rel)]
    if not befores:
        return None
    befores.sort(key=lambda s: s.t)
    first = befores[0]
    old = S.content_of(root, first) if first.kind == S.BEFORE else ""
    if old is None:
        return None
    return regions(old, text)


def between(root: str, a_id: str, b_id: str) -> DiffSet:
    """Two snapshots of the SAME file — the diff at any point in time. `b_id` may be "work" for the
    file as it is now."""
    a = S.get(root, a_id)
    if a is None:
        return DiffSet("Point in time", note=f"no snapshot {a_id}")
    if b_id == "work":
        new = _read_text(root, a.path)
        label = "now"
    else:
        b = S.get(root, b_id)
        if b is None or b.path != a.path:
            return DiffSet("Point in time", note="both points must be snapshots of the same file")
        new = S.content_of(root, b)
        label = b.id
    fd = text_diff(a.path, S.content_of(root, a), new)
    _sided([fd], {"work": "1"} if b_id == "work" else {"snap": b_id})
    return DiffSet(f"{a.path}: {a.id} → {label}", [fd])


_REF = re.compile(r"^[\w./@^~][\w./@^~-]{0,199}$")   # never a leading "-" (a git option)


def refs(root: str, base: str, head: str) -> DiffSet:
    """`base...head` — what `head` changed since it left `base` (the review a PR shows)."""
    if not (_REF.match(base or "") and _REF.match(head or "")) or ".." in base + head:
        return DiffSet("Compare", note="refs must be plain branch / commit names")
    if not is_git(root):
        return DiffSet("Compare", note="not a git repository")
    code, out = _git(root, "diff", "--no-color", "--no-ext-diff", "-U3", "-M", "--end-of-options",
                     f"{base}...{head}")
    if code != 0:
        return DiffSet(f"{base}...{head}", note=out.strip()[:300])
    return DiffSet(f"{base}...{head}", _sided(parse_unified(out[:MAX_DIFF_BYTES]),
                                              {"rev": head}), meta={"base": base, "head": head})


def branches(root: str) -> List[str]:
    code, out = _git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads")
    return [b for b in out.splitlines() if b] if code == 0 else []


def parse_pr_url(url: str) -> Optional[Tuple[str, str, int]]:
    m = _PR_URL.match((url or "").strip())
    return (m.group(1), m.group(2), int(m.group(3))) if m else None


_SCP = re.compile(r"^(?:[^@/:]+@)?([^@/:]+):([^/].*)$")


def _origin_slug(remote: str) -> Optional[str]:
    """`owner/repo` of a remote on the host github.com EXACTLY (https / ssh / scp-style),
    lowercased — or None. Compared for EQUALITY by the caller: `acme/widgets-evil` is not
    `acme/widgets`, and `github.com.evil.com` / `github.com@evil.com` are not github.com."""
    from urllib.parse import urlsplit
    text = (remote or "").strip()
    if "://" in text:
        try:
            u = urlsplit(text)
            host, path = (u.hostname or ""), u.path
        except ValueError:
            return None
    else:
        m = _SCP.match(text)
        if not m:
            return None
        host, path = m.group(1), m.group(2)
    if host.lower() != "github.com":
        return None
    parts = [p for p in path.strip("/").split("/") if p]
    if len(parts) != 2:
        return None
    repo = parts[1][:-4] if parts[1].lower().endswith(".git") else parts[1]
    return f"{parts[0]}/{repo}".lower()


def pr(root: str, url: str) -> DiffSet:
    """A GitHub PR by URL: `git fetch origin pull/<n>/head` with the user's own git login (mokata
    stores no token), then the PR head against its merge-base with the default branch."""
    parsed = parse_pr_url(url)
    if parsed is None:
        return DiffSet("Pull request", note="not a GitHub PR URL "
                                            "(https://github.com/<owner>/<repo>/pull/<n>)")
    owner, repo, num = parsed
    if not is_git(root):
        return DiffSet(f"PR #{num}", note="not a git repository")
    code, remote = _git_user(root, "remote", "get-url", "origin")
    if code != 0 or _origin_slug(remote) != f"{owner}/{repo}".lower():
        return DiffSet(f"PR #{num}", note=f"this repo's `origin` is not {owner}/{repo} — open the "
                                          f"window in a checkout of that repo")
    code, out = _git_user(root, "fetch", "--no-tags", "origin", f"pull/{num}/head",
                     timeout=FETCH_TIMEOUT)
    if code != 0:
        return DiffSet(f"PR #{num}", note=f"git fetch failed (your git login is used; mokata "
                                          f"stores no token): {out.strip()[:200]}")
    code, head = _git(root, "rev-parse", "FETCH_HEAD")
    base = None
    for cand in ("origin/HEAD", "origin/main", "origin/master"):
        c, out = _git(root, "rev-parse", "--verify", cand)
        if c == 0:
            base = cand
            break
    if base is None or code != 0:
        return DiffSet(f"PR #{num}", note="could not find the default branch to compare against")
    result = refs(root, base, head.strip())
    result.title = f"PR #{num} ({owner}/{repo}) against {base}"
    return result


__all__ = ["Line", "Hunk", "FileDiff", "DiffSet", "is_git", "parse_unified", "text_diff",
           "live", "session_diff", "write_diff", "regions", "session_regions", "mokata_written",
           "between", "refs", "branches", "parse_pr_url", "pr"]
