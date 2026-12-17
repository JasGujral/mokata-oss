"""The ONE quiet door every swallowed error goes through (0.0.31 X2a, J16, D33).

A broad `except` that does not re-raise calls `swallowed()` as its first statement. The door counts
the error by its TYPE and its CODE LOCATION (the module's dotted name, line, function) — never the
message, the arguments, the traceback, a local or a file path: a message can carry a scanned secret, a
prompt or a home path, and a module name is a location with no path in it. Nothing is printed, ever; there is no debug switch.

Cost: a frame read and a dict update. The only I/O is lazy and best effort: the first record
registers an `atexit` flush; a record that finds the table full, or 60 s after the last flush (a
long-lived process: the IDE, the MCP server), flushes on the spot. A flush writes ONE new file
`<user cache>/mokata/swallowed/<time>-<pid>-<seq>.log` (exclusive create, 0600, one write of at most
64 KiB) and prunes the directory to the newest 64. Concurrent processes never share a file. With no
user cache directory (`pycache.user_cache_base()` is None) nothing is written.

A process that is killed (SIGKILL, a hook timeout, a fatal signal) loses its records: `atexit` does
not run. A record is a diagnostic, never a decision.

This module imports `sys` only (a test pins it): it sits in every module that swallows, hooks
included. `mokata_emit` cannot import `mokata` on its hot path, so it carries a literal copy of the
code below under `_swallow`-prefixed names; a test grades the copy AST-equal to this one.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import sys

_CAP = 256
_KEEP = 64
_PERIOD_S = 60.0
_MAX_BYTES = 65536
_OVERFLOW = ("(overflow)", 0, "(overflow)", "(overflow)")
_TABLE = [{}]
_STATE = [False, 0.0, 0]


def swallowed():
    """Count the exception being handled by its type and the caller's location. Returns None."""
    kind = sys.exc_info()[0]
    frame = sys._getframe(1)
    code = frame.f_code
    key = (frame.f_globals.get("__name__", "?"), frame.f_lineno, code.co_name,
           getattr(kind, "__name__", "NoneType"))
    table = _TABLE[0]
    if key not in table and len(table) >= _CAP:
        key = _OVERFLOW
    table[key] = table.get(key, 0) + 1
    if sys.is_finalizing():  # an import at shutdown raises (sys.meta_path is None); atexit has run
        return
    import time
    now = time.monotonic()
    state = _STATE
    if not state[0]:
        state[0] = True
        state[1] = now
        if not sys.is_finalizing():
            import atexit
            atexit.register(_flush)
    elif key is _OVERFLOW or now - state[1] >= _PERIOD_S:
        _flush()


def _flush():
    """Write the table to one new file and empty it. Best effort: an OSError drops the batch."""
    import os
    import time
    _STATE[1] = time.monotonic()
    table = _TABLE[0]
    if not table:
        return
    _TABLE[0] = {}
    base = _base(os)
    if base is None:
        return
    body = []
    size = 0
    try:
        for (module, line, func, kind), count in list(table.items())[:_CAP + 1]:
            row = "%s\t%s\t%s\t%s\t%s\n" % (_clean(module, 120), _clean(line, 12), _clean(func, 60),
                                             _clean(kind, 60), _clean(count, 12))
            data = row.encode("utf-8", "backslashreplace")
            if size + len(data) > _MAX_BYTES:
                break
            body.append(data)
            size += len(data)
        folder = os.path.join(base, "mokata", "swallowed")
        os.makedirs(folder, mode=0o700, exist_ok=True)
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = None
        for _attempt in range(16):
            # a coarse clock (Windows) and a second copy of the door in this process (`mokata_emit`)
            # can both name a file this process already wrote: take the next sequence number
            _STATE[2] += 1
            name = "%020d-%d-%d.log" % (time.time_ns(), os.getpid(), _STATE[2])
            try:
                fd = os.open(os.path.join(folder, name), flags, 0o600)
                break
            except FileExistsError:
                continue
        if fd is None:
            return
        try:
            os.write(fd, b"".join(body))
        finally:
            os.close(fd)
        logs = sorted(n for n in os.listdir(folder) if n.endswith(".log"))
    except OSError:
        return
    for old in logs[:-_KEEP]:
        try:
            os.unlink(os.path.join(folder, old))
        except OSError:
            pass


def _clean(text, cap):
    """One tab-free, line-free field of at most `cap` characters."""
    return str(text)[:cap].replace("\t", " ").replace("\n", " ").replace("\r", " ")


def _base(os):
    """`pycache.user_cache_base()`, restated stdlib-only (a test grades the two equal):
    `$XDG_CACHE_HOME` if absolute, else `<home>/.cache` if the home is absolute, else None."""
    nt = os.name == "nt"
    xdg = os.environ.get("XDG_CACHE_HOME") or ""
    if _absolute(xdg, nt):
        return xdg
    home = os.environ.get("USERPROFILE" if nt else "HOME") or ""
    if _absolute(home, nt):
        return os.path.join(home, ".cache")
    return None


def _absolute(path, nt):
    """`pycache.is_absolute` for this OS: a drive plus a root, or a UNC head, on Windows."""
    if not path:
        return False
    if nt:
        import ntpath
        drive, rest = ntpath.splitdrive(path)
        if drive[:2] in ("\\\\", "//"):
            return len(drive) > 2
        return bool(drive) and rest[:1] in ("\\", "/")
    return path.startswith("/")
