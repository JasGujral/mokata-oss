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
from .swallow import swallowed

import hashlib
import hmac
import json
import os
import re
import stat
import sys
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import MOKATA_DIR
from . import filemode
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
    "settings.python", "settings.small_route.test_roots",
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
        mode = None                                   # a new file: what a plain open() gives (filemode)
        if st is not None:
            if not stat.S_ISREG(st.st_mode):              # a FIFO, folder, device, socket, link
                raise ProtectedDestination(path, ProtectedDestination.NOT_A_FILE)
            _refuse_linked(path, real, st, root)          # again, at the write (TOCTOU)
            mode = stat.S_IMODE(st.st_mode)
        tmp = f".{name}.{os.getpid()}.{hashlib.sha256(os.urandom(8)).hexdigest()[:12]}.tmp"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | nofollow | getattr(os, "O_BINARY", 0)
        born = 0o600 if mode is None else mode
        fd = (os.open(tmp, flags, born, dir_fd=dir_fd) if dir_fd is not None
              else os.open(os.path.join(parent, tmp), flags, born))
        done = False
        try:
            with os.fdopen(fd, "wb") as fh:
                if mode is None:
                    filemode.set_plain(fh.fileno())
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
        swallowed()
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
        swallowed()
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
        swallowed()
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
            swallowed()
            pass
    try:
        from .notify import announce_prompt
        announce_prompt(root or ".")
    except Exception:  # noqa: BLE001 — notify raises nothing by contract; belt and braces
        swallowed()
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
        swallowed()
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
        swallowed()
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


__all__ = ["ACTS", "GATE_HUMAN_ACT", "GATE_TRUSTED_KEYS", "MINT_SYMBOLS", "SET_CMD",
           "HumanActError", "PassphraseCheck", "actor", "agent_origin", "deny_rules",
           "is_trusted_key", "passphrase_check", "passphrase_path", "read_new_passphrase",
           "require_person", "rule_problem", "set_passphrase", "verify"]


_warm_known_folders()
