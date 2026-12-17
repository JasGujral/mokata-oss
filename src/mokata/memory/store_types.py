"""The memory store's vocabulary: its errors (`MemoryError`, `MemoryDisabledError`), its result records (`WriteResult`,
`HealingResult`, `PromoteResult`, `ScopePromoteResult`, `ReviewResult`), the read/write counters (`MemoryStats`,
`merge_counters`), the journal op labels and the lazy graph scorer.

Moved out of `memory/store.py` verbatim (0.0.31 X2b, SX-9): a pure move, no behaviour change. `MemoryStore` and the
mixins that carry its methods import these names.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations
from ..swallow import swallowed

from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple
from .item import MEMORY_TYPES
from .item import MemoryItem
from ..errors import MokataError

MEMORY_SETTINGS_KEY = "memory"     # manifest.settings["memory"] = {type: bool}
MEMORY_STATS_KEY = "memory_stats"  # StateStore key


# TM.S5c — the journal op labels (mirror team_journal.OP_*), passed per team-mode call site so the
# flush's compare-and-set picks the right operation: put = believed-new INSERT, update = revision-
# guarded UPDATE, delete = revision-guarded DELETE (a PRUNE never hard-deletes a shared row).
_OP_PUT = "memory_put"
_OP_UPDATE = "memory_update"
_OP_DELETE = "memory_delete"


# Stage 71a — sentinel: "scope to the CURRENT project" (the default). Distinct from ALL_PROJECTS
# (None → span all) and from a concrete project-id string, so from_surface can tell them apart.
_PROJECT_CURRENT = object()


class MemoryError(MokataError):
    pass


class MemoryDisabledError(MemoryError):
    """Raised on an attempt to write a memory type that is toggled off (C9)."""


def enabled_memory_types(manifest: Any) -> Tuple[str, ...]:
    """The memory types that are live (C9). Default-on: a type with no explicit toggle
    is enabled. The whole 'memory' layer being off disables every type."""
    if not manifest.layer_enabled("memory"):
        return ()
    settings = manifest.setting(MEMORY_SETTINGS_KEY, {}) or {}
    return tuple(t for t in MEMORY_TYPES if settings.get(t, True))


# -------------------------------------------------------------- instrumentation (C8)
@dataclass
class MemoryStats:
    reads: int = 0
    writes: int = 0

    @property
    def ratio(self) -> float:
        if self.writes == 0:
            return float(self.reads)
        return self.reads / self.writes

    def to_dict(self) -> Dict[str, int]:
        return {"reads": self.reads, "writes": self.writes}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "MemoryStats":
        return cls(reads=int(d.get("reads", 0)), writes=int(d.get("writes", 0)))

    def log_line(self) -> str:
        return (f"memory read/write ratio: {self.ratio:.2f} "
                f"({self.reads} reads / {self.writes} writes)")


def merge_counters(current: Any, *, reads: int = 0, writes: int = 0) -> Dict[str, Any]:
    """Add the deltas to `memory_stats` AND KEEP EVERY OTHER KEY. Pure; the mutator body.

    The whole content of this function is the sentence `_persist_stats` was missing for five
    releases: a `StateStore.update` mutator returns the file's ENTIRE new value, so a literal
    naming only the keys the caller came to change deletes the rest. There was nothing else in
    the file to delete, so the defect was latent rather than observed — and H-2's `calibration`
    section (`govern.calibration.CALIBRATION_STATS_KEY`) is the sibling that made it real.

    Extracted rather than inlined so BOTH writers of this one file are the same shape and a test
    can RUN this instead of reading the lambda it lives in: `govern.calibration.merged_stats` is
    the other half, and each one preserves what the other wrote."""
    base: Dict[str, Any] = dict(current) if isinstance(current, dict) else {}
    try:
        prev_reads = int(base.get("reads", 0) or 0)
    except (TypeError, ValueError):
        prev_reads = 0
    try:
        prev_writes = int(base.get("writes", 0) or 0)
    except (TypeError, ValueError):
        prev_writes = 0
    base["reads"] = prev_reads + int(reads)
    base["writes"] = prev_writes + int(writes)
    return base


@dataclass
class WriteResult:
    item: Optional[MemoryItem]
    committed: bool
    aborted: bool
    message: str
    blocked: bool = False        # True when a secret was detected and the write was hard-blocked
    # D6 — True when THIS BUILD refused the write: the doc is newer than the doc schema it speaks,
    # so rewriting it would drop fields it cannot read. Distinct from `blocked` (a secret) and from
    # a plain abort (the human declined) — reporting a client refusal as "you declined" would be
    # the quiet lie CM.S2/D5 exist to kill. Nothing was written; the doc is untouched.
    refused: bool = False
    # R5 — the write-time overlap with an existing entry ("4/5 (kind, subject, …)"), "" for none,
    # and whether the write therefore UPDATED that entry in place instead of adding a new one.
    overlap: str = ""
    updated_existing: bool = False


@dataclass
class HealingResult:
    changed: bool
    aborted: bool = False
    message: str = ""
    item: Optional[MemoryItem] = None
    blocked: bool = False        # True when a secret was detected and the change was hard-blocked
    refused: bool = False        # D6 — this build may not rewrite the doc (see WriteResult.refused)


@dataclass
class PromoteResult:
    """TM.S7 — the outcome of a gated enforcement PROMOTION/demotion (binding change only)."""
    changed: bool
    aborted: bool = False
    message: str = ""
    item: Optional[MemoryItem] = None
    old: str = ""                # enforcement before
    new: str = ""                # enforcement after
    direction: str = ""          # "promote" | "demote" | "unchanged"


@dataclass
class ScopePromoteResult:
    """TM.S10 — the outcome of a gated SCOPE promotion (broadening an item's audience, doc 52 M-2).
    SEPARATE from the S7 enforcement-level promotion; both are human-gated + ledgered."""
    changed: bool
    aborted: bool = False
    message: str = ""
    item: Optional[MemoryItem] = None
    old: str = ""                # scope level before (narrower)
    new: str = ""                # scope level after (broader)


@dataclass
class ReviewResult:
    """TM.S11 — the outcome of a review-workflow step (propose / transition / rollback, doc 62 §6).
    `state` is the resulting review state; `item` is the proposal touched. Every step is human-gated
    + ledgered; a refused step (illegal transition, self-approval, missing role) sets `aborted`."""
    ok: bool
    aborted: bool = False
    message: str = ""
    item: Optional[MemoryItem] = None
    state: str = ""              # the review state after the step (draft|in-review|approved|…)


def _default_confirm(text: str) -> bool:
    # PRE-SIMP (0.0.15) — the default confirm callable. `read_yes_no` (the terminal prompt, an L4
    # surface concern) is imported LAZILY here so this L2 domain module carries NO module-top import
    # of the prompt/UI layer (LAYER-LINT's seed). Same prompt text, byte-identical behaviour.
    from ..prompt import read_yes_no
    return read_yes_no(text, "Approve?")


class _LazyLiveGraphScorer:
    """The live graph tier, resolved on its FIRST call (0.0.26 O12): `make_graph_scorer`'s graph
    lookups run only when the recall has an item to score. Same ranking as an eager scorer — an
    unresolved or failed graph scores every item 0.0, which `tiered_recall` reads exactly as an
    absent tier."""

    def __init__(self, layer: Any, query: str) -> None:
        self._layer = layer
        self._query = query
        self._resolved = False
        self._scorer: Any = None

    def __call__(self, query: str, item: Any) -> float:
        if not self._resolved:
            self._resolved = True
            try:
                from ..knowledge import make_graph_scorer
                self._scorer = make_graph_scorer(self._layer, self._query)
            except Exception:
                swallowed()
                self._scorer = None
        return self._scorer(query, item) if self._scorer is not None else 0.0


def _current_run() -> str:
    """G3-EVIDENCE — the run this ledger row belongs to (`session.current_run_id`), so a committed
    run record can export it. Imported late: the session module must not load at import time here."""
    from ..session import current_run_id
    return current_run_id()
