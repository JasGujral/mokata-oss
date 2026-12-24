"""The `mokata ide` server — localhost-only, paired, writes only on a confirmed click (0.0.22 E2; ADR doc 85 §1b).

GUARDS, every one tested (doc 109 §6 — designed from px0's failures):
  * LOOPBACK ONLY. It binds 127.0.0.1; there is no option to bind anything else.
  * PAIRED, three credentials, never one (0.0.30 F1, `IDE-PAIR-TOKEN-IN-ARGV`, doc 114 IE-1):
    the CONTROL token lives only in the record and opens only `/api/ping|focus|open|pair-link`
    (header `X-Mokata-Token`); a single-use pairing NONCE (15 min) reaches the browser through an
    owner-only `file://` page or a link printed to a person's terminal, and `POST /pair` swaps it
    for a SESSION: an HttpOnly cookie id scoped to this port plus an API secret the page sends as
    `X-Mokata-Session`. A session is a VIEWER; the terminal is unlocked by the approval
    passphrase (`claims` TERM-1), and the handle it returns lives in the page's memory. Every
    compare is constant time.
  * HOST CHECKED on every request (DNS rebinding): only `127.0.0.1:<port>` / `localhost:<port>`.
  * ORIGIN CHECKED on every non-GET: a page on another origin cannot drive it.
  * CONTAINED. Every path it reads goes through `snapshots.rel_path` (realpath inside the repo).
  * WRITES ONLY ON A CONFIRMED CLICK (0.0.30 A). Each `kind="action"` route is listed with what it can
    do in `claims.IDE_WRITE_CATEGORIES`, and the window's About text is rendered from that list; no route
    writes a source file (the semantic index lives under `.mokata/`). The network calls are the ones the
    user asks for: a PR fetch, the update check, and (0.0.23 C2) the one-time embeddings-model fetch
    behind the Meaning column's fetch button — meaning search otherwise loads its model offline.

LIFETIME. Started from a terminal it lives as long as its command (`--foreground`). Started from a
Claude session (`/mokata:review-window`) it is a child that exits after `IDLE_SECS` with no page attached —
never a daemon that outlives its use. Its record (port, pid, control token) is `temp_local/ide/server.json`,
removed on exit, so a second `/mokata:review-window` finds it and RE-FOCUSES it instead of starting another.
"""

from __future__ import annotations
from ..swallow import swallowed

import asyncio
import hmac
import json
import os
import secrets
import time
from typing import Any, Callable, Dict, List, Optional
from ..errors import MokataError
# Imported here, in the main thread, before the server can take a request - not left to the first
# handler that needs one. Each of these packages' `__init__` imports its own submodules, and every
# handler runs on a worker thread: CPython takes a module's lock BEFORE it imports the parent, so a
# thread importing `events.schema` while another imports `events` is a lock cycle the importer
# breaks by raising `_DeadlockError` - a 500 on the first requests after start (0.0.28 D, the Linux
# Firefox full-suite red). The set is derived: `tests/test_ide_import_lock_inversion.py`.
from .. import engine as _engine, events as _events, mcp as _mcp  # noqa: F401
from .. import execmode as _execmode  # noqa: F401 — 0.0.30 F: IDE-IMPORT-LOCK-EXECMODE
from ..knowledge.query import BUDGET_DEFAULT, BUDGET_FULL
from .bus import HOOK_HEADER
from .gate_door import GATE_PATH as _GATE_PATH
from .routes import TICKET_PATHS as TICKET_ROUTES
from .appstate import AppState, TERM_TRIES, _ensure_watcher
from .pairing import UNLOCK_IDLE_S, pair_confirm_html, pair_dead_html, paired_html
from .web import (
    CLIENT_HEADER,
    FRAME_SCRIPTS,
    LANDING_COOKIE,
    MAX_SYNC_MS,
    PAGE_COMMANDS,
    POLL_SECS,
    RENDER_VENDOR_FILES,
    REQUEST_HEADER,
    ROUTE_TERMINAL,
    SESSION_HEADER,
    STATIC_DIR,
    STATIC_FILES,
    TERMINAL_DOOR,
    TERMINAL_HEADER,
    TICKET_PARAM,
    TOKEN_HEADER,
    UNLOCK_PATH,
    VENDOR_FILES,
    _NoSniff,
    _TYPES,
    _num,
    _query_items,
    feature_assets,
    frame_csp,
    render_index,
)
from . import appstate, pairing, paging, web

def _targets_of(body: Dict[str, Any]) -> Dict[str, Any]:
    """A pair-link request's targets, typed and bounded (anything else is dropped)."""
    out: Dict[str, Any] = {}
    for k, cap in (("focus", 200), ("screen", 64), ("open", 4096)):
        v = body.get(k)
        if isinstance(v, str) and v:
            out[k] = v[:cap]
    for k in ("line", "col"):
        v = body.get(k)
        if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 10_000_000:
            out[k] = v
    return out


def build_app(state: AppState, features: Optional[List[Any]] = None):
    """The Starlette app. Imported lazily so the core never needs the `[ide]` deps. `features`
    defaults to every module under `ide/features/` (a test passes its own)."""
    from starlette.applications import Starlette
    from starlette.requests import Request
    from starlette.responses import (HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse,
                                     Response)
    from starlette.middleware import Middleware
    from starlette.routing import Route
    from sse_starlette.sse import EventSourceResponse

    def _control_ok(request: Request) -> bool:
        """The record's control token, as the header only — never a cookie, never a query."""
        got = request.headers.get(TOKEN_HEADER, "")
        return bool(got) and hmac.compare_digest(got.encode(), state.control.encode())

    def _sid(request: Request) -> str:
        """The cookie's sid when it names a live session ("" otherwise)."""
        sid = request.cookies.get(state.cookie) or ""
        return sid if state.pairing.known(sid) else ""

    def _no_store(resp: Response) -> Response:
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["X-Frame-Options"] = "DENY"
        return resp

    def _hook_authed(request: Request) -> bool:
        """ID.S3 — an observe-only hook: its own token, and NO Origin (a browser always sends
        one on a POST, so no page — ours or another site's — can use this door). 0.0.29 H4: the token
        is the bridge record's CURRENT one (one `stat` per hook request, `AppState.hook_token_now`)."""
        got = request.headers.get(HOOK_HEADER, "")
        if not got or request.headers.get("origin") is not None or state.demo:
            return False
        token = state.hook_token_now()
        return bool(token and hmac.compare_digest(got.encode(), token.encode()))

    def _grant_now(request: Request, sid: str) -> Optional[float]:
        """0.0.31 S4 — this session's unlock, judged NOW (a thread: B's file is read): `relocks_at`
        when live, else None. Never cached; a dead grant is deleted (`Pairing.live`)."""
        from ..human_acts import passphrase_check
        cookie = request.cookies.get(state.unlock_cookie) or ""
        if not sid or not cookie:
            return None
        pc = passphrase_check(None, route=ROUTE_TERMINAL, root=state.root)
        return state.pairing.live(sid, cookie, pc.created_at,
                                  bool(pc.set and not pc.locked_until),
                                  state.passphrase_door.generation)

    def guard(handler, *, auth: bool = True, hook: bool = False, control: bool = False,
              ticket: bool = False, tier: str = "viewer", door: bool = False, pair: bool = False,
              kind: str = ""):
        """0.0.30 F1 — the doors, in order: Host; the hook door (`hook`); Origin on a non-GET (the
        pairing POST admits `null` or none: the nonce is its credential); then the credential:
        the control token on a `control` route, else the session — the cookie for a page or a
        static file, the cookie AND the API secret (or, on a `ticket` route, the cookie and a
        ticket for this exact URL) for `/api/*`; and on a `tier="human"` route a live terminal
        handle for this session (the `door` route instead checks the passphrase itself)."""
        async def wrapped(request: Request):
            if request.headers.get("host", "") not in state.hosts():
                return PlainTextResponse("refused: unexpected Host (mokata ide is localhost-only)",
                                         status_code=403)
            if hook and request.method == "POST" and _hook_authed(request):
                state.last_seen = time.time()
                return await handler(request)
            by_control = control and _control_ok(request)
            if request.method != "GET":
                origin = request.headers.get("origin")
                if pair:
                    if origin is not None and origin != "null" and origin not in state.origins():
                        return PlainTextResponse("refused: cross-origin request", status_code=403)
                elif origin is not None and origin not in state.origins():
                    return PlainTextResponse("refused: cross-origin request", status_code=403)
                elif origin is None and not by_control:
                    return PlainTextResponse("refused: no Origin", status_code=403)
            sid = ""
            if auth and not by_control:
                sid = _sid(request)
                if not sid:
                    return PlainTextResponse("not paired — run `mokata ide` in your terminal",
                                             status_code=401)
                if request.url.path.startswith("/api/") and not state.pairing.session(
                        sid, request.headers.get(SESSION_HEADER, "")):
                    if not (ticket and state.pairing.take_ticket(
                            request.query_params.get(TICKET_PARAM, ""), sid, request.url.path,
                            _query_items(request.url.query))):
                        return PlainTextResponse("not paired — run `mokata ide` in your terminal",
                                                 status_code=401)
            request.state.sid = sid
            if tier == "human" and not door:
                tid = state.pairing.terminal_of(sid, request.headers.get(TERMINAL_HEADER, ""))
                if tid is None or (kind == "action" and await asyncio.to_thread(
                        _grant_now, request, sid) is None):
                    # S4: a human-tier ACTION (input, resize, close) needs the handle AND a live
                    # unlock; the stream (`out`) needs the handle only — a locked program runs on.
                    return JSONResponse({"error": "TerminalLocked",
                                         "note": "the terminal is locked — type your approval "
                                                 "passphrase"}, status_code=403)
                request.state.terminal = tid
            state.last_seen = time.time()
            # 0.0.28 D — the request's own token: a job started while serving it is wanted by THIS
            # request (a superseded one leaves only its own want). Set for this request's task only.
            from . import jobs as J
            mark = J.REQUEST.set((request.headers.get(REQUEST_HEADER) or "")[:64])
            try:
                return await handler(request)
            finally:
                J.REQUEST.reset(mark)
        return wrapped

    async def pair_get(request: Request):
        """`GET /pair?n=` — a printed link. It NEVER consumes the nonce (a link preview or a
        prefetch cannot burn it): it renders one button that POSTs it."""
        n = request.query_params.get("n", "")
        if not state.pairing.peek(n):
            return _no_store(HTMLResponse(pair_dead_html(), status_code=401))
        return _no_store(HTMLResponse(pair_confirm_html(n)))

    async def pair_post(request: Request):
        """`POST /pair` (a form navigation from the pairing page or the confirm page; Origin
        `null`, absent or ours) — the nonce, popped under the lock, makes a VIEWER session: a new
        sid in the port's HttpOnly cookie and an API secret in the answer's `<meta>`."""
        from urllib.parse import parse_qs, quote
        from .bus import read_body
        raw = await read_body(request, 4096)
        try:
            n = (parse_qs((raw or b"").decode("ascii"), keep_blank_values=True).get("n") or [""])[0]
        except (UnicodeDecodeError, ValueError):
            n = ""
        targets = state.pairing.redeem(n)
        if targets is None:
            return _no_store(HTMLResponse(pair_dead_html(), status_code=401))
        focus = targets.get("focus")
        if focus:
            state.focus, state.focus_version = focus, state.focus_version + 1
        land = None
        screen = targets.get("screen")
        if screen:
            from .workspace import MODES_RE
            if MODES_RE.match(screen):
                land = secrets.token_urlsafe(18)
                state.landing = (land, screen)
        # 0.0.27 P11 — `mokata ide path:line:col`: the launcher's target rides the nonce and is
        # contained again here (the nonce is proof of who asked, not of what the path is).
        where = "/"
        opened = targets.get("open")
        if opened:
            from .nav import PathRefused, contained_rel
            try:
                where = (f"/?open={quote(contained_rel(state.root, opened), safe='/')}"
                         f"&line={_num(targets.get('line'), 1)}&col={_num(targets.get('col'), 0)}")
            except PathRefused:
                where = "/"
        sid, secret = state.pairing.new_session()
        resp = _no_store(HTMLResponse(paired_html(secret, where)))
        resp.set_cookie(state.cookie, sid, httponly=True, samesite="strict", path="/")
        if land:
            resp.set_cookie(LANDING_COOKIE, land, httponly=True, samesite="strict", path="/")
        return resp

    async def pair_link(request: Request):
        """`POST /api/pair-link` (CONTROL) — a fresh nonce bound to its targets, as an owner-only
        `file://` page (`file: true`, what a browser launcher opens) or an http link (what a
        person's terminal is shown). Always a VIEWER link. The control token ONLY: a page's session
        never mints links (nor writes pairing pages to disk)."""
        if not _control_ok(request):
            return PlainTextResponse("refused: the control token mints pairing links",
                                     status_code=401)
        b = await _body(request)
        targets = _targets_of(b)
        nonce = state.pairing.mint(targets)
        if b.get("file") is True:
            d, uri = await asyncio.to_thread(pairing.write_pair_page, state.port, nonce)
            state.pairing.attach_page(nonce, d)
            return _no_store(JSONResponse({"link": uri, "file": True}))
        return _no_store(JSONResponse({"link": f"http://127.0.0.1:{state.port}/pair?n={nonce}",
                                       "file": False}))

    async def ticket_mint(request: Request):
        """`POST /api/ticket {path}` (session) — one single-use ticket for one of the three URL
        loads, bound to that exact path + query and this session."""
        from urllib.parse import urlsplit
        b = await _body(request)
        raw = b.get("path")
        if not isinstance(raw, str) or len(raw) > 8192:
            return JSONResponse({"error": "BadRequest", "note": "give the URL path to load"},
                                status_code=400)
        u = urlsplit(raw)
        if u.scheme or u.netloc or u.path not in TICKET_ROUTES:
            return JSONResponse({"error": "BadRequest", "note": "a ticket is only for "
                                 + ", ".join(TICKET_ROUTES)}, status_code=400)
        k = state.pairing.ticket(request.state.sid, u.path, _query_items(u.query))
        return _no_store(JSONResponse({"ticket": k}))

    assets = feature_assets()

    async def index(request: Request):
        with open(os.path.join(STATIC_DIR, "index.html"), encoding="utf-8", newline="") as fh:
            html = fh.read()
        return _served(render_index(html, assets).encode("utf-8"), "index.html")

    async def feature_static(request: Request):
        name = request.path_params["name"]
        if name not in assets["scripts"] and name not in assets["styles"]:
            return PlainTextResponse("not found", status_code=404)
        with open(os.path.join(web.FEATURES_DIR, name), "rb") as fh:
            return _served(fh.read(), name)

    async def module_static(request: Request):
        name = request.path_params["name"]
        if name not in assets["modules"]:
            return PlainTextResponse("not found", status_code=404)
        with open(os.path.join(web.MODULES_DIR, name), "rb") as fh:
            return _served(fh.read(), name)

    async def static(request: Request):
        name = request.path_params["name"]
        if name not in STATIC_FILES:
            return PlainTextResponse("not found", status_code=404)
        return _static(name)

    async def vendor(request: Request):
        name = request.path_params["name"]
        if name not in VENDOR_FILES and name not in RENDER_VENDOR_FILES:
            return PlainTextResponse("not found", status_code=404)
        return _static("vendor/" + name)

    def _static(name: str) -> Response:
        with open(os.path.join(STATIC_DIR, *name.split("/")), "rb") as fh:
            return _served(fh.read(), name)

    def _served(body: bytes, name: str) -> Response:
        if name == "mermaid-frame.html":
            return Response(body, media_type=_TYPES[".html"],
                            headers={"Cache-Control": "no-store", "Content-Security-Policy":
                                     frame_csp(state.port), "X-Frame-Options": "SAMEORIGIN"})
        return Response(body, media_type=_TYPES.get(os.path.splitext(name)[1], "text/plain"),
                        headers={"Cache-Control": "no-store",
                                 "Content-Security-Policy": "default-src 'self'; "
                                 "img-src 'self' data:; style-src 'self'; script-src 'self'; "
                                 "frame-ancestors 'none'",
                                 "X-Frame-Options": "DENY"})

    def _json(fn, job: Optional[str] = None,
              job_label: Optional[Callable[[Request], str]] = None):
        """A JSON read route. LIGHT by default (asyncio's pool). A `job` route's handler VALIDATES
        the request (a bad one is a 400 at once) and returns the work, which runs as a job of that
        kind (see the section note): the result, or 202 with the job's handle."""
        async def handler(request: Request):
            from .nav import PathRefused
            try:
                if job is None:
                    return JSONResponse(await asyncio.to_thread(fn, request))
                work = fn(request)
                done, out = await run_job(request, job, _args(request), work,
                                          job_label(request) if job_label else job)
                return JSONResponse(out) if done else out
            except (PathRefused, web.BadRequest) as exc:
                return JSONResponse({"error": type(exc).__name__, "note": str(exc)},
                                    status_code=400)
            except MokataError as exc:
                return web.refused(state.root, exc)
            except Exception as exc:  # noqa: BLE001 — a bug: 500, traceback logged (`crashed`)
                swallowed()
                return web.crashed(request.url.path, exc)
        return handler

    def _args(request: Request) -> Dict[str, Any]:
        """A job's question: the route's parameters (identical questions are one job)."""
        return {k: v for k, v in sorted(request.query_params.multi_items())
                if k not in ("sync_ms", "job")}

    async def run_job(request: Request, kind: str, args: Dict[str, Any],
                      work: Callable[[], Any], label: str, scope: str = "",
                      sync_ms: Any = None, job_id: Any = None, as_handle: bool = False) -> Any:
        """(True, result) when the job is done inside the sync window, else (False, a 202
        Response with the job's handle and any partial answer). A failed job re-raises its error
        here, so the route answers it as it always did (400 / 409 / 500). `sync_ms` (the query
        parameter, or a POST body's field) sets the window; 0 = answer the handle at once. `job`
        (likewise) names the job a page waited for: its finished answer comes back at once."""
        from . import jobs as J
        state.attach_loop()
        client = request.headers.get(CLIENT_HEADER) or None
        question = {"route": request.url.path, **args}
        want = request.query_params.get("job") if job_id is None else job_id
        kept = state.jobs.answer(want, kind, question) if isinstance(want, str) and want else None
        if kept is not None:                 # the page that waited for it fetches its answer
            return True, kept.result
        j = state.jobs.start(kind, question, work, label=label,
                             scope=scope or os.path.basename(state.root), client=client)
        raw = request.query_params.get("sync_ms", "") if sync_ms is None else sync_ms
        try:
            wait = max(0, min(MAX_SYNC_MS, int(raw))) / 1000
        except (TypeError, ValueError):
            wait = J.SYNC_WINDOW_S
        if wait == 0:
            return False, (handle(j) if as_handle else JSONResponse(handle(j), status_code=202))
        if not j.finished.is_set() and wait > 0:
            loop = asyncio.get_running_loop()
            woke = loop.create_future()
            def _wake() -> None:
                try:
                    loop.call_soon_threadsafe(lambda: woke.done() or woke.set_result(None))
                except RuntimeError:
                    pass        # INT-2a: the waiter's loop already closed (it answered and left)
            state.jobs.on_finish(j, _wake)
            await asyncio.wait({woke}, timeout=wait)
        if j.state == J.DONE:
            return True, j.result
        if j.state == J.FAILED and j.exc is not None:
            raise j.exc
        return False, (handle(j) if as_handle else JSONResponse(handle(j), status_code=202))

    def handle(j: Any) -> Dict[str, Any]:
        """What a page needs to follow a job it asked for."""
        snap = j.snapshot()
        return {"job": j.id, "kind": j.kind, "label": j.label, "state": j.state,
                "done": snap["done"], "total": snap["total"], "unit": snap["unit"],
                "note": snap["note"], "error": snap["error"], "elapsed": snap["elapsed"],
                "partial_ref": snap["partial_ref"], "partial": j.partial}

    def impact(request: Request) -> Dict[str, Any]:
        """0.0.26 O7 — `budget=full` (one named symbol) re-walks a blast radius the default bound
        cut, under its own hard ceiling; anything else about `budget` is refused up front."""
        budget = q(request, "budget") or BUDGET_DEFAULT
        names = [n for n in (q(request, "symbols") or "").split(",")[:40] if n.strip()] or None
        if budget not in (BUDGET_DEFAULT, BUDGET_FULL):
            raise web.BadRequest(f"budget must be '{BUDGET_DEFAULT}' or '{BUDGET_FULL}'")
        if budget == BUDGET_FULL and (not names or len(names) != 1):
            raise web.BadRequest("the full blast-radius budget is asked for one named symbol at a time")
        path, lines = q(request, "path"), q(request, "lines")
        return lambda: state.source.impact(path, lines, names, budget)

    def _impact_label(request: Request) -> str:
        if q(request, "budget") == BUDGET_FULL:
            return f"full blast radius · {q(request, 'symbols')[:80]}"
        return f"impact · {q(request, 'path')[:120]}"

    def _graph_label(request: Request) -> str:
        to = f" → {q(request, 'to')[:60]}" if q(request, "view") == "path" else ""
        pg = q(request, "page")
        more = f" · page {pg[:6]}" if pg and pg != "1" else ""
        return f"graph {q(request, 'view') or 'ripple'} · {q(request, 'symbol')[:80]}{to}{more}"

    q = lambda r, k: r.query_params.get(k, "")  # noqa: E731

    async def focus(request: Request):
        body = await request.json()
        sid = body.get("session") if isinstance(body, dict) else None
        state.focus = sid if isinstance(sid, str) and sid else None
        state.focus_version += 1
        await state.bus.publish({"kind": "focus", "focus": state.focus})
        return JSONResponse({"focus": state.focus})

    async def bus_post(request: Request):
        """ID.S3 — events IN. A neutral event or a Claude Code hook payload (the adapter maps it).
        Always answers 2xx with an EMPTY body to a well-formed post — for a Claude Code http hook
        that is "success, no decision" — so an observe-only hook can never steer the session."""
        from .bus import normalise, read_body
        raw = await read_body(request)
        if raw is None:
            return Response(status_code=204)      # oversized: dropped (the timeline tail has it)
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else None
        except (ValueError, UnicodeDecodeError):
            return PlainTextResponse("not JSON", status_code=400)
        evt = await asyncio.to_thread(normalise, payload, state.root) if not state.demo else None
        if evt:
            if evt.get("path"):
                from .nav import note_change
                note_change(state.root)      # lane S: ⌘P re-reads what moved, at its next ask
            if evt.get("kind") == "tool" and evt.get("session"):
                # 0.0.27 P12 ruling — a tool call is DURABLE: stored as a `tool_call` row (name
                # only) so history after a reload equals the live view; pushed at once with its
                # seq, and the tail skips that row (`self_seqs`).
                seq = await asyncio.to_thread(_store_tool, state.root, evt)
                if seq is not None:
                    evt["seq"] = seq
                    state.self_seqs.add(seq)
                else:
                    evt["durable"] = False
            await state.bus.publish(evt)
        return Response(status_code=204)

    # 0.0.25 ID3 — the session browser / needs-you (the bus ring is copied ON the loop, then read
    # in a thread), and `ide_open`'s door: open a file:line and/or focus a session in the page.
    async def sessions_browser(request: Request):
        ring = state.bus.recent()
        # 0.0.32 H7b (ST-6): one page per answer; a bad offset/limit is a 400 from inside `_json`.
        return await _json(lambda r: state.source.browser(ring, *paging.args(r, q)))(request)

    async def open_in_page(request: Request):
        """ID3 `ide_open` — a UI round trip, never a write: the path is contained here (again — the
        MCP side contained it too), then published as an `open` event every page follows. Answers
        how many pages were attached, so the caller can say "nobody is looking" honestly."""
        from .nav import PathRefused, contained_rel
        b = await _body(request)
        path, sid = b.get("path"), b.get("session")
        try:
            line = max(1, min(10_000_000, int(b.get("line") or 1)))
        except (TypeError, ValueError):
            line = 1
        try:
            col = max(0, min(10_000_000, int(b.get("col") or 0)))
        except (TypeError, ValueError):
            col = 0
        out: Dict[str, Any] = {"pages": state.clients, "demo": state.demo}
        if isinstance(sid, str) and sid:
            state.focus, state.focus_version = sid[:200], state.focus_version + 1
            await state.bus.publish({"kind": "focus", "focus": state.focus})
            out["focus"] = state.focus
        if isinstance(path, str) and path:
            try:
                rel = await asyncio.to_thread(contained_rel, state.root, path)
            except PathRefused as exc:
                return JSONResponse({"error": "PathRefused", "note": str(exc)}, status_code=400)
            await state.bus.publish({"kind": "open", "path": rel, "line": line, "col": col,
                                     "session": state.focus or ""})
            out.update(path=rel, line=line)
            if col:
                out["col"] = col
        if "path" not in out and "focus" not in out:
            return JSONResponse({"error": "BadRequest", "note": "give a path and/or a session"},
                                status_code=400)
        return JSONResponse(out)

    async def gate_post(request: Request):
        """U8 — a PreToolUse http hook's verdict (`ide/gate_door.py`; opt-in `--http-gates`)."""
        from .bus import read_body
        from .gate_door import decide
        raw = await read_body(request)
        status, body = (400, {"error": "payload too large"}) if raw is None else \
            await asyncio.to_thread(decide, raw)
        return Response(status_code=status) if body is None else JSONResponse(body,
                                                                              status_code=status)

    async def pr(request: Request):
        body = await request.json()
        url = body.get("url", "") if isinstance(body, dict) else ""
        ws = body.get("ws", "") if isinstance(body, dict) else ""
        if not isinstance(ws, str) or ws not in ("", "show", "ignore"):
            return JSONResponse({"error": "BadRequest", "note": "ws must be 'ignore' or 'show'"},
                                status_code=400)
        return JSONResponse(await asyncio.to_thread(
            lambda: ws_view(ws, state.source.pr(url))))

    def ws_view(ws: str, facts: Dict[str, Any]) -> Dict[str, Any]:
        """0.0.27 P5 — every diff route's `ws`: "ignore" shows whitespace-only line changes as
        context and SAYS how many (`ws_hidden`); anything else but "show" is a 400."""
        from . import diffview as DV
        try:
            return DV.apply_ws(facts, ws)
        except ValueError as exc:
            raise web.BadRequest(str(exc)) from None

    async def quick(request: Request):
        body = await request.json()
        body = body if isinstance(body, dict) else {}
        q_ = body.get("q") if isinstance(body.get("q"), str) else ""
        changed = body.get("changed") if isinstance(body.get("changed"), list) else []
        try:
            return JSONResponse(await asyncio.to_thread(state.source.quick, q_[:200],
                                                        [c for c in changed[:5000]
                                                         if isinstance(c, str)]))
        except MokataError as exc:
            return web.refused(state.root, exc)
        except Exception as exc:  # noqa: BLE001 — a bug: 500, traceback logged
            swallowed()
            return web.crashed(request.url.path, exc)

    async def query(request: Request):
        """The structural answer as the EXACT bytes `mokata query --json` prints (C1)."""
        from ..knowledge.query import QUERY_KINDS
        kind, target = q(request, "kind"), q(request, "target")
        if kind not in QUERY_KINDS or not target:
            return JSONResponse({"error": "BadQuery",
                                 "note": f"kind must be one of {list(QUERY_KINDS)}, with a target"},
                                status_code=400)
        try:
            depth = max(1, min(6, int(q(request, "depth") or 2)))
        except ValueError:
            depth = 2
        tgt = target[:300]
        try:
            done, body = await run_job(request, "graph.query", _args(request),
                                       lambda: state.source.query(kind, tgt, depth),
                                       f"{kind} · {tgt[:80]}")
        except MokataError as exc:   # e.g. a broken manifest — the repo's state, said as such
            return web.refused(state.root, exc)
        except Exception as exc:  # noqa: BLE001 — a bug: 500 + logged (was a 409)
            swallowed()
            return web.crashed(request.url.path, exc)
        if not done:
            return body
        return Response(body.encode("utf-8"), media_type="application/json")

    async def _body(request: Request) -> Dict[str, Any]:
        try:
            b = await request.json()
        except ValueError:
            return {}
        return b if isinstance(b, dict) else {}

    def _only(b: Dict[str, Any]):
        only = b.get("only")
        return [p for p in only[:5000] if isinstance(p, str)] if isinstance(only, list) else None

    # 0.0.25 — the health panel: highlight missing / degraded / out of sync; force a re-sync of
    # what is derived; update mokata on the human's click (`update.py`'s plan and executor).
    def _health_layer():
        from . import nav
        return None if state.demo else nav._layer(state.root)

    def health_rows(request: Request) -> Callable[[], Dict[str, Any]]:
        from . import health
        full = q(request, "full") == "1"
        return lambda: health.health(state.root, _health_layer, demo=state.demo, full=full,
                                     jobs=state.jobs)

    async def health_route(request: Request):
        """INT-2a — `/api/health` ALWAYS answers 200 with what is known now. The checks run as the
        `health.check` job (same kind, same join-the-running-one rule as before); when they finish
        inside the sync window the answer is the full rows, and when they do not (a loaded box, a
        cold graph, `sync_ms=0`) the answer is the CHECKING shape — every row group `checking…`,
        the counts honest about being unknown — with the job's handle in `pending`. The page
        follows `pending` and re-asks with `job=<id>` for the finished rows. Never a bare 202 job
        handle: a health probe that sometimes answers a different shape is the flake P33/P35/P38/
        P39 kept hitting, and a health view must never be blank because the box is busy."""
        from . import health
        try:
            work = health_rows(request)
            full = q(request, "full") == "1"
            done, out = await run_job(request, "health.check", _args(request), work,
                                      "health checks" + (" (full)" if full else ""),
                                      as_handle=True)
            if done:
                return JSONResponse(out)
            body = health.checking(state.root, demo=state.demo, full=full, jobs=state.jobs)
            body["pending"] = out
            return JSONResponse(body)
        except MokataError as exc:
            return web.refused(state.root, exc)
        except Exception as exc:  # noqa: BLE001 — a bug: 500, traceback logged (`crashed`)
            swallowed()
            return web.crashed(request.url.path, exc)

    async def health_action(request: Request):
        from . import health
        if state.demo:
            return JSONResponse({"error": "BadRequest", "note": "the SAMPLE has nothing to "
                                 "rebuild or update"}, status_code=400)
        b = await _body(request)
        action = b.get("action") if isinstance(b.get("action"), str) else ""
        confirm = b.get("confirm") if isinstance(b.get("confirm"), str) else ""
        try:
            if action not in health.ACTIONS:    # refuse before building anything
                raise web.BadRequest(f"action must be one of {', '.join(health.ACTIONS)}")
            layer = await asyncio.to_thread(_health_layer)
            state.attach_loop()
            return JSONResponse(health.start(state.root, layer, action, confirm[:2000],
                                             state.jobs))
        except web.BadRequest as exc:
            return JSONResponse({"error": "BadRequest", "note": str(exc)}, status_code=400)
        except MokataError as exc:
            return web.refused(state.root, exc)

    async def health_check_update(_request: Request):
        """The ONE outbound call, on the human's click (opt-in, ledger-accounted)."""
        from . import health
        if state.demo:
            return JSONResponse({"ok": False, "message": "the SAMPLE does not check for updates"})
        return JSONResponse(await asyncio.to_thread(health.check_update, state.root))

    async def search_text(request: Request):
        from .search import BadPattern, _compile
        b = await _body(request)
        q_ = (b.get("q") if isinstance(b.get("q"), str) else "")[:500]
        mode = "regex" if b.get("mode") == "regex" else "word"
        case, only = bool(b.get("case")), _only(b)
        offset = b.get("offset", 0)
        try:
            if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
                raise web.BadRequest("offset must be a whole number ≥ 0 (a page's next_offset)")
            if q_.strip():
                _compile(q_, mode, case)             # a bad pattern is a 400 now, not a job
            done, out = await run_job(request, "search.text",
                                      {"q": q_, "mode": mode, "case": case, "only": only,
                                       "offset": offset},
                                      lambda: state.source.search(q_, mode, case, only, offset),
                                      f"search · {q_[:80]}", sync_ms=b.get("sync_ms"),
                                      job_id=b.get("job"))
            return JSONResponse(out) if done else out
        except BadPattern as exc:
            return JSONResponse({"error": "BadPattern", "note": str(exc)}, status_code=400)
        except web.BadRequest as exc:
            return JSONResponse({"error": "BadRequest", "note": str(exc)}, status_code=400)
        except MokataError as exc:
            return web.refused(state.root, exc)
        except Exception as exc:  # noqa: BLE001 — a bug: 500, traceback logged
            swallowed()
            return web.crashed(request.url.path, exc)

    async def search_meaning(request: Request):
        b = await _body(request)
        q_ = (b.get("q") if isinstance(b.get("q"), str) else "")[:500]
        only = _only(b)
        try:
            done, out = await run_job(request, "search.meaning", {"q": q_, "only": only},
                                      lambda: state.source.meaning(q_, only),
                                      f"meaning · {q_[:80]}", sync_ms=b.get("sync_ms"),
                                      job_id=b.get("job"))
            return JSONResponse(out) if done else out
        except Exception as exc:  # noqa: BLE001 — R18: never a 500; the failure is SAID
            # 0.0.26 P36 (R18) — meaning search never answers a 500. The job that failed is in
            # Activity as FAILED with this error; the page gets a `failed` state naming it (and
            # word results beside it are untouched). The traceback is logged like any crash.
            swallowed()
            web.crashed(request.url.path, exc)        # its traceback to stderr; its 500 discarded
            return JSONResponse({"sample": False, "q": q_, "kind": "meaning", "results": [],
                                 "available": False, "state": "failed",
                                 "error": type(exc).__name__,
                                 "note": f"meaning search failed — {type(exc).__name__}: "
                                         f"{str(exc)[:300]}"})

    async def semantic_fetch(request: Request):
        return JSONResponse(await asyncio.to_thread(state.source.semantic_fetch))

    def graph(request: Request) -> Dict[str, Any]:
        view = q(request, "view") or "ripple"
        if view not in ("ripple", "focus", "path", "untested"):
            raise web.BadRequest("view must be ripple, focus, path or untested")
        symbol, to = q(request, "symbol")[:300], q(request, "to")[:300]
        if not symbol or (view == "path" and not to):
            raise web.BadRequest("a symbol is required (and `to` for a path)")
        try:
            depth = int(q(request, "depth") or 2)
        except ValueError:
            depth = 2
        raw = q(request, "page") or "1"
        if not raw.isdigit() or not 1 <= int(raw) <= 100000:
            raise web.BadRequest("page must be a page number (1, 2, …)")
        page = int(raw)
        return lambda: state.source.graph(view, symbol, to, depth, page)

    # 0.0.23 C5 — the plan + spec of a run, and its lifecycle. Every run id is validated (shape,
    # then existence) inside `plans` before anything is read; a bad one is a BadRequest (400).
    def runs(request: Request) -> Dict[str, Any]:
        # O10 — the Plan view opens on the run the FOCUSED session is in (kept across a resume).
        return state.source.runs(q(request, "source") or "local", state.focus,
                                 *paging.args(request, q))

    def plan(request: Request) -> Dict[str, Any]:
        raw = q(request, "version") or "0"
        if not raw.isdigit() or len(raw) > 4:
            raise web.BadRequest("version must be a spec version number")
        return state.source.plan(q(request, "run"), q(request, "source") or "local", int(raw))

    def lifecycle(request: Request) -> Dict[str, Any]:
        return state.source.lifecycle(q(request, "run"))

    # 0.0.25 — the saved plan FILES (`.mokata/temp_local/plans`, the repo's `plans/`), read-only.
    def saved_plans(request: Request) -> Dict[str, Any]:
        return state.source.saved_plans(*paging.args(request, q))

    def saved_plan(request: Request) -> Dict[str, Any]:
        return state.source.saved_plan(q(request, "plan"), q(request, "where") or "internal")

    def caps(_request: Request) -> Dict[str, Any]:
        """What answers here — named, so the status bar never shows a floor as an accelerator."""
        from . import nav
        from . import search
        out: Dict[str, Any] = {"sample": state.demo, "matcher": nav.matcher_name(),
                               "more": {"search": search.engine_name()}}
        try:
            sem = state.source.semantic_status()
            out["more"]["semantic"] = ("local model" if sem.get("available") else
                                       "unavailable (" + str(sem.get("state")) + ")")
        except Exception:  # noqa: BLE001
            swallowed()
            out["more"]["semantic"] = "unavailable"
        if state.demo:
            out["graph"] = "none (SAMPLE)"
            return out
        try:
            out["graph"] = nav._layer(state.root).backend_name
        except Exception as exc:  # noqa: BLE001 — not a mokata repo: say so, do not 500
            swallowed()
            out["graph"] = f"unavailable ({type(exc).__name__})"
            return out
        # 0.0.25 lane S — the graph that is ACTUALLY answering: an adopted graph whose recent
        # answers came from the floor is named degraded, with the answer's own reason. Read off
        # the answers the page already asked for (no query is run for the status bar).
        health = nav.graph_health(state.root)
        if health:
            out["graph"] = nav.degraded_line(health)
            out["graph_degraded"] = True
        return out

    def state_with_commands(_request: Request) -> Dict[str, Any]:
        """`/api/state` + the `commands` map the pages name in their empty states, rendered for THIS
        route (`slash_command`): JS never decides the route, it reads what the server installed."""
        from ..plugin_runtime import slash_command
        return {**state.source.state(state.focus),
                "commands": {n: slash_command(n, state.root) for n in PAGE_COMMANDS}}

    async def ping(request: Request):
        return JSONResponse({"ok": True, "root": state.root, "focus": state.focus,
                             "demo": state.demo, "pid": os.getpid(), "pages": state.clients,
                             "terminal": state.terminals.enabled[0]})

    # ---------------------------------------------------------------- ID.S3 (Lane ID2)
    async def open_ref(request: Request):
        """OSC-8 target (`mokata.ide.links`): a GET with no side effect. 0.0.30 F1: it DECIDES
        NOTHING — every value gets the same redirect (an inside, an outside and an absent path
        alike, so it is no containment oracle); the page then asks `/api/file`, which contains."""
        from urllib.parse import quote
        raw = q(request, "path")[:4096]
        return RedirectResponse(f"/?open={quote(raw, safe='/')}&line={_num(q(request, 'line'), 1)}"
                                f"&col={_num(q(request, 'col'), 0)}", status_code=303)

    def _term_refused(exc: Exception, status: int = 409):
        return JSONResponse({"error": type(exc).__name__, "note": str(exc)}, status_code=status)

    def _passphrase_state() -> Dict[str, Any]:
        from ..human_acts import passphrase_check
        return passphrase_check(None, route=ROUTE_TERMINAL, root=state.root).public()

    async def term_caps(request: Request):
        """What the panel needs: the terminal's availability and the passphrase's STATE (set?
        locked until?) — never the passphrase, never its hash."""
        out = dict(state.terminals.caps())
        if out.get("available"):
            out["passphrase"] = await asyncio.to_thread(_passphrase_state)
        out.update(_unlocked(await asyncio.to_thread(_grant_now, request, request.state.sid)))
        return JSONResponse(out)

    def _unlocked(relocks_at: Optional[float]) -> Dict[str, Any]:
        """S4 — what the page SHOWS (the server decides): the unlock and when it re-locks."""
        return {"unlocked": relocks_at is not None, "relocks_at": relocks_at}

    def _term_answer(body: Dict[str, Any], status: int = 200) -> Response:
        return _no_store(JSONResponse(body, status_code=status))

    async def term_open(request: Request):
        """0.0.30 F1b (J17) — THE door from viewer to human: the person's approval passphrase,
        checked by B's `human_acts.verify` (one lock for every human act). A yes returns a terminal
        HANDLE bound to this session and that terminal, which the page keeps in memory only;
        `attach` re-binds a live terminal this session owns. 0.0.31 S4 (J3 + J13, `claims` TERM-1):
        a yes also UNLOCKS this session (a grant + its HttpOnly cookie); while the unlock is live the
        door opens with no passphrase, so a reload re-attaches while the grant is live.
        `{"lock": true}` ends the unlock and kills nothing. The passphrase is read from the JSON
        body only and never echoed, logged or published."""
        from ..human_acts import passphrase_check, verify
        b = await _body(request)
        text = b.pop("passphrase", None)
        sid = request.state.sid
        if b.get("lock") is True:
            state.pairing.lock_grant(sid)
            resp = _term_answer({"locked": True, **_unlocked(None)})
            resp.delete_cookie(state.unlock_cookie, path=UNLOCK_PATH, httponly=True,
                               samesite="strict")
            return resp
        if not state.terminals.enabled[0]:
            return _term_answer({"error": "TerminalRefused", "note": state.terminals.enabled[1]},
                                409)
        door = state.passphrase_door
        closed = {"error": "PassphraseRefused", "note": (
            f"{TERM_TRIES} wrong passphrases at this window — its terminal stays closed until "
            f"`mokata ide` is restarted from your terminal (your approvals are not affected)")}
        if door.spent():                    # D25: past the budget B is asked NOTHING, not even state
            text = None
            return _term_answer(closed, 429)
        if not isinstance(text, str) or not text:
            relocks_at = await asyncio.to_thread(_grant_now, request, sid)
            if relocks_at is None:
                return _term_answer({"error": "PassphraseNeeded",
                                     "note": "the terminal is locked — type your approval "
                                             "passphrase to unlock it",
                                     "passphrase": await asyncio.to_thread(_passphrase_state)}, 403)
            return await _term_opened(b, sid, relocks_at)
        if not door.take():                 # reserved BEFORE B is asked: concurrency cannot overspend
            text = None
            return _term_answer(closed, 429)
        before = await asyncio.to_thread(passphrase_check, None, route=ROUTE_TERMINAL,
                                         root=state.root)
        if before.locked_until or not before.set:
            door.give_back()                # B was not asked the text: nothing spent
            text = None
            return _term_answer({"error": "PassphraseRefused", "note": before.reason,
                                 "passphrase": before.public()}, 403)
        res = await asyncio.to_thread(verify, text, route=ROUTE_TERMINAL, root=state.root)
        text = None
        if res.ok is True:
            door.restore()                  # B reset its count too
        elif not res.set:
            door.give_back()
        if res.ok is not True:              # a counted wrong answer (or one that locked B) stays spent
            return _term_answer({"error": "PassphraseRefused", "note": res.reason,
                                 "passphrase": res.public()}, 403)
        token = state.pairing.unlock(sid, res.created_at, door.generation)
        resp = await _term_opened(b, sid, state.pairing.clock() + UNLOCK_IDLE_S)
        resp.set_cookie(state.unlock_cookie, token, httponly=True, samesite="strict",
                        path=UNLOCK_PATH)            # the unlock stands even if the open refused
        return resp

    async def _term_opened(b: Dict[str, Any], sid: str, relocks_at: float) -> Response:
        """The door's yes — a right passphrase or a live unlock: open a terminal, or re-attach one
        this session owns."""
        from .join import find
        from .terminal import TerminalRefused
        attach = b.get("attach")
        if attach is not None:
            if not isinstance(attach, str) or not state.pairing.owner_is(attach, sid):
                return _term_answer({"error": "TerminalRefused",
                                     "note": "no terminal of this window to re-attach"}, 404)
            try:
                term = state.terminals.get(attach)
            except TerminalRefused as exc:
                state.pairing.forget_terminal(attach)
                return _term_answer({"error": type(exc).__name__, "note": str(exc)}, 404)
        else:
            resume = b.get("resume")
            if resume is not None:
                row = await asyncio.to_thread(find, state.root, resume)
                if row is None:
                    return _term_refused(web.BadRequest("resume names no session this repo knows"), 400)
                if row.get("alive"):
                    return _term_refused(web.BadRequest("that session is live in another terminal — "
                                                    "join it instead of resuming a second copy"))
            try:
                term = await asyncio.to_thread(state.terminals.open, b.get("program"),
                                               b.get("cols", 100), b.get("rows", 30), resume)
            except TerminalRefused as exc:
                return _term_refused(exc)
            except OSError as exc:
                return _term_refused(exc, 500)
            state.pairing.own(term.id, sid)
        return _term_answer({"id": term.id, "program": term.program,
                             "handle": state.pairing.bind(sid, term.id), **_unlocked(relocks_at)})

    def _my_terminal(request: Request, named: Any):
        """The terminal THIS request's handle opens (a body/query id, when given, must be it)."""
        from .terminal import TerminalRefused
        tid = request.state.terminal
        if named not in (None, "", tid):
            raise TerminalRefused("that terminal is not the one this handle opens")
        return state.terminals.get(tid)

    async def term_input(request: Request):
        from .bus import read_body
        from .terminal import MAX_INPUT, TerminalRefused
        raw = await read_body(request, MAX_INPUT * 4 + 1024)
        try:
            b = json.loads(raw.decode("utf-8")) if raw else {}
        except (ValueError, UnicodeDecodeError):
            b = None
        if not isinstance(b, dict) or not isinstance(b.get("data"), str):
            return _term_refused(web.BadRequest("send {id, data}"), 400)
        sid = request.state.sid
        data = b["data"].encode("utf-8")

        def write_if_unlocked():
            # S4: judged AGAIN right before the one pty write (a Lock, a passphrase change or the
            # idle limit while the body was read must stop it); only an accepted write of >= 1
            # byte moves the idle clock — and only on the grant that was live (`Pairing.touch`).
            if _grant_now(request, sid) is None:
                return None, None
            n = term.write(data)
            return n, (state.pairing.touch(sid, request.cookies.get(state.unlock_cookie) or "")
                       if n >= 1 else _grant_now(request, sid))
        try:
            term = _my_terminal(request, b.get("id"))
            n, relocks_at = await asyncio.to_thread(write_if_unlocked)
        except TerminalRefused as exc:
            return _term_refused(exc, 404)
        if n is None:
            return JSONResponse({"error": "TerminalLocked", "note": "the terminal is locked — "
                                 "type your approval passphrase"}, status_code=403)
        return JSONResponse({"sent": n, **_unlocked(relocks_at)})

    async def term_resize(request: Request):
        from .terminal import TerminalRefused, _clamp
        b = await _body(request)
        try:
            term = _my_terminal(request, b.get("id"))
        except TerminalRefused as exc:
            return _term_refused(exc, 404)
        term.resize(_clamp(b.get("cols"), 10, 500, term.cols), _clamp(b.get("rows"), 4, 300,
                                                                       term.rows))
        return JSONResponse({"cols": term.cols, "rows": term.rows})

    async def term_close(request: Request):
        b = await _body(request)
        tid = request.state.terminal
        if b.get("id") not in (None, "", tid):
            return _term_refused(web.BadRequest("that terminal is not the one this handle opens"), 404)
        closed = await asyncio.to_thread(state.terminals.close, tid)
        state.pairing.forget_terminal(tid)
        return JSONResponse({"closed": closed})

    async def term_out(request: Request):
        """Long-poll: the bytes after `after` (base64), waiting up to `wait` s for some. Reading is
        what keeps a terminal alive — a page that stops polling lets it idle out."""
        import base64
        from .terminal import TerminalRefused
        try:
            term = _my_terminal(request, q(request, "id") or None)
        except TerminalRefused as exc:
            return _term_refused(exc, 404)
        try:
            after = max(0, int(q(request, "after") or 0))
            wait = float(q(request, "wait") or 15)
        except ValueError:
            return _term_refused(web.BadRequest("after/wait must be numbers"), 400)
        out = await asyncio.to_thread(term.read, after, wait)
        out["data"] = base64.b64encode(out["data"]).decode("ascii")
        # S4: the stream SHOWS the unlock; reading it never moves the idle clock.
        out.update(_unlocked(await asyncio.to_thread(_grant_now, request, request.state.sid)))
        return JSONResponse(out)

    def join_list(_request: Request) -> Dict[str, Any]:
        from .join import joinable
        return {"joined": state.joined, "sessions": [] if state.demo else joinable(state.root)}

    async def join(request: Request):
        """Join a session: focus it, follow it in every attached page, and make it the default
        target of context sent from the IDE. `{"session": null}` leaves."""
        from .join import find
        b = await _body(request)
        sid = b.get("session")
        if sid is None:
            state.joined = None
            await state.bus.publish({"kind": "join", "session": None})
            return JSONResponse({"joined": None})
        row = None if state.demo else await asyncio.to_thread(find, state.root, sid)
        if row is None:
            return JSONResponse({"error": "UnknownSession",
                                 "note": "no session with that id is known to this repo "
                                         "(session registry or snapshots)"}, status_code=404)
        state.joined = sid
        state.focus, state.focus_version = sid, state.focus_version + 1
        await state.bus.publish({"kind": "focus", "focus": sid})
        await state.bus.publish({"kind": "join", "session": sid})
        return JSONResponse({"joined": sid, "focus": sid, "follow": True,
                             "alive": row.get("alive")})

    def context_list(_request: Request) -> Dict[str, Any]:
        from . import context as C
        items = [] if state.demo else C.read(state.root)
        return {"items": [{k: v for k, v in i.items() if k != "text"} | {"chars": len(i["text"])}
                          for i in items], "max": C.MAX_ITEMS, "joined": state.joined}

    async def context_send(request: Request):
        """The human's explicit "send to session" (P2: this click IS the consent). The server reads
        the text itself from the contained path and redacts it; the page sends only names."""
        from . import context as C
        from .join import find
        if state.demo:
            return JSONResponse({"error": "Sample", "note": "this is SAMPLE data: the action was not run"},
                                status_code=409)
        b = await _body(request)
        target = b.get("session", state.joined)
        if target is not None:
            if await asyncio.to_thread(find, state.root, target) is None:
                return JSONResponse({"error": "UnknownSession", "note": "unknown session"},
                                    status_code=404)
        try:
            item = await asyncio.to_thread(C.send, state.root, b.get("kind"), b.get("path"),
                                           b.get("lines"), target)
        except C.ContextRefused as exc:
            return JSONResponse({"error": "ContextRefused", "note": str(exc)}, status_code=400)
        return JSONResponse({"queued": item})

    async def context_clear(request: Request):
        from . import context as C
        n = 0 if state.demo else await asyncio.to_thread(C.clear, state.root)
        return JSONResponse({"cleared": n})

    async def events(request: Request):
        """ID.S3 — events OUT. Pushed: the bus wakes this stream the moment an event is published
        (a hook POST, or the shared watcher's tail). `changed` / `focus` keep their names and
        meaning for the page; everything else is a `bus` event carrying the neutral JSON."""
        try:
            resume = int(request.headers.get("last-event-id", ""))
        except ValueError:
            resume = None

        # P32: the page's id — while this stream is open, the jobs it asked for stay wanted.
        client = (request.query_params.get("client") or "")[:64] or None

        async def gen():
            state.clients += 1
            opened = False
            try:
                state.attach_loop()
                if client:
                    # 0.0.28 D — counted per page: a reconnect opens the new stream before the old
                    # one's end is noticed, and that stale end must not read as the page leaving.
                    # Inside the `try`: whatever fails after the count went up, the `finally`
                    # brings it down (a leaked count is a page that can never be "gone").
                    state.jobs.stream_opened(client)
                    opened = True
                    state.jobs.client_back(client)
                _ensure_watcher(state)
                last = resume if resume is not None and 0 <= resume <= state.bus.seq else state.bus.seq
                fp = await asyncio.to_thread(appstate._fingerprint, state.root)
                yield {"event": "changed", "data": fp}
                yield {"event": "focus", "data": json.dumps({"focus": state.focus})}
                if resume is None:
                    # A FIRST connect starts at the current seq; the jobs already known (started
                    # before this stream, e.g. by the page's own first requests) are sent as they
                    # stand now — else a fast job's `done` is never heard (0.0.26 O9).
                    for e in state.bus.job_events():
                        if e["id"] <= last:
                            yield {"event": "job", "id": str(e["id"]),
                                   "data": json.dumps(e.get("job") or {})}
                while True:
                    if await request.is_disconnected():
                        break
                    evts, missed = await state.bus.wait_after(last, POLL_SECS)
                    if missed:
                        last = state.bus.seq
                        yield {"event": "changed", "data": "resync"}
                        continue
                    for e in evts:
                        last = e["id"]
                        if e["kind"] == "changed":
                            yield {"event": "changed", "id": str(e["id"]), "data": e.get("fp", "")}
                        elif e["kind"] == "focus":
                            yield {"event": "focus", "id": str(e["id"]),
                                   "data": json.dumps({"focus": e.get("focus")})}
                        elif e["kind"] == "job":
                            yield {"event": "job", "id": str(e["id"]),
                                   "data": json.dumps(e.get("job") or {})}
                        else:
                            yield {"event": "bus", "id": str(e["id"]), "data": json.dumps(e)}
                    state.last_seen = time.time()
            finally:
                state.clients -= 1
                if opened and state.jobs.stream_closed(client):
                    state.jobs.client_gone(client)
        return EventSourceResponse(gen())

    # 0.0.26 P0 (ID-API-CONTRACT) — the routes are a REGISTRY (`ide/routes.py`): the core ones
    # are registered here, a feature module under `ide/features/` registers its own (one new file,
    # no edit to this list), and every one is mounted behind the same `guard(...)` below. The
    # contract (`api_contract.json` + `features/*.contract.json`) lists exactly these.
    from .routes import FeatureContext, Registry, feature_modules
    reg = Registry()

    def add(path, handler, kind, **kw):
        reg.register(path, handler, kind=kind, feature="core", **kw)

    add("/pair", pair_get, "page", auth=False)
    add("/pair", pair_post, "action", auth=False)
    # `pair.js` stores the API secret before the page loads: app code, no data, read by the answer
    # to `POST /pair` (its own route, so it never waits on the cookie that answer is setting).
    async def pair_js(_request: Request):
        return _static("pair.js")
    add("/pair.js", pair_js, "static", auth=False)
    # 0.0.31 S4: the opaque Mermaid frame's own scripts (derived from its document), before the
    # generic static routes that would otherwise answer them behind the session.
    async def frame_script(request: Request):
        return _static(request.url.path[len("/static/"):])
    for src in FRAME_SCRIPTS:
        add(src, frame_script, "static", auth=False)
    add("/", index, "page")
    add("/static/{name}", static, "static")
    add("/static/vendor/{name}", vendor, "static")
    add("/static/features/{name}", feature_static, "static")
    add("/static/modules/{name}", module_static, "static")
    add("/api/ping", ping, "read", control=True)
    add("/api/pair-link", pair_link, "action", control=True)
    add("/api/ticket", ticket_mint, "action")
    add("/api/state", state_with_commands, "json")
    add("/api/live", lambda r: ws_view(q(r, "ws"), state.source.live(q(r, "mokata") == "1")),
        "json")
    add("/api/session", lambda r: ws_view(q(r, "ws"), state.source.session(q(r, "id"))), "json")
    add("/api/timeline", lambda r: state.source.timeline(q(r, "session") or None,
                                                         *paging.args(r, q)), "json")
    add("/api/between", lambda r: ws_view(q(r, "ws"), state.source.between(q(r, "a"), q(r, "b"))),
        "json")
    add("/api/compare", lambda r: ws_view(q(r, "ws"), state.source.compare(q(r, "base"),
                                                                          q(r, "head"))), "json")
    add("/api/pr", pr, "action")
    # 0.0.23 C1 — navigation. Every path-taking route contains its path (nav.contained_rel).
    def tree(r):
        # 0.0.26 P35 (G13/R19) — lazy: ONE directory's children, or a filter over every path,
        # paged (`offset` / the answer's `next`). Validated here (a bad offset is a 400 at once).
        try:
            offset = max(0, int(q(r, "offset") or 0))
        except ValueError:
            raise web.BadRequest("offset must be a whole number") from None
        d, flt = q(r, "dir") or "", q(r, "filter") or ""
        ign = q(r, "ignored") == "1"           # 0.0.32 H5c RD-9: git-ignored paths are hidden unless asked for
        return lambda: state.source.tree(d, flt, offset, ign)
    add("/api/tree", tree, "json", job="tree.walk",
        job_label=lambda r: "file tree" + (f" filter {q(r, 'filter')}" if q(r, "filter") else ""))
    add("/api/file", lambda r: state.source.file(q(r, "path"), q(r, "outline") == "1"), "json")
    add("/api/outline", lambda r: state.source.outline(q(r, "path")), "json")
    add("/api/impact", impact, "json", job="impact", job_label=_impact_label)
    add("/api/quickopen", quick, "action")
    add("/api/query", query, "read")
    add("/api/caps", caps, "json")
    add("/api/health", health_route, "read")
    add("/api/health/action", health_action, "action")
    add("/api/health/check-update", health_check_update, "action")
    # 0.0.23 C2 — search: word / regex (rg or the floor, named) and meaning (R2).
    add("/api/search", search_text, "action")
    add("/api/meaning", search_meaning, "action")
    add("/api/semantic", lambda r: state.source.semantic_status(), "json")
    add("/api/semantic/fetch", semantic_fetch, "action")
    # 0.0.23 C3 — the graph views, as data drawn by the vendored Cytoscape.js.
    add("/api/graph", graph, "json", job="graph.view", job_label=_graph_label)
    add("/api/runs", runs, "json")
    add("/api/plan", plan, "json")
    add("/api/lifecycle", lifecycle, "json")
    add("/api/saved-plans", saved_plans, "json")
    add("/api/saved-plan", saved_plan, "json")
    add("/api/focus", focus, "action", control=True)
    add("/api/events", events, "stream")
    add("/api/bus", bus_post, "hook")
    add(_GATE_PATH, gate_post, "hook")
    # ID.S3 (Lane ID2) — OSC-8 target, embedded terminal, session join, context injection.
    add("/open", open_ref, "page")
    add("/api/term/caps", term_caps, "read")
    # 0.0.30 F1b (J17, D15) — the HUMAN tier is the embedded terminal, and only it.
    add(TERMINAL_DOOR, term_open, "action", tier="human", door=True)
    add("/api/term/input", term_input, "action", tier="human")
    add("/api/term/resize", term_resize, "action", tier="human")
    add("/api/term/close", term_close, "action", tier="human")
    add("/api/term/out", term_out, "stream", tier="human")
    add("/api/join", join_list, "json")
    add("/api/join", join, "action")
    add("/api/context", context_list, "json")
    add("/api/context", context_send, "action")
    add("/api/context/clear", context_clear, "action")
    # 0.0.25 ID3 — session browser / needs-you, and `ide_open`'s door.
    add("/api/sessions", sessions_browser, "read")
    add("/api/open", open_in_page, "action", control=True)

    ctx = FeatureContext(state=state, q=q, body=_body, bad_request=web.BadRequest,
                         assets=dict(assets), registry=reg,
                         grant=lambda r: _grant_now(r, getattr(r.state, "sid", "")) is not None)
    for mod in features if features is not None else feature_modules():
        mod.routes(reg, ctx)

    routes = [Route(s.path, guard(_json(s.handler, job=s.job, job_label=s.job_label)
                                  if s.kind == "json"
                                  else s.handler, auth=s.auth, hook=s.hook, control=s.control,
                                  ticket=s.ticket, tier=s.tier, door=s.door,
                                  pair=s.path == "/pair", kind=s.kind),
                    methods=list(s.methods))
              for s in reg.specs()]
    async def _last_resort(_request: Request, _exc: Exception) -> Response:
        # Starlette's ServerErrorMiddleware sits OUTSIDE user middleware: an unhandled exception's
        # plain 500 is built there, so it names nosniff itself.
        return PlainTextResponse("Internal Server Error", status_code=500,
                                 headers={"X-Content-Type-Options": "nosniff"})

    app = Starlette(routes=routes, middleware=[Middleware(_NoSniff)],
                    exception_handlers={Exception: _last_resort})
    app.state.registry = reg
    app.state.ide = state
    return app


def _store_tool(root: str, evt: Dict[str, Any]) -> Optional[int]:
    """Persist one hook-reported tool call as a typed `tool_call` row, attributed to the session
    and the run it is bound to. None when the store refused it (events disabled, no repo)."""
    from ..events import ToolCall, emit
    from ..run_resolver import read_binding
    sid = str(evt.get("session") or "")
    run = read_binding(root, sid) or ""   # never raises: no binding / unreadable is None
    row = emit(root, ToolCall(tool=str(evt.get("tool") or "")[:60], surface="claude-code"),
               session_id=sid, run_id=run)
    return row.seq if row is not None else None
