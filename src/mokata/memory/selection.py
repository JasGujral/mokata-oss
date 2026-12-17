"""Backend selection & store-composition resolution — the backend branches in ONE file.

Extracted from `memory/store.py` (PRE-SIMP, release 0.0.15) so the SIMP.S3 removal of the
deprecated channels (Obsidian / native-memory backends, and the detection/scope chains around them)
would be a near one-file diff rather than surgery inside the store. Everything here is the backend
build/select/scope/identity resolution that used to be module-level in store.py; `store.py` keeps a
re-export shim so every existing `from .store import build_backend` / `from ..memory.store import X`
caller works unchanged.

SIMP.S3 LANDED HERE (0.0.18, lane D slice 1). The `obsidian` and `native-memory` branches of
`_select_raw_backend` are gone — SQLite is the guaranteed floor and Postgres (+vector) is the one
remote store that stays. ⚠ **The deletion was not the whole job, and the half that is easy to miss
is the one that touches a user's data.** Both of those tools are still named by the `memory_store`
chain in every manifest written by the `full` / `custom` profiles, and after the branches go the
resolution path SUCCEEDS anyway: the removed detect strategy reads as absent, the router degrades
past it, and the read is served by an empty SQLite floor. That is a repo whose memory silently
reads as erased. So there are TWO refusals below, and they are two because they are two facts
(doc 85 §7g):

  * `_refuse_removed_memory_chain` — the manifest still routes to a removed backend AND the data
    is there. RAISES (`RemovedChannelError`). Nothing is deleted, nothing is read, and the message
    names where the data is and the one command that brings it across.
  * the same function with no data behind it — a stale config entry, not data loss. A LOUD
    `note_degraded` once, and resolution carries on past it.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations
from ..swallow import swallowed

import os
from typing import Any, Dict, List, Optional, Tuple

from .. import MOKATA_DIR, TEMP_LOCAL_DIRNAME
from ..manifest import ManifestError
from .backends import MemoryBackend, SQLiteBackend
from .backends_postgres import build_postgres_backend

MEMORY_DIRNAME = "memory"


# -------------------------------------------------------------- backend selection
def _overlay_for_team(backend: MemoryBackend, routing: Any, root: str) -> MemoryBackend:
    """CM.S3 (C-3) — in TEAM mode, wrap `backend` in the read-your-writes `JournalOverlay` so reads
    merge the pending journaled-but-unflushed team writes over the backend. Applies whether the read
    is served by the live shared backend or the degraded LOCAL floor — a just-approved write is
    visible either way. LOCAL mode / no routing (from_router / migrate — no surface) returns the
    backend UNWRAPPED: the zero-network local hot path is byte-identical and consults no journal."""
    from .. import run_mode as _rm
    if routing is None or getattr(routing, "mode", _rm.LOCAL) != _rm.TEAM:
        return backend
    # The SAME path TeamJournal.for_surface(surface) resolves (root == surface.mokata_dir), so the
    # overlay reads exactly the journal the team-write path appends to.
    from ..team_journal import JOURNAL_FILENAME, TeamJournal
    from .overlay import JournalOverlay
    journal = TeamJournal(os.path.join(root, TEMP_LOCAL_DIRNAME, JOURNAL_FILENAME))
    return JournalOverlay(backend, journal)


def build_backend(tool: str, root: str,
                  config: Optional[Dict[str, Any]] = None,
                  project: Optional[str] = None,
                  routing: Any = None) -> MemoryBackend:
    """Build the backend the router resolved to, honoring the tool's per-tool `config`
    (Stage 24A) and degrading to the SQLite floor when a chosen backend needs external
    wiring that isn't present. `config` is the manifest's `tools.<id>.config` block;
    defaults are unchanged when it's absent. `project` (Stage 71a) SCOPES the shared
    Postgres backend to the current project; None spans all (review). The local SQLite floor
    is already per-repo and ignores it.

    CM.S2 (C-2): `routing` is the ONE read-routing decision (`degrade.resolve_read_routing`).
    For the shared Postgres tool it GATES the choice on the SAME cached E2 health verdict the
    badge/doctor use — a troubled verdict routes straight to the LOCAL floor (no redundant
    connect) and the fall-back is marked degraded on `routing`, so a team-mode read served
    locally is never silent. When `routing` is None (from_router / migrate — no surface) the
    behaviour is byte-identical to before (the local, non-team path).

    CM.S3 (C-3): in TEAM mode the resolved backend is wrapped ONCE, at this boundary, in the
    read-your-writes `JournalOverlay` — so a journaled-but-unflushed team write is visible to the
    very next read. This is applied for WHATEVER team mode resolved to (the live shared backend OR
    the degraded local floor), because the journal-first write path activates on team MODE, not on
    a particular tool. LOCAL / no routing returns the raw backend UNWRAPPED (byte-identical
    zero-network hot path; the journal is never consulted). This RETIRES the B3 read-through
    cache (D7): stores are per-call and the overlay supplies coherence."""
    backend = _select_raw_backend(tool, root, config or {}, project, routing)
    return _overlay_for_team(backend, routing, root)


def memory_dir_for(mokata_dir: str) -> str:
    """Where the LOCAL memory store lives for a `.mokata/` dir — `temp_local/memory/`.

    WT-ROOT — and it is REPO-scoped, so it resolves to the MAIN checkout. The ruling (Jas,
    2026-08-04) is that branches and worktrees are separate but MEMORY IS SHARED: what mokata
    learned on one branch is not un-learned by checking out another, and a worktree that grew its
    own empty store would silently un-remember the project. Identity for a main checkout / non-git
    dir, so the single-tree path is byte-identical. A user-set `config.path`/`config.vault` still
    overrides this and may point anywhere — this is only the default location."""
    from ..repo_identity import canonical_mokata_dir
    return os.path.join(canonical_mokata_dir(mokata_dir), TEMP_LOCAL_DIRNAME, MEMORY_DIRNAME)


def _select_raw_backend(tool: str, root: str, config: Dict[str, Any],
                        project: Optional[str], routing: Any) -> MemoryBackend:
    """Resolve the concrete storage backend (NO overlay — `build_backend` applies that). This is
    the CM.S2 selection body verbatim: the shared-Postgres choice is gated on the routing verdict,
    and any unavailability degrades to the guaranteed SQLite floor."""
    # Default runtime stores are transient: under .mokata/temp_local/memory/ (Stage 24D).
    # A user-set config.path overrides this and may point anywhere.
    from .. import deprecation
    mem_dir = memory_dir_for(root)
    floor = lambda: SQLiteBackend(os.path.join(mem_dir, "memory.db"))  # noqa: E731

    if isinstance(deprecation.REMOVED.get(tool), deprecation.RemovedNotice):
        # An EXPLICIT ask for a removed backend — `build_backend("obsidian", …)`, the migrate
        # path, a hand-written call. It never falls to the floor: the floor is an empty store,
        # and handing one back in answer to "open my Obsidian vault" is the §7g collapse this
        # whole slice is about. `select_memory_backend` refuses earlier and with the vault path
        # in the message; this is the backstop for every caller that does not go through it.
        #
        # ⚠ BY TYPE, NOT BY MEMBERSHIP, SINCE 0.0.18 STAGE 14. `REMOVED` now holds channels of
        # three record kinds and only ONE of them is a memory backend. A bare `tool in REMOVED`
        # sent `build_backend("neo4j", …)` — a `code_graph` channel that can never be a memory
        # store — into `removed_notice`, which refuses a non-backend record and raises `KeyError`.
        # A backstop that answers a wrong call with the wrong exception class is not a backstop.
        raise deprecation.RemovedChannelError(deprecation.removed_notice(tool).render())
    if tool == "sqlite":
        path = config.get("path")
        path = os.path.expanduser(path) if path else os.path.join(mem_dir, "memory.db")
        return SQLiteBackend(path)
    if tool == "postgres":
        # opt-in remote store; degrade to the SQLite floor if unset/unreachable (P8).
        # Stage 71a — scoped to the current project so one shared DSN hosts many, no bleed.
        # CM.S2 — when the ONE routing decision (from the shared E2 health verdict) already
        # says degraded, route straight to the LOCAL floor: no redundant connect, and the
        # loud degrade marker on `routing` is what the read surfaces (never a silent fallback).
        if routing is not None and getattr(routing, "degraded", False):
            return floor()
        # D1 — capture WHY the build failed. A schema failure (unprovisioned / out of range /
        # a DML-only role that cannot CREATE) is not an unreachable database, and telling the
        # user to `mokata sync` a healthy connection is how this bug stayed invisible.
        failures: List[Exception] = []
        backend = build_postgres_backend(config, project=project,
                                         on_unavailable=failures.append)
        if backend is None:
            # Residual race: health said OK but the live backend build still failed, so the
            # read really did fall back. Mark it degraded so the store stays honest (never a
            # silent team→local fall-through) — mirrors the routing-gated case above.
            if routing is not None and getattr(routing, "served_by_team", False):
                from ..degrade import FAILURE_UNREACHABLE
                exc = failures[0] if failures else None
                routing.mark_degraded_from_build_failure(
                    failure_class=getattr(exc, "failure_class", FAILURE_UNREACHABLE),
                    detail=(str(exc) if exc else "shared backend unavailable at read time"),
                    fix=getattr(exc, "fix", ""))
            return floor()          # unavailable → LOCAL SQLite floor
        return backend
    if tool == "pgvector":
        # DB.S4 — the OPT-IN semantic store, and the branch that finally makes the 35e backend
        # reachable. It is a `memory_store` provider like any other (it implements the whole
        # `MemoryBackend` contract), so selecting it is how a team opts in; no default profile
        # lists it and no core path touches it — pgvector needs `CREATE EXTENSION`, which ADR-54
        # keeps OFF the golden path. Absent/unopted ⇒ this branch is never entered and the
        # postgres/sqlite behaviour above is byte-identical to pre-DB.S4.
        if routing is not None and getattr(routing, "degraded", False):
            return floor()
        from .embed import make_embedder
        from .vector import build_pgvector_backend
        # THE EMBEDDER FOR AN OPT-IN SEMANTIC STORE, and the two asks are NOT the same ask.
        #
        # This branch used to read `config.get("embedder") or "auto"`. `auto` means "use whatever
        # is best", and its documented floor is `HashingEmbedder` — correct for a zero-dep default,
        # WRONG here, because this is the ONE path (DB.S8f) that reaches a live embedder without
        # `memory.embedder` being set anywhere. Defaulting it to `auto` therefore let an unset
        # config fill a REAL pgvector index with token-hash vectors that nobody asked for.
        #
        # VECTOR-TIER-NOISE (doc 84) is why that is not a cosmetic default. Hashing returns cosine
        # ~0.75 between UNRELATED items; DB.S8f's K2 bound weights it down to 0.077 so it cannot
        # dominate the fusion, but DB.S8g measured at the declared N=100,000 that bounding is not
        # eliminating — the tier is still NET-NEGATIVE on recall (arm C 0.4306 < arm B 0.4444).
        # A tier that measurably subtracts recall must not be switched on by the ABSENCE of
        # configuration. Off is the honest default; hashing-by-omission is not.
        #
        # So the ask is split, and each half keeps its own guarantee:
        #   * NAMED  — `make_embedder` resolves it exactly as before, and EXPLICIT-EMBEDDER-ASK
        #              still announces when a named ask lands on hashing. A user who wrote
        #              `embedder: hashing` gets hashing; this refusal is about silence, not choice.
        #   * UNSET  — a real embedder or NOTHING. `None` makes `build_pgvector_backend` return
        #              None, the tier stays OFF, and the store falls to the local floor with a
        #              notice that names the cause and the one command that fixes it.
        asked = (config or {}).get("embedder")
        if asked:
            embedder = make_embedder(asked, semantic_store=True)
        else:
            embedder = _unasked_semantic_embedder()
        failures: List[Exception] = []
        backend = build_pgvector_backend(config, embedder, project=project,
                                         on_unavailable=failures.append)
        if backend is None:
            _note_vector_degrade(failures)
            return floor()
        return backend
    # "ripgrep"/unknown, or unavailable -> SQLite floor
    return floor()


def _unasked_semantic_embedder() -> Optional[Any]:
    """The embedder for a pgvector store that named NONE: a real one, or `None` so the tier is OFF.

    VECTOR-TIER-NOISE (doc 84). The question here is deliberately narrower than `detect_embedder`'s
    — that function answers "semantic on, quality honest", and its whole design is to FALL BACK to
    hashing so a recall never breaks. That is the right answer for a lexical/semantic read tier and
    the wrong one for a vector STORE, where the fallback is not a weaker ranking but a persisted
    index full of token hashes and a measured recall LOSS at scale. Asking the narrow question
    directly is also what keeps the reporting honest: routing `detect_embedder` through here would
    emit its "semantic recall is TOKEN-HASH" notice, which would now be FALSE — the tier is off,
    not hashing — and `note_degraded` records for `doctor` even when its output is redirected, so
    the wrong sentence would outlive the call.

    Both causes end in the same verdict and differ only in the FIX, exactly as `detect_embedder`
    splits them: the extra is not installed (install it), or it is installed and the model would
    not load (network/`doctor`). Naming the wrong one sends the user to the wrong place.
    """
    from ..degrade import FAILURE_ENGINE, note_degraded
    from .embed import Model2VecEmbedder, ModelUnavailable, _extra_is_installed
    try:
        return Model2VecEmbedder()
    except ModelUnavailable as exc:
        if _extra_is_installed():
            from .embed import ModelNotCached, _door_model_fix, model_fetch_cause
            fix = _door_model_fix(exc)
            why = str(exc) if isinstance(exc, ModelNotCached) else model_fetch_cause(str(exc))
            cause = f"the `embeddings` extra is installed but the model could not be loaded ({why})"
        else:
            from .. import fixes
            fix = fixes.fix_for("meaning", "not-installed")
            # the SECOND door, said in prose (the fix carries one command): asking for hashing
            # still works — a refusal with no door is a removal (0.0.30 W3)
            cause = ("the `embeddings` extra is not installed (or set memory.embedder: hashing to "
                     "say token-hash vectors are deliberate)")
        note_degraded(
            "memory-semantic", FAILURE_ENGINE,
            fallback=f"semantic recall is OFF — a pgvector store was selected but no embedder was "
                     f"configured, and {cause}. mokata will NOT fill a vector index with "
                     f"token-hash vectors you did not ask for (they measure net-negative on "
                     f"recall); memory is local",
            fix=fix, detail=str(exc))
        return None


def _note_vector_degrade(failures: List[Exception]) -> None:
    """DB.S4 — say WHY the opt-in semantic store fell back to the local floor.

    The two causes need different sentences, which is the entire reason `build_pgvector_backend`
    reports its typed failure instead of a bare None. A STAMP MISMATCH is not a fault at all — the
    tier is off because mokata refused to rank against another embedder's vectors — so its notice
    names both embedders and the one command that fixes it. Everything else (unset DSN, driver
    absent, unreachable, unprovisioned) is ordinary unavailability and reads like the postgres
    branch's. Neither raises: a memory read falls to the floor and carries on."""
    from ..degrade import FAILURE_ENGINE, FAILURE_UNREACHABLE, note_degraded
    from .vector import EmbedderStampMismatch
    exc = failures[0] if failures else None
    if isinstance(exc, EmbedderStampMismatch):
        note_degraded(
            "memory-semantic", FAILURE_ENGINE,
            fallback=f"semantic recall is OFF — the index was built with "
                     f"'{exc.stamped[0]}' but '{exc.current[0]}' is configured",
            fix=f"re-embed the index with `{exc.MIGRATION_COMMAND}` (it previews first, then asks)",
            detail="refusing to rank a query against another embedder's vectors")
        return
    note_degraded(
        "memory-semantic", getattr(exc, "failure_class", FAILURE_UNREACHABLE),
        fallback="semantic recall is OFF — the pgvector store is unavailable; memory is local",
        fix=getattr(exc, "fix", "") or "check the DSN env var and run `mokata doctor`",
        detail=(str(exc) if exc else "pgvector store unconfigured or unreachable"))


def obsidian_vault_path(config: Dict[str, Any], root: str) -> str:
    """Where an `obsidian` tool's items were — the configured vault, or the default under
    `temp_local/memory/`. The SAME resolution the deleted `_select_raw_backend` branch used, kept
    for ONE purpose: naming the location in the refusal. It resolves a path and reads nothing.

    ⚠ This is not a legacy reader and must never become one. It answers "where would your notes
    be?", not "what is in them" — the refusal has to say WHERE, or `remedy` sends a user hunting
    for a directory only mokata knew the name of."""
    vault = (config or {}).get("vault")
    return os.path.expanduser(vault) if vault else os.path.join(memory_dir_for(root), "vault")


def removed_channel_data(tool: str, config: Dict[str, Any], root: str) -> str:
    """The evidence a removed channel still HOLDS something, as a human-readable location — or ""
    when it holds nothing we can see. Pure over a supplied `(tool, config, root)`.

    THE SPLIT IS THE POINT (§7g), and it decides between a raise and a notice:

      * `obsidian` — the items are `*.md` files in a vault directory. Their presence is
        observable without opening one, so a repo that HAS them gets a refusal that names the
        directory. Counting files is not reading items: nothing is parsed and nothing is served.
      * `native-memory` — the store was always EXTERNAL, behind an injected client mokata never
        held. There is no location to look in, so no repo can be shown to hold data, and the
        honest answer here is "" every time. Saying otherwise would invent evidence."""
    if tool != "obsidian":
        return ""
    vault = obsidian_vault_path(config, root)
    try:
        notes = [fn for fn in os.listdir(vault) if fn.endswith(".md")]
    except OSError:
        return ""
    if not notes:
        return ""
    return f"({len(notes)} note(s) are still in {vault}.)"


def _refuse_removed_memory_chain(router: Any, root: str) -> None:
    """A committed manifest that still routes `memory_store` to a channel this release REMOVED.

    ★ THIS IS WHY THE DELETION IS NOT JUST A DELETION. `full` and `custom` wrote
    `["native-memory", "obsidian", "sqlite"]` into every manifest they generated. Take the
    backends away and that chain still resolves — past the removed entries, onto the SQLite floor
    — and the user is handed an EMPTY store with no error, no notice and exit 0. Their memory
    reads as erased by an upgrade. Doc 85 §7d's one exception (a user's `.mokata/` store is DATA)
    and P2 both land on the same requirement: refuse loudly, name the remedy, destroy nothing.

    TWO OUTCOMES, because they are two facts:
      * data is there  → RAISE `RemovedChannelError`. Nothing is read, nothing is written,
        nothing is deleted, and the message carries the vault path and the one way across.
      * no data        → a stale config entry. `warn_removed` ONCE PER REPO on stderr, and
        resolution carries on. Refusing here would break every repo ever created with
        `--profile full` over a line of config that costs them nothing.

    ⚠ THE NO-DATA HALF IS NOT `note_degraded`, AND THAT WAS A CORRECTION, NOT A PREFERENCE. It
    was written that way first and the rendered sentence read *"Writes are journaled and NOT
    lost; run `mokata sync`…"* over a class label of *"local mokata state is present but
    unreadable/corrupt"* — two false statements, because `DegradeNotice`'s whole model is a
    team-mode DSN degrade and this is neither a degrade nor a DSN. `warn_removed` is the
    once-per-repo primitive the deprecation notices already used, which is the shape this
    actually is.

    Degrade-clean on the READ of the config itself: a duck-typed router with no
    `.manifest.fallback_order` refuses nothing rather than raising — the same contract the
    deprecation warn it replaces had."""
    from .. import deprecation
    try:
        chain = router.manifest.fallback_order("memory_store")
    except (ManifestError, AttributeError):
        return
    # `kind` became REQUIRED at 0.0.18 stage 14 (a second capability now has a removed channel of a
    # DIFFERENT record type). A `memory_store` chain can only hold removed BACKENDS.
    for tool in deprecation.removed_channels_in(chain, deprecation.RemovedNotice):
        try:
            config = router.manifest.tool_config(tool)
        except (ManifestError, AttributeError):
            config = {}
        detail = removed_channel_data(tool, config, root)
        if detail:
            raise deprecation.RemovedChannelError(
                deprecation.removed_notice(tool).render(detail=detail))
        deprecation.warn_removed(tool, root)
    # ⭐ AND THE FIRST HALF OF THE SAME PIPELINE, which had no caller at all until 0.0.20 stage 11
    # (`WARN-DEPRECATED-HAS-NO-CALLERS`). A chain naming a channel that is DEPRECATED but not yet
    # removed must say so once per repo — that announcement is the entire point of deprecating
    # something rather than deleting it, and between 0.0.18 and here nothing made it.
    # ⚠ Same surface, same chain, one line later: the removal arm and the deprecation arm read the
    # same list, so a channel cannot be announced by one and invisible to the other.
    for tool in deprecation.deprecated_channels_in(chain):
        deprecation.warn_deprecated(tool, os.path.join(root, MOKATA_DIR))


def select_memory_backend(router: Any, root: str,
                          project: Optional[str] = None,
                          routing: Any = None) -> MemoryBackend:
    from .. import deprecation
    _refuse_removed_memory_chain(router, root)
    try:
        res = router.resolve("memory_store")
    except (ManifestError, AttributeError):
        res = None
    tool = res.tool if (res is not None and res.available and res.tool) else "sqlite"
    if tool in deprecation.REMOVED:
        # We reach here ONLY past `_refuse_removed_memory_chain`, i.e. only when it found no data
        # behind this channel and said so out loud. The router can still RESOLVE to a removed tool
        # — `native-memory` detected on the presence of the `claude` command, which is still on
        # the machine — and `_select_raw_backend` would then raise on a repo that has nothing to
        # lose, breaking every `--profile full` repo ever created over a stale line of config.
        # Falling to the floor here is not the silent case: the notice already fired.
        tool = "sqlite"
    config: Dict[str, Any] = {}
    try:
        config = router.manifest.tool_config(tool)
    except AttributeError:
        config = {}
    # CM.S2 — thread the ONE read-routing decision so the shared-tool choice is gated on the
    # SAME E2 health verdict (never a second, divergent availability answer). None → unchanged.
    return build_backend(tool, root, config, project=project, routing=routing)


def _scope_context_for(surface: Any, project: Any) -> Any:
    """TM.S6 — the working scope context (doc 62 §2) for a store built from a surface.

    LOCAL mode (the default) → None: NO scope filtering, so recall is byte-identical to
    pre-TM.S6. TEAM mode → a shared context whose PROJECT element is the current project key
    (mapping the Stage-71a project onto the project level); the personal element matches any
    personal item (per-user identity is TM.S10) so existing personal items are never dropped.
    Fail-closed + degrade-clean: any error reads as local (None)."""
    try:
        from .. import run_mode as _rm
        if _rm.read_mode(surface) != _rm.TEAM:
            return None
        from .scope import ScopeContext
        proj = project if isinstance(project, str) and project else None
        category = (surface.manifest.setting("memory", {}) or {}).get("category")
        return ScopeContext(project=proj, category=category or None, user=None)
    except (ImportError, AttributeError, ManifestError):
        # D5 — the real raisers: a half-installed package (ImportError), a duck-typed surface with
        # no `.manifest`/a non-mapping `memory` block (AttributeError), and a broken manifest
        # (ManifestError). None → LOCAL/no scope filtering, the fail-closed default this docstring
        # already promises: an unresolvable scope NEVER silently widens a team read.
        return None


def _identity_and_access_for(surface: Any) -> Tuple[Any, Any]:
    """TM.S10 — the run identity + access policy for a store built from a surface (doc 52 M-1/M-2).

    Identity is the run identity (`team_audit.actor()`) in BOTH modes — the real author is always
    stamped (M-1, "no more `user` everywhere"). The access POLICY only ENFORCES in team mode (doc 62
    §6): team mode → an enforcing policy from `settings.access.grants`; local mode → None. None IS
    the local contract — no enforcement, byte-identical recall, single-user full personal access —
    so local is NOT a degrade and never earns a notice.

    D5b — the TEAM-mode fallback is now genuinely FAIL-CLOSED, which is what this docstring always
    claimed and the code did not do. A team store whose grants could not be READ (an unreadable
    `.manifest.data`) fell back to `access = None`, and None turns enforcement OFF: the broken
    manifest — the very case enforcement has to survive — was the one case that disabled it. The
    fallback is now a DENY-BY-DEFAULT policy (`enforce=True`, zero grants): every shared
    (team/project/global) item becomes unreadable and uneditable, and only the identity's OWN
    personal items stay reachable (`AccessPolicy.roles_for`'s owner rule — and if the identity is
    unresolvable too, not even those). A teammate's private items cannot leak out of a degrade.

    The ONE residual fail-open, named rather than papered over: a half-installed package
    (ImportError) leaves neither the mode resolver nor the policy ENGINE importable, and code that
    cannot import `AccessPolicy` cannot construct a deny-by-default one. Forcing enforcement on what
    may well be a LOCAL store would break local's zero-config contract, so the floor there stays
    local — but LOUDLY (`note_degraded`), never as a secret. Neither path crashes the store."""
    try:
        from ..session import actor
        identity = actor()
    except Exception:
        # D5 — deliberately left BROAD, with no narrow class to name: `team_audit.actor()`'s own
        # contract is never-raise (it resolves the run identity and falls back to a placeholder),
        # so there is no honest class to enumerate here. An unresolvable identity is not a degrade
        # of a capability — the write path stamps a placeholder author and carries on.
        swallowed()
        identity = None
    try:
        from .. import run_mode as _rm
        from .access import AccessPolicy
    except ImportError as exc:
        # D5b — a half-installed package: the mode resolver and/or the policy engine are absent.
        # The mode is UNKNOWABLE here (only `run_mode` can answer it), so a deny-by-default policy
        # would be imposed on local stores too — breaking the zero-config contract for a fault that
        # is not theirs. Local is the honest floor; the notice is what stops it being a silent one.
        from ..degrade import FAILURE_ENGINE, note_degraded
        note_degraded("memory-access", FAILURE_ENGINE,
                      fallback="access enforcement is OFF — the policy engine could not be imported",
                      fix="reinstall mokata (`pip install -U mokata`), then run `mokata doctor`",
                      detail=str(exc))
        return identity, None

    access = None
    if _rm.read_mode(surface) == _rm.TEAM:      # never raises; an unknown mode is NEVER team
        try:
            settings = surface.manifest.data.get("settings") or {}
            access = AccessPolicy.from_settings(settings, enforce=True)
        except AttributeError as exc:
            # D5b — the real (and only) raiser left: a surface whose `.manifest.data` is absent or
            # is not a mapping — a duck-typed surface, a half-written/torn manifest. `read_mode`
            # never raises and `from_settings` is itself fail-closed, so nothing else reaches here.
            # FAIL-CLOSED: deny by default rather than disable enforcement.
            from ..degrade import FAILURE_CORRUPT, note_degraded
            access = AccessPolicy(grants={}, enforce=True)
            note_degraded("memory-access", FAILURE_CORRUPT,
                          fallback="team access DENIED by default — the manifest's grants could "
                                   "not be read",
                          fix="repair the manifest (`mokata doctor`), then retry",
                          detail=str(exc))
    return identity, access
