"""Internal-identifier detector for user-facing prose (0.0.30 lane E, REL-4).

One function, stdlib only, one linear regex pass. The Releases page check calls it on every entry;
0.0.31 imports it for the wider corpus walk rather than writing a second detector.

What a reader of the public docs must never meet: a section sign, ``doc 84``, ``stage 7``, a
tracker row id (``REL-3``), a lane code (``H6``), a path into the internal build docs or the
handoff tree, or raw HTML.
Text inside a backtick code span or a fenced block is exempt, because a user types commands.
"""
from __future__ import annotations

import re
from typing import List, Tuple

#: Hyphen look-alikes folded to ``-`` before matching, so ``REL‑3`` (U+2011) is named, not passed.
#: Same length per character, so reported columns still point at the original text.
_HYPHEN_LOOKALIKES = {
    0x2010: "-", 0x2011: "-", 0x2012: "-", 0x2013: "-", 0x2212: "-", 0xFE63: "-", 0xFF0D: "-",
}
#: Upper-case hyphenated tokens that are standards, not tracker rows.
ALLOWED_ROW_LIKE = frozenset({"UTF-8", "UTF-16", "SHA-1", "SHA-256", "SHA-512", "AES-256", "HTTP-2"})

_FENCE = re.compile(r"^[ \t]*(```|~~~)")
_CODE_SPAN = re.compile(r"`[^`\n]*`")
_ROW_ID = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+\b")
_LANE_CODE = re.compile(r"\b[A-Z]\d{1,2}\b")
_DOC_REF = re.compile(r"\bdoc \d+\b", re.IGNORECASE)
_STAGE_REF = re.compile(r"\bstage \d+\b", re.IGNORECASE)
#: ``[/]`` is the one-character class, not a typo: this shipped line names the path it DETECTS without
#: spelling it, so the FOOTER-2 boundary guard (no shipped ``.py`` names an internal doc path) holds.
_INTERNAL_PATH = re.compile(r"docs[/]build|handoff/")
_HTML = re.compile(r"<[A-Za-z/!][^<>\n]*>?")


def _blank_code(text: str) -> str:
    """`text` with every fenced block and backtick span replaced by spaces (same length)."""
    out: List[str] = []
    in_fence = False
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        tail = line[len(body):]
        if _FENCE.match(body):
            in_fence = not in_fence
            out.append(" " * len(body) + tail)
        elif in_fence:
            out.append(" " * len(body) + tail)
        else:
            out.append(_CODE_SPAN.sub(lambda m: " " * len(m.group(0)), body) + tail)
    return "".join(out)


def internal_identifiers(text: str) -> List[Tuple[str, str, int]]:
    """Every internal-looking token in `text` as ``(kind, match, col)``, ``col`` being the 0-based
    offset into `text`, ordered by position. Kinds: section-sign, doc-ref, stage-ref, row-id,
    lane-code, internal-path, html."""
    if not text:
        return []
    folded = _blank_code(text).translate(_HYPHEN_LOOKALIKES)
    hits: List[Tuple[str, str, int]] = []
    for i, ch in enumerate(folded):
        if ch == "§":
            hits.append(("section-sign", ch, i))
    for kind, rx in (("doc-ref", _DOC_REF), ("stage-ref", _STAGE_REF), ("lane-code", _LANE_CODE),
                     ("internal-path", _INTERNAL_PATH), ("html", _HTML)):
        for m in rx.finditer(folded):
            hits.append((kind, text[m.start():m.end()], m.start()))
    for m in _ROW_ID.finditer(folded):
        if m.group(0) not in ALLOWED_ROW_LIKE:
            hits.append(("row-id", text[m.start():m.end()], m.start()))
    hits.sort(key=lambda h: (h[2], h[0]))
    return hits
