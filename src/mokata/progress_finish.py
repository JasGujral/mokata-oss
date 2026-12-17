"""The per-run finish index (0.0.31 X1, SX-7): one durable state file per finished run.

Moved out of `progress_events` by a pure move (0.0.31 X1 fix round 1, M4: the size limit).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Tuple

from .errors import MokataError


#: 0.0.31 X1 (SX-7, M2) — one durable state file PER RUN records its finish, so a finish never slides
#: out of the log's bounded backward scan and two windows finishing two runs never share a
#: read-modify-write. Written by `record_run_finished` (the one door) and by the human-approved
#: idle retire. Never migrated, never deleted by mokata.
FINISH_PREFIX = "run_finished__"


def write_finish_index(store: Any, run_id: str, landing: str, at: str) -> None:
    """Write `run_finished__<run>` = {landing, at, by}. Atomic per file (`StateStore.write`)."""
    from .session import actor
    store.write(FINISH_PREFIX + run_id, {"landing": landing, "at": at, "by": actor()})


def read_finish_index(state_root: str) -> Tuple[Dict[str, str], List[str]]:
    """({run: at} for every readable finish, [runs whose finish file is unreadable]). One listing."""
    from .state import StateStore
    found: Dict[str, str] = {}
    bad: List[str] = []
    try:
        names = [n for n in os.listdir(state_root)
                 if n.startswith(FINISH_PREFIX) and n.endswith(".json")]
    except OSError:
        return found, bad
    store = StateStore(state_root)
    for n in names:
        run = n[len(FINISH_PREFIX):-len(".json")]
        try:
            data = store.read(n[:-len(".json")])
        except (OSError, ValueError, MokataError):
            data = None                    # unreadable counts as unfinished, and is listed
        if isinstance(data, dict) and isinstance(data.get("at"), str):
            found[run] = data["at"]
        else:
            bad.append(run)
    return found, sorted(bad)
