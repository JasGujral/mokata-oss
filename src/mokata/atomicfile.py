"""MS.S6 — the shared atomic-file-write primitive (M-6).

MS.S1 made the STATE STORE crash- and race-safe: every write lands via a temp file in the same
directory → ``flush`` + ``os.fsync`` → ``os.replace``, under an ``oslock`` cross-process lock held
across the whole read-modify-write. But the state store is not mokata's only shared file. The undo
log, the vault index + its artifacts, session bundles, and the flush-liveness state are all written
by BOTH Claude Code windows on one repo, and each kept a plain ``open(path, "w")`` — a torn read for
anyone reading mid-write, and a lost update for anyone writing from a stale copy.

This module is MS.S1's write half, extracted verbatim so the non-``StateStore`` callers reuse it
rather than growing a third mechanism (``StateStore._atomic_write`` now delegates here; its temp-file
naming is preserved by passing ``tmp_suffix=".json"``, so its on-disk behaviour is unchanged). The
LOCK half stays :mod:`mokata.oslock` — the one lock the whole codebase shares. Together they are the
only two primitives a shared-file writer needs:

    with file_lock(lock_path_for(path)):        # oslock (MS.S1/MS.S3) — serialise the whole RMW
        data = read(path)                       # ... read
        atomic_write_text(path, render(mutate(data)))   # ... modify → replace, indivisibly

Callers render their own text (this module has no opinion on JSON formatting), so every fixed path
keeps its exact byte-for-byte output.

Stdlib-only; imports nothing from mokata (like ``oslock``, so it can be imported from anywhere
without a cycle). Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import os
import time
from typing import Optional


def lock_path_for(path: str) -> str:
    """The sidecar lock handle guarding `path` — MS.S1's convention, one place.

    The lock is NEVER taken on the target file itself: ``os.replace`` swaps the inode out from
    under a lock held on it, which silently defeats the mutual exclusion. So it is a hidden sibling:
    dot-prefixed (never picked up by a directory listing of real artifacts) and suffixed ``.lock``
    (never ``.json``/``.md``, so index/bundle/state scans skip it). Its CONTENTS are never read or
    written — it is a rendezvous handle only, released by the OS on close AND on process death."""
    directory, base = os.path.split(path)
    return os.path.join(directory, f".{base}.lock")


#: Windows only: how many times, and how long apart, `os.replace` is retried when the target is
#: momentarily held open by another process (a concurrent reader). ~1 s in total.
REPLACE_RETRIES = 20
REPLACE_RETRY_SECS = 0.05


def _replace(tmp: str, path: str, *, retries: Optional[int] = None,
             delay: float = REPLACE_RETRY_SECS, is_windows: Optional[bool] = None) -> None:
    """`os.replace`, made robust on Windows. There, replacing a file that another process has open
    fails with `PermissionError` (WinError 5 / 32) — POSIX has no such window. Found at the 0.0.23
    cut: two processes bumping memory stats lost a write on the Windows CI legs. The rename is
    retried briefly; anything still failing after the budget is raised unchanged, and POSIX never
    retries (a PermissionError there is real)."""
    win = os.name == "nt" if is_windows is None else is_windows
    attempts = (REPLACE_RETRIES if retries is None else retries) if win else 0
    for n in range(attempts + 1):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if n >= attempts:
                raise
            time.sleep(delay)


_TEMP_SEQ = [0]
_ASIDE_SEQ = [0]

#: The infix every moved-aside state file carries: `<name>.json.corrupt-<epoch_ms>-<pid>-<n>`. No
#: `.json` suffix, so no state-dir scan (`*.json`) ever reads an aside as live state.
ASIDE_INFIX = ".corrupt-"


def copy_aside(path: str, *, now_ms: Optional[int] = None) -> str:
    """0.0.30 C (ST-8) — keep the bytes at `path` under a NEW name beside it and return that name,
    WITHOUT the live path ever ceasing to exist (the pre-code attack's H1: a rename-then-replace
    leaves a window where the key reads as absent — a crash there, or an unlocked reader, sees
    "nothing").

    The aside is an exclusive-create (`O_EXCL`) byte COPY, `fsync`ed — a primitive that can never
    overwrite an existing file, works on every filesystem (no hard-link support needed) and, unlike a
    hard link, shares no inode with the live file, so a later in-place write of the live path (a hand
    edit, a non-door writer) can never change the bytes that were kept. A symlinked state file is
    kept AS A LINK (its target is never followed or copied). A name taken by an earlier aside (same
    millisecond, same pid) moves on to the next counter. Raises `OSError` (the caller refuses the
    key) when no aside could be made; a partial copy is removed first."""
    parent, base = os.path.split(path)
    ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    for _ in range(10000):
        _ASIDE_SEQ[0] += 1
        aside = os.path.join(parent, f"{base}{ASIDE_INFIX}{ms}-{os.getpid()}-{_ASIDE_SEQ[0]}")
        try:
            if os.path.islink(path):
                os.symlink(os.readlink(path), aside)
            else:
                _exclusive_copy(path, aside)
            return aside
        except FileExistsError:
            continue
    raise FileExistsError(f"no free aside name beside {path}")


def _exclusive_copy(src: str, dst: str) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) \
        | getattr(os, "O_NOINHERIT", 0)
    with open(src, "rb") as fh:
        data = fh.read()
    fd = os.open(dst, flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
    except BaseException:
        # D5 type-(iv) LEGITIMATE-SUPPRESS — cleanup on the way out, re-raised unchanged: a partial
        # aside must never be read later as "the bytes mokata kept".
        try:
            os.unlink(dst)
        except OSError:
            pass
        raise


def _exclusive_temp(parent: str, prefix: str, suffix: str, private: bool = False) -> "tuple":
    """`tempfile.mkstemp`'s contract — a NEW file, created exclusively (O_EXCL), 0600 on POSIX,
    binary, not inherited by children — without importing `tempfile` (which drags in `random`,
    `shutil`, `hashlib`…: ~8 ms of the synchronous `run-bind` hook's 50, 0.0.26 O3). The name is
    pid + clock + a per-process counter; a collision just tries the next one.

    `private=True` (0.0.28 C1) creates it through `winacl.create_private_file` instead: readable by
    this user ONLY from its first instant on every OS (a Windows file otherwise inherits its folder's
    ACL; a macOS one an inheritable allow entry), verified on the handle. `winacl` is imported only
    then, so an ordinary write (every hook) pays nothing for it."""
    if private:
        from . import winacl
        create = winacl.create_private_file
    else:
        flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) \
            | getattr(os, "O_NOINHERIT", 0)

        def create(name):
            return os.open(name, flags, 0o600)
    for _ in range(10000):
        _TEMP_SEQ[0] += 1
        tmp = os.path.join(parent, f"{prefix}{os.getpid()}-{time.time_ns()}-{_TEMP_SEQ[0]}{suffix}")
        try:
            return create(tmp), tmp
        except FileExistsError:
            continue
    raise FileExistsError(f"no free temporary name in {parent}")


_UMASK: list = []


def _umask() -> int:
    """The process umask, read once (Python has no getter: set and restore, at first use)."""
    if not _UMASK:
        old = os.umask(0o022)
        os.umask(old)
        _UMASK.append(old)
    return _UMASK[0]


def _keep_mode(fd: int, path: str, shared: bool) -> None:
    """0.0.32 H7b (ST-13) — the temp file takes the mode the target HAS, so a rewrite keeps its
    permissions (`os.replace` carries the temp's mode onto `path`: a committed spec a teammate or CI
    account could read must stay readable). A NEW file stays 0600 unless the caller says it is
    `shared` (committed, meant to be read by others): then it gets what an ordinary `open` gives
    (0666 less the umask). POSIX only. The private door never comes here."""
    if os.name == "nt":
        return
    try:
        mode = os.stat(path).st_mode & 0o7777
    except FileNotFoundError:
        if not shared:
            return
        mode = 0o666 & ~_umask()
    os.fchmod(fd, mode)


def _sync_dir(parent: str) -> None:
    """0.0.32 H7b (ST-13) — fsync the directory after the replace, so the rename itself survives a
    crash (POSIX). A filesystem that cannot fsync a directory (EINVAL on some mounts) is not a
    failed write: the data is already synced and the replace is done."""
    if os.name == "nt":
        return
    try:
        dfd = os.open(parent, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(dfd)
    except OSError:
        pass
    finally:
        os.close(dfd)


def atomic_write_text(path: str, text: str, *, tmp_prefix: str = ".tmp-",
                      tmp_suffix: str = ".tmp", newline: Optional[str] = None,
                      private: bool = False, shared: bool = False) -> None:
    """Replace `path` with `text` atomically — a reader sees the whole old file or the whole new
    one, never a fragment, and a crash at any point leaves the previous content intact.

    The temp file is created in the SAME directory as the target (so ``os.replace`` is a true
    same-filesystem rename, never a copy), written, flushed, and ``os.fsync``'d before the replace.
    Any failure after the temp file exists unlinks it, so a failed write leaves no stray behind.
    The parent directory is created if needed. Callers pass already-rendered text, so the bytes on
    disk are exactly what the caller decided.

    `newline` is passed to the text layer: `None` (the default) is the platform's translation, and
    `"\n"` writes LF on every OS — for a file that is COMMITTED, where a CRLF on Windows would churn
    every diff (L7b's `.mokata/specs/`).

    `private=True` is THE atomic door of the private set (0.0.28 C1, `winacl`): the temp file is BORN
    readable by this user only and `os.replace` carries that descriptor onto `path`. Only a file whose
    bytes are a token or the user's trust decision passes it."""
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    fd, tmp = _exclusive_temp(parent or ".", tmp_prefix, tmp_suffix, private=private)
    try:
        if not private:
            _keep_mode(fd, path, shared)
        with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        _replace(tmp, path)
        _sync_dir(parent or ".")
    except BaseException:
        # D5 type-(iv) LEGITIMATE-SUPPRESS — and the one place `BaseException` is the RIGHT width:
        # a KeyboardInterrupt/SystemExit mid-write must still remove the temp file, or a Ctrl-C
        # litters `.mokata/` with `.tmpXXXX` droppings. Nothing is swallowed — the `raise` below
        # re-raises every exception unchanged; this handler only does cleanup on the way out. The
        # inner `except OSError: pass` is the honest floor too: if the temp file is already gone
        # (or the dir is read-only), there is nothing left to clean and nothing to report.
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
