"""C1/C2/C6/C8/C9 — the memory store: mokata's own memory logic over a pluggable backend.

Responsibilities:
  - C6 human-gated writes: nothing reaches the backend without explicit approval.
  - C9 per-type toggles: memory is on by default; a disabled type is refused on write
    and never surfaced on read (reuses the Stage 2 settings-toggle mechanism).
  - C5 resolution: apply a surfaced healing proposal — approve/edit/reject, default none.
  - C8 instrumentation: count reads vs writes (persisted via the state surface).
The backend is chosen THROUGH the capability router (`memory_store`) — no second
detection path; SQLite is the guaranteed floor.
"""

from __future__ import annotations
from ..swallow import swallowed

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .backends import MemoryBackend
# PRE-SIMP (0.0.15) — backend build/select/scope/identity resolution moved to `selection.py` (the
# deprecated-backend selection branches land in ONE file for the SIMP.S3 removal). Re-exported
# here so every existing `from .store import build_backend` / `from ..memory.store import X` caller
# works unchanged — no caller edits needed.
from .selection import (  # noqa: F401 - re-export shim (import-compat)
    MEMORY_DIRNAME,
    _identity_and_access_for,
    _overlay_for_team,
    _scope_context_for,
    _select_raw_backend,
    build_backend,
    select_memory_backend,
)
# R6 (0.0.27 HOOK-BUDGET-1M-MARGIN) — `consolidation` and `healing` are imported INSIDE the
# methods that use them (the heal / consolidate flows), never at module scope: the per-prompt hook
# opens a store on every turn and runs neither, and their six dataclasses cost it ~4 ms of a 150 ms
# budget. The annotations naming their types are strings (`from __future__ import annotations`).
TYPE_CHECKING = False
if TYPE_CHECKING:
    from .consolidation import ConsolidationProposal, SummaryDrafter
    from .healing import HealingProposal
from .item import ACTIVE, DECISION, DEFAULT_TOP_K, MEMORY_TYPES
from .item import MemoryItem, approval_ledger_id_of, downgrade_refusal, now_iso
from . import lifecycle
from ..degrade import FAILURE_LOCAL_IO, note_degraded
from ..errors import failure_class_of
from .store_types import (MEMORY_SETTINGS_KEY, MEMORY_STATS_KEY, MemoryDisabledError, MemoryError,
                          MemoryStats, WriteResult, _LazyLiveGraphScorer, _OP_DELETE, _OP_PUT,
                          _OP_UPDATE, _PROJECT_CURRENT, enabled_memory_types, merge_counters)
from .store_healing import _HealingMixin
from .store_review import _ReviewMixin

class MemoryStore(_ReviewMixin, _HealingMixin):
    def __init__(self, backend: MemoryBackend,
                 enabled_types: Tuple[str, ...] = MEMORY_TYPES,
                 stats_store: Any = None,
                 stats_key: str = MEMORY_STATS_KEY,
                 ledger: Any = None,
                 embedder: Any = None,
                 knowledge_layer: Any = None,
                 surface: Any = None,
                 scope_context: Any = None,
                 identity: Any = None,
                 access: Any = None,
                 read_routing: Any = None,
                 team_writer: Any = None) -> None:
        self.backend = backend
        # PRE-SIMP (0.0.15) — the injected TEAM-mode write strategy (doc 91 layering seed). None
        # (from_router / direct construction) => resolved lazily to the default `TeamWriter` on first
        # team write, so behaviour is byte-identical whether injected or not. Set (from_surface) =>
        # the collab-layer writer resolved where the surface is built, so `store` no longer reaches
        # UP to team_journal/team_audit/teamdb itself — SIMP.S3 can evolve the writers behind it.
        self._team_writer = team_writer
        # CM.S2 (C-2) — the ONE read-routing decision (degrade.ReadRoutingDecision) for this
        # store. None (local/zero-config/direct construction) => never degraded, byte-identical.
        # Set (from_surface) => carries whether a team-mode read is served from the LOCAL
        # fallback, so every read surface can mark it LOUDLY degraded instead of silently.
        self.read_routing = read_routing
        self.enabled_types = tuple(enabled_types)
        # TM.S10 — the REAL run identity (doc 52 M-1). None (direct/local construction) => the
        # author placeholder is untouched (byte-identical). When set (from_surface), it stamps the
        # real author on every durable write, replacing the "user" placeholder.
        self.identity = identity
        # TM.S10 — the config-derived access policy (doc 52 M-2). None (local/zero-config) => NO
        # enforcement: every read/edit/scope-promotion is allowed, byte-identical to today. Set
        # (team mode) => reads are filtered + non-permitted writes/promotions refused, fail-closed.
        self.access = access
        # TM.S6 — the working scope context for the UNION read (doc 62 §2). None (the default and
        # every local/zero-config store) means NO scope filtering — recall is byte-identical to
        # pre-TM.S6. When set (team mode), reads return the union of items across the scope path.
        self.scope_context = scope_context
        self.embedder = embedder        # Stage 35e — None => semantic tier off (local-first)
        self.semantic_skipped = False   # 0.0.26 O12 — a model embedder deliberately not loaded
        self.knowledge_layer = knowledge_layer   # Stage 35f — live graph-proximity tier
        self._stats_store = stats_store
        self._stats_key = stats_key
        self._ledger = ledger
        # TM.S5b — the surface is present only when built via `from_surface`; it enables the
        # team-mode journal-first write path. None (from_router / direct construction) => the
        # local backend path only, byte-for-byte unchanged (zero-config default).
        self._surface = surface
        self.stats = MemoryStats()
        if stats_store is not None:
            existing = stats_store.read(stats_key)
            if existing:
                self.stats = MemoryStats.from_dict(existing)

    # --- construction (backend always via the router) -----------------------
    @classmethod
    def from_router(cls, router: Any, root: str,
                    enabled_types: Optional[Tuple[str, ...]] = None,
                    stats_store: Any = None,
                    project: Optional[str] = None) -> "MemoryStore":
        backend = select_memory_backend(router, root, project=project)
        types = enabled_types if enabled_types is not None else MEMORY_TYPES
        return cls(backend, enabled_types=types, stats_store=stats_store)

    @classmethod
    def from_surface(cls, surface: Any,
                     project: Any = _PROJECT_CURRENT, *,
                     knowledge: bool = True, load_model: bool = True) -> "MemoryStore":
        # 0.0.26 O12 — `knowledge=False` builds the store with NO knowledge layer: the per-prompt
        # hook, which supplies its own off-path graph tier (`memory.graph_anchors`) and must not pay
        # for the layer's construction (router, freshness session, run resolution) on every prompt.
        # Stage 71a — SCOPE the shared backend to the current project by default. `project` can be
        # overridden for review: a specific id (str), or `ALL_PROJECTS` (None) to span all.
        from ..project import project_id
        scope = project_id(surface) if project is _PROJECT_CURRENT else project
        # CM.S2 (C-2) — compute the ONE read-routing decision FIRST (mode + shared-backend
        # verdict from the same cached E2 probe), then route the backend through it. Local mode
        # returns a non-degraded decision with NO probe (zero-network hot path, byte-identical).
        from ..degrade import resolve_read_routing
        routing = resolve_read_routing(surface)
        backend = select_memory_backend(surface.router, surface.mokata_dir,
                                        project=scope, routing=routing)
        # attach the audit ledger so consolidation proposals/decisions are recorded (I3)
        from ..govern import AuditLedger
        from .embed import make_embedder
        # Stage 35e: semantic tier is OPT-IN — `settings.memory.embedder` (e.g. "hashing");
        # absent => None => semantic off (lexical floor only). Local-first, no network.
        embedder_name = (surface.manifest.setting("memory", {}) or {}).get("embedder")
        # 0.0.26 O12 — `load_model=False` (the per-prompt hook) never loads an embedding MODEL: the
        # semantic tier is OFF for that recall and `semantic_skipped` lets the caller SAY so. The
        # cheap embedders (hashing) still run; so does `auto` where the extra is absent (= hashing).
        from .embed import would_load_model
        semantic_skipped = not load_model and would_load_model(embedder_name)
        embedder = None if semantic_skipped else make_embedder(embedder_name)
        # Stage 35f: auto-wire the live graph-proximity tier from the in-repo knowledge layer
        # (degrade-clean — on the grep floor it contributes nothing). Defensive: a layer
        # build problem must never break memory.
        knowledge_layer = None
        if knowledge:
            try:
                from ..knowledge import KnowledgeLayer
                knowledge_layer = KnowledgeLayer.from_surface(surface)
            except Exception:
                swallowed()
                knowledge_layer = None
        # TM.S10 — the REAL run identity (doc 52 M-1 / doc 63 §5): stamp the actual author on every
        # durable write, not the "user" placeholder. Reuses team_audit.actor() (the run identity —
        # full session identity is 0.0.13). The access POLICY only enforces in TEAM mode (doc 62 §6);
        # local/zero-config gets identity stamping but NO enforcement (byte-identical), so a single
        # user keeps full personal access. Fail-safe: any error degrades to no identity / no policy.
        identity, access = _identity_and_access_for(surface)
        # PRE-SIMP (0.0.15) — resolve the TEAM-writer strategy HERE, where the surface is built, so
        # the store never imports the collab layer (team_journal/team_audit/teamdb) at its own edge.
        from .team_writer import TeamWriter
        store = cls(backend, enabled_types=enabled_memory_types(surface.manifest),
                   stats_store=surface.state,
                   ledger=AuditLedger.from_mokata_dir(surface.mokata_dir),
                   embedder=embedder, knowledge_layer=knowledge_layer, surface=surface,
                   scope_context=_scope_context_for(surface, scope),
                   identity=identity, access=access, read_routing=routing,
                   team_writer=TeamWriter())
        store.semantic_skipped = semantic_skipped
        return store

    # --- scope (TM.S6, doc 62 §2) -------------------------------------------
    def scoped_active(self, mtype: Optional[str] = None) -> List[MemoryItem]:
        """The active items VISIBLE in the working scope: the UNION up the scope path, then filtered
        to what the identity may READ (TM.S10). With no scope context AND no access policy
        (local/zero-config) this is exactly `all_active` — byte-identical recall. Counts one read
        (like `all_active`), so instrumentation is unchanged."""
        return self._visible_filter(self.all_active(mtype=mtype,
                                                    scope_context=self.scope_context))

    # --- R-1 (DB.S8) the BOUNDED candidate read -----------------------------
    def candidate_scope_path(self) -> Optional[List[Any]]:
        """The scope path to send DOWN with a candidate query, or `None`.

        `None` in exactly the two cases `peek_active` already omits it: no scope context (local /
        zero-config), or a backend whose backfill has not run. Omitting it is always SAFE — the
        hydrated set still goes through `_visible_filter`, so this can only ever change how many
        rows the database returns, never which ones survive.
        """
        if self.scope_context is None:
            return None
        if not getattr(self.backend, "supports_scope_pushdown", False):
            return None
        from .scope import scope_path
        return scope_path(self.scope_context)

    def hydrate_candidates(self, ids: Any, *, subjects: Any = (),
                           mtype: Optional[str] = None,
                           count_read: bool = True) -> List[MemoryItem]:
        """R-1 — `scoped_active`'s BOUNDED twin: the same visibility rule over the rows the tiers
        NOMINATED instead of over every active row.

        The visibility half is deliberately unchanged and shares `_visible_filter` with
        `scoped_active`, so scope union, precedence and readability keep exactly ONE implementation.
        What changes is only how many rows reach it: ~150 nominated ids and their precedence groups
        rather than the whole active set (51,606 rows at DB.S8's 100k fixture).

        It COUNTS a read by default, like `scoped_active`, so `memory_stats.reads` — which
        `/mokata:govern` surfaces as the read/write ratio — keeps meaning the same thing across
        this change.

        JIT-STAMP-SEAM — `count_read=False` is the NON-COUNTING twin, and it is the same split
        `peek_visible_active` already makes against `scoped_active`: split the INSTRUMENTATION,
        never the rule (DB.S7c1). The per-turn injection reads through here on EVERY prompt, and a
        counted read per turn is exactly the JIT-RECALL-COUNTS-A-READ defect one layer up —
        `memory_stats.reads` would become a count of turns. Visibility, precedence and readability
        are untouched by the flag: there is still ONE `_visible_filter` and one rule, and the only
        thing that moves is whether the counter does.
        """
        if count_read:
            self._bump_read()
        items = self.backend.hydrate(list(ids), subjects=list(subjects), statuses=(ACTIVE,),
                                     scope_path=self.candidate_scope_path())
        if mtype is not None:
            items = [i for i in items if i.mtype == mtype]
        return self._visible_filter([i for i in items if i.mtype in self.enabled_types])

    def peek_visible_active(self, mtype: Optional[str] = None) -> List[MemoryItem]:
        """`scoped_active`'s NON-COUNTING twin — the SAME visible set, read without moving the
        read counter or persisting stats.

        For the surfaces that AUTO-INJECT memory rather than answer a user's recall: the always-on
        rules, the JIT context pull (`memory/brain.py`), the governance/visibility views. Merely
        OFFERING memory must mutate no durable state, or `memory_stats.reads` — which
        `/mokata:govern` surfaces as the read/write ratio — becomes a count of TURNS.

        DB.S7c1's precedent, made reusable: split the INSTRUMENTATION, never the rule. Visibility
        (scope union TM.S6 · precedence winner M-A2 · readability TM.S10) still has exactly ONE
        implementation, `_visible_filter`; only the counting differs. Before this existed, every
        non-counting caller had to open-code `_visible_filter(peek_active(...))` — and the JIT path
        simply never did, which is JIT-RECALL-UNSCOPED (doc 84 §4)."""
        return self._visible_filter(self.peek_active(mtype=mtype,
                                                     scope_context=self.scope_context))

    def _visible_filter(self, items: List[MemoryItem]) -> List[MemoryItem]:
        """THE visibility rule — scope union, precedence winner, readability — over an already-read
        list. Extracted at DB.S7c1 so that "what may this identity see" has exactly ONE
        implementation while its two callers differ in the ONE way they must: `scoped_active`
        COUNTS a read (it is recall), and the K2 healing path does NOT (it is a read-only surface
        that must mutate no durable state, `peek_active`'s contract). Splitting the rule instead of
        the instrumentation would have given visibility a second definition — the exact thing the
        `union_read` comment below refuses."""
        if self.scope_context is not None:
            from .scope import union_read
            # DB.S2b — `union_read` STAYS, even when the backend already pushed the same predicate
            # into SQL. It is not redundant belt-and-braces: it is what makes the pushdown an
            # OPTIMIZATION rather than a second, competing definition of visibility. Filtering an
            # already-filtered list is a no-op, so the result is identical either way — and on any
            # backend that can't push (a third-party adapter, a store whose backfill hasn't run)
            # this line is still the ONLY thing doing the scope filtering.
            items = union_read(items, self.scope_context)
            # M-A2 — collapse the union to the single precedence WINNER per key (doc 62 §3), so two
            # conflicting scoped items for one subject never BOTH inject (the reader picks no winner
            # today — the double-inject bug). Reuses the existing engine (precedence.resolve). LOCAL
            # mode has no scope context → this whole branch is skipped → recall is byte-identical.
            from .precedence import resolve_items
            items = resolve_items(items)
        # TM.S10 — drop items the identity can't see (a teammate's private items never leak, S-2).
        # Fail-closed: an item whose readability can't be determined is filtered out (deny on doubt).
        if self.access is not None and getattr(self.access, "enforce", False):
            items = [it for it in items if self._can_read_item(it)]
        return items

    # --- degrade surface (CM.S2, C-2) ---------------------------------------
    @property
    def read_degraded(self) -> bool:
        """True when this store's reads are a team-mode fallback served from the LOCAL floor
        (shared team memory unreachable). False for every local/zero-config store."""
        return bool(getattr(self.read_routing, "degraded", False))

    @property
    def degrade_notice(self) -> Any:
        """The `degrade.DegradeNotice` for a degraded team read (env-var NAME + failure class),
        or None. Read surfaces use it for the loud MCP marker + the once-per-subsystem CLI line."""
        return getattr(self.read_routing, "notice", None) if self.read_degraded else None

    @property
    def pending_status(self) -> Any:
        """CM.S4 (C-4) — the surfaced local-only backlog: the count of approved-but-unflushed team
        writes (+ oldest-backlog age + last-failure class), or None when nothing is pending / local
        mode. Reuses `read_routing` (the ONE CM.S2 verdict) so the class agrees with the degrade
        notice — no second probe. Never carries a DSN value or memory content."""
        try:
            from .. import flush_liveness
            return flush_liveness.pending_status(self._surface, routing=self.read_routing)
        except Exception:  # pragma: no cover - surfacing is best-effort
            # D5 — deliberately left BROAD, with no narrow class to name: `flush_liveness
            # .pending_status`'s own contract is never-raise (it is degrade-clean to None), so this
            # handler guards a promise the callee already keeps. There is no honest class to
            # enumerate for an exception the callee says cannot occur.
            swallowed()
            return None

    # --- toggles ------------------------------------------------------------
    def type_enabled(self, mtype: str) -> bool:
        return mtype in self.enabled_types

    # --- instrumentation ----------------------------------------------------
    def _persist_stats(self, reads: int = 0, writes: int = 0) -> None:
        """Persist the counters by adding THIS store's DELTA to the current on-disk value under the
        cross-process lock (MS.S6 / M-6), not by overwriting with a stale in-memory total.

        `memory_stats` is explicitly shared repo state (never session-scoped — see
        `session_state.SESSION_SCOPED_KEYS`), so the old blind write meant two Claude Code windows
        each counted only their OWN reads: whichever persisted last erased the other's, and the
        surfaced read/write ratio silently under-reported. A delta merge is correct under any
        interleaving. The in-memory `self.stats` is then re-synced from the merged result, so this
        process's view is the true total, not just its own share.

        Single-process: the merged value equals the in-memory total, so the output is unchanged. A
        store without `update` (an injected fake) keeps the previous blind write.

        ⚠ 0.0.21 STAGE 09 — THIS MUTATOR USED TO RETURN A TWO-KEY LITERAL, so it did not merely
        fail to merge the counters' siblings: it DELETED them. The mutator's return value is the
        WHOLE new value of the file, so anything else the file held was gone on the next counted
        read. Nothing was ever lost, because `memory_stats.json` held exactly those two keys —
        which is why a latent §7j (a read-modify-write that TYPES its own schema) sat here
        unnoticed. H-2 adds a `calibration` section to this same file, so the hazard became live:
        a hook would measure the token ratio and the next `recall` would erase it. The fix is the
        general one — preserve what you did not come to change — not a third key in the literal."""
        store = self._stats_store
        if store is None:
            return
        if not hasattr(store, "update"):             # pragma: no cover - a fake/minimal store
            store.write(self._stats_key, self.stats.to_dict())
            return
        merged = store.update(
            self._stats_key,
            lambda cur: merge_counters(cur, reads=reads, writes=writes),
            default={"reads": 0, "writes": 0})
        self.stats = MemoryStats.from_dict(merged)

    def _bump_read(self, n: int = 1) -> None:
        self.stats.reads += n            # in-memory total (authoritative with no stats store)
        self._persist_stats(reads=n)     # ... then re-synced from the merged on-disk total
        self._emit_memory_read(n)

    def _emit_memory_read(self, n: int) -> None:
        """R1.S1c — a `MemoryOp` for a counted READ. Never raises.

        ⭐ **READS ARE THE HALF THE LEDGER CANNOT SEE.** Memory writes and heals all pass the
        WriteGate and land in the audit ledger, so the projection already turns them into
        `MemoryOp` events. A read is ungated by design (P2 is about durable writes) and is
        therefore recorded nowhere — so "what did this session actually look at" had no answer
        in any store. This is that answer, and it is the one event type here with no ledger twin.

        ⚠ **VOLUME IS BOUNDED BY `_bump_read`'S OWN CONTRACT, NOT BY A CAP HERE.** Three
        separate docstrings in this module exist to keep the per-turn injection path from
        counting a read — `scoped_active` and the offer path deliberately do not bump, because
        `memory_stats.reads` would otherwise become a count of TURNS. This rides that
        discipline rather than adding a second one: wherever a read is worth counting it is
        worth an event, and where it is not counted it is not evented.

        ⛔ **IT CARRIES A COUNT AND NOTHING ELSE — no id, no subject, no value.** A read touches
        the items a query matched, and naming them would put the SHAPE of a user's memory into a
        store that is queried and exported. The write path's events carry an id because a write
        names one item a human approved; a read names whatever it found."""
        try:
            store = self._stats_store
            root = getattr(store, "root", None)
            if not isinstance(root, str):
                return
            from ..tdd_state import root_of_state_dir
            repo = root_of_state_dir(root)
            if not repo:
                return
            from ..events import MemoryOp, emit as emit_event
            emit_event(repo, MemoryOp(op="read", count=int(n)))
        except Exception:  # noqa: BLE001 — observability never fails the read it describes
            swallowed()
            return

    def _bump_write(self, n: int = 1) -> None:
        self.stats.writes += n
        self._persist_stats(writes=n)

    # --- writes (human-gated, C6) -------------------------------------------
    def _gated_commit(self, subject: str, content: str, commit: Callable[[], None],
                      prompt: str, confirm: Optional[Callable[[str], bool]] = None,
                      assume_yes: bool = False, policy: Any = None, ledger: Any = None):
        """M2 (Stage 39): the SINGLE write path for memory — the universal WriteGate does the
        secret-scan (hard block), the human gate (showing the rich `prompt` surface), the audit-
        ledger record, then the commit. Returns the gate's WriteOutcome.

        `ledger` overrides the store's own (SI.6): `apply_consolidation` is handed the caller's
        ledger, and the gate must record to THAT one — otherwise the approval id its journal entries
        inherit would name a seq in a ledger nobody reads."""
        from ..govern import WriteGate, WriteRequest
        from ..govern.trust import (CLI_SURFACE, policy_approved, policy_surface, policy_tool,
                                    policy_trust)
        led = ledger if ledger is not None else self._ledger
        gate = WriteGate(ledger=led, trust=policy_trust(policy))
        return gate.submit(
            WriteRequest("memory", f"memory:{subject}", content=content, actor="memory",
                         tool=policy_tool(policy, "memory"),
                         surface=policy_surface(policy, CLI_SURFACE)),
            commit=commit, confirm=confirm, assume_yes=assume_yes, prompt=prompt,
            human_approved=policy_approved(policy))

    def render_write(self, item: MemoryItem, grounding: Any = None, overlap: Any = None) -> str:
        """The gate surface for a remember.

        R9 — when this write SUPERSEDES existing items, the human is not being asked to store a
        new fact; they are being asked to retire someone else's approved one. So the prompt names
        what is being displaced and where it came from. Doc 83's poisoning row is exactly this
        moment: "a poisoned proposal a human rubber-stamps still lands", and a prompt that showed
        only the incoming value gave the reader nothing to be suspicious with.

        A plain remember (superseding nothing) renders byte-identically to before — there is no
        prior item, so there is no provenance to highlight and no block is added."""
        from .intelligence import provenance_block
        base = (f"mokata · propose to remember [{item.mtype}] {item.subject} = "
                f"{item.value!r}")
        displaced = ""
        for prior in self._superseded_items(item):
            displaced += (f"\n  this REPLACES an existing memory: {prior.subject} = "
                          f"{prior.value!r}" + provenance_block(prior))
        # R5 — what the write is grounded on, and what it overlaps. Both are EVIDENCE for the
        # decision, so they sit above the "nothing is stored" line, not after it.
        if grounding is not None:
            for line in grounding.lines():
                displaced += "\n" + line
        if item.retire_when:
            displaced += f"\n  retire_when: {', '.join(item.retire_when)}"
        if overlap is not None:
            if overlap.updates:
                displaced += (f"\n  this UPDATES the existing memory {overlap.existing.subject} = "
                              f"{overlap.existing.value!r} in place (overlap "
                              f"{overlap.describe()}) instead of adding a near-duplicate")
            else:
                displaced += (f"\n  overlaps the existing memory {overlap.existing.subject} "
                              f"({overlap.describe()}) — consider consolidating them")
        return base + displaced + "\nThis is a preview: the item is stored when you approve it."

    def _superseded_items(self, item: MemoryItem) -> List[MemoryItem]:
        """The existing items this write would retire, for the R9 highlight. Read-only and TOTAL:
        a missing id, an unreadable backend or any lookup error yields fewer lines, NEVER an
        exception — a provenance panel must not be able to break the approval prompt it decorates
        (the whole point of showing it is that the human can still decide)."""
        out: List[MemoryItem] = []
        for rid in (getattr(item, "supersedes", None) or []):
            try:
                prior = self.get(str(rid))
            except Exception:
                swallowed()
                prior = None
            if prior is not None:
                out.append(prior)
        return out

    # --- identity + access (TM.S10, doc 52 M-1/M-2) -------------------------
    def _stamp_author(self, item: MemoryItem) -> None:
        """M-1 — stamp the REAL author on a durable write. Only replaces the "user"/empty
        placeholder (an explicit author, and every legacy item already on disk, is untouched);
        a no-op when the store has no identity (local/direct construction — byte-identical)."""
        if self.identity and item.provenance.get("author", "") in ("", "user"):
            item.provenance["author"] = self.identity

    def _stamp_approval(self, item: MemoryItem, ledger_id: Any) -> None:
        """M-1/R9 — stamp the CONSENT CHAIN on a durable write: who let this content land, when,
        and which audit-ledger entry says so (doc 52 M-1, "the item carries its own consent chain").

        Called from `_durable_write` only, i.e. inside the WriteGate's commit closure under its
        ledger hold. That placement IS the contract: the stamp cannot exist without the gated write
        that produced the ledger entry it names, and there is no second, ungated path that writes
        these fields. It sits beside `_stamp_author` for the same reason — one act, one place.

        Unlike `_stamp_author`, this OVERWRITES rather than filling a placeholder, and the
        difference is not an oversight. `author` is who wrote the item and does not change when
        someone else edits it; the approval names the human decision that licensed the content the
        item carries RIGHT NOW. An edit, a promotion, a publish or a supersede is a new decision,
        so it is a new stamp — an item whose content moved under approval #12 must not still claim
        approval #7, which is precisely the "approved once, mutated later" hole R9 exists to close.

        `approved_by` is `self.identity` — `team_audit.actor()`, the SAME source `_stamp_author`
        uses. Deliberately not a second notion of "who": the gate's `WriteRequest.actor` is the
        literal `"memory"` (the subsystem, not a person) and would be a lie in this field. With no
        identity (direct/local construction) it stays "" rather than guessing.

        Degrades to a no-op on the id alone: an unjoinable ledger id leaves `approval_ledger_id`
        None while `approved_by`/`approved_at` still record the decision honestly. Nothing here
        invents an id (`approval_ledger_id_of`)."""
        item.approved_by = self.identity or ""
        item.approved_at = now_iso()
        item.approval_ledger_id = approval_ledger_id_of(ledger_id)

    @staticmethod
    def _pending_approval_seq(led: Any) -> Any:
        """The seq the gate's upcoming `approved` ledger entry will land at, or None with no ledger.

        `len+1` is exact, and MS.S3/B2 is why: the WriteGate holds the ledger's cross-process append
        lock across the commit closure this is called from AND the `approved` record that follows it
        (`govern/gate.py:_ledger_hold`), so no other writer can append in between. B2's own fix —
        `WriteOutcome.approval_seq`, the REAL seq — is not available here and cannot be: it exists
        only after the entry is written, and the item has to be serialised before that. So the
        prediction is used where the real value cannot yet exist, and the tests pin the two to be
        equal rather than trusting the reasoning.

        ONE definition, used by both the team and the local branch below. It used to be inline on
        the team branch only, which meant a local-mode item had no approval id available to stamp
        at all — the gap M-1/R9 closes.

        Degrades on any ledger that cannot be measured (a test stub without `__len__`): None, so a
        write still lands and simply carries no joinable id."""
        if led is None:
            return None
        try:
            return len(led) + 1
        except TypeError:
            return None

    @staticmethod
    def _item_scope_cat(item: MemoryItem) -> "Tuple[str, Optional[str], Optional[str]]":
        """(scope_level, category, owner) for access checks: `category` is the item's `scope_id`
        for a category-scoped item (else None); `owner` is the `scope_id` for a personal item
        (else None). Duck-typed over the item's scope fields."""
        from .scope import CATEGORY as _CAT, DEFAULT_SCOPE_LEVEL, PERSONAL as _PERS
        scope = getattr(item, "scope_level", "") or DEFAULT_SCOPE_LEVEL
        sid = getattr(item, "scope_id", "") or ""
        if scope == _CAT:
            return scope, (sid or None), None
        if scope == _PERS:
            return scope, None, (sid or None)
        return scope, None, None

    def _can_read_item(self, item: MemoryItem) -> bool:
        """Fail-closed read check (TM.S10): may the identity SEE this item? Any error → deny."""
        try:
            scope, cat, owner = self._item_scope_cat(item)
            return self.access.can_read(self.identity, scope, cat, owner=owner)
        except Exception:
            swallowed()
            return False

    def _access_denied_edit(self, item: MemoryItem) -> Optional[str]:
        """The refusal message when the identity may NOT write `item`, else None. Enforced only
        when an enforcing policy is present (team mode); local/direct construction always allows.
        Fail-closed: an undeterminable grant denies."""
        if self.access is None or not getattr(self.access, "enforce", False):
            return None
        scope, cat, owner = self._item_scope_cat(item)
        try:
            allowed = self.access.can_edit(self.identity, scope, cat, owner=owner)
        except Exception:
            swallowed()
            allowed = False
        if allowed:
            return None
        return (f"access denied: {self.identity or 'unknown'} is not permitted to write "
                f"[{scope}] items — nothing written (ask a project approver for the editor role)")

    # --- doc-schema downgrade safety (D6) -----------------------------------
    @staticmethod
    def _downgrade_refusal(*items: Optional[MemoryItem]) -> Optional[str]:
        """D6 — the refusal message when ANY doc this call would rewrite was written by a newer
        mokata than this one, else None. Called at the head of every mutation path, in the same
        place and the same shape as `_access_denied_edit`: BEFORE the gate, so the refusal costs
        the user no approval prompt and NOTHING is written — the doc on disk is byte-identical
        after the attempt.

        Takes every item the path would durably write, not just the one it is "about": publishing
        supersedes its base, a rollback restores its prior, a heal supersedes both sides of a
        contradiction, a consolidation touches every `old`. Each of those is a write-back, so each
        is a place the strip could happen — and a path that refuses for one doc must refuse for the
        whole call, or it lands a half-applied change (a superseded base whose successor never
        published). The first refusal wins; announcing is once-per-session (`downgrade_refusal`)."""
        for item in items:
            if item is None:
                continue
            message = downgrade_refusal(item)
            if message is not None:
                return message
        return None

    # --- team-mode journal-first routing (TM.S5b, doc 48 E3/C5) --------------
    def _team_mode(self) -> bool:
        """True only when this store was built from a surface AND that surface is in team mode.
        Degrade-clean + fail-closed: no surface, or any error reading the mode, reads as local
        (so the local backend path is always taken by default)."""
        if self._surface is None:
            return False
        try:
            from .. import run_mode as _rm
            return _rm.read_mode(self._surface) == _rm.TEAM
        except Exception:
            # D5 — deliberately left BROAD, with no narrow class to name: `run_mode.read_mode`'s own
            # docstring promises "Never raises" (it is the fail-closed mode resolver), so there is
            # no honest class to enumerate. False = LOCAL, which is the fail-closed direction.
            swallowed()
            return False

    @staticmethod
    def _base_revision(item: MemoryItem) -> Optional[int]:
        """TM.S5c — the compare-and-set base for a gated UPDATE/DELETE: the shared-row `revision`
        the item was READ at, stamped onto it by a revision-tracking backend (PostgresBackend). None
        when the backend doesn't track revisions (the SQLite floor / a brand-new item) — the flush
        then treats the write as believed-new (INSERT-or-conflict), never a silent overwrite."""
        return getattr(item, "_revision", None)

    def _durable_write(self, item: MemoryItem, *, op: str,
                       backend_call: Callable[[], None], team: bool,
                       base_revision: Optional[int] = None, ledger: Any = None) -> None:
        """TM.S5c — the SINGLE durable-write fork every gated method uses. In TEAM mode the write is
        journal-first + CAS-guarded (`op` + `base_revision`), NEVER direct-to-backend; in LOCAL mode
        it is exactly today's `backend_call` (byte-identical). The captured `ledger_id` (the human
        approval's ledger seq — the gate's `approved` entry is the next seq with no intervening
        write) rides the entry so the deferred flush inherits the original consent (C5/P2).

        M-1/R9 — the approval id is resolved for BOTH modes here and stamped onto the item before
        either branch runs. Two consequences worth stating, because both were previously untrue:

          * a LOCAL-mode item now carries its consent chain too. The id was computed on the `team`
            branch only, so the local path had nothing to stamp — approval provenance would have
            existed for teams and silently not for everyone else.
          * every item ONE approval touches carries the SAME id. Several `_durable_write` calls in
            one commit closure (a supersede writes old + new; a rollback writes item + prior; a
            consolidation writes the whole group) all resolve the same `len+1`, because no ledger
            append happens between them. That matches the journal's own notion of an approval group
            (`team_journal._approval_key`) rather than inventing a per-item one.

        The stamp is applied HERE, on the single fork, rather than at the ~20 call sites — a new
        gated write path inherits it by construction instead of by remembering to."""
        led = ledger if ledger is not None else self._ledger
        ledger_id = self._pending_approval_seq(led)
        self._stamp_approval(item, ledger_id)
        self._record_code_anchors(item, op)
        if team:
            self._journal_team_write(item, ledger_id, op=op, base_revision=base_revision)
        else:
            backend_call()

    def _record_code_anchors(self, item: MemoryItem, op: str) -> None:
        """H-6 — mint the anchor→fingerprint baseline for this item's `about_code` anchors.

        **WHY IT IS HERE, beside `_stamp_approval`, and nowhere else.** M-1/R9 put the approval
        stamp on this single fork for a stated reason — "a new gated write path inherits it by
        construction instead of by remembering to" — and the baseline is the same class of act:
        something that must be true of every gated write and of no ungated one. Bolted onto
        `remember` alone it would leave `promote` · `propose` · the review transitions · `rollback`
        · `heal` · `consolidate` silently baseline-less, and an anchor with no baseline is an
        anchor H-6 has no opinion about (decision #6) — i.e. the feature would be quietly off for
        every path but one.

        **WHAT THE RECORD MEANS: the code as it stood when the human approved the decision.** This
        closure runs if and only if a human's approval licensed this content, which is exactly the
        moment that sentence describes. Minting at the PROPOSE step would record code nobody
        approved anything about; minting on a read path would record code nobody looked at.

        **`refresh` is NOT passed, and that is P7 at the write path.** The record is keyed per
        ANCHOR, so a second decision naming a file someone else already anchored must not advance
        that file's baseline — doing so would silently erase a pending staleness proposal the first
        decision's owner needed to see, the "quietly relabelled as current" failure STALE-REF
        exists to stop. The cost is that a later decision is judged against an earlier decision's
        baseline, so it may propose staleness the moment it lands. That over-proposes rather than
        under-proposes — a proposal changes nothing and is reviewable — and it is filed as
        H-6-ANCHOR-KEYED-PER-FILE (doc 84) with per-(item, anchor) keying as the fix.

        A DELETE is skipped: retiring a fact is not a fresh observation of the code it named.
        Never raises (`record_anchors` swallows) — a bookkeeping failure must not undo a gated
        write a human already approved.
        """
        if op == _OP_DELETE or not getattr(item, "about_code", None):
            return
        root = getattr(self._surface, "root", "") if self._surface is not None else ""
        if not root:
            return                      # direct/local construction: no repo to fingerprint against
        from ..knowledge.anchor_fingerprints import record_anchors
        record_anchors(root, list(item.about_code), layer=self.knowledge_layer)

    def _resolve_team_writer(self) -> Any:
        """The injected TEAM-writer strategy, or a lazily-constructed default `TeamWriter` (PRE-SIMP,
        0.0.15). Only ever reached on the team-mode write path (guarded by `_team_mode()`), so a
        directly-constructed store that forces team mode still gets the identical default writer."""
        if self._team_writer is None:
            from .team_writer import TeamWriter
            self._team_writer = TeamWriter()
        return self._team_writer

    def _journal_team_write(self, item: MemoryItem, ledger_id: Any, *,
                            op: str = _OP_PUT,
                            base_revision: Optional[int] = None) -> None:
        """Journal-first (doc 48 E3): buffer this durable write in the crash-safe local journal
        instead of writing direct-to-backend. `ledger_id` is the gate's approval id (C5/P2): the
        deferred flush re-records it, so deferred durability inherits the human decision. `op`
        (put/update/delete) + `base_revision` drive the flush's compare-and-set (TM.S5/S5c), so a
        concurrent change SURFACES as a conflict — never silently last-writer-wins.

        PRE-SIMP (0.0.15) — delegates to the injected team-writer seam so `store` no longer reaches
        UP to team_journal/team_audit/teamdb itself; the resolved write is byte-identical."""
        self._resolve_team_writer().journal_write(
            self._surface, item, ledger_id, op=op, base_revision=base_revision)

    def _best_effort_flush(self) -> None:
        """After a healthy gated team write, flush the journal so the write reaches Postgres
        immediately (doc 48 E3: 'flush when healthy'). NEVER blocks and NEVER raises — offline
        returns skipped (the write stays journaled: work-locally, nothing lost; `mokata sync`
        reconciles later). The committed gate decision is never undone by a flush hiccup.

        PRE-SIMP (0.0.15) — delegates to the injected team-writer seam (byte-identical flush)."""
        self._resolve_team_writer().flush(self._surface, self._ledger)

    # --- R5 (0.0.26) — write grounding + write-time overlap -----------------------
    def _grounding_root(self) -> str:
        """The repo every citation is resolved against: the surface's root. Empty for a directly
        constructed store (no surface, no repo) — the grounding report then SAYS it checked
        nothing, rather than passing a citation it never looked at."""
        return getattr(self._surface, "root", "") if self._surface is not None else ""

    def grounding_report(self, item: MemoryItem) -> Any:
        """R5 — ground every citation `item` carries (paths, line anchors, commits, symbols, links,
        `retire_when` predicates). Read-only; O(citations); never walks the repo."""
        from .grounding import check_grounding
        return check_grounding(item, self._grounding_root(), self.knowledge_layer)

    def _grounding_refusal(self, *items: Optional[MemoryItem]) -> Optional[str]:
        """R5 — the refusal naming every unresolved citation across `items`, else None. Called on
        the paths that land NEW CONTENT (remember · propose · a healing edit · a refresh that
        rewrites a value · a consolidation that lands a value) — never on a status-only write, so
        retiring a learning whose cited file is gone is never itself refused for citing it."""
        for item in items:
            if item is None:
                continue
            msg = self.grounding_report(item).refusal()
            if msg is not None:
                return msg
        return None

    def overlap_for(self, item: MemoryItem) -> Any:
        """R5 — the strongest overlap between `item` and an ACTIVE entry this identity can see, or
        None. Skipped for episodic turns and intentions (records, not learnings) and for a write
        that already names what it supersedes (the writer has made the call)."""
        from .item import EPISODIC, INTENTION
        if item.mtype == EPISODIC or item.kind == INTENTION or item.supersedes:
            return None
        from .overlap import best_overlap
        try:
            return best_overlap(item, self.peek_visible_active(item.mtype))
        except Exception as exc:  # noqa: BLE001
            # D5 — LOUD degrade: the overlap read is advice for the gate, and a broken read must not
            # block a write the human is about to approve — but it must not look like "no overlap".
            swallowed()
            note_degraded("memory-overlap", failure_class_of(exc) or FAILURE_LOCAL_IO,
                          fallback="the write is proposed without the overlap check",
                          fix="run `mokata doctor` to check the memory store",
                          detail=f"{type(exc).__name__}: {exc}")
            return None

    def remember(self, item: MemoryItem,
                 confirm: Optional[Callable[[str], bool]] = None,
                 assume_yes: bool = False, policy: Any = None) -> WriteResult:
        if not self.type_enabled(item.mtype):
            raise MemoryDisabledError(
                f"memory type '{item.mtype}' is disabled; enable it to remember this"
            )

        # TM.S10 — refuse a write the identity isn't permitted for, BEFORE the gate (nothing is
        # written, no gate prompt). Fail-closed. A no-op in local/zero-config (no policy).
        denied = self._access_denied_edit(item)
        if denied is not None:
            return WriteResult(None, committed=False, aborted=True, message=denied)

        # D6 — refuse to rewrite a doc a NEWER mokata wrote (the strip). `remember` is a write-back
        # path whenever its item came from a read: a memory-share import hands it a teammate's
        # parsed doc, and a re-remember hands it one straight off the backend.
        refusal = self._downgrade_refusal(item)
        if refusal is not None:
            return WriteResult(None, committed=False, aborted=True, refused=True, message=refusal)

        # R5 — `<private>` spans are cut BEFORE anything else sees the text (the scan, the prompt,
        # the store). An unbalanced tag refuses: guessing where a private span ends stores it.
        from .private import UnbalancedPrivateTag, strip_private
        try:
            if isinstance(item.subject, str):
                item.subject, _ = strip_private(item.subject)
            if isinstance(item.value, str):     # a structured (dict) value carries no tag
                item.value, _ = strip_private(item.value)
        except UnbalancedPrivateTag as exc:
            return WriteResult(None, committed=False, aborted=True, refused=True, message=str(exc))

        # R5 — GROUNDING: every citation must resolve, or nothing is written and the refusal names
        # the citation. Before the gate, like D6: an ungrounded write costs no approval prompt.
        grounding = self.grounding_report(item)
        refusal = grounding.refusal()
        if refusal is not None:
            return WriteResult(None, committed=False, aborted=True, refused=True, message=refusal)

        # R5 — OVERLAP: a 4–5/5 match UPDATES the existing entry in place (the human is shown that
        # this is an update); 2–3/5 lands new and the prompt flags it for consolidation.
        ov = self.overlap_for(item)
        if ov is not None and ov.updates:
            return self._remember_as_update(item, ov, grounding, confirm=confirm,
                                            assume_yes=assume_yes, policy=policy)

        team = self._team_mode()

        def _commit() -> None:
            # TM.S10 — stamp the REAL author (M-1); a no-op without an identity (byte-identical).
            self._stamp_author(item)
            # Stage 35e (frugal): compute the embedding once, on the gated write, so semantic
            # recall later embeds only the query. No-op when no embedder is configured.
            if self.embedder is not None and "_embedding" not in item.provenance:
                item.provenance["_embedding"] = list(
                    self.embedder(f"{item.subject} {item.value}"))
            # M-1/R9 — `remember` was the ONE gated writer that hand-rolled the TM.S5b fork inline
            # instead of calling `_durable_write`, which every other path (promote · promote_scope ·
            # propose · the review transitions · rollback · heal · consolidate) already used. The
            # resolved write is byte-identical — team took `_journal_team_write(item, len+1)` with
            # the default `op=_OP_PUT` / `base_revision=None`, which is exactly what the fork passes,
            # and local took `backend.put(item)`, which is the `backend_call` below.
            #
            # It is routed through the seam now because a duplicate fork is how the seam stops being
            # one: the approval stamp lives in `_durable_write`, so a copy here would have been a
            # durable write that silently carried no consent chain — on the most-used write path in
            # the store.
            self._durable_write(item, op=_OP_PUT, backend_call=lambda: self.backend.put(item),
                                team=team, base_revision=None)
            self._bump_write()

        # M2 (Stage 39): every memory write routes through the ONE universal WriteGate —
        # secret-scan (hard block) + human gate + audit ledger — with the rich render_write
        # surface preserved. No second gate path.
        outcome = self._gated_commit(item.subject, f"{item.subject}\n{item.value}",
                                     _commit, self.render_write(item, grounding, ov),
                                     confirm=confirm, assume_yes=assume_yes, policy=policy)
        if outcome.committed:
            if team:
                self._best_effort_flush()   # flush when healthy; offline → journaled, not lost
            return WriteResult(item, committed=True, aborted=False, message="ok",
                               overlap=ov.describe() if ov is not None else "")
        if outcome.findings:
            return WriteResult(None, committed=False, aborted=True, blocked=True,
                               message="blocked: secret detected — not stored")
        return WriteResult(None, committed=False, aborted=True,
                           message="declined at the human gate")

    def _remember_as_update(self, item: MemoryItem, ov: Any, grounding: Any, *,
                            confirm: Optional[Callable[[str], bool]] = None,
                            assume_yes: bool = False, policy: Any = None) -> WriteResult:
        """R5 — land `item`'s content ON the existing entry it overlaps (same id, same row), rather
        than adding a near-duplicate. The existing entry keeps its id, author and creation stamp;
        it takes the incoming subject, value, kind, citations and expiry predicates. Same gate,
        same scan, same ledger as any remember — the prompt says it is an update and shows both."""
        target = ov.existing
        denied = self._access_denied_edit(target)
        if denied is not None:
            return WriteResult(None, committed=False, aborted=True, message=denied)
        refusal = self._downgrade_refusal(target)
        if refusal is not None:
            return WriteResult(None, committed=False, aborted=True, refused=True, message=refusal)
        team = self._team_mode()

        def _commit() -> None:
            target.subject = item.subject
            target.value = item.value
            target.kind = item.kind or target.kind
            target.about_code = list(item.about_code)
            target.retire_when = list(item.retire_when)
            if self.embedder is not None:
                target.provenance["_embedding"] = list(
                    self.embedder(f"{target.subject} {target.value}"))
            self._durable_write(target, op=_OP_UPDATE, base_revision=self._base_revision(target),
                                backend_call=lambda: self.backend.update(target), team=team)
            self._bump_write()

        outcome = self._gated_commit(item.subject, f"{item.subject}\n{item.value}", _commit,
                                     self.render_write(item, grounding, ov),
                                     confirm=confirm, assume_yes=assume_yes, policy=policy)
        if outcome.committed:
            if team:
                self._best_effort_flush()
            return WriteResult(target, committed=True, aborted=False,
                               message=f"updated existing {target.id} (overlap {ov.describe()})",
                               overlap=ov.describe(), updated_existing=True)
        if outcome.findings:
            return WriteResult(None, committed=False, aborted=True, blocked=True,
                               message="blocked: secret detected — not stored")
        return WriteResult(None, committed=False, aborted=True,
                           message="declined at the human gate")

    def remember_decision(self, subject: str, value: str, **kw) -> WriteResult:
        """C2 — decision memory is wired through the same gated store."""
        confirm = kw.pop("confirm", None)
        assume_yes = kw.pop("assume_yes", False)
        item = MemoryItem.create(subject, value, mtype=DECISION, **kw)
        return self.remember(item, confirm=confirm, assume_yes=assume_yes)


    # --- reads (honor toggles, count) ---------------------------------------
    def peek_active(self, mtype: Optional[str] = None, *,
                    scope_context: Any = None) -> List[MemoryItem]:
        """Active items WITHOUT counting a read — for read-only surfaces (the governance
        dashboard, always-on rule injection) that must mutate NO durable state. Same data as
        `all_active`; only the instrumentation differs.

        DB.S2b — `scope_context`, when given AND the backend can push it, sends the broad→narrow
        UNION down as a WHERE so the other scopes' rows are never materialized. It is passed only
        to a backend advertising `supports_scope_pushdown`, which is the backfill-before-filter
        guard: a store whose scope columns aren't yet a faithful projection of its docs never has a
        predicate built on them. Omitting it is always SAFE — the caller's `union_read` filters
        from the doc regardless, so this can only ever change performance, never the result."""
        extra = {}
        if scope_context is not None and getattr(self.backend, "supports_scope_pushdown", False):
            from .scope import scope_path
            # Passed as **kwargs, not as an explicit `scope_path=None`, so a backend that predates
            # the seam (or any third-party one implementing the older three-argument `all`) is
            # called with EXACTLY the signature it has always had. The keyword only ever appears
            # for a backend that advertised it can take it.
            extra["scope_path"] = scope_path(scope_context)
        items = self.backend.all(mtype=mtype, statuses=(ACTIVE,), **extra)
        return [i for i in items if i.mtype in self.enabled_types]

    def all_active(self, mtype: Optional[str] = None, *,
                   scope_context: Any = None) -> List[MemoryItem]:
        self._bump_read()
        return self.peek_active(mtype=mtype, scope_context=scope_context)

    def recall(self, subject: str, mtype: Optional[str] = None) -> List[MemoryItem]:
        # TM.S6 — recall reads the UNION across the scope path (byte-identical when no context).
        return [i for i in self.scoped_active(mtype=mtype) if i.subject == subject]

    def recall_relevant(self, query: str, top_k: int = DEFAULT_TOP_K, semantic: bool = True,
                        graph_scorer: Any = None, *, stamp: bool = True,
                        kinds: Optional[Sequence[str]] = None,
                        degrade_out: Optional[Callable[[str], None]] = None,
                        exclude_ids: Optional[Sequence[str]] = None) -> List[Any]:
        """Stage 35e — tiered, by-relevance retrieval (lexical floor + optional graph +
        semantic when an embedder is wired), fused + ranked, top-k only (frugal). Returns
        a list of RetrievalHit. Degrades to lexical when the semantic/graph tiers are off.

        Stage 35f: the graph tier is now LIVE BY DEFAULT — when no explicit graph_scorer is
        passed and a knowledge layer is wired, build one from the code graph. It silently
        contributes nothing on the grep floor (no real graph ⇒ scorer is None), so
        lexical+semantic always hold.

        DB.S5: the fusion gained a recency + usage term (both 0 for an item with no telemetry, so
        a store without the v4 columns ranks identically), and the hits this call RETURNS are
        stamped as recalled. The stamp happens LAST, after the answer exists, and cannot fail it
        (`record_usage` raises nothing).

        DB.S7b (K1): the fusion gained a bounded ≤2-hop EXPANSION term over the typed edges, wired
        by the same route the graph tier already uses. It contributes exactly 0.0 for every item
        when no edge reached it — which is every item on a store with no edge table, on an
        un-migrated v4 team, and whenever `memory.edge_expansion` is off — so those three cases
        rank byte-identically to pre-DB.S7b.

        JIT-STAMP-SEAM (2026-08-01) — `stamp` and `kinds`, both defaulting to today's behaviour.

        `stamp=False` is THE seam this method exists to offer, and it is made here at the STORE
        rather than at the caller on purpose: suppressing the write by monkeypatching, or by a flag
        on `brain`, would leave this method's own contract saying one thing and doing another. It
        governs BOTH instrumentation writes on this path, because they are one category — "record
        that a recall happened":

          * `record_usage` (DB.S5 recency/usage telemetry), and
          * `_bump_read` inside `hydrate_candidates` / `scoped_active`, which feeds the read/write
            ratio `/mokata:govern` surfaces.

        Stamping only one of them would be worse than stamping neither: the per-turn injection
        fires on EVERY prompt, so a counted read per turn turns `memory_stats.reads` into a count
        of TURNS (JIT-RECALL-COUNTS-A-READ, one layer down) even with the usage write suppressed.

        WHAT `stamp=False` MEANS FOR DB.S5's TELEMETRY, decided and recorded rather than left for a
        reader to infer: **`hit_count` counts times an item was surfaced to a HUMAN who asked, and
        that is now a narrower and more useful claim than "times it was returned by the ranker".**
        Automatic injection is not a recall the user asked for — it is mokata OFFERING context —
        and letting it stamp would make the two most-injected kinds (`context`, `reference`) the
        most-recalled items on the store by construction, on every turn, regardless of whether
        anyone read them. That would then feed BACK into the ranking through DB.S5's usage term:
        an item injected because it ranked highly would rank more highly because it was injected.
        Suppressing the stamp keeps the signal exogenous. The cost is that the telemetry is blind
        to the injection channel, which is real and is why this is a documented decision rather
        than an implementation detail; when a per-channel counter is wanted it is a NEW column
        (`injected_count`), never this one silently widened.

        `kinds` restricts the result to those `effective_kind`s — what `jit_recall` has always
        needed and could not ask for. Enforced in `tiered_recall` over the resolved set; the SQL
        predicate that rides along is an optimization over the same rule, never a second one.

        `degrade_out` redirects the tiers' degrade notices, which previously had no way through
        this method and therefore always reached stderr. The per-turn injection needs it: a tier
        notice is written for someone who ran a recall and got a worse answer than they asked for,
        and on a hook that fires every prompt the SAME notice would print on every turn — the one
        case `bootstrap.build_injection` already documents as "announcing it buys nothing and
        trains the user to ignore the channel". Default `None` is unchanged (stderr, once per
        subsystem), so every existing caller keeps its notices.

        R6 (0.0.27) — `exclude_ids` are never returned and are excluded INSIDE the bounded ranked
        read once a long session would over-fetch past it (`tiered.nomination_window`)."""
        from .tiered import tiered_recall
        if graph_scorer is None and self.knowledge_layer is not None:
            # 0.0.26 O12 — LAZY: the live graph lookups (a server start, a freshness reconcile) run
            # on the first item the tier actually scores, never for a recall with no candidates.
            graph_scorer = _LazyLiveGraphScorer(self.knowledge_layer, query)
        hits = tiered_recall(self, query, embedder=self.embedder,
                             graph_scorer=graph_scorer, top_k=top_k, semantic=semantic,
                             expander=self._edge_expander(), kinds=kinds, count_read=stamp,
                             degrade_out=degrade_out, exclude_ids=exclude_ids)
        # Only the TOP-K that were actually returned are stamped — the signal being recorded is
        # "this item was surfaced to someone", not "this item was considered by the ranker", and
        # every active item is considered on every recall. Counting candidates would make
        # `hit_count` a measure of how often recall RAN, which carries no information at all.
        if stamp:
            self.record_usage([h.item.id for h in hits])
        return hits

    # --- DB.S7b (K1) edge expansion -----------------------------------------
    def edge_expansion_enabled(self) -> bool:
        """Is the ≤2-hop expansion live? **ON BY DEFAULT** (doc 84 K1, doc 55:78 — "behind a config
        flag ON by default"), read from `settings.memory.edge_expansion`.

        The key lives in the SAME `memory` settings dict that already carries non-type keys
        (`memory.embedder` at `:260`, `memory.category` in `selection.py:239`) rather than a new
        section — and that is safe by construction, because `enabled_memory_types` above reads only
        keys named after a MEMORY TYPE (`settings.get(t, True)` for `t in MEMORY_TYPES`), so a
        non-type key added here can never be mistaken for a type toggle.

        Absent surface / absent manifest ⇒ ON, matching the default and matching every other
        zero-config path here: a store built without a surface (a test double, an embedded caller)
        gets mokata's default behaviour, not a silently different one.
        """
        surface = getattr(self, "surface", None)
        manifest = getattr(surface, "manifest", None)
        if manifest is None:
            return True
        return bool((manifest.setting(MEMORY_SETTINGS_KEY, {}) or {}).get("edge_expansion", True))

    def _edge_expander(self) -> Optional[Any]:
        """The backend's `expand_from` seam, or `None` when the tier must not run.

        `None` in THREE cases, and all three must produce a byte-identical pre-DB.S7b ranking:
        the config is off; the backend has no `expand_from` at all (any third-party adapter);
        or — for the shared store — the team is still on v4 and
        `expand_from` itself answers `[]`. Capability-PROBED with `getattr`, never assumed, exactly
        as `lexical_search` / `record_usage` / `usage_stats` are probed above.
        """
        if not self.edge_expansion_enabled():
            return None
        return getattr(self.backend, "expand_from", None)

    def get(self, item_id: str) -> Optional[MemoryItem]:
        return self.backend.get(item_id)

    # --- DB.S5 usage telemetry (transient run-state, D5) ---------------------
    def usage_signals(self, item_ids: Any) -> Dict[str, "lifecycle.UsageSignal"]:
        """The `{id: UsageSignal}` telemetry for `item_ids` — READ-ONLY, and it writes nothing.

        Degrade-clean in the same direction as everything else on a read path: a backend with no
        usage columns (any third-party adapter), a v3 shared store that has not been
        migrated, or a driver error all return `{}` — and an absent signal is the ZERO signal,
        which the fusion treats as "no recency, no usage" and therefore ranks exactly as it did
        before this stage. There is no arrangement of failures in which missing telemetry can
        change a result rather than merely fail to improve it.
        """
        ids = [str(i) for i in item_ids if i]
        reader = getattr(self.backend, "usage_stats", None)
        if reader is None or not ids:
            return {}
        try:
            raw = reader(ids)
        except Exception:
            # LEGITIMATE SUPPRESS, and the reasoning is the same one `lexical_tier` carries: this
            # spans a psycopg driver error (an OPTIONAL extra, not nameable at module scope), a
            # sqlite3 error on a store mid-migration, and a third-party adapter's own classes.
            # There is nothing to degrade TO and nothing for a user to act on — the signal is a
            # RANKING BOOST, not a result. Losing it costs the pre-DB.S5 ranking, which is a
            # correct ranking. Announcing it would be a notice about a feature getting no better.
            swallowed()
            return {}
        return {k: lifecycle.UsageSignal(hits=int(v[0] or 0), last_recalled_at=v[1])
                for k, v in (raw or {}).items()}

    def record_usage(self, item_ids: Any, now: Optional[str] = None) -> bool:
        """Record that `item_ids` were just recalled: bump `hit_count`, set `last_recalled_at`.

        THE ONE DEGRADE-CLEAN SEAM for usage telemetry, and the reason it is a seam at all: this
        is a WRITE riding a READ, so the failure mode it must never have is turning a recall into
        something that can fail. It returns True/False and raises NOTHING — the caller in
        `recall_relevant` cannot be broken by it, whatever the backend does.

        Why it is ungated, stated plainly rather than assumed (P2 is not being bent here): this is
        transient RUN-STATE, not a governed durable write. It touches no content a human approved —
        not the `doc`, not the value, not the provenance, not the validity window — only two
        counter columns that exist solely to rank. There is nothing to review, nothing to secret-
        scan (the write contains no user content, just an integer and a clock reading), and nothing
        an approval could meaningfully say yes or no to. It is registered as such in the SI.6
        zero-bypass audit rather than being left for someone to discover.

        In TEAM mode it deliberately does NOT journal. The team journal exists to CAS-guard
        contended writes to approved content; a monotonic counter has no conflict to resolve (two
        seats each recalling an item should produce two hits, which is exactly what two increments
        produce) and routing telemetry through the approval-carrying journal would put un-approved
        rows in an approval ledger.
        """
        ids = [str(i) for i in item_ids if i]
        if not ids or not hasattr(self.backend, "record_usage"):
            return False
        try:
            # Called as `self.backend.record_usage(...)` rather than through a local alias
            # DELIBERATELY: the SI.6 zero-bypass audit finds writers by scanning for exactly this
            # shape, and a writer routed through `writer = getattr(...)` would be INVISIBLE to it.
            # A new durable-ish write that the audit cannot see is the precise failure mode that
            # audit exists to prevent, so this one is written to be found and is registered in
            # UNGATED_BY_DESIGN with the D5 reasoning above.
            self.backend.record_usage(ids, now or now_iso())
            return True
        except Exception:
            # The whole point of this method. A failed telemetry write is SWALLOWED — the recall it
            # rode has already produced its answer, and that answer is not made wrong by a counter
            # that did not move. Broad by necessity (driver / sqlite3 / third-party adapter, as
            # above) and silent by design: this fires on a read-only store, a v3 team schema, or a
            # locked file, none of which the user needs to be told about mid-recall.
            swallowed()
            return False

    # --- formula recall by applicability (TM.S9, doc 62 §2/§8) ---------------
    def recall_formulas(self, query: str) -> List[MemoryItem]:
        """The in-scope FORMULAE whose APPLICABILITY matches `query` — matched by their trigger/
        topic metadata (not general similarity), returned for INJECTION (template + params),
        alongside the existing fact/rule recall. Reads the S6 UNION across the scope path (so
        team-scoped formulae surface on the path, byte-identical local recall when unscoped).
        Never computes/evaluates a formula — computed formulae are deferred (doc 62 §8)."""
        from .formula import recall_applicable
        return recall_applicable(self.scoped_active(), query,
                                 context=self.scope_context)


