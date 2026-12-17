"""RT-7 — the one-line routing hint on the prompt hook (0.0.31 R1).

`hint_for(root, prompt, session)` answers ``(line | None, Answer | None)``. A line is offered only
when ALL of these hold:

* the prompt is not a `/` command (the user already chose one);
* it is the session's first prompt, or the bound run's stage moved since the last stamp;
* the router answers ``match`` (floor AND margin — an absent suggestion is a correct turn);
* the top unit is not the current stage's own unit, and was not hinted earlier in this session.

The stamp ``{stage, units}`` lives on the session's index row and is read and written under that
row's lock (`session_index._update`), so two prompts racing in one session cannot both hint.
The hook path reads only the bound run's stage (`skill_router.hook_context`) and the packaged
router index: never `hints.derive`, never git.

The default (`settings.route.hint`) is D29's: on only while the verifier's held-out set measures
false hints <= 5 % of off-topic turns and precision >= 90 % (`test_r1_hint` reds otherwise).
"""
from __future__ import annotations

from typing import Any, Optional, Tuple

#: The hint's own wall-clock budget on the prompt hook; over it, no line (never a late one).
ROUTE_HINT_BUDGET_SECS = 0.25
#: `settings.route.hint`'s shipped default (mirrored by `config_wizard.SETTINGS`, checked by test).
DEFAULT = "on"
STAMP_KEY = "route_hint"
_PREFIX = "mokata: this looks like "


def enabled(root: str, surface: Any = None) -> bool:
    """`settings.route.hint` (`on` | `off`). An unreadable manifest is NOT read as the default: it
    raises, and the hook's `_bounded` turns that into "no line" — off, never a silent `on`."""
    if surface is None:
        from .config import Surface
        surface = Surface.load(root)
    s = surface.manifest.setting("route", {}) or {}
    val = s.get("hint", DEFAULT) if isinstance(s, dict) else DEFAULT
    return str(val).strip().lower() not in ("off", "false", "0", "no")


def format_line(answer: Any, catalog: Optional[dict] = None) -> str:
    """``mokata: this looks like <invocation> — <for line> (matched: <prompt words>)``."""
    from . import catalog as _catalog
    cat = catalog if catalog is not None else _catalog.load()
    top = answer.candidates[0]
    unit = cat["units"][top["name"]]
    matched = ""
    for part in (top.get("why") or "").split("; "):
        if part.startswith("matched: "):
            matched = part[len("matched: "):]
    tail = f" (matched: {matched})" if matched else ""
    return f"{_PREFIX}{top['invocation']} — {unit.get('for', '').rstrip('.')}{tail}"


def hint_for(root: str, prompt: str, session: Optional[str], *, surface: Any = None,
             catalog: Optional[dict] = None) -> Tuple[Optional[str], Optional[Any]]:
    """The hint line for this prompt, or None, and the router's answer when it ran."""
    text = (prompt or "").strip()
    if not text or text.startswith("/") or not isinstance(session, str) or not session.strip():
        return None, None
    if not enabled(root, surface):
        return None, None
    from .session_index import _update, hook_time
    from .skill_router import MATCH, hook_context, route
    ctx = hook_context(root, session)
    box: dict = {"line": None, "answer": None}

    def change(rec: dict) -> Optional[bool]:
        stamp = rec.get(STAMP_KEY)
        stamp = stamp if isinstance(stamp, dict) else None
        if stamp is not None and stamp.get("stage", "") == ctx.stage:
            return False                      # same stage as last time: not eligible
        units = list(stamp.get("units", [])) if stamp else []
        answer = route(text, ctx, catalog)
        box["answer"] = answer
        if answer.status == MATCH:
            top = answer.candidates[0]["name"]
            if top != ctx.stage and top not in units:
                box["line"] = format_line(answer, catalog)
                units.append(top)
        rec[STAMP_KEY] = {"stage": ctx.stage, "units": units}
        return None

    if not _update(root, session, change, hook_time()):
        return None, box["answer"]            # no stamp written: never a line that could repeat
    if box["line"]:
        from .route_ledger import record_suggested       # 0.0.31 X1 (RT-10): the unit, by name
        record_suggested(root, box["answer"].candidates[0]["name"], "hook")
    return box["line"], box["answer"]
