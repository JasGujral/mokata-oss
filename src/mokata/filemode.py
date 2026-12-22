"""The one door for the mode of a file written FOR THE USER (0.0.32 CQL).

A file mokata keeps for itself (a lock, a run record, a secret) is born `0o600` and stays so. A file written for the
user — an approved write of their source file, a page committed into their repo — must get what a plain `open()`
would give it: `0o666` minus the process umask. `os.open` (which those writers need for `O_EXCL|O_NOFOLLOW` and
`dir_fd`) applies the umask itself, but a literal `0o666` handed to it reads, to a static analysis that cannot see the
umask, as "world writable" (CodeQL `py/overly-permissive-file`).

So such a writer creates its file `0o600` — never more open than the owner, not even for an instant — and then sets
it with `set_plain(fd)` to exactly the mode the umask allows. The umask is applied here, in code, where it can be
read and tested.

The umask is read ONCE, when this module is imported. There is no call to read it without setting it, and setting
it at a write would change the umask of every other thread for that instant (their files, and any child spawned in
the window, would be born with the wrong mode). mokata never changes its own umask after start, so the value read
at import is the process's. On Linux it is read from `/proc/self/status` (no mutation at all).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import os
from typing import Optional

#: What a plain `open()` asks for before the umask; the umask decides the rest.
_OPEN_DEFAULT = 0o666


def _proc_umask() -> Optional[int]:
    try:
        with open("/proc/self/status", encoding="ascii", errors="replace") as fh:
            for line in fh:
                if line.startswith("Umask:"):
                    return int(line.split()[1], 8)
    except (OSError, ValueError, IndexError):
        pass
    return None


def _read_umask() -> int:
    got = _proc_umask()
    if got is not None:
        return got
    current = os.umask(0o077)       # the only way to read it here; stricter for the instant, then restored
    os.umask(current)
    return current


#: The process umask, read at import.
UMASK = _read_umask()


def plain_mode() -> int:
    """The mode a plain `open()` gives a new file in this process: `0o666` minus the umask."""
    return _OPEN_DEFAULT & ~UMASK & 0o777


def set_plain(fd: int) -> None:
    """Set a file this process just created at `0o600` to `plain_mode()`. POSIX only: Windows has no
    group/world bits to set (access comes from the folder's inherited ACL), and no `os.fchmod` before 3.13."""
    if os.name != "nt" and hasattr(os, "fchmod"):
        os.fchmod(fd, plain_mode())


__all__ = ["UMASK", "plain_mode", "set_plain"]
