"""The IDE's HTTP surface: the header/cookie vocabulary, the static-asset and CSP tables, the request errors
(`BadRequest`, `refused`, `crashed`) and the page renderer. Imports no other `ide` server sibling.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.

Split out of `ide/server.py` (0.0.32 SPLIT).
"""

from __future__ import annotations

import os
import re
import sys
import traceback
from typing import Any, Dict, List, Tuple
from ..errors import MokataError

POLL_SECS = 1.0            # SSE keep-alive tick: focus / idle bookkeeping (events arrive pushed)
#: WATCH-FOLD — the single-use landing nonce a screen-naming pairing link hands THE browser that
#: followed it; only a workspace read carrying it restores to that screen (see `AppState.landing`).
LANDING_COOKIE = "mokata_ide_land"
TOKEN_HEADER = "x-mokata-token"          # the CONTROL token: the four control routes only
SESSION_HEADER = "x-mokata-session"      # the session's API secret (the page's localStorage)
TERMINAL_HEADER = "x-mokata-terminal"    # a terminal handle (the page's memory only)
TICKET_PARAM = "k"                       # a single-use ticket on the three non-fetch data loads
#: 0.0.30 F1 — the routes the control token opens (registered `control=True`), and the three loads
#: a page makes by URL (an <img>, an <iframe>, an EventSource) that cannot carry a header.
CONTROL_ROUTES = ("/api/ping", "/api/focus", "/api/open", "/api/pair-link")
#: The one door from `viewer` to `human`: the approval passphrase, on this route only.
TERMINAL_DOOR = "/api/term/open"
ROUTE_TERMINAL = "ide-terminal"          # the `route` B's ledger records a wrong answer under
UNLOCK_PATH = "/api/term"
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
STATIC_FILES = ("index.html", "theme.js", "themes.css", "registry.js", "app.js", "combo.js", "nav.js", "search.js", "graph.js",
                "plan.js", "terminal.js", "bridge.js", "sessions.js", "health.js", "boot.js", "app.css",
                "pair.js",
                "mokata-wordmark-dark.svg", "mokata-wordmark-light.svg", "mokata-icon.svg",
                "mermaid-frame.html", "mermaid-frame.js", "imagediff-worker.js")
# 0.0.23 C3 — the vendored graph libraries (MIT; pins + sha256 in static/vendor/VERSIONS.json).
VENDOR_FILES = ("cytoscape.min.js", "layout-base.js", "cose-base.js", "cytoscape-fcose.js",
                "cytoscape-dagre.min.js")
# 0.0.26 P7 — the vendored Markdown + Mermaid renderers (MIT; same VERSIONS.json, group "render").
# markdown-it loads in the page; mermaid only inside `mermaid-frame.html` (its CSP below).
RENDER_VENDOR_FILES = ("markdown-it.min.js", "mermaid.min.js")
# The ONE document allowed to be framed (by this origin only) and to use inline styles: the
# hidden frame Mermaid lays diagrams out in (Mermaid writes <style> and style attributes, which the
# page's CSP refuses). It runs only this server's scripts and may load NOTHING else: no image, font
# or stylesheet from any origin, its own included (a diagram's CSS `url(/api/...)` must not become
# a request carrying the pairing cookie — P7 verification F1); `data:` only. It hands back an SVG
# string the page shows as an <img> — an image document executes nothing.
# 0.0.31 S4: the page frames it with sandbox="allow-scripts" only — an OPAQUE origin, whose `'self'`
# is not this server in every browser, so `script-src` names this server's two hosts. Its scripts
# are the `<script src>` tags of the frame document itself (FRAME_SCRIPTS, derived, never typed):
# an opaque document's requests carry no SameSite cookie, so those two files are served without
# the session (code, not data — like `/pair.js`; the Host check still applies).
def frame_csp(port: int) -> str:
    hosts = f"http://127.0.0.1:{port} http://localhost:{port}"
    return (f"default-src 'none'; script-src {hosts}; style-src 'unsafe-inline'; "
            "img-src data:; font-src data:; frame-ancestors 'self'; "
            "base-uri 'none'; form-action 'none'")


def _frame_scripts() -> Tuple[str, ...]:
    with open(os.path.join(STATIC_DIR, "mermaid-frame.html"), encoding="utf-8") as fh:
        html = re.sub(r"<!--.*?-->", "", fh.read(), flags=re.S)
    return tuple(re.findall(r'<script src="(/static/[^"]+)"></script>', html))


FRAME_SCRIPTS = _frame_scripts()
# 0.0.26 P0 — a FEATURE's frontend: any `static/features/<name>.js|.css` is served and loaded by the
# page (`index` writes its <script>/<link> tags at the markers below) — no edit to index.html.
FEATURES_DIR = os.path.join(STATIC_DIR, "features")
SCRIPTS_MARK = "<!-- mokata:feature-scripts -->"
STYLES_MARK = "<!-- mokata:feature-styles -->"
_FEATURE_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}\.(js|css)$")
# 0.0.32 H5c (doc 115 §4.1) — the ES-module door. Every `static/modules/<name>.js` is an ES module: the page loads
# each as `<script type="module">` (written at SCRIPTS_MARK, after the classic feature tags) and a module imports its
# siblings by relative URL (`./dom.js`), served by `/static/modules/{name}`. THE DIRECTORY decides the loader, so no
# file is ever sniffed: a classic script in `modules/`, or a module in `features/`, is a test red
# (`test_h5c_module_serving`), never a guess. Same CSP as every script (`script-src 'self'`), same MIME.
MODULES_DIR = os.path.join(STATIC_DIR, "modules")
_MODULE_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}\.js$")
_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
          ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}


class BadRequest(MokataError, ValueError):
    """A request the page should not have made (a missing or unknown parameter) — a HARD refusal
    answered 400 (D5); nothing is attempted."""


def refused(root: str, exc: MokataError) -> Any:
    """0.0.26 P29 — a failure mokata DEFINED (D5: a `MokataError` carries its own remedy in its
    message) is an answer about the repo's state, not a server fault: 409 with the error's class
    and text. A repo mokata has not set up says so as a state, with the one command."""
    from starlette.responses import JSONResponse
    from ..config import ConfigError
    from .statedir import NOT_INITIALIZED, SETUP_COMMAND, initialized
    body: Dict[str, Any] = {"error": type(exc).__name__, "note": str(exc)[:300]}
    if isinstance(exc, ConfigError) and not initialized(root):
        body.update(state=NOT_INITIALIZED, command=SETUP_COMMAND)
    return JSONResponse(body, status_code=409)


def crashed(where: str, exc: BaseException) -> Any:
    """Anything ELSE is a bug: still a 500, and its traceback goes to stderr (never swallowed) so
    the terminal running `mokata ide` shows where it broke. (stderr, not `logging`: the tree has
    no logging setup — test_a39 holds that.)"""
    from starlette.responses import JSONResponse
    try:
        sys.stderr.write(f"mokata ide: {where} failed — this is a bug, please report it:\n"
                         + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
    except (OSError, ValueError):                              # pragma: no cover — no stderr
        pass
    return JSONResponse({"error": type(exc).__name__, "note": str(exc)[:300]}, status_code=500)


# ------------------------------------------------------------------------------ jobs
#
# 0.0.26 P32 `IDE-JOBS` (Jas 2026-10-21/22, overruling U10's 20 s cap). The heavy questions —
# graph views, impact, `query`, word and meaning search, the tree walk, health — used to run on a
# lane with a DEADLINE: past 20 s the page got a 503 while the work kept burning CPU for nobody
# (audit A #1, #3). Each is now a JOB (`ide/jobs.py`): the route waits a short sync window for it
# and answers the result, or `202 {job, state, partial}`; the page follows the job's `job` events
# on the event stream (progress, partial answers) and re-asks when it is done — the kept answer
# comes back at once. Cancel really stops the work (checkpoints in the walks, subprocess kill);
# a query job nobody watches any more is cancelled; index builds keep running. No deadline.
CLIENT_HEADER = "x-mokata-client"   # the page's id: its SSE stream is what keeps its jobs wanted
REQUEST_HEADER = "x-mokata-request"  # one page request's token: which ask wants a job (0.0.28 D)
MAX_SYNC_MS = 2000              # the longest sync window a page may ask for (`?sync_ms=`)


def _num(raw: Any, default: int) -> int:
    """A line / column from a link: digits only, at most 9 of them; anything else is `default`."""
    s = str(raw or "")
    return max(default, int(s)) if s.isdigit() and len(s) <= 9 else default


#: The commands a page names in an empty state (`sessions.js`, `plan.js`, `review.js`): the server
#: renders each for the active route and ships them in `/api/state` as `commands`.
PAGE_COMMANDS = ("brainstorm", "spec")


def _query_items(query: str) -> List[tuple]:
    """A query string's pairs, in order, without the ticket (what a ticket is bound to)."""
    from urllib.parse import parse_qsl
    return [(k, v) for k, v in parse_qsl(query, keep_blank_values=True) if k != TICKET_PARAM]


def feature_assets() -> Dict[str, List[str]]:
    """The feature scripts and styles under `static/features/` and the ES modules under `static/modules/` (each
    sorted: a stable load order). Read once per app build — never at idle."""
    try:
        names = sorted(n for n in os.listdir(FEATURES_DIR) if _FEATURE_NAME.match(n))
    except FileNotFoundError:
        names = []
    try:
        modules = sorted(n for n in os.listdir(MODULES_DIR) if _MODULE_NAME.match(n))
    except FileNotFoundError:
        modules = []
    return {"scripts": [n for n in names if n.endswith(".js")],
            "styles": [n for n in names if n.endswith(".css")],
            "modules": modules}


def render_index(html: str, assets: Dict[str, List[str]]) -> str:
    """index.html with the feature tags written at its two markers (after the core views, before
    boot.js — so a feature registers before boot wires and refreshes)."""
    if SCRIPTS_MARK not in html or STYLES_MARK not in html:
        raise MokataError("index.html lost a feature marker — feature modules would not load")
    tags = "\n".join([f'<script src="/static/features/{n}"></script>' for n in assets["scripts"]]
                     + [f'<script type="module" src="/static/modules/{n}"></script>'
                        for n in assets["modules"]])
    links = "\n".join(f'<link rel="stylesheet" href="/static/features/{n}">'
                      for n in assets["styles"])
    return html.replace(SCRIPTS_MARK, tags).replace(STYLES_MARK, links)


class _NoSniff:
    """Pure ASGI (never buffers, so SSE streams stay live): EVERY response - an error from any
    route, a guard refusal, the router's own 404/405 - carries `X-Content-Type-Options: nosniff`,
    so no error body can be sniffed into something executable. One place, not one per route."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)

        async def _send(message: Any) -> None:
            if message.get("type") == "http.response.start":
                headers = list(message.get("headers") or [])
                if not any(k.lower() == b"x-content-type-options" for k, _ in headers):
                    headers.append((b"x-content-type-options", b"nosniff"))
                message = {**message, "headers": headers}
            await send(message)
        await self.app(scope, receive, _send)
