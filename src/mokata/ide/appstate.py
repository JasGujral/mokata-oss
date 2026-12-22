"""The IDE's per-process state (`AppState`) and the watchers that feed its event bus: the change fingerprints, the
idle watch and the exit watch.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.

Split out of `ide/server.py` (0.0.32 SPLIT).
"""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any, Dict, List, Optional
from ..plugin_runtime import localize_commands
from .pairing import Pairing, PassphraseBudget

#: The session cookie's name carries the PORT: cookies are not port-scoped, so a page on another
#: 127.0.0.1 port is sent this one too — and a sid without the API secret opens nothing (F1, IE-1).
COOKIE_PREFIX = "mokata_ide_"
#: D25 — the IDE's passphrase door must never move B's SHARED wrong-answer count (5 from any route
#: lock every human act; it never decays) to the lock on its own. ONE budget per server, for its
#: whole life, every session together, no clock: this many wrong answers and the door asks B NOTHING
#: until the server restarts. Only a right answer through the door restores it. Below B's lock.
TERM_TRIES = 3
UNLOCK_COOKIE_PREFIX = "mokata_ide_unlock_"   # + port; HttpOnly, Strict, Path=/api/term, no expiry

TERMINAL_NEEDS_TTY = ("the embedded terminal is enabled only when you start `mokata ide` from your own "
                      "terminal (a TTY) — a window opened from inside a session "
                      "(/mokata:review-window) or without a TTY cannot start processes "
                      "(the same bar as `mokata approve`)")
TERMINAL_NOT_SAMPLE = "no terminal on SAMPLE data (`mokata ide --demo`)"


#: Does a `stat` signature see every change to the bridge record that matters (content, ACL, links)?
#: POSIX: yes — `st_ctime` moves on a chmod, a link and any write. Windows: no (see `hook_token_now`).
HOOK_SIG_SEES_EVERY_CHANGE = os.name != "nt"


class AppState:
    def __init__(self, root: str, control: str, port: int, focus: Optional[str], demo: bool,
                 terminal: bool = False, approve_here: bool = False):
        from .source import DemoSource, RealSource
        self.root = root
        self.control = control           # 0.0.30 F1: the record's control token (four routes only)
        self.pairing = Pairing()
        self.passphrase_door = PassphraseBudget(TERM_TRIES)   # D25: one per server, no clock
        self.cookie = f"{COOKIE_PREFIX}{port}"
        self.unlock_cookie = f"{UNLOCK_COOKIE_PREFIX}{port}"
        self.port = port
        self.focus = focus
        self.demo = demo
        self.source = DemoSource() if demo else RealSource(root, focus_of=lambda: self.focus)
        if demo and not focus:
            # The SAMPLE opens on its first session, and the server — not the page — owns focus,
            # so the live channel and the state read can never disagree about it.
            self.focus = self.source.state(None)["focus"]
        self.last_seen = time.time()
        self.clients = 0
        self.focus_version = 0
        # WATCH-FOLD — `(nonce, screen)`: the screen the page that FOLLOWED a screen-naming pairing
        # link (`mokata watch` → Sessions) restores to. Armed only when the link is followed; taken
        # only by a workspace read carrying that link's nonce cookie, once. One slot: a newer link
        # replaces an older one. Another tab's read never takes it.
        self.landing: Optional[tuple] = None
        # ID.S3 — the event bus (pushed events + the stat-gated tails), and the hook token from the
        # bridge record: it authorises `POST /api/bus` and nothing else.
        from .bus import EventBus
        self.bus = EventBus()
        # 0.0.29 H4 — the hook token follows the bridge record: `hook_token_now` re-reads it whenever
        # the file's identity/size/times change, so a `mokata doctor --fix` rotation ends the old
        # token at once, with no restart and no wait for a request carrying the new one.
        self.hook_sig: Optional[tuple] = None
        self.hook_token = ""
        if not demo:
            self.hook_token_now()
        self.watcher: Optional[Any] = None
        self.self_seqs: set = set()          # P12: store rows this server published itself
        # ID.S3 (Lane ID2) — the embedded terminal (enabled only for a TTY-launched, real-repo
        # window) and the joined session (focus + follow + the default context target).
        from .terminal import TerminalHost, available
        gate = ((False, TERMINAL_NOT_SAMPLE) if demo else
                (False, localize_commands(TERMINAL_NEEDS_TTY, root)) if not terminal else available())
        self.terminals = TerminalHost(root, enabled=gate)
        self.joined: Optional[str] = None
        # 0.0.26 P38 — the one-time code printed to THIS process's own terminal
        # (`ide/approve_codes.py`), offered only to `mokata ide --foreground` at a human TTY and kept
        # in memory only. 0.0.30 TR-1: approvals no longer use it (they take the approval
        # passphrase); workspace trust still does.
        from .approve_codes import NO_TTY, SAMPLE, CodeBook, human_terminal
        self.approve_tty = ((False, SAMPLE) if demo else human_terminal() if approve_here
                            else (False, NO_TTY))
        self.codes = CodeBook()
        # 0.0.26 P32 — every long question is a job of this registry (lanes of its own, never the
        # pool the light routes answer from); background index builds started deep in a module
        # (⌘P symbols, the meaning index) become its jobs too (`jobs.install`).
        from . import jobs as J
        self.jobs = J.JobRegistry()
        J.install(self.jobs)
        self.loop: Optional[asyncio.AbstractEventLoop] = None

    def hook_token_now(self) -> str:
        """The bridge record's token as it is NOW (0.0.29 H4). One `stat` per call; the record is
        re-read only when `(st_dev, st_ino, st_size, st_mtime_ns, st_ctime_ns)` changed — the record is
        replaced (temp + rename) on every write, so a rotation is always seen. The signature is taken
        BEFORE the read, so a write that lands between the two is seen again on the next call. A record
        that is absent, refused or unparseable leaves NO token: the old one is never kept.

        Windows (0.0.29 H-a xplat): `st_ctime` is the file's CREATION time there, so an ACL change, a
        second hard link, or an in-place same-size rewrite with its mtime put back moves nothing in this
        signature. There the record is re-read on EVERY call (`HOOK_SIG_SEES_EVERY_CHANGE`)."""
        from ..errors import RecordRefused
        from .bus import bridge_path, read_bridge
        try:
            st = os.stat(bridge_path(self.root))
            sig: Optional[tuple] = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        except OSError:
            sig = None
        if not HOOK_SIG_SEES_EVERY_CHANGE or sig != self.hook_sig or (sig is None and self.hook_token):
            self.hook_sig = sig
            try:
                bridge = read_bridge(self.root) if sig is not None else None
            except RecordRefused:
                bridge = None
            self.hook_token = bridge["token"] if bridge else ""
        return self.hook_token

    def attach_loop(self) -> None:
        """Bind job events to the event bus, from the server's loop (first request / stream)."""
        if self.loop is not None:
            return
        loop = self.loop = asyncio.get_running_loop()
        bus = self.bus

        def publish(evt: Dict[str, Any]) -> None:
            loop.call_soon_threadsafe(lambda: asyncio.ensure_future(bus.publish(evt)))
        self.jobs.attach(publish)

    def close(self, wait: float = 0.0) -> None:
        from . import jobs as J
        self.pairing.close()             # F1: pairing pages removed; every credential dies here
        self.jobs.close(wait)
        if J.installed() is self.jobs:
            J.install(None)

    def hosts(self):
        return {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}

    def origins(self):
        return {f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}"}


def _fingerprint(root: str) -> str:
    """A cheap "did anything change" token: the snapshot timeline and git's index/HEAD mtimes."""
    from .snapshots import store_dir
    parts = []
    for p in (os.path.join(store_dir(root), "timeline.jsonl"), os.path.join(root, ".git", "index"),
              os.path.join(root, ".git", "HEAD")):
        try:
            st = os.stat(p)
            parts.append(f"{st.st_size}:{st.st_mtime_ns}")
        except OSError:
            parts.append("-")
    return "|".join(parts)


def _approvals_fp(root: str) -> str:
    """P38 — the proposal records' names, sizes and mtimes: changes when one is proposed, decided or
    used. Bounded by approval.MAX_PROPOSALS (plus whatever else sits in the state dir: names only)."""
    from ..approval import PROPOSAL_PREFIX
    from ..tdd_state import state_dir
    try:
        with os.scandir(state_dir(root)) as it:
            parts = sorted(f"{e.name}:{e.stat().st_size}:{e.stat().st_mtime_ns}" for e in it
                           if e.name.startswith(PROPOSAL_PREFIX))
    except OSError:
        return "-"
    return "|".join(parts)


#: 0.0.27 P14 — the run-state records a next-step hint is derived from, by state-file prefix. A
#: CLI `mokata progress test-run` (or review verdict, spec, approval of an approach) writes one of
#: these and emits nothing on the event store; the watcher sees the write and pushes `runstate`.
RUNSTATE_PREFIXES = ("test_runs__", "emitted_spec__", "approved_approach__", "spec_amend__",
                     "pipeline_run__")


def _runstate_fp(root: str) -> Dict[str, str]:
    """P14 — {run id (or "" for the shared progress log): size:mtime} for the run-state records.
    One scandir of the state dir per tick (names + stat only, never a read); {} when unreadable."""
    from ..progress_events import PROGRESS_EVENTS_FILENAME
    from ..tdd_state import state_dir
    out: Dict[str, str] = {}
    try:
        with os.scandir(state_dir(root)) as it:
            for e in it:
                name = e.name
                if name == PROGRESS_EVENTS_FILENAME:
                    key = ""
                else:
                    pre = next((p for p in RUNSTATE_PREFIXES if name.startswith(p)), None)
                    if pre is None or not name.endswith(".json"):
                        continue
                    key = name[len(pre):-len(".json")]
                st = e.stat()
                out[key] = out.get(key, "") + f"{name}:{st.st_size}:{st.st_mtime_ns};"
    except OSError:
        return {}
    return out


def runstate_moved(before: Dict[str, str], now: Dict[str, str]) -> Optional[List[str]]:
    """The runs whose records moved between two `_runstate_fp`s: [] for none, None for "every
    run" (the shared progress log moved — a verdict or finish names its run only inside)."""
    if before == now:
        return []
    if before.get("") != now.get(""):
        return None
    return sorted(k for k in set(before) | set(now) if k and before.get(k) != now.get(k))


def _ensure_watcher(state: AppState) -> None:
    """ONE watcher per server, alive only while a page is attached (B-01: keep the server light)."""
    if state.watcher is None or state.watcher.done():
        state.watcher = asyncio.get_running_loop().create_task(_watch(state))


async def _watch(state: AppState) -> None:
    """The cheap fallback: stat-gated tails of the event store and the snapshot timeline, and the
    review fingerprint. A `stat` per file per tick; a read only when a file moved; no spawn."""
    from .bus import TAIL_SECS, Tails
    tails = None if state.demo else Tails(state.root)
    if tails:
        tails.skip = state.self_seqs
        await asyncio.to_thread(tails.prime)
    fp = await asyncio.to_thread(_fingerprint, state.root)
    afp = None if state.demo else await asyncio.to_thread(_approvals_fp, state.root)
    rfp = None if state.demo else await asyncio.to_thread(_runstate_fp, state.root)
    while True:
        await asyncio.sleep(TAIL_SECS)
        if state.clients <= 0:
            state.watcher = None             # no await between this check and the exit: a page
            return                           # attaching now starts a fresh watcher
        moved = False
        if tails:
            for evt in await asyncio.to_thread(tails.store_events):
                moved = moved or bool(evt.get("path"))
                await state.bus.publish(evt)
            for evt in await asyncio.to_thread(tails.timeline_edits):
                moved = moved or bool(evt.get("path"))
                await state.bus.publish(evt)
        now = await asyncio.to_thread(_fingerprint, state.root)
        if now != fp:
            fp, moved = now, True
            await state.bus.publish({"kind": "changed", "fp": now})
        if not state.demo:
            # P38 — a proposal appeared, was approved / rejected (in a terminal or here) or used:
            # the approval cards update live. A stat of <= MAX_PROPOSALS small files per tick.
            now_afp = await asyncio.to_thread(_approvals_fp, state.root)
            if now_afp != afp:
                afp = now_afp
                await state.bus.publish({"kind": "approval", "fp": afp})
            # P14 — a test run, verdict, spec or finish recorded anywhere (a terminal, an IDE job):
            # the Activity cards re-ask their next step for the runs named.
            now_rfp = await asyncio.to_thread(_runstate_fp, state.root)
            runs = runstate_moved(rfp, now_rfp)
            if runs is None or runs:
                rfp = now_rfp
                await state.bus.publish({"kind": "runstate", "runs": runs or []})
        if moved:
            from .nav import note_change
            note_change(state.root)          # lane S: ⌘P's file/symbol lists follow real change


async def _exit_watch(server: Any) -> None:
    """0.0.26 L2 — the health panel's Windows update asks this server to exit so the detached
    updater can replace mokata's locked files (`ide.health.EXIT`)."""
    from .health import EXIT
    while not server.should_exit:
        await asyncio.sleep(1.0)
        if EXIT.is_set():
            server.should_exit = True


async def _idle_watch(state: AppState, server: Any, idle_secs: float) -> None:
    while not server.should_exit:
        await asyncio.sleep(5)
        if state.clients == 0 and time.time() - state.last_seen > idle_secs:
            server.should_exit = True
