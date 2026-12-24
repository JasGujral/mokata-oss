"""0.0.30 F1 — pair a test client with the review window the way a person's browser is paired.

The control token (the bridge record's `token`) mints a one-time nonce at `POST /api/pair-link`;
`POST /pair` (a form navigation: Origin `null`) redeems it for a VIEWER session — the HttpOnly cookie
lands in the client's jar and the API secret is read from the answer's `<meta>` and sent from then on
as `X-Mokata-Session`, as `pair.js` + `app.js` do in a page. Nothing here bypasses a check.
"""
from __future__ import annotations

import os
import re
import time
from typing import Any, Optional

SESSION_HEADER = "X-Mokata-Session"
CONTROL_HEADER = "X-Mokata-Token"
TERMINAL_HEADER = "X-Mokata-Terminal"
_META = re.compile(r'<meta name="mokata-session" content="([^"]*)"')
_TARGET = re.compile(r'<meta name="mokata-target" content="([^"]*)"')


def state_of(c: Any):
    """The `AppState` behind a TestClient (`build_app` publishes it as `app.state.ide`)."""
    return c.app.state.ide


def nonce(c: Any, control: Optional[str] = None, **targets: Any) -> str:
    """A fresh one-time nonce (what the printed `/pair?n=` link carries)."""
    tok = control if control is not None else state_of(c).control
    r = c.post("/api/pair-link", json=dict(targets), headers={CONTROL_HEADER: tok})
    if r.status_code != 200:
        raise AssertionError(f"pair-link refused: {r.status_code} {r.text[:200]}")
    link = r.json()["link"]
    return link.split("/pair?n=", 1)[1]


def redeem(c: Any, n: str, origin: Optional[str] = "null"):
    """`POST /pair` with the nonce, as the pairing page's form does; the raw response."""
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if origin is not None:
        headers["Origin"] = origin
    return c.post("/pair", content=f"n={n}".encode("ascii"), headers=headers,
                  follow_redirects=False)


def secret_of(resp: Any) -> str:
    m = _META.search(resp.text)
    return m.group(1) if m else ""


def target_of(resp: Any) -> str:
    """Where the paired page sends the browser next (`pair.js` replaces history with it)."""
    import html
    m = _TARGET.search(resp.text)
    return html.unescape(m.group(1)) if m else ""


def pair(c: Any, **targets: Any):
    """Pair `c` (cookie in its jar, API secret on its default headers); the `POST /pair` answer."""
    resp = redeem(c, nonce(c, **targets))
    if resp.status_code != 200:
        raise AssertionError(f"pairing refused: {resp.status_code} {resp.text[:200]}")
    c.headers[SESSION_HEADER] = secret_of(resp)
    return resp


def unpair(c: Any) -> None:
    """Forget every credential the client holds (a fresh browser)."""
    c.cookies.clear()
    c.headers.pop(SESSION_HEADER, None)


def live_client(base: str, control: str, timeout: float = 10.0):
    """A paired `httpx.Client` against a server on a real socket (`base` = http://127.0.0.1:port)."""
    import httpx
    c = httpx.Client(base_url=base, timeout=timeout, follow_redirects=False)
    r = c.post("/api/pair-link", json={}, headers={CONTROL_HEADER: control})
    if r.status_code != 200:
        raise AssertionError(f"pair-link refused: {r.status_code} {r.text[:200]}")
    n = r.json()["link"].split("/pair?n=", 1)[1]
    resp = redeem(c, n)
    if resp.status_code != 200:
        raise AssertionError(f"pairing refused: {resp.status_code} {resp.text[:200]}")
    c.headers[SESSION_HEADER] = secret_of(resp)
    return c


def nonce_live(port: int, control: str, timeout: float = 30.0) -> str:
    """A fresh nonce from a server on a real socket (the control token's `/api/pair-link`)."""
    import json
    import urllib.request
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/pair-link", data=b"{}",
                                 method="POST", headers={CONTROL_HEADER: control,
                                                         "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:            # noqa: S310 — loopback
        return json.loads(r.read().decode("utf-8"))["link"].split("/pair?n=", 1)[1]


def session_headers(port: int, control: str, timeout: float = 30.0) -> dict:
    """A paired session as plain request HEADERS (`Cookie` + `X-Mokata-Session`) for a raw
    `http.client` / `urllib` caller against a real socket — e.g. an SSE reader."""
    import json
    import urllib.request
    base = f"http://127.0.0.1:{port}"
    req = urllib.request.Request(base + "/api/pair-link", data=b"{}", method="POST",
                                 headers={CONTROL_HEADER: control,
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:            # noqa: S310 — loopback
        n = json.loads(r.read().decode("utf-8"))["link"].split("/pair?n=", 1)[1]
    req = urllib.request.Request(base + "/pair", data=f"n={n}".encode("ascii"), method="POST",
                                 headers={"Origin": "null", "Content-Type":
                                          "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=timeout) as r:            # noqa: S310 — loopback
        cookie = r.headers.get("set-cookie", "").split(";", 1)[0]
        secret = (_META.search(r.read().decode("utf-8")) or [None, ""])[1]
    return {"Cookie": cookie, SESSION_HEADER: secret}


def control_of(root: str, port: int, within: float = 20.0) -> str:
    """The control token a server started by another process wrote to its record (waits for it)."""
    import time
    from mokata.ide.serving import read_record
    end = time.monotonic() + within
    while time.monotonic() < end:
        try:
            rec = read_record(root)
        except Exception:  # noqa: BLE001 — half-written / not yet there
            rec = None
        if rec and rec.get("port") == port and rec.get("token"):
            return rec["token"]
        time.sleep(0.05)
    raise AssertionError("the server wrote no record")


def open_terminal(c: Any, passphrase: str, origin: str, **body: Any):
    """`POST /api/term/open` with the approval passphrase; `(response, handle-or-None)`. A yes sets
    the handle on the client's default headers (a page keeps it in memory)."""
    r = c.post("/api/term/open", json={"passphrase": passphrase, **body},
               headers={"Origin": origin})
    h = r.json().get("handle") if r.status_code == 200 else None
    if h:
        c.headers[TERMINAL_HEADER] = h
    return r, h


def stop_server(root):
    """Stop the review window a test opened for `root`; `launch._stop`'s answer ("stopped"), or None when none
    ran. Without `port` that function signals nothing (0.0.29 H4), so the server outlived its test; and on
    Windows a dying process holds `server.log` a moment after its port closes, so its folder cannot go yet."""
    from mokata.ide import launch as L
    rec = L.running(root)
    if not rec:
        return None
    got = L._stop(L._pinged_pid(rec), root, wait=10.0, port=int(rec["port"]))
    end = time.time() + 10
    while time.time() < end:
        try:
            os.remove(L.fault_log_path(root))
            break
        except FileNotFoundError:
            break
        except PermissionError:
            time.sleep(0.1)
    return got
