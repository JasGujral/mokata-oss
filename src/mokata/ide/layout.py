"""The IDE layout — panel sizes, which groups show, and the "what's new" note the person dismissed — persisted per
workspace on the SERVER (0.0.32 H5c: doc 114 IDE-14, REL-6; doc 84 `IDE-RESIZABLE-PANELS`, `IDE-SPLIT-WORKSPACE`).

WHERE. `<repo>/.mokata/temp_local/ide/layout.json`, beside `workspace.json` (the tabs), so a relaunch, a reload or a
second browser shows the same sizes: per workspace, never per browser. Its own file, its own route (`/api/layout`):
one owner per file — the tabs' save never carries, drops or races these keys. On a repo mokata has not set up nothing
is written (the P39 rule `workspace.py` states): the layout lives in this server's memory and the answer says
`persisted: false`.

THREE STATES (doc 85 §7g), said in every read's `state`:
  saved     a layout file was read;
  absent    there is none yet — the defaults show;
  refused   a file mokata cannot read as its own (not JSON, not an object, another schema, too large) was MOVED ASIDE
            (`state.set_aside`, never deleted, never overwritten) and named in `note`; the defaults show.

BOUNDED. Only the keys below are kept; every size is clamped to `[MIN_PX, MAX_PX]`; the layout is one of `LAYOUTS`;
`seen` is a version string of at most 40 characters. Anything else is dropped.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import json
import os
import re
import sys
from typing import Any, Dict, Optional, Tuple

SCHEMA = 1
FILE_NAME = "layout.json"
MAX_BYTES = 4096
MIN_PX = 120
MAX_PX = 4000
#: The splitters a layout remembers: the side panel, the inspector, the Claude group (side by side), the Claude group
#: (stacked: the terminal drawer's height).
SIZES = ("left", "insp", "claude", "term")
#: files only · files and Claude side by side · files over Claude (the drawer) · Claude only.
LAYOUTS = ("files", "side", "stacked", "claude")
DEFAULT_LAYOUT = "stacked"
STATE_SAVED, STATE_ABSENT, STATE_REFUSED = "saved", "absent", "refused"
_VERSION = re.compile(r"^\d+\.\d+\.\d+$")

#: The layout of each repo mokata does not govern: kept for this server's life only (P39).
_MEMORY: Dict[str, Dict[str, Any]] = {}


def layout_path(root: str) -> str:
    from .workspace import workspace_path
    return os.path.join(os.path.dirname(workspace_path(root)), FILE_NAME)


def empty() -> Dict[str, Any]:
    return {"schema": SCHEMA, "sizes": {}, "layout": DEFAULT_LAYOUT, "seen": None}


def normalize(doc: Any) -> Dict[str, Any]:
    """The kept keys of `doc`, each bounded. Never raises."""
    d = doc if isinstance(doc, dict) else {}
    out = empty()
    sizes = d.get("sizes") if isinstance(d.get("sizes"), dict) else {}
    for k in SIZES:
        v = sizes.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v:
            out["sizes"][k] = int(max(MIN_PX, min(MAX_PX, round(v))))
    if d.get("layout") in LAYOUTS:
        out["layout"] = d["layout"]
    seen = d.get("seen")
    out["seen"] = seen if isinstance(seen, str) and _VERSION.match(seen) else None
    return out


def merge(cur: Dict[str, Any], change: Any) -> Dict[str, Any]:
    """`cur` with the keys `change` names replaced (sizes merge key by key), normalised."""
    c = change if isinstance(change, dict) else {}
    out = dict(cur)
    if isinstance(c.get("sizes"), dict):
        out["sizes"] = {**cur.get("sizes", {}), **c["sizes"]}
    for k in ("layout", "seen"):
        if k in c:
            out[k] = c[k]
    return normalize(out)


def _memory_key(root: str) -> Optional[str]:
    from .statedir import governed
    return None if governed(root) else os.path.normcase(os.path.realpath(os.path.abspath(root)))


def persisted(root: str) -> bool:
    """Whether a save reaches disk (a governed repo) or only this server's memory."""
    return _memory_key(root) is None


def load(root: str) -> Tuple[Dict[str, Any], str, str]:
    """`(layout, state, note)` — `state` is one of the three above."""
    mem = _memory_key(root)
    if mem is not None:
        got = _MEMORY.get(mem)
        return (normalize(got), STATE_SAVED, "") if got is not None else (empty(), STATE_ABSENT, "")
    path = layout_path(root)
    try:
        with open(path, "rb") as fh:
            raw = fh.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return empty(), STATE_ABSENT, ""
    except OSError as exc:
        return empty(), STATE_REFUSED, f"could not read {path}: {exc}"
    why = ""
    doc: Any = None
    if len(raw) > MAX_BYTES:
        why = f"larger than {MAX_BYTES} bytes"
    else:
        try:
            doc = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            why = f"not JSON ({exc.__class__.__name__})"
    if not why and not isinstance(doc, dict):
        why = "not a JSON object"
    if not why and doc.get("schema") != SCHEMA:
        why = f"schema {doc.get('schema')!r}, this mokata reads schema {SCHEMA}"
    if not why:
        return normalize(doc), STATE_SAVED, ""
    from ..state import set_aside
    try:
        kept = f"moved aside to {set_aside(path)}"
    except OSError as exc:
        kept = f"could not move it aside ({type(exc).__name__}); it is left as it was"
    msg = f"mokata ide: refused the saved layout {path}: {why}; {kept}. The default layout shows."
    try:
        sys.stderr.write(msg + "\n")
    except (OSError, ValueError):                              # pragma: no cover — no stderr
        pass
    return empty(), STATE_REFUSED, msg


def save(root: str, doc: Any) -> Dict[str, Any]:
    """Normalise and write atomically. Returns what was written. Raises OSError if the file cannot be written."""
    clean = normalize(doc)
    mem = _memory_key(root)
    if mem is not None:
        _MEMORY[mem] = clean
        return clean
    path = layout_path(root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp-{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(clean, indent=1, sort_keys=True) + "\n")
    os.replace(tmp, path)
    return clean


# ------------------------------------------------------------------------------- what's new (REL-6)
#: The shipped copy of the Releases page (`docs/releases.md`); a test holds it byte-equal to the page.
RELEASES_COPY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "releases.md")
_HEADING = re.compile(r"^## (\d+\.\d+\.\d+) — (\d{4}-\d{2}-\d{2})\s*$")
#: show: an entry for the running version, not yet dismissed · seen: dismissed · none: the page has no entry for this
#: version (a development build) · unreadable: the shipped copy could not be read · not_saved: this repo's layout is
#: memory-only (an ungoverned repo), so a dismissal could not be kept and the note is NOT shown (it would repeat).
WN_SHOW, WN_SEEN, WN_NONE, WN_UNREADABLE, WN_NOT_SAVED = "show", "seen", "none", "unreadable", "not_saved"


def release_entry(text: str, version: str) -> Optional[Dict[str, str]]:
    """The Releases-page entry for `version`: `{version, date, markdown}` (the heading's body, up to the next `## `),
    or None when the page has none."""
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        m = _HEADING.match(ln)
        if m and m.group(1) == version:
            body = []
            for nxt in lines[i + 1:]:
                if nxt.startswith("## "):
                    break
                body.append(nxt)
            return {"version": version, "date": m.group(2), "markdown": "\n".join(body).strip() + "\n"}
    return None


def whats_new(root: str, version: str, path: str = RELEASES_COPY) -> Dict[str, Any]:
    """The note to show once after an upgrade: `{state, version, entry}` (entry only when `state` is show)."""
    out: Dict[str, Any] = {"state": WN_NONE, "version": version, "entry": None}
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError as exc:
        out.update(state=WN_UNREADABLE, note=f"could not read the release notes: {type(exc).__name__}")
        return out
    entry = release_entry(text, version)
    if entry is None:
        return out
    if not persisted(root):
        out["state"] = WN_NOT_SAVED
        return out
    doc, state, _note = load(root)
    if state == STATE_REFUSED:
        out["state"] = WN_NOT_SAVED
        return out
    if doc.get("seen") == version:
        out["state"] = WN_SEEN
        return out
    out.update(state=WN_SHOW, entry=entry)
    return out


__all__ = ["SCHEMA", "SIZES", "LAYOUTS", "DEFAULT_LAYOUT", "MIN_PX", "MAX_PX", "layout_path", "empty", "normalize",
           "merge", "persisted", "load", "save", "release_entry", "whats_new"]
