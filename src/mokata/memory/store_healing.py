"""The memory store's self-healing and consolidation methods (detect, propose, apply, refresh, consolidate).

Moved out of `memory/store.py` verbatim (0.0.31 X2b, SX-9): a pure move, no behaviour change.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations
from ..swallow import swallowed

from typing import Any, Callable, List, Optional
from .item import ACTIVE, ARCHIVED, STALE as STATUS_STALE
from .item import SUPERSEDED, MemoryItem, now_iso
from . import lifecycle
from ..degrade import FAILURE_LOCAL_IO, note_degraded
from ..errors import failure_class_of
from .store_types import HealingResult, MemoryError, _OP_DELETE, _OP_PUT, _OP_UPDATE

TYPE_CHECKING = False
if TYPE_CHECKING:
    from .consolidation import ConsolidationProposal, SummaryDrafter
    from .healing import HealingProposal


class _HealingMixin:
    """Methods of `MemoryStore`, moved here verbatim from `memory/store.py` (0.0.31 X2b, SX-9); `MemoryStore` inherits them."""

    # --- self-healing (C5, surfacing + gated resolution) --------------------
    def detect_issues(self, now: Optional[str] = None) -> List[HealingProposal]:
        from .healing import detect_issues
        active = [i for i in self.backend.all(statuses=(ACTIVE,))
                  if i.mtype in self.enabled_types]
        return detect_issues(active, now=now, conflicts=self._cross_writer_conflicts(),
                             anchor_staleness=self._moved_code_anchors(active),
                             intentions_due=self._due_intentions(active, now),
                             retire_due=self._retire_due(active, now))

    def _retire_due(self, active: List[MemoryItem], now: Optional[str]) -> List[Any]:
        """R5 — the fired `retire_when` predicates, evaluated HERE (the store owns the root and the
        graph) and handed to `healing.py` as plain records. Costs nothing when no active item
        carries a predicate; otherwise one stat / git call / graph ask per predicate."""
        mine = [i for i in active if i.retire_when]
        if not mine:
            return []
        from .grounding import evaluate_retire_when
        return evaluate_retire_when(mine, root=self._grounding_root(),
                                    layer=self.knowledge_layer, now=now)

    def _due_intentions(self, active: List[MemoryItem], now: Optional[str]) -> List[Any]:
        """PM.S1 — the healing sweep's intention arm. Session signals (git branch + changed paths)
        are gathered ONLY when an intention has a keyword/path trigger, so a store without one
        pays nothing. Unreadable envelopes are not proposals — the briefing counts them, loudly."""
        from .item import INTENTION
        from .intentions import due_intentions, has_signal_triggers, session_signals
        mine = [i for i in active if i.kind == INTENTION]
        if not mine:
            return []
        signals = None
        root = getattr(self._surface, "root", "") if self._surface is not None else ""
        if root and has_signal_triggers(mine):
            signals = session_signals(root)
        return due_intentions(mine, now=now, signals=signals)[0]

    def _moved_code_anchors(self, active: List[MemoryItem]) -> List[Any]:
        """H-6 S3 — the MOVED `about_code` anchors as plain `AnchorStaleness` records.

        Computed HERE, at the store's own boundary, for the reason `_cross_writer_conflicts` is:
        `healing.py` is an L2 domain module and must not acquire a filesystem read or a code-graph
        client on a detection path. It gets verdicts; it does not gather them.

        Empty without a surface (no root to resolve anchors against) — so a directly-constructed
        store, and every pre-H-6 caller, is byte-identical. The knowledge layer is passed THROUGH
        rather than built: with no adopted graph, symbol anchors decline, which is the anchor-shape
        split's own rule and not a degradation of it.

        Read-only (P1): it hashes files and reads a JSON record, and bumps no read counter — the
        same posture `peek_active` + `detect_issues` already hold on this path.
        """
        if self._surface is None:
            return []
        try:
            root = getattr(self._surface, "root", "")
            if not root:
                return []
            from ..knowledge.anchor_fingerprints import (ANCHOR_SCAN_CAP, evaluate_anchors,
                                                         read_record)
            from .healing import AnchorStaleness
            record = read_record(root)
            if not record:
                return []                      # no baselines ⇒ no opinion, and no file hashing
            out: List[Any] = []
            budget = ANCHOR_SCAN_CAP
            for item in active:
                anchors = [a for a in (item.about_code or []) if a][:budget]
                if not anchors:
                    continue
                budget -= len(anchors)
                for v in evaluate_anchors(anchors, root=root, layer=self.knowledge_layer,
                                          record=record):
                    if v.moved:
                        out.append(AnchorStaleness(item=item, anchor=v.anchor, shape=v.shape,
                                                   path=v.path))
                if budget <= 0:
                    break
            return out
        except Exception as exc:  # noqa: BLE001
            # D5 — LOUD. This arm is the ONLY thing that would tell a human the code under a
            # decision moved; if it silently answers "nothing moved" they read a clean governance
            # view and conclude their anchors are current. The detection still proceeds without it
            # (the other arms are unaffected), so this degrades rather than raises.
            swallowed()
            note_degraded("memory-code-anchors", FAILURE_LOCAL_IO,
                          detail=str(exc),
                          fallback="moved `about_code` anchors are not surfaced this run",
                          fix="run `mokata doctor`; the anchor record lives under "
                              ".mokata/temp_local/anchor_fingerprints/ and is rebuilt if removed")
            return []

    def cross_writer_proposals(self) -> List[HealingProposal]:
        """Just the CROSS_WRITER proposals — the same objects `detect_issues` embeds, without the
        backend scan the item-level arms need.

        This is the public seam `mokata sync` resolves through (R4): it asks the human, looks the
        conflict up here by `conflict_id`, and hands it to `apply_proposal`. Read-only."""
        from .healing import detect_cross_writer
        return detect_cross_writer(self._cross_writer_conflicts())

    def _cross_writer_conflicts(self) -> List[Any]:
        """DB.S6/I2a — the surfaced CAS conflicts as plain `ConflictRecord`s, so a teammate's
        concurrent change reaches every surface that already renders `detect_issues` (the
        governance view, `mokata memory`, the health nudge, the MCP proposal tool) WITHOUT anyone
        running `mokata sync`. Empty in local/zero-config mode, which is why the local path stays
        byte-identical and consults no journal at all.

        Read-only: it writes nothing (I6), and it never raises — a broken journal degrades to "no
        conflicts" LOUDLY, because silence here is the exact failure this arm exists to remove."""
        if self._surface is None or not self._team_mode():
            return []
        try:
            # DB.S7c1 — the edge context is attached HERE, after the collab projection and before
            # the detector sees it, so both `detect_issues` and `cross_writer_proposals` get it
            # from one place and cannot drift into showing different evidence for one conflict.
            return self._attach_subgraph(
                list(self._resolve_team_writer().conflicts(self._surface)))
        except OSError as exc:
            # The ONLY raisable class: the projection opens the journal file (a torn JSON line is
            # already skipped by the replay, and an unreadable DOC degrades to `remote=None`
            # inside the projection). A locked/permission-broken `.mokata/temp_local/` is the real
            # case — and it would otherwise read as "no conflicts", i.e. an approved write that
            # never landed, silently. Say so.
            note_degraded("memory-conflicts", FAILURE_LOCAL_IO,
                          fallback="cross-writer conflicts are NOT being surfaced",
                          fix="check permissions on `.mokata/temp_local/`, then run `mokata sync`",
                          detail=f"{type(exc).__name__}: {exc}")
            return []

    # --- DB.S7c1 (K2) edge-aware healing -------------------------------------
    def _attach_subgraph(self, records: List[Any]) -> List[Any]:
        """K2 — give each conflict the OPEN relations a resolution would re-project.

        THIS is the boundary the edge read belongs on, and the placement is the whole reason the
        DB.S6 arm stayed additive: `memory/healing.py` owns what a conflict MEANS and opens no
        connection; `team_writer` owns the collab projection and knows no backend; the store owns
        the backend, so the store is the only object that can answer "what edges does the shared
        graph hold for this id". Each layer answers the question it is the only one able to answer.

        **`open_edges` finally has its production consumer**, which DB.S7a provisioned and DB.S7b
        explicitly declined to become (`02:231`). It is the right read here for a reason DB.S7b's
        traversal is not: `project_edges` maintains the projection keyed on `src_id`, so the point
        read over one src returns EXACTLY the set a resolution rewrites. The ≤2-hop walk would
        return that set plus a hop of context that resolving this conflict does not touch.

        **NOT gated on `settings.memory.edge_expansion`**, deliberately, and this is a judgement
        worth naming rather than leaving as an omission. That flag governs whether hops may
        influence RANKING — a relevance question. This is evidence attached to a human decision at
        a gate, and a user who turned off retrieval expansion has not asked to be shown less of
        what they are about to overwrite. Coupling the two would make a perf/relevance preference
        silently withhold information at the one surface where withholding it changes an outcome.

        Capability-PROBED, never assumed (`getattr`), exactly as `expand_from` / `lexical_search` /
        `usage_stats` are: a backend with no edge table — any third-party adapter, an
        un-migrated v4 team — yields records with no subgraph, and those
        render as the pre-K2 proposal rather than as an error.
        """
        read = getattr(self.backend, "open_edges", None)
        if read is None or not records:
            return records
        from .expansion import MAX_WALKED_EDGES
        from .healing import prune_subgraph
        visible = self._subgraph_visible()
        for rec in records:
            try:
                rec.subgraph = prune_subgraph(read(rec.local.id), visible, MAX_WALKED_EDGES)
            except Exception as exc:  # noqa: BLE001
                # D5 — the subgraph is CONTEXT on a conflict, and the conflict itself is the thing
                # the user must not lose. A failed edge read therefore degrades to "no subgraph"
                # and the conflict still surfaces, because dropping a CAS conflict to protect a
                # decoration would invert the priority this whole arm exists to set. LOUD, though:
                # silently showing no relations is indistinguishable from an item that genuinely
                # has none, and the second is the common case — so a human would read a broken
                # read as reassurance. BROAD for the same reason the sibling handlers here are: it
                # spans a psycopg driver error (an OPTIONAL, lazily imported extra not nameable at
                # module scope), a sqlite3 error on a store mid-migration, and any third-party
                # adapter's own classes.
                swallowed()
                note_degraded("memory-subgraph", failure_class_of(exc) or FAILURE_LOCAL_IO,
                              fallback="conflict shown WITHOUT the relations it re-projects",
                              fix="run `mokata doctor` to check the memory store",
                              detail=f"{type(exc).__name__}: {exc}")
                rec.subgraph = None
        return records

    def _subgraph_visible(self) -> Optional[set]:
        """The ids this identity may read, or None for "no scope context".

        `peek_active` + the SHARED `_visible_filter` — not `scoped_active`, and the difference is
        a P1 contract rather than a micro-optimization: `scoped_active` COUNTS a read, so using it
        here would make merely LOOKING at a conflict bump `memory_stats.reads` and write the
        counter to disk. Detection would then no longer be pure, and P1 ("a detect run writes
        NOTHING") would be false — which is exactly how the propose-only test caught it.

        Visibility itself is still defined in ONE place; only the instrumentation differs — which
        is now `peek_visible_active`, the named non-counting twin this call used to open-code."""
        try:
            return {i.id for i in self.peek_visible_active()}
        except Exception:  # noqa: BLE001
            # D5 — SUPPRESS-adjacent but deliberately fail-CLOSED-ish: an unreadable scope set must
            # not become "no scope context", because None prunes NOTHING and would show every dst
            # id to an identity whose visibility we just failed to establish. Returning an empty
            # set prunes every item-target edge instead — the subgraph degrades to code anchors
            # only, which discloses nothing. The conflict itself is unaffected and the sibling
            # handler above already announces a broken store read.
            swallowed()
            return set()

    def render_proposal(self, p: HealingProposal) -> str:
        from .healing import render_proposal
        return render_proposal(p)

    def _record_healing(self, p: HealingProposal, decision: str, changed: bool) -> None:
        """Audit the self-healing resolution with the WHY (Stage 49): the old→new diff and
        the proposal's rationale, plus the decision + whether anything changed."""
        if self._ledger is not None:
            self._ledger.record("healing_decision", op=p.kind, subject=p.subject,
                                 decision=decision, changed=changed,
                                 diff=p.diff(), reason=p.rationale)

    def apply_proposal(self, p: HealingProposal, decision: str,
                       edited: Optional[MemoryItem] = None,
                       confirm: Optional[Callable[[str], bool]] = None,
                       assume_yes: bool = False, policy: Any = None) -> HealingResult:
        """Resolve a surfaced proposal. Default (reject/defer) changes nothing; approve
        and edit are human-gated. NEVER auto-rewrites.

        DB.S6/R4 — this is also the ONE resolver for a cross-writer conflict. `mokata sync` no
        longer settles conflicts itself: it asks, then calls this method, so there is exactly one
        implementation of "what happens when two writers disagree" and both entry points provably
        converge on the same end state."""
        from .healing import CONTRADICTION, CROSS_WRITER, INTENTION_DUE, REFRESH_VERBS, RETIRE_DUE
        if decision not in ("approve", "edit", "reject", "defer", "discard"):
            raise MemoryError(f"unknown decision '{decision}'")
        if p.kind == CROSS_WRITER:
            return self._resolve_cross_writer(p, decision, confirm=confirm,
                                              assume_yes=assume_yes, policy=policy)
        if decision == "discard":
            raise MemoryError("'discard' resolves a cross-writer conflict only "
                              f"(this proposal is '{p.kind}')")
        if p.kind == RETIRE_DUE and decision in ("approve", "edit"):
            raise MemoryError("a retire_due proposal is resolved with a refresh verb "
                              f"({' / '.join(REFRESH_VERBS)}) — `MemoryStore.refresh`")
        if decision in ("reject", "defer"):
            self._record_healing(p, decision, changed=False)
            return HealingResult(changed=False, message=f"{decision}: no change")

        # D6 — self-healing is the most dangerous write-back of all: it rewrites items the human
        # approved long ago, on the machine that happens to be running. Every doc this decision
        # would touch is guarded — the stale/superseded `old`, the winning `new`, and the human's
        # `edited` replacement. reject/defer are above: they write nothing, so they need no guard.
        refusal = self._downgrade_refusal(p.old, p.new, edited)
        if refusal is not None:
            self._record_healing(p, decision, changed=False)
            return HealingResult(changed=False, aborted=True, refused=True, message=refusal)

        team = self._team_mode()

        # Build the commit closure + the (untrusted) content to secret-scan + the result.
        # TM.S5c — every backend write below routes through `_durable_write`: team journals-first +
        # CAS-guarded (never direct-to-backend), local is byte-identical.
        if decision == "edit":
            if edited is None:
                raise MemoryError("edit requires an edited item")
            grounded = self._grounding_refusal(edited)          # R5 — new content is grounded
            if grounded is not None:
                self._record_healing(p, decision, changed=False)
                return HealingResult(changed=False, aborted=True, refused=True, message=grounded)
            content = f"{edited.subject}\n{edited.value}"     # the new value is scanned
            result_item, result_msg = edited, "edited"

            def _commit() -> None:
                # the edit replaces the whole issue: supersede every item it resolves
                # (both sides of a contradiction; the single stale item otherwise).
                replaced = [p.old] + ([p.new] if p.new is not None else [])
                for item in replaced:
                    item.status = SUPERSEDED
                    if item.id not in edited.supersedes:
                        edited.supersedes.append(item.id)
                    self._durable_write(item, op=_OP_UPDATE,
                                        base_revision=self._base_revision(item),
                                        backend_call=lambda item=item: self.backend.update(item),
                                        team=team)
                self._durable_write(edited, op=_OP_PUT, base_revision=None,
                                    backend_call=lambda: self.backend.put(edited), team=team)
                self._bump_write(len(replaced) + 1)
        elif p.kind == CONTRADICTION and p.new is not None:
            content = f"{p.new.subject}\n{p.new.value}"       # the winning new value is scanned
            result_item, result_msg = p.new, "approved"

            def _commit() -> None:
                p.old.status = SUPERSEDED
                if p.old.id not in p.new.supersedes:
                    p.new.supersedes.append(p.old.id)
                self._durable_write(p.old, op=_OP_UPDATE, base_revision=self._base_revision(p.old),
                                    backend_call=lambda: self.backend.update(p.old), team=team)
                self._durable_write(p.new, op=_OP_UPDATE, base_revision=self._base_revision(p.new),
                                    backend_call=lambda: self.backend.update(p.new), team=team)
                self._bump_write(2)
        else:   # STALE approve — marks an existing item stale; no new untrusted value
            # PM.S1 (0.0.23 D15) — an INTENTION_DUE approve rides this same single-item closure:
            # approve = DONE, i.e. ARCHIVED with its window closed — never deleted, so what was
            # promised and when it was discharged stay readable. One closure, not a fourth `_commit`.
            done = p.kind == INTENTION_DUE
            content = p.old.subject
            result_item, result_msg = None, ("done" if done else "approved")

            def _commit() -> None:
                if done:
                    lifecycle.close_window(p.old, now_iso())
                p.old.status = ARCHIVED if done else STATUS_STALE
                self._durable_write(p.old, op=_OP_UPDATE, base_revision=self._base_revision(p.old),
                                    backend_call=lambda: self.backend.update(p.old), team=team)
                self._bump_write()

        # M2 (Stage 39): the SAME WriteGate path as remember — scan + gate (old→new surface) +
        # ledger — so healing never bypasses the universal gate either.
        outcome = self._gated_commit(p.subject, content, _commit, self.render_proposal(p),
                                     confirm=confirm, assume_yes=assume_yes, policy=policy)
        self._record_healing(p, decision, changed=outcome.committed)
        if outcome.committed:
            if team:
                self._best_effort_flush()        # flush when healthy; offline → journaled, not lost
            return HealingResult(changed=True, item=result_item, message=result_msg)
        if outcome.findings:
            return HealingResult(changed=False, aborted=True, blocked=True,
                                 message="blocked: secret detected — not applied")
        return HealingResult(changed=False, aborted=True,
                             message="declined at the human gate")

    # --- R5 (0.0.26) — the refresh verbs for a fired `retire_when` ------------------
    def refresh(self, p: HealingProposal, verb: str, *, value: Optional[str] = None,
                subject: Optional[str] = None, about_code: Optional[List[str]] = None,
                retire_when: Optional[List[str]] = None, into_id: str = "",
                confirm: Optional[Callable[[str], bool]] = None,
                assume_yes: bool = False, policy: Any = None) -> HealingResult:
        """Resolve a RETIRE_DUE proposal with ONE refresh verb. Every verb is a durable write and
        goes through the same WriteGate as every memory write (scan → human gate → ledger →
        commit); nothing here is applied without that approval.

          keep        — the learning is still true: drop the fired predicate (the rest stay)
          update      — rewrite it IN PLACE (same id) with `value` (+ optional subject/about_code/
                        retire_when); the new content is grounded first
          consolidate — fold it into the active entry `into_id`, which takes `value` as the merged
                        text and records the folded entry in `supersedes`; grounded first
          replace     — a NEW learning (`value`) supersedes it; grounded first
          delete      — remove the row (the audit ledger + git history are the archive)
        """
        from .healing import REFRESH_VERBS, RETIRE_DUE
        if verb not in REFRESH_VERBS:
            raise MemoryError(f"unknown refresh verb '{verb}' (one of {', '.join(REFRESH_VERBS)})")
        if p.kind != RETIRE_DUE:
            raise MemoryError(f"refresh resolves a retire_due proposal (this one is '{p.kind}')")
        old = p.old
        if verb in ("update", "consolidate", "replace") and not (value or "").strip():
            raise MemoryError(f"'{verb}' needs the new value")
        target: Optional[MemoryItem] = None
        if verb == "consolidate":
            target = self.get(into_id) if into_id else None
            if target is None or target.status != ACTIVE or target.id == old.id:
                raise MemoryError(f"'consolidate' needs `into_id` naming another ACTIVE entry "
                                  f"(got {into_id!r})")
        denied = self._access_denied_edit(old) or (self._access_denied_edit(target)
                                                   if target is not None else None)
        if denied is not None:
            return HealingResult(changed=False, aborted=True, message=denied)
        refusal = self._downgrade_refusal(old, target)
        if refusal is not None:
            return HealingResult(changed=False, aborted=True, refused=True, message=refusal)

        remaining = [r for r in old.retire_when if r != p.predicate]
        landed: Optional[MemoryItem] = None
        if verb == "update":
            landed = MemoryItem.from_dict(old.to_dict())
            landed.subject = subject or old.subject
            landed.value = str(value)
            if about_code is not None:
                landed.about_code = [str(a) for a in about_code]
            landed.retire_when = list(retire_when) if retire_when is not None else remaining
        elif verb == "consolidate":
            landed = MemoryItem.from_dict(target.to_dict())
            landed.value = str(value)
        elif verb == "replace":
            landed = MemoryItem.create(subject or old.subject, str(value), mtype=old.mtype,
                                       kind=old.kind, scope_level=old.scope_level,
                                       scope_id=old.scope_id,
                                       about_code=about_code if about_code is not None
                                       else old.about_code,
                                       retire_when=retire_when if retire_when is not None
                                       else remaining,
                                       supersedes=[old.id])
        if landed is not None:
            grounded = self._grounding_refusal(landed)
            if grounded is not None:
                self._record_healing(p, verb, changed=False)
                return HealingResult(changed=False, aborted=True, refused=True, message=grounded)

        team = self._team_mode()
        content = f"{landed.subject}\n{landed.value}" if landed is not None else old.subject

        def _commit() -> None:
            updates: List[MemoryItem] = []
            if verb == "keep":
                old.retire_when = remaining
                updates = [old]
            elif verb == "update":
                old.subject, old.value = landed.subject, landed.value
                old.about_code, old.retire_when = landed.about_code, landed.retire_when
                updates = [old]
            elif verb == "consolidate":
                target.value = landed.value
                if old.id not in target.supersedes:
                    target.supersedes.append(old.id)
                old.status = SUPERSEDED
                updates = [old, target]
            elif verb == "replace":
                old.status = SUPERSEDED
                updates = [old]
            for it in updates:
                self._durable_write(it, op=_OP_UPDATE, base_revision=self._base_revision(it),
                                    backend_call=lambda it=it: self.backend.update(it), team=team)
            if verb == "replace":
                self._stamp_author(landed)
                self._durable_write(landed, op=_OP_PUT, base_revision=None,
                                    backend_call=lambda: self.backend.put(landed), team=team)
            elif verb == "delete":
                self._durable_write(old, op=_OP_DELETE, base_revision=self._base_revision(old),
                                    backend_call=lambda: self.backend.delete(old.id), team=team)
            self._bump_write()

        prompt = (self.render_proposal(p) + f"\n\nYou chose: {verb.upper()}"
                  + (f" → {landed.subject} = {landed.value!r}" if landed is not None else ""))
        outcome = self._gated_commit(p.subject, content, _commit, prompt, confirm=confirm,
                                     assume_yes=assume_yes, policy=policy)
        self._record_healing(p, verb, changed=outcome.committed)
        if outcome.committed:
            if team:
                self._best_effort_flush()
            result = {"keep": old, "update": old, "consolidate": target, "replace": landed}
            return HealingResult(changed=True, item=result.get(verb), message=verb)
        if outcome.findings:
            return HealingResult(changed=False, aborted=True, blocked=True,
                                 message="blocked: secret detected — not applied")
        return HealingResult(changed=False, aborted=True, message="declined at the human gate")

    def _resolve_cross_writer(self, p: HealingProposal, decision: str, *,
                              confirm: Optional[Callable[[str], bool]] = None,
                              assume_yes: bool = False,
                              policy: Any = None) -> HealingResult:
        """R4 — the ONE place a cross-writer conflict is settled.

        THREE outcomes, and the mapping is deliberate:

          * `approve` — keep YOURS. The local write is re-queued at the CURRENT remote revision, so
            the next flush's CAS lands it over the teammate's row. An explicit overwrite, chosen.
          * `discard` — keep THEIRS. The local write is dropped. This needed its own word rather
            than riding `reject`, because `reject` is what every safe default in this codebase
            falls back to (an EOF, a non-interactive prompt, a dismissed MCP consent) — and a
            default that DISCARDS an approved write is precisely the silent loss this stage exists
            to make unreachable.
          * `reject` / `defer` — leave it conflicted. Nothing is lost, nothing is decided, and the
            proposal is surfaced again by the next `detect_issues` (I2a).

        `edit` is refused rather than half-implemented: a merged value is a NEW write with its own
        provenance, not a resolution of this one, and pretending otherwise would let a merge slip
        in without the CAS the merged row still needs. DB.S7/K2 can add it as its own kind.

        Not counted by `_bump_write`: the write was already counted when the human approved it.
        Where it finally lands is not a second write, and double-counting would skew the C8 ratio
        that the unused-memory nudge reads."""
        if decision == "edit":
            self._record_healing(p, decision, changed=False)
            return HealingResult(
                changed=False, aborted=True,
                message=("a cross-writer conflict cannot be resolved by editing in place — "
                         "approve (keep yours) / discard (keep theirs) / defer, then remember the "
                         "merged value as its own write"))
        if decision in ("reject", "defer"):
            self._record_healing(p, decision, changed=False)
            return HealingResult(changed=False,
                                 message=f"{decision}: the conflict is still open (nothing lost)")
        if not p.conflict_id:
            return HealingResult(changed=False, aborted=True,
                                 message="this proposal carries no conflict handle to resolve")

        from .team_writer import KEEP_LOCAL, KEEP_REMOTE
        keep = KEEP_LOCAL if decision == "approve" else KEEP_REMOTE
        # What the gate secret-scans. Keeping YOURS re-publishes your value to the shared row, so
        # the value is the untrusted content; keeping THEIRS publishes nothing new, so — exactly as
        # in the STALE branch above — the subject alone is the content.
        content = (f"{p.old.subject}\n{p.old.value}" if keep == KEEP_LOCAL else p.old.subject)
        writer, surface = self._resolve_team_writer(), self._surface

        # DB.S6/I1b — the group guard, BEFORE the gate for the same reason `_downgrade_refusal` is:
        # a resolution mokata will not commit must not cost the human an approval prompt, and
        # nothing may be written on the way to refusing. I1 made the FLUSH atomic; this closes the
        # other half — a rolled-back approval surfaces as N separate conflicts, and settling them
        # one at a time can still retire a fact whose replacement is being discarded or deferred.
        refusal = writer.group_refusal(surface, p.conflict_id, keep)
        if refusal is not None:
            self._record_healing(p, decision, changed=False)
            return HealingResult(changed=False, aborted=True, refused=True, message=refusal)

        def _commit() -> None:
            writer.resolve_conflict(surface, p.conflict_id, keep,
                                    remote_revision=p.remote_revision)

        outcome = self._gated_commit(p.subject, content, _commit, self.render_proposal(p),
                                     confirm=confirm, assume_yes=assume_yes, policy=policy)
        self._record_healing(p, decision, changed=outcome.committed)
        if outcome.committed:
            if keep == KEEP_LOCAL:
                # Re-queued at the remote revision — flush it now so "kept mine" actually means the
                # shared row says mine. Offline it stays journaled (work-locally, nothing lost).
                self._best_effort_flush()
            return HealingResult(
                changed=True, item=(p.old if keep == KEEP_LOCAL else p.new),
                message=("kept yours — re-queued over the remote row" if keep == KEEP_LOCAL
                         else "kept theirs — your local write was discarded"))
        if outcome.findings:
            return HealingResult(changed=False, aborted=True, blocked=True,
                                 message="blocked: secret detected — the conflict is still open")
        return HealingResult(changed=False, aborted=True,
                             message="declined at the human gate — the conflict is still open")

    # --- DB.S7d: the one-prompt group decision -------------------------------
    def cross_writer_group(self, p: HealingProposal) -> List[HealingProposal]:
        """The still-conflicted CROSS_WRITER proposals sharing `p`'s approval, in journal order.

        Read-only, and it returns `[p]` for a conflict with no approval group — a solo conflict is
        a group of one, so every caller can treat the group as the unit without first asking
        whether there is one."""
        from .healing import CROSS_WRITER
        if p.kind != CROSS_WRITER or not p.conflict_id:
            return [p]
        by_conflict = {q.conflict_id: q for q in self.cross_writer_proposals()}
        writer = self._resolve_team_writer()
        members = [by_conflict[cid]
                   for cid in writer.group_members(self._surface, p.conflict_id)
                   if cid in by_conflict]
        return members or [p]

    def apply_group_decision(self, p: HealingProposal, decision: str,
                             confirm: Optional[Callable[[str], bool]] = None,
                             assume_yes: bool = False, policy: Any = None) -> HealingResult:
        """DB.S7d — settle a WHOLE approval in ONE prompt (`02:231`, deferred here from DB.S6/I1b).

        WHAT THIS FIXES. A rolled-back approval surfaces as N separate conflicts, and until now the
        only way to settle them was one prompt at a time. That is not merely tedious: it is the
        source of both half-decided end states the two guards refuse — retire-without-replace
        (a fact lost) and duplicate-both-active (a fact doubled). Deciding the approval as a unit
        makes both unreachable through this path by construction: every member gets the SAME
        verdict, so no member can strand or duplicate another.

        "BY CONSTRUCTION" IS NOT ENOUGH, AND THAT IS THE LOAD-BEARING PART. The uniform-verdict
        argument holds only for members still CONFLICTED. A member settled in an earlier
        one-at-a-time pass is outside this group's reach entirely — discard the replacement
        yesterday, and today's "keep local for the whole approval" has exactly one member left to
        decide, lands the retirement, and the fact is gone in a single prompt the human trusted
        BECAUSE it claimed to cover everything. So this does not reason about safety itself: it
        hands the projected end state to `retire_without_replace_refusal` and
        `duplicate_both_active_refusal` — the same shipped functions the single-member path runs —
        and refuses if either does.

        ORDER: refuse BEFORE the gate, exactly as `_resolve_cross_writer` and `_downgrade_refusal`
        do. A decision mokata will not commit must not cost the human an approval prompt, and
        nothing may be written on the way to refusing.

        ATOMIC: the members' resolutions reach the journal in ONE append (`resolve_group`), so a
        crash cannot leave the approval half-settled on disk. Combined with the pre-gate refusal,
        the group is all-or-nothing at both ends — nothing is written when it refuses, and what it
        does write lands together."""
        from .healing import CROSS_WRITER
        if p.kind != CROSS_WRITER:
            raise MemoryError("apply_group_decision resolves a cross-writer conflict only "
                              f"(this proposal is '{p.kind}')")
        if decision not in ("approve", "discard", "reject", "defer"):
            raise MemoryError(f"unknown group decision '{decision}'")
        if decision in ("reject", "defer"):
            self._record_healing(p, decision, changed=False)
            return HealingResult(changed=False,
                                 message=f"{decision}: the approval is still open (nothing lost)")
        if not p.conflict_id:
            return HealingResult(changed=False, aborted=True,
                                 message="this proposal carries no conflict handle to resolve")

        from .team_writer import KEEP_LOCAL, KEEP_REMOTE
        keep = KEEP_LOCAL if decision == "approve" else KEEP_REMOTE
        members = self.cross_writer_group(p)
        writer, surface = self._resolve_team_writer(), self._surface
        decisions = [(m.conflict_id, keep, m.remote_revision) for m in members]

        refusal = writer.group_decision_refusal(surface, decisions)
        if refusal is not None:
            self._record_healing(p, decision, changed=False)
            return HealingResult(changed=False, aborted=True, refused=True, message=refusal)

        # Same content rule as the single-member path: keeping YOURS re-publishes every member's
        # value to the shared rows, so all of them are the untrusted content; keeping THEIRS
        # publishes nothing new, so the subjects alone are. The secret-scan covers the whole group
        # for the same reason the gate does — one decision, one scan of everything it would push.
        content = "\n".join(f"{m.old.subject}\n{m.old.value}" if keep == KEEP_LOCAL
                            else m.old.subject for m in members)

        def _commit() -> None:
            writer.resolve_group(surface, decisions)

        outcome = self._gated_commit(p.subject, content, _commit,
                                     self.render_group_decision(members, decision),
                                     confirm=confirm, assume_yes=assume_yes, policy=policy)
        self._record_healing(p, decision, changed=outcome.committed)
        if outcome.committed:
            if keep == KEEP_LOCAL:
                self._best_effort_flush()
            return HealingResult(
                changed=True, item=p.old,
                message=(f"kept yours for the {len(members)} writes in this approval — re-queued "
                         f"over the remote rows" if keep == KEEP_LOCAL else
                         f"kept theirs for the {len(members)} writes in this approval — your local "
                         f"writes were discarded"))
        if outcome.findings:
            return HealingResult(changed=False, aborted=True, blocked=True,
                                 message="blocked: secret detected — the approval is still open")
        return HealingResult(changed=False, aborted=True,
                             message="declined at the human gate — the approval is still open")

    @staticmethod
    def render_group_decision(members: List[HealingProposal], decision: str) -> str:
        """The ONE prompt. It NAMES every member it would decide — a single prompt that hides its
        own blast radius is worse than the N honest prompts it replaces, because the human is
        approving N durable writes and has to see N durable writes."""
        side = "YOUR version" if decision == "approve" else "THEIR version"
        lines = [f"mokata · resolve this whole approval — {len(members)} conflicted write(s) — "
                 f"by keeping {side}:"]
        for m in members:
            theirs = "unreadable" if m.new is None else repr(m.new.value)
            lines.append(f"  · {m.old.id} ({m.old.subject}): yours {m.old.value!r} vs {theirs}")
        lines.append("They are decided together, or not at all. This is a preview: the items are written when you "
                     "approve.")
        return "\n".join(lines)

    # --- consolidation (C7, PROPOSAL-ONLY + gated apply) --------------------
    def propose_consolidations(self, ledger: Any = None,
                               drafter: Optional[SummaryDrafter] = None
                               ) -> List[ConsolidationProposal]:
        """Surface consolidation proposals (merge/summarize/prune). Reads only — never
        writes. Each proposal is logged to the ledger.

        M-4/R5 — `drafter` is the injected summary writer (the harness agent, via the propose
        flow). It is threaded straight through to `propose_consolidations` and used for nothing
        else; it can only affect a SUMMARIZE proposal's drafted VALUE, and that value then rides
        the identical secret-scan → human gate → ledger → commit path in `apply_consolidation` that
        the placeholder rode. Omitted (the default, and every existing caller) the behaviour is
        byte-identical to the pre-M-4 build."""
        from .consolidation import propose_consolidations
        led = ledger if ledger is not None else self._ledger
        active = [i for i in self.backend.all(statuses=(ACTIVE,))
                  if i.mtype in self.enabled_types]
        stale = [i for i in self.backend.all(statuses=(STATUS_STALE,))
                 if i.mtype in self.enabled_types]
        proposals = propose_consolidations(active, stale, drafter=drafter)
        if led is not None:
            for p in proposals:
                led.record("consolidation_proposal", op=p.kind, subject=p.subject,
                           mtype=p.mtype, count=len(p.olds))
        return proposals

    def propose_archival(self, ledger: Any = None, now: Optional[str] = None
                         ) -> List[ConsolidationProposal]:
        """DB.S5 — surface the size-budget sweep's archival proposals. Reads only; writes nothing
        and evicts nothing. Each proposal is logged, and applying one is human-gated exactly like
        every other consolidation (`apply_consolidation`).

        Counts only the ACTIVE items whose validity window is still OPEN — an already-archived,
        superseded or stale item has left the working set and must not be counted against the
        budget that governs it, or a store would stay permanently "over budget" on the strength of
        items it already retired.
        """
        from .consolidation import propose_archival
        led = ledger if ledger is not None else self._ledger
        active = [i for i in self.backend.all(statuses=(ACTIVE,))
                  if i.mtype in self.enabled_types and lifecycle.is_open(i)]
        usage = self.usage_signals([i.id for i in active])
        proposals = propose_archival(active, usage, now)
        if led is not None:
            for p in proposals:
                led.record("consolidation_proposal", op=p.kind, subject=p.subject,
                           mtype=p.mtype, count=len(p.olds))
        return proposals

    def render_consolidation(self, p: ConsolidationProposal) -> str:
        from .consolidation import render_consolidation
        return render_consolidation(p)

    def apply_consolidation(self, p: ConsolidationProposal, decision: str,
                            edited: Optional[MemoryItem] = None,
                            confirm: Optional[Callable[[str], bool]] = None,
                            assume_yes: bool = False,
                            ledger: Any = None, policy: Any = None) -> HealingResult:
        """Apply a consolidation proposal. Default (reject/defer) changes nothing;
        approve/edit are human-gated. NEVER auto-applies.

        SI.6 (74 C1 = 52 M-6): this used to run its OWN bare confirm and then write — the last
        durable memory writer that never entered the universal WriteGate. It therefore had no
        secret-scan (a merged/edited/summarized value could carry a credential straight into the
        store), no `write_gate` ledger record, and no WritePolicy seam. It now commits through
        `_gated_commit` like every other memory writer: the writes move into a `_commit` closure the
        gate runs, so scan → gate → ledger → commit is the ONLY order they can happen in."""
        from .consolidation import ARCHIVE, MERGE, PRUNE, SUMMARIZE
        led = ledger if ledger is not None else self._ledger
        if decision not in ("approve", "edit", "reject", "defer"):
            raise MemoryError(f"unknown decision '{decision}'")

        def _log(changed: bool, outcome: str) -> None:
            if led is not None:
                led.record("consolidation_decision", op=p.kind, subject=p.subject,
                           decision=outcome, changed=changed, reason=p.rationale)

        if decision in ("reject", "defer"):
            _log(False, decision)
            return HealingResult(changed=False, message=f"{decision}: no change")

        # D6 — a consolidation rewrites EVERY doc in `p.olds` (supersede on MERGE, CAS-guarded
        # delete on PRUNE) plus the item it lands. A PRUNE is guarded like the rest, deliberately:
        # deleting a doc whose fields this build cannot read destroys them just as thoroughly as
        # stripping them, and "I did not understand it, so I removed it" is the same bug wearing a
        # different verb. Guard the landing item, the human's edit, and every old.
        refusal = self._downgrade_refusal(edited or p.new, p.new, *p.olds)
        if refusal is not None:
            _log(False, "refused")
            return HealingResult(changed=False, aborted=True, refused=True, message=refusal)

        team = self._team_mode()
        keep = edited or p.new              # MERGE/SUMMARIZE: the value this consolidation LANDS
        if p.kind in (MERGE, SUMMARIZE):
            grounded = self._grounding_refusal(keep)    # R5 — the landed value is grounded
            if grounded is not None:
                _log(False, "refused")
                return HealingResult(changed=False, aborted=True, refused=True, message=grounded)

        # What the gate must scan: the untrusted NEW content this consolidation would write. MERGE
        # and SUMMARIZE land a value (an edited/summarized item is exactly where a secret could be
        # introduced); PRUNE writes no new value at all — it only deletes — so, like the STALE branch
        # of `apply_proposal`, the subject alone is the content.
        content = f"{keep.subject}\n{keep.value}" if p.kind in (MERGE, SUMMARIZE) else p.subject

        def _commit() -> None:
            # TM.S5c — every write below routes through `_durable_write` (bound to THIS `led` so the
            # journaled entry inherits the approval's ledger id): team journals-first + CAS-guarded
            # (never a direct backend upsert/delete), local is byte-identical. Crucially the PRUNE
            # branch journals a CAS-guarded DELETE in team mode — it never hard-deletes a shared row
            # (the destructive path the audit flagged); local single-user prune still deletes.
            if p.kind == MERGE:
                if edited is not None:
                    self._durable_write(edited, op=_OP_PUT, base_revision=None,
                                        backend_call=lambda: self.backend.put(edited),
                                        team=team, ledger=led)
                for o in p.olds:
                    if o.id == keep.id:
                        continue
                    o.status = SUPERSEDED
                    if o.id not in keep.supersedes:
                        keep.supersedes.append(o.id)
                    self._durable_write(o, op=_OP_UPDATE, base_revision=self._base_revision(o),
                                        backend_call=lambda o=o: self.backend.update(o),
                                        team=team, ledger=led)
                if edited is None:
                    self._durable_write(keep, op=_OP_UPDATE,
                                        base_revision=self._base_revision(keep),
                                        backend_call=lambda: self.backend.update(keep),
                                        team=team, ledger=led)
                self._bump_write(len(p.olds))
            elif p.kind == SUMMARIZE:
                # THE `derives_from` PRODUCER (2026-08-01). A SUMMARIZE lands a NEW item distilled
                # out of `p.olds`, and this is the only place in the codebase that knows which
                # items those were — so it is the only place the lineage can be recorded without
                # inventing it. Written on `keep` (which is `edited or p.new`, so a human who
                # rewrote the summary still gets the lineage of what it summarized) BEFORE the
                # durable write, because the edge row is a projection OF the persisted field: set
                # it afterwards and the field would be right while the edge table stayed empty.
                #
                # Idempotent and additive, in that order: re-applying the same proposal must not
                # duplicate ids, and a caller that pre-populated the list keeps what it set.
                for o in p.olds:
                    if o.id != keep.id and o.id not in keep.derives_from:
                        keep.derives_from.append(o.id)
                self._durable_write(keep, op=_OP_PUT, base_revision=None,
                                    backend_call=lambda: self.backend.put(keep),
                                    team=team, ledger=led)
                self._bump_write()
            elif p.kind == PRUNE:
                for o in p.olds:
                    self._durable_write(o, op=_OP_DELETE, base_revision=self._base_revision(o),
                                        backend_call=lambda o=o: self.backend.delete(o.id),
                                        team=team, ledger=led)
                self._bump_write(max(1, len(p.olds)))
            elif p.kind == ARCHIVE:
                # DB.S5 — THE NEVER-DELETE PATH, and the contrast with the PRUNE branch directly
                # above is the point. PRUNE issues `_OP_DELETE`; ARCHIVE issues `_OP_UPDATE` on
                # every item and touches nothing but the status and the validity window. The row,
                # the value, the provenance and every approved field survive, so an archival is
                # reversible in a way a prune is not — which is what makes it safe to let a size
                # heuristic propose it at all.
                for o in p.olds:
                    lifecycle.close_window(o, now_iso())
                    o.status = ARCHIVED
                    self._durable_write(o, op=_OP_UPDATE, base_revision=self._base_revision(o),
                                        backend_call=lambda o=o: self.backend.update(o),
                                        team=team, ledger=led)
                self._bump_write(max(1, len(p.olds)))

        outcome = self._gated_commit(p.subject, content, _commit,
                                     self.render_consolidation(p), confirm=confirm,
                                     assume_yes=assume_yes, policy=policy, ledger=led)
        if outcome.committed:
            _log(True, decision)
            if team:
                self._best_effort_flush()    # flush when healthy; offline → journaled, not lost
            return HealingResult(changed=True, message=decision)
        if outcome.findings:
            _log(False, "blocked")
            return HealingResult(changed=False, aborted=True, blocked=True,
                                 message="blocked: secret detected — not applied")
        _log(False, "declined")
        return HealingResult(changed=False, aborted=True,
                             message="declined at the human gate")

    def close(self) -> None:
        self.backend.close()
