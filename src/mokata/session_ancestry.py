"""SESSION-BIND-BY-ANCESTOR (0.0.23 F1) — the MCP server learns WHICH Claude Code session it serves.

THE GAP
-------
Every hook receives Claude Code's `session_id` on stdin. The MCP server never does (harness gap
#25642). So every MCP-side resolution — the run an approval is keyed to, the store `spec_amend`
reads its spec from — has always called `run_resolver.resolve_run` WITHOUT a session id, which
skips the BOUND rung outright. With two live pipelines in one repo (two windows, or several
sessions brought back with `/resume`) the ladder is honestly AMBIGUOUS, and the MCP fell back to its
own process id: `spec_amend` then blocked at `spec-persisted` ("no spec is emitted for this run"),
or keyed the amendment to a run that was not the one being amended. Live report, 2026-10-15.

THE BRIDGE
----------
The hooks and the MCP server are both DESCENDANTS of the same Claude Code process. So:

  * WRITE (SessionStart + UserPromptSubmit only — never PreToolUse): the hook walks its own parent
    chain and records, per ancestor pid, `{session_id, ts, token, below}` in ONE small map under
    `.mokata/temp_local/state/session_ancestry.json`. The newest write per pid wins, so a `/resume`
    that switches session INSIDE one Claude process re-points that process's entry on its
    SessionStart(resume) and again on the next prompt.
  * READ (MCP side): the server walks ITS parent chain, nearest first. The first ancestor present in
    the map (with a matching start token) is the Claude process it shares with the hooks; that
    entry's `session_id` is the session this MCP is serving right now.

WHY IT CANNOT NAME A FOREIGN SESSION (the three guards — any failure answers None, never a guess)
-------------------------------------------------------------------------------------------------
  1. RECYCLED PID — every entry carries the process START TOKEN (Linux `/proc/<pid>/stat` field 22,
     macOS/BSD `ps lstart`, Windows creation FILETIME). A pid reused by a new process has a new
     token and never matches. A parent whose start is LATER than its child's is a recycled parent
     pid, and the walk stops there.
  2. SHARED ANCESTOR — two Claude processes under one tmux server / one IDE host share ancestors
     ABOVE themselves. The map records, for each ancestor, the hook-side branch `below` it. If any
     process on that branch is still ALIVE and is not on the reader's own chain, the matched pid is
     an ancestor of SOMEONE ELSE's Claude too — the answer is None. (The legitimate branch below
     the Claude process is the hook's own short-lived shell, long gone by the time a tool runs.)
  3. STALE WRITER — an entry written BEFORE the reader's own branch below the match was started
     (e.g. a previous Claude in the same terminal pane, now dead) is not about the reader's Claude.

FAIL-CLOSED, unchanged: no map, no matching ancestor, any guard tripping, any error -> None, and the
caller resolves exactly as it did before this module existed.

DEEP LAUNCH CHAINS (0.0.27 R8, MCP-RESTART-DEEP-CHAIN)
-----------------------------------------------------
Windows puts more launchers between Claude and its hooks / MCP server than POSIX does: Git Bash's
`bin\bash.exe` stub re-spawns `usr\bin\bash.exe`, an MSYS `exec` leaves its stub process standing,
a uv venv's `python.exe` is a trampoline that spawns the base interpreter, `uvx.exe` spawns `uv.exe`,
`py.exe` spawns `python.exe`, a pyenv-win shim is a `.bat` (cmd.exe, older ones via cscript). The
walk is therefore bounded by the chain itself — it runs to init / the root, never to a hop count —
and the Claude is identified by NAME on both sides, not by how many hops away it sits:
  * every process between a hook (or the MCP server) and its Claude must be a NAMED launcher
    (`LAUNCHER_NAMES`), however many there are;
  * within `HOOK_LAUNCH_DEPTH` the first non-launcher is the Claude (unchanged since O18); deeper,
    it must ALSO be positively a Claude (`CLAUDE_NAMES`), else nothing is flagged and the strict
    guards apply as before;
  * both sides meet on the same pid AND the same start token (guard 1), so a reused pid never
    matches; a nested Claude is never a launcher, so a walk never passes through one.

Never raises. No hook spawns a process to read the table (0.0.29 F): Linux reads `/proc`
directly; macOS reads libproc + `sysctl(KERN_PROCARGS2)` in-process (`_libproc_lookup`, tokens and
names byte-identical to what `ps` gave; a failed read is no chain, never a `ps` fallback); Windows
uses a Toolhelp snapshot via ctypes. Only a non-darwin BSD still pays ONE `ps` call per snapshot
(1s timeout, `LC_ALL=C`). Anything else -> no chain.

Stdlib-only. Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations
from .swallow import swallowed

import os
import sys
import time
from collections import namedtuple
from typing import Callable, Dict, List, Optional, Tuple

#: The one map, a plain StateStore key under the state dir (not a run-state prefix, so it never
#: becomes a run candidate).
MAP_KEY = "session_ancestry"

#: The map never grows past this many pids (oldest writes dropped first).
MAX_ENTRIES = 64
#: How many processes a POSIX hook's own launch puts between it and the Claude process that spawned
#: it: the hook interpreter, the `bash -c` Claude Code runs it under, and the plugin's sh shim when
#: the shell does not exec it. An UNFLAGGED entry reached through more than this sits above some
#: Claude (guard 4). A deeper chain is accepted only through named launchers to a positively named
#: Claude (`CLAUDE_NAMES`) — R8.
HOOK_LAUNCH_DEPTH = 3
#: A hook that would only re-stamp an unchanged mapping skips the write if the stamp is younger
#: than this. The per-prompt hook must not write on every turn (the injection turn's byte-snapshot
#: pin, `test_h1a_s2_s3`); a session SWITCH (`/resume`) always writes at once. The cost: an MCP
#: server started inside this window resolves by the old ladder until the stamp is refreshed.
REFRESH_SECS = 30.0
#: An ancestor younger than this is the hook's own launcher (`bash -c`), born for this turn.
_TRANSIENT_SECS = 5.0

#: Clock slack for guard 3: `ps lstart` has one-second resolution.
_START_SLACK_SECS = 1.0

#: `ps` must never hold a hook up.
_PS_TIMEOUT_SECS = 1.0

#: One process as the walk sees it: parent pid, an opaque start token, the start as epoch secs, and
#: (O18) its executable's short name when the platform gives it cheaply (None otherwise).
ProcInfo = namedtuple("ProcInfo", "ppid token started name", defaults=(None,))

#: O18 — the processes a hook's OWN launch can put between it and the Claude process: shells, the
#: interpreter, and wrappers that exec a script. The first ancestor of a hook NOT in this set is
#: the writer's Claude — identified positively, by name, never by age. Lower-case, no `.exe`.
LAUNCHER_NAMES = frozenset({
    "sh", "bash", "zsh", "dash", "ksh", "fish", "tcsh", "csh", "cmd", "powershell", "pwsh",
    "python", "python3", "py", "pyw", "pythonw", "uv", "uvx", "env", "mokata-hook", "mokata",
    "timeout", "gtimeout", "nice", "nohup", "stdbuf", "caffeinate",
    # R8 — mokata's own shims (Linux `comm` truncates to 15 chars), pyenv's exec scripts, and the
    # script hosts an older pyenv-win shim runs through. None of these is ever a Claude.
    "mokata-hook-launch", "mokata-hook-lau", "mokata-launch", "pyenv", "pyenv-exec",
    "cscript", "wscript",
})

#: R8 — names that POSITIVELY identify a Claude Code process: the native binary (`claude`,
#: `claude.exe`) or the Node runtime the npm package runs under. Never a launcher: so `node`/`npx`
#: are NOT walked through (an `npx`-launched hook or server is a chain this module refuses), because
#: telling an npx `node` from Claude's own `node` would need command lines, which Windows only gives
#: by reading another process's memory.
CLAUDE_NAMES = frozenset({"claude", "node"})


def _short_name(name) -> Optional[str]:
    """`/usr/bin/Python3.12` -> `python3.12` -> folded to `python3`; `bash.exe` -> `bash`.
    None when there is no usable name."""
    if not isinstance(name, str) or not name.strip():
        return None
    import ntpath                            # splits on both `/` and `\\`: a ps path or an exe name
    base = ntpath.basename(name.strip()).lower().lstrip("-")
    if base.endswith(".exe"):
        base = base[:-4]
    if base.startswith("python"):
        base = "python3" if base[6:7] == "3" else ("pythonw" if base[6:7] == "w" else "python")
    return base or None

#: A process lookup: pid -> ProcInfo, or None when no such (live) process. Injectable for tests.
ProcLookup = Callable[[int], Optional[ProcInfo]]


# ======================================================================================
# platform process lookups
# ======================================================================================

def _linux_lookup() -> Optional[ProcLookup]:
    try:
        hz = float(os.sysconf("SC_CLK_TCK"))
        btime = None
        with open("/proc/stat", "r", encoding="ascii", errors="replace") as fh:
            for line in fh:
                if line.startswith("btime "):
                    btime = float(line.split()[1])
                    break
        if btime is None or hz <= 0:
            return None
    except (OSError, ValueError, AttributeError):
        return None

    def lookup(pid: int) -> Optional[ProcInfo]:
        try:
            with open(f"/proc/{int(pid)}/stat", "r", encoding="ascii", errors="replace") as fh:
                raw = fh.read()
            rest = raw[raw.rindex(")") + 2:].split()
            if rest[0] in ("Z", "X"):             # a zombie is not a live process
                return None
            return ProcInfo(int(rest[1]), rest[19], btime + int(rest[19]) / hz,
                            raw[raw.find("(") + 1:raw.rindex(")")])
        except (OSError, ValueError, IndexError):
            return None
    return lookup


def _ps_lookup() -> Optional[ProcLookup]:
    """macOS / BSD — ONE `ps` snapshot of every process (pid, ppid, lstart)."""
    import subprocess          # macOS/BSD only — Linux reads /proc (no `subprocess` on the prompt path)
    env = dict(os.environ, LC_ALL="C", LANG="C")
    try:
        out = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,lstart=,comm="], capture_output=True,
                             text=True, timeout=_PS_TIMEOUT_SECS, env=env, check=False).stdout
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    table: Dict[int, ProcInfo] = {}
    for line in out.splitlines():
        parts = line.split(None, 7)            # pid ppid Dow Mon DD HH:MM:SS YYYY comm
        if len(parts) < 7:
            continue
        try:
            stamp = " ".join(parts[2:7])
            started = time.mktime(time.strptime(stamp, "%a %b %d %H:%M:%S %Y"))
            table[int(parts[0])] = ProcInfo(int(parts[1]), stamp, started,
                                            parts[7] if len(parts) > 7 else None)
        except (ValueError, OverflowError):
            continue
    return table.get if table else None


#: `ps lstart`'s day and month names (the C locale `ps` runs under, `LC_ALL=C`) — fixed tables, so
#: the token never depends on this process's locale.
_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

#: `sizeof(struct proc_bsdinfo)` (sys/proc_info.h) — `proc_pidinfo` returns exactly this on success.
_BSDINFO_SIZE = 136
_PROC_PIDTBSDINFO = 3
_CTL_KERN, _KERN_ARGMAX, _KERN_PROCARGS2 = 1, 8, 49


def lstart_token(epoch_secs: int) -> str:
    """The start token `_ps_lookup` builds from `ps -o lstart=` (`" ".join(parts[2:7])`: local time,
    `Dow Mon D HH:MM:SS YYYY`, the day unpadded because `split()` drops `ps`'s padding) — rebuilt
    from an epoch so the macOS in-process reader writes byte-identical tokens (0.0.29 F §3b.2)."""
    t = time.localtime(int(epoch_secs))
    return (f"{_DAYS[t.tm_wday]} {_MONTHS[t.tm_mon - 1]} {t.tm_mday} "
            f"{t.tm_hour:02d}:{t.tm_min:02d}:{t.tm_sec:02d} {t.tm_year}")


def _libproc_lookup() -> Optional[ProcLookup]:
    """macOS — the process table read IN-PROCESS (0.0.29 F, W5-HOOK-BUDGET-MARGIN-THIN): no `ps`
    spawn on the prompt path (it cost ~25 ms per call). Per pid, on demand:

      * `proc_pidinfo(pid, PROC_PIDTBSDINFO)` -> ppid and the start second. A short or zero return
        (a dead pid, or ANOTHER USER's process: EPERM) or a `pbi_pid` that is not `pid` is ABSENT.
      * the token is `ps lstart`'s string for that second (`lstart_token`), byte-identical to what
        `_ps_lookup` recorded, so rows written before this reader still match (no format change).
      * the name is argv[0] from `sysctl(KERN_PROCARGS2)` — what `ps -o comm=` prints (the LAUNCHED
        path: `~/.local/bin/claude -> versions/2.1.311` reads `claude`), never `pbi_name`/`pbi_comm`,
        which name the resolved image and would lose SESSION-BIND-BY-ANCESTOR past
        `HOOK_LAUNCH_DEPTH`. A name that cannot be read is None (unknown: never a launcher, never a
        Claude — fail-closed).

    None when libproc or sysctl cannot be loaded — and then NOTHING else is tried (no `ps`
    fallback on darwin: an empty chain is today's fail-closed answer)."""
    import ctypes
    import struct

    class _BSDInfo(ctypes.Structure):          # struct proc_bsdinfo, sys/proc_info.h
        _fields_ = [("pbi_flags", ctypes.c_uint32), ("pbi_status", ctypes.c_uint32),
                    ("pbi_xstatus", ctypes.c_uint32), ("pbi_pid", ctypes.c_uint32),
                    ("pbi_ppid", ctypes.c_uint32), ("pbi_uid", ctypes.c_uint32),
                    ("pbi_gid", ctypes.c_uint32), ("pbi_ruid", ctypes.c_uint32),
                    ("pbi_rgid", ctypes.c_uint32), ("pbi_svuid", ctypes.c_uint32),
                    ("pbi_svgid", ctypes.c_uint32), ("rfu_1", ctypes.c_uint32),
                    ("pbi_comm", ctypes.c_char * 16), ("pbi_name", ctypes.c_char * 32),
                    ("pbi_nfiles", ctypes.c_uint32), ("pbi_pgid", ctypes.c_uint32),
                    ("pbi_pjobc", ctypes.c_uint32), ("e_tdev", ctypes.c_uint32),
                    ("e_tpgid", ctypes.c_uint32), ("pbi_nice", ctypes.c_int32),
                    ("pbi_start_tvsec", ctypes.c_uint64), ("pbi_start_tvusec", ctypes.c_uint64)]

    try:
        if ctypes.sizeof(_BSDInfo) != _BSDINFO_SIZE:
            return None
        lib = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        lib.proc_pidinfo.restype = ctypes.c_int
        lib.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p,
                                     ctypes.c_int]
        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        libc.sysctl.restype = ctypes.c_int
        libc.sysctl.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_uint, ctypes.c_void_p,
                                ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p, ctypes.c_size_t]
        argmax = ctypes.c_int(0)
        size = ctypes.c_size_t(ctypes.sizeof(argmax))
        if libc.sysctl((ctypes.c_int * 2)(_CTL_KERN, _KERN_ARGMAX), 2, ctypes.byref(argmax),
                       ctypes.byref(size), None, 0) != 0 or argmax.value <= 0:
            return None
    except (OSError, AttributeError, TypeError, ValueError):
        return None
    cap = int(argmax.value)

    def name_of(pid: int) -> Optional[str]:
        try:
            buf = ctypes.create_string_buffer(cap)
            size = ctypes.c_size_t(cap)
            if libc.sysctl((ctypes.c_int * 3)(_CTL_KERN, _KERN_PROCARGS2, pid), 3, buf,
                           ctypes.byref(size), None, 0) != 0:
                return None
            raw = buf.raw[:size.value]
            if len(raw) < 4 or struct.unpack_from("i", raw)[0] < 1:
                return None
            # int argc, then the exec path NUL-terminated, NUL padding, then argv[0], ...
            _exe, sep, rest = raw[4:].partition(b"\0")
            argv0 = rest.lstrip(b"\0").split(b"\0", 1)[0] if sep else b""
            return os.fsdecode(argv0) if argv0 else None
        except (OSError, ValueError, struct.error, UnicodeError):
            return None

    def lookup(pid: int) -> Optional[ProcInfo]:
        try:
            pid = int(pid)
            if pid <= 0:
                return None
            info = _BSDInfo()
            got = lib.proc_pidinfo(pid, _PROC_PIDTBSDINFO, 0, ctypes.byref(info), _BSDINFO_SIZE)
            if got != _BSDINFO_SIZE or int(info.pbi_pid) != pid:
                return None
            secs = int(info.pbi_start_tvsec)
            return ProcInfo(int(info.pbi_ppid), lstart_token(secs), float(secs), name_of(pid))
        except (OSError, ValueError, TypeError, OverflowError):
            return None
    return lookup


def _windows_lookup() -> Optional[ProcLookup]:
    """Windows — one Toolhelp snapshot for parent pids, creation time per pid on demand."""
    try:
        import ctypes
        from ctypes import wintypes

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                        ("th32ProcessID", wintypes.DWORD),
                        ("th32DefaultHeapID", ctypes.c_size_t),
                        ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                        ("th32ParentProcessID", wintypes.DWORD),
                        ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                        ("szExeFile", ctypes.c_wchar * 260)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        k32.CloseHandle.argtypes = [wintypes.HANDLE]

        snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)          # TH32CS_SNAPPROCESS
        if not snap or snap == wintypes.HANDLE(-1).value:
            return None
        parents: Dict[int, int] = {}
        names: Dict[int, str] = {}
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            ok = k32.Process32FirstW(snap, ctypes.byref(entry))
            while ok and len(parents) < 100000:
                parents[int(entry.th32ProcessID)] = int(entry.th32ParentProcessID)
                names[int(entry.th32ProcessID)] = entry.szExeFile
                ok = k32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            k32.CloseHandle(snap)

        def created(pid: int) -> Optional[int]:
            h = k32.OpenProcess(0x1000, False, pid)                    # QUERY_LIMITED_INFORMATION
            if not h:
                return None
            try:
                c, e, kt, ut = (wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME(),
                                wintypes.FILETIME())
                if not k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(kt),
                                           ctypes.byref(ut)):
                    return None
                return (c.dwHighDateTime << 32) | c.dwLowDateTime
            finally:
                k32.CloseHandle(h)
    except (ImportError, AttributeError, OSError, TypeError, ValueError):
        return None

    def lookup(pid: int) -> Optional[ProcInfo]:
        try:
            if int(pid) not in parents:
                return None
            ft = created(int(pid))
            if ft is None:
                return None
            # FILETIME: 100ns ticks since 1601-01-01.
            return ProcInfo(parents[int(pid)], str(ft), ft / 1e7 - 11644473600.0,
                            names.get(int(pid)))
        except (OSError, ValueError, TypeError, AttributeError):
            return None
    return lookup


def system_lookup() -> Optional[ProcLookup]:
    """This platform's process lookup, or None (unsupported / unreadable -> no ancestry at all)."""
    try:
        if sys.platform.startswith("linux") and os.path.isdir("/proc"):
            return _linux_lookup()
        if sys.platform == "win32":
            return _windows_lookup()
        if sys.platform == "darwin":
            return _libproc_lookup()       # NEVER `ps` on darwin: a failed read is no chain
        if "bsd" in sys.platform:
            return _ps_lookup()
    except Exception:  # noqa: BLE001 — ancestry is an optimisation; no chain is today's behaviour
        swallowed()
        return None
    return None


# ======================================================================================
# the chain
# ======================================================================================

def ancestors(lookup: Optional[ProcLookup], pid: Optional[int] = None,
              depth: Optional[int] = None) -> List[Tuple[int, ProcInfo]]:
    """`[(pid, info), ...]` for the ancestors of `pid` (default: this process), NEAREST FIRST,
    excluding `pid` itself. Bounded by the CHAIN, not a hop count (R8): it stops at pid 0/1 (init /
    the root), at an unreadable process, at a pid it has already visited (a looping table), and at a
    parent that STARTED AFTER its child (a recycled parent pid — guard 1). `depth` caps it only for
    a caller that asks for a cap. Never raises."""
    chain: List[Tuple[int, ProcInfo]] = []
    if lookup is None:
        return chain
    try:
        cur = os.getpid() if pid is None else int(pid)
        seen = {cur}
        info = lookup(cur)
        while info is not None and (depth is None or len(chain) < depth):
            ppid = int(info.ppid)
            if ppid <= 1 or ppid in seen:
                break
            seen.add(ppid)
            pinfo = lookup(ppid)
            if pinfo is None or not pinfo.token:
                break
            if pinfo.started > info.started + _START_SLACK_SECS:
                break                               # the parent is younger: its pid was recycled
            chain.append((ppid, pinfo))
            cur, info = ppid, pinfo
    except Exception:  # noqa: BLE001 — a lookup that throws is an empty chain, never a raise
        swallowed()
        return chain
    return chain


def _alive_as(lookup: ProcLookup, pid: int, token: str) -> bool:
    try:
        info = lookup(int(pid))
    except Exception:  # noqa: BLE001 — unreadable reads as ALIVE: the guard must fail closed
        swallowed()
        return True
    return info is not None and info.token == token


# ======================================================================================
# write (hook side) / read (MCP side)
# ======================================================================================

def _store(root: str):
    from .state import StateStore
    from .tdd_state import state_dir
    return StateStore(state_dir(root))


def record_session(root: str, session_id: Optional[str], *, lookup: Optional[ProcLookup] = None,
                   pid: Optional[int] = None, now: Optional[float] = None) -> bool:
    """HOOK SIDE — record `session_id` against every ancestor of this hook process. Called from
    SessionStart and UserPromptSubmit only. Prunes dead / recycled pids and caps the map. Returns
    True when something was written. Never raises: a hook must never fail on this."""
    if not isinstance(session_id, str) or not session_id.strip():
        return False
    try:
        lookup = lookup if lookup is not None else system_lookup()
        if lookup is None:
            return False
        self_pid = os.getpid() if pid is None else int(pid)
        self_info = lookup(self_pid)
        chain = ancestors(lookup, self_pid)
        if not chain:
            return False
        claude = _writers_claude(chain)
        if claude is not None:                      # O18: write up to the writer's Claude only
            chain = chain[:[p for p, _ in chain].index(claude) + 1]
        else:
            # R8 verification F1 — no Claude identified: every entry past HOOK_LAUNCH_DEPTH is
            # refused by guard 4, so record only up to the FIRST such entry (it still stops a
            # reader whose nearest match it is). The bound is the acceptance rule, not a count of
            # hops: a deep chain never costs O(depth^2) `below` lists, and never evicts another
            # window's entry through MAX_ENTRIES.
            chain = chain[:HOOK_LAUNCH_DEPTH + 1]
        ts = time.time() if now is None else float(now)
        store = _store(root)
        try:
            current = store.read(MAP_KEY) if store.exists(MAP_KEY) else {}
            have = (current or {}).get("pids") or {}
            # the hook's own transient launcher shells are new every turn — judge only the
            # ancestors that outlive a turn (the Claude process and above)
            durable = [(p, info) for p, info in chain
                       if ts - float(getattr(info, "started", 0) or 0) > _TRANSIENT_SECS]
            if durable and all(isinstance(have.get(str(p)), dict)
                   and have[str(p)].get("session_id") == session_id.strip()
                   and have[str(p)].get("token") == info.token
                   and ts - float(have[str(p)].get("ts") or 0) < REFRESH_SECS
                   for p, info in durable):
                return False                      # unchanged and fresh: no write this turn
        except Exception:  # noqa: BLE001 — an unreadable map is simply rewritten below
            swallowed()
            pass
        branch = [[self_pid, self_info.token if self_info else ""]]
        fresh: Dict[str, dict] = {}
        for p, info in chain:
            fresh[str(p)] = {"session_id": session_id.strip(), "ts": ts, "token": info.token,
                             "below": [list(b) for b in branch]}
            if p == claude:
                # O18: guard 3 trusts THIS entry only — and nothing ABOVE it was kept in `chain`.
                # Above the writer's Claude sit processes that are not this session's: a pane
                # shell, an IDE host — or ANOTHER Claude, when this one is a print-mode Claude its Bash
                # tool started, whose own entry this write would otherwise overwrite with the
                # nested session's id (independent review, 2026-10-27).
                fresh[str(p)]["claude"] = True
            branch.append([p, info.token])

        def merge(current):
            pids = current.get("pids") if isinstance(current, dict) else None
            pids = dict(pids) if isinstance(pids, dict) else {}
            pids.update(fresh)
            kept = {}
            for key, entry in pids.items():
                if not isinstance(entry, dict):
                    continue
                try:
                    info = lookup(int(key))
                except Exception:  # noqa: BLE001 — unreadable: keep it, the reader re-checks
                    swallowed()
                    info = ProcInfo(0, entry.get("token"), 0.0)
                if info is not None and info.token == entry.get("token"):
                    kept[key] = entry
            if len(kept) > MAX_ENTRIES:
                newest = sorted(kept.items(), key=lambda kv: float(kv[1].get("ts") or 0),
                                reverse=True)[:MAX_ENTRIES]
                kept = dict(newest)
            return {"schema": 1, "pids": kept}

        store.update(MAP_KEY, merge, default={})
        return True
    except Exception:  # noqa: BLE001 — observability-class write; the reader then finds nothing
        swallowed()
        return False


def _is_claude_at(depth: int, name: Optional[str]) -> bool:
    """The ONE rule both sides apply to the first non-launcher `depth` hops up: within
    `HOOK_LAUNCH_DEPTH` any name is the Claude (O18, unchanged); deeper (R8) it must be positively
    a Claude by name."""
    return depth < HOOK_LAUNCH_DEPTH or name in CLAUDE_NAMES


def _only_launchers(between, match: ProcInfo) -> bool:
    """O18 (reader side) — True when every process strictly between the reader and its match is a
    NAMED launcher and the match passes `_is_claude_at`: the match is then the reader's OWN Claude.
    Any other name on the way (a nested print-mode Claude started from that Claude's Bash tool) or no
    name at all means the match is above some other process, and guard 3 applies strictly."""
    if not all(_short_name(getattr(i, "name", None)) in LAUNCHER_NAMES for i in between):
        return False
    return _is_claude_at(len(between), _short_name(getattr(match, "name", None)))


def _writers_claude(chain) -> Optional[int]:
    """O18 / R8 — the pid of the Claude process that ran this hook: the first ancestor whose name is
    NOT a launcher, reached through ancestors that ALL are (any number of them), and accepted by
    `_is_claude_at`. Positive identification by name: any unnamed process on the way (a lookup
    without names, a fake) or an unrecognised name past `HOOK_LAUNCH_DEPTH` means no answer, and
    with no answer guards 3 and 4 stay as strict as before O18."""
    for depth, (pid, info) in enumerate(chain):
        name = _short_name(getattr(info, "name", None))
        if name is None:
            return None
        if name in LAUNCHER_NAMES:
            continue
        return pid if _is_claude_at(depth, name) else None
    return None


def session_for_process(root: str, *, lookup: Optional[ProcLookup] = None,
                        pid: Optional[int] = None) -> Optional[str]:
    """MCP SIDE — the Claude Code session id this process is serving, or None.

    Walks this process's ancestors nearest-first; the FIRST one present in the map with a matching
    start token decides (a higher one is only ever less specific). That entry must pass guard 2
    (no live foreign branch below it) and guard 3 (written after this process's own branch below
    it started), else None. Read-only; never raises."""
    try:
        data = _store(root).read(MAP_KEY)
        pids = data.get("pids") if isinstance(data, dict) else None
        if not isinstance(pids, dict) or not pids:
            return None
        lookup = lookup if lookup is not None else system_lookup()
        if lookup is None:
            return None
        self_pid = os.getpid() if pid is None else int(pid)
        self_info = lookup(self_pid)
        chain = ancestors(lookup, self_pid)
        mine = {(p, i.token) for p, i in chain}
        own_branch = [self_info] if self_info is not None else []
        for p, info in chain:
            entry = pids.get(str(p))
            if not isinstance(entry, dict) or entry.get("token") != info.token:
                own_branch.append(info)
                continue
            sid = entry.get("session_id")
            if not isinstance(sid, str) or not sid:
                return None
            # The match is OUR Claude when the writer flagged it as ITS Claude (by name, R8: through
            # launchers only) and we reached it through launchers only, accepted by the same rule.
            own_claude = entry.get("claude") is True and _only_launchers(own_branch[1:], info)
            # guard 4 (0.0.23 verification M1) — the writer's hook reached this pid through more
            # than a hook's own launcher (python, its shell, the shim): the pid is ABOVE the
            # writer's Claude — a shared tmux / terminal / IDE host — not a Claude itself. Such an
            # entry names whichever session wrote last under that host, never this one. R8: an
            # entry both sides identify as the Claude by name is not a host, however deep.
            if len(entry.get("below") or []) > HOOK_LAUNCH_DEPTH and not own_claude:
                return None
            # guard 2 — a live process on the WRITER's branch that is not on ours means this pid is
            # also an ancestor of somebody else's Claude.
            for item in entry.get("below") or []:
                try:
                    bpid, btok = int(item[0]), str(item[1])
                except (TypeError, ValueError, IndexError):
                    return None
                if (bpid, btok) not in mine and bpid != self_pid and _alive_as(lookup, bpid, btok):
                    return None
            # guard 3 — the write must postdate every process on OUR branch below the match, UNLESS
            # the match is the writer's own Claude process (O18). A matching start token proves it
            # is the same process; its session is the one our MCP serves however late the MCP
            # (re)started — after a dropped connection, a `/mcp` reconnect, or a few seconds after
            # SessionStart. The writer flagged that entry `claude` by NAME (`_writers_claude`), never
            # by age. Above a Claude — a pane shell or IDE host a previous, now-dead Claude's hook
            # reached — no entry is flagged and the guard still applies.
            ts = float(entry.get("ts") or 0)
            if not own_claude and any(
                    ts + _START_SLACK_SECS < b.started for b in own_branch):
                return None
            return sid
        return None
    except Exception:  # noqa: BLE001 — no answer is the strict answer; the caller falls back
        swallowed()
        return None


__all__ = ["MAP_KEY", "MAX_ENTRIES", "CLAUDE_NAMES", "LAUNCHER_NAMES", "ProcInfo", "ancestors", "system_lookup",
           "record_session", "session_for_process"]
