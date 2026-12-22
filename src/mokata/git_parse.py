"""0.0.32 H7b — THE git PARSE door: the user's and the system's git config never shape what mokata
parses out of git (the class behind H7a's `diff.noprefix` red and the verifier's
`diff.suppressBlankEmpty` finding).

Pinning hostile keys one by one (`-c diff.noprefix=false`, …) is the INSTANCE fix: git grows new
output-shaping keys (`diff.suppressBlankEmpty`, `diff.orderFile`, `status.relativePaths`,
`log.showSignature`, `color.*`, …) and every one of them would be a new red. The class fix is to
not read the user's or the system's config at all on a call whose output mokata parses:

    env(root, environ)  the caller's environment minus every `GIT_CONFIG*` variable (that family —
                        `GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT`/`KEY_n`/`VALUE_n` — is config
                        too, the "command" scope; the desktop app exports it), plus
                        `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_SYSTEM` = the null device, and
                        `GIT_CONFIG_GLOBAL` = a SANITISED global config (below).
    argv(root, *args)   `git -C <root> <args>`. Pass `env=env(root)` with it, always.

⭐ The sanitised global config (H7b r2). Some keys say what the user's FILES MEAN rather than how
git PRINTS them; dropping those would change the answer, not the format. They are read once from
the user's real global and system config (scopes `global`/`system` only, `--includes`, so an
`includeIf` that applies to `root` is resolved) and written, system first then global — git's own
order — into a private temp file that `GIT_CONFIG_GLOBAL` points at:

    safe.directory              a repo the user marked safe stays readable (honoured in global)
    core.autocrlf / core.eol    a CRLF checkout on Windows is not "every line changed"
    core.safecrlf
    core.excludesFile           the user's global ignore file keeps hiding what it hides (`~` is
    core.attributesFile         expanded here) and their global `text`/`eol`/`binary` attributes
    core.longpaths / core.symlinks   Git for Windows' system defaults
    filter.<driver>.clean/smudge/process/required   how git LFS (and every filter) works: without
                                the driver every filter-managed file reads as modified
    lfs.*                       git-lfs reads its own settings through git config

Round 1 passed these as `-c`. That is the COMMAND scope, which outranks the repository's own
config: a user's global `core.autocrlf` or `core.excludesFile` beat the repo-local setting, so the
door answered differently from the user's own `git status` (verifier F2'). In the GLOBAL scope the
repo's local config wins, exactly as git intends.

Any key NOT on the list — every `diff.*`, `status.*`, `color.*`, `log.*`, `core.quotePath`, and
one git adds next year — is simply never read: a new hostile key needs no code change here
(`tests/test_h7b_git_parse_door.py` walks a hostile HOME and wants a byte-identical answer).

The file is cached per process, keyed on (root, size + mtime of every file git reads as global or
system config), so an edited `~/.gitconfig` reaches the long-lived IDE server without a restart and
the one `git config` read stays off every later call. It lives in a private `mkdtemp` directory
(0700, file 0600) — never under the user's HOME config — named by its content's hash, re-written if
a temp cleaner removed it, and deleted with the directory when the process exits. Nothing to
forward (the common case) writes nothing: `GIT_CONFIG_GLOBAL` is then the null device.

What is NOT a parse call, and so does not come through this door (each is a row of
`USER_FACING`, which `tests/test_h7b_git_parse_door.py` holds against every git argv in `src/`):
a call that WRITES the user's repository or talks to a remote on their behalf needs their identity
(`user.name` for a rebase's committer), their credential helper and `url.insteadOf` (a fetch),
and their hooks. Those keep the user's config, deliberately. Stdlib only. Copyright 2026 MoStack.
Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import os
import re
import threading
from typing import Dict, List, Optional, Tuple

#: The meaning-bearing keys, as git reports them (section and name lower-case). An ERE that git's
#: `--get-regexp` and Python's `re` read the same way; Python re-checks every key git returns.
MEANING_RE = (r"^(safe\.directory"
              r"|core\.(autocrlf|eol|safecrlf|excludesfile|attributesfile|longpaths|symlinks)"
              r"|filter\..+\.(clean|smudge|process|required)"
              r"|lfs\..+)$")
_MEANING = re.compile(MEANING_RE)
_PATH_KEYS = ("core.excludesfile", "core.attributesfile")
_SCOPES = ("system", "global")
CONFIG_TIMEOUT = 5.0

#: (path under src/, enclosing qualname) -> why this git call keeps the user's config. Every git
#: argv in `src/` is built either here (`argv`) or inside one of these functions.
USER_FACING: Dict[Tuple[str, str], str] = {
    ("mokata/git_safe.py", "Git._argv"):
        "the gated merge commits as the user (user.name/email) under its own -c overrides "
        "(P21); it already shuts out every program a config can name",
    ("mokata/worktree.py", "_default_git"):
        "adds and prunes the user's worktrees (their identity and hooks); its reads print formats "
        "config does not change (`worktree list --porcelain`, `branch --format`, `symbolic-ref`, "
        "`rev-parse`). The dirtiness probe that decides whether a worktree is DELETED is a parse "
        "call and goes through the door (`_parse_git`), never through this runner",
    ("mokata/session_worktrees.py", "_git_user"):
        "rebases, removes and deletes the user's worktrees and branches (their identity, rerere "
        "and hooks)",
    ("mokata/ide/diffs.py", "_git_user"):
        "a PR fetch with the user's own git login (credential helper, url.insteadOf, proxy) and "
        "the `origin` URL as the user's insteadOf rewrites it",
    ("mokata/claims.py", "drive_cli"):
        "builds a throwaway scratch repo (init, add, commit) in a temp dir under a scratch HOME "
        "for the CLI write census; it parses nothing git prints",
}


def env(root: str, environ: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """The environment of a parse call in `root`: `environ` (default `os.environ`) minus every
    `GIT_CONFIG*` variable; no system config; the global config is the sanitised file."""
    base = os.environ if environ is None else environ
    out = {k: v for k, v in base.items() if not k.upper().startswith("GIT_CONFIG")}
    out.update({"GIT_CONFIG_GLOBAL": global_file(root), "GIT_CONFIG_SYSTEM": os.devnull,
                "GIT_CONFIG_NOSYSTEM": "1"})
    return out


def argv(root: str, *args: str) -> List[str]:
    """`git -C <root> <args>` — pass `env=env(root)` with it, always."""
    return ["git", "-C", root, *args]


_lock = threading.Lock()
_cache: Dict[Tuple[str, Tuple], str] = {}
_CACHE_MAX = 64
_dir: List[str] = []                           # the private directory, once made ([] = not yet)


def _stamp() -> Tuple:
    """Size and mtime of every file git reads as global/system config (or that names them)."""
    home = os.path.expanduser("~")
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    paths = [os.environ.get("GIT_CONFIG_GLOBAL") or "", os.environ.get("GIT_CONFIG_SYSTEM") or "",
             os.path.join(home, ".gitconfig"), os.path.join(xdg, "git", "config"),
             "/etc/gitconfig"]
    out = []
    for p in paths:
        try:
            st = os.stat(p) if p else None
        except OSError:
            st = None
        out.append((p, st.st_size, st.st_mtime_ns) if st else (p, None, None))
    return tuple(out)


def global_file(root: str) -> str:
    """The sanitised global config for `root` (the null device when there is nothing to forward),
    cached per (root, config stamp)."""
    key = (os.path.abspath(root), _stamp())
    with _lock:
        hit = _cache.get(key)
        if hit is not None and (hit == os.devnull or os.path.exists(hit)):
            return hit
    text = render(_read_meaning(root))
    path = _write(text) if text else os.devnull
    with _lock:
        if len(_cache) >= _CACHE_MAX:          # stale stamps of an edited config: start over
            _cache.clear()
        _cache[key] = path
    return path


def _read_meaning(root: str) -> List[Tuple[str, Optional[str]]]:
    """The meaning keys of the user's system and global config, in git's own order (system first,
    so a global value wins), as (key, value); value None is a bare boolean key. [] when git cannot
    say."""
    import subprocess                          # lazy: hook-path modules import this one
    from .quiet_spawn import hidden
    try:
        p = subprocess.run(["git", "-C", root, "config", "--show-scope", "--null", "--includes",
                            "--get-regexp", MEANING_RE], capture_output=True,
                           stdin=subprocess.DEVNULL, timeout=CONFIG_TIMEOUT, **hidden())
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    if p.returncode != 0:                      # 1 = none of the keys is set: nothing to forward
        return []
    fields = p.stdout.decode("utf-8", "replace").split("\0")
    out: List[Tuple[str, Optional[str]]] = []
    for scope, kv in zip(fields[0::2], fields[1::2]):
        key, nl, value = kv.partition("\n")
        if scope in _SCOPES and _MEANING.match(key):
            out.append((key, value if nl else None))
    return out


def _quote(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")


def render(entries: List[Tuple[str, Optional[str]]]) -> str:
    """`entries` as a git config file, one section header per entry so the order is kept exactly.
    Every value is quoted and escaped; `~` in a path key is expanded here."""
    lines: List[str] = []
    for key, value in entries:
        section, _dot, rest = key.partition(".")
        sub, _dot, name = rest.rpartition(".")
        if not name or "\n" in sub:
            continue
        lines.append('[%s "%s"]' % (section, sub.replace("\\", "\\\\").replace('"', '\\"'))
                     if sub else "[%s]" % section)
        if value is None:
            lines.append("\t" + name)
            continue
        if key in _PATH_KEYS and value.startswith("~"):
            value = os.path.expanduser(value)
        lines.append('\t%s = "%s"' % (name, _quote(value)))
    return "\n".join(lines) + "\n" if lines else ""


def _private_dir() -> str:
    """The process's private directory (0700, made by `mkdtemp`), removed at exit by the process
    that made it (a forked child never removes its parent's)."""
    if not _dir:
        import atexit
        import shutil
        import tempfile
        made = tempfile.mkdtemp(prefix="mokata-gitcfg-")
        owner = os.getpid()
        atexit.register(lambda: os.getpid() == owner and shutil.rmtree(made, True))
        _dir.append(made)
    return _dir[0]


def _write(text: str) -> str:
    """`text` as a 0600 file in the private directory, named by its hash; the null device when the
    file cannot be written (then nothing is forwarded — the parse is never read off the user's
    raw config instead)."""
    import hashlib
    import tempfile
    try:
        with _lock:
            folder = _private_dir()
        os.makedirs(folder, 0o700, exist_ok=True)       # a temp cleaner may have removed it
        path = os.path.join(folder, hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]
                            + ".gitconfig")
        if os.path.exists(path):
            return path
        fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
        return path
    except OSError:
        return os.devnull
