"""The memory store's promotion and review-lifecycle methods (promote, propose, approve, reject, publish, rollback).

Moved out of `memory/store.py` verbatim (0.0.31 X2b, SX-9): a pure move, no behaviour change.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations
from ..swallow import swallowed

from typing import Any, Callable, List, Optional
from .item import MemoryItem
from .store_types import (PromoteResult, ReviewResult, ScopePromoteResult, _OP_PUT, _OP_UPDATE,
                          _current_run)


class _ReviewMixin:
    """Methods of `MemoryStore`, moved here verbatim from `memory/store.py` (0.0.31 X2b, SX-9); `MemoryStore` inherits them."""

    # --- enforcement promotion (TM.S7 — the human-gated moment, doc 62 §4 + P2) ----------
    def render_promotion(self, item: MemoryItem, old: str, new: str, direction: str) -> str:
        """The gate surface for an enforcement change — honest about what it does (and doesn't):
        it moves the BINDING only, the rule text is untouched."""
        from .intelligence import provenance_block
        verb = {"promote": "PROMOTE", "demote": "DEMOTE"}.get(direction, "CHANGE")
        return (f"mokata · {verb} rule enforcement [{item.governance_kind}] {item.subject}: "
                f"{old} → {new}\nThis changes ONLY the enforcement binding — the rule's condition "
                f"({item.value!r}) is NOT rewritten."
                # R9 — whose rule this is, and on whose approval it currently stands. Making a
                # rule HARD is the highest-leverage change in the store; the reader should know
                # whether they are hardening their own decision or somebody else's.
                + provenance_block(item, label="this rule") +
                "\nNothing changes unless you approve.")

    def _record_enforcement_change(self, item: MemoryItem, old: str, new: str,
                                   direction: str, actor: str, approval_seq: Any) -> None:
        """Audit the promotion (doc 62 §6 who/old→new/approval). `approval_seq` is the REAL seq the
        WriteGate returned for its `approved` entry (B2) — NOT `len(ledger)`, which a concurrent
        append could have moved past the actual approval."""
        if self._ledger is not None:
            self._ledger.record("enforcement_change", subject=item.subject, item_id=item.id,
                                 gkind=item.governance_kind, direction=direction,
                                 old=old, new=new, actor=actor, approval_seq=approval_seq,
                                 run=_current_run())

    def promote(self, item_id: str, to: str,
                confirm: Optional[Callable[[str], bool]] = None,
                assume_yes: bool = False, actor: str = "user") -> PromoteResult:
        """Change a RULE's enforcement binding to `to` (advisory|soft|hard) — the ONE gated moment
        (doc 62 §4 + P2). Human-gated through the WriteGate + ledgered (who/old→new/approval).
        Changes ONLY the binding — the rule's condition is byte-identical. Works both ways: a
        raise is a 'promote', a lower level is a 'demote' (also gated). Fail-closed: an unknown
        level, a missing item, or a non-rule item makes NO change and writes nothing."""
        from .item import (ENFORCEMENT_LEVELS, RULE as _RULE, enforcement_rank,
                           governance_kind)
        if to not in ENFORCEMENT_LEVELS:
            return PromoteResult(False, aborted=True,
                                 message=f"unknown enforcement level '{to}' "
                                         f"(use {'/'.join(ENFORCEMENT_LEVELS)})")
        item = self.get(item_id)
        if item is None:
            return PromoteResult(False, aborted=True,
                                 message=f"no memory item with id '{item_id}'")
        if governance_kind(item.kind) != _RULE:
            return PromoteResult(False, aborted=True, item=item,
                                 message=f"enforcement applies only to rules; "
                                         f"'{item.subject}' is a {item.governance_kind}")
        # D6 — a promotion is a read-modify-WRITE of the whole doc: it rewrites every field to
        # change one binding. On a newer doc that rewrite is the strip.
        refusal = self._downgrade_refusal(item)
        if refusal is not None:
            return PromoteResult(False, aborted=True, item=item, message=refusal)
        old = item.effective_enforcement
        if old == to:
            return PromoteResult(False, aborted=False, item=item, old=old, new=to,
                                 direction="unchanged",
                                 message=f"'{item.subject}' is already {to} (no change)")
        direction = "promote" if enforcement_rank(to) > enforcement_rank(old) else "demote"

        original_value, original_kind = item.value, item.kind    # prove the condition is untouched
        team = self._team_mode()

        def _commit() -> None:
            item.enforcement = to                # the BINDING only — value/kind/subject untouched
            self._stamp_author(item)             # TM.S10 — real author on the promotion write (M-1)
            # TM.S5c — team: journal-first + CAS (never direct-to-backend); local: today's path.
            self._durable_write(item, op=_OP_UPDATE, base_revision=self._base_revision(item),
                                backend_call=lambda: self.backend.update(item), team=team)
            self._bump_write()

        # The universal WriteGate (secret-scan is a no-op — the condition isn't changing — + the
        # human gate over render_promotion + the audit ledger). No second gate path.
        outcome = self._gated_commit(item.subject, item.subject, _commit,
                                     self.render_promotion(item, old, to, direction),
                                     confirm=confirm, assume_yes=assume_yes)
        if not outcome.committed:
            # declined / blocked → nothing changed; the in-memory item stays as it was.
            item.value, item.kind = original_value, original_kind
            return PromoteResult(False, aborted=True, item=item, old=old, new=to,
                                 direction=direction, message="declined at the human gate")
        self._record_enforcement_change(item, old, to, direction, actor, outcome.approval_seq)
        if team:
            self._best_effort_flush()            # flush when healthy; offline → journaled, not lost
        return PromoteResult(True, aborted=False, item=item, old=old, new=to,
                             direction=direction, message=f"{direction}d {item.subject}: "
                                                          f"{old} → {to}")

    # --- scope promotion (TM.S10 — the audience-widening gate, doc 52 M-2 + P2) -----------
    def render_scope_promotion(self, item: MemoryItem, old: str, new: str) -> str:
        """The gate surface for a SCOPE promotion — honest that it widens the AUDIENCE (who can
        see the item), not its content."""
        from .intelligence import provenance_block
        return (f"mokata · PROMOTE scope [{item.subject}]: {old} → {new}\nThis WIDENS who can see "
                f"this item (its content is NOT changed)."
                # R9 — widening the audience of content you did not write is the M-2 half of the
                # same risk: the reader is vouching for someone else's item to a bigger room.
                + provenance_block(item, label="this item") +
                "\nNothing changes unless you approve.")

    def _record_scope_promotion(self, item: MemoryItem, old: str, new: str, actor: str,
                                approval_seq: Any) -> None:
        """Audit the scope promotion (doc 62 §6 who/old→new/approval). `approval_seq` is the REAL
        seq the WriteGate returned for its `approved` entry (B2), not `len(ledger)`."""
        if self._ledger is not None:
            self._ledger.record("scope_promotion", subject=item.subject, item_id=item.id,
                                 old=old, new=new, actor=actor, approval_seq=approval_seq)

    def promote_scope(self, item_id: str, to_level: str, to_id: Optional[str] = None,
                      confirm: Optional[Callable[[str], bool]] = None,
                      assume_yes: bool = False, actor_id: Optional[str] = None
                      ) -> ScopePromoteResult:
        """Broaden an item's scope TO `to_level` (personal→category→project→team→global) — the
        audience-widening act (doc 52 M-2). SEPARATE from the S7 enforcement promotion; both gated.
        Requires the promotion-approver role at the target scope (team mode) — human-gated through
        the WriteGate + ledgered (who/old→new/approval). Fail-closed: an unknown level, a missing
        item, a non-broadening move, a missing role, or an undeterminable grant makes NO change and
        writes nothing. Local/zero-config (no policy) → a single user has full authority."""
        from .scope import DEFAULT_SCOPE_LEVEL, is_valid_scope, scope_depth
        who = actor_id or self.identity or "user"
        if not is_valid_scope(to_level):
            return ScopePromoteResult(False, aborted=True,
                                      message=f"unknown scope level '{to_level}'")
        item = self.get(item_id)
        if item is None:
            return ScopePromoteResult(False, aborted=True,
                                      message=f"no memory item with id '{item_id}'")
        # D6 — a scope promotion rewrites the whole doc to widen its audience. On a newer doc that
        # rewrite is the strip — and it would ALSO broadcast the stripped item to more people.
        refusal = self._downgrade_refusal(item)
        if refusal is not None:
            return ScopePromoteResult(False, aborted=True, item=item, message=refusal)
        old = item.scope_level or DEFAULT_SCOPE_LEVEL
        # Only BROADENING is gated here (doc 52 M-2): the target must be strictly broader (smaller
        # depth). A same/narrower target is refused — narrowing an audience is not a promotion.
        if scope_depth(to_level) >= scope_depth(old):
            return ScopePromoteResult(False, aborted=True, item=item, old=old, new=to_level,
                                      message=f"scope promotion only BROADENS: {old} → {to_level} "
                                              f"is not a widening (target must be broader)")
        # Access: promotion-approver at the target (broader) scope. Fail-closed on any doubt.
        if self.access is not None and getattr(self.access, "enforce", False):
            from .scope import CATEGORY as _CAT
            cat = to_id if to_level == _CAT else None
            try:
                permitted = self.access.can_promote_scope(who, to_level, cat)
            except Exception:
                swallowed()
                permitted = False
            if not permitted:
                return ScopePromoteResult(False, aborted=True, item=item, old=old, new=to_level,
                                          message=(f"access denied: {who} lacks the "
                                                   f"promotion-approver role for [{to_level}] — "
                                                   f"scope promotion refused (nothing written)"))

        original_level, original_id = item.scope_level, item.scope_id
        team = self._team_mode()

        def _commit() -> None:
            item.scope_level = to_level
            item.scope_id = to_id if to_id is not None else ""
            self._stamp_author(item)             # TM.S10 — real author on the promotion write (M-1)
            # TM.S5c — team: journal-first + CAS (never direct-to-backend); local: today's path.
            self._durable_write(item, op=_OP_UPDATE, base_revision=self._base_revision(item),
                                backend_call=lambda: self.backend.update(item), team=team)
            self._bump_write()

        outcome = self._gated_commit(item.subject, item.subject, _commit,
                                     self.render_scope_promotion(item, old, to_level),
                                     confirm=confirm, assume_yes=assume_yes)
        if not outcome.committed:
            item.scope_level, item.scope_id = original_level, original_id   # untouched on decline
            return ScopePromoteResult(False, aborted=True, item=item, old=old, new=to_level,
                                      message="declined at the human gate")
        self._record_scope_promotion(item, old, to_level, who, outcome.approval_seq)
        if team:
            self._best_effort_flush()            # flush when healthy; offline → journaled, not lost
        return ScopePromoteResult(True, aborted=False, item=item, old=old, new=to_level,
                                  message=f"promoted {item.subject}: {old} → {to_level}")

    # --- PM review workflow (TM.S11 — the review state machine + roles, doc 62 §6 + P2) --------
    def review_required(self) -> bool:
        """True only when an ENFORCING access policy is present (team mode) — the review workflow
        engages: proposed changes enter as Drafts and must be reviewed before they publish. In
        local/zero-config (no policy) a single user needs NO review: edits/promotions publish
        directly, byte-identical to today (doc 63 §5)."""
        return bool(self.access is not None and getattr(self.access, "enforce", False))

    def _can_approve(self, who: Optional[str], scope: str, category: Optional[str]) -> bool:
        """Fail-closed approver check (TM.S11): does `who` hold the approver role at `scope`
        (+category)? A non-enforcing policy (local) needs no approval → True. Any doubt → deny."""
        if self.access is None or not getattr(self.access, "enforce", False):
            return True
        try:
            return self.access.can_approve(who, scope, category)
        except Exception:
            swallowed()
            return False

    @staticmethod
    def _review_state(item: MemoryItem) -> str:
        return (getattr(item, "review", None) or {}).get("state", "")

    def pending_reviews(self) -> List[MemoryItem]:
        """The proposals awaiting a decision — Draft / In-Review / Approved-not-yet-published — for
        the PM's `mokata memory review` list. Read-only: PROPOSED status keeps them out of live
        recall; PUBLISHED (→ ACTIVE) and REJECTED proposals are already excluded by status."""
        from .item import PROPOSED
        return [i for i in self.backend.all(statuses=(PROPOSED,))
                if i.mtype in self.enabled_types]

    def _record_review(self, kind: str, item: MemoryItem, *, actor: str, diff: str,
                       approval_seq: Any, **fields: Any) -> None:
        """Audit a review step (doc 62 §6 who/what/when/approval + the rendered diff). `approval_seq`
        is the REAL seq the WriteGate returned for its `approved` entry (B2), not `len(ledger)` —
        the same fix as promote / scope-promotion."""
        if self._ledger is not None:
            self._ledger.record(kind, subject=item.subject, item_id=item.id, actor=actor,
                                diff=diff, approval_seq=approval_seq, **fields)

    def propose(self, item: MemoryItem, *, base_id: str = "", change: str = "new",
                proposer: Optional[str] = None,
                confirm: Optional[Callable[[str], bool]] = None,
                assume_yes: bool = False) -> ReviewResult:
        """Enter a proposed change into the review workflow as a DRAFT (doc 62 §6). The proposal is
        stored NOT-live (status PROPOSED) — it only goes live when PUBLISHED. Editor edits, S7
        enforcement promotions, and S9 formula proposals all feed this. Human-gated (secret-scan +
        the human gate + ledger) — a proposer must hold edit rights at the item's scope (fail-closed
        in team mode; a no-op in local). `base_id` is the published item this change supersedes
        (for the diff + rollback); `change` labels the origin (edit|enforce|formula|new)."""
        from .review import DRAFT
        who = proposer or self.identity or "user"
        # The proposer is an Editor/Author: they must be permitted to write at this scope (S10).
        denied = self._access_denied_edit(item)
        if denied is not None:
            return ReviewResult(False, aborted=True, message=denied)
        # D6 — the proposal doc itself is written (as a not-live DRAFT). `base` is only READ here
        # (for the diff); publishing is what rewrites it, and `_transition` guards it there.
        refusal = self._downgrade_refusal(item) or self._grounding_refusal(item)
        if refusal is not None:
            return ReviewResult(False, aborted=True, message=refusal)
        base = self.get(base_id) if base_id else None

        from .item import PROPOSED
        from .review import diff_line, render_transition
        item.status = PROPOSED
        item.review = {"state": DRAFT, "proposer": who, "approver": "",
                       "base_id": base_id or "", "change": change}
        diff = diff_line(base, item)
        team = self._team_mode()

        def _commit() -> None:
            self._stamp_author(item)
            # TM.S5c — a NEW draft is believed-new (base_revision None → INSERT-or-conflict).
            self._durable_write(item, op=_OP_PUT, base_revision=None,
                                backend_call=lambda: self.backend.put(item), team=team)
            self._bump_write()

        outcome = self._gated_commit(
            item.subject, f"{item.subject}\n{item.value}", _commit,
            render_transition(item, base, "", DRAFT, who),
            confirm=confirm, assume_yes=assume_yes)
        if not outcome.committed:
            if outcome.findings:
                return ReviewResult(False, aborted=True,
                                    message="blocked: secret detected — not proposed")
            return ReviewResult(False, aborted=True, message="declined at the human gate")
        self._record_review("review_transition", item, actor=who, diff=diff,
                            approval_seq=outcome.approval_seq, frm="", to=DRAFT, change=change)
        if team:
            self._best_effort_flush()            # flush when healthy; offline → journaled, not lost
        return ReviewResult(True, item=item, state=DRAFT,
                            message=f"proposed {item.subject} as a Draft ({item.id})")

    def _transition(self, item_id: str, to_state: str, *, actor: Optional[str] = None,
                    confirm: Optional[Callable[[str], bool]] = None,
                    assume_yes: bool = False) -> ReviewResult:
        """Move a proposal one step through Draft→In-Review→Approved→Published (or →Rejected). Each
        transition is human-gated + ledgered with the rendered diff (doc 62 §6). Fail-closed: an
        unknown item, a non-proposal, an ILLEGAL transition, a self-approval, or a missing approver
        role makes NO change and writes nothing (deny on doubt)."""
        from . import review as R
        from .item import ACTIVE, REJECTED as REJECTED_STATUS, SUPERSEDED
        who = actor or self.identity or "user"
        item = self.get(item_id)
        if item is None:
            return ReviewResult(False, aborted=True, message=f"no memory item with id '{item_id}'")
        # D6 — every transition rewrites the proposal doc (its review state), and PUBLISH also
        # rewrites the base it supersedes. Refuse before any of the workflow checks: a refusal is
        # not a workflow outcome, and nothing here has written yet.
        refusal = self._downgrade_refusal(item)
        if refusal is not None:
            return ReviewResult(False, aborted=True, item=item, message=refusal)
        frm = self._review_state(item)
        if not R.is_valid_state(frm) or frm == "":
            return ReviewResult(False, aborted=True, item=item,
                                message=f"'{item.subject}' is not a proposal in the review workflow")
        if not R.can_transition(frm, to_state):
            return ReviewResult(False, aborted=True, item=item, state=frm,
                                message=f"illegal transition {frm} → {to_state} for "
                                        f"'{item.subject}' (refused, fail-closed)")

        scope, cat, _owner = self._item_scope_cat(item)
        proposer = (item.review or {}).get("proposer", "")

        # APPROVE — the separation-of-duties + named-approver gate (HARD, fail-closed).
        if to_state == R.APPROVED:
            if not R.separation_ok(proposer, who):
                msg = (f"separation of duties: {who} proposed this change and may not self-approve"
                       if who and who == proposer
                       else "separation of duties: a distinct approver identity is required")
                return ReviewResult(False, aborted=True, item=item, state=frm, message=msg)
            if not self._can_approve(who, scope, cat):
                return ReviewResult(False, aborted=True, item=item, state=frm,
                                    message=f"access denied: {who} is not an approver for "
                                            f"[{scope}] — cannot approve (ask the project PM)")

        # PUBLISH — required-review: a recorded, still-valid approver sign-off is mandatory, AND
        # (TM.S5c fold-in) separation of duties at publish too — the proposer may not publish their
        # own change (fail-closed), not only self-approve. A distinct publisher is required.
        if to_state == R.PUBLISHED:
            if not R.separation_ok(proposer, who):
                msg = ("separation of duties: the proposer may not publish their own change"
                       if who and who == proposer
                       else "separation of duties: a distinct publisher identity is required")
                return ReviewResult(False, aborted=True, item=item, state=frm, message=msg)
            approver = (item.review or {}).get("approver", "")
            if not approver or not self._can_approve(approver, scope, cat):
                return ReviewResult(False, aborted=True, item=item, state=frm,
                                    message="publish blocked: no required-approver sign-off "
                                            "recorded (a change can't publish without review)")

        base = self.get((item.review or {}).get("base_id", "")) or None
        # D6 — PUBLISH supersedes `base`, which is a write-back of the BASE's doc. A newer base
        # refuses the whole transition: publishing the successor while failing to supersede its
        # base would leave two live items claiming the same subject.
        refusal = self._downgrade_refusal(base)
        if refusal is not None:
            return ReviewResult(False, aborted=True, item=item, state=frm, message=refusal)
        diff = R.diff_line(base, item)
        team = self._team_mode()

        def _commit() -> None:
            item.review = dict(item.review or {})
            item.review["state"] = to_state
            if to_state == R.APPROVED:
                item.review["approver"] = who
            elif to_state == R.PUBLISHED:
                item.status = ACTIVE                     # now live
                if base is not None and base.status == ACTIVE:
                    base.status = SUPERSEDED             # supersede lineage → rollback
                    if base.id not in item.supersedes:
                        item.supersedes.append(base.id)
                    # TM.S5c — the superseded prior is its own CAS-guarded team write.
                    self._durable_write(base, op=_OP_UPDATE,
                                        base_revision=self._base_revision(base),
                                        backend_call=lambda: self.backend.update(base), team=team)
            elif to_state == R.REJECTED:
                item.status = REJECTED_STATUS            # terminal, never live
            self._stamp_author(item)
            # TM.S5c — team: journal-first + CAS (never direct-to-backend); local: today's path.
            self._durable_write(item, op=_OP_UPDATE, base_revision=self._base_revision(item),
                                backend_call=lambda: self.backend.update(item), team=team)
            self._bump_write()

        outcome = self._gated_commit(item.subject, item.subject, _commit,
                                     R.render_transition(item, base, frm, to_state, who),
                                     confirm=confirm, assume_yes=assume_yes)
        if not outcome.committed:
            return ReviewResult(False, aborted=True, item=item, state=frm,
                                message="declined at the human gate")
        self._record_review("review_transition", item, actor=who, diff=diff,
                            approval_seq=outcome.approval_seq, frm=frm, to=to_state)
        if team:
            self._best_effort_flush()            # flush when healthy; offline → journaled, not lost
        return ReviewResult(True, item=item, state=to_state,
                            message=f"{item.subject}: {frm} → {to_state}")

    def submit_for_review(self, item_id: str, **kw) -> ReviewResult:
        """Draft → In-Review (the proposer advances their draft). Gated + ledgered."""
        from .review import IN_REVIEW
        return self._transition(item_id, IN_REVIEW, **kw)

    def approve(self, item_id: str, **kw) -> ReviewResult:
        """In-Review → Approved. HARD separation of duties (proposer ≠ approver) + the named
        approver role at the item's scope/category are enforced, fail-closed (doc 62 §6)."""
        from .review import APPROVED
        return self._transition(item_id, APPROVED, **kw)

    def reject(self, item_id: str, **kw) -> ReviewResult:
        """Reject a proposal (from any non-terminal state) → terminal Rejected. Gated + ledgered."""
        from .review import REJECTED
        return self._transition(item_id, REJECTED, **kw)

    def publish(self, item_id: str, **kw) -> ReviewResult:
        """Approved → Published: the change goes LIVE and supersedes the item it changed (rollback
        lineage). Blocked without a recorded required-approver sign-off (fail-closed, doc 62 §6)."""
        from .review import PUBLISHED
        return self._transition(item_id, PUBLISHED, **kw)

    def rollback(self, item_id: str, *, actor: Optional[str] = None,
                 confirm: Optional[Callable[[str], bool]] = None,
                 assume_yes: bool = False) -> ReviewResult:
        """Restore the PRIOR published item this one superseded — the one-click restore over the
        supersede lineage (doc 62 §6). Human-gated + ledgered; requires approver rights in team
        mode (a PM action), fail-closed. No item / no lineage → nothing changes."""
        from .item import ACTIVE, SUPERSEDED
        from .review import render_rollback, diff_line
        who = actor or self.identity or "user"
        item = self.get(item_id)
        if item is None:
            return ReviewResult(False, aborted=True, message=f"no memory item with id '{item_id}'")
        prior_ids = list(getattr(item, "supersedes", []) or [])
        prior = None
        for pid in reversed(prior_ids):                  # the most-recent superseded ancestor
            prior = self.get(pid)
            if prior is not None:
                break
        if prior is None:
            return ReviewResult(False, aborted=True, item=item,
                                message=f"nothing to roll back: '{item.subject}' has no prior "
                                        "in its supersede lineage")
        # D6 — a rollback rewrites BOTH docs (the current steps aside, the prior is restored). If
        # either is newer than this build, neither is touched — a half-rollback would leave the
        # store with no live item at all.
        refusal = self._downgrade_refusal(item, prior)
        if refusal is not None:
            return ReviewResult(False, aborted=True, item=item, message=refusal)
        scope, cat, _owner = self._item_scope_cat(item)
        if not self._can_approve(who, scope, cat):
            return ReviewResult(False, aborted=True, item=item,
                                message=f"access denied: {who} is not an approver for [{scope}] "
                                        "— cannot roll back")
        diff = diff_line(item, prior)
        team = self._team_mode()

        def _commit() -> None:
            item.status = SUPERSEDED                     # the current one steps aside
            prior.status = ACTIVE                        # restore the prior
            self._stamp_author(prior)
            # TM.S5c — both writes are CAS-guarded team journals (never direct-to-backend); local
            # is today's two backend updates.
            self._durable_write(item, op=_OP_UPDATE, base_revision=self._base_revision(item),
                                backend_call=lambda: self.backend.update(item), team=team)
            self._durable_write(prior, op=_OP_UPDATE, base_revision=self._base_revision(prior),
                                backend_call=lambda: self.backend.update(prior), team=team)
            self._bump_write(2)

        outcome = self._gated_commit(item.subject, item.subject, _commit,
                                     render_rollback(item, prior),
                                     confirm=confirm, assume_yes=assume_yes)
        if not outcome.committed:
            return ReviewResult(False, aborted=True, item=item,
                                message="declined at the human gate")
        self._record_review("review_rollback", item, actor=who, diff=diff,
                            approval_seq=outcome.approval_seq, restored=prior.id)
        if team:
            self._best_effort_flush()            # flush when healthy; offline → journaled, not lost
        return ReviewResult(True, item=prior, state="published",
                            message=f"rolled back {item.subject}: restored {prior.id}")
