"""The LSP bridge's HOST (the per-root server pool, its idle reaper and crash budget) and the read-only answers drawn from
a server: `location`, `hover_text`, `symbols_flat`, `diagnostics_of`, and the call-hierarchy rows (`CallLines`, `call_edges`).

Moved out of `ide/lsp.py` verbatim (0.0.31 X2b, SX-9): a pure move, no behaviour change. The protocol, server discovery and
`Server` stay in `ide/lsp.py`, which this module imports.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit
from ..knowledge import cancel as C
from .lsp import (CALLS_ITEMS_MAX, CALLS_MAX, CALLS_SILENCE_S, CALL_DIRECTIONS, CALL_LINE_BYTES,
                  CALL_LINE_MAX, CRASH_WINDOW_S, IDLE_S, MAX_CRASHES, REAP_TICK_S, Server,
                  ServerError, ServerGone, _POS_MAX, _inside_text, _rel, char_col, find_server,
                  from_uri, to_uri)

# ------------------------------------------------------------------------ the host
class Host:
    """The servers of ONE workspace: one per language, started only when `trusted()` says so and
    only through `start()` (an explicit act — never a GET), reaped when idle, restarted after a
    crash, all killed with the IDE."""

    def __init__(self, root: str, trusted: Callable[[], bool],
                 on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
                 clock: Callable[[], float] = time.monotonic, idle_s: float = IDLE_S,
                 finder: Callable[[str, str], Dict[str, Any]] = find_server) -> None:
        self.root = os.path.abspath(root)
        self.trusted = trusted
        self.on_event = on_event or (lambda e: None)
        self.clock = clock
        self.idle_s = idle_s
        self.finder = finder
        self._servers: Dict[str, Server] = {}
        self._crashes: Dict[str, List[float]] = {}
        self._restarts: Dict[str, int] = {}
        self._held: Dict[str, str] = {}                  # language -> why it waits for a human
        self._lock = threading.RLock()
        self._reaper: Optional[threading.Thread] = None
        self.index_jobs: Dict[str, Any] = {}

    # ---- starting -----------------------------------------------------------------------
    def start(self, language: str, by_human: bool = False) -> Dict[str, Any]:
        """Start (or restart) the server for `language`. Refused untrusted (`UntrustedWorkspace`
        in the answer, nothing spawned) and when no binary is found (named, with the install line
        — never installed). `by_human` clears a crash hold."""
        if not self.trusted():
            return {"started": False, "error": "UntrustedWorkspace",
                    "note": "this workspace is not trusted — a language server runs its code; "
                            "mark it trusted first", "language": language}
        found = self.finder(self.root, language)
        if not found.get("found"):
            return {"started": False, "error": "NoServer", "note": found.get("note", ""),
                    "language": language, "candidates": found.get("candidates", [])}
        with self._lock:
            if by_human:
                self._held.pop(language, None)
                self._crashes.pop(language, None)
            if language in self._held:
                return {"started": False, "error": "CrashLoop", "note": self._held[language],
                        "language": language}
            cur = self._servers.get(language)
            if cur is not None and cur.alive:
                return {"started": True, "already": True, "language": language,
                        "server": cur.status()}
            srv = Server(self.root, language, found["name"], found["argv"], self._event, self.clock)
            self._servers[language] = srv
            if cur is not None:
                self._restarts[language] = self._restarts.get(language, 0) + 1
        try:
            srv.start()
        except (OSError, ServerGone, ServerError, TimeoutError) as exc:
            srv.kill("failed to start")
            return {"started": False, "error": "StartFailed", "language": language,
                    "note": f"{found['name']} did not start: {exc}"[:500],
                    "stderr": srv.stderr_tail()}
        self._ensure_reaper()
        self._index_job(srv)
        self.on_event({"kind": "lsp", "what": "started", "language": language,
                       "server": srv.name, "pid": srv.proc.pid if srv.proc else None})
        return {"started": True, "already": False, "language": language, "server": srv.status()}

    def _event(self, evt: Dict[str, Any]) -> None:
        if evt.get("what") == "crashed":
            lang = evt["language"]
            with self._lock:
                now = self.clock()
                recent = [t for t in self._crashes.get(lang, []) if now - t < CRASH_WINDOW_S] + [now]
                self._crashes[lang] = recent
                if len(recent) >= MAX_CRASHES:
                    self._held[lang] = (f"{evt.get('server')} crashed {len(recent)} times in "
                                        f"{int(CRASH_WINDOW_S)} s — not restarting by itself; "
                                        "Start it again when you have looked at why")
                evt = dict(evt, crashes=len(recent), restarts=self._restarts.get(lang, 0),
                           held=lang in self._held)
        self.on_event(evt)

    def _index_job(self, srv: Server) -> None:
        """Indexing as a visible job: progress from `$/progress`, done when the server is ready
        (first pass ended, or it answered), cancelled = the server is stopped."""
        from . import jobs as J
        if J.installed() is None:
            return                                  # no IDE server (a unit test, the CLI): no drawer

        def work() -> Dict[str, Any]:
            while not srv.is_ready():
                time.sleep(0.2)
                if C.cancelled():
                    srv.kill("indexing cancelled")
                    raise C.Cancelled("cancelled")
                p = srv.indexing()
                if p:
                    pct = p.get("percentage")
                    C.report(note=(p["title"] + (" · " + p["message"] if p["message"] else "")),
                             done=int(pct) if isinstance(pct, (int, float)) else None,
                             total=100 if isinstance(pct, (int, float)) else None, unit="%")
                else:
                    C.report(note=f"{srv.name} starting")
            if srv.stopped.is_set() and not srv.stopping:
                raise ServerGone(f"{srv.name} crashed while indexing: {srv.stderr_tail()[-300:]}")
            return srv.status()
        job = J.background("lsp.index", {"root": self.root, "language": srv.language,
                                         "started": srv.started_at},
                           work, label=f"{srv.name} indexing", scope=os.path.basename(self.root))
        if job is not None:
            self.index_jobs[srv.language] = job

    # ---- using --------------------------------------------------------------------------
    def get(self, language: str) -> Optional[Server]:
        with self._lock:
            return self._servers.get(language)

    def recheck_trust(self) -> bool:
        """Trust is re-read on EVERY use (verification M1): the moment the record says revoked —
        `mokata ide --untrust` in a terminal, the file deleted, the window's Revoke — every running
        server is stopped, here, not at the idle reap. Returns whether the workspace is trusted."""
        if self.trusted():
            return True
        with self._lock:
            running = [lang for lang, s in self._servers.items() if s.alive]
        for lang in running:
            self.stop(lang, "trust revoked")
        return False

    def server_for(self, language: str) -> Tuple[Optional[Server], Dict[str, Any]]:
        """The usable server, or (None, why). A crashed one is restarted here unless held — and
        a GET never starts one that was never started (`never-started`). Untrusted: every server
        is stopped first and the answer is `untrusted`."""
        if not self.recheck_trust():
            return None, {"state": "untrusted", "note": "this workspace is not trusted — the "
                                                        "graph layer answers"}
        from . import jobs as J       # 0.0.29 A: this job's answer is handed out only while trusted
        J.kept_while(self.trusted)
        with self._lock:
            srv = self._servers.get(language)
        if srv is None:
            return None, {"state": "never-started", "note": "the language server has not been "
                                                            "started in this window"}
        if srv.alive:
            return srv, {"state": srv.status()["state"]}
        if srv.stopping:
            return None, {"state": "stopped", "note": f"{srv.name} was stopped"}
        res = self.start(language)
        if res.get("started"):
            with self._lock:
                srv = self._servers[language]
            return srv, {"state": "restarted", "note": f"{srv.name} crashed and was restarted"}
        return None, {"state": "crashed", "note": res.get("note", ""), "error": res.get("error")}

    def stop(self, language: str, why: str = "stopped") -> bool:
        with self._lock:
            srv = self._servers.pop(language, None)
        if srv is None:
            return False
        srv.stop(why)
        return True

    def stop_all(self, why: str = "stopped") -> None:
        with self._lock:
            langs = list(self._servers)
        for lang in langs:
            self.stop(lang, why)

    def reap(self, now: Optional[float] = None) -> List[str]:
        """Shut down every server idle for `idle_s` (a question in flight counts as use)."""
        now = self.clock() if now is None else now
        with self._lock:
            idle = [lang for lang, s in self._servers.items()
                    if s.alive and not s._pending and now - s.last_used >= self.idle_s]
        for lang in idle:
            self.stop(lang, "idle")
        return idle

    def _ensure_reaper(self) -> None:
        with self._lock:
            if self._reaper is not None and self._reaper.is_alive():
                return
            self._reaper = threading.Thread(target=self._reap_loop, daemon=True,
                                            name="mokata-lsp-reaper")
            self._reaper.start()

    def _reap_loop(self) -> None:
        while True:
            time.sleep(min(REAP_TICK_S, max(1.0, self.idle_s / 4)))
            with self._lock:
                if not any(s.alive for s in self._servers.values()):
                    self._reaper = None
                    return
            self.recheck_trust()                     # a CLI --untrust stops servers within a tick
            self.reap()

    def status(self) -> Dict[str, Any]:
        self.recheck_trust()
        with self._lock:
            servers = [s.status() for s in self._servers.values()]
            for s in servers:
                s["restarts"] = self._restarts.get(s["language"], 0)
                s["held"] = self._held.get(s["language"])
                job = self.index_jobs.get(s["language"])
                s["index_job"] = getattr(job, "id", None)
        return {"servers": servers}


class _Lines:
    """Per-answer cache of file lines (a reference list names the same file many times)."""

    def __init__(self, root: str) -> None:
        self.root = root
        self._cache: Dict[str, List[str]] = {}

    def line(self, abspath: str, n0: int) -> str:
        lines = self._cache.get(abspath)
        if lines is None:
            try:
                lines = _inside_text(self.root, abspath).splitlines()
            except OSError:
                lines = []
            self._cache[abspath] = lines
        return lines[n0] if 0 <= n0 < len(lines) else ""


def location(root: str, loc: Any, lines: _Lines, snippet: bool = True) -> Optional[Dict[str, Any]]:
    """One LSP Location / LocationLink -> `{path, line, col, end_line, end_col, snippet, outside,
    abspath}` with 1-based positions and characters (not UTF-16 units). A location OUTSIDE the
    workspace (the stdlib, site-packages, typeshed — or anything a server names, a UNC share
    included) is reported with its path but NEVER read: no snippet, no column conversion
    (verification L1). None for a Location that is malformed — not an object, or a URI
    `urlsplit` cannot read (verify-G M-3: it RAISED and failed the whole answer); the caller
    skips it and COUNTS it."""
    if not isinstance(loc, dict):
        return None
    uri = loc.get("targetUri") or loc.get("uri") or ""
    if not _uri_ok(uri):
        return None
    rng = loc.get("targetSelectionRange") or loc.get("targetRange") or loc.get("range") or {}
    start, end = rng.get("start") or {}, rng.get("end") or {}
    abspath = from_uri(uri) or ""
    rel, outside = _rel(root, abspath) if abspath else (None, True)
    l0 = int(start.get("line", 0))
    text = lines.line(abspath, l0) if (abspath and snippet and not outside) else ""
    return {"path": rel if rel is not None else abspath, "abspath": abspath, "outside": outside,
            "line": l0 + 1, "col": char_col(text, int(start.get("character", 0))) if text else
            int(start.get("character", 0)) + 1,
            "end_line": int(end.get("line", l0)) + 1,
            "end_col": char_col(text, int(end.get("character", 0))) if text else
            int(end.get("character", 0)) + 1,
            "snippet": text.strip()[:300] if text else ""}


def hover_text(result: Any) -> str:
    """A Hover's contents as plain text (markdown kept as written; no HTML is produced)."""
    if not isinstance(result, dict):
        return ""
    c = result.get("contents")
    parts: List[str] = []
    for item in (c if isinstance(c, list) else [c]):
        if isinstance(item, str):
            parts.append(item)
        elif isinstance(item, dict):
            v = item.get("value")
            if isinstance(v, str):
                lang = item.get("language")
                parts.append(f"```{lang}\n{v}\n```" if lang else v)
    return "\n\n".join(p for p in parts if p).strip()


def symbols_flat(result: Any, lines: Optional[_Lines] = None) -> List[Dict[str, Any]]:
    """DocumentSymbol[] (hierarchical) or SymbolInformation[] -> `[{name, kind, line, end, depth,
    detail}]` in file order."""
    out: List[Dict[str, Any]] = []
    if not isinstance(result, list):
        return out

    def walk(items: List[Any], depth: int) -> None:
        for s in items:
            if not isinstance(s, dict):
                continue
            rng = s.get("selectionRange") or s.get("range") or (s.get("location") or {}).get("range") or {}
            full = s.get("range") or (s.get("location") or {}).get("range") or rng
            out.append({"name": str(s.get("name", "")), "kind": SYMBOL_KINDS.get(s.get("kind"), "symbol"),
                        "line": int((rng.get("start") or {}).get("line", 0)) + 1,
                        "end": int((full.get("end") or {}).get("line", 0)) + 1, "depth": depth,
                        "detail": str(s.get("detail") or s.get("containerName") or "")[:200]})
            kids = s.get("children")
            if isinstance(kids, list):
                walk(kids, depth + 1)
    walk(result, 0)
    out.sort(key=lambda s: (s["line"], s["depth"]))
    return out


SYMBOL_KINDS = {1: "file", 2: "module", 3: "namespace", 4: "package", 5: "class", 6: "method",
                7: "property", 8: "field", 9: "constructor", 10: "enum", 11: "interface",
                12: "function", 13: "variable", 14: "constant", 15: "string", 16: "number",
                17: "boolean", 18: "array", 19: "object", 20: "key", 21: "null", 22: "enum member",
                23: "struct", 24: "event", 25: "operator", 26: "type parameter"}
SEVERITY = {1: "error", 2: "warning", 3: "information", 4: "hint"}


def diagnostics_of(root: str, srv: Server, abspath: str, lines: _Lines) -> List[Dict[str, Any]]:
    out = []
    for d in srv.diagnostics.get(to_uri(abspath), []):
        if not isinstance(d, dict):
            continue
        rng = d.get("range") or {}
        start = rng.get("start") or {}
        l0 = int(start.get("line", 0))
        text = lines.line(abspath, l0)
        out.append({"line": l0 + 1, "col": char_col(text, int(start.get("character", 0))),
                    "end_line": int((rng.get("end") or {}).get("line", l0)) + 1,
                    "severity": SEVERITY.get(d.get("severity"), "information"),
                    "message": str(d.get("message", ""))[:1000],
                    "code": str(d.get("code")) if d.get("code") is not None else None,
                    "source": str(d.get("source") or srv.name)})
    out.sort(key=lambda d: (d["line"], d["col"]))
    return out


# ------------------------------------------------------------------------ the call hierarchy
def call_hierarchy_supported(srv: Server) -> bool:
    """Did the server's `initialize` reply advertise `callHierarchyProvider`? Nothing is asked of a
    server that did not."""
    caps = srv.capabilities if isinstance(srv.capabilities, dict) else {}
    return bool(caps.get("callHierarchyProvider"))


def _num_ok(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= _POS_MAX


def _pos_ok(p: Any) -> bool:
    return isinstance(p, dict) and _num_ok(p.get("line")) and _num_ok(p.get("character"))


def _range_ok(r: Any) -> bool:
    if not (isinstance(r, dict) and _pos_ok(r.get("start")) and _pos_ok(r.get("end"))):
        return False
    s, e = r["start"], r["end"]
    return (e["line"], e["character"]) >= (s["line"], s["character"])


def _uri_ok(uri: Any) -> bool:
    """A URI string `urlsplit` can read (verify-G M-1: `file://[abc/x` RAISES there, and one such
    item voided the whole answer). THE one URI check of a call answer; whether a parsed URI is a
    local file inside the repo is `_call_place`'s question, not this one."""
    if not isinstance(uri, str):
        return False
    try:
        urlsplit(uri)
    except ValueError:
        return False
    return True


def _item_ok(it: Any) -> bool:
    """A CallHierarchyItem a row can be built from — every field checked for shape: a server is
    never trusted for it (a malformed one is dropped and COUNTED by the caller)."""
    if not (isinstance(it, dict) and isinstance(it.get("name"), str) and _uri_ok(it.get("uri"))
            and _range_ok(it.get("range")) and _range_ok(it.get("selectionRange"))):
        return False
    rng, sel = it["range"], it["selectionRange"]
    inside = ((rng["start"]["line"], rng["start"]["character"])
              <= (sel["start"]["line"], sel["start"]["character"])
              and (sel["end"]["line"], sel["end"]["character"])
              <= (rng["end"]["line"], rng["end"]["character"]))
    return inside and (it.get("kind") is None or _num_ok(it.get("kind")))


class CallLines:
    """The lines a call answer shows, read BOUNDED: only regular files (a FIFO or device named by a
    server is never opened), streamed, keeping only the lines asked for — memory is O(rows), not
    O(file), so a 1M-line caller file costs one pass and its few lines. Lines split on `\n` with a
    trailing `\r` dropped (the viewer's rule, `usages.viewer_lines`; never `splitlines`, which
    breaks on form feed and U+2028 where LSP does not), each kept to CALL_LINE_MAX characters."""

    def __init__(self, root: str) -> None:
        self.root = root
        self._want: Dict[str, set] = {}
        self._got: Dict[str, Dict[int, str]] = {}

    def want(self, abspath: str, l0: int) -> None:
        self._want.setdefault(abspath, set()).add(l0)

    def load(self, checkpoint: Callable[[], None] = lambda: None) -> None:
        from .diffs import contained_fh
        for abspath, wanted in self._want.items():
            checkpoint()
            got: Dict[int, str] = {}
            self._got[abspath] = got
            rel, outside = _rel(self.root, abspath)
            if outside or not rel or rel == ".":
                continue
            try:
                last = max(wanted)
                with contained_fh(self.root, rel) as fh:
                    n = 0
                    while n <= last:
                        # at most CALL_LINE_BYTES of a line are held: a one-line minified bundle
                        # is skipped through in pieces, never read whole (verify-G L-3)
                        raw = fh.readline(CALL_LINE_BYTES)
                        if not raw:
                            break
                        if n in wanted:
                            got[n] = raw.rstrip(b"\n").rstrip(b"\r").decode(
                                "utf-8", "replace")[:CALL_LINE_MAX]
                        while not raw.endswith(b"\n"):
                            raw = fh.readline(CALL_LINE_BYTES)
                            if not raw:
                                break
                        n += 1
            except OSError:
                continue

    def line(self, abspath: str, l0: int) -> Optional[str]:
        """The line, or None when it was not read (not a regular file, unreadable, past its end)."""
        return self._got.get(abspath, {}).get(l0)


def _call_place(root: str, it: Dict[str, Any]) -> Tuple[str, Optional[str], bool]:
    """(abspath, repo-relative name or None, outside?) of an item's URI — no file is read here."""
    abspath = from_uri(it["uri"]) or ""
    rel, outside = _rel(root, abspath) if abspath else (None, True)
    return abspath, rel, outside


def call_row(root: str, it: Dict[str, Any], lines: CallLines) -> Dict[str, Any]:
    """One CallHierarchyItem as a row the page may see: name (clipped), kind, path:line:col at its
    `selectionRange` start (1-based CHARACTERS, converted on the real line), snippet. An item
    OUTSIDE the workspace is shown (`shown`: its path, or the raw URI for a host/UNC one) and never
    read. The item itself — its `data` included — is NOT in the row."""
    abspath, rel, outside = _call_place(root, it)
    start = it["selectionRange"]["start"]
    l0, units = start["line"], start["character"]
    text = lines.line(abspath, l0)        # None for an outside item: `call_edges` never asked for it
    if text is not None:
        col = char_col(text, units)
        exact = not (len(text) >= CALL_LINE_MAX and col > len(text))
    else:
        col, exact = units + 1, False
    detail = it.get("detail")
    return {"name": it["name"][:300], "kind": SYMBOL_KINDS.get(it.get("kind"), "symbol"),
            "detail": detail[:200] if isinstance(detail, str) else "",
            "path": rel or "", "shown": (rel or abspath or it["uri"])[:200], "outside": outside,
            "line": l0 + 1, "col": col, "col_exact": exact,
            "snippet": text.strip()[:300] if text else ""}


def call_edges(root: str, srv: Server, uri: str, pos: Dict[str, int], direction: str,
               recheck: Callable[[], bool], checkpoint: Callable[[], None] = lambda: None,
               cap: int = CALLS_MAX) -> Dict[str, Any]:
    """`prepareCallHierarchy` at `pos`, then `incomingCalls` (`direction="in"`) or `outgoingCalls`
    (`"out"`) for each prepared item (overloads: each its own group, at most CALLS_ITEMS_MAX asked).
    `recheck()` (the host's trust re-read) runs before EVERY request: False -> `{"revoked": True}`
    and nothing more is sent. Rows: at most `cap` across all groups; each group carries the EXACT
    count of well-formed entries the server sent (`total`) and how many malformed ones were
    dropped (`skipped`). Every server value is shape-checked; the items go back to the server
    untouched and never into the result."""
    method = CALL_DIRECTIONS[direction]
    key = "from" if direction == "in" else "to"
    if not recheck():
        return {"revoked": True}
    checkpoint()
    prep = srv.request("textDocument/prepareCallHierarchy",
                       {"textDocument": {"uri": uri}, "position": pos}, silence=CALLS_SILENCE_S)
    skipped = 0
    raw = prep if isinstance(prep, list) else [] if prep is None else None
    if raw is None:
        skipped, raw = 1, []
    items = [it for it in raw if _item_ok(it)]
    skipped += len(raw) - len(items)
    asked = items[:CALLS_ITEMS_MAX]
    picked: List[Tuple[Dict[str, Any], List[Tuple[Dict[str, Any], int]], int, int]] = []
    budget = cap
    for it in asked:
        if not recheck():
            return {"revoked": True}
        checkpoint()
        res = srv.request(method, {"item": it}, silence=CALLS_SILENCE_S)
        entries = res if isinstance(res, list) else [] if res is None else None
        g_skipped = 0
        if entries is None:
            g_skipped, entries = 1, []
        good: List[Tuple[Dict[str, Any], int]] = []
        total = 0
        for i, e in enumerate(entries):
            if i % 5000 == 0:
                checkpoint()
            if not (isinstance(e, dict) and _item_ok(e.get(key))
                    and isinstance(e.get("fromRanges"), list)):
                g_skipped += 1
                continue
            total += 1
            if len(good) < budget:
                good.append((e[key], sum(1 for r in e["fromRanges"] if _range_ok(r))))
        budget -= len(good)
        skipped += g_skipped
        picked.append((it, good, total, g_skipped))
    lines = CallLines(root)
    for it, good, _t, _s in picked:
        for x in [it] + [g for g, _n in good]:
            abspath, _rel_, outside = _call_place(root, x)
            if not outside:
                lines.want(abspath, x["selectionRange"]["start"]["line"])
    lines.load(checkpoint)
    groups = []
    for it, good, total, g_skipped in picked:
        rows = [dict(call_row(root, x, lines), calls=n) for x, n in good]
        groups.append({"item": call_row(root, it, lines), "rows": rows, "total": total,
                       "truncated": len(rows) < total, "skipped": g_skipped})
    return {"groups": groups, "items_named": len(items), "items_asked": len(asked),
            "skipped": skipped, "callable": bool(items)}
