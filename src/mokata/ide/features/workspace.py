"""`/api/layout` and `/api/whats-new` — the workspace's sizes and groups, and the "what's new" note (0.0.32 H5c).

  GET  /api/layout       the saved layout: `{state, persisted, note, sizes, layout}` (`ide/layout.py` says the states).
  POST /api/layout       `{sizes?, layout?}` merged into the saved layout (keys allowlisted, sizes clamped). An action:
                         the window's own state, never a repo file (like `/api/workspace`).
  GET  /api/whats-new    the Releases-page entry for the running mokata, once: `{state, version, entry}`.
  POST /api/whats-new    `{seen: true}` — the person dismissed the RUNNING version's note (the server names the version).

The front end is `static/modules/workspace.js` (ES modules, doc 115) and `static/features/workspace.css`.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Dict

MAX_BODY = 4096


def routes(reg: Any, ctx: Any) -> None:
    from starlette.responses import JSONResponse
    from ... import __version__
    from .. import layout as L

    state = ctx.state
    box: Dict[str, Any] = {"demo": L.empty()}

    def _read() -> Dict[str, Any]:
        if state.demo:
            return {"state": L.STATE_SAVED, "persisted": False, "note": "SAMPLE", **_public(box["demo"])}
        doc, st, note = L.load(state.root)
        return {"state": st, "persisted": L.persisted(state.root), "note": note, **_public(doc)}

    def _public(doc: Dict[str, Any]) -> Dict[str, Any]:
        return {"sizes": dict(doc.get("sizes") or {}), "layout": doc.get("layout") or L.DEFAULT_LAYOUT}

    async def _json_body(request: Any) -> Any:
        raw = await request.body()
        if len(raw) > MAX_BODY:
            return None
        try:
            return json.loads(raw.decode("utf-8")) if raw else None
        except (UnicodeDecodeError, ValueError):
            return None

    def layout_read(_request: Any) -> Dict[str, Any]:
        return _read()

    async def layout_write(request: Any):
        body = await _json_body(request)
        if not isinstance(body, dict) or not (set(body) & {"sizes", "layout"}):
            return JSONResponse({"error": "BadRequest", "note": f"a layout change is a JSON object (at most "
                                 f"{MAX_BODY} bytes) with `sizes` and/or `layout`"}, status_code=400)
        if "layout" in body and body["layout"] not in L.LAYOUTS:
            return JSONResponse({"error": "BadRequest", "note": "layout is one of " + ", ".join(L.LAYOUTS)},
                                status_code=400)
        change = {k: body[k] for k in ("sizes", "layout") if k in body}
        if state.demo:
            box["demo"] = L.merge(box["demo"], change)
            return JSONResponse({"saved": True, "persisted": False, **_public(box["demo"])})

        def _save() -> Dict[str, Any]:
            cur, _st, _note = L.load(state.root)
            return L.save(state.root, L.merge(cur, change))
        try:
            doc = await asyncio.to_thread(_save)
        except OSError as exc:
            return JSONResponse({"error": "Refused", "note": f"could not save the layout: {exc}"}, status_code=409)
        return JSONResponse({"saved": True, "persisted": L.persisted(state.root), **_public(doc)})

    def whats_new_read(_request: Any) -> Dict[str, Any]:
        if state.demo:
            return {"state": L.WN_NOT_SAVED, "version": __version__, "entry": None}
        return L.whats_new(state.root, __version__)

    async def whats_new_seen(request: Any):
        body = await _json_body(request)
        if not isinstance(body, dict) or body.get("seen") is not True:
            return JSONResponse({"error": "BadRequest", "note": "give {seen: true}: the running version's note "
                                 "was read"}, status_code=400)
        if state.demo or not L.persisted(state.root):
            return JSONResponse({"saved": False, "state": L.WN_NOT_SAVED})

        def _save() -> Dict[str, Any]:
            cur, _st, _note = L.load(state.root)
            return L.save(state.root, L.merge(cur, {"seen": __version__}))
        try:
            await asyncio.to_thread(_save)
        except OSError as exc:
            return JSONResponse({"error": "Refused", "note": f"could not save: {exc}"}, status_code=409)
        return JSONResponse({"saved": True, "state": L.WN_SEEN})

    reg.register("/api/layout", layout_read, kind="json", feature="workspace")
    reg.register("/api/layout", layout_write, kind="action", feature="workspace")
    reg.register("/api/whats-new", whats_new_read, kind="json", feature="workspace")
    reg.register("/api/whats-new", whats_new_seen, kind="action", feature="workspace")
