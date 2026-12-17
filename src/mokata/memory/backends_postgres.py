"""The Postgres memory backend: `PostgresBackend`, its floor-refusal (`PostgresUnavailable`) and the one factory that builds
it (`build_postgres_backend`).

Moved out of `memory/backends.py` verbatim (0.0.31 X2b, SX-9): a pure move, no behaviour change. The backend contract,
the shared SQL helpers and `SQLiteBackend` stay in `memory/backends.py`, which this module imports.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations
from ..swallow import swallowed

import json
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from . import edges as _edges
from .item import DEFAULT_TOP_K, MemoryItem, now_iso
from .lifecycle import HIT_COUNT_COLUMN, LAST_RECALLED_AT_COLUMN
from ..errors import DegradedCapability
from .backends import (LEXICAL_MODE_TSVECTOR, MemoryBackend, TS_CONFIG, _PG_KIND_EXPR,
                       _PG_TEXT_EXPR, _limit_clause, _with_revision, filter_clause_for,
                       lexical_tokens, normalize_lexical_scores, scope_columns_from_doc,
                       validity_columns_from_doc)

class PostgresUnavailable(DegradedCapability):
    """Raised when the Postgres backend can't be built — psycopg missing or the DB
    unreachable. The caller catches this and degrades to the SQLite floor (never a
    hard failure: 'degrade, never break')."""


class PostgresBackend(MemoryBackend):
    """The team's LIVE shared memory store — a hosted/remote backend (`kind: "external"`) that
    implements the full `MemoryBackend` contract (put/upsert/get/all/delete/close), so pointing a
    whole team's mokata at one Postgres DSN makes everyone read/write the same store live.
    `autocommit` is on so one client's committed write is immediately visible to the others;
    conflicts are surfaced (not silently merged) by the store's self-healing layer, writes stay
    human-gated (P2) and provenance-carrying, and the adapter is trust-dialed (P15) — this class
    is storage only, the policy lives in the store.

    D1: it does NOT own its schema. It used to re-run a hand-mirrored `CREATE TABLE …` on every
    connect, which a DML-only role is denied even on a provisioned DB — so a locked-down team
    silently fell back to SQLite. `team init` (teamdb) owns the schema; this backend VERIFIES it
    (one cached probe) and raises `PostgresUnavailable` carrying `failure_class` + the exact
    `mokata team init` fix when it is absent or out of range — so the fallback is LOUD (CM.S2).

    Opt-in / local-first (P8): nothing connects unless the user wires `config.dsn_env`. The
    DSN comes from that env var (never inline in the committed manifest). `psycopg` is an
    optional extra, lazy-imported; its absence — or an unreachable database — raises
    `PostgresUnavailable` so selection degrades to the SQLite floor, never a hard failure."""

    name = "postgres"
    # mokata-OWNED, namespaced schema (Stage 39): a dedicated table, never the generic `memory`,
    # so mokata's store can't collide with an app's own `memory` table in a shared database.
    TABLE = "mokata_memory"

    def __init__(self, dsn: Optional[str] = None, name: str = "postgres",
                 project: Optional[str] = None, conn: Any = None) -> None:
        self.name = name
        # Stage 71a — SCOPE every row by the current project key so one shared DSN safely hosts
        # many projects. `project=None` spans ALL projects (review `--all` only). The CREATE gains
        # the `project` column; the ADD-COLUMN-IF-MISSING migrates a pre-71a table (its old rows
        # read back as legacy/unscoped under `--all`). `conn` injects a connection (tests / a
        # host-provided client) so the scoping is exercisable without a live DB.
        self.project = project
        self._scope_ready: Optional[bool] = None  # DB.S2b — lazily probed, see the property
        self._edges_ready: Optional[bool] = None  # DB.S7a — same, for the v5 edge table
        if conn is not None:
            self._conn = conn                     # an injected connection: already provisioned.
            return
        from ._pg import connect_psycopg
        self._conn = connect_psycopg(dsn, PostgresUnavailable)

    def _scope(self, prefix: str = "AND") -> Tuple[str, tuple]:
        """The project WHERE fragment (empty when spanning all projects)."""
        if self.project is None:
            return "", ()
        return f" {prefix} project=%s", (self.project,)

    # Justification for the B608 suppressions below (bandit false positive): every SQL string
    # here interpolates ONLY the mokata-OWNED constant `self.TABLE` (+ a fixed `_scope()`
    # fragment) — never user input. All VALUES go through the driver's parameterized `%s`
    # placeholders, so there is no injection surface. Suppression markers only, no behaviour change.
    def put(self, item: MemoryItem) -> None:
        self._put_on(self._conn, item)

    def _put_on(self, conn: Any, item: MemoryItem) -> None:
        """THE shared write, with its CONNECTION passed in — the twin of `SQLiteBackend._put_on`,
        split out for the identical reason and with the identical contract.

        `_pg` connections are AUTOCOMMIT, so through `put` each item is its own transaction and its
        own server round trip: at DB.S8's 100k rows that is 100k commits. A bulk caller wraps N of
        these in ONE explicit transaction and pays one. `put` — the only production caller — passes
        `self._conn` and is therefore byte-identical to what it always did.
        """
        # DB.S2b — the scope/precedence columns ride the SAME statement as `doc` (the SQLite twin
        # does the identical thing with the identical `_scope_columns` values). One writer per row
        # means the column and the doc cannot drift, which is precisely what lets `all()` push a
        # scope predicate at them. The DO UPDATE branch moves them too, so a re-put at a new scope
        # never leaves the old scope behind in the column.
        # DB.S5 — the validity columns join the same statement (the SQLite twin does the identical
        # thing). The usage columns stay out of it, as they do locally: an upsert that named
        # `hit_count` would reset a live row's counter from a stale in-memory doc.
        payload = item.to_doc()           # D6 — the durable serializer: refuses a newer-than-us doc
        conn.execute(
            f"INSERT INTO {self.TABLE} (id, mtype, subject, status, doc, project,"  # nosec B608
            " scope_level, scope_id, pin, priority, valid_from, valid_to)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
            " ON CONFLICT (id) DO UPDATE SET mtype=EXCLUDED.mtype,"
            " subject=EXCLUDED.subject, status=EXCLUDED.status, doc=EXCLUDED.doc,"
            " project=EXCLUDED.project, scope_level=EXCLUDED.scope_level,"
            " scope_id=EXCLUDED.scope_id, pin=EXCLUDED.pin, priority=EXCLUDED.priority,"
            " valid_from=EXCLUDED.valid_from, valid_to=EXCLUDED.valid_to",
            (item.id, item.mtype, item.subject, item.status,
             json.dumps(payload), self.project,
             *scope_columns_from_doc(payload), *validity_columns_from_doc(payload)),
        )
        # DB.S7a — the edge projection, on the same connection, immediately after the row it
        # projects. Guarded by `supports_edges` because this backend does NOT own the shared schema
        # (C4: DDL is `team init`'s alone) and therefore cannot assume v5: against a v4 store the
        # probe is False and this is a no-op, so an un-migrated team keeps writing byte-identically.
        #
        # HONEST BOUNDARY, stated rather than implied: `_pg` connections are AUTOCOMMIT, so on this
        # path the item row and its edges are two commits, not one. It costs nothing that matters —
        # the projection is DERIVED from inline fields the item row itself carries, so a crash
        # between them leaves a store the next `team init` backfill rebuilds exactly. The path where
        # atomicity IS load-bearing is the team flush, and there the projection runs inside the
        # approval group's explicit transaction (see `team_journal._project_edges_for`).
        if self.supports_edges:
            _edges.project_edges(conn, _edges.SHARED_EDGES_TABLE, payload,
                                 now=now_iso(), placeholder="%s")

    @property
    def supports_edges(self) -> bool:
        """Does THIS shared store carry the v5 edge table? Probed once, never assumed — the same
        posture (and the same fail-closed direction) as `supports_scope_pushdown` directly below.

        False on a v4 store means the projection is skipped and nothing else changes, which is what
        `TEAM_SCHEMA_MIN_SUPPORTED` staying at 3 is BUYING: an un-migrated team degrades to exactly
        its pre-DB.S7a behaviour instead of failing. The day a read becomes mandatory on this table,
        that trade stops being available and the floor moves — see the constant's comment."""
        if self._edges_ready is None:
            self._edges_ready = self._read_edges_present()
        return self._edges_ready

    def _read_edges_present(self) -> bool:
        from ..degrade import FAILURE_SCHEMA, note_degraded
        try:
            row = self._conn.execute("SELECT to_regclass(%s)",
                                     (_edges.SHARED_EDGES_TABLE,)).fetchone()
        except Exception as exc:
            # D5 — BROAD, fail-CLOSED, and LOUD; the exact twin of `team_journal._edges_present`,
            # and registered alongside it. Every way this can fail (no such function on an ancient
            # server, a driver error, a dead connection) means one thing to the caller: we could
            # not establish that the table is there. Unknown is not permission — projecting into a
            # table that may not exist would abort the caller's transaction, which is far worse
            # than skipping the projection. A genuinely v4 store answers NULL and never lands here,
            # so reaching this handler is an anomaly and says so once, with its fix.
            swallowed()
            note_degraded("memory-edges", FAILURE_SCHEMA, detail=str(exc),
                          fallback="edge projection skipped — the item write is unaffected",
                          fix="run `mokata team init` to (re-)provision and re-derive the edges")
            return False
        return bool(row and row[0])

    def open_edges(self, item_id: str) -> "List[_edges.MemoryEdge]":
        """Every OPEN edge out of `item_id` in the shared store; `[]` on a v4 store rather than a
        raise, so a caller that probes with `hasattr` still degrades clean on an un-migrated team."""
        if not self.supports_edges:
            return []
        rows = self._conn.execute(
            _edges.open_edges_sql(_edges.SHARED_EDGES_TABLE, placeholder="%s"), (item_id,)).fetchall()
        return [_edges.edge_from_row(r) for r in rows]

    def expand_from(self, seed_ids: "Sequence[str]", max_hops: int) -> "List[tuple]":
        """DB.S7b — the bounded ≤2-hop walk, on the shared store. `[]` on a v4 store rather than a
        raise, for the same reason `open_edges` does it: an un-migrated team degrades to exactly its
        pre-DB.S7b ranking instead of failing a recall over a table it never provisioned."""
        from . import expansion as _exp
        if not self.supports_edges:
            return []
        seeds = [s for s in seed_ids if s]
        if not seeds:
            return []
        return self._conn.execute(
            _exp.expansion_sql(_edges.SHARED_EDGES_TABLE, len(seeds), placeholder="%s"),
            _exp.expansion_params(seeds, max_hops)).fetchall()

    def get(self, item_id: str) -> Optional[MemoryItem]:
        clause, params = self._scope()
        row = self._conn.execute(
            f"SELECT doc, revision FROM {self.TABLE} WHERE id=%s{clause}",  # nosec B608
            (item_id, *params)).fetchone()
        return _with_revision(row[0], row[1]) if row else None

    @property
    def supports_scope_pushdown(self) -> bool:
        """DB.S2b — may a scope predicate be pushed at THIS store? True only once its backfill has
        run, read from `teamdb.SCOPE_BACKFILLED_COLUMN` (see that constant for why the schema
        VERSION cannot answer this: a pre-DB.S2b `team init` also stamped v3, having created the
        columns without populating them).

        Unlike the SQLite twin this cannot be an invariant — the backend does not own the shared
        table and runs no migration (C4: DDL is `team init`'s alone), so it must ASK. Fail-closed
        on every uncertainty: an absent column, an absent row, an unreadable table or any driver
        error all read as False, which costs a slower doc-side filter and leaks nothing. Cached
        after the first read — the stamp only changes when `team init` runs, which is not mid-
        session, and a per-`all()` probe would add a round trip to every recall.
        """
        if self._scope_ready is None:
            self._scope_ready = self._read_scope_backfilled()
        return self._scope_ready

    def _read_scope_backfilled(self) -> bool:
        from .. import teamdb
        try:
            row = self._conn.execute(
                f"SELECT {teamdb.SCOPE_BACKFILLED_COLUMN} "  # nosec B608 (mokata-owned identifiers)
                f"FROM {teamdb.SCHEMA_VERSION_TABLE} ORDER BY version DESC LIMIT 1"
            ).fetchone()
        except Exception:
            swallowed()
            return False        # no column / no table / driver error — unknown is not permission
        return bool(row and row[0])

    def all(self, mtype: Optional[str] = None,
            statuses: Optional[Tuple[str, ...]] = None,
            limit: Optional[int] = None,
            scope_path: Optional[Sequence[Any]] = None) -> List[MemoryItem]:
        """DB.S2a/DB.S2b — the mtype/status filter is pushed into the WHERE (see the SQLite twin),
        and since DB.S2b the scope-path UNION with it. The `project` scoping is UNCHANGED:
        `_scope()` already put it in the WHERE at Stage 71a, and it stays the FIRST condition so
        its bound parameter keeps leading `params`.

        THE GUARD: a `scope_path` is honoured only when this store reports
        `supports_scope_pushdown`. On a store whose backfill has not run the columns are still at
        their DDL default, so filtering on them would drop every row whose real home scope isn't
        `personal` — silently, and differently per tenant. Dropping the predicate instead returns a
        SUPERSET, which the caller's `scope.union_read` then narrows correctly from the doc. Slower
        and right beats faster and wrong; this is the one place where that trade is not a
        judgement call."""
        scope, scope_params = self._scope(prefix="WHERE")
        if scope_path is not None and not self.supports_scope_pushdown:
            scope_path = None
        clause, params = filter_clause_for(
            mtype, statuses, scope_path=scope_path,
            placeholder="%s", prefix="AND" if scope else "WHERE")
        tail, tail_params = _limit_clause("%s", limit)
        rows = self._conn.execute(
            f"SELECT doc, revision FROM {self.TABLE}{scope}{clause} ORDER BY seq{tail}",  # nosec B608
            (*scope_params, *params, *tail_params)).fetchall()
        return [_with_revision(r[0], r[1]) for r in rows]

    def delete(self, item_id: str) -> bool:
        clause, params = self._scope()
        cur = self._conn.execute(
            f"DELETE FROM {self.TABLE} WHERE id=%s{clause}", (item_id, *params))  # nosec B608
        return cur.rowcount > 0

    # ---------------------------------------------------------------- DB.S7c2 STALE-REF
    def index_epoch(self) -> str:
        """The whole-index epoch of THIS store's project scope — the stamp DB.S7c2 puts on a
        citation that will outlive the store, so it can be validated later by comparison rather
        than by re-reading every cited row (`memory.staleness`).

        THE ITEM TABLE ONLY. The aggregate never touches `mokata_memory_edges`, and that is the
        structural reason a window-closed edge never trips STALE-REF: closing an edge's validity
        window is R3 HISTORY, not index staleness, and an epoch that could see it would invalidate
        every outstanding citation on every K1/K2 relation withdrawal.

        WHY THREE NUMBERS AND NOT ONE. No single existing column is a whole-index counter, so this
        composes the three the shared table already has, and the triple is EXACT for the gated
        write path rather than merely probable:
          * `revision` bumps by exactly 1 per CAS UPDATE (`team_journal._UPDATE_SQL`) and starts at
            1 per INSERT, so `sum(revision)` moves on every update;
          * `count(*)` moves on every insert and every prune;
          * `max(seq)` is BIGSERIAL — an insert always draws a value strictly greater than any ever
            assigned, so it moves on every insert that survives.
        Take them together: an unchanged `count` with an unchanged `max(seq)` means no insert and
        no prune landed, which leaves only updates — and each of those adds 1 to `sum(revision)`.
        So an unchanged triple means an unchanged index. The one case it reads as "unchanged" after
        real writes is a round trip that restores the index to its exact prior state (insert then
        prune the same row), and that is CORRECT rather than a miss: the citation is not stale,
        because nothing it could refer to has changed.

        SCOPE: `_scope()` — the same project predicate every other read here carries — so one
        tenant's writes never age another tenant's citations.
        """
        from .. import teamdb
        from .staleness import INDEX_EPOCH_OFF
        scope, scope_params = self._scope(prefix="WHERE")
        row = self._conn.execute(
            f"SELECT count(*), coalesce(sum({teamdb.MEMORY_REVISION_COLUMN}), 0), "  # nosec B608
            f"coalesce(max(seq), 0) FROM {self.TABLE}{scope}", scope_params).fetchone()
        if not row:
            return INDEX_EPOCH_OFF
        return f"{int(row[0])}.{int(row[1])}.{int(row[2])}"

    # DB.S3 — the tsvector tier. CORE Postgres: `to_tsvector`/`to_tsquery`/`ts_rank` are built in,
    # so this needs NO `CREATE EXTENSION` (unlike the opt-in pgvector tier) and therefore stays on
    # the ADR-54 vanilla-Postgres golden path.
    lexical_mode = LEXICAL_MODE_TSVECTOR

    #: R-1 (DB.S8) — the shared store nominates candidates in SQL too. Guarded at the READ, not
    #: here: `hydrate` composes a scope predicate only when `supports_scope_pushdown` says the
    #: backfill has run, so a v3/un-backfilled store still nominates and still filters from the doc.
    supports_candidate_selection = True

    def hydrate(self, ids: Sequence[str] = (), *, subjects: Sequence[str] = (),
                statuses: Optional[Tuple[str, ...]] = None,
                scope_path: Optional[Sequence[Any]] = None) -> List[MemoryItem]:
        """R-1 (DB.S8) — the bounded read on the shared store; the twin of the SQLite one, built
        from the SAME `filter_clause_for`, so "the two engines filter identically" is a property of
        one builder rather than a coincidence between two hand-written queries.

        No chunk loop: psycopg binds a list as one parameter and Postgres has no
        `SQLITE_MAX_VARIABLE_NUMBER` analogue to trip over. It carries the project clause every
        other read on this backend carries.
        """
        ids, subjects = list(ids), list(subjects)
        if not ids and not subjects:
            return []
        pclause, pparams = self._scope("WHERE")
        prefix = "AND" if pclause else "WHERE"
        clause, params = filter_clause_for(None, statuses, scope_path=scope_path,
                                           ids=ids or None, subjects=subjects or None,
                                           placeholder="%s", prefix=prefix)
        rows = self._conn.execute(
            f"SELECT doc, revision FROM {self.TABLE}{pclause}{clause} "   # nosec B608
            "ORDER BY id", (*pparams, *params)).fetchall()
        return [_with_revision(r[0], r[1]) for r in rows]

    def lexical_search(self, query: str, top_k: int = DEFAULT_TOP_K,
                       *, scope_path: Optional[Sequence[Any]] = None,
                       statuses: Optional[Tuple[str, ...]] = None,
                       kinds: Optional[Sequence[str]] = None,
                       exclude_ids: Optional[Sequence[str]] = None
                       ) -> List[Tuple[MemoryItem, float]]:
        """DB.S3 — the lexical tier as ONE ranked SQL query: `@@` for the match, `ts_rank` for the
        order, top-k in the database. Replaces the Python Jaccard scan (see the SQLite twin).

        JIT-STAMP-SEAM — `kinds` travels with the ranked query, for the reason spelled out on the
        SQLite twin: a top-k taken across all kinds and filtered afterwards under-fills.

        R-1 (DB.S8) — `scope_path`/`statuses` travel WITH the ranked query, for the reason spelled
        out on the SQLite twin: the LIMIT must be taken over rows this identity may READ. On a
        shared store the project predicate was already here; the SCOPE predicate was not, so the
        top-N could be filled entirely with rows the reader's scope path excludes.

        NO RUNTIME DDL (D1/C4): the tsvector is computed from the row's own columns, so this runs
        correctly on a DML-only role against a table that has never been touched by `team init`.
        The GIN expression index provisioned by `team init` (`teamdb.provision_sql`) makes it FAST;
        its absence makes it SLOW, not wrong — so "index missing" degrades in performance only,
        with nothing to report and nothing to build at runtime.

        SCOPE: `_scope()` — the SAME project predicate every other read uses — is ANDed onto the
        match, so an FTS hit in project B can never surface in project A's recall. The FTS
        predicate composes WITH the visibility filter; it never replaces it.
        """
        tokens = lexical_tokens(query)
        if not tokens:
            return []
        # `|` (OR), matching the SQLite twin: the tier ranks, it does not gate. Tokens are bare
        # words (see `lexical_tokens`), and the whole tsquery travels as a BOUND parameter — a
        # hostile query is parsed as search terms by Postgres, never executed as SQL.
        tsquery = " | ".join(tokens)
        vec = f"to_tsvector('{TS_CONFIG}', {_PG_TEXT_EXPR})"
        tsq = f"to_tsquery('{TS_CONFIG}', %s)"
        scope, scope_params = self._scope(prefix="AND")
        clause, params = filter_clause_for(None, statuses, scope_path=scope_path,
                                           kinds=kinds, kind_expr=_PG_KIND_EXPR,
                                           placeholder="%s", prefix="AND")
        # R6 — `exclude_ids` inside the ranked query, as on the SQLite twin (one array parameter).
        excl, excl_params = "", ()
        if exclude_ids:
            excl, excl_params = " AND NOT (id = ANY(%s))", (sorted(exclude_ids),)
        rows = self._conn.execute(
            f"SELECT doc, revision, ts_rank({vec}, {tsq}) AS lex_rank"      # nosec B608
            f"  FROM {self.TABLE}"
            f" WHERE {vec} @@ {tsq}{scope}{clause}{excl}"
            f" ORDER BY lex_rank DESC, seq ASC LIMIT %s",
            (tsquery, tsquery, *scope_params, *params, *excl_params, int(top_k)),
        ).fetchall()
        items = [_with_revision(r[0], r[1]) for r in rows]
        scores = normalize_lexical_scores([r[2] for r in rows], higher_is_better=True)
        return list(zip(items, scores))

    # ---------------------------------------------------------------- DB.S5 usage telemetry
    # The shared-store twins of the SQLite pair. Both carry the project predicate every other read
    # and write here carries, so one project can neither stamp nor read another's usage — a usage
    # counter is as tenant-scoped as the row it counts.
    def record_usage(self, item_ids: Sequence[str], now: str) -> int:
        """Stamp a recall against `item_ids` on the shared store (transient run-state, D5).

        NOT DDL and not a governed write: a counter increment on existing columns, which a DML-only
        team role may run. On a v3 store the columns do not exist and this raises — deliberately
        unhandled here, because `store.record_usage` is the ONE degrade-clean seam and a v3 team
        simply carries no usage signal until `mokata team init` migrates it to v4.
        """
        ids = [str(i) for i in item_ids if i]
        if not ids:
            return 0
        clause, params = self._scope()
        cur = self._conn.execute(
            f"UPDATE {self.TABLE} SET {HIT_COUNT_COLUMN} = "        # nosec B608
            f"coalesce({HIT_COUNT_COLUMN}, 0) + 1, {LAST_RECALLED_AT_COLUMN} = %s "
            f"WHERE id = ANY(%s){clause}",
            (now, ids, *params),
        )
        return cur.rowcount

    def usage_stats(self, item_ids: Sequence[str]) -> Dict[str, tuple]:
        """The `{item_id: (hit_count, last_recalled_at)}` telemetry for `item_ids` — one bounded,
        project-scoped query, never a scan. `last_recalled_at` is a TIMESTAMPTZ here and a TEXT
        column on SQLite; both are normalized to an ISO string so `lifecycle.parse_iso` sees one
        shape whichever engine answered."""
        ids = [str(i) for i in item_ids if i]
        if not ids:
            return {}
        clause, params = self._scope()
        rows = self._conn.execute(
            f"SELECT id, coalesce({HIT_COUNT_COLUMN}, 0), "      # nosec B608
            f"{LAST_RECALLED_AT_COLUMN} FROM {self.TABLE} WHERE id = ANY(%s){clause}",
            (ids, *params),
        ).fetchall()
        return {r[0]: (int(r[1] or 0), r[2].isoformat() if hasattr(r[2], "isoformat") else r[2])
                for r in rows}

    def list_projects(self) -> List[str]:
        """The distinct project keys present in the shared table — for review `--list-projects`.
        A pre-71a (NULL) row reads back as the LEGACY bucket. Never raises on an odd row."""
        rows = self._conn.execute(
            f"SELECT DISTINCT project FROM {self.TABLE}").fetchall()  # nosec B608
        return _distinct_projects(rows)

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:  # pragma: no cover
            # D5 — deliberately left BROAD, with no narrow class to name: `self._conn` is a
            # THIRD-PARTY (psycopg) or injected connection whose `close()` raises driver classes
            # mokata cannot import without a hard dependency on the optional `postgres` extra.
            # Teardown has nothing to degrade TO and nothing a user could act on.
            swallowed()
            pass


def _distinct_projects(rows: List[tuple]) -> List[str]:
    """Normalize a `SELECT DISTINCT project` result: NULL/empty → the LEGACY bucket; sorted."""
    from ..project import LEGACY_PROJECT
    out = {(r[0] if r and r[0] else LEGACY_PROJECT) for r in rows}
    return sorted(out)


def build_postgres_backend(config: Dict[str, Any], project: Optional[str] = None,
                           on_unavailable: Optional[Callable[[Exception], None]] = None
                           ) -> Optional["PostgresBackend"]:
    """Build a Postgres backend from a per-tool `config`, or return None to degrade.

    Honors ONLY `config.dsn_env` — the name of an env var holding the DSN. An inline
    `dsn` is never read (the manifest is committed; a plaintext credential would be a
    leak the secret-guard blocks). Returns None when the env var is unset/empty, psycopg
    is absent, or the database is unreachable — so the caller falls to the SQLite floor.
    `project` (Stage 71a) SCOPES all rows to the current project; None spans all (review).

    D1: `on_unavailable` receives the typed failure (carrying `failure_class` + `fix`) before the
    None. Returning a bare None is exactly how a denied CREATE became an indistinguishable
    "degraded somehow" — the caller needs to know it was the SCHEMA, so the notice can say
    `mokata team init` instead of telling a user to sync a connection that is perfectly healthy.
    """
    dsn_env = (config or {}).get("dsn_env")
    if not dsn_env:
        return None
    # Route the env-var read through the ONE resolver (CM.S1) so reads resolve the DSN via the
    # SAME path health/flush/sync use — the configured name can never split the two again (C-1).
    from ..dsn import resolve_dsn
    res = resolve_dsn(override=dsn_env)
    if not res.is_set:
        return None
    try:
        return PostgresBackend(res.dsn, project=project)
    except PostgresUnavailable as exc:
        if on_unavailable is not None:
            on_unavailable(exc)
        return None
