"""Governed pipeline-state store.

The manifest + constitution are mokata's *config* (committed, hand-edited). Pipeline
runs also produce durable *state* — the first being the brainstorm phase's approved
approach (D6/D7). That state lives under `.mokata/state/` as plain, indented JSON so it
is reviewable and committable alongside the rest of the config (K7 spirit), and is read
back by downstream phases (e.g. the completeness gate).

`StateStore` is a tiny, dependency-free read/write surface. It does not gate writes
itself — the human gate sits upstream (an approach is only persisted *after* explicit
approval); this is the mechanism that approval drives.

Multi-session safety (MS.S1 / M-1): two Claude Code windows on one repo are two MCP
processes writing these SAME files. So every write is **atomic** (write to a temp file in
the same directory → ``flush`` + ``os.fsync`` → ``os.replace``) — a reader can never observe
a torn/half-written file, and a crash at any point leaves either the whole old state or the
whole new state, never a fragment. And each write, plus every read-modify-write via
:meth:`StateStore.update`, is serialised by an OS-level cross-process lock (``oslock``) held
across the full cycle, so two windows incrementing/merging the same key can't lose an update.
The lock is a hidden sidecar handle per key; it changes nothing about the state file's name,
location, format, or contents.
"""

from __future__ import annotations

import json
import os
import sys
import time
from typing import Any, Callable, Dict, List, Optional

from . import atomicfile
from .atomicfile import ASIDE_INFIX, atomic_write_text, lock_path_for
from .errors import StateUnreadable
from .oslock import file_lock


ABSENT, UNREADABLE, OK = "absent", "unreadable", "ok"

# ============================================================================ 0.0.30 C — ST-8
# THE STATE DOOR. Every read-modify-write of a mokata JSON state file goes through ONE door —
# `StateStore.update` for a key in a store, `rmw_json` for a file outside one — and an existing file
# the door cannot read is NEVER written over, deleted, or decided about by the mutator. What happens
# to it is decided by the KEY'S POLICY, here, in one table:
#
#   REFUSE    — the operation stops with `errors.StateUnreadable` (path, key, a fixed code, the fix);
#               the bytes are untouched, the mutator never runs, a sidecar `.<key>.json.unreadable`
#               records `{code, since}` (never exception text) until the next good update.
#   SET_ASIDE — the bytes are kept under `<name>.json.corrupt-<ms>-<pid>-<n>` (a hard link or an
#               exclusive copy — the live path NEVER stops existing), the mutator runs on `default`,
#               and the new value replaces the live file; one line says where the old bytes went.
#
# A key whose ABSENCE lets any gate allow is REFUSE — and that is DERIVED by a test
# (`test_c_writer_ledger.AbsenceFlip`), not claimed here. A key the table does not list is REFUSE
# (ruling D3): a new key can never silently lose data. Matching is the longest table entry that is
# either the whole key, or a prefix ending `__` (a scoped `name__<sid>` matches its bare `name`).
# Codes: `empty` (0 bytes / whitespace / NUL only — a crash artefact: SET_ASIDE for every class),
# `os-<Class>` (the file could not be opened — REFUSE for every class, never renamed), `parse`
# (not JSON, not UTF-8, too deep), `not-object` (JSON, but not an object or array), `schema` (a
# caller's `validate` rejected it), `in-use` (the aside could not be made: the key is refused).
REFUSE, SET_ASIDE = "refuse", "set_aside"

UNREADABLE_POLICY: Dict[str, str] = {
    # REFUSE — a gate reads it: its absence (what a corrupt file reads as) un-blocks or un-restricts.
    "run_intent__": REFUSE, "session_registry": REFUSE, "session_ancestry": REFUSE,
    "tdd_phase__": REFUSE, "test_runs__": REFUSE, "write_proposal__": REFUSE, "merge__": REFUSE,
    "model_tiers__": REFUSE, "fix_breaker__": REFUSE, "working_set__": REFUSE,
    "spec_regress__": REFUSE, "subagent__": REFUSE, "emitted_spec": REFUSE,
    "spec_amend__": REFUSE, "pipeline_run__": REFUSE,
    # REFUSE — history or a human decision: the bytes are the only record.
    "undo_log": REFUSE, "spec_corpus": REFUSE, "spec_archive__": REFUSE,
    "task_cursor__": REFUSE, "spec_quality__": REFUSE, "team_publish_marks": REFUSE,
    # SET_ASIDE — no gate reads it: a mirror or a counter the next event rebuilds.
    "bash_windows": SET_ASIDE, "bash_status_scan": SET_ASIDE, "ide_context": SET_ASIDE,
    "ide_explain_request": SET_ASIDE, "memory_stats": SET_ASIDE, "harvest__": SET_ASIDE,
    "compact_anchor__": SET_ASIDE, "stop_gate__": SET_ASIDE,
    "flush_liveness": SET_ASIDE, "session_index": SET_ASIDE, "reset_tombstone": SET_ASIDE,
}

#: The mutator's "write nothing" answer: the door returns the current value and touches no byte.
UNCHANGED = object()

SIDECAR_SUFFIX = ".unreadable"


def policy_for(key: str) -> str:
    """The unreadable-file policy of `key` — the longest matching table entry; REFUSE if none (D3)."""
    best, cls = -1, REFUSE
    for entry, value in UNREADABLE_POLICY.items():
        hit = key.startswith(entry) if entry.endswith("__") else \
            (key == entry or key.startswith(entry + "__"))
        if hit and len(entry) > best:
            best, cls = len(entry), value
    return cls


def sidecar_path(path: str) -> str:
    """`.<name>.json.unreadable` beside `path` — dot-prefixed and not `.json`, so no scan reads it."""
    parent, base = os.path.split(path)
    return os.path.join(parent, f".{base}{SIDECAR_SUFFIX}")


def _note_sidecar(path: str, code: str) -> None:
    """Record that `path` was refused — written once (its `since` is the first refusal), code only.
    Best-effort: a sidecar that cannot land never changes the refusal."""
    side = sidecar_path(path)
    try:
        fd = os.open(side, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    except OSError:
        return
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"code": code, "since": time.time()}))
    except OSError:
        pass


def _clear_sidecar(path: str) -> None:
    """One `stat` on the success path; the sidecar goes once the key is good again."""
    side = sidecar_path(path)
    if os.path.lexists(side):
        try:
            os.unlink(side)
        except OSError:
            pass


def _say(line: str) -> None:
    try:
        sys.stderr.write(line + "\n")
    except (OSError, ValueError, AttributeError):        # pragma: no cover — no stderr
        pass


def _door_read(path: str) -> "StrictRead":
    """The door's read: bytes first (so EMPTY is told apart), then UTF-8, then JSON. Total — never
    raises. `reason` carries the fixed CODE (never exception text)."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except FileNotFoundError:
        return StrictRead(ABSENT, path=path)
    except OSError as exc:
        return StrictRead(UNREADABLE, reason=f"os-{type(exc).__name__}", path=path)
    if not data.strip(b" \t\r\n\x00"):
        return StrictRead(UNREADABLE, reason="empty", path=path)
    try:
        value = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return StrictRead(UNREADABLE, reason="parse", path=path)
    if not isinstance(value, (dict, list)):
        return StrictRead(UNREADABLE, reason="not-object", path=path)
    return StrictRead(OK, value, path=path)


def _render_default(value: Any) -> str:
    return json.dumps(value, indent=2, sort_keys=False) + "\n"


def _door(path: str, key: str, mutator: Callable[[Any], Any], default: Any, *,
          render: Callable[[Any], str], write: Callable[[str, str], None],
          validate: Optional[Callable[[Any], bool]] = None) -> Any:
    """The read-modify-write ONE door runs, under a lock the caller holds. See the table above."""
    got = _door_read(path)
    code = got.reason
    if got.state == OK and validate is not None and not validate(got.value):
        got, code = StrictRead(UNREADABLE, reason="schema", path=path), "schema"
    if got.state != UNREADABLE:
        new = mutator(got.value if got.state == OK else default)
        if new is UNCHANGED:
            return got.value if got.state == OK else default
        write(path, render(new))
        _clear_sidecar(path)
        return new
    if code == "empty":
        cls = SET_ASIDE                       # a crash artefact: nothing to lose, every class
    elif code.startswith("os-"):
        cls = REFUSE                          # could not even open it: never renamed
    else:
        cls = policy_for(key)
    if cls == REFUSE:
        _note_sidecar(path, code)
        raise StateUnreadable(path, key, code)
    # SET_ASIDE — temp first (the mutator's text), then the aside (the live file stays), then the
    # replace. The bytes are always at the live path or at the aside, never nowhere.
    new = mutator(default)
    if new is UNCHANGED:
        new = default
    text = render(new)
    parent = os.path.dirname(path) or "."
    fd, tmp = atomicfile._exclusive_temp(parent, ".tmp-", ".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
    except BaseException:
        # D5 type-(iv) LEGITIMATE-SUPPRESS — temp cleanup, re-raised unchanged.
        _unlink_quiet(tmp)
        raise
    try:
        aside = atomicfile.copy_aside(path)
    except OSError as exc:
        _unlink_quiet(tmp)
        why = "in-use" if isinstance(exc, PermissionError) else f"os-{type(exc).__name__}"
        _note_sidecar(path, why)
        raise StateUnreadable(path, key, why) from None
    try:
        atomicfile._replace(tmp, path)
    except OSError as exc:
        _unlink_quiet(tmp)
        _unlink_quiet(aside)                  # the bytes are still at the live path
        why = f"os-{type(exc).__name__}"
        _note_sidecar(path, why)
        raise StateUnreadable(path, key, why) from None
    _clear_sidecar(path)
    _say(f"mokata: {path} could not be read ({code}); its bytes were kept at {aside} and it was "
         f"started fresh (nothing deleted; `mokata doctor` lists it).")
    return new


def _unlink_quiet(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def rmw_json(path: str, mutator: Callable[[Any], Any], *, key: str, default: Any = None,
             render: Optional[Callable[[Any], str]] = None,
             validate: Optional[Callable[[Any], bool]] = None,
             lock_path: Optional[str] = None,
             write: Optional[Callable[[str, str], None]] = None) -> Any:
    """THE door for a JSON state file outside a `StateStore` (the reset tombstone, the publish marks,
    the flush liveness, the session index): the same read → policy → mutate → atomic replace, under
    `lock_path` (default: the shared sidecar convention). `key` names the file's policy row."""
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with file_lock(lock_path or lock_path_for(path)):
        return _door(path, key, mutator, default, render=render or _render_default,
                     write=write or (lambda p, text: atomic_write_text(p, text, tmp_suffix=".json")),
                     validate=validate)


def set_aside(path: str, *, lock_path: Optional[str] = None) -> str:
    """The human remedy (`mokata doctor --fix`, the IDE workspace): keep `path`'s bytes at an aside
    and REMOVE the live file, so the next update starts from the key's default. Under the file's
    lock; the sidecar goes with it. Returns the aside path. Raises `OSError` if no aside could be
    made — the live file is then left exactly as it was."""
    with file_lock(lock_path or lock_path_for(path)):
        aside = atomicfile.copy_aside(path)
        os.unlink(path)
        _clear_sidecar(path)
    return aside


def store_lock_path(path: str) -> str:
    """The lock `StateStore` holds for the key at `path` (`.<name>.json.lock`) — the same handle as
    `lock_path_for`, named here so the remedy and the store can never take two different locks."""
    return lock_path_for(path)


def unreadable_listing(directory: str) -> List[Dict[str, Any]]:
    """Every refused key (sidecar) and every moved-aside file in `directory`, from ONE `listdir`.
    Each row: `{"kind": "refused"|"aside", "path": <the state file or the aside>, "code": ...,
    "since": ...}`. A refused row is RE-CHECKED with the door's read before it is reported (the
    attack's M10): a file restored by hand since is no longer refused, and its sidecar goes."""
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    out: List[Dict[str, Any]] = []
    for name in names:
        if name.startswith(".") and name.endswith(".json" + SIDECAR_SUFFIX):
            live = os.path.join(directory, name[1:-len(SIDECAR_SUFFIX)])
            got = _door_read(live)
            if got.state != UNREADABLE:
                _clear_sidecar(live)
                continue
            info: Dict[str, Any] = {}
            try:
                with open(os.path.join(directory, name), encoding="utf-8") as fh:
                    loaded = json.load(fh)
                info = loaded if isinstance(loaded, dict) else {}
            except (OSError, ValueError):
                info = {}
            out.append({"kind": "refused", "path": live, "key": name[1:-len(".json" + SIDECAR_SUFFIX)],
                        "code": str(info.get("code") or got.reason), "since": info.get("since")})
        elif ".json" + ASIDE_INFIX in name:
            out.append({"kind": "aside", "path": os.path.join(directory, name),
                        "key": name.split(".json" + ASIDE_INFIX, 1)[0], "code": "", "since": None})
    out.sort(key=lambda r: (r["kind"], r["path"]))
    return out


class StrictRead:
    """One read's honest answer: `state` in (ABSENT, UNREADABLE, OK), the `value` when OK, the
    `reason` when UNREADABLE, and the `path` it was asked of."""

    __slots__ = ("state", "value", "reason", "path")

    def __init__(self, state: str, value: Any = None, reason: str = "", path: str = "") -> None:
        self.state, self.value, self.reason, self.path = state, value, reason, path

    @property
    def ok(self) -> bool:
        return self.state == OK

    def __repr__(self) -> str:  # pragma: no cover — debugging aid
        return f"StrictRead({self.state!r}, reason={self.reason!r}, path={self.path!r})"


def read_json_strict(path: str) -> StrictRead:
    """`path` as JSON, told three ways (ABSENT / UNREADABLE / OK). Never raises, never writes."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except FileNotFoundError:
        return StrictRead(ABSENT, path=path)
    except OSError as exc:
        return StrictRead(UNREADABLE, reason=f"could not be read ({type(exc).__name__})",
                          path=path)
    try:
        return StrictRead(OK, json.loads(data.decode("utf-8")), path=path)
    except (ValueError, RecursionError):      # UnicodeDecodeError is a ValueError (0.0.30 C M3)
        return StrictRead(UNREADABLE, reason="is not valid JSON (torn or damaged)", path=path)


def check_key(name: Any) -> str:
    """0.0.30 C (D22) — a state KEY names a file inside the store, never a path. Refused
    (`StateKeyRefused`, a fixed code) when it is empty, absolute or drive-qualified (`C:x` would
    drop the store root on Windows), holds a path separator (either slash), or holds `..`. Every
    key reaches the disk through `StateStore.path` / `_lock_path`, which call this first; the
    SET_ASIDE copy is built from `path`, so it can never land outside either."""
    import ntpath
    from .errors import StateKeyRefused
    key = name if isinstance(name, str) else ""
    if not key:
        raise StateKeyRefused(str(name or ""), "empty")
    if key.startswith(("/", "\\")) or ntpath.splitdrive(key)[0]:
        raise StateKeyRefused(key, "absolute")
    if ".." in key:
        raise StateKeyRefused(key, "dotdot")
    if "/" in key or "\\" in key:
        raise StateKeyRefused(key, "separator")
    return key


class StateStore:
    def __init__(self, root: str) -> None:
        # root is the directory state files live in (e.g. <repo>/.mokata/state).
        self.root = root

    def path(self, name: str) -> str:
        return os.path.join(self.root, f"{check_key(name)}.json")

    def _lock_path(self, name: str) -> str:
        # A hidden per-key sidecar handle (never the state file itself: os.replace swaps the
        # inode out from under a lock held on the target, defeating mutual exclusion). Dot-prefixed
        # + a non-".json" suffix so state-dir scans (e.g. progress.list_runs) never pick it up.
        return os.path.join(self.root, f".{check_key(name)}.json.lock")

    def exists(self, name: str) -> bool:
        return os.path.exists(self.path(name))

    def _atomic_write(self, path: str, data: Dict[str, Any]) -> None:
        """Serialise `data` and replace `path` atomically: a temp file in the SAME directory is
        written, flushed, and ``os.fsync``'d, then ``os.replace``'d over the target. Serialisation
        happens before the temp file is created, so a serialisation error touches nothing on disk;
        any failure after that unlinks the temp file, leaving the previous state intact.

        MS.S6 extracted the replace half to :func:`atomicfile.atomic_write_text` so the vault index,
        session bundles, and the liveness state reuse THIS mechanism instead of growing another one.
        The temp-file naming is passed through unchanged (``.tmp-*.json`` in ``self.root``), so this
        store's on-disk behaviour is byte-for-byte what MS.S1 shipped."""
        text = json.dumps(data, indent=2, sort_keys=False) + "\n"
        atomic_write_text(path, text, tmp_suffix=".json")

    def write(self, name: str, data: Dict[str, Any]) -> str:
        """Write `data` as indented JSON (create the dir if needed), atomically and under the
        cross-process lock. Returns the path. Byte-identical output to the plain write it replaces."""
        os.makedirs(self.root, exist_ok=True)
        path = self.path(name)
        with file_lock(self._lock_path(name)):
            self._atomic_write(path, data)
            _clear_sidecar(path)          # 0.0.30 C — a good write ends a refusal (one stat)
        return path

    def update(self, name: str, mutator: Callable[[Any], Dict[str, Any]],
               *, default: Any = None) -> Dict[str, Any]:
        """Locked read-modify-write: hold the cross-process lock across read→``mutator``→atomic
        replace, so two processes updating the same key interleave without losing an update. The
        current value (``default`` when the key is ABSENT) is passed to `mutator`, whose return value
        is persisted and returned (`UNCHANGED` writes nothing). No lost update, no torn read.

        0.0.30 C (ST-8) — THE STATE DOOR: a file that exists but cannot be read is decided by the
        key's policy (`policy_for`), never by the mutator — refused with `StateUnreadable`, or moved
        aside and started fresh. It is never written over and never deleted."""
        os.makedirs(self.root, exist_ok=True)
        path = self.path(name)
        with file_lock(self._lock_path(name)):
            return _door(path, name, mutator, default, render=_render_default,
                         write=lambda p, text: atomic_write_text(p, text, tmp_suffix=".json"))

    def read(self, name: str) -> Optional[Dict[str, Any]]:
        """Return the parsed JSON, or None if the artifact does not exist.

        A corrupt / truncated / unreadable state file (e.g. an interrupted write, a
        half-synced bundle) degrades to None — "absent" — rather than raising into a
        read-only view (the progress/badge/lanes/resume hot paths). State lives in
        gitignored temp_local/; a malformed file must never traceback into a session
        (degrade-clean, P11). Only file-content/IO problems are swallowed; the gate
        layers above re-create state from a clean point."""
        return self._read_path(self.path(name))

    def read_strict(self, name: str) -> "StrictRead":
        """0.0.27 P14 — the THREE-state read `read` collapses (doc 85 §7g): `ABSENT` (no file),
        `UNREADABLE` (a file is there and could not be opened or parsed — its reason kept), or `OK`
        with the parsed value. Read-only: no lock, no write, no temp file. `read` is unchanged; this
        is for a caller that must never answer "nothing here" for "could not look"."""
        return read_json_strict(self.path(name))

    @staticmethod
    def _read_path(path: str) -> Optional[Dict[str, Any]]:
        """Parse the JSON at `path`, or None if absent / corrupt / unreadable (degrade-clean). Shared
        by :meth:`read` and the locked :meth:`update` RMW so both degrade identically."""
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (ValueError, OSError):
            return None

    def delete(self, name: str) -> bool:
        """Remove the artifact. Returns True if it existed, False otherwise."""
        path = self.path(name)
        if os.path.exists(path):
            os.remove(path)
            return True
        return False
