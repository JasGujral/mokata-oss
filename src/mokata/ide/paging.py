"""Every list the window shows, paged by ONE door (0.0.32 H7b, doc 114 ST-6).

A list route answers one page — at most `PAGE_MAX` rows — and says where it is: `offset`, `limit`,
`total` and `next` (the offset of the following page, or None at the end). Every row is reachable by
asking again with `next`; nothing is silently cut. The model is `/api/sessions/list`
(`sessions.page`), whose page size this module now owns.

`offset` is counted from the start of the list in the order the route returns it. A route whose
newest rows sit at the END (the timeline, oldest first) answers its newest page when no `offset` is
asked (`tail=True`), so the default view is what it was, and older pages are one `offset` away.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .web import BadRequest

#: The most rows one answer carries, on every paged route.
PAGE_MAX = 200
#: The largest offset a request may name (a bound on the integer parse, not on the list).
OFFSET_MAX = 10 ** 7


def _whole(raw: str, name: str, lo: int, hi: int) -> int:
    try:
        n = int(raw)
    except ValueError:
        raise BadRequest(f"{name} must be a whole number") from None
    return max(lo, min(hi, n))


def args(request: Any, q: Callable[[Any, str], str],
         default_limit: int = PAGE_MAX) -> Tuple[Optional[int], int]:
    """`(offset, limit)` from the request's query: offset None when not asked; limit clamped to
    1..PAGE_MAX. A value that is not a whole number is a 400 at once."""
    raw_off, raw_lim = q(request, "offset") or "", q(request, "limit") or ""
    offset = _whole(raw_off, "offset", 0, OFFSET_MAX) if raw_off else None
    limit = _whole(raw_lim, "limit", 1, PAGE_MAX) if raw_lim else min(PAGE_MAX, default_limit)
    return offset, limit


def window(items: Sequence[Any], offset: Optional[int], limit: int, *,
           tail: bool = False) -> Tuple[List[Any], Dict[str, Any]]:
    """One page of `items` and the facts that place it. `limit` is clamped to PAGE_MAX here too, so
    no caller can answer more than a page whatever it passes."""
    limit = max(1, min(PAGE_MAX, int(limit)))
    total = len(items)
    if offset is None:
        offset = max(0, total - limit) if tail else 0
    offset = max(0, int(offset))
    shown = list(items[offset:offset + limit])
    end = offset + len(shown)
    return shown, {"offset": offset, "limit": limit, "total": total,
                   "next": end if end < total else None}


__all__ = ["PAGE_MAX", "OFFSET_MAX", "args", "window"]
