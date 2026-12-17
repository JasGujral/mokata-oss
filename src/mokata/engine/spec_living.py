"""0.0.31 — the spec change form, read as a LIVING VIEW (ruling D31).

A criterion of a change to existing behaviour says how it changes the record: `added` (the default),
`modified` or `removed`, and a modified/removed one names the landed criterion it replaces in
`supersedes: "<run_id>/<ac_id>"`. Once the superseding run LANDS (its newest `run_finished` event
says `merged`, `pr` or `kept`), the old criterion stops binding. A `discarded` landing, no finish
event, or a supersede from the criterion's OWN run changes nothing.

This is a derived READ, never a rewrite: a spec on disk is user-owned data (`.mokata/specs/`, the
run-state corpus), so nothing here writes, reorders or edits one. Every reader of prior specs in
`src/` goes through this module's doors — `corpus(store)`, `committed(root)`, `views(store, root)` —
and only this module may call the two raw loaders (`load_spec_corpus`, `load_committed`); a test
derives that from the source tree and reds on a new direct caller.

Landing on a checkout with NO run state at all (a CI clone): the run-state event log does not
travel with the repository, but the committed spec does. There, a superseder read from a committed
spec in the checked-out tree counts as landed — the tree carries it. When an event log exists, the
event alone decides.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import copy
import dataclasses
import os
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

#: The landings after which a superseded criterion stops binding (`progress_events.LANDINGS`).
LANDED = ("merged", "pr", "kept")


def ref_of(run_id: str, ac_id: str) -> str:
    return f"{run_id}/{ac_id}"


def split_ref(ref: str) -> Tuple[str, str]:
    """`<run_id>/<ac_id>` split on the LAST `/` (a run id may hold one; a criterion id may not).
    Raises ValueError on a side that is empty or padded — a reference is matched exactly, never
    normalised into a match."""
    run, sep, ac = str(ref).rpartition("/")
    if not sep or not run or not ac or ref != ref.strip() or run != run.strip() \
            or ac != ac.strip():
        raise ValueError(f"`supersedes` {ref!r} must be `<run_id>/<criterion_id>`")
    return run, ac


def _superseders(groups: Sequence[Sequence[Any]]) -> Dict[str, Set[Tuple[str, bool]]]:
    """{old criterion ref: {(superseding run, read from a committed spec)}}."""
    out: Dict[str, Set[Tuple[str, bool]]] = {}
    for specs in groups:
        for sp in specs:
            run = getattr(sp, "run_id", "") or ""
            for c in sp.criteria:
                if run and c.supersedes and c.change in ("modified", "removed"):
                    out.setdefault(c.supersedes, set()).add((run, bool(sp.committed)))
    return out


def landings(runs: Set[str], state_root: Optional[str]) -> Optional[Dict[str, str]]:
    """{run: landing of its NEWEST `run_finished`} for the runs asked about; None when there is no
    event log at all. One newest-first pass, no byte cap, stopping once every run is answered."""
    from ..progress_events import RUN_FINISHED, ProgressLog
    if not state_root:
        return None
    log = ProgressLog.from_state_dir(state_root)
    if not os.path.isfile(log.path):
        return None
    found: Dict[str, str] = {}
    pending = set(runs)
    for e in log.read_events_backward(byte_cap=None):
        rid = e.get("run_id")
        if e.get("type") == RUN_FINISHED and rid in pending:
            data = e.get("data") if isinstance(e.get("data"), dict) else {}
            found[rid] = str(data.get("landing", ""))
            pending.discard(rid)
            if not pending:
                break
    return found


def living_many(groups: Sequence[Sequence[Any]], state_root: Optional[str]) -> List[Any]:
    """Each group (a list of specs, any list subclass) with every superseded-and-landed criterion
    dropped, judged over ALL groups together (a committed spec can supersede a run-state one).
    Returns copies; the inputs and every spec in them are left untouched."""
    sup = _superseders(groups)
    if not sup:
        return list(groups)
    land = landings({r for v in sup.values() for r, _c in v}, state_root)
    drop: Set[str] = set()
    for ref, by in sup.items():
        try:
            old_run, _ac = split_ref(ref)
        except ValueError:
            continue
        for run, from_commit in by:
            ok = (land.get(run) in LANDED) if land is not None else from_commit
            if run != old_run and ok:
                drop.add(ref)
    out = []
    for specs in groups:
        view = copy.copy(specs)
        view[:] = [sp if not _hits(sp, drop) else dataclasses.replace(
            sp, criteria=[c for c in sp.criteria if ref_of(sp.run_id, c.id) not in drop])
            for sp in specs]
        out.append(view)
    return out


def _hits(sp: Any, drop: Set[str]) -> bool:
    return bool(sp.run_id) and any(ref_of(sp.run_id, c.id) in drop for c in sp.criteria)


def living(specs: Sequence[Any], state_root: Optional[str]) -> Any:
    return living_many([specs], state_root)[0]


# ------------------------------------------------------------------------- the reader doors

def _state_of_root(root: str) -> Any:
    from ..state import StateStore
    from ..tdd_state import state_dir
    return StateStore(state_dir(root))


def _root_of_store(store: Any) -> str:
    from ..tdd_state import root_of_state_dir
    root = getattr(store, "root", "")
    return (root_of_state_dir(os.path.abspath(root)) or "") if isinstance(root, str) and root \
        else ""


def views(store: Any, root: str) -> Tuple[Any, Any]:
    """(run-state corpus, committed specs) — the raw loaders' own types (`.skipped`, `.present`,
    `.note` intact), both read through the living view over their union."""
    from ..committed_specs import CommittedSpecs, load_committed
    from .spec_awareness import load_spec_corpus
    corpus = load_spec_corpus(store) if store is not None else []
    comm = load_committed(root) if root else CommittedSpecs(present=False)
    state_root = getattr(store, "root", None) if store is not None else None
    corpus, specs = living_many([corpus, comm.specs], state_root)
    comm.specs = specs
    return corpus, comm


def corpus(store: Any) -> Any:
    """The run-state spec corpus (`load_spec_corpus`'s shape) as it binds today."""
    return views(store, _root_of_store(store))[0]


def committed(root: str) -> Any:
    """The committed specs (`load_committed`'s shape) as they bind today."""
    return views(_state_of_root(root), root)[1]


def unresolved(spec: Any, root: str) -> List[str]:
    """The `supersedes` references of `spec` that name no criterion of any prior spec on record
    (the run-state corpus or the committed specs of `root`), matched exactly. [] when it has none."""
    refs = [c.supersedes for c in spec.criteria if c.supersedes]
    if not refs:
        return []
    from ..committed_specs import load_committed
    from .spec_awareness import load_spec_corpus
    known: Set[str] = set()
    for sp in list(load_spec_corpus(_state_of_root(root))) + load_committed(root).specs:
        if sp.run_id:
            known.update(ref_of(sp.run_id, c.id) for c in sp.criteria)
    return [r for r in refs if r not in known]


def refuse_unresolved(spec: Any, root: str) -> None:
    """Every emit surface (`emit.spec_for_emit`): a modified/removed criterion must name a criterion
    on record. Raises ValueError naming the first that does not."""
    if not root:
        return
    bad = unresolved(spec, root)
    if bad:
        ac = next(c.id for c in spec.criteria if c.supersedes == bad[0])
        raise ValueError(f"criterion {ac}: `supersedes` {bad[0]!r} names no criterion of a prior "
                         f"spec on record (`<run_id>/<criterion_id>` of an emitted spec)")


__all__ = ["LANDED", "ref_of", "split_ref", "landings", "living", "living_many", "views",
           "corpus", "committed", "unresolved", "refuse_unresolved"]
