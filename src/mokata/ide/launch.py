"""Open the review window, or RE-FOCUS the one already open (0.0.22 E2, Jas 2026-10-11).

One server per repo. `open_or_focus(root, session)`:
  * a live server answers on the recorded port → tell it to focus `session` (its run, its files,
    its timeline) and open the browser on it. No second server.
  * none answers → start one as a child process (it exits after its idle timeout, never a daemon),
    wait for it to come up, and open the browser on a pairing page.

0.0.30 F1 (`IDE-PAIR-TOKEN-IN-ARGV`) — no credential is ever on a command line, in a URL left in
history, or in what this module returns. The record's CONTROL token asks the server for a one-time
pairing NONCE; the browser launcher is handed a private (0600) `file://` page (its argv holds a temp
path, no secret) that POSTs it. `Launched.line()` names the window's address and nothing else, so
the review-window hook can hand it to a model. `Launched.say()` — at a person's terminal only —
prints a SEPARATE one-time link for when the browser cannot open the page (Snap/Flatpak browsers,
a macOS folder prompt you declined, WSL); a link gives a viewer, never the terminal.

Called from the terminal (`mokata ide`) and from inside a Claude session (`/mokata:review-window`, through
the UserPromptSubmit hook — the one place that knows WHICH session asked, so parallel sessions in
several worktrees each point the window at themselves).
"""

from __future__ import annotations
from ..swallow import swallowed

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

from ..errors import MokataError
from ..quiet_spawn import detached
from .serving import read_record
from .web import TOKEN_HEADER

START_TIMEOUT = 8.0
LOCK_SLACK = 12.0

FALLBACK_LINE = ("If your browser shows an error or a blank page (Snap/Flatpak browsers, a macOS "
                 "folder-access prompt, WSL), open this one-time link instead: {link}")
NO_TERMINAL_LINE = ("To pair a browser by hand, run `mokata ide` in your own terminal — it prints "
                    "a one-time link there.")


@dataclass(frozen=True)
class Launched:
    base_url: str          # http://127.0.0.1:<port>/ — never a credential
    started: bool          # True: a new server; False: an open one was re-focused
    demo: bool
    browser_opened: bool = False   # a browser ACCEPTED the page (never "the person saw it")
    #: Mints a fresh one-time http link (the person's terminal fallback). Not data: not compared,
    #: not printed by repr.
    link: Optional[Callable[[], Optional[str]]] = field(default=None, repr=False, compare=False)

    def line(self) -> str:
        """The window's address — safe for a model's context (no credential, ever)."""
        how = "opened" if self.started else "re-focused"
        sample = " (SAMPLE data)" if self.demo else ""
        tail = "" if self.browser_opened else \
            " — if no window appeared, run `mokata ide` in your own terminal"
        return f"mokata ide {how}{sample}: {self.base_url}{tail}"

    def say(self, out: Any = None) -> None:
        """`line()`, and — ONLY when `out` is a person's terminal — a separate one-time link for
        when the browser cannot open the pairing page. The link is printed, not detected: whether a
        browser shows a page is not something this process can see."""
        from ..prompt import real_terminal
        out = sys.stdout if out is None else out
        print(self.line(), file=out, flush=True)
        if real_terminal(out):
            got = self.link() if self.link is not None else None
            if got:
                print(FALLBACK_LINE.format(link=got), file=out, flush=True)
                return
        print(NO_TERMINAL_LINE, file=out, flush=True)


def _call(port: int, token: str, path: str, body: Optional[dict] = None,
          timeout: float = 2.0) -> Optional[dict]:
    """A call with the record's CONTROL token (header only) — the four control routes."""
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", method="POST" if body is not None else "GET",
        data=json.dumps(body).encode() if body is not None else None,
        headers={TOKEN_HEADER: token, "Host": f"127.0.0.1:{port}",
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:      # noqa: S310 — loopback
            return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return None


class ServerBusy(MokataError):
    """0.0.32 H7b (ST-16) — a review window is LISTENING for this repo but did not answer its ping
    in time (deep in a heavy job). It is not dead: starting a second server over it would leave two
    windows on one repo. Named, never retried into a second start."""


def busy(rec: dict) -> bool:
    """Whether the recorded server is alive but did not answer its ping: the RECORDED pid still owns
    the listening port (`listener_owned`, asked of the OS) and the ping got no answer. A port nobody
    holds, or one another process took, is not this server: dead, and a new one may start. When the
    OS cannot say who owns the port, the old rule stands (not busy)."""
    try:
        pid, port = int(rec.get("pid") or 0), int(rec.get("port") or 0)
    except (TypeError, ValueError):
        return False
    if not pid or not port or listener_owned(pid, port) is not True:
        return False
    return _call(port, str(rec.get("token") or ""), "/api/ping") is None


def running(root: str) -> Optional[dict]:
    """The live server's record, or None (a stale record from a crashed server reads as None). A
    REFUSED record (0.0.29 H4) reads as None here — this is a pure reader (links, status); a caller
    that would START a server over it (`open_or_focus`) asks `read_record` itself and says so."""
    from ..errors import RecordRefused
    try:
        rec = read_record(root)
    except RecordRefused:
        return None
    if not rec:
        return None
    pong = _call(int(rec.get("port") or 0), str(rec.get("token") or ""), "/api/ping")
    if not pong or not pong.get("ok"):
        return None
    from ..fs_identity import same_entry
    return rec if same_entry(str(pong.get("root")), root) else None


def link_targets(focus: Optional[str], target: Optional[tuple] = None,
                 screen: Optional[str] = None) -> Dict[str, Any]:
    """A pairing link's targets. `target` = (repo-relative path, line, col|None) opens the window
    on that file at that line and column (0.0.27 P11, `mokata ide path:line:col`). `screen` lands
    the page that follows THIS link on that screen, once (WATCH-FOLD: `mokata watch` → `sessions`).
    They ride the nonce on the server — never a URL (ST-14 has nothing left to encode)."""
    out: Dict[str, Any] = {}
    if focus:
        out["focus"] = focus
    if screen:
        out["screen"] = screen
    if target:
        path, line, col = target
        out.update(open=path, line=int(line), col=int(col or 0))
    return out


def pair_link(rec: dict, targets: Dict[str, Any], *, file: bool) -> Optional[str]:
    """A fresh one-time link from the running server (CONTROL token): a private (0600) `file://` page
    (`file=True`, for a browser launcher) or an http link (a person's terminal). None: no answer."""
    got = _call(int(rec.get("port") or 0), str(rec.get("token") or ""), "/api/pair-link",
                {**targets, "file": bool(file)})
    link = got.get("link") if isinstance(got, dict) else None
    return link if isinstance(link, str) and link else None


def _launched(rec: dict, started: bool, demo: bool, targets: Dict[str, Any],
              browser: bool) -> Launched:
    base = f"http://127.0.0.1:{int(rec['port'])}/"
    return Launched(base, started, demo, _open(rec, targets, browser),
                    link=lambda: pair_link(rec, targets, file=False))


def open_or_focus(root: str, session: Optional[str] = None, demo: bool = False,
                  browser: bool = True, idle_secs: Optional[float] = None,
                  terminal: bool = False, target: Optional[tuple] = None,
                  screen: Optional[str] = None) -> Launched:
    """Open the window, or re-focus the running one. Serialised per repo by a lock file, so two
    `/mokata:review-window` at once cannot both start a server (0.0.22 verification)."""
    from ..oslock import file_lock
    from .serving import record_path
    lock = record_path(root) + ".lock"
    os.makedirs(os.path.dirname(lock), exist_ok=True)
    # 0.0.23 C4 (VERIFICATION-MINORS-0022 "Windows has no launch lock") — the shared OS lock:
    # `fcntl.flock` on POSIX, `msvcrt.locking` on Windows, released if the holder dies, and a
    # BOUNDED wait (a stuck launcher is named, never waited on forever).
    with file_lock(lock, timeout=START_TIMEOUT + LOCK_SLACK):
        read_record(root)        # 0.0.29 H4: a REFUSED record raises `RecordRefused` — never started over
        return _open_or_focus(root, session, demo, browser, idle_secs, terminal, target, screen)


def _open_or_focus(root: str, session: Optional[str], demo: bool, browser: bool,
                   idle_secs: Optional[float], terminal: bool = False,
                   target: Optional[tuple] = None, screen: Optional[str] = None) -> Launched:
    """`terminal` (ID.S3): the caller is a human at a TTY (`mokata ide`), so the window may run the
    embedded terminal. A running window WITHOUT it is restarted with it — the same "other mode"
    rule as demo vs real; a request without it never downgrades a window that has it."""
    rec = running(root)
    if rec is None:
        stale = read_record(root)
        if stale and busy(stale):
            raise ServerBusy(f"the review window for this repository (port {stale.get('port')}) is "
                             "running but did not answer in time — it is busy, not dead; try "
                             "again in a moment (a second window is not started over it)")
    if rec and bool(rec.get("demo")) == demo and (not terminal or _has_terminal(rec)):
        # 0.0.26 P2 (ID-TABS): a relaunch with no session KEEPS the window's focus (its restored
        # workspace); only a session that asked re-points it.
        if session:
            _call(int(rec["port"]), str(rec["token"]), "/api/focus", {"session": session})
        return _launched(rec, False, demo, link_targets(session, target, screen), browser)
    old_pid = _pinged_pid(rec) if rec else 0
    if old_pid:
        # ONE server per repo: the running one is the other mode (demo vs real) — stop it, so the
        # link printed below can only ever be the new server's, never the old one's.
        _stop(old_pid, root, port=int(rec.get("port") or 0))
    # 0.0.26 L8 — the server child runs THIS interpreter; if it lacks the web stack the child dies
    # silently and the caller waited START_TIMEOUT for nothing. Say it now, as the ImportError every
    # caller already turns into its install line (the plugin route's hook names its launcher).
    import importlib.util
    for mod in ("starlette", "uvicorn"):
        if importlib.util.find_spec(mod) is None:
            raise ImportError(f"mokata ide needs {mod} in {sys.executable}")
    cmd = [sys.executable, "-m", "mokata.ide.serving", "--root", root]
    if session:
        cmd += ["--focus", session]
    if demo:
        cmd.append("--demo")
    if terminal and not demo:
        cmd.append("--terminal")
    if idle_secs is not None:
        cmd += ["--idle", str(idle_secs)]
    env = dict(os.environ)
    src = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    # 0.0.32 H7b (IE-2): the detached server's faults are KEPT — its stderr goes to a private
    # per-repo log beside its record (this start's run only), never to DEVNULL.
    err = _fault_log(root)
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=err if err is not None else subprocess.DEVNULL, env=env,
                         **detached())
    finally:
        if err is not None:
            err.close()
    deadline = time.time() + START_TIMEOUT
    while time.time() < deadline:
        rec = running(root)
        if rec and bool(rec.get("demo")) == demo and int(rec.get("pid") or 0) != old_pid:
            return _launched(rec, True, demo, link_targets(session, target, screen), browser)
        time.sleep(0.15)
    raise RuntimeError("mokata ide did not start within "
                       f"{START_TIMEOUT:g}s — run `mokata ide --foreground` to see why")


FAULT_LOG = "server.log"


def fault_log_path(root: str) -> str:
    """Where the last-started review window's stderr is kept (IE-2)."""
    from .statedir import ide_dir
    return os.path.join(ide_dir(root), FAULT_LOG)


def _fault_log(root: str) -> Any:
    """The log, opened fresh (0600) for this start; None when it cannot be made (the server still
    starts — a log is a diagnostic, never a reason not to)."""
    path = fault_log_path(root)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0),
                     0o600)
    except OSError:
        return None
    return os.fdopen(fd, "wb")


def _has_terminal(rec: dict) -> bool:
    pong = _call(int(rec.get("port") or 0), str(rec.get("token") or ""), "/api/ping")
    return bool(pong and pong.get("terminal"))


def _pinged_pid(rec: dict) -> int:
    """The pid the running server REPORTS (its ping), never the record file's — the record is a
    file on disk, and signalling a pid read from it could hit an unrelated process."""
    pong = _call(int(rec.get("port") or 0), str(rec.get("token") or ""), "/api/ping")
    try:
        return int(pong.get("pid") or 0) if pong else 0
    except (TypeError, ValueError):
        return 0


STOP_WAIT = 3.0


def _stop(pid: int, root: str, wait: float = STOP_WAIT, *, port: int = 0,
          ping: Optional[Callable[[], bool]] = None) -> str:
    """Stop the server we pinged, then wait until it stops ANSWERING. Returns what happened:
    `"stopped"`, `"still-running"` (signalled, still answering after `wait`), or `"not-signalled"`
    (the pid could not be proven to be the listener, or the signal was refused / failed).

    0.0.23 C4: the wait used to poll `os.kill(pid, 0)`. On Windows that call is not a probe — any
    signal other than CTRL_C/CTRL_BREAK is `TerminateProcess` — and on POSIX a recycled pid
    answers it too. The server's own ping is the liveness signal on every OS.

    0.0.29 H4: `pid` came from a ping, and whatever listens on the port answers a ping — so before
    any signal the OS must say that `pid` IS the process listening on 127.0.0.1:`port`
    (`listener_owned`); unknown or no → nothing is signalled. `ping` is the liveness check the wait
    polls: `running(root)` for a launcher (the default), the record-free ping for `doctor --fix`."""
    import signal
    from ..quiet_spawn import signal_pid
    alive = ping if ping is not None else (lambda: running(root) is not None)
    if not port or listener_owned(pid, port) is not True:
        return "not-signalled"
    try:
        if not signal_pid(pid, signal.SIGTERM):   # POSIX: SIGTERM · Windows: TerminateProcess
            return "not-signalled"                # 0, 1, our own pid: never a target
    except OSError:
        return "not-signalled"
    deadline = time.time() + wait
    while time.time() < deadline:
        if not alive():
            return "stopped"
        time.sleep(0.05)
    return "stopped" if not alive() else "still-running"


# ------------------------------------------------------------------ who listens on a port (H4)

def listener_owned(pid: int, port: int) -> Optional[bool]:
    """Does process `pid` hold the LISTENING socket on 127.0.0.1:`port`? True / False, or None when
    this OS cannot say (a missing tool, an unreadable table): a caller then signals nothing.

    A ping is answered by whatever listens on the port, so a record someone else wrote can point at
    a listener of theirs that answers with ANY pid; only the OS's own socket table ties the pid to the
    port. Linux: `/proc/net/tcp{,6}` (the socket inode) and `/proc/<pid>/fd`. macOS: `lsof` for that
    pid and port, through the process door. Windows: `GetExtendedTcpTable` (the owning pid)."""
    try:
        pid, port = int(pid), int(port)
    except (TypeError, ValueError):
        return None
    if pid <= 1 or not 0 < port < 65536:
        return False
    if os.name == "nt":
        return _nt_listener_owned(pid, port)
    if sys.platform.startswith("linux"):
        return _proc_listener_owned(pid, port)
    if sys.platform == "darwin":
        return _lsof_listener_owned(pid, port)
    return None


def _proc_listener_owned(pid: int, port: int) -> Optional[bool]:
    inodes = set()
    want = "%04X" % port
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(table, encoding="ascii") as fh:
                next(fh, None)
                for line in fh:
                    f = line.split()
                    if len(f) > 9 and f[3] == "0A" and f[1].rsplit(":", 1)[-1] == want:
                        inodes.add(f[9])
        except OSError:
            continue
    if not inodes:
        return False
    fd_dir = f"/proc/{pid}/fd"
    try:
        names = os.listdir(fd_dir)
    except OSError:
        return None
    links = set()
    for n in names:
        try:
            links.add(os.readlink(os.path.join(fd_dir, n)))
        except OSError:
            continue
    return any(f"socket:[{i}]" in links for i in inodes)


LSOF = "/usr/sbin/lsof"
LSOF_TIMEOUT = 60.0      # a local table read; generous — a slow machine is not a refusal


def _lsof_listener_owned(pid: int, port: int) -> Optional[bool]:
    import subprocess
    from .. import quiet_spawn
    if not os.path.isfile(LSOF):
        return None
    argv = [LSOF, "-nP", "-a", "-p", str(pid), f"-iTCP:{port}", "-sTCP:LISTEN", "-t"]
    try:
        rc, out, _err = quiet_spawn.run_jobbed(argv, timeout=LSOF_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    if rc not in (0, 1):
        return None
    return str(pid) in out.split()


def _nt_listener_owned(pid: int, port: int) -> Optional[bool]:
    import ctypes
    from ctypes import wintypes
    try:
        iphlp = ctypes.WinDLL("iphlpapi.dll")
    except OSError:
        return None
    fn = iphlp.GetExtendedTcpTable
    fn.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), wintypes.BOOL, wintypes.ULONG,
                   ctypes.c_int, wintypes.ULONG]
    fn.restype = wintypes.DWORD
    af_inet, listener_table = 2, 3                 # AF_INET, TCP_TABLE_OWNER_PID_LISTENER
    size = wintypes.DWORD(0)
    fn(None, ctypes.byref(size), False, af_inet, listener_table, 0)
    for _ in range(4):                            # the table can grow between the two calls
        buf = ctypes.create_string_buffer(size.value or 4)
        rc = fn(buf, ctypes.byref(size), False, af_inet, listener_table, 0)
        if rc == 0:
            break
        if rc != 122:                             # ERROR_INSUFFICIENT_BUFFER
            return None
    else:
        return None
    import struct
    (count,) = struct.unpack_from("<I", buf.raw, 0)
    for i in range(count):                        # MIB_TCPROW_OWNER_PID: six DWORDs
        state, laddr, lport, _raddr, _rport, owner = struct.unpack_from("<6I", buf.raw, 4 + 24 * i)
        if socket_port(lport) == port and owner == pid and laddr in (0, 0x0100007F):
            return True
    return False


def socket_port(dword: int) -> int:
    """A `MIB_TCPROW` port: network byte order in the low 16 bits."""
    return ((dword & 0xFF) << 8) | ((dword >> 8) & 0xFF)


def headless(environ: Optional[dict] = None, platform: Optional[str] = None) -> bool:
    """True on a POSIX box with no desktop to show a window on (no X11/Wayland display) and no
    browser the user chose (`BROWSER`). There `webbrowser` falls back to CONSOLE browsers (lynx,
    w3m, links), which take the terminal over until quit — a launcher that waits on one never
    returns. Windows and macOS always hand the link to the OS's own launcher."""
    env = os.environ if environ is None else environ
    plat = sys.platform if platform is None else platform
    if plat.startswith("win") or plat == "darwin":
        return False
    return not any(env.get(k) for k in ("DISPLAY", "WAYLAND_DISPLAY", "BROWSER"))


def _open(rec: dict, targets: Dict[str, Any], browser: bool) -> bool:
    """Hand the browser a private (0600) `file://` pairing PAGE — never a URL with a secret: the
    launcher's argv (`BROWSER`, `xdg-open`, `os.startfile`, a freshly started browser's command
    line) holds a temp path. False when none took it (asked not to, headless, no page, refused);
    the caller never waits on a browser, and False is never read as "nobody saw it"."""
    if not browser or headless():
        return False
    uri = pair_link(rec, targets, file=True)
    if not uri:
        return False
    try:
        import webbrowser
        return bool(webbrowser.open(uri, new=2))
    except Exception:  # noqa: BLE001 — `say` prints the person's fallback either way
        swallowed()
        return False


__all__ = ["Launched", "ServerBusy", "busy", "running", "link_targets", "pair_link", "open_or_focus",
           "headless", "fault_log_path"]
