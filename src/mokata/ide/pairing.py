"""The IDE's pairing: one-time nonces, tickets and viewer sessions (`Pairing`), the terminal passphrase budget, and the
pair-page files written under the temp dir.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.

Split out of `ide/server.py` (0.0.32 SPLIT).
"""

from __future__ import annotations

import hashlib
import hmac
import html as _html
import os
import secrets
import threading
import time
from typing import Any, Callable, Dict, List, Optional
from ..claims import TERMINAL_UNLOCK_IDLE_MIN

NONCE_TTL_S = 15 * 60       # a pairing link unused this long is dead (a security bound, not a limit)
NONCE_MAX = 64              # outstanding links; the oldest is dropped
TICKET_TTL_S = 10 * 60
TICKET_MAX = 4096           # outstanding tickets (memory bound); the oldest is dropped
SESSION_MAX = 256           # paired browsers kept; the oldest is dropped (it pairs again)
UNLOCK_IDLE_S = TERMINAL_UNLOCK_IDLE_MIN * 60
PAIR_DIR_PREFIX = "mokata-pair-"


def _digest(value: str) -> str:
    """Credentials are KEYED by their sha256 — a lookup never compares the value itself."""
    return hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()


class Pairing:
    """0.0.30 F1 — every credential of the review window but the control token, in memory only.

    * NONCES (`mint` / `redeem`): single use, popped under the lock, dead after `NONCE_TTL_S`
      unused or at exit, `NONCE_MAX` outstanding (the oldest dropped — with its pairing page). A
      nonce only ever makes a VIEWER session.
    * SESSIONS (`new_session` / `session`): a sid (the HttpOnly cookie) + an API secret (the page
      sends it as `X-Mokata-Session`); both are needed on every `/api/*` read.
    * TICKETS (`ticket` / `take_ticket`): single use, bound to one sid and one exact path + query,
      dead after `TICKET_TTL_S` — for the three loads a page makes by URL.
    * TERMINAL HANDLES (`bind` / `terminal_of`): minted only by the door (the passphrase or a live
      unlock), bound to one sid and one terminal, held by the page in memory; a terminal's handles
      die with it.
    * UNLOCKS (`unlock` / `live` / `touch` / `lock_grant`, 0.0.31 S4): one per session, minted by
      the door after the passphrase; live only for its own HttpOnly cookie, the same passphrase,
      the same door generation, and `UNLOCK_IDLE_S` since the last accepted keystroke.
    `clock` is injected (tests move time; nothing here sleeps)."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        from collections import OrderedDict
        self.clock = clock
        self.lock = threading.Lock()
        self.nonces: "OrderedDict[str, tuple]" = OrderedDict()   # digest -> (targets, born, dir)
        self.sessions: "OrderedDict[str, str]" = OrderedDict()   # sid digest -> secret digest
        self.tickets: "OrderedDict[str, tuple]" = OrderedDict()  # digest -> (sid, path, items, born)
        self.handles: Dict[str, tuple] = {}                      # digest -> (sid, terminal id)
        self.owners: Dict[str, str] = {}                         # terminal id -> sid
        self.grants: Dict[str, Dict[str, Any]] = {}              # sid digest -> the unlock (S4)

    # ------------------------------------------------------------------ nonces
    def mint(self, targets: Dict[str, Any], page_dir: Optional[str] = None) -> str:
        nonce = secrets.token_urlsafe(32)
        dropped = []
        with self.lock:
            self._expire_nonces()
            self.nonces[_digest(nonce)] = (dict(targets), self.clock(), page_dir)
            while len(self.nonces) > NONCE_MAX:
                dropped.append(self.nonces.popitem(last=False)[1][2])
        for d in dropped:
            _remove_page_dir(d)
        return nonce

    def attach_page(self, nonce: str, page_dir: str) -> None:
        with self.lock:
            k = _digest(nonce)
            if k in self.nonces:
                t, born, _old = self.nonces[k]
                self.nonces[k] = (t, born, page_dir)
                return
        _remove_page_dir(page_dir)

    def _expire_nonces(self) -> None:
        now = self.clock()
        for k in [k for k, (_t, born, _d) in self.nonces.items() if now - born >= NONCE_TTL_S]:
            _remove_page_dir(self.nonces.pop(k)[2])

    def redeem(self, nonce: str) -> Optional[Dict[str, Any]]:
        """The nonce's targets, ONCE; None when unknown, used or expired."""
        if not nonce:
            return None
        with self.lock:
            self._expire_nonces()
            got = self.nonces.pop(_digest(nonce), None)
        if got is None:
            return None
        _remove_page_dir(got[2])
        return got[0]

    def peek(self, nonce: str) -> bool:
        """Is this nonce live? (`GET /pair` asks; it never consumes.)"""
        with self.lock:
            self._expire_nonces()
            return bool(nonce) and _digest(nonce) in self.nonces

    # ------------------------------------------------------------------ sessions
    def new_session(self) -> tuple:
        sid, secret = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with self.lock:
            self.sessions[_digest(sid)] = _digest(secret)
            while len(self.sessions) > SESSION_MAX:
                self.grants.pop(self.sessions.popitem(last=False)[0], None)
        return sid, secret

    def known(self, sid: str) -> bool:
        return bool(sid) and _digest(sid) in self.sessions

    def session(self, sid: str, secret: str) -> bool:
        """The cookie's sid AND its API secret (constant-time compare of the digests)."""
        if not sid or not secret:
            return False
        want = self.sessions.get(_digest(sid))
        return want is not None and hmac.compare_digest(want, _digest(secret))

    # ------------------------------------------------------------------ tickets
    def ticket(self, sid: str, path: str, items: List[tuple]) -> str:
        k = secrets.token_urlsafe(32)
        with self.lock:
            self.tickets[_digest(k)] = (_digest(sid), path, list(items), self.clock())
            while len(self.tickets) > TICKET_MAX:
                self.tickets.popitem(last=False)
        return k

    def take_ticket(self, k: str, sid: str, path: str, items: List[tuple]) -> bool:
        if not k or not sid:
            return False
        with self.lock:
            got = self.tickets.pop(_digest(k), None)
        if got is None:
            return False
        owner, bound_path, bound_items, born = got
        return (hmac.compare_digest(owner, _digest(sid)) and bound_path == path
                and bound_items == list(items) and self.clock() - born < TICKET_TTL_S)

    # ------------------------------------------------------------------ the terminal tier
    def own(self, tid: str, sid: str) -> None:
        with self.lock:
            self.owners[tid] = _digest(sid)

    def owner_is(self, tid: str, sid: str) -> bool:
        o = self.owners.get(tid)
        return o is not None and hmac.compare_digest(o, _digest(sid))

    def bind(self, sid: str, tid: str) -> str:
        h = secrets.token_urlsafe(32)
        with self.lock:
            self.handles[_digest(h)] = (_digest(sid), tid)
        return h

    def terminal_of(self, sid: str, handle: str) -> Optional[str]:
        if not sid or not handle:
            return None
        got = self.handles.get(_digest(handle))
        if got is None or not hmac.compare_digest(got[0], _digest(sid)):
            return None
        return got[1]

    def forget_terminal(self, tid: str) -> None:
        with self.lock:
            for k in [k for k, (_s, t) in self.handles.items() if t == tid]:
                del self.handles[k]
            self.owners.pop(tid, None)

    # ------------------------------------------------------------------ the unlock (0.0.31 S4, J3 + J13)
    def unlock(self, sid: str, created_at: Any, generation: int) -> str:
        """A grant for this session, minted only by the door after `verify` said yes: the cookie's
        token (its digest is kept), the passphrase's `created_at`, the door's generation, and
        `last_input` = now. Rules: `claims` TERM-1; design S4 §3c."""
        token = secrets.token_urlsafe(32)
        with self.lock:
            self.grants[_digest(sid)] = {"cookie": _digest(token), "created_at": created_at,
                                         "gen": generation, "last_input": self.clock()}
        return token

    def live(self, sid: str, cookie: str, created_at: Any, ok: bool, generation: int) -> Optional[float]:
        """`relocks_at` when this session's grant is live for THIS cookie, else None — and a dead
        grant is deleted (it never comes back). `ok`/`created_at`: the passphrase's state now."""
        if not sid or not cookie:
            return None
        k = _digest(sid)
        with self.lock:
            g = self.grants.get(k)
            if g is None:
                return None
            if not hmac.compare_digest(g["cookie"], _digest(cookie)):
                return None                              # another cookie: refused, the grant kept
            alive = (k in self.sessions and ok and g["created_at"] == created_at
                     and g["gen"] == generation
                     and self.clock() - g["last_input"] < UNLOCK_IDLE_S)
            if not alive:
                del self.grants[k]
                return None
            return g["last_input"] + UNLOCK_IDLE_S

    def touch(self, sid: str, grant_cookie: str) -> Optional[float]:
        """An accepted keystroke: `last_input` = now, only if the same grant is still there."""
        k = _digest(sid)
        with self.lock:
            g = self.grants.get(k)
            if g is None or not hmac.compare_digest(g["cookie"], _digest(grant_cookie or "")):
                return None
            g["last_input"] = self.clock()
            return g["last_input"] + UNLOCK_IDLE_S

    def lock_grant(self, sid: str) -> None:
        with self.lock:
            self.grants.pop(_digest(sid), None)

    def close(self) -> None:
        """At exit: every pairing page goes; every credential dies with the process."""
        with self.lock:
            dirs = [d for (_t, _b, d) in self.nonces.values()]
            self.nonces.clear()
            self.tickets.clear()
            self.handles.clear()
            self.sessions.clear()
            self.grants.clear()
        for d in dirs:
            _remove_page_dir(d)


def _remove_page_dir(d: Optional[str]) -> None:
    """A pairing page's own private dir (`mokata-pair-*` under the per-user temp dir), and nothing
    else: the name is checked before anything is removed."""
    if not d or not os.path.basename(d).startswith(PAIR_DIR_PREFIX):
        return
    import shutil
    shutil.rmtree(d, ignore_errors=True)


def sweep_pair_pages(tmp: Optional[str] = None, now: Optional[float] = None) -> int:
    """At start: pairing pages a killed server left behind (their nonces died with it — inert) and
    older than `NONCE_TTL_S` are removed. Only OUR `mokata-pair-*` dirs (owned by this account)."""
    import tempfile
    tmp = tmp or tempfile.gettempdir()
    now = time.time() if now is None else now
    n = 0
    try:
        with os.scandir(tmp) as it:
            entries = [e for e in it if e.name.startswith(PAIR_DIR_PREFIX)]
    except OSError:
        return 0
    for e in entries:
        try:
            st = e.stat(follow_symlinks=False)
            if not e.is_dir(follow_symlinks=False) or now - st.st_mtime < NONCE_TTL_S:
                continue
            uid = getattr(os, "getuid", None)       # POSIX only; Windows: the per-user temp dir
            if uid is not None and st.st_uid != uid():
                continue
        except OSError:
            continue
        _remove_page_dir(e.path)
        n += 1
    return n


def write_pair_page(port: int, nonce: str) -> tuple:
    """0.0.30 F1 — the owner-only pairing PAGE: a fresh `mkdtemp` (0700, the per-user temp dir —
    no TCC-protected folder, no dot-directory) holding one file born private (0600 / one-entry DACL)
    under a random name unrelated to the nonce. The page is a form that POSTs the nonce — a form
    navigation, never `fetch`. Returns `(dir, file:// URI)`; the URI is what the browser launcher's
    argv carries: a temp path, no secret."""
    import tempfile
    from pathlib import Path
    from ..atomicfile import atomic_write_text
    d = tempfile.mkdtemp(prefix=PAIR_DIR_PREFIX)
    name = secrets.token_hex(8) + ".html"
    atomic_write_text(os.path.join(d, name), pair_file_html(port, nonce), private=True)
    return d, Path(os.path.join(d, name)).as_uri()


def pair_file_html(port: int, nonce: str) -> str:
    """The `file://` pairing page: it submits itself (a top-level form POST, so the session cookie
    is a first-party one); the button is there when script is off."""
    n = _html.escape(nonce, quote=True)
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"referrer\" content=\"no-referrer\">"
            "<title>mokata ide — pairing</title></head><body><main>"
            "<h1>Opening the review window</h1>"
            f"<form id=\"pair\" method=\"post\" action=\"http://127.0.0.1:{int(port)}/pair\">"
            f"<input type=\"hidden\" name=\"n\" value=\"{n}\">"
            "<button type=\"submit\" autofocus>Open the review window</button></form>"
            "<p>This page works once.</p></main>"
            "<script>document.getElementById('pair').submit();</script></body></html>")


def pair_confirm_html(nonce: str) -> str:
    """`GET /pair?n=` — a printed link never consumes on GET (a preview or prefetch cannot burn it):
    one real button, focused on load, POSTs it."""
    n = _html.escape(nonce, quote=True)
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<title>mokata ide — open the review window</title></head><body><main>"
            "<h1>Open the review window</h1>"
            "<p>This one-time link pairs this browser with mokata ide. It works once.</p>"
            "<form method=\"post\" action=\"/pair\">"
            f"<input type=\"hidden\" name=\"n\" value=\"{n}\">"
            "<button type=\"submit\" autofocus>Open the review window</button></form>"
            "</main></body></html>")


PAIR_DEAD = ("this pairing link was already used, has expired, or is not for this window — run "
             "`mokata ide` again")


def pair_dead_html() -> str:
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<title>mokata ide — link not valid</title></head><body><main>"
            f"<h1>Not paired</h1><p role=\"alert\">{_html.escape(PAIR_DEAD)}.</p>"
            "</main></body></html>")


def paired_html(secret: str, target: str) -> str:
    """`POST /pair`'s answer: the API secret in a `<meta>` (attribute-escaped) and `/pair.js`,
    which stores it (localStorage: its origin includes the port) and replaces this entry in
    history with the target. Served no-store, no-referrer, never framed."""
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<meta name=\"mokata-session\" content=\"{_html.escape(secret, quote=True)}\">"
            f"<meta name=\"mokata-target\" content=\"{_html.escape(target, quote=True)}\">"
            "<title>mokata ide — paired</title><script src=\"/pair.js\"></script></head>"
            "<body><main><h1>Paired</h1><p>Opening the review window…</p></main></body></html>")


class PassphraseBudget:
    """0.0.30 F round 2 (D25) — the IDE's budget of texts it may hand to B's passphrase check.

    A try is TAKEN (atomically) before B is asked, so concurrent requests can never together pass
    more than `tries` texts; it is GIVEN BACK only when B was not asked the text (already locked, no
    passphrase) or said no passphrase is set; a right answer RESTORES the budget (B resets its own
    count then too). Nothing time-based restores it, and no session or pairing has its own."""

    def __init__(self, tries: int):
        self.tries = tries
        self.used = 0
        #: 0.0.31 S4 — bumped each time the budget is spent: every terminal unlock minted before it
        #: is dead for good (a later right answer restores the budget, never an old unlock).
        self.generation = 0
        self._lock = threading.Lock()

    def spent(self) -> bool:
        with self._lock:
            return self.used >= self.tries

    def take(self) -> bool:
        with self._lock:
            if self.used >= self.tries:
                return False
            self.used += 1
            if self.used >= self.tries:
                self.generation += 1
            return True

    def give_back(self) -> None:
        with self._lock:
            self.used = max(0, self.used - 1)

    def restore(self) -> None:
        with self._lock:
            self.used = 0
