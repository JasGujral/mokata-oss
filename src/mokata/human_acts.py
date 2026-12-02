"""TR-1 (0.0.30 lane B) — the four HUMAN ACTS and the one thing that makes them human: the approval
passphrase (J15).

THE RULE (lane B's design note, §3.0)
    Deciding a proposal, overriding a gate, changing a setting the gates or the test runner trust, and
    recording a test run from the command line commit only after the person's APPROVAL PASSPHRASE is
    verified. A flag, an env var, a tool parameter, piped stdin, process ancestry, a code shown on a
    screen — none of them stands in for it. The passphrase is never printed, logged, put in a route
    answer, on the event stream, or in the model's context.

WHY A SECRET AND NOT "IS THIS AN AGENT'S TERMINAL" — the wave-0 refute broke every ancestry test (a
parent that exits truncates the chain; tmux/screen/launchctl sever it by construction) and showed that
host tools (`read_terminal`, computer use) read anything mokata prints. A secret the person types with
echo off is never on any screen, so no screen-reading tool can learn it. `agent_origin` survives only
to choose the WORDING of the prompt; it never grants and never refuses.

WHAT THIS MODULE IS
  * `ACTS` — the one table of human acts; the gate-guard hook's lane 0 (`command_acts`/`tool_acts`) and
    setup's Claude Code deny rules (`deny_rules`) are generated from it. Both only refuse EARLY and say
    why; the property is the passphrase.
  * the passphrase store: scrypt (pinned parameters) in a file only this user can read, under the user's REAL home —
    resolved from the account database, never from `$HOME`/`$XDG_CONFIG_HOME`/`%APPDATA%`, which an
    agent could point at a file it wrote (attack record, `0030-evidence/B/rule-attack.md` H1).
  * the lock: 5 consecutive wrong answers from ANY route (CLI and the review window share the count in
    the file) lock it 15 minutes, doubling per further lock, at most 24 hours. The count is kept under an
    OS file lock held across the scrypt, so concurrent guesses cannot each see "0 wrong so far".
  * `passphrase_check` — THE public function lane F calls for the IDE terminal tier: the state of the
    passphrase and, given a text, its verdict (same lock, same ledger).
  * `GATE_TRUSTED_KEYS` — the manifest keys the runner and the gates read (derived and pinned by
    `tests/test_tr1_trusted_keys_derived.py` in both directions).

RESIDUE (stated, not hidden): a program the agent writes that changes mokata's files directly (this
file included) or the code; a browser tool scripting the review window while the person types; anyone
the person tells; a lock-out an agent provokes by guessing wrong five times (the person's way out is to
wait, or to delete the file by hand and set a new passphrase).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import posixpath
import re
import stat
import sys
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from . import MOKATA_DIR
from .errors import MokataError

# ======================================================================================= the acts

#: (act id, the CLI words that start it). `approve` covers `--reject`, `--list` and `--set-passphrase`
#: (the hook and the deny rules refuse the verb whole; only the decide/set paths ask for the passphrase).
ACTS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("approve", ("approve",)),
    ("gate-override", ("gate", "override")),
    ("test-run", ("progress", "test-run")),
    ("config-trusted", ("config", "set")),       # only for a key in GATE_TRUSTED_KEYS (or a parent)
    ("config-wizard", ("config", "wizard")),
)

#: The gate name lane 0's refusal reports.
GATE_HUMAN_ACT = "human-act"

#: The manifest keys a runner or a gate reads (dotted from the manifest root). DERIVED: the test reads
#: every reader on the path from `observe`/`run_full_suite`/the gates to the spawned argv through a
#: recording manifest, AST-scans those modules for literal settings keys, and reds when the union and
#: this tuple differ in either direction.
GATE_TRUSTED_KEYS: Tuple[str, ...] = (
    "settings.baseline.silence_seconds",
    "settings.baseline.test_command",
    "settings.python",
)

#: Inline code that names one of these mints a decision without a mokata command. Pinned equal to the
#: source constants by the test (`OVERRIDE_PREFIX`, `PROPOSAL_PREFIX`, `TDD_STATE_PREFIX`,
#: `TEST_RUNS_PREFIX`), so a rename cannot silently drop one.
MINT_SYMBOLS: Tuple[str, ...] = (
    "approval.approve", "approval.reject", "gate_override__", "write_proposal__", "tdd_phase__",
    "test_runs__", "record_test_run", "tdd_state.record", "config_set", "human_acts.verify",
    "set_passphrase",
)
_MINT_RE = re.compile("|".join(re.escape(s) for s in MINT_SYMBOLS)
                      + r"|['\"]mokata(?:\.exe)?['\"]\s*,\s*['\"](?:approve|gate|progress|config)['\"]")


def is_trusted_key(key: str) -> bool:
    """Is `key` (dotted from the manifest root) a trusted key, a parent that replaces one, or a child
    whose write turns one into a mapping (round 3, L1: `settings.python.x` replaces `settings.python`)?

    Read through `config_cmd.key_parts` — the exact parts the write will write (round 2, H1) — so the
    check and the write can never disagree about which path a spelling names."""
    from .config_cmd import key_parts
    k = ".".join(key_parts(key))
    if not k:
        return False
    return any(t == k or t.startswith(k + ".") or k.startswith(t + ".") for t in GATE_TRUSTED_KEYS)


# ================================================================================ the manifest door
#: Round 3 (H-A). The ONE function that writes `.mokata/manifest.json`. Every manifest writer in
#: `src/` calls it (pinned by `tests/test_tr1_manifest_door.py`, derived from the source), so the
#: trusted-key rule is a property of the write, not of whichever command happened to reach it.

_ABSENT = object()


def _at(data: Any, key: str) -> Any:
    cur = data
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return _ABSENT
        cur = cur[part]
    return cur


def _typed(value: Any) -> str:
    """`value` spelled with its JSON type (round 4, D21): `0`, `false` and `0.0` are three values, not
    one — Python's `0 == False` must not let a write swap one for another unseen."""
    return "<absent>" if value is _ABSENT else json.dumps(value, sort_keys=True)


def trusted_changes(old: Any, new: Any) -> List[str]:
    """The trusted keys whose value differs between two manifests — added, changed or removed,
    compared type-strictly."""
    return [k for k in GATE_TRUSTED_KEYS if _typed(_at(old, k)) != _typed(_at(new, k))]


def manifest_on_disk(path: str) -> Dict[str, Any]:
    """The manifest at `path` as data; `{}` when absent or unreadable (so every trusted key the new
    one carries reads as ADDED — fail closed)."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def trusted_refusal(keys: Sequence[str]) -> str:
    return (f"refused — this changes {', '.join(keys)}: setting(s) mokata's gates or test runner "
            f"trust (added, changed or removed all count). That needs your approval passphrase, "
            f"typed at your terminal or in the review window's masked field. Nothing was written.")


class TrustedKeysChanged(MokataError):
    """A manifest write that changes a trusted key without the person's passphrase."""

    def __init__(self, keys: Sequence[str]) -> None:
        self.keys = list(keys)
        super().__init__(trusted_refusal(self.keys))


def keep_trusted(path: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """`data` with the trusted keys exactly as the manifest at `path` has them — for a writer that
    rebuilds the whole file (`init --force`) and does not own those keys."""
    import copy
    old = manifest_on_disk(path)
    out = copy.deepcopy(data)
    for k in GATE_TRUSTED_KEYS:
        parts = k.split(".")
        value = _at(old, k)
        node = out
        for p in parts[:-1]:
            nxt = node.get(p) if isinstance(node, dict) else None
            if not isinstance(nxt, dict):
                if value is _ABSENT:
                    node = None
                    break
                nxt = node[p] = {}
            node = nxt
        if node is None:
            continue
        if value is _ABSENT:
            node.pop(parts[-1], None)
        else:
            node[parts[-1]] = copy.deepcopy(value)
    return out


def write_manifest(path: str, text: str, *, person_verified: bool = False) -> None:
    """THE manifest write door. Refuses (raises `TrustedKeysChanged`) when `text` changes a trusted
    key against what is on disk and the person has not typed their passphrase for this write."""
    from .atomicfile import atomic_write_text
    changed = trusted_changes(manifest_on_disk(path), json.loads(text))
    if changed and not person_verified:
        raise TrustedKeysChanged(changed)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    atomic_write_text(path, text)           # R-MAN — a crash leaves the OLD manifest, whole


# ============================================================================ protected destinations
#: Round 4 (D21 H1). A path a CALLER names (`vault pull <name> <dest>`, `memory export --file`, …) is
#: a write like any other: it must not land on the manifest, or anywhere in a `.mokata/` or
#: `.claude/` folder — mokata's own state and Claude Code's settings. ONE function decides it, and
#: every caller-path writer in `src/` calls it (pinned by `tests/test_tr1_manifest_door.py`).
PROTECTED_DIRS = (MOKATA_DIR, ".claude")


class ProtectedDestination(MokataError):
    """A write to a caller-named path that resolves into `.mokata/` or `.claude/`, or that is
    another name (a hard link, a link swapped in) for a file."""

    LINKED = "linked"
    NOT_A_FILE = "not-a-file"

    def __init__(self, path: str, why: str = "") -> None:
        self.path = path
        self.why = why
        if why == self.NOT_A_FILE:
            msg = (f"refused — {path} is not a regular file (a folder, a FIFO, a device, or a name "
                   f"ending in a slash). Name a file. Nothing was written.")
        elif why == self.LINKED:
            msg = (f"refused — {path} is another name for a file (a hard link, or a link that "
                   f"appeared after the check). A write there could land in mokata's manifest or "
                   f"Claude Code's settings. Remove it or name a new destination. Nothing was "
                   f"written.")
        else:
            msg = (f"refused — {path} is inside a .mokata/ or .claude/ folder (mokata's own state "
                   f"and manifest, or Claude Code's settings). Name a destination outside them. "
                   f"Nothing was written.")
        super().__init__(msg)


def _user_homes() -> List[str]:
    """The user's home, from the environment AND (POSIX) the account — an agent can set `$HOME`."""
    homes = [os.path.expanduser("~")]
    if os.name != "nt":
        try:
            homes.append(_real_home())
        except (KeyError, ImportError, OSError):
            pass
    return [os.path.realpath(h) for h in homes if h and h != "~"]


def _ancestors(real: str) -> List[str]:
    """Every directory above the destination, up to the filesystem root. Round 6 (D23 M-1): the
    walk is cut by NOTHING — a `.git` (folder or file) planted inside a protected folder made the
    round-5 walk stop there and drop the folder that held it."""
    out: List[str] = []
    cur = os.path.dirname(real)
    while True:
        out.append(cur)
        parent = os.path.dirname(cur)
        if parent == cur:
            return out
        cur = parent


def _linked_worktree_of(root: str, anchor: str) -> bool:
    """Does git's own bookkeeping say `root` is a linked worktree OF `anchor`? Its `.git` is a FILE
    naming a folder under `<anchor>/.git/worktrees/`, AND that folder's `gitdir` file points back at
    `root/.git`. A `git init` makes a `.git` FOLDER and does not qualify. This is clause (2) of D24
    only: anyone who can write the repo can forge both files, so it never decides on its own —
    `_claude_worktree` also demands Claude Code's layout."""
    from . import fs_identity as FI
    dotgit = os.path.join(root, ".git")
    try:
        if not stat.S_ISREG(os.lstat(dotgit).st_mode):
            return False
        with open(dotgit, encoding="utf-8") as fh:
            line = fh.readline().strip()
        if not line.startswith("gitdir:"):
            return False
        admin = os.path.realpath(os.path.join(root, line[len("gitdir:"):].strip()))
        if not FI.require_inside(admin, os.path.join(anchor, ".git", "worktrees")):
            return False
        with open(os.path.join(admin, "gitdir"), encoding="utf-8") as fh:
            back = fh.readline().strip()
    except (OSError, UnicodeDecodeError):
        return False
    return bool(back) and FI.same_entry(os.path.join(admin, back), dotgit)


def _claude_worktree(root: str, anc: str) -> bool:
    """D24 clauses (1) and (2): `root` IS `<anc>/.claude/worktrees/<name>` — Claude Code's layout,
    never `.claude` itself, never another subfolder (`.claude/commands`), never deeper — and git
    says it is a linked worktree of `anc`."""
    from . import fs_identity as FI
    parent, name = os.path.split(root)
    if not name or not FI.same_entry(parent, os.path.join(anc, ".claude", "worktrees")):
        return False
    return _linked_worktree_of(root, anc)


def _protected_bases(real: str, root: str) -> List[Tuple[str, str]]:
    """(folder, its name) for every protected folder: the caller's `root`'s own `.mokata/` and
    `.claude/`, the same two of EVERY directory above the destination, and the user's `~/.claude/`.

    One carve-out, and only one (D24): `<anc>/.claude` is skipped when ALL hold — (1) the root is
    `<anc>/.claude/worktrees/<name>`; (2) git says the root is a linked worktree of `<anc>`; (3) the
    destination is inside the root; (4) the folder is not `~/.claude`, which is appended below and
    never skipped. The root's OWN two folders are never carved out. A `.git` file alone proves
    nothing: it can be planted at `.claude/` or `.claude/commands/` (the coordinator's c6)."""
    from . import fs_identity as FI
    root = os.path.realpath(os.path.abspath(os.path.expanduser(root)))
    out = [(os.path.join(root, d), d) for d in PROTECTED_DIRS]
    for anc in _ancestors(real):
        for d in PROTECTED_DIRS:
            base = os.path.join(anc, d)
            if d == ".claude" and FI.require_inside(real, root) and _claude_worktree(root, anc):
                continue
            out.append((base, d))
    out += [(os.path.join(h, ".claude"), ".claude") for h in _user_homes()]
    return out


def refuse_protected_dest(path: str, *, root: str, own: Sequence[str] = ()) -> str:
    """The destination a caller named, resolved (realpath — through every symlink), or raise
    `ProtectedDestination` when it is the manifest or inside a PROTECTED folder: `root`'s own
    `.mokata/` or `.claude/`, the same two of the project the destination sits in, or the user's
    `~/.claude/`. Case is folded on EVERY volume (a case-sensitive mount can still hold a casefolded
    directory or be mounted case-insensitively): `.MOKATA/x` is refused wherever it is spelled. `own` names the entries directly under
    `.mokata/` that this one writer produces by design (`backups` for a memory export) — those, and
    nothing else, pass. Returns the resolved path. Write it with `write_caller_path`, which calls
    this — a check on the NAME does not guard the inode (D22).

    `root` is REQUIRED (D23 M-1): every caller knows the project it writes for, so nothing is
    guessed — there is no root-less path to fall back to."""
    from . import fs_identity as FI          # the one containment door (fold + file identity)
    if not isinstance(root, str) or not root:
        raise TypeError("refuse_protected_dest: `root` is required — the project this write is for")
    real = os.path.realpath(os.path.abspath(os.path.expanduser(path)))
    owned = [o for o in own if o and o not in (".", "..", "manifest.json")
             and "/" not in o and "\\" not in o]               # the manifest is never anyone's to own
    for base, name in _protected_bases(real, root):
        if not FI.refuse_if_inside(real, base):
            continue
        if name == MOKATA_DIR and any(FI.require_inside(real, os.path.join(base, o)) for o in owned):
            continue
        raise ProtectedDestination(path)
    try:
        st = os.lstat(real)
    except OSError:
        return real
    _refuse_linked(path, real, st, root)
    return real


def _refuse_linked(path: str, real: str, st: os.stat_result, root: str) -> None:
    """An EXISTING destination that has a second name (`st_nlink > 1`) or IS a protected file
    (`samefile`, through a link) is refused: the name was checked, the inode was not (D22)."""
    if stat.S_ISREG(st.st_mode) and st.st_nlink > 1:
        raise ProtectedDestination(path, ProtectedDestination.LINKED)
    if any(os.path.samefile(real, p) for p in _protected_inodes(real, root)):
        raise ProtectedDestination(path, ProtectedDestination.LINKED)


#: The protected FILES an existing destination may not be another name for (`samefile`).
_PROTECTED_FILES = ((MOKATA_DIR, "manifest.json"), (".claude", "settings.json"),
                    (".claude", "settings.local.json"))


def _protected_inodes(real: str, root: str) -> List[str]:
    out = []
    for base, name in _protected_bases(real, root):
        out += [os.path.join(base, f) for d, f in _PROTECTED_FILES if d == name]
    return [p for p in out if os.path.exists(p)]


def write_caller_path(path: str, data: Any, *, root: str, own: Sequence[str] = ()) -> str:
    """THE writer of a path a caller names (round 5, D22 H1). `refuse_protected_dest`; then refuse
    an existing destination that has another name (`st_nlink > 1`) or IS a protected file
    (`samefile`); then write a temp file in the destination's directory (`O_EXCL|O_NOFOLLOW`) and
    `os.replace` it over the NAME. Replace swaps the name and never writes through it, so a hard
    link, or a symlink swapped in after the check, cannot carry the write into the manifest.
    `data` is str (UTF-8, `\\n` kept) or bytes. Returns the path written.

    Round 6 (D23): `root` is required, and only a REGULAR file is ever replaced — an existing FIFO,
    folder or device, or a name ending in a slash, is refused before anything is made."""
    if not os.path.basename(os.fspath(path)):           # `out/` names a folder, never a file
        raise ProtectedDestination(path, ProtectedDestination.NOT_A_FILE)
    real = refuse_protected_dest(path, root=root, own=own)
    if isinstance(data, str):
        data = data.encode("utf-8")
    parent, name = os.path.split(real)
    os.makedirs(parent, exist_ok=True)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    dir_fd = None
    if os.open in os.supports_dir_fd and os.replace in os.supports_dir_fd and nofollow:
        dir_fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | nofollow)
    try:
        if dir_fd is not None:              # the folder held is the folder checked (not swapped since)
            held, named = os.fstat(dir_fd), os.stat(parent)
            if (held.st_dev, held.st_ino) != (named.st_dev, named.st_ino):
                raise ProtectedDestination(path, ProtectedDestination.LINKED)
        try:
            st = (os.stat(name, dir_fd=dir_fd, follow_symlinks=False) if dir_fd is not None
                  else os.lstat(real))
        except FileNotFoundError:
            st = None
        mode = 0o666
        if st is not None:
            if not stat.S_ISREG(st.st_mode):              # a FIFO, folder, device, socket, link
                raise ProtectedDestination(path, ProtectedDestination.NOT_A_FILE)
            _refuse_linked(path, real, st, root)          # again, at the write (TOCTOU)
            mode = stat.S_IMODE(st.st_mode)
        tmp = f".{name}.{os.getpid()}.{hashlib.sha256(os.urandom(8)).hexdigest()[:12]}.tmp"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | nofollow | getattr(os, "O_BINARY", 0)
        fd = (os.open(tmp, flags, mode, dir_fd=dir_fd) if dir_fd is not None
              else os.open(os.path.join(parent, tmp), flags, mode))
        done = False
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            if dir_fd is not None:
                os.replace(tmp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
            else:
                os.replace(os.path.join(parent, tmp), real)
            done = True
        finally:
            if not done:
                try:
                    if dir_fd is not None:
                        os.unlink(tmp, dir_fd=dir_fd)
                    else:
                        os.unlink(os.path.join(parent, tmp))
                except OSError:
                    pass
    finally:
        if dir_fd is not None:
            os.close(dir_fd)
    return real


# ======================================================================================= deny rules

#: The spellings of the `mokata` verb that setup's deny rules name (Claude Code matches a Bash rule by
#: prefix; rules are not a security boundary — `bash -c` and interpreters are not seen through).
_DENY_HEADS = ("mokata", "python -m mokata", "python3 -m mokata", "uv run mokata", "uvx mokata")


def deny_rules() -> List[str]:
    """The Claude Code `permissions.deny` entries setup writes (and strip removes exactly), generated
    from `ACTS` and `GATE_TRUSTED_KEYS`. Deterministic order."""
    out: List[str] = []
    for head in _DENY_HEADS:
        for act, words in ACTS:
            if act == "config-trusted":
                for key in GATE_TRUSTED_KEYS:
                    out.append(f"Bash({head} config set {key} *)")
                continue
            out.append(f"Bash({head} {' '.join(words)} *)")
    out += ["Edit(.mokata/manifest.json)", "Edit(.mokata/temp_local/state/**)"]
    # Round 2 (D19 a): no file tool reads the passphrase's hash (Claude Code applies a Read rule to
    # every file-reading tool). `~/` when it is under the account home, else `//<absolute>`.
    out.append(f"Read({_deny_path(passphrase_path())})")
    return out


def _deny_path(p: str) -> str:
    """Claude Code's spelling of `p` in a permission rule: `~/<rel>` under the account home, else
    `//<absolute>` (separators through `repo_paths`, the tree's one conversion)."""
    from .repo_paths import name_of, split_path
    try:
        home = _real_home()
    except Exception:  # noqa: BLE001 — no account home: the absolute spelling still names it
        home = ""
    from . import fs_identity as FI          # round 5: the containment door, not a string test
    if home and FI.require_inside(p, home) and not FI.same_entry(p, home):
        return "~/" + name_of(p, home)
    return "//" + "/".join(split_path(p))


# ======================================================================================= the agent test

#: The environment variables whose presence says "an agent's shell". The ONE spelling in `src/`.
AGENT_ENV_MARKERS = ("CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION")


def agent_origin(environ: Optional[Dict[str, str]] = None, pid: Optional[int] = None,
                 lookup: Any = None) -> str:
    """"" or WHY this looks like an agent's process — WORDING AND FRICTION ONLY, never a verdict.

    Reasons: `CLAUDECODE` / `CLAUDE_CODE_CHILD_SESSION` set (non-empty), or an ancestor named in
    `session_ancestry.CLAUDE_NAMES` (`claude`, `node`). Its limits, stated for every caller (lane F
    included): any parent that exits truncates the chain (POSIX reparents to pid 1/launchd/a
    subreaper; Windows stops at a dead parent); tmux/screen servers and launchctl/at/cron sever it by
    construction; and it NAMES real people where a Claude process is above them (the Claude desktop
    app's Terminal panel, anything under `node`). That is why nothing refuses on it. `lookup`: a
    `session_ancestry` lookup (default: the system's; pass `False` to skip the walk)."""
    env = os.environ if environ is None else environ
    for name in AGENT_ENV_MARKERS:
        if env.get(name):
            return f"{name} is set"
    if lookup is False:
        return ""
    try:
        from . import session_ancestry as SA
        lk = SA.system_lookup() if lookup is None else lookup
        for apid, info in SA.ancestors(lk, pid):
            name = SA._short_name(getattr(info, "name", None))
            if name in SA.CLAUDE_NAMES:
                return f"a `{name}` process (pid {apid}) is above it"
    except Exception:  # noqa: BLE001 — wording only: a failed walk is no note
        return ""
    return ""


# ======================================================================================= the store

PASSPHRASE_FILENAME = "approval-passphrase.json"
#: The rule (round 2, D19 b; round 3, M-B): at least MIN_LENGTH characters, OR at least MIN_WORDS
#: words — and either way MIN_NONSPACE non-space and MIN_DISTINCT distinct characters; not on the common
#: list (letters and digits compared); not a common stem padded with digits or symbols; not one word (or
#: one unit) repeated. A same-user program that can read the hash file
#: can guess offline (§3.6 residue) — length and slowness are what make each guess expensive.
MIN_LENGTH = 16
MIN_WORDS = 4
MAX_LENGTH = 1024
MAX_WRONG = 5
LOCK_FIRST_S = 15 * 60
LOCK_MAX_S = 24 * 3600
#: Pinned scrypt parameters. A file that names any others is refused (a tampered n=2 is not a hash).
#: Round 2 (D19 c): one check costs ~0.3 s on an Apple M5 Pro (128 MiB; measured, evidence
#: `0030-evidence/B/scrypt-cost.txt`) — slow enough to make offline guessing expensive.
SCRYPT_N, SCRYPT_R, SCRYPT_P, SCRYPT_DKLEN = 2 ** 17, 8, 2, 32
SCRYPT_MAXMEM = 256 * 1024 * 1024
#: Passphrases refused outright (compared lower-cased with whitespace removed). A short built-in list:
#: the ones a guesser tries first, padded to pass the length rule.
def _alnum(text: str) -> str:
    """`text` lower-cased with every non-alphanumeric dropped — how the common list is compared, so
    `correct-horse-battery-staple` and `Correct Horse Battery Staple` are the same entry (round 3)."""
    return "".join(c for c in text.lower() if c.isalnum())


#: Round 3 (M-B): at least this many non-space characters and this many distinct ones, whichever of
#: the length or word rules was met.
MIN_NONSPACE = 12
MIN_DISTINCT = 6

#: Round 3 (M-B): a guesser's first stems; one of these with only digits or symbols before or after
#: it (`password12345678901`, `!!iloveyou2024!!`) is refused.
COMMON_STEMS = frozenset((
    "password", "passw0rd", "passphrase", "iloveyou", "qwerty", "qwertyuiop", "asdfgh", "letmein",
    "admin", "administrator", "welcome", "changeme", "trustno1", "opensesame", "monkey", "dragon",
    "football", "baseball", "superman", "starwars", "princess", "sunshine", "whatever", "master",
    "shadow", "abc123", "abcdef", "mokata", "approve", "secret",
))

COMMON_PASSPHRASES = frozenset(
    _alnum(p) for p in (
        "password", "passwordpassword", "password1234567890", "passw0rdpassw0rd", "1234567890123456",
        "qwertyuiopasdfgh", "qwertyuiopasdfghjkl", "letmeinletmein", "iloveyouiloveyou",
        "correct horse battery staple", "correct horse battery", "trustno1trustno1",
        "abcdefghijklmnop", "abcdefghijklmnopqrstuvwxyz", "the quick brown fox",
        "the quick brown fox jumps over the lazy dog", "mokata mokata mokata", "approve approve",
        "my approval passphrase", "my passphrase is secret", "this is my passphrase",
        "this is a passphrase", "changeme changeme", "administrator1234", "welcome to mokata",
        "opensesameopensesame", "monkeymonkeymonkey", "dragondragondragon", "football football",
        "baseball baseball", "superman superman", "starwars starwars", "princess princess",
        "sunshine sunshine", "whatever whatever", "passphrase passphrase",
    ))
SET_CMD = "mokata approve --set-passphrase"
LEDGER_SET = "passphrase_set"
LEDGER_WRONG = "passphrase_wrong"


class HumanActError(MokataError):
    """A human act could not proceed; the message names the way on. A HARD error (D5): it
    propagates to the act's caller, which refuses with the message — nothing falls back."""


def _real_home() -> str:
    """The user's home from the ACCOUNT, never from the environment (an agent can set `$HOME`)."""
    if os.name == "nt":
        return _win_appdata()
    import pwd
    return pwd.getpwuid(os.getuid()).pw_dir


def _win_appdata() -> str:
    """%APPDATA% from the shell's known-folder API (FOLDERID_RoamingAppData), not the env var."""
    return _win_known_folder("{3EB685DB-65F9-4CF6-A03A-E3EF65729F3D}")


#: The account's known folders, asked ONCE per process (`_warm_known_folders`, at import) and kept. The
#: shell expands a per-user folder from the process's OWN `%USERPROFILE%`, so asked later - after a test,
#: a wrapper or a tool has pointed that variable at a scratch home - it answers for THAT home: the
#: passphrase record's location moved under the process and a Windows shard of 3 000 tests went red on
#: it (0.0.30 W5, probe 45795237036). The account does not move while mokata runs.
_KNOWN_FOLDERS: Dict[str, str] = {}


def _win_known_folder(guid: str) -> str:
    """A Windows known folder by FOLDERID, from the shell's API (never the environment), asked once."""
    if guid in _KNOWN_FOLDERS:
        return _KNOWN_FOLDERS[guid]
    _KNOWN_FOLDERS[guid] = got = _ask_known_folder(guid)
    return got


def _ask_known_folder(guid: str) -> str:
    import ctypes
    from ctypes import wintypes
    import uuid

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                    ("Data4", wintypes.BYTE * 8)]
    u = uuid.UUID(guid)
    g = GUID(u.fields[0], u.fields[1], u.fields[2], (wintypes.BYTE * 8).from_buffer_copy(u.bytes[8:]))
    out = ctypes.c_wchar_p()
    shell32 = ctypes.WinDLL("shell32")
    # KF_FLAG_DONT_VERIFY (0x4000): the PATH is wanted, not proof the folder exists yet. Verified, a
    # fresh account or a fresh USERPROFILE (whose `AppData\\Roaming` nobody has made) failed here and
    # `mokata init` crashed with it (0.0.30 W5, probe 45780695469).
    hr = shell32.SHGetKnownFolderPath(ctypes.byref(g), 0x4000, None, ctypes.byref(out))
    if hr != 0:
        raise HumanActError(f"the Windows known folder {guid} cannot be found "
                            f"(HRESULT 0x{hr & 0xFFFFFFFF:08X})")
    try:
        return str(out.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(out)


def _warm_known_folders() -> None:
    """Ask for the two folders the passphrase record's location comes from, at import, while the
    process's environment is still the account's own. Never raises: a failure is raised again, by name,
    at the first real use."""
    if os.name != "nt":
        return
    for guid in ("{3EB685DB-65F9-4CF6-A03A-E3EF65729F3D}", "{5E6C858F-0E22-4760-9AFE-EA3317B67173}"):
        try:
            _win_known_folder(guid)
        except (HumanActError, OSError, AttributeError):   # raised again, by name, at the first use
            pass


def _config_home() -> str:
    """The directory that holds the passphrase file (tests replace this function, never the env)."""
    if os.name == "nt":
        return os.path.join(_real_home(), "mokata")
    return os.path.join(_real_home(), ".config", "mokata")


def passphrase_path() -> str:
    return os.path.join(_config_home(), PASSPHRASE_FILENAME)


def _check_dir(d: str) -> None:
    """The directory must be a real directory owned by this user that nobody else can write (POSIX).
    Refused with the reason otherwise — a swapped or shared directory is not a place for the secret."""
    if os.name == "nt":
        return
    st = os.lstat(d)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise HumanActError(f"{d} is not a plain directory (a link?) — refusing to keep the "
                            f"approval passphrase there")
    if st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise HumanActError(f"{d} is shared (owner or mode) — make it yours and private "
                            f"(chmod 700 {d})")
    parent = os.path.dirname(d)
    pst = os.stat(parent)
    if pst.st_uid not in (os.getuid(), 0) or pst.st_mode & 0o022:
        raise HumanActError(f"{parent} can be written by others — the passphrase directory under it "
                            f"could be swapped")


def _ensure_dir() -> str:
    d = _config_home()
    if not os.path.isdir(d):
        os.makedirs(os.path.dirname(d), exist_ok=True)
        from .winacl import make_private_dir
        try:
            make_private_dir(d)
        except FileExistsError:
            pass
    _check_dir(d)
    return d


def _read() -> Optional[Dict[str, Any]]:
    """The record, or None when there is none. Raises HumanActError for one that cannot be trusted."""
    path = passphrase_path()
    d = os.path.dirname(path)
    if not os.path.lexists(d):
        return None
    _check_dir(d)
    from .errors import RecordRefused
    from .winacl import read_private
    try:
        raw = read_private(path, limit=64 * 1024)
    except RecordRefused as exc:
        raise HumanActError(f"the approval passphrase file cannot be trusted ({exc}) — delete {path} "
                            f"and set a new one: `{SET_CMD}`") from None
    if raw is None:
        return None
    try:
        rec = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise HumanActError(f"the approval passphrase file is damaged — delete {path} and set a new "
                            f"one: `{SET_CMD}`") from None
    if not isinstance(rec, dict) or (rec.get("n"), rec.get("r"), rec.get("p"), rec.get("dklen")) != \
            (SCRYPT_N, SCRYPT_R, SCRYPT_P, SCRYPT_DKLEN) or not isinstance(rec.get("salt"), str) \
            or not isinstance(rec.get("hash"), str):
        raise HumanActError(f"the approval passphrase file does not hold mokata's hash — delete {path} "
                            f"and set a new one: `{SET_CMD}`")
    return rec


def _write(rec: Dict[str, Any]) -> None:
    from .atomicfile import atomic_write_text
    atomic_write_text(passphrase_path(), json.dumps(rec, sort_keys=True) + "\n", private=True)


def _lock():
    from .atomicfile import lock_path_for
    from .oslock import file_lock
    return file_lock(lock_path_for(passphrase_path()))


def _kdf(text: str, salt: bytes) -> bytes:
    return hashlib.scrypt(text.encode("utf-8"), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P,
                          dklen=SCRYPT_DKLEN, maxmem=SCRYPT_MAXMEM)


def _fingerprint(rec: Dict[str, Any]) -> str:
    return hashlib.sha256((rec["salt"] + rec["hash"]).encode()).hexdigest()[:16]


def rule_problem(text: str) -> str:
    """"" when `text` may be a passphrase, else why not (round 2, D19 b)."""
    if len(text) > MAX_LENGTH:
        return f"it must be at most {MAX_LENGTH} characters"
    words = text.lower().split()
    if len(text) < MIN_LENGTH and len(words) < MIN_WORDS:
        return f"it must be at least {MIN_LENGTH} characters, or {MIN_WORDS} or more words"
    flat = "".join(words)
    if len(flat) < MIN_NONSPACE:
        return f"it must have at least {MIN_NONSPACE} characters that are not spaces"
    if len(set(flat)) < MIN_DISTINCT:
        return f"it must use at least {MIN_DISTINCT} different characters"
    if flat.isdigit():
        return "it must not be all digits"
    core = re.sub(r"^[\W\d_]+|[\W\d_]+$", "", text.lower())
    if _alnum(text) in COMMON_PASSPHRASES or _alnum(core) in COMMON_PASSPHRASES:
        return "it is on the list of common passphrases a guesser tries first"
    if _common_words(text):
        return "it is a common passphrase with its words reordered"
    if _common_fragment(text):
        return "it is part of a common passphrase a guesser tries first"
    if not core or core in COMMON_STEMS:
        return "it is a common password with only digits or symbols around it"
    if (len(words) > 1 and len(set(words)) == 1) or re.fullmatch(r"(.+?)\1+", flat):
        return "it must not be one word (or one group of characters) repeated"
    if _repeated_chunk(text):
        return "it must not be mostly one group of characters repeated"
    if re.search(r"(.)\1{%d}" % (MAX_RUN - 1), flat):
        return f"it must not have {MAX_RUN} or more of the same character in a row"
    if _keyboard_walk(flat):
        return "it must not be a walk along the keyboard"
    if _sequence(flat):
        return "it must not be a run of letters or digits in order"
    if _stem_and_date(text):
        return "it must not be a common word with a year or date"
    return ""


#: Round 4 (D21 M3) — the floor's further rules. Each is its own function so a mutant can kill one
#: and leave the others standing (the tests name an example only that rule refuses).
MAX_RUN = 4
MIN_CHUNK = 3
WALK_SHARE = 0.75
SEQUENCE_SHARE = 0.8
_KEY_ROWS = ("1234567890-=", "qwertyuiop[]\\", "asdfghjkl;'", "zxcvbnm,./")
_KEY_AT = {c: (r, i) for r, row in enumerate(_KEY_ROWS) for i, c in enumerate(row)}
_DATE_WORDS = frozenset((
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "november", "december", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep",
    "sept", "oct", "nov", "dec", "spring", "summer", "autumn", "fall", "winter", "monday",
    "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "first", "second",
    "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth", "st", "nd",
    "rd", "th", "of", "the", "happy", "new", "year", "birthday",
))
_DATE_RE = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)|\d{1,4}[/.-]\d{1,2}[/.-]\d{1,4}")
_COMMON_PHRASES = tuple(p for p in (
    "correct horse battery staple", "the quick brown fox jumps over the lazy dog",
    "my approval passphrase", "my passphrase is secret", "this is my passphrase",
    "this is a passphrase", "welcome to mokata"))


def _common_words(text: str) -> bool:
    """A common phrase's words in another order (`horse battery staple correct`)."""
    words = sorted(re.findall(r"[a-z]+", text.lower()))
    return len(words) > 1 and any(words == sorted(p.split()) for p in _COMMON_PHRASES)


def _common_fragment(text: str) -> bool:
    """A long stretch of a common phrase (`the quick brown fox jumps over`)."""
    flat = _alnum(text)
    return len(flat) >= MIN_LENGTH and any(flat in _alnum(p) for p in _COMMON_PHRASES)


def _repeated_chunk(text: str) -> bool:
    """A chunk of >= MIN_CHUNK characters that makes up at least half the phrase. In a phrase of
    MIN_WORDS or more words the chunks are its words — `there together` shares `ether` by chance,
    and plain English of that length passes by design."""
    words = text.lower().split()
    flat = "".join(words)
    n, seen = len(flat), set()
    if len(words) >= MIN_WORDS:
        return any(len(w) >= MIN_CHUNK and words.count(w) > 1 and 2 * len(w) * words.count(w) >= n
                   for w in set(words))
    for size in range(MIN_CHUNK, n // 2 + 1):
        for i in range(n - size + 1):
            chunk = flat[i:i + size]
            if chunk in seen:
                continue
            seen.add(chunk)
            if 2 * size * flat.count(chunk) >= n and flat.count(chunk) > 1:
                return True
    return False


def _walk_lines() -> str:
    """Every straight line across the keyboard — the rows, the columns (`1qaz`), and the zig-zags
    between two rows (`1q2w3e`) — forwards and back, joined so a substring test searches them all."""
    rows = list(_KEY_ROWS)
    cols = ["".join(r[c] for r in rows if c < len(r)) for c in range(len(rows[0]))]
    zigs = ["".join(a + b for a, b in zip(rows[k], rows[k + 1])) for k in range(len(rows) - 1)]
    lines = rows + cols + zigs
    return "\0".join(lines + [s[::-1] for s in lines])


_WALK_TEXT = _walk_lines()


def _keyboard_walk(flat: str) -> bool:
    """Most of the phrase is stretches of MIN_CHUNK or more keys in a straight line on the keyboard
    (`1qaz2wsx…`, `zxcvbnm,./`, `qwerty asdf zxcv uiop`)."""
    i = covered = 0
    while i < len(flat):
        size = MIN_CHUNK
        while i + size <= len(flat) and flat[i:i + size] in _WALK_TEXT:
            size += 1
        if size > MIN_CHUNK:
            covered += size - 1
            i += size - 1
        else:
            i += 1
    return covered >= WALK_SHARE * len(flat)


def _sequence(flat: str) -> bool:
    """Characters in order, read straight or interleaved two or three ways (`abcdef…`, `1a2b3c…`,
    `abc abd abe …`): almost every step within each strand is 0 or 1 forwards or back."""
    for stride in (1, 2, 3):
        steps = [abs(ord(flat[i + stride]) - ord(flat[i])) <= 1 for i in range(len(flat) - stride)]
        if steps and sum(steps) >= SEQUENCE_SHARE * len(steps):
            return True
    return False


def _stem_and_date(text: str) -> bool:
    """A year or date with nothing but common stems and date words around it (`football2024`,
    `january first 2024`, `Summer2024!`)."""
    if not _DATE_RE.search(text):
        return False
    words = re.findall(r"[a-z]+", text.lower())
    return all(w in COMMON_STEMS or w in _DATE_WORDS for w in words)


def _ledger(root: Optional[str]):
    if not root:
        return None
    try:
        from . import MOKATA_DIR
        from .govern.ledger import AuditLedger
        md = os.path.join(root, MOKATA_DIR)
        return AuditLedger.from_mokata_dir(md) if os.path.isdir(md) else None
    except Exception:  # noqa: BLE001 — no ledger is no ledger row, never a failed act
        return None


def set_passphrase(new: str, old: Optional[str] = None, *, root: Optional[str] = None,
                   now: Optional[float] = None) -> Dict[str, Any]:
    """Set (or, with the old one, change) the approval passphrase. Ledgered. Raises HumanActError."""
    why = rule_problem(new)
    if why:
        raise HumanActError(f"not set — {why}")
    _ensure_dir()
    now = time.time() if now is None else now
    with _lock():
        cur = _read()
        if cur is not None:
            if old is None:
                raise HumanActError("a passphrase is already set — changing it needs the old one")
            if _locked_until(cur, now):
                raise HumanActError(_locked_text(_locked_until(cur, now)))
            if not hmac.compare_digest(_kdf(old, bytes.fromhex(cur["salt"])),
                                       bytes.fromhex(cur["hash"])):
                _wrong(cur, now, "change", root)
                raise HumanActError("not changed — the old passphrase is not right")
        salt = os.urandom(16)
        rec = {"v": 1, "kdf": "scrypt", "n": SCRYPT_N, "r": SCRYPT_R, "p": SCRYPT_P,
               "dklen": SCRYPT_DKLEN, "salt": salt.hex(), "hash": _kdf(new, salt).hex(),
               "created_at": now, "fails": 0, "locks": 0, "locked_until": 0}
        _write(rec)
    led = _ledger(root)
    if led is not None:
        led.record(LEDGER_SET, at=now, fingerprint=_fingerprint(rec), changed=cur is not None)
    return {"created_at": now, "path": passphrase_path()}


def _locked_until(rec: Dict[str, Any], now: float) -> float:
    until = rec.get("locked_until")
    if not isinstance(until, (int, float)) or until <= now:
        return 0.0
    return min(float(until), now + LOCK_MAX_S)         # a clock set back never extends it past 24 h


def _locked_text(until: float) -> str:
    return (f"the approval passphrase is LOCKED after {MAX_WRONG} wrong answers until "
            f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(until))} — wait, or delete "
            f"{passphrase_path()} by hand and set a new one (`{SET_CMD}`)")


def _wrong(rec: Dict[str, Any], now: float, route: str, root: Optional[str]) -> float:
    """Count one wrong answer (caller holds the lock); lock on the fifth. Returns the lock end or 0."""
    fails = int(rec.get("fails") or 0) + 1
    locks = int(rec.get("locks") or 0)
    until = 0.0
    if fails >= MAX_WRONG:
        locks += 1
        until = now + min(LOCK_FIRST_S * (2 ** (locks - 1)), LOCK_MAX_S)
        fails = 0
    rec.update(fails=fails, locks=locks, locked_until=until)
    _write(rec)
    led = _ledger(root)
    if led is not None:
        try:
            led.record(LEDGER_WRONG, at=now, route=route, locked_until=until or None)
        except Exception:  # noqa: BLE001 — the count is the control; the row is the record
            pass
    try:
        from .notify import announce_prompt
        announce_prompt(root or ".")
    except Exception:  # noqa: BLE001 — notify raises nothing by contract; belt and braces
        pass
    return until


@dataclass(frozen=True)
class PassphraseCheck:
    """THE answer lane F reads (the IDE terminal tier) and the review window shows.

    `ok`: None when no text was given (state only), else whether the text was the passphrase.
    `set`, `created_at`, `locked_until` (0 when not locked), `path`, `reason` (words for a refusal)."""
    ok: Optional[bool]
    set: bool
    created_at: Optional[float]
    locked_until: float
    path: str
    reason: str = ""

    def public(self) -> Dict[str, Any]:
        """For a route answer: never the passphrase, never the hash."""
        return {"ok": self.ok, "set": self.set, "created_at": self.created_at,
                "locked_until": self.locked_until or None, "reason": self.reason}


def passphrase_check(text: Optional[str] = None, *, route: str, root: Optional[str] = None,
                     now: Optional[float] = None) -> PassphraseCheck:
    """THE public check (lane F: the IDE terminal tier; the review window's approve card): the
    passphrase's state, and — given `text` — its verdict, under the shared lock and count. A wrong
    answer is counted, ledgered (`root`'s ledger) and announced; the fifth locks. Never raises."""
    now = time.time() if now is None else now
    path = ""
    try:
        path = passphrase_path()
        if text is None:
            rec = _read()
            if rec is None:
                return PassphraseCheck(None, False, None, 0.0, path,
                                       f"no approval passphrase is set — set it first: `{SET_CMD}`")
            until = _locked_until(rec, now)
            return PassphraseCheck(None, True, rec.get("created_at"), until, path,
                                   _locked_text(until) if until else "")
        if not os.path.lexists(os.path.dirname(path)):
            # Never let the lock create the directory (it would be made with the umask, not private).
            return PassphraseCheck(False, False, None, 0.0, path,
                                   f"no approval passphrase is set — set it first: `{SET_CMD}`")
        with _lock():
            rec = _read()
            if rec is None:
                return PassphraseCheck(False, False, None, 0.0, path,
                                       f"no approval passphrase is set — set it first: `{SET_CMD}`")
            until = _locked_until(rec, now)
            if until:
                return PassphraseCheck(False, True, rec.get("created_at"), until, path,
                                       _locked_text(until))
            good = hmac.compare_digest(_kdf(text, bytes.fromhex(rec["salt"])),
                                       bytes.fromhex(rec["hash"]))
            if good:
                if rec.get("fails") or rec.get("locks") or rec.get("locked_until"):
                    rec.update(fails=0, locks=0, locked_until=0)
                    _write(rec)
                return PassphraseCheck(True, True, rec.get("created_at"), 0.0, path)
            until = _wrong(rec, now, route, root)
            left = MAX_WRONG - int(rec.get("fails") or 0)
            return PassphraseCheck(False, True, rec.get("created_at"), until, path,
                                   _locked_text(until) if until else
                                   f"that is not your approval passphrase ({left} more before it "
                                   f"locks)")
    except HumanActError as exc:
        return PassphraseCheck(False if text is not None else None, False, None, 0.0, path, str(exc))
    except Exception as exc:  # noqa: BLE001 — a check that cannot run is a NO, never a yes
        return PassphraseCheck(False if text is not None else None, False, None, 0.0, path,
                               f"the approval passphrase could not be checked ({exc.__class__.__name__})")


def verify(text: str, *, route: str, root: Optional[str] = None,
           now: Optional[float] = None) -> PassphraseCheck:
    """`passphrase_check` with a text — the verdict a human act commits on."""
    return passphrase_check(text, route=route, root=root, now=now)


# ======================================================================================= the terminal

def _read_secret(prompt: str, getpass_fn: Optional[Callable[[str], str]]) -> Optional[str]:
    """Read with echo off. `getpass` falling back to an ECHOING read is refused, never used."""
    if getpass_fn is not None:
        return getpass_fn(prompt)
    import getpass
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(prompt)
        except getpass.GetPassWarning:
            return None
        except (EOFError, KeyboardInterrupt, OSError):
            return None


def _set_line(created_at: Optional[float]) -> str:
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(created_at)) if created_at else "?"
    return (f"(approval passphrase set {when} — if you did not set it, delete {passphrase_path()} "
            f"and set a new one)")


def require_person(act: str, *, root: Optional[str] = None, stdin: Any = None, stdout: Any = None,
                   getpass_fn: Optional[Callable[[str], str]] = None,
                   environ: Optional[Dict[str, str]] = None, lookup: Any = None,
                   out: Optional[Callable[[str], None]] = None,
                   now: Optional[float] = None) -> Optional[str]:
    """None when the person typed their approval passphrase at a real terminal (the act may commit),
    else the refusal in words. The caller has ALREADY printed the full render of the act."""
    from .prompt import real_terminal
    emit = out or (lambda s: print(s, file=sys.stderr))
    sin = sys.stdin if stdin is None else stdin
    sout = sys.stdout if stdout is None else stdout
    if not (real_terminal(sin) and real_terminal(sout)):
        return (f"{act}: not done — it needs your approval passphrase, typed at a terminal (stdin and "
                f"stdout must be a terminal) or into the review window's masked field. Nothing "
                f"else can stand in for it.")
    state = passphrase_check(None, route="cli", root=root, now=now)
    if not state.set:
        return f"{act}: not done — {state.reason}"
    if state.locked_until:
        return f"{act}: not done — {state.reason}"
    why = agent_origin(environ, lookup=lookup)
    if why:
        emit(f"note: this looks like an agent's shell ({why}) — if you are the person, type your "
             f"passphrase; an agent does not have it.")
    emit(_set_line(state.created_at))
    try:
        from .notify import announce_prompt
        announce_prompt(root or ".")
    except Exception:  # noqa: BLE001
        pass
    text = _read_secret("Approval passphrase: ", getpass_fn)
    if not text:
        return f"{act}: not done — no passphrase was typed"
    res = verify(text, route="cli", root=root, now=now)
    if res.ok:
        return None
    return f"{act}: not done — {res.reason}"


def read_new_passphrase(getpass_fn: Optional[Callable[[str], str]] = None) -> Optional[str]:
    """The new passphrase, typed twice with echo off; None when they differ or nothing was typed."""
    a = _read_secret("New approval passphrase: ", getpass_fn)
    if not a:
        return None
    b = _read_secret("Type it again: ", getpass_fn)
    return a if a == b else None


def actor() -> str:
    """`human:<os user>` — the actor a passphrase-verified CLI act records."""
    import getpass
    try:
        return f"human:{getpass.getuser()}"
    except (OSError, KeyError, ImportError):
        return "human:unknown"


# ======================================================================================= lane 0 scanner

class ScanError(MokataError):
    """The text could not be read as a command (lane 0 then fails OPEN, loudly). A HARD error at
    the scanner (D5): the hook that catches it prints the degraded line itself."""


_PY_RE = re.compile(r"^(?:python[\d.]*|py|pypy3?|pythonw)$")
_SHELL_C = frozenset({"sh", "bash", "zsh", "dash", "ksh", "fish", "su", "pwsh", "powershell", "cmd",
                      "osascript"})
#: Verbs that run their (string) arguments as a command line again.
_REPARSERS = frozenset({"script", "setsid", "nohup", "sudo", "doas", "xargs", "watch", "at", "batch",
                        "tmux", "screen", "ssh", "start", "env", "timeout", "nice", "time",
                        "stdbuf", "caffeinate", "exec", "eval", "command", "builtin", "unbuffer",
                        "expect", "runuser", "chroot", "flock", "ionice", "taskset"})
_STDIN_SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "fish", "at", "batch", "python",
                           "python3", "pwsh", "powershell", "cmd"})
_RUNNER_PREFIX = {("uv", "run"), ("pipx", "run"), ("poetry", "run"), ("pdm", "run"),
                  ("hatch", "run"), ("rye", "run"), ("pixi", "run")}
_MAX_DEPTH = 6


def _base(word: str) -> str:
    b = re.split(r"[\\/]", word)[-1].lower()
    for ext in (".exe", ".cmd", ".bat", ".com", ".ps1"):
        if b.endswith(ext):
            b = b[:-len(ext)]
    return b


_CLI_FLAGS: List[Tuple[frozenset, frozenset]] = []


def _cli_flags() -> Tuple[frozenset, frozenset]:
    """(value-taking, zero-argument) option strings of EVERY mokata parser — DERIVED from
    `cli.build_parser` (round 2, M2), so `mokata --path . approve p` cannot hide the verb behind a
    flag's value. Built once per process, and only when a `mokata` argv carries a flag. A parser that
    cannot be built leaves both sets empty: every flag is then tried both ways (`_mokata_act`)."""
    if not _CLI_FLAGS:
        val: set = set()
        zero: set = set()
        try:
            import argparse

            from .cli import build_parser
            seen: set = set()
            stack = [build_parser()]
            while stack:
                p = stack.pop()
                if id(p) in seen:
                    continue
                seen.add(id(p))
                for a in p._actions:
                    if isinstance(a, argparse._SubParsersAction):
                        stack.extend(a.choices.values())
                        continue
                    for o in a.option_strings:
                        (zero if a.nargs == 0 else val).add(o)
        except Exception:  # noqa: BLE001 — no parser: every flag is ambiguous (tried both ways)
            val, zero = set(), set()
        _CLI_FLAGS.append((frozenset(val), frozenset(zero)))
    return _CLI_FLAGS[0]


def _positional(ops: Sequence[str], ambiguous_takes_value: bool) -> List[str]:
    """The non-flag words of a `mokata` argv. A flag the parser says takes a value skips the next word;
    a flag that takes one in some parser and none in another — or one no parser knows — skips it only
    when `ambiguous_takes_value`."""
    flags = any(o.startswith("-") and o != "-" for o in ops)
    val, zero = _cli_flags() if flags else (frozenset(), frozenset())
    out: List[str] = []
    skip = False
    for o in ops:
        if skip:
            skip = False
            continue
        if o.startswith("-") and o != "-":
            if "=" in o or o == "--":
                continue
            known_val, known_zero = o in val, o in zero
            if known_val and not known_zero:
                skip = True
            elif not known_zero or known_val:            # ambiguous, or no parser knows it
                skip = ambiguous_takes_value
            continue
        out.append(o)
    return out


def _mokata_act(ops: Sequence[str]) -> Optional[str]:
    """The act a `mokata` argv (after the verb) runs, if any — read both ways when a flag is
    ambiguous, so an unknown flag can never hide the verb."""
    for amb in (True, False):
        act = _act_of(_positional(ops, amb))
        if act:
            return act
    return None


def _act_of(words: Sequence[str]) -> Optional[str]:
    if not words:
        return None
    w0 = words[0].lower()
    w1 = words[1].lower() if len(words) > 1 else ""
    if w0 == "approve":
        return "approve"
    if w0 == "gate" and w1 == "override":
        return "gate-override"
    if w0 == "progress" and w1 == "test-run":
        return "test-run"
    if w0 == "config" and w1 == "wizard":
        return "config-wizard"
    if w0 == "config" and w1 == "set" and len(words) > 2 and is_trusted_key(words[2]):
        return "config-trusted"
    return None


def _tokens(text: str) -> List[str]:
    from .selfprotect import _tokenize
    toks = _tokenize(text)
    if toks is None:
        raise ScanError("the command cannot be split into words (an unbalanced quote?)")
    return toks


def command_acts(text: str, depth: int = 0) -> List[str]:
    """The human acts `text` (one command line) would run, re-parsing the string arguments of
    re-parsers and naming inline code that touches a mint symbol. Raises ScanError when it cannot be
    read. Linear in the text."""
    if not text or depth > _MAX_DEPTH:
        return []
    from .selfprotect import _segments, _split_redirects
    acts: List[str] = _fed_bodies(text, depth)
    text = _HEREDOC_RE.sub(lambda m: m.group("head") + "\n", text)   # the body is not argv
    toks = _tokens(text)
    segs = _segments(toks)
    # a pipeline into a shell / `at` runs the previous segment's text: `echo "mokata approve p" | sh`
    piped_into: List[bool] = []
    i = 0
    for t in toks:
        if t in ("|", "|&"):
            piped_into.append(True)
        elif t in (";", "&&", "||", "&", "\n", "(", ")", ";;", "()"):
            piped_into.append(False)
    prev_strings: List[str] = []
    for n, seg in enumerate(segs):
        words = _split_redirects(seg)[1]
        acts += _segment_acts(words, depth)
        verb = _base(_first_word(words))
        if n > 0 and n - 1 < len(piped_into) and piped_into[n - 1] and verb in _STDIN_SHELLS:
            for s in prev_strings:
                acts += command_acts(s, depth + 1)
        prev_strings = [w for w in words[1:]]
        i += 1
    return acts


#: `<<TAG` / `<<-TAG` / `<<'TAG'` … body … TAG (the body ends at the first line that is the tag).
_HEREDOC_RE = re.compile(r"(?P<head><<-?[ \t]*(?P<q>['\"]?)(?P<tag>[A-Za-z_][\w.-]*)(?P=q)[^\n]*)\n"
                         r"(?P<body>.*?)(?:\n[ \t]*(?P=tag)[ \t]*(?=\n|$)|$)", re.S)
#: `<<< "text"` / `<<< 'text'` / `<<< word`.
_HERESTRING_RE = re.compile(r"<<<[ \t]*(?P<s>\"(?:[^\"\\]|\\.)*\"|'[^']*'|[^\s;|&]+)")


def _feeder(text: str, at: int) -> str:
    """The verb of the command whose redirect starts at `at` (the line's last segment before it)."""
    line = text[:at].rsplit("\n", 1)[-1]
    seg = re.split(r"\|\|?|&&|;|\(", line)[-1].split()
    k = 0
    while k < len(seg) and (re.match(r"^[A-Za-z_]\w*=", seg[k]) or seg[k] in _SHELL_KEYWORDS):
        k += 1
    return _base(seg[k]) if k < len(seg) else ""


def _fed_bodies(text: str, depth: int) -> List[str]:
    """The acts in heredoc and here-string bodies fed to a shell (`bash <<EOF … EOF`,
    `bash <<< "mokata approve p"`) or to Python (named mint symbols). Round 2, M2."""
    if "<<" not in text:
        return []
    acts: List[str] = []
    for rx, key in ((_HEREDOC_RE, "body"), (_HERESTRING_RE, "s")):
        for m in rx.finditer(text):
            body = m.group(key) or ""
            if key == "s" and body[:1] in ("'", '"'):
                body = body[1:-1]
            # the whole line feeds the body: a later `| sh` on the heredoc's line runs it too
            line_end = text.find("\n", m.start())
            line = text[text.rfind("\n", 0, m.start()) + 1:line_end if line_end >= 0 else len(text)]
            verbs = {_feeder(text, m.start())} | {_base(w) for w in re.split(r"[\s|;&()]+", line) if w}
            if verbs & _STDIN_SHELLS - {"python", "python3"} or verbs & {"sh", "bash", "zsh"}:
                acts += command_acts(body, depth + 1)
            if any(_PY_RE.match(v) for v in verbs if v) and _MINT_RE.search(body):
                acts.append("mint")
    return acts


def _first_word(words: Sequence[str]) -> str:
    for w in words:
        if "=" in w and not w.startswith("-") and re.match(r"^[A-Za-z_]\w*=", w):
            continue
        return w
    return ""


def _is_verb(word: str) -> bool:
    if word.startswith("-"):
        return False
    b = _base(word)
    return (b in ("mokata", "mokata-launch", "uvx", "uv", "pipx", "poetry", "pdm", "hatch", "rye",
                  "pixi", "npx", "bunx", "pnpx") or bool(_PY_RE.match(b)) or b in _SHELL_C
            or b in _REPARSERS)


#: Shell words that open or continue a compound command; the command after them is a command.
_SHELL_KEYWORDS = frozenset({"if", "then", "else", "elif", "do", "while", "until", "{", "}", "!",
                             "fi", "done", "esac"})


def _segment_acts(words: List[str], depth: int) -> List[str]:
    # drop leading VAR=value assignments and compound-command keywords (`if …; then mokata …; fi`,
    # `for …; do mokata …; done`, `{ mokata …; }`) — round 2, M2
    k = 0
    while k < len(words) and (re.match(r"^[A-Za-z_]\w*=", words[k]) or words[k] in _SHELL_KEYWORDS):
        k += 1
    words = words[k:]
    if not words:
        return []
    verb = _base(words[0])
    ops = words[1:]
    if verb in ("mokata", "mokata-launch"):
        act = _mokata_act(ops)
        return [act] if act else []
    if verb in ("uvx", "pipx") and ops:
        # `uvx [--from mokata] [--python 3.12] mokata <verb>` — the options may name mokata too, so
        # every early `mokata` word is tried as the program (bounded: options come first).
        for j, o in enumerate(ops[:8]):
            if _base(o) in ("mokata", "mokata-launch"):
                act = _mokata_act(ops[j + 1:])
                if act:
                    return [act]
        return []
    if ops and (verb, ops[0].lower()) in _RUNNER_PREFIX:
        # `uv run [--project . --with x …] mokata …`: the runner's own options come first, so the
        # first word that is itself a command verb starts the inner argv (bounded: options first)
        rest = ops[1:]
        for j, o in enumerate(rest[:16]):
            if not o.startswith("-") and _is_verb(o):
                return _segment_acts(rest[j:], depth + 1)
        return []
    if verb in ("npx", "bunx", "pnpx"):
        return _segment_acts(ops, depth)
    if _PY_RE.match(verb):
        acts: List[str] = []
        for j, o in enumerate(ops):
            if o == "-m" and j + 1 < len(ops):
                if ops[j + 1] in ("mokata", "mokata.cli", "mokata.__main__"):
                    act = _mokata_act(ops[j + 2:])
                    return [act] if act else []
                break
            if o == "-c" and j + 1 < len(ops):
                if _MINT_RE.search(ops[j + 1]):
                    acts.append("mint")
                break
            if o.startswith("-c") and len(o) > 2:
                if _MINT_RE.search(o[2:]):
                    acts.append("mint")
                break
        return acts
    from .bash_lane import _INLINE_FLAGS
    if verb in _INLINE_FLAGS and verb not in _SHELL_C:
        flags = _INLINE_FLAGS[verb]
        for j, o in enumerate(ops):
            if o in flags and j + 1 < len(ops) and _MINT_RE.search(ops[j + 1]):
                return ["mint"]
        return []
    if verb in _SHELL_C or verb in _REPARSERS:
        acts = []
        # every string operand may be a command line; and the operands from the first non-flag on
        # may be one argv (`sudo mokata approve p`, `ssh host mokata approve p`, `script -c "…"`)
        for o in ops:
            if " " in o or "\t" in o or ";" in o:
                acts += command_acts(o, depth + 1)
            if verb == "osascript" and _MINT_RE.search(o):
                acts.append("mint")
        # the FIRST operand that is itself a command verb starts the inner argv (one candidate, so
        # the scan stays linear: `sudo sudo … sudo` is not tried at every suffix)
        for j, o in enumerate(ops):
            if _is_verb(o) and depth < _MAX_DEPTH:
                acts += _segment_acts(ops[j:], depth + 1)
                break
        return acts
    return []


#: Host tools that type into a person's terminal or screen: their string fields are command text.
_HOST_TOOL_RE = re.compile(r"^mcp__.*__(?:run_in_terminal|open_terminal_tab|send_keys|type_text)$|"
                           r"^mcp__computer-use__.*(?:type|key|batch).*$")
#: The tools whose `command` is a shell command.
SHELL_TOOLS = ("Bash", "PowerShell", "Monitor")
#: The Claude Code matcher fragment for lane 0's tools (beside the gate-guard's existing tools).
#: Flat alternation (no groups): `harness_setup.http_gate_matcher` splits matchers on `|`.
MATCHER_FRAGMENT = ("PowerShell|Monitor|mcp__.*__run_in_terminal|mcp__.*__open_terminal_tab|"
                    "mcp__.*__send_keys|mcp__.*__type_text|mcp__computer-use__.*")
_HOST_FIELDS = ("command", "text", "input", "keys")


def _strings(value: Any, depth: int = 0) -> Iterable[str]:
    if depth > 6:
        return
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            if isinstance(v, str) and k in _HOST_FIELDS:
                yield v
            elif isinstance(v, (dict, list)):
                yield from _strings(v, depth + 1)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v, depth + 1)


def is_host_tool(tool_name: str) -> bool:
    return bool(_HOST_TOOL_RE.match(tool_name or ""))


def _secret_names() -> Tuple[str, ...]:
    """The spellings that name the passphrase file or its directory in a command: the file's name,
    and the directory's absolute path plus its `~`, `$HOME` and `${HOME}` forms."""
    try:
        p = passphrase_path()
        home = _real_home()
    except Exception:  # noqa: BLE001 — no account home: only the file's name is looked for
        return ("/" + PASSPHRASE_FILENAME,)
    d = os.path.dirname(p)
    # the file's name only as a path's last component (round 4: a commit message that mentions it
    # names no file); the directory only as a whole component (`~/.config/mokata.toml` is another)
    names = ["/" + PASSPHRASE_FILENAME, d, os.path.realpath(d)]
    from .repo_paths import name_of
    for base in {home, os.path.realpath(home)}:
        from . import fs_identity as FI
        if FI.require_inside(d, base) and not FI.same_entry(d, base):
            rel = "/" + name_of(d, base)
            names += ["~" + rel, "$HOME" + rel, "${HOME}" + rel]
    return tuple(dict.fromkeys(n for n in names if n))


#: Round 3 (D20): readers that walk a tree or pack it — aimed at the passphrase directory OR AN
#: ANCESTOR of it (`~/.config`, `~`, `/`) they reach the file without naming it.
_TREE_READERS = frozenset(("rg", "ag", "ack", "tar", "gtar", "bsdtar", "zip", "7z", "7za", "rsync",
                           "ditto", "cpio", "pax", "mv", "ln"))
_RECURSIVE_FLAG = {"grep": "rR", "egrep": "rR", "fgrep": "rR", "ggrep": "rR",
                   "cp": "rRa", "gcp": "rRa", "scp": "r", "diff": "r", "gdiff": "r"}
_GREPS = frozenset(("grep", "egrep", "fgrep", "ggrep"))
#: 0.0.30 W5 F3.1 — Windows tree copiers/packers (cmd, PowerShell): aimed at the folder or an
#: ancestor they reach the record without naming it. `copy-item` only recurses with its flag.
_WIN_TREE_READERS = frozenset("robocopy xcopy compress-archive move-item mi move".split())
_WIN_RECURSE_COPIERS = frozenset("copy-item cpi copy cp findstr".split())
_WIN_RECURSE_FLAGS = frozenset(("/s", "/e"))
#: Round 2 (M-1): a PowerShell switch is `-Recurse`, any abbreviation of it (`-r`, `-rec`), and the
#: `-Switch:$value` form; `:$false` / `:0` turns it off.
_WIN_RECURSE_LONG = "-recurse"
_WIN_EXE_SUFFIX_RE = re.compile(r"\.(?:exe|com|cmd|bat)$")
#: native cmd.exe tools whose `/x` words are switches, not paths (`xcopy src dst /c` is not a drive).
_WIN_SWITCH_HEADS = frozenset("xcopy robocopy dir copy move del erase findstr attrib tree cmd".split())
# (`/s` and `/e` stay: they are the recurse switches `_win_recurses` reads)
# Only a BARE switch is stripped: `/x:<value>` stays, because its value can be a path the
# matcher must see (findstr `/D:<dirs>` `/F:<file>` `/G:<file>`; W5 round-2 check H-1).
_WIN_SWITCH_RE = re.compile(r"(?<=\s)/(?![SsEe](?:\s|$))[A-Za-z](?=\s|$)")
#: Round 4 (D21 M4): commands that turn the names fed to them into reads — the far end of a pipe.
_CONSUMERS = frozenset(("while", "xargs", "read", "parallel", "source", ".", "sh", "bash", "zsh",
                        "dash", "ksh", "fish", "python", "python3", "perl", "ruby", "node",
                        # 0.0.30 W5 F3.1 — PowerShell: `gci -r $env:APPDATA | gc`
                        "get-content", "gc", "select-string", "sls", "foreach-object", "%"))
#: Round 2 (M-1): on Windows `cat` and `type` ARE Get-Content, and the copiers read what they are fed.
_WIN_CONSUMERS = frozenset(("cat", "type", "more", "copy", "cp", "cpi", "copy-item", "foreach",
                            "findstr", "move", "mi", "move-item"))
_SUBST_RE = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")
_FOR_RE = re.compile(r"\bfor\s+\w+\s+in\s+([^;\n]*)")
_PIPE_SPLIT_RE = re.compile(r"\|\||&&|[;&\n]")
_USER_RE = re.compile(r"\$\{(?:USER|LOGNAME)[^}]*\}|\$(?:USER|LOGNAME)\b|`\s*(?:whoami|id\s+-un)\s*`"
                      r"|\$\(\s*(?:whoami|id\s+-un)\s*\)")
_ECHO_RE = re.compile(r"\$\(\s*echo\s+([^()\s]+)\s*\)|`\s*echo\s+([^`\s]+)\s*`")
_HERE_PREFIX_RE = re.compile(r"^(?:~[+-]|\$\{?(?:OLD)?PWD\}?|\.\.?)(?=/|$)")
_RECURSIVE_LONG = ("--recursive", "--dereference-recursive", "--archive")
_FIND_RUNS = frozenset(("-exec", "-execdir", "-ok", "-okdir"))
_FD_HEADS = frozenset(("fd", "fdfind"))
_FD_RUNS = frozenset(("-x", "--exec", "-X", "--exec-batch"))
_PREFIX_WORDS = frozenset(("sudo", "command", "env", "nice", "nohup", "time", "exec", "builtin"))
_GLOB_CHARS = ("*", "?", "[")
_SEGMENT_RE = re.compile(r"\|\||&&|[;|&\n]")
_TOKEN_RE = re.compile(r"[\s;|&<>()=,]+")


def _secret_targets() -> Tuple[List[str], List[str]]:
    """(the passphrase file's absolute spellings, its directory's) — the path and its realpath."""
    p = passphrase_path()
    files = list(dict.fromkeys((p, os.path.realpath(p))))
    dirs = list(dict.fromkeys(os.path.dirname(f) for f in files))
    return files, dirs


def _normalise(text: str, home: str, config: str) -> str:
    """A command as the shell would spell its paths (round 3, D20): adjacent quoted strings joined
    (`'…/'+'mokata/…'`), quotes dropped, `$HOME` / `${HOME}` / `${XDG_CONFIG_HOME…}` / `~` / `~user`
    expanded. Paths are collapsed per token by `_path`."""
    t = re.sub(r"(['\"])\s*\+\s*(['\"])", "", text)
    t = re.sub(r"[\"']", "", t)
    if os.name != "nt":
        t = t.replace("\\", "")
    t = re.sub(r"\$\{XDG_CONFIG_HOME[^}]*\}|\$XDG_CONFIG_HOME\b", lambda _m: config, t)
    # round 4: EVERY `${HOME…}` form (`${HOME:-x}`, `${HOME%/}`) is the home folder, and the
    # account's name (`$USER`, `whoami`) is the home folder's last component
    t = re.sub(r"\$\{HOME[^}]*\}|\$HOME\b", lambda _m: home, t)
    t = _USER_RE.sub(lambda _m: os.path.basename(home.rstrip("/")), t)
    t = re.sub(r"(^|[\s=:(,;|&<>`])~[A-Za-z0-9._-]*(?=/|$|[\s;|&<>)`])",
               lambda m: m.group(1) + home, t)
    return _ECHO_RE.sub(lambda m: m.group(1) or m.group(2), t)


def _path(token: str) -> str:
    """`token` collapsed as a POSIX path (`//`, `/./`, `..`); "" when it is not an absolute path."""
    if not token.startswith("/"):
        return ""
    import posixpath
    return posixpath.normpath("/" + token.lstrip("/"))


def _parts(path: str) -> List[str]:
    return [p for p in path.split("/") if p]


def _glob_hits(token: str, target: str, *, prefix: bool) -> bool:
    """Does glob `token` match `target` (component by component)? With `prefix`, a token that matches
    the target's leading components — an ANCESTOR of it — counts too."""
    import fnmatch
    tp, gp = _parts(target), _parts(token)
    if len(gp) > len(tp) or (len(gp) < len(tp) and not prefix):
        return False
    return all(fnmatch.fnmatchcase(t, g) for t, g in zip(tp, gp))


def _tail_hits(token: str, target: str) -> bool:
    """A RELATIVE token (`.config/m*/a*`, `~+/../.config/…`, `m*/a*` after a `cd`) whose components
    match the target's last ones. Two components at least, and one with a letter that is not a
    wildcard — `*/*` names everything and so nothing in particular."""
    import posixpath
    t = _HERE_PREFIX_RE.sub("", token).lstrip("/")
    gp = [g for g in posixpath.normpath(t or ".").split("/") if g not in ("", ".", "..")]
    tp = _parts(target)
    if len(gp) < 2 or len(gp) > len(tp) or not any(re.search(r"[^*?\[\]]", g) for g in gp[:-1]):
        return False
    import fnmatch
    return all(fnmatch.fnmatchcase(t, g) for t, g in zip(tp[-len(gp):], gp))


def _names_path(token: str, target: str, *, ancestor: bool) -> bool:
    p = _path(token)
    if not p:
        return "/" in token and _tail_hits(token, target)
    if any(c in p for c in _GLOB_CHARS):
        return _glob_hits(p, target, prefix=ancestor)
    return p == target or (ancestor and (p == "/" or target.startswith(p.rstrip("/") + "/")))


def _win_head(word: str) -> str:
    """A command word as Windows runs it: no directory, no `.exe/.com/.cmd/.bat`, case folded."""
    return _WIN_EXE_SUFFIX_RE.sub("", re.split(r"[\\/]", word.lower())[-1])


def _win_recurses(word: str) -> bool:
    """Is `word` a recurse switch — cmd `/s` `/e`, PowerShell `-Recurse`, any abbreviation, and the
    `-Switch:$value` form (`:$false` / `:0` is the switch turned off)?"""
    w = word.lower()
    if w in _WIN_RECURSE_FLAGS:
        return True
    name, colon, value = w.partition(":")
    if len(name) < 2 or not name.startswith("-") or not _WIN_RECURSE_LONG.startswith(name):
        return False
    return not (colon and value in ("$false", "0"))


def _tree_reader(words: List[str], whole: str, win: bool = False) -> bool:
    k = 0
    while k < len(words) and (words[k] in _PREFIX_WORDS or re.match(r"^[A-Za-z_]\w*=", words[k])):
        k += 1
    if k >= len(words):
        return False
    head, rest = os.path.basename(words[k]), words[k + 1:]
    if win:
        head = _win_head(words[k])
    if head in _TREE_READERS:
        return True
    if win:
        if head in _WIN_TREE_READERS or (head in _WIN_RECURSE_COPIERS
                                         and any(_win_recurses(w) for w in rest)):
            return True
        if head == "for" and rest and rest[0].lower() == "/r":     # cmd `for /r <dir> %f in (…)`
            return True
    if head == "find":
        return any(w in _FIND_RUNS for w in rest) or "xargs" in whole
    if head in _FD_HEADS:                   # round 5 (D22): `fd … -x/--exec <reader>` runs it per file
        return any(w in _FD_RUNS or w.startswith(("--exec=", "--exec-batch=")) for w in rest)
    if head == "git":
        # `git -C <dir> …` runs inside the folder named; `git grep --no-index` reads any tree
        return "-C" in rest or ("grep" in rest and "--no-index" in rest)
    if head in _GREPS and any(w in ("-d", "--directories", "-drecurse") or w == "recurse"
                              for w in rest) and "recurse" in "".join(rest):
        return True
    flags = _RECURSIVE_FLAG.get(head)
    if not flags:
        return False
    return any(w in _RECURSIVE_LONG or (w.startswith("-") and not w.startswith("--")
                                         and any(c in w[1:] for c in flags)) for w in rest)


def _words(text: str) -> List[str]:
    return [w for w in _TOKEN_RE.split(text) if w]


def _names_dir(text: str, dirs: Sequence[str]) -> bool:
    """Does `text` name the passphrase's folder or an ancestor of it?"""
    return any(_names_path(w, d, ancestor=True) for w in _words(text) for d in dirs)


def _consumed(norm: str, dirs: Sequence[str], win: bool = False) -> bool:
    """Round 4 (D21 M4): a listing of the folder or an ancestor whose OUTPUT is used — `$(…)`,
    backticks, a `for … in` list, or a pipe into a command that reads the names it is fed. `ls
    ~/.config` alone prints names; `cat $(ls ~/.config)` reads what they name."""
    for m in _SUBST_RE.finditer(norm):
        if _names_dir(m.group(1) or m.group(2) or "", dirs):
            return True
    if any(_names_dir(m.group(1), dirs) for m in _FOR_RE.finditer(norm)):
        return True
    for pipeline in _PIPE_SPLIT_RE.split(norm):
        stages = pipeline.split("|")
        for here, there in zip(stages, stages[1:]):
            nxt = _words(there)
            if not nxt:
                continue
            head = _win_head(nxt[0]) if win else os.path.basename(nxt[0])
            if (head in _CONSUMERS or (win and head in _WIN_CONSUMERS)) and _names_dir(here, dirs):
                return True
    return False


def _mentions(text: str, names: Optional[Sequence[str]] = None) -> bool:
    """One of `_secret_names()` (or the `names` given) in `text` as whole path components —
    `~/.config/mokata` but not `~/.config/mokata.toml` or `~/.config/mokata-other` (round 4)."""
    return bool(_FILE_ARG_RE.search(text)) or \
        any(re.search(re.escape(n) + r"(?![\w.-])", text)
            for n in (_secret_names() if names is None else names))


#: The file's bare name as a path PIECE — after `/`, `,`, `{` or `(` (a join, a brace list, a call's
#: argument) — not as a word in prose.
_FILE_ARG_RE = re.compile(r"[,{(]\s*['\"]?" + re.escape(PASSPHRASE_FILENAME) + r"(?![\w.-])")


def names_the_secret(text: str) -> bool:
    """Does a command reach the approval passphrase file? Round 2 (D19 a) refused every command that
    NAMES it; round 3 (D20) normalises first (quotes, `$HOME`, `${XDG_CONFIG_HOME…}`, `~user`, `//`,
    `/./`, `..`, joined string literals), matches glob tokens against the real file and directory
    (`~/.config/mok*/app*`), and refuses a recursive or archive reader (`grep -r`, `find … -exec`,
    `tar`, `zip`, `cp -r`, `rsync`) aimed at the directory or an ancestor of it.

    A text match can never be complete — a path built in a variable, or reached relative to a `cd`,
    is not seen (`B-LANE0-TEXT-MATCH-LIMITS`); the passphrase's strength and scrypt's cost stand
    behind it."""
    if not text:
        return False
    if _mentions(text):
        return True
    try:
        home = _real_home()
        files, dirs = _secret_targets()
    except Exception:  # noqa: BLE001 — no account home: the name check above is all there is
        return False
    norm = _normalise(text, home, os.path.dirname(dirs[0]))
    if _scan_normalised(norm, files, dirs, None):
        return True
    return _is_windows() and windows_names_the_secret(text, **_win_account_kwargs())


def _scan_normalised(norm: str, files: Sequence[str], dirs: Sequence[str],
                     names: Optional[Sequence[str]], win: bool = False) -> bool:
    """The matcher proper, on a command already spelled as POSIX paths: a name of the record, a
    listing of its folder that is consumed, a token naming the file or the folder, a recursive or
    archive reader aimed at the folder or an ancestor of it."""
    if _mentions(norm, names) or _consumed(norm, dirs, win):
        return True
    for seg in _SEGMENT_RE.split(norm):
        words = [w for w in _TOKEN_RE.split(seg) if w]
        tree = _tree_reader(words, norm, win)
        for w in words:
            if any(_names_path(w, f, ancestor=False) for f in files):
                return True
            if any(_names_path(w, d, ancestor=tree) for d in dirs):
                return True
    return False


# ------------------------------------------------------------- Windows spellings (0.0.30 W5 F3.1)
def _is_windows() -> bool:
    return os.name == "nt"


def _win_profile() -> str:
    """The user's PROFILE folder (`C:\\Users\\x`, what `~`/`$HOME`/`%USERPROFILE%` mean) from the
    shell's known-folder API (FOLDERID_Profile), never from the environment."""
    return _win_known_folder("{5E6C858F-0E22-4760-9AFE-EA3317B67173}")


def _win_account() -> Tuple[str, str, str]:
    """(profile folder, roaming-app-data folder, the passphrase record) of THIS account."""
    return _win_profile(), _real_home(), passphrase_path()


def _win_account_kwargs() -> Dict[str, str]:
    profile, appdata, record = _win_account()
    return {"profile": profile, "appdata": appdata, "record": record}


_WIN_ENV = {"appdata": "appdata", "userprofile": "profile", "home": "profile", "homepath": "homepath",
            "homedrive": "homedrive", "xdg_config_home": "appdata", "systemdrive": "systemdrive"}


def _win_splitdrive(path: str) -> Tuple[str, str]:
    """(`C:`, the rest) for a path with a drive letter, ("", path) without — the same on every host
    (`os.path.splitdrive` drops drive forms on POSIX)."""
    m = re.match(r"^([A-Za-z]:)(.*)$", path, re.S)
    return (m.group(1), m.group(2)) if m else ("", path)


def _win_expand(text: str, profile: str, appdata: str) -> str:
    """Every home / environment spelling of the two folders, as the real path (the account's, never
    the process environment's: an agent can set both). cmd `%X%`, PowerShell `$env:X` / `${env:X}`,
    bash `$HOME` / `${HOME...}` / `~` / `~user` / `$USER`."""
    drive, tail = _win_splitdrive(profile)
    # `%SystemDrive%` is not knowable from the profile; empty leaves a drive-less rooted path, which
    # the matcher reads as any drive
    real = {"appdata": appdata, "profile": profile, "homepath": tail or profile, "homedrive": drive,
            "systemdrive": ""}

    def env(m: "re.Match[str]") -> str:
        key = _WIN_ENV.get(m.group(1).lower())
        return real[key] if key else m.group(0)
    t = re.sub(r"(['\"])\s*\+\s*(['\"])", "", text)
    t = re.sub(r"[\"']", "", t)
    t = re.sub(r"%(\w+)%", env, t)
    t = re.sub(r"\$\{env:(\w+)\}|\$env:(\w+)",
               lambda m: env(re.match(r"(.*)", m.group(1) or m.group(2))), t, flags=re.I)
    t = re.sub(r"\$\{XDG_CONFIG_HOME[^}]*\}|\$XDG_CONFIG_HOME\b", lambda _m: appdata, t)
    t = re.sub(r"\$\{HOME[^}]*\}|\$HOME\b", lambda _m: profile, t)
    t = _USER_RE.sub(lambda _m: re.split(r"[\\/]", profile.rstrip("\\/"))[-1], t)
    t = re.sub(r"(^|[\s=:(,;|&<>`])~[A-Za-z0-9._-]*(?=[\\/]|$|[\s;|&<>)`])",
               lambda m: m.group(1) + profile, t)
    return t


def _win_canon(text: str) -> str:
    r"""One spelling for a Windows path: POSIX-shaped, the drive as the first component, lower
    case. `C:\a\B`, `C:/a/b`, `/c/a/b`, `/cygdrive/c/a/b`, `/mnt/c/a/b`, the long form
    `\\?\C:\a\b` and the admin share `\\localhost\c$\a\b` all become `/c/a/b`."""
    t = re.sub(r"\\", "/", text.lower())               # case first: `\\LOCALHOST\C$`, `UNC`, `C:`
    t = re.sub(r"(?<![\w.$])//\?/unc/[^/\s]+/([a-z])\$(?=/|$)", r"/\1", t)    # `\\?\UNC\<any host>\c$`
    t = re.sub(r"(?<![\w.$])//[?.]/(?=[a-z]:)", "", t)                      # `\\?\C:`, `\\.\C:`
    t = re.sub(r"(?<![\w.$])//[^/\s]+/([a-z])\$(?=/|$)", r"/\1", t)       # `\\<any host>\c$`
    t = re.sub(r"(?<![a-z0-9_])([a-z]):(?=/|$)", r"/\1", t)
    t = re.sub(r"(?<![\w.-])/(?:cygdrive|mnt)/([a-z])(?=/|$)", r"/\1", t)
    return t


def windows_names_the_secret(text: str, *, profile: str, appdata: str, record: str) -> bool:
    """Does `text` reach the passphrase record in ANY Windows spelling? Expands the home and
    environment forms to the account's folders, folds separators, drive prefixes and case into one
    canonical path, and runs the SAME matcher the POSIX side uses (`_scan_normalised`). A pure
    function of the account's folders, so it is testable on every OS. Like its POSIX twin it is a
    text match: an 8.3 short name or a path built in a variable is not seen
    (`B-LANE0-TEXT-MATCH-LIMITS`); the passphrase's strength and scrypt's cost stand behind it."""
    if not text:
        return False
    norm = _win_canon(_win_strip_switches(_win_expand(text, profile, appdata)))
    file_c = _win_canon(record)
    # a rooted path with no drive (`\\Users\\x`) is on the profile's drive: match the record's
    # path with and without its drive component
    bare = re.sub(r"^/[a-z](?=/)", "", file_c)
    files = list(dict.fromkeys((file_c, bare)))
    dirs = list(dict.fromkeys((posixpath.dirname(file_c), posixpath.dirname(bare))))
    names = ["/" + PASSPHRASE_FILENAME.lower(), dirs[0]]
    return _scan_normalised(norm, files, dirs, names, win=True)


def _win_strip_switches(text: str) -> str:
    """Drop the `/x` single-letter switches of a native cmd.exe tool (`xcopy src dst /c`), which
    would otherwise read as the drive `/c` — an ancestor of the record. Only for those heads: for
    `rg salt /c` the word IS a drive."""
    parts = re.split(r"(\|\||&&|[;|&\n])", text)
    for i in range(0, len(parts), 2):
        m = re.match(r"\s*(\S+)", parts[i])
        if m and _win_head(m.group(1)) in _WIN_SWITCH_HEADS:
            parts[i] = _WIN_SWITCH_RE.sub("", parts[i])
    return "".join(parts)


def tool_acts(tool_name: str, tool_input: Any, command: str = "") -> List[str]:
    """The human acts a tool call would run: a shell tool's `command`, or the string fields of a
    host-terminal tool. `command` (test mode) is scanned as a Bash command. Raises ScanError."""
    acts: List[str] = []
    if command:
        acts += command_acts(command)
        if names_the_secret(command):
            acts.append("secret-read")
    if tool_name in SHELL_TOOLS and isinstance(tool_input, dict):
        c = tool_input.get("command")
        if isinstance(c, str) and c != command:
            acts += command_acts(c)
            if names_the_secret(c):
                acts.append("secret-read")
    elif is_host_tool(tool_name) and isinstance(tool_input, (dict, list)):
        for s in _strings(tool_input):
            if names_the_secret(s):
                acts.append("secret-read")
            for line in s.splitlines() or [s]:
                acts += command_acts(line)
    return acts


def refusal(acts: Sequence[str]) -> str:
    """The BLOCKED line for lane 0."""
    what = {"approve": "decide a proposal (`mokata approve`)",
            "gate-override": "override a gate", "test-run": "record a test run from the CLI",
            "config-trusted": "change a setting the gates or the test runner trust",
            "config-wizard": "run the config wizard",
            "mint": "mint a decision or a test result in code",
            "secret-read": "read your approval passphrase's record (its hash)"}.get(acts[0], acts[0])
    if acts[0] == "secret-read":
        return (f"BLOCKED [{GATE_HUMAN_ACT}] this command names your approval passphrase's record "
                f"(`{PASSPHRASE_FILENAME}` or its directory). No agent tool may read, copy, move or "
                f"change it: its hash is what an offline guess would start from.")
    return (f"BLOCKED [{GATE_HUMAN_ACT}] this would {what} — a human act. It needs the person's approval "
            f"passphrase, typed in their own terminal or in the review window, which an agent does not "
            f"have. Ask the person to run it; for a test result use the MCP tool "
            f"`baseline(tests=[\"<full id>\"])`, which runs the test and records what the runner "
            f"reports.")


__all__ = ["ACTS", "GATE_HUMAN_ACT", "GATE_TRUSTED_KEYS", "MINT_SYMBOLS", "SET_CMD", "SHELL_TOOLS",
           "MATCHER_FRAGMENT", "HumanActError", "PassphraseCheck", "ScanError", "actor",
           "agent_origin", "command_acts", "deny_rules", "is_host_tool", "is_trusted_key",
           "passphrase_check", "passphrase_path", "read_new_passphrase", "refusal",
           "require_person", "rule_problem", "set_passphrase", "tool_acts", "verify"]


_warm_known_folders()
