"""D5 — THE SWEEP REGISTER: every broad exception handler in src/, classified.

This is the SI.6 `TestZeroBypass` pattern, pointed at the other half of doc 74's finding. SI.6 swept
every durable WRITE and forced each into a register; this sweeps every broad CATCH and does the
same. The reason is identical, and it is the reason D5 exists at all: a fix for the handlers we
happened to notice is worth little if a new one can be added next week. `except Exception: pass` is
a single line, it is invisible in review, and 212 of them accumulated without anyone deciding they
should.

A handler is BROAD when it is `except Exception`, `except BaseException`, or a bare `except:`.
Every one is registered as exactly one of:

  (i)   DEGRADE_CLEAN   a deliberate fail-open that ALREADY says so — it prints, returns a verdict
                        carrying the reason, or has a documented fallback contract. Verified, not
                        excused: each entry names WHERE the signal comes out.
  (ii)  DEGRADES_LOUD   was a SILENT degrade; D5 gave it a `note_degraded()` notice (or made it
                        stop swallowing). The fallback still falls back — it just stops being a
                        secret. These are the stage's targets, and the per-subsystem tests in
                        test_d5_notices.py force each one to fail and assert the notice.
  (iii) NARROW_IS_HONEST  the broad catch cannot be narrowed because the real exception class is
                        not nameable at module scope (an optional dependency — psycopg,
                        jsonschema — whose import is lazy by design; `neo4j` was a member until
                        0.0.18 stage 14 removed the backend). Narrowing would mean importing
                        the optional dep to catch it, which is the bug the lazy import prevents.
  (iv)  SUPPRESS_OK     silence IS correct: cleanup on the way out (unlink-tmp-then-re-raise), a
                        best-effort cosmetic, or a guard around a callee whose own docstring
                        promises it never raises. Each entry says WHY.

The counts here are the HONEST ones, re-measured at the head of this stage. Doc 74 said "168
`except Exception` / ~25 bare `pass`". Both were stale/wrong: there were **212** broad handlers
(210 `except Exception` + 2 `except BaseException`) and **ZERO** bare `except:` — the "~25 bare
pass" was really "handlers whose body is exactly `pass`", of which there were 47.

WHAT FAILS THIS TEST: adding a broad handler and not classifying it. That is the whole point. If
you are here because CI is red, do not add an entry to make it green — decide what the handler
actually is. If a real failure can pass through it unannounced, it is a (ii) and it owes the user a
notice.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import ast
import os
import unittest

import _support  # noqa: F401  (puts src/ on the path)

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "mokata")

DEGRADE_CLEAN = "i"
DEGRADES_LOUD = "ii"
NARROW_IS_HONEST = "iii"
SUPPRESS_OK = "iv"

# ---------------------------------------------------------------------------------- THE REGISTER
# (relpath, enclosing qualname) -> (type, justification)
#
# Keyed by function, not by line: a line number goes stale on the next edit, and a stale register
# is a lie that makes the next reader trust the whole list less (the SI.6 rule). A function holding
# several broad handlers of the SAME type carries one entry; the audit checks the COUNT too, so a
# new handler smuggled into an already-registered function still fails.
REGISTER = {}   # populated below, grouped by subsystem


def _register(relpath, entries):
    for qual, (kind, why) in entries.items():
        REGISTER[(relpath, qual)] = (kind, why)


# ------------------------------------------------- the team WRITE PATH: journal · flush · overlay
# The journal is the ONE durable team write path, so a swallow here is not a degrade — it is a lost
# write. Five handlers LEFT this sweep rather than being registered in it:
#
#   * `_read_remote` stopped swallowing ALTOGETHER. It returned None on a DB error, and None means
#     "no such row remotely" — which on the DELETE path is the SUCCESS signal. A transient error
#     marked a gated PRUNE as FLUSHED and ledgered a `team_flush` for a delete that never touched
#     Postgres. That is a FALSE SUCCESS, not a fallback, and there is nothing to fall back TO, so it
#     now propagates to the (registered, loud) per-entry handler in `_flush_locked`.
#   * `_floor_rows` stopped swallowing: `[] on any error` made a locked/corrupt SQLite floor read as
#     "no stranded rows", so floor recovery silently never ran and `sync` reported a clean pass. It
#     propagates to `sync`'s existing `floor recovery skipped: {exc}` channel (registered below).
#   * `TeamJournal._append` (fsync) → OSError; `TeamJournal._records` (a torn last line) →
#     json.JSONDecodeError; `_canon_doc` → UnicodeDecodeError / (JSONDecodeError, ValueError);
#     `_default_connect` → `_JournalUnavailable` (get_connection funnels EVERY failure into it).
#   * `flush_liveness.flush_with_liveness` + `pending_status` DELETED a guard around
#     `run_mode.read_mode`, whose contract is "Never raises" — it was dead code that could only ever
#     have hidden a bug in this module.

_register("team_journal.py", {
    "_edges_present": (DEGRADES_LOUD,
        "DB.S7a — the v5 EDGE-TABLE capability probe on the FLUSH connection, and what makes "
        "'a v4 team degrades byte-identically' (E3) true rather than hoped-for. It must be a PROBE "
        "and not a try/except around the projection itself, and the reason is specific to Postgres: "
        "a statement that errors inside an open transaction ABORTS that transaction, so a "
        "'just try it and catch the missing table' projection would poison the approval group's "
        "transaction and turn a v4 store's every flush into a rollback. Broad for `_apply`'s reason "
        "one entry down — psycopg is an optional extra whose error classes cannot be named at "
        "module scope — and fail-CLOSED, because unknown is not permission. LOUD: a real v4 store "
        "answers NULL without raising and never lands here, so this handler firing means a v5 store "
        "silently stopped projecting; `note_degraded('memory-edges', SCHEMA)` names the drift and "
        "the fix. NOTE the memoizing `setattr` below it carries NO handler on purpose — psycopg3's "
        "Connection has no `__slots__` (checked against the live driver), so guarding it would hide "
        "a genuinely novel connection object behind a silent per-entry re-probe."),
    "_apply_approval_group._apply": (DEGRADES_LOUD,
        "The per-entry DB failure handler, and the reason `_read_remote` can now propagate safely. "
        "A statement (or the CAS-miss re-read) that fails mid-apply leaves the entry PENDING — no "
        "marker is appended, so the replay still reads it as pending and the next healthy flush "
        "re-applies it idempotently (MS.S5). Loud: `note_degraded('team-flush', UNREACHABLE)`. "
        "Broad because `conn` is a psycopg connection and psycopg is an OPTIONAL extra whose error "
        "class cannot be named at module scope — narrowing it wrong would turn a transient DB blip "
        "into a CRASHED flush, which is worse than the swallow."),
    "_ask_conflict": (DEGRADE_CLEAN,
        "Non-interactive stdin → `read_yes_no` raises → fail-CLOSED to 'defer'. The signal comes "
        "out loudly and by contract: the conflict stays CONFLICTED, is counted in "
        "`SyncResult.deferred`, and `mokata sync` prints 'some conflicts need your decision'. It "
        "never silently picks a winner — deferring is the whole point of the handler. "
        "(DB.S6/R4 renamed it from `_decide_conflict`: it now only ASKS — the state change moved "
        "to the ONE resolver, `MemoryStore.apply_proposal`.)"),
    "_ask_group": (DEGRADE_CLEAN,
        "DB.S7d — `_ask_conflict`'s handler, one approval wider, and identical in kind: "
        "non-interactive stdin → `read_yes_no` raises → fail-CLOSED to 'defer'. Deferring is "
        "LOUDER here than in the single case, not quieter: every member of the approval stays "
        "CONFLICTED and ALL of them are counted in `SyncResult.deferred`, so a group that could "
        "not be asked about reports as N un-decided writes rather than as a clean pass. Broad for "
        "the same reason as `_ask_conflict`: `read_yes_no` raises `EOFError` under unittest and "
        "`OSError` under pytest's captured stdin for the same condition, and a handler that names "
        "one of them silently stops fail-closing under the other runner."),
    "_conflict_resolver": (DEGRADES_LOUD,
        "DB.S6/R4 — building the ONE resolver means building a `MemoryStore`, which composes the "
        "configured backend chain (SQLite, Postgres via an OPTIONAL driver, the vault backend); "
        "its raisable set spans classes this module cannot name without depending on the optional "
        "extras. The fallback resolves NOTHING: every conflict stays conflicted and is counted as "
        "deferred, so `sync` reports 'some conflicts need your decision' rather than a clean pass "
        "over conflicts it silently could not touch. Loud: `note_degraded('sync-conflicts', "
        "UNREACHABLE)`."),
    "_group_transaction": (DEGRADE_CLEAN,
        "DB.S6/I1 — a connection object that HAS a `transaction` attribute but cannot produce a "
        "context manager from it. Broad because `conn` is a third-party driver object (or an "
        "injected double) whose failure classes cannot be named at module scope. Returning None "
        "is the documented degrade and it is not silent in effect: the caller falls back to "
        "per-entry apply and announces any PARTIAL outcome through `FAILURE_PARTIAL_APPLY`."),
    "_mark_group_conflicted": (DEGRADE_CLEAN,
        "DB.S6/I1 — the post-rollback re-read of each member's remote row, used only to make the "
        "conflict prompt richer. Broad because it is the same psycopg surface as the apply. The "
        "fallback keeps whatever remote the outcome already carried; what must NOT be skipped is "
        "the conflict MARKER itself, which is why the handler wraps only the read. Losing the "
        "marker would leave the entry pending and retried forever against a row it cannot win."),
    "sync": (DEGRADE_CLEAN,
        "Floor recovery is best-effort and MUST NOT break sync — but it now PRINTS: `emit(f'floor "
        "recovery skipped: {exc}')`. This is the loud channel `_floor_rows` propagates into, so a "
        "floor that cannot be opened is reported instead of read as 'nothing stranded'. Broad is "
        "honest: `recover` is an injected callable, so its raisables are the caller's, not ours."),
})

_register("flush_liveness.py", {
    "load_state": (DEGRADE_CLEAN,
        "Documented fallback contract: a missing/corrupt liveness file reads as a FRESH state. This "
        "file is pure observability metadata (retry counters) — the backlog itself is read LIVE off "
        "the journal, never from here — and a fresh state means 'retry now', which is the safe "
        "direction. Nothing is hidden: `pending_status` still reports the real pending count."),
    "store_state": (DEGRADE_CLEAN,
        "Best-effort persistence of the same observability metadata, by documented contract ('a "
        "write failure never breaks the flush'). The durable record is the JOURNAL; losing a retry "
        "counter costs at most one extra retry attempt and loses no write."),
    "update_state": (DEGRADE_CLEAN,
        "The locked RMW of that same metadata (MS.S6), same documented contract: any failure "
        "returns the state unpersisted rather than breaking the flush. Worst case is a lost retry "
        "increment — bounded, and it loses no write."),
    "clear_state": (SUPPRESS_OK,
        "Unlinks a stale observability file whose ABSENCE is the desired end state ('no backlog → "
        "no machinery'). A failed unlink costs at most one extra backoff read; nothing is lost and "
        "there is nothing to announce — a notice here would be noise on the DRAINED/happy path."),
    "badge_segment": (SUPPRESS_OK,
        "The statusline runs in a SEPARATE process on a zero-network hot path, on every prompt: it "
        "must never break, never hang and never print (a notice shouted into a rendering context is "
        "not a log). The authoritative surface for this exact failure is `pending_status`, which "
        "doctor/MCP call and which DOES announce it (LOCAL_IO). The badge merely goes quiet."),
})

_register("memory/overlay.py", {
    "JournalOverlay._pending": (SUPPRESS_OK,
        "The remaining broad handler is the PER-ENTRY payload decode, not the journal read (that "
        "one narrowed to OSError + a loud LOCAL_IO notice: an unreadable journal used to switch "
        "read-your-writes OFF in silence, which is the CM.S3 bug wearing the overlay's clothes). "
        "The sole producer of these payloads is `store._durable_write`, which stamps `doc` with "
        "`json.dumps(item.to_doc())` for EVERY op (put/update/delete alike), so a malformed entry "
        "is not reachable from mokata's own write path; skipping one is the only sane answer to a "
        "hand-corrupted line, and the OSError case above is where a real failure now surfaces."),
})

_register("memory/tiered.py", {
    "tiered_recall": (DEGRADES_LOUD,
        "TWO handlers, and the loud one is why this is (ii). (a) `backend.semantic_search` failing "
        "used to drop the SEMANTIC TIER in total silence — recall carried on ranking lexical-only "
        "as if semantic had never been configured. It now announces "
        "`note_degraded('memory-semantic', ...)` and still degrades to the lexical floor. It stays "
        "BROAD honestly: `semantic_search` is an index-backed pgvector call whose raisables span "
        "`psycopg.Error` (an OPTIONAL, lazily imported extra — not nameable at module scope), the "
        "embedder's own errors, and the decode of each stored doc; narrowing to the subset we can "
        "NAME would let a driver error crash every recall. (b) The per-item `graph_scorer` hiccup "
        "is a plain (iv): it contributes 0.0 to an OPTIONAL ranking signal, the item still ranks on "
        "lexical + semantic, no result is lost — only a boost — and a per-item notice would be "
        "noise (the tier is off by default anyway)."),
    "lexical_tier": (DEGRADES_LOUD,
        "DB.S3 — `backend.lexical_search` failing must not take recall down with it, so the tier "
        "falls back to the Jaccard floor it replaced. It ANNOUNCES "
        "`note_degraded('memory-lexical', ...)`: the user asked for FTS-ranked recall and is "
        "getting keyword overlap, which is exactly the silence D5 exists to end. BROAD for the "
        "same honest reason as the semantic handler above it — `lexical_search` spans a psycopg "
        "driver error (an OPTIONAL, lazily imported extra, not nameable at module scope), a "
        "sqlite3 error, and the decode of each stored doc; narrowing to what we CAN name would "
        "turn a swallow into a crash on every recall."),
    "_nominate": (DEGRADES_LOUD,
        "R-1 (DB.S8) — CANDIDATE SELECTION. The ranked `lexical_search` that nominates the "
        "candidate set is the same call `lexical_tier` wraps, so it is broad for the identical "
        "honest reason: it spans a psycopg driver error (an OPTIONAL, lazily imported extra — not "
        "nameable at module scope), a sqlite3 error on a store mid-migration, and the decode of "
        "each stored doc. What is DIFFERENT here, and why it is (ii) rather than (iv), is that "
        "there is a genuinely correct fallback to name: returning None drops recall back to the "
        "pre-R-1 full-set read, which is slower and produces a correct ranking. Silence would be "
        "the bug — a failed nomination and a query that matched nothing both yield a short result, "
        "and without the notice they are indistinguishable, which is the exact ambiguity D5 "
        "exists to end. It announces `note_degraded('memory-candidates', ...)` once."),
    "_expansion_tier": (DEGRADES_LOUD,
        "DB.S7b (K1) — the ≤2-hop edge expansion. A failed traversal must not take a recall down "
        "with it: the direct matches are already ranked correctly and that IS the pre-DB.S7b "
        "answer, so the fallback is right. The SILENCE would have been the bug, and specifically "
        "so here — with no notice, `the walk failed` is indistinguishable from `this store has no "
        "edges`, and the second is the normal case. A user whose expansion is quietly broken would "
        "see a perfectly plausible recall forever. It announces "
        "`note_degraded('memory-expansion', ...)` and falls back to direct-match ranking. BROAD "
        "for the identical reason as the two handlers above: `expand_from` spans a psycopg driver "
        "error (an OPTIONAL, lazily imported extra — not nameable at module scope), a sqlite3 "
        "error on a store mid-migration, and any third-party adapter's own classes."),
})


# ---------------------------------------------------------------- DB.S4 · the embeddings tier
# Eight handlers arrived with DB.S4 (pgvector wired + the consented embeddings extra). Every one
# of them guards a boundary with an OPTIONAL third-party package on the far side — model2vec,
# huggingface_hub, psycopg, pip — which is precisely the shape that cannot be narrowed: the
# classes live in packages mokata refuses to import at module scope, so an `except` naming them
# would either force the dependency or miss the one class that actually fires.
_register("memory/embed.py", {
    "cached_model_dir": (SUPPRESS_OK,
        "0.0.26 cut — a per-file cache LOOKUP in an optional extra's error tree; any fault reads "
        "\"not cached\" and the caller fetches (or says it is offline), never a wrong model."),
    "_hub_fetch": (DEGRADES_LOUD,
        "0.0.29 C1 re-verify — the ONE network call for the semantic model (reached only with fetch "
        "consent): the hub's error tree is optional-extra territory, so any fault is re-raised as "
        "`ModelUnavailable` with its cause, which setup's row and the IDE's Meaning pane both show "
        "with the fix. Nothing is swallowed."),
    "_load_model2vec": (DEGRADE_CLEAN,
        "The blessed extra's model load. BROAD by necessity — the raisables span huggingface_hub's "
        "error tree, `requests`' transport errors, `safetensors`, and plain OSError on a corrupt "
        "cache, all from an OPTIONAL extra unnameable at module scope. Re-raised as the ONE class "
        "callers catch (`ModelUnavailable`), so nothing is swallowed here; the DEGRADE and its "
        "notice happen one level up in `detect_embedder`, which is where the caller can tell an "
        "absent extra (the zero-dep default, no notice) from an installed-but-broken one (a real "
        "degrade, `note_degraded('memory-embedder')` with the fix)."),
    "embedder_identity": (DEGRADE_CLEAN,
        "Probing an unknown callable's output dimension. The seam accepts ANY `text -> "
        "list[float]`, so this calls CALLER code whose raisables are unknowable by construction. "
        "Fails CLOSED: dim `0`, which `verify_stamp` reads as a mismatch — an embedder mokata "
        "cannot identify is refused onto an index rather than waved through. No notice, because "
        "the refusal itself is the loud part and it carries the named finding."),
    "measure_noise_floor": (DEGRADES_LOUD,
        "DB.S8f — probing an unknown callable's UNRELATED-PAIR COSINE, the number the semantic "
        "tier's weight is derived from (K2). Broad for `embedder_identity`'s reason and no other: "
        "the seam accepts ANY `text -> list[float]`, so this calls CALLER code whose raisables span "
        "a hosted provider's transport errors, an optional extra's own tree, and plain TypeError "
        "from a callable that does not take a string. Fails CLOSED at "
        "`UNCHARACTERIZED_NOISE_FLOOR` (1.0) — the ranking principle is not waived for a signal we "
        "failed to measure — which collapses the tier's weight to its budget share. That is a real "
        "degrade and it used to be silent, so it now carries "
        "`note_degraded('memory-embedder-noise')`: a tier ranking on almost nothing must not look "
        "like a tier that is simply quiet."),
})

_register("memory/vector.py", {
    "PgVectorBackend.read_stamp": (DEGRADE_CLEAN,
        "Reading the index's embedder stamp. Three failures — no stamp TABLE (a pre-DB.S4 "
        "provision), a table this DML-only role may not read, a row that is not the (embedder, "
        "dim) pair — and one honest answer: none is a stamp, so all read as UNSTAMPED, which is "
        "the documented pre-DB.S4 behaviour. Deliberately permissive rather than fail-closed: an "
        "unreadable stamp is indistinguishable from an index provisioned before stamps existed, "
        "and refusing every such index would take the semantic tier away from the users who opted "
        "in earliest. The case the binding EXISTS for — a readable stamp that disagrees — still "
        "refuses loudly (`verify_stamp` → `EmbedderStampMismatch` → a named finding naming the "
        "re-embed migration). BROAD because the raiser is the optional psycopg driver's tree."),
})

# ------------------------------------------------------- M-4/R5: the injected SUMMARY DRAFTER seam
_register("memory/consolidation.py", {
    "_draft_summary": (DEGRADES_LOUD,
        "M-4/R5's INJECTED SUMMARY DRAFTER (D9: the harness agent, never an in-process LLM). Broad "
        "by construction — the seam calls FOREIGN caller code (a harness callback that may reach a "
        "subprocess, a socket, or a timeout), so its raisables are unknowable at module scope, the "
        "`embedder_identity` situation exactly. It must not raise: a drafted summary is a nicety, "
        "the consolidation pass is not, and a dead drafter may not take the merge/prune/archive "
        "proposals riding beside it down with it. LOUD rather than clean because the fallback is "
        "VISUALLY INDISTINGUISHABLE from success — the placeholder line reads like a summary, so a "
        "human at the gate would otherwise approve mechanical text believing the turns had been "
        "read. `note_degraded('memory-summary-drafter', PROVIDER)` names the fallback in those "
        "terms — PROVIDER and not ENGINE because the engine loaded fine and a reinstall fixes "
        "nothing; what failed is caller code across a seam. "
        "Only MALFUNCTIONS speak: no drafter is the documented default (a notice on every default "
        "install is noise — the embed.py lesson) and a None return is an explicit decline, which is "
        "an answer, not a fault."),
})

_register("memory/tier_report.py", {
    "_semantic_engine": (DEGRADE_CLEAN,
        "Resolving which embedder doctor should REPORT. Renders `unknown` on any failure. doctor "
        "is the command you run WHEN things are broken, so a duck-typed or half-written surface "
        "must yield a word, not a traceback — a diagnostic that crashes on a broken repo is a "
        "diagnostic that is never there when it is needed. `unknown` is itself printed with its "
        "own explanatory note, so the failure is visible in the report rather than silent."),
    "_lexical_engine": (DEGRADE_CLEAN,
        "The same contract for the lexical axis, plus the store TEARDOWN. Opening the store the "
        "way a recall would is what makes the answer live rather than a guess from config; any "
        "failure to do so is reported as `unknown`. The inner close() handler is teardown of a "
        "read-only diagnostic — nothing to degrade to, nothing a user could act on."),
    "_memory_tool": (DEGRADE_CLEAN,
        "Reading the resolved `memory_store` tool, only to decide whether an unset embedder "
        "setting should be reported as `auto` (an opted-in pgvector store implies it). None on "
        "failure means 'don't infer', which is the conservative half of a purely informational "
        "line — never a finding, never an input to doctor's exit code."),
})

_register("extras_install.py", {
    "install_extras": (DEGRADE_CLEAN,
        "The consent-install VERIFY step. `verify` is a CALLER-supplied probe that imports an "
        "OPTIONAL third-party package and may load a model, so its raisables belong to packages "
        "mokata cannot import at module scope to name. A failed probe means 'not usable' — which "
        "IS the answer the caller needs — so it becomes `ok=False` plus a message, and the caller "
        "stays on its fallback tier. Reported to the user (`note: <extra> is not active — "
        "<message>`), never silent. The pip subprocess itself is NOT in this sweep: it catches the "
        "narrow, named `TimeoutExpired` / `(OSError, ValueError)`."),
})

_register("adoption_modes.py", {
    "wire_mode": (DEGRADE_CLEAN,
        "0.0.26 L1 — the mode's detect-and-wire step (embedder + model warm-up for memory|full; "
        "code-review-graph pin + TS parser for full), the SAME contract as `onboarding.run_wizard` "
        "below. It runs AFTER `init_repo`/`setup_harness` has written and validated the manifest, "
        "so a failure here must not undo a setup that has succeeded. Never silent: it prints "
        "'note: the dependency step was skipped (<Class>: <msg>); mokata's built-in floors are "
        "active' AND records the same string on `ModeWiringResult.notes`, which makes the result "
        "incomplete. TWO broad catches: the outer one (optional-package import probes and a "
        "subprocess-backed graph client, whose raisables are not nameable here) and the model "
        "WARM-UP, whose raisables span huggingface_hub / requests / safetensors from an OPTIONAL "
        "extra — that one becomes a BLOCKED row whose cause `model_fetch_cause` names."),
})

_register("onboarding.py", {
    "run_wizard": (DEGRADE_CLEAN,
        "DB.S4's post-setup embeddings OFFER. Guards an optional, additive step that runs AFTER "
        "the repo is already wired, so a failure here must not abort a setup that has succeeded — "
        "the user simply stays on the built-in hashing tier, and is TOLD so ('note: the embeddings "
        "offer was skipped …; mokata's built-in hashing tier is active'). BROAD because the far "
        "side is a pip subprocess plus an optional-package import probe."),
})


# ------------------------------------------------------------------ hooks + CLI surfaces + badge
# The hook runtime, the shared cli_commands helpers, and the statusline/progress badge.
#
# Two files LEFT this sweep entirely rather than being registered in it, which is the outcome the
# register exists to encourage: `cli_commands/_common.py` and `cli_commands/sync.py` now hold ZERO
# broad handlers. `_common._backend_projects` stopped swallowing altogether (see below), and the
# rest narrowed to the classes their callees actually raise.

# ------------------------------------------------------- R1.S1a-b: the typed event stream
#
# Every handler here guards a PROJECTION. The canonical record — the audit ledger, the gate's
# own verdict, the tool's own structured status — is already written and already returned by
# the time any of these run, so the worst case is a derived row that is not there. None of them
# can change a verdict, a gate or a fact, and that is why they are silent rather than loud: a
# notice for every one would be noise about something nobody's behaviour depended on.

_register("events/store.py", {
    "emit": (SUPPRESS_OK,
        "the module-level emitter. Losing a derived row costs a query a line and costs no "
        "verdict — the same reading `log_calibration` carries one register over."),
    "EventStore.emit": (SUPPRESS_OK, "the store half of the same emitter, same reading."),
    "EventStore.after_seq": (DEGRADE_CLEAN,
        "the RESUME half of the same read-only surface, with the same DOCUMENTED empty-list "
        "contract: an absent, locked or corrupt store resumes as nothing new. ⚠ The empty list is "
        "SAFE here in the direction that matters — a publisher that reads nothing publishes "
        "nothing and tries again next time; it can never read PAST an event and record a "
        "high-water mark it did not earn, because the mark comes from the rows it actually got."),
    "EventStore.query": (DEGRADE_CLEAN,
        "a read-only surface with a DOCUMENTED empty-list contract: an absent, locked or "
        "corrupt store reads as no events. (i) rather than (iv) because the empty list IS the "
        "signal its readers branch on, and the contract is written in the method's docstring "
        "rather than inferred from the handler."),
    "EventStore.count": (DEGRADE_CLEAN, "the same contract, returning 0."),
    "EventStore.window": (DEGRADE_CLEAN,
        "0.0.27 P12 — the activity timeline's page read, with `query`'s DOCUMENTED contract "
        "('Never raises; an absent store is empty', in its docstring): an absent, locked or "
        "corrupt store pages as no events. A display surface — no verdict, gate or publish "
        "high-water mark is derived from it (the publisher reads `after_seq` + `max_seq`)."),
    "EventStore.count_for": (DEGRADE_CLEAN,
        "0.0.27 P12 — the timeline's total, the same contract returning 0 (its handler says "
        "'see `query`'). Display only, like `count`."),
    "EventStore.max_seq": (DEGRADE_CLEAN,
        "⭐ THE ONE READER ON THIS SURFACE WHOSE EMPTY ANSWER IS NOT SAFE, which is why it has a "
        "THIRD answer. `after_seq` and `count` above both degrade to nothing-to-see, and the note "
        "on `after_seq` argues that is safe for a publisher — true of the RESUME, and FALSE of "
        "the comparison: CM.S5's review (F7) found that a corrupt `events.db` made *\'nothing to "
        "publish\'* and *\'I cannot see your events\'* render identically on the one surface a "
        "human checks. So this method answers `None` for unreadable and `0` for absent-or-empty, "
        "and the publisher REFUSES on `None` (§7g). (i) rather than (iii) because the None is the "
        "DOCUMENTED contract its caller branches on, not a swallowed failure."),
    "enabled": (SUPPRESS_OK,
        "reading one manifest toggle. ⚠ Doubt resolves to ON, which is the fail-SAFE direction "
        "here and the reason this is not a silent degrade: an unreadable toggle must never "
        "quietly switch an audit surface OFF."),
    "enabled_for_root": (SUPPRESS_OK, "the cached form of the same read, same reading."),
})
_register("govern/ledger.py", {
    "AuditLedger._project": (SUPPRESS_OK,
        "the ledger's own projection into the event stream. It runs OUTSIDE `hold()` and AFTER "
        "the canonical append has been fsynced, so the record a human audits is already on "
        "disk. ⛔ This handler is the thing that makes 'events derive from the ledger' safe to "
        "wire at the append point at all: the projection must never be able to fail the write "
        "it describes."),
})
_register("govern/gate.py", {
    "WriteGate._emit_scan_hits": (SUPPRESS_OK,
        "the seventh event type, emitted from the one place the findings exist. The gate has "
        "ALREADY blocked the write and already logged `secret detected` by the time this runs; "
        "a failure here loses a counts-only row and changes no verdict."),
})
_register("mcp/server.py", {
    "_offloop.handler": (SUPPRESS_OK,
        "0.0.29 lane B round 5 (round-4 verifier M2) — `except BaseException: <drop the receipt>; "
        "ticket.undelivered(); raise`: a request that was cancelled or failed before its response "
        "was written leaves its finished write's result for the next identical call, then "
        "RE-RAISES unchanged. Cleanup-then-re-raise; nothing is swallowed."),
    "_delivering._send_response": (SUPPRESS_OK,
        "0.0.29 lane B round 5 (M2) — the SDK's response write, wrapped: if the write raises, the "
        "request's result was not delivered (`ticket.undelivered()`), and the exception is "
        "RE-RAISED unchanged. Cleanup-then-re-raise."),
    "_emit_tool_call": (SUPPRESS_OK,
        "one derived event per served MCP dispatch. It runs after the tool's outcome is decided "
        "and returns nothing to the caller, so it cannot change what the agent is told. The "
        "wrapper's contract (R2/R3/R6) is that every outcome reaches the caller as a structured "
        "status; an observability row that failed to record is not one of those outcomes."),
})
_register("cli_commands/events.py", {
    "_surface_or_none": (DEGRADE_CLEAN,
        "\"is this a mokata repo?\" asked by returning None. The CLI surface's whole job here is "
        "to print a sentence a human can act on (`run `mokata init` first`) rather than a "
        "traceback, and \"not initialized\" is an ANSWER on this path, not a failure. Broad "
        "because the failure classes span a missing directory, an unreadable manifest and a "
        "malformed one, and the caller's response is the same sentence for all three."),
})
_register("team_events.py", {
    "notify_support": (SUPPRESS_OK,
        "CM.S5 — asking `dsn_inspect` whether LISTEN/NOTIFY can survive this connection shape. "
        "The handler cannot hide a failure, because its answer on doubt is the LOUDEST of the "
        "three: an uninspectable DSN resolves to UNKNOWN, never to `supported`. ⚠ That is the "
        "opposite of `enabled_for_root`'s doubt-resolves-to-ON above, and deliberately: there, "
        "doubt that silenced an audit surface would be the harm; here, doubt that PROMISED "
        "deliverable notifications would be — so each resolves toward the answer that cannot "
        "mislead, which is not the same answer."),
    "SharedEventLog._require_schema": (NARROW_IS_HONEST,
        "CM.S5 review F1 — the pre-v6 refusal. It asks `teamdb._read_schema_version` what schema "
        "the team's store is at, and the REAL exception class is whatever the installed DBAPI "
        "driver raises: psycopg2 and psycopg3 do not share an ancestor this module may import, "
        "and the driver is not even known to be present. ⛔ AND IT CANNOT HIDE A FAILURE — every "
        "arm RAISES `SharedEventsUnavailable` with the remedy named; the handler converts an "
        "unreadable answer into a REFUSAL, never into permission. Unknown is not permission, "
        "which is the same reading `notify_support` above carries."),
    "SharedEventLog.close": (SUPPRESS_OK,
        "closing a connection on the way out. A connection that cannot be closed is already "
        "unusable, and raising here would replace the caller's real outcome — a published batch, "
        "or a refusal it needs to see — with a failure to hang up the phone."),
})
_register("progress_events.py", {
    "subagents_finished": (SUPPRESS_OK,
        "0.0.22 D4 — an unreadable progress log observes no subagent: an independent review is then "
        "credited as INLINE (the D4 ruling), the cautious reading. It never blocks ship."),
})
_register("progress_events.py", {
    "_project_event": (SUPPRESS_OK,
        "R1.S1c — the progress log's own projection into the event stream. It runs at the END of "
        "`append_event`, OUTSIDE the append lock, so the canonical log line is already written "
        "and fsynced by the time this is reached: the same ordering, and the same reason, as "
        "`AuditLedger._project` above. Losing the derived row costs a query a line and costs the "
        "progress log nothing."),
})
_register("execmode/orchestrator.py", {
    "_emit_token_spend": (SUPPRESS_OK,
        "R1.S1c — one TokenSpend row per completed execution, emitted after the run's totals are "
        "final and returning nothing to the caller. The spend itself is already in the run "
        "result and in the savings ledger; this handler can only lose the DERIVED copy. ⚠ Note "
        "it is reached at all only when `actual_total > 0`, so the handler cannot convert a "
        "simulated run into a measured one by failing."),
})
_register("session_bundle.py", {
    "clear_session_state": (DEGRADE_CLEAN,
        "R1.S1a clean resume. The handler is PER KEY and the function RETURNS the keys it really "
        "removed, so a delete that fails leaves that key out of the REPORT rather than out of "
        "sight — and the caller surfaces that list as `GateResult.cleared`. Clearing a user's "
        "in-progress session is the most destructive thing a pull does; a partial clear that "
        "claimed to be total would be the worst answer available here."),
    "_key_exists": (SUPPRESS_OK,
        "an existence PROBE used to build that list. A store that cannot answer 'do you have "
        "this key' yields False, the key is not reported as cleared, and the pull proceeds."),
})


_register("hook_cli.py", {
    "_ide_for_prompt": (DEGRADES_LOUD,
        "0.0.22 E2 — `/mokata:review-window`: a window that will not open is SAID in the turn's context "
        "('mokata ide could not start (…)'), and the command template then falls back to "
        "`mokata ide --no-browser`. Never raised into the human's turn."),
    "_snapshot_before": (SUPPRESS_OK,
        "0.0.22 E2 — the review window's BEFORE snapshot on an allowed write; a fault never touches "
        "the write or the gate verdict already reached."),
    "_snapshot_after": (SUPPRESS_OK,
        "0.0.22 E2 — the AFTER snapshot in the async observability lane, which never fails a tool."),
    "_harvest_main": (SUPPRESS_OK,
        "0.0.22 D6 (H-1c) — Stop / SessionEnd ALWAYS exit 0 and print nothing: exit 2 on Stop would "
        "send Claude back to work. A fault drafts no note and costs nothing else."),
    "_intentions_due": (DEGRADES_LOUD,
        "0.0.23 D15 (PM.S1) — the 'N intentions due' briefing line. A fault must not make a "
        "reminder vanish: it is classed `note_degraded('memory-intentions', LOCAL_IO)` and the "
        "briefing SAYS the check did not run. The outer guard (the second handler) keeps the "
        "notice itself from failing a SessionStart."),
    "_harvest_waiting": (SUPPRESS_OK,
        "0.0.22 D6 — the 'notes are waiting' briefing line is informational; a fault omits it and "
        "the briefing starts as before."),
    "_own_record_refusal": (SUPPRESS_OK,
                            "the own-record lane fails open like every gate-guard lane; the "
                            "hook's floor (DEGRADES_LOUD) is the loud one"),
    "_bash_lane_refusal": (SUPPRESS_OK,
        "0.0.22 D5 — two handlers: the Bash lane FAILS OPEN on a fault (the run-state gates are "
        "fail-open by design, `check_write` is total), and counting a refusal as an in-loop catch "
        "is best-effort — the block stands whether or not it was counted."),
    "_subagent_contract_refusal": (SUPPRESS_OK,
        "0.0.22 D4 (HP.S3) — the subagent contract check FAILS OPEN on any fault: an unreadable "
        "contract is an unpoliced subagent, never a broken tool. Self-protect has already run and "
        "the run-state gates run after it, so a fault here never weakens either."),
    "subagent_start_main": (SUPPRESS_OK,
        "0.0.22 D4 — SubagentStart is context only and cannot block; a fault adds no contract text "
        "and costs the human nothing (always exit 0)."),
    "subagent_stop_main": (DEGRADE_CLEAN,
        "0.0.26 R1 (was 0.0.22 D4 SUPPRESS_OK) — FAIL CLOSED, never a trap: a fault at SubagentStop "
        "sends the subagent back ONCE with the crash named in the block reason; on Claude Code's "
        "`stop_hook_active` re-entry it is let go with a systemMessage the human sees."),
    "_model_tier_lane": (SUPPRESS_OK,
        "0.0.26 R6 — fail OPEN on a fault: the tier lane is a methodology check on a spawn; a "
        "crash in it must never break the user's Agent call. Its refusals are explicit returns."),
    "stop_gate_main": (DEGRADE_CLEAN,
        "0.0.26 R1 — FAIL CLOSED, never a trap: any fault in the Stop evidence gate blocks the stop "
        "once with the crash named; on `stop_hook_active` re-entry the stop is let through with a "
        "systemMessage saying it is UNVERIFIED and to run `mokata doctor`."),
})
_register("hook_cli.py", {
    # 0.0.30 C (ST-10) — the secret guard's broad handlers (`secret_verdict` and
    # `_run_bounded._run` catch `(Exception, KeyboardInterrupt)`, which the sweep does not count). Each turns an exception into a VERDICT the
    # harness is shown (ask or block by permission mode, a fixed code + the class name), never into
    # an allow and never into silence: the D5 headline site, finished.
    "_secret_verdict": (DEGRADE_CLEAN,
        "0.0.30 C — two inner degrades, each said: the recorded false positives cannot be read → scan "
        "with NONE of them (stricter) and a fixed notice; findings whose report cannot be rendered → "
        "still BLOCK with a fixed message naming the count."),
    "_render_secret": (SUPPRESS_OK,
        "0.0.30 C — the `hooks-down` marker is the extra; the verdict rendered right after it is the "
        "answer. A marker that cannot be written must not change a block or an ask."),
    "_bounded._run": (SUPPRESS_OK,
        "`_read_stdin_bounded._reader`'s sibling, added for OSS issue #43 to bound the hook's own "
        "WORK the way that one bounds its stdin. Broad for the same reason and with the same "
        "answer: this thread's whole contract is to produce a result or not, and 'not' is already "
        "a first-class outcome the caller handles (over budget looks identical to failed, "
        "deliberately — see `_bounded`'s docstring). It is NOT a place a real failure hides: the "
        "only work passed to it is `_build_injection_for`, whose own body is `build_injection`, "
        "which ALREADY has the registered SUPPRESS-OK arm covering exactly these raisables and "
        "already returns an empty pack rather than raising. So this catch is the belt behind that "
        "brace — it exists so a thread cannot die with a traceback on stderr during the human's "
        "turn, and announcing here would double-announce a degrade that arm already decided to "
        "keep quiet (see the `user_prompt_submit_main` entry for why per-turn silence is right)."),
    # `secret_guard_main` is NOT registered because it is no longer BROAD — THE headline D5 site
    # left this sweep instead of being justified in it. A broken `govern` import meant every
    # Write/Edit/Bash proceeded UNSCANNED FOR SECRETS, forever, with zero output: a security control
    # silently disabled while the user believed they were protected. It now catches ImportError
    # ALONE (a real bug in `govern` surfaces instead of hiding inside the security no-op), exit 0
    # stays (a hook may never wedge a session), and it emits `note_degraded('secret-guard',
    # FAILURE_ENGINE)`. Asserted by test_hook_secret_guard.TestAnUnimportableEngineDegradesLOUDLY.
    "gate_guard_main": (DEGRADES_LOUD,
        "The fail-open FLOOR. The broad catch and the `return 0` are both CORRECT and both stay — a "
        "floor that only catches the failures we predicted is not a floor, and a gate that wedges "
        "the editor gets uninstalled (an uninstalled gate enforces nothing). But every EXPECTED "
        "case (no file target, not a mokata repo, an unparseable envelope) already returns 0 "
        "explicitly ABOVE, so reaching here is always something genuinely unexpected — and a gate "
        "persistently failing open enforces NOTHING while the badge says governance is on. "
        "`note_degraded('gate-guard', FAILURE_ENGINE)`: it still allows the write, it just says so."),
    "_plugin_route_line": (SUPPRESS_OK,
        "0.0.26 L8 — the plugin route's first-session hint + the hooks-firing stamp for doctor. "
        "Both are observability; a fault omits the line and the briefing starts as before."),
    "_record_plugin_root": (SUPPRESS_OK,
        "A best-effort CACHE of a hint. Nothing degrades when it fails — `/mokata:init` re-derives "
        "the plugin root — so there is no fallback to announce, and a notice would be noise on a "
        "SessionStart that is working perfectly."),
    "_mcp_reachability_warning": (SUPPRESS_OK,
        "Best-effort ADVISORY about a DIFFERENT failure. A failure here loses only the advisory; no "
        "capability of mokata's degrades. SessionStart is async/observability and must never block "
        "or slow the session, so 'any doubt → say nothing' is the documented contract."),
    "session_start_main": (DEGRADE_CLEAN,
        "Three handlers, and the signal comes out of the one that matters: a broken config `_emit`s "
        "'mokata: bootstrap skipped (<exc>)' straight into the session context, where the user "
        "reads it. The other two guard best-effort OBSERVABILITY writes to gitignored temp_local/ "
        "(the bootstrap-calibration log, the session snapshot) — if they fail, nothing the user "
        "relies on degrades and the briefing is unaffected."),
    "_mokata_segment": (SUPPRESS_OK,
        "Cosmetic: the statusline badge. Documented contract — '\"\" when mokata isn't initialized "
        "here, the badge is disabled, or the engine is unavailable. Never raises.' The harness "
        "re-runs the statusline on every state change, so a notice from here would be the noisiest "
        "line in mokata, and nothing a user relies on for correctness is lost."),
    "statusline_refused_text": (DEGRADE_CLEAN,
        "0.0.29 D16 — the visible refusal marker's `/doctor` command is spelled for the repo the "
        "statusLine payload names; an unparsable payload falls back to no root, and the marker "
        "still shows (with the plugin-route spelling). Never a blank."),
    "_run_wrapped": (SUPPRESS_OK,
        "Best-effort composition of the USER's OWN pre-existing statusLine command. Documented: any "
        "failure/timeout degrades to '' so mokata's badge still renders and the harness never "
        "blocks. Their command failing is their business, not a mokata degrade."),
})

_register("cli_commands/collab.py", {
    "cmd_session": (DEGRADES_LOUD,
        "`_backend_projects` used to SWALLOW a failed query on the shared Postgres into the same "
        "`None` a LOCAL backend returns, so an unreachable backend printed 'session: 0 project(s) "
        "with bundles on the shared backend' — an unreachable backend rendered as an EMPTY one. It "
        "no longer swallows; this handler catches the propagating driver error and degrades with "
        "the REASON (same shape + rc as the construct-failure handler directly above it)."),
})

_register("cli_commands/memory.py", {
    "cmd_memory": (DEGRADES_LOUD,
        "The worst of the three `_backend_projects` lies: a failed query on the shared backend came "
        "back as the same `None` a LOCAL backend returns, so an unreachable Postgres printed "
        "'memory backend: postgres — local/per-repo (single project: X)' — naming the backend as "
        "shared in the same breath it called it per-repo. It no longer swallows; a query failure "
        "now says so, and only a genuinely local backend reaches the `is None` branch."),
})

_register("cli_commands/rules.py", {
    "_cmd_audit_team": (DEGRADE_CLEAN,
        "The signal is the print: 'audit: shared log unavailable (<exc>)'. This handler was ALREADY "
        "honest — it is the one caller of `_backend_projects` that told the truth, and it started "
        "telling MORE of it for free the moment `_backend_projects` stopped swallowing the driver "
        "error it was written to report."),
    "_audit_surface_or_none": (DEGRADE_CLEAN,
        "The signal comes out of the caller: None → 'mokata is not initialized here — no team "
        "audit. Run `mokata init` first.' NOTE for a follow-up: a CORRUPT manifest also lands here "
        "and renders as 'not initialized', which is imprecise (it IS initialized, just broken). Out "
        "of D5's assigned scope; recorded rather than quietly left."),
})

# progress.py — the statusline badge + the todo/progress surface. EVERY handler here returns a safe
# default for a piece of COSMETIC rendering (a badge segment, a counter, a todo list); none of them
# guards a decision, a write, or a governed read. Two reasons the silence is right rather than
# merely convenient: nothing a user relies on for CORRECTNESS degrades (the badge omits or defaults
# a segment), and the harness re-runs the statusline on EVERY state change — a notice from here
# would be the single noisiest line in mokata, which is how loud notices get ignored.
_register("progress.py", {
    "_badge_state": (SUPPRESS_OK,
        "The brainstorm-restore probe. On failure the badge falls through to the checkpoint-derived "
        "stage below — still TRUE, just less specific."),
    "_user_stage_arc_lines": (SUPPRESS_OK, "Guards `_badge_state` (documented: caller guards); no arc rendered."),
    "_worktree_lines": (SUPPRESS_OK,
        "WT.S4. The run's worktree standing appended to the read-only run-progress block. Both "
        "things it can render are ADDITIVE and cosmetic — a binding LINE and a one-per-run OFFER "
        "that creates nothing — so their absence costs a suggestion, never a capability or a "
        "warning. Broad because the callee spans git-worktree probing + the session registry across "
        "three OSes, and `mokata progress` / the `progress` MCP tool must never die rendering a "
        "footnote."),
    "build_stage_badge": (SUPPRESS_OK, "Guards `_badge_state` + `badge_verbosity`; falls back to no badge / BADGE_FULL."),
    "_wait_segment": (SUPPRESS_OK,
        "Lane F. The awaiting segment composed into the statusline badge. Broad because the callee "
        "reaches the approval store on disk across three OSes, and the rule it must obey is the "
        "one that governs the whole badge: a statusline is re-rendered on every state change, so a "
        "notice from here would be the noisiest line in mokata. Fails to '' — the badge still "
        "renders its mode and stage, and the SAME wait is still loud in the tool result (the "
        "`awaiting` head) and in `mokata doctor`. This is the LEAST authoritative of the three "
        "channels carrying that wait, which is what makes silence here affordable."),
    "active_skill_surface": (SUPPRESS_OK, "Guards `_badge_state`; no skill surface rendered."),
    "build_todo_items": (SUPPRESS_OK, "An unreadable checkpoint → an empty todo list, not a crashed surface."),
    "_logged_user_stage": (SUPPRESS_OK, "An unreadable progress log → None; the checkpoint still derives the stage."),
    "_root_of": (SUPPRESS_OK,
        "The store→repo-root recovery (`tdd_state.root_of_state_dir`) → None, so the surface has no "
        "repo to resolve against and renders the honest no-run view. It cannot render a WRONG run: "
        "the only alternative to a root is no resolution at all."),
    "_shipped_run_ids": (SUPPRESS_OK, "An unreadable progress log → empty set (B-LIFE): NO run reads as shipped, so a run is SHOWN, never wrongly retired — the safe floor for the read-only progress/badge surface."),
    "statusline_enabled": (SUPPRESS_OK, "An unreadable setting → the DEFAULT (True). The badge shows; nothing is lost."),
    "badge_verbosity": (SUPPRESS_OK, "An unreadable setting → the DEFAULT (BADGE_FULL)."),
    "statusline_badge": (SUPPRESS_OK, "An unresolvable run mode → the LOCAL default (the zero-config mode)."),
    "_ledger_tail": (SUPPRESS_OK, "An unreadable ledger tail → []; the badge simply shows no recent activity."),
    "_badge_agents": (SUPPRESS_OK, "An unbuildable lane summary → ''; the badge omits the agents segment."),
    "_develop_counter": (SUPPRESS_OK, "An unbuildable lane summary → ''; the badge omits the develop counter."),
})


# run_resolver.py (RUN-ID-DRIFT) — THE run resolver: every surface's answer to "which run is this?",
# including the statusline badge, the review verdict key and the approval key. The handlers here
# split into two groups, and BOTH are silent for a reason:
#
#   * the COSMETIC readers (badge, binding) — nothing a user relies on for correctness degrades
#     (resolution falls open to the clean/no-run badge), and the harness re-runs the statusline on
#     EVERY state change, so a notice from here would be mokata's noisiest line;
#   * the GATE-FEEDING readers (`resolve_run` and its rungs) — not cosmetic, and that is exactly why
#     silence is correct: their failure value is UNRESOLVED, the STRICTEST outcome there is. A
#     caller that cannot resolve a run BLOCKS with a legible remedy naming `--run`; a swallowed
#     failure can only ever make a gate stricter, never let something through. The remedy line IS
#     the loud half.
#
# The LOUD degrade for the underlying registry / state IO already lives once, at its owner
# (`session_registry`); these are downstream readers of that same state and must not double-announce
# it.
_register("run_resolver.py", {
    "resolve_badge_run": (SUPPRESS_OK,
        "Any resolution error → None (the clean `mokata` badge) — the read-only statusline's safe "
        "floor. The registry IO it reads announces its own failure at its owner."),
    "_is_live": (SUPPRESS_OK,
        "The badge's per-run liveness read (`live_runs`, whose registry IO owns the loud degrade) → "
        "NOT live, so an unreadable registry hides a badge rather than showing an unattributed run. "
        "The safe direction for a display filter that may only ever narrow."),
    "_run_is_shipped": (SUPPRESS_OK,
        "The B-LIFE end-of-run read (delegates to `progress._shipped_run_ids`, which owns the log "
        "read) → NOT shipped; a run that can't be read as finished is SHOWN, never wrongly retired."),
    "read_binding": (SUPPRESS_OK,
        "An unreadable binding file → None, i.e. treated as no binding — resolution falls open to "
        "live-narrowing exactly as if the session were never bound."),
    "bind_session_run": (SUPPRESS_OK,
        "A best-effort convenience WRITE: on failure the binding is simply absent and the badge "
        "resolves via live-narrowing (ii) instead of (i). Nothing a user relies on degrades."),
    "maybe_bind_on_session_start": (SUPPRESS_OK,
        "The SessionStart writer — async/observability, must NEVER block a session. On any failure "
        "no binding is written; the badge falls open to live-narrowing."),
    # REVIEW-FIX.R1 — the verdict-key resolver. Not cosmetic: it feeds the SHIP GATE, and that is
    # exactly why silence is correct here. Its failure value (None) is the STRICTEST outcome — the
    # caller BLOCKS with a legible remedy naming `--run` — so nothing a real failure could hide can
    # pass a gate. The remedy line IS the loud half; a second notice would fire on the read-only
    # statusline path that shares these tiers.
    "resolve_run": (SUPPRESS_OK,
        "THE resolver's own outer guard: any error at any rung → an UNRESOLVED result, never a "
        "raise and never a guess. It feeds the statusline (must exit 0), the gate hook (must never "
        "block a write because a resolver threw) and the ship gate (which then BLOCKS with the "
        "`--run` remedy). Unresolved is the strictest outcome available, so a swallowed failure can "
        "only make a caller stricter; the state/registry IO announces itself at its owner."),
    "_own_run": (SUPPRESS_OK,
        "The OWN rung's identity read (`session.current_run_id`, a uuid mint) → None, i.e. this "
        "process claims no run and the ladder falls through to the inference rungs below. Never a "
        "wrong run, only a less specific one."),
    "_unshipped": (SUPPRESS_OK,
        "The retirement NARROWING's log read (`progress._shipped_run_ids`, which owns the log "
        "read) → narrow NOTHING, so every candidate stays a candidate and resolution goes AMBIGUOUS "
        "rather than narrowing on evidence it could not read. Refusing beats a half-read pick."),
    "_bound_run": (SUPPRESS_OK,
        "The BOUND rung's binding read (checkpoint existence) → None, i.e. treated as no binding, so "
        "the ladder falls through to the rungs below it. Never a wrong run, only a less specific "
        "one — and an unresolvable one refuses rather than guesses."),
})


# --------------------------------------- the SESSION SPINE: bootstrap · worktrees · registry · mode
# The briefing, the worktree manager, the live-session registry, the run mode, the plugin cache and
# the version surface. THREE handlers LEFT this sweep rather than being registered in it, because a
# real failure could pass through them and the user could not have known:
#
#   * `bootstrap._always_on_rule_lines` — the worst of the lot. It swallowed EVERYTHING and returned
#     [], so the project's captured rules & guardrails simply never reached the briefing, and the
#     briefing looked NORMAL: byte-indistinguishable from a project that had captured no rules. The
#     user believed governance was on and it was not. Now narrowed + LOUD (see test_d5_notices).
#   * `bootstrap._render`'s team-health block — `except Exception: pass` deleted the health verdict
#     line AND the work-locally offer, and their ABSENCE is exactly what a healthy LOCAL briefing
#     looks like, so a broken shared DB read as a clean session. It now falls back to an OFFLINE
#     verdict and STILL PRINTS THE LINE (the `degrade.resolve_read_routing` fallback SHAPE).
#   * `worktree.is_changed` — a failed `git status` probe read as UNCHANGED, so `remove(force=False)`
#     DELETED a worktree that may have held uncommitted work and ledgered `ok=True, changed=False`.
#     It now FAILS CLOSED: an unknown status is CHANGED, the worktree is kept, and the audit row
#     says "status probe failed" rather than asserting a cleanliness nobody ever observed.
_register("bootstrap.py", {
    "build_bootstrap": (SUPPRESS_OK,
        "Transient live-session-registry upkeep (`session_registry.touch`), explicitly NOT part of "
        "the briefing: the comment above it pins the contract — 'a registry hiccup must never "
        "affect the bootstrap output/budget'. Nothing the user relies on degrades; `mokata windows` "
        "simply misses one window, and the very next touchpoint re-registers it."),
})

_register("run_mode.py", {
    "_db_checks": (DEGRADE_CLEAN,
        "The signal IS the return value: a probe failure becomes `PreflightCheck('shared-database', "
        "False, 'probe failed: <exc>', fix=<the pooler hint>)`, which renders in the fail-closed "
        "'team mode: NOT READY — activation refused' report. Team mode is never half-activated, and "
        "the refusal names the exception it caught."),
})

_register("session_worktree.py", {
    "create_worktree": (DEGRADE_CLEAN,
        "Two handlers. (1) The `git worktree add` runner: belt-and-braces around a runner whose "
        "contract is never-raise, and the signal comes out anyway — it emits 'git worktree add "
        "failed (<exc>) — nothing created.' and returns `WorktreeCreateResult(created=False, "
        "reason=…)`. (2) `session_registry.touch(scope=…)` AFTER the worktree was created: transient "
        "upkeep of a scope LABEL; the worktree exists and is reported either way."),
    "binding_line": (SUPPRESS_OK,
        "WT.S4. The run↔worktree binding rendered onto the read-only run-progress block. A binding "
        "that cannot be resolved is indistinguishable from no binding — which is what an unbound "
        "run (the common case) looks like — so None is both the safe and the HONEST answer. Broad "
        "because it spans the registry + `repo_identity` path resolution."),
    "emit_run_start_offer_once": (SUPPRESS_OK,
        "WT.S4. The run-start worktree OFFER. It is TEXT that creates nothing, so its absence "
        "costs a suggestion and never a capability — and the failure direction is the SAFE one: no "
        "offer means no worktree, which is exactly the never-automatic posture the offer exists to "
        "protect. Broad because it spans git probing + the registry."),
    "merge_ready_handoff": (SUPPRESS_OK,
        "WT.S4. Ship's merge-ready branch handoff. None is the same answer an UNBOUND run gets, "
        "and an unbound run is defined to produce no handoff prose and no error — so the fallback "
        "lands ship exactly where it landed before WT.S4 rather than breaking the phase. The work "
        "is not lost by the silence: the branch and the worktree are both still on disk."),
})

_register("session_registry.py", {
    "list_sessions": (DEGRADES_LOUD,
        "D5b. The read-only window list. Its docstring ALREADY promised 'an unreadable/locked "
        "registry lists nothing rather than raising into the read-only `mokata windows` path' and "
        "the code did not keep it: the typed handler's own fallback (`store.read`) re-opened the "
        "same file the locked RMW had just failed on, unguarded, so an unreadable (OSError) or torn "
        "(ValueError) registry raised straight out of the degrade path. Broad IS the contract here "
        "— the callers are read-only views (`mokata windows`, the statusline, the MCP read tool) "
        "where an exception wedges the view rather than degrading a feature, and an empty list is "
        "exactly what 'no registry' means. It is a (ii), not a swallow, because it now SPEAKS: "
        "`note_degraded('session-registry', local-io, …)` announces the failure once on stderr and "
        "in doctor, and carries the exception text as the notice's `detail` — so even the "
        "AttributeError this could otherwise hide stops reading as 'no windows open'."),
})

_register("mcp/server.py", {
    "_work": (DEGRADE_CLEAN,
        "MCP-R.D0 · R2 (moved by 0.0.26 O14 from `_serve.wrapper._run`). The dispatch runs each "
        "tool BODY on the call's worker thread and catches ANY uncaught exception so it can reclaim "
        "the outcome into mokata's own voice — a structured `status:\"error\"` + `isError` + "
        "`reason` (the exception TYPE name) + an actionable `hint` (a `LockTimeout` becomes the "
        "retryable `state-busy` answer). Broad IS the contract: the body is an arbitrary tool whose "
        "failure class is not nameable here, and the point is to convert every failure into the "
        "typed vocab instead of letting FastMCP's generic handler speak for mokata. A (i) "
        "DEGRADE_CLEAN: the signal comes out AS the verdict the caller receives. `str(exc)` is "
        "deliberately NOT surfaced (it can carry a DSN/path/arg)."),
    "_join_or_start._run": (DEGRADE_CLEAN,
        "0.0.26 O14. The backstop around `_work`: if even the SHAPING of a result raises (a "
        "`with_remedy`/`_with_tree` defect), the call still completes with mokata's `error` verdict "
        "and its `done` event is set in `finally` — a caller (or a re-call joined to this work) "
        "must never wait on a call that silently died. The verdict IS the signal; nothing is "
        "swallowed."),
    "_register_this_window": (DEGRADES_LOUD,
        "R-MCP. The MCP server self-registers its run in the MS.S2 live-session registry on the "
        "first tool call (and refreshes on every subsequent one) so the gate hook can soundly "
        "disambiguate windows. Broad IS the contract: `session_registry.touch` spans identity "
        "minting, PID/OS probing, and cross-process-locked transient-file IO, and none of that is "
        "worth failing a user's tool call over — registering this window is pure side-effect upkeep "
        "beside the tool the user actually asked for. It is a (ii), not a swallow, because it "
        "SPEAKS: `note_degraded('session-registry', local-io, …)` announces the failure once on "
        "stderr and in doctor and carries the exception text as `detail`; the hook then simply "
        "stays fail-open on ambiguity (its pre-R-MCP behaviour), so nothing is silently promoted."),
})

_register("mcp/tools_spec.py", {
    "_graph_required_emit_refusal": (SUPPRESS_OK,
        "GR.S3 — a best-effort MCP-loop BACKSTOP for the Lens-1 graph.required gate: it reads the "
        "persisted brainstorm's chosen-approach radius and refuses `spec_emit` on a degraded one. It "
        "fails OPEN (returns None → the emit proceeds to the normal gates) because the primary "
        "enforcement is the engine `approve()` gate; a fault reading persisted state must never turn "
        "this redundant guard into a NEW failure mode for a write the user asked for. Broad because "
        "restoring a session spans state IO, JSON parsing, and settings reads."),
    "_prior_art_emit_refusal": (SUPPRESS_OK,
        "GR-PA-WIRE — the MCP-loop enforcement of the prior-art step-ran gate: it reads the durable "
        "`approved_approach` Handoff and refuses `spec_emit` when the chosen approach's prior-art "
        "step never ran. Like its GR.S3 sibling it fails OPEN (returns None → the emit proceeds) on "
        "any read fault, because a fault reading persisted state must never become a NEW failure "
        "mode for a write the user asked for — the gate REFUSES on a positively-read not-run verdict, "
        "never on an inability to read. Broad because loading the Handoff spans state IO + JSON "
        "parsing. (Distinct from the fail-CLOSED verdict itself: a legacy/missing prior_art is a "
        "read that SUCCEEDS and returns not-run → refusal; this handler only catches read FAULTS.)"),
    "_code_anchor_emit_refusal": (SUPPRESS_OK,
        "H-6 S4 WIRE — the MCP-loop enforcement of the code-anchor freshness gate, and the third "
        "member of the family directly above: it reads the durable `approved_approach` Handoff and "
        "refuses `spec_emit` when the chosen approach's prior-art CITATIONS are anchored to code "
        "that has moved. Fails OPEN for the same reason both siblings do — a fault reading "
        "persisted state must never become a NEW failure mode for a write the user asked for, and "
        "that argument is stronger here because this gate is itself a new failure mode (a "
        "deliberate contract change, CHANGELOG 0.0.16). Unlike the prior-art sibling it is ALSO "
        "fail-open on absent EVIDENCE, not just on read faults: no baseline is no opinion (H-6 "
        "decision #6), so there is no not-run-shaped verdict to refuse on. Broad because the frame "
        "spans state IO, JSON parsing, a per-anchor file hash, and (for symbol anchors) an ADOPTED "
        "graph client whose failure classes are a third party's."),
    "_knowledge_layer": (SUPPRESS_OK,
        "H-6 S4 WIRE — builds the adopted code graph for the gate above, the same way "
        "`MemoryStore.from_surface` does (`store.py:267`, itself registered SUPPRESS_OK for this "
        "reason). NO GRAPH IS A VALID ANSWER, not a fault: the overwhelmingly common case is a repo "
        "that has adopted none, and `None` is exactly what the anchor-shape split expects — symbol "
        "anchors then decline. Announcing it would fire on every emit in every un-adopted repo to "
        "report the absence of an optional capability."),
})
_register("cli_commands/spec.py", {
    "_emit_knowledge_layer": (SUPPRESS_OK,
        "H-6 S4 WIRE — the CLI twin of `mcp/tools_spec.py:_knowledge_layer` directly above, "
        "identical reasoning and identical fallback. It is a SEPARATE function rather than a shared "
        "import because the two surfaces already keep their gate plumbing separate (see the "
        "`_prior_art_emit_refusal` / CLI pair); what must be shared is the VERDICT, and that is "
        "`handoff_code_anchor_gate`, which both call."),
})
_register("gate_hook.py", {
    "_pending_emit_proposals": (SUPPRESS_OK,
        "A3 (0.0.19) — the ids of spec emits already awaiting this human, read ONLY to decide "
        "whether the `spec-persisted` refusal names `mokata approve <id>` before it names the "
        "override. It is reached exclusively on the branch that has ALREADY decided to refuse, so "
        "it cannot reach a verdict at all (doc 85 §4: change the message, never the verdict) — a "
        "swallowed failure names no proposals and the block reverts to the exact sentence it "
        "printed before this row, which is a message that was correct for four releases. There is "
        "no fallback to announce, and a `note_degraded` here would fire inside a PreToolUse hook "
        "on a user's blocked edit, which is a notice shouted into a rendering context (the "
        "`badge_segment` reasoning above). Broad because it spans the approval store's IO, its "
        "JSON decode and the lazy import; the store's own reads announce themselves at their "
        "owner."),
})
_register("mcp/consent.py", {
    # RE-ENTRY — the two new reads at the consent boundary. NEITHER can reach a commit: one picks
    # the KEY a proposal is filed under, the other only formats a surfacing line.
    "_approval_run": (SUPPRESS_OK,
        "Resolving WHICH run an approval belongs to. On any fault it falls back to "
        "`session.current_run_id()` — this process's own id, the NARROWEST key there is and exactly "
        "the pre-RE-ENTRY behaviour. So a swallowed failure can only make an approval harder to "
        "redeem (a named refusal the human clears by re-approving), never easier: it cannot widen "
        "who may redeem, cannot skip `_verify`, and cannot reach a commit — consent still requires "
        "an on-disk record a human minted out-of-band. Broad because resolution spans state IO, "
        "JSON parsing, env and the registry read; narrowing it would just re-list those."),
    "_other_pending": (SUPPRESS_OK,
        "The 'other writes already awaiting you' ids for the shared `awaiting_block` head. Purely "
        "ADDITIVE surfacing over `approval.pending`: on any fault it names no others, which is the "
        "pre-RE-ENTRY result — the proposal, its id and both commands out are unaffected. A "
        "surfacing read must never be able to fail the propose it is decorating (the same "
        "discipline as the `awaiting` reporters). The store IO announces itself at its owner."),
})
# 0.0.30 TR-1 (J5): `mcp/tools_approve.py` is DELETED — its two entries went with it.
_register("human_acts.py", {
    "passphrase_check": (SUPPRESS_OK,
        "0.0.30 TR-1. THE check every human act and the IDE's masked field call; its contract is "
        "`never raises`. Broad IS the contract because the failure mode must FAIL CLOSED: any fault "
        "(an unreadable record, a scrypt refusal, a lock that will not open) answers NO — `ok=False` "
        "with the reason naming the exception class — so a broken check can only refuse a human act, "
        "never let one through. Not silent: the reason is shown to the person who typed."),
    "require_person": (SUPPRESS_OK,
        "0.0.30 TR-1. Cosmetic: the desktop notification that a passphrase prompt is waiting "
        "(`notify.announce_prompt`, which has its own rate limit and degrade notices). A failed "
        "notification must never block or decide the act; the prompt itself is still shown."),
    "_ledger": (SUPPRESS_OK,
        "0.0.30 TR-1. Opening the repo's audit ledger to record a passphrase set / wrong answer. No "
        "ledger is no ledger ROW, never a failed or a granted act: the passphrase record (the "
        "control) is written either way, and the act's own outcome does not depend on the row."),
    "_wrong": (SUPPRESS_OK,
        "0.0.30 TR-1. After a wrong answer the COUNT and the lock are written first (the control); "
        "the two handlers guard only the ledger row and the desktop notification after it. "
        "Neither can unlock or approve anything; swallowing them keeps a broken notifier from "
        "turning a wrong answer into a crash at the prompt."),
    "agent_origin": (SUPPRESS_OK,
        "0.0.30 TR-1. WORDING ONLY: the process-ancestry walk that adds 'this looks like an agent's "
        "shell' to a prompt. It never grants and never refuses (B rule); a failed walk is simply no "
        "note — the passphrase is the property."),
    "_cli_flags": (SUPPRESS_OK,
        "0.0.30 TR-1 round 2 (M2). Deriving mokata's value-taking flags from `cli.build_parser` for "
        "lane 0. A parser that cannot be built leaves both sets EMPTY, and `_mokata_act` then reads "
        "every flag BOTH ways (value-taking and not) — strictly more refusing, never less."),
    "_deny_path": (SUPPRESS_OK,
        "0.0.30 TR-1 round 2 (D19 a). No account home: the Read deny rule falls back to the file's "
        "absolute spelling, which names the same file. Friction, not the property."),
    "names_the_secret": (SUPPRESS_OK,
        "0.0.30 TR-1 round 3 (D20). No account home resolvable: the file-name check that ran just "
        "before still refuses a command naming the record; only the normalised path forms are lost."),
    "_secret_names": (SUPPRESS_OK,
        "0.0.30 TR-1 round 2 (D19 a). No account home resolvable: lane 0 still looks for the "
        "passphrase file's NAME in every command; only the directory spellings are lost."),
})
_register("hook_cli.py", {
    "_human_act_refusal": (DEGRADES_LOUD,
        "0.0.30 TR-1 lane 0. Fails OPEN by design — the human act itself still needs the person's "
        "passphrase, so this lane is friction, not the property — and LOUDLY: "
        "`note_degraded('gate-guard human-act lane', …)` names that the command was not checked."),
    "_own_record_paths": (SUPPRESS_OK,
        "0.0.30 TR-1. Assembling the own-record guard's set piece by piece (ledger path, passphrase "
        "path, the project env's bin dirs): a piece that cannot be resolved is LEFT OUT so the rest "
        "still guard — the run record and the manifest are always in the set. The whole guard is "
        "fail-open by the lane's own contract (`_own_record_refusal`)."),
    "_manifest_of": (SUPPRESS_OK,
        "0.0.30 TR-1. Reading the manifest only to find `settings.python` for the project env; an "
        "unreadable manifest means the env is resolved without it (the same resolver the test "
        "runner uses). It decides nothing about the manifest itself."),
})

_register("_updater.py", {
    "main": (DEGRADES_LOUD,
        "The detached updater's last line of defence: whatever crashed it is written to the result "
        "file as 'the updater crashed: <type>: <message>' with the command to run by hand, and the "
        "next `mokata` / IDE start prints it. It runs with no console, so this file IS its voice."),
})

_register("update.py", {
    "fetch_releases": (DEGRADE_CLEAN,
        "The signal is the returned ReleaseFeed(ok=False, error=<type: message>), which `mokata "
        "update` prints as 'could not reach the release feed (offline, or blocked) — <error>' and "
        "`version --check` as 'couldn't check for updates'. A blocked/failed opt-in egress is the "
        "DOCUMENTED offline path (the one outbound call in mokata), said to the user's face."),
})

_register("version.py", {
    "detect_install_method": (SUPPRESS_OK,
        "Guards `plugin_cache.read_plugin_root`, whose own docstring promises None rather than an "
        "exception ('or None if absent/unreadable/empty') — a promise it keeps by narrowing to "
        "(OSError, UnicodeDecodeError). There is no honest class to name for a callee that cannot "
        "raise, and `install_method` is a cosmetic label on the `mokata version` line."),
})

_register("harness_setup.py", {
    "_write_json": (SUPPRESS_OK,
        "The BaseException cleanup-then-re-raise, and the reason BaseException is CORRECT here: a "
        "KeyboardInterrupt landing mid-write must ALSO delete the temp file, and `except Exception` "
        "would miss exactly that. It swallows nothing — it unlinks the temp file and `raise`s."),
})

# ------------------------------------------------------------ the MEMORY store: identity · access
# The remaining handlers in the store are of two kinds, and neither can hide a real failure from the
# user. The ACCESS checks are fail-CLOSED guards around a policy that is itself fail-closed and
# never raises; the NEVER-RAISE guards wrap callees whose own docstrings promise they cannot raise
# (`run_mode.read_mode`, `project.derive_project_id`, `team_audit.actor`, `flush_liveness
# .pending_status`) — there is no narrower class to name for an exception a callee says is
# impossible, and inventing one would be a word no failure ever earns.
#
# The latent bug D5 RECORDED here — `_identity_and_access_for` setting `access = None` on error,
# which turned team-mode enforcement OFF (FAIL-OPEN, the opposite of the "fail-closed" its own
# docstring claimed) — was CLOSED in D5b: the team-mode fallback is now a deny-by-default
# `AccessPolicy` (enforce=True, zero grants). The broad handler registered below is the OTHER one in
# that function (the identity guard), which is unchanged. See test_d5b_fail_closed.py.
# PRE-SIMP (0.0.15) — `_identity_and_access_for` moved store.py -> memory/selection.py (the backend
# build/select/scope/identity extraction); its broad identity guard is re-registered there, verbatim.
_register("memory/selection.py", {
    "_identity_and_access_for": (SUPPRESS_OK,
        "Guards `team_audit.actor()`, whose contract is never-raise. An unresolvable identity is not "
        "a degraded capability — the write path stamps the placeholder author and carries on."),
})
# PRE-SIMP (0.0.15) — the TEAM-mode journal-first write + best-effort flush moved store.py ->
# memory/team_writer.py (the injected team-writer seam); their broad guards ride the TeamWriter
# methods now (store's `_journal_team_write`/`_best_effort_flush` are thin, except-free delegators).
_register("memory/team_writer.py", {
    "TeamWriter._item": (DEGRADE_CLEAN,
        "DB.S6/R3 — parsing one side of a conflict out of a JSON doc written by ANOTHER machine, "
        "possibly by another mokata version. Broad because every way that blob can be wrong (torn "
        "JSON, a non-dict, a missing key, a type the item model rejects) lands here and the answer "
        "to all of them is the same one: this side cannot be shown. It degrades to None, which the "
        "conflict prompt renders honestly as 'theirs: unreadable' rather than inventing a value the "
        "human would resolve against. Narrowing it would let a teammate's malformed row break a "
        "READ path (`detect_issues`), which is the failure this arm exists to prevent."),
    "TeamWriter.journal_write": (SUPPRESS_OK,
        "Two guards, both around never-raise callees: `project.derive_project_id` ('Never raises') "
        "and `team_audit.actor`. The journal entry is written either way — only its `project` label "
        "and `who` attribution fall back, and the WRITE itself is never at risk."),
    "TeamWriter.flush": (DEGRADE_CLEAN,
        "The signal is CM.S4's whole point: a failed flush is COUNTED, not forgotten. The backlog "
        "surfaces as the statusline's `N pending` segment and doctor's 'N approved write(s) "
        "journaled locally and NOT yet flushed to the team DB' — so a swallow here cannot hide a "
        "stranded write; the journal still holds it and the surfaces still say so."),
})
_register("memory/staleness.py", {
    "read_index_epoch": (DEGRADES_LOUD,
        "DB.S7c2 (STALE-REF) — reading the minting store's `index_epoch` to stamp onto a citation. "
        "Broad because every way it can fail says ONE thing to the caller — we could not establish "
        "an epoch — and none of them are nameable at module scope (psycopg is an optional extra). "
        "The MISSING-capability path never reaches the handler: the SQLite floor has no "
        "`index_epoch` at all and is answered by the `hasattr` probe above, silently and correctly, "
        "because STALE-REF was never on there. So arriving HERE means a backend that CLAIMS the "
        "capability could not answer — and that is precisely the case that must not be silent: "
        "citations go out un-stamped, the approve-path check never fires again, and a team that "
        "switched STALE-REF on by moving to Postgres would go on believing it is protecting them. "
        "Nothing downstream would ever attribute a never-firing gate to a driver error weeks "
        "earlier. Degrading to OFF (not raising) is still the right direction — a stamp is "
        "evidence, and evidence that cannot be gathered is absent evidence, never a broken recall. "
        "`note_degraded('stale-ref', SCHEMA)` names the loss and its fix."),
})
_register("memory/store.py", {
    "MemoryStore.overlap_for": (DEGRADES_LOUD,
        "R5 write-time overlap — ADVICE for the approval prompt (update-in-place vs flag). A broken "
        "store read must not block a write the human is about to approve, so it degrades to 'no "
        "overlap check' — LOUDLY, `note_degraded('memory-overlap', …)`, because a silent None reads "
        "as 'nothing overlaps' and would quietly let a near-duplicate land. Broad because the read "
        "spans SQLite, an optional psycopg driver and third-party adapters."),
    "MemoryStore._emit_memory_read": (SUPPRESS_OK,
        "R1.S1c — the MemoryOp row for a COUNTED read, the one event type with no ledger twin "
        "(reads are ungated by design, so nothing else records them). It runs after `_bump_read` "
        "has already updated the in-memory total and persisted it, so a failure here loses the "
        "derived row and leaves the COUNTER — the thing `doctor` and the calibration ratio read "
        "— untouched. The read it describes has already happened and is returned regardless."),
    "MemoryStore._moved_code_anchors": (DEGRADES_LOUD,
        "H-6 S3 — the code-anchor evidence behind the CODE_ANCHOR_STALE arm. It must not take the "
        "OTHER arms down with it (contradiction, near-dup and cross-writer are unaffected by a "
        "failure to hash a file), so it degrades to 'no moved anchors' and `detect_issues` still "
        "answers. LOUD for the reason `_attach_subgraph` directly below is: silence here is "
        "uniquely misleading. This arm is the ONLY thing that would tell a human the code under a "
        "decision moved, and a clean governance view is exactly what they would read as "
        "confirmation that their anchors are current — the reassurance-shaped failure. It "
        "announces `note_degraded('memory-code-anchors', LOCAL_IO)`. Broad because the frame spans "
        "a JSON record read, per-file hashing, and (for symbol anchors) an ADOPTED graph client "
        "whose failure classes are a third-party's and not nameable at module scope."),
    "MemoryStore._attach_subgraph": (DEGRADES_LOUD,
        "DB.S7c1 (K2) — the edge read behind a conflict's subgraph. It must NOT take the conflict "
        "down with it: a CAS conflict is an approved write that has not landed, and dropping it to "
        "protect a piece of context would invert the priority the whole arm exists to set. So it "
        "falls back to `subgraph=None` and the conflict still surfaces. LOUD because the silence "
        "is uniquely misleading here — showing no relations is indistinguishable from an item that "
        "genuinely has none, which is the COMMON case, so a broken read reads to a human as "
        "reassurance right before they overwrite something. It announces "
        "`note_degraded('memory-subgraph', ...)`. BROAD for the same reason as the expansion and "
        "recall handlers: `open_edges` spans a psycopg driver error (an OPTIONAL, lazily imported "
        "extra not nameable at module scope), a sqlite3 error on a store mid-migration, and any "
        "third-party adapter's own classes."),
    "MemoryStore._subgraph_visible": (SUPPRESS_OK,
        "DB.S7c1 — silence is correct and the FALLBACK is the whole point: an unreadable scope set "
        "returns an EMPTY set, not None. None means 'no scope context' and prunes nothing, which "
        "would show every dst id to an identity whose visibility we just failed to establish; the "
        "empty set prunes every item-target edge instead, so the subgraph degrades to code anchors "
        "and discloses nothing. No second notice is owed — the `_attach_subgraph` handler above "
        "already announces a broken store read, and two notices for one failure trains the reader "
        "to skim them."),
    "MemoryStore._team_mode": (SUPPRESS_OK,
        "Guards `run_mode.read_mode`, whose docstring says 'Never raises'. False = LOCAL = the "
        "fail-closed direction (an unknown mode is NEVER team)."),
    "MemoryStore.pending_status": (SUPPRESS_OK,
        "Guards `flush_liveness.pending_status`, which is degrade-clean to None by contract."),
    "MemoryStore.from_surface": (DEGRADE_CLEAN,
        "The knowledge-layer build for the graph RECALL TIER. The signal comes out of the briefing: "
        "the SessionStart 'Capabilities (resolved now)' block renders `code_graph -> UNAVAILABLE (no "
        "provider present)` / `(degraded; preferred … absent)`. Recall keeps its lexical+semantic "
        "tiers — the documented grep floor, which 'silently contributes nothing' by design."),
    "_LazyLiveGraphScorer.__call__": (DEGRADE_CLEAN,
        "The same graph tier, at query time (`make_graph_scorer`), now resolved on the first item "
        "it scores (0.0.26 O12). Same signal (the capability block), same floor: lexical+semantic "
        "always hold."),
    "MemoryStore._can_read_item": (SUPPRESS_OK,
        "Guards `AccessPolicy.can_read` → `roles_for`, which is ITSELF fail-closed and never raises "
        "('deny on doubt' — it catches and returns an empty role set). Deny is the safe direction: "
        "an item you may not see is absent, which is what the policy decided anyway."),
    "MemoryStore._access_denied_edit": (SUPPRESS_OK,
        "Guards `AccessPolicy.can_edit` (itself fail-closed/never-raises). And the deny is LOUD "
        "regardless — the caller returns the 'access denied: …' refusal message to the user."),
    "MemoryStore._can_approve": (SUPPRESS_OK,
        "Guards `AccessPolicy.can_approve` (itself fail-closed/never-raises). Deny-on-doubt, and the "
        "refusal is surfaced by the caller."),
    "MemoryStore.promote_scope": (SUPPRESS_OK,
        "Guards `AccessPolicy.can_promote_scope` (itself fail-closed/never-raises). The refusal is "
        "returned to the user: 'access denied: <who> lacks the promotion-approver role for …'."),
    "MemoryStore._superseded_items": (SUPPRESS_OK,
        "M-1/R9 (S2) — resolves the items a write would RETIRE, purely so the gate prompt can show "
        "whose approved memory is about to be displaced. Silence is correct because the failure "
        "costs a DECORATION, and raising would cost the DECISION: this runs inside `render_write`, "
        "i.e. while building the approval prompt itself, so an unreadable backend or a dangling id "
        "would take out the human's ability to approve anything about that item — a cosmetic defect "
        "escalated into a gate outage. Nothing is suppressed about the WRITE: the item still goes "
        "through the WriteGate, the secret scan and the human gate unchanged, and a missing prior "
        "renders as one fewer provenance line, which is honest (we could not read it, so we do not "
        "claim it). Deliberately no notice — the reader is looking at the prompt right now, and the "
        "absent block IS the signal."),
    "MemoryStore.record_usage": (SUPPRESS_OK,
        "DB.S5 — THE degrade-clean seam for usage telemetry, and the whole reason it is a seam. "
        "This is a WRITE riding a READ, so the failure it must never have is turning a recall into "
        "something that can fail: a failed counter bump is swallowed and reported as False, and "
        "the recall it rode has already produced its answer. Deliberately SILENT (no notice): it "
        "fires on a read-only store, a v3 team schema or a locked file — none of which the user "
        "needs to hear about mid-recall, and none of which makes the returned answer wrong. Broad "
        "by necessity: it spans a psycopg driver error (an OPTIONAL extra, not nameable at module "
        "scope), a sqlite3 error, and any third-party adapter's own classes."),
    "MemoryStore.usage_signals": (DEGRADE_CLEAN,
        "DB.S5 — the READ half of the same telemetry. Returns `{}`, and `{}` is the ZERO signal, "
        "which the fusion scores as 0.0 recency + 0.0 usage — i.e. the PRE-DB.S5 three-term "
        "ranking, which is a correct ranking. The signal is a ranking BOOST, not a result, so "
        "losing it costs an improvement and never a row. No notice on purpose: a notice would be "
        "an announcement that a feature failed to make things better, which is noise. Broad for "
        "the same reason as the writer above."),
})

_register("memory/migrate.py", {
    "migrate_memory": (DEGRADE_CLEAN,
        "Two handlers. (1) The destination CAS-base read: an unreachable destination mid-migration "
        "ABORTS and writes NOTHING, returning `MigrateResult(aborted=True, error=\"destination "
        "'<to>' unreadable: <exc>\")` — the loudest possible answer. (2) `team_audit.actor()`, a "
        "never-raise callee; the placeholder author is used."),
})

# -------------------------------------------------- (iii) the OPTIONAL psycopg driver (lazy import)
# Every handler below guards a call on a psycopg connection object. The real classes are psycopg's
# (`psycopg.OperationalError` & co), and naming them at module scope would mean importing the
# optional `postgres` extra into mokata's dependency-free core — which is the exact bug the lazy
# import exists to prevent. `memory/intelligence.py` shows the honest alternative where it is worth
# it (a lazily-built except tuple that names psycopg's `Error` only when the extra is installed);
# for a teardown `close()` there is nothing to degrade TO and nothing a user could act on, so the
# broad catch stays and says why.
_register("memory/_pg.py", {
    "get_connection": (NARROW_IS_HONEST,
        "Catches ANY psycopg connect failure and RE-RAISES it as the caller's typed `unavailable` "
        "('database unavailable: <exc>') — a `DegradedCapability` carrying the reason. It converts, "
        "it does not swallow; and the class it converts FROM lives in the optional extra."),
    "_is_live": (NARROW_IS_HONEST,
        "A third-party connection's `.closed` property. False → reconnect, the safe direction."),
    "close_quietly": (NARROW_IS_HONEST,
        "Best-effort `close()` on a psycopg connection during teardown — THE one place that "
        "swallow is spelled, now that three call sites need it (`reset_manager`, `adopt`, and the "
        "abandoned probe worker under PROBE-ORPHAN). It carries the reasoning `reset_manager` used "
        "to hold verbatim, and it is registered here rather than there because the entry must "
        "follow the code: `reset_manager`'s own handler is GONE, it delegates. Broad with no "
        "narrow class to name — `conn` is a THIRD-PARTY (psycopg) or injected object whose "
        "`close()` raises classes mokata cannot import without a hard dependency on the optional "
        "extra. Nothing to degrade and nothing to report: the connection is being dropped either "
        "way, and a failed close on a socket nobody will use again is not a fact anyone can act "
        "on."),
    "open_unmanaged": (NARROW_IS_HONEST,
        "PROBE-ORPHAN's private-connection seam, and the EXACT twin of `get_connection` above — "
        "it catches any psycopg connect failure and RE-RAISES it as the caller's typed "
        "`unavailable` ('database unavailable: <exc>'). It converts, it does not swallow. The two "
        "differ ONLY in whether the result is published into `_MANAGER`, never in how they fail, "
        "which is the property that lets a caller swap one for the other without changing its "
        "error handling — pinned at `test_open_unmanaged_fails_exactly_as_get_connection_does`."),
})

_register("memory/backends.py", {
    "PostgresBackend._read_edges_present": (DEGRADES_LOUD,
        "DB.S7a — the v5 EDGE-TABLE capability probe on the shared store, and the exact twin of "
        "`team_journal._edges_present` (registered there with the same reasoning; two call sites, "
        "one contract). Broad because every way it can fail says the same thing to the caller: an "
        "ancient server without `to_regclass`, a psycopg error class that cannot be named at module "
        "scope (optional extra), a dead connection — none of them establish that the table is "
        "there, and unknown is not permission. Fail-CLOSED to False, because projecting into a "
        "table that may not exist would ABORT the caller's Postgres transaction, which is a far "
        "worse outcome than skipping a derived projection. LOUD rather than silent, and this is the "
        "load-bearing half: a genuinely v4 store answers this probe SUCCESSFULLY with NULL and "
        "never reaches the handler, so arriving here means something else went wrong on a store "
        "that may well be v5 — and the consequence (a projection that quietly stops tracking its "
        "docs) is exactly the kind of drift nobody would attribute to the cause. "
        "`note_degraded('memory-edges', SCHEMA)` names it and its fix (`mokata team init`, whose "
        "backfill re-derives the whole projection)."),
    "PostgresBackend.close": (NARROW_IS_HONEST,
        "Teardown `close()` on a psycopg connection — the driver's classes are not nameable without "
        "a hard dependency on the optional extra, and the connection is being dropped either way."),
    "SQLiteBackend.fts5_available": (DEGRADE_CLEAN,
        "DB.S3's FTS5 CAPABILITY PROBE — the handler IS the answer. FTS5 is a compile-time SQLite "
        "option, so 'what does this sqlite3 do when it lacks FTS5' is precisely the question being "
        "asked; `sqlite3.OperationalError` is today's answer but the contract depended on is 'the "
        "CREATE did not work'. False ⇒ the lexical tier is the Jaccard floor, and `tiered.lexical_"
        "tier` announces THAT (`note_degraded('memory-lexical')`) — the loudness lives where the "
        "user-visible capability is lost, not in the probe."),
    "SQLiteBackend._ensure_fts": (DEGRADE_CLEAN,
        "DB.S3 index provisioning (virtual table + sync triggers + backfill). Broad because the "
        "probe already said FTS5 EXISTS, so anything raising here is an environment fault — a "
        "`memory_fts` created with a different shape, a read-only store, a malformed `doc` the "
        "backfill's json_extract rejects. None of it justifies failing a whole store's "
        "construction: False ⇒ the Jaccard floor, which is what the floor is FOR, and the degrade "
        "is announced by `tiered.lexical_tier` on the first recall."),
    "PostgresBackend._read_scope_backfilled": (SUPPRESS_OK,
        "DB.S2b's BACKFILL-STAMP PROBE — a capability probe like `fts5_available` directly above, "
        "and the handler IS the answer. It asks 'has this shared store's scope backfill run?' by "
        "reading `mokata_schema_version.scope_backfilled`; a missing column (a pre-DB.S2b "
        "artifact), a missing table, or any driver fault are all the SAME answer — not proven, so "
        "no. False ⇒ no scope predicate is pushed and `scope.union_read` filters from the item "
        "`doc` instead, which is the pre-DB.S2b read path: the RESULT IS IDENTICAL, only slower. "
        "So nothing a caller relies on can pass through unannounced — there is no degraded answer "
        "to announce, and this is the fail-CLOSED direction (a True on doubt would filter on stale "
        "columns and silently drop another tenant's rows). A genuine connection fault does not "
        "hide here either: the very next real query raises it loudly."),
})

_register("memory/vector.py", {
    "PgVectorBackend.close": (NARROW_IS_HONEST,
        "Teardown `close()` on a psycopg connection (same as PostgresBackend.close)."),
})


# ------------------------------------- the READ-ONLY SURFACES: docs · code graph · views · PR check
# The subsystems whose job is to TELL THE USER SOMETHING. A silent degrade is at its most dangerous
# here, because the output of a disarmed checker is not an error — it is a clean bill of health. Four
# of these (docsync's sweep, the govern view's memory panel, the session diff, the PR check's
# spec-awareness leg) printed the word "OK"/"PASSED"/"0 items"/"no changes" when the thing they were
# meant to read had FAILED to read. Each now carries a `note_degraded()` notice AND marks its own
# result degraded, so an unchecked result can never be read as a checked one.
_register("docsync.py", {
    "_check_symbols": (DEGRADES_LOUD,
        "The code-graph `resolve(sym)` predicate is INJECTED, so its class is the CALLER's (a graph "
        "client, an MCP tool) and is not nameable here — the catch stays broad. What changed is that "
        "the skip is COUNTED: a throwing resolver used to skip every symbol silently and let the doc "
        "be declared FRESH. It now emits `note_degraded('docsync-symbols', ...)` and marks the audit "
        "degraded, so a doc whose symbol check never ran cannot render as 'OK'."),
})

_register("memory/grounding.py", {
    "_check_symbol": (DEGRADE_CLEAN,
        "R5 write grounding asks an ADOPTED graph client (a third-party process) whether a symbol "
        "resolves. A raise is not evidence the symbol is absent, so the citation is ACCEPTED and "
        "the verdict's basis says 'NOT verified — the <graph> could not be asked (<ExcType>)' — the "
        "basis is printed in the approval prompt and the MCP proposal payload. Broad because the "
        "client's failure classes are not nameable at module scope."),
    "evaluate_retire_when": (DEGRADE_CLEAN,
        "R5 `removed:<symbol>` predicate on an adopted graph. A graph hiccup gives the predicate NO "
        "opinion (it does not fire) — the documented contract is that a predicate never fires on "
        "missing evidence, and the learning stays exactly as it was. Broad for the same "
        "third-party-client reason as `_check_symbol`."),
})

_register("knowledge/graph_backend.py", {
    "CodeReviewGraphBackend.index_unbuilt_note": (DEGRADE_CLEAN,
        "0.0.26 O13 (R-a) — starting the ONE background build when a query hit an unbuilt index. A "
        "failure to start is NOT swallowed: it becomes the answer's note ('the index build could "
        "not be started: <msg>'), and the floor answers. Broad because it spans file locking, "
        "process spawn and run-state IO, none of which may break the query."),
    "CodeReviewGraphBackend._answer": (DEGRADE_CLEAN,
        "(0.0.27 P4: the body of `query`, shared with `blast_radius_full`.) "
        "Converts ANY injected-client/subprocess failure into the typed `BackendError` and RAISES "
        "it. It swallows nothing: `KnowledgeLayer._run` catches that BackendError, falls to the grep "
        "floor, and (D5) `make_graph_scorer` now announces the fall. Broad because the client is a "
        "'bring your own tool' boundary — its failure class is the adopted tool's, not mokata's."),
    "CodeReviewGraphBackend.semantic": (DEGRADE_CLEAN,
        "GR.S2 twin of `.query` for the adopted graph's semantic index: converts ANY client/"
        "subprocess failure into the typed `BackendError` and RAISES it — swallows nothing. "
        "`KnowledgeLayer.semantic` catches that BackendError and degrades LOUD (empty result, "
        "degraded=True, note). Broad for the same bring-your-own-tool boundary reason as `.query`."),
    "CodeReviewGraphBackend.resolves": (SUPPRESS_OK,
        "GR.S2 rider — docsync symbol-existence check. A graph hiccup during resolution must NOT "
        "manufacture a false 'stale symbol' finding on a valid doc, so a failure returns True "
        "(assume present) — the conservative, no-false-positive default. The audit's own "
        "AuditDegradation records when the check was disarmed; this catch only guards a single "
        "lookup from turning a transient error into a wrong finding."),
    "CodeReviewGraphBackend.recover": (SUPPRESS_OK,
        "GR.S2(k) one bounded OPERATIONAL recovery attempt (re-probe -> refresh -> re-probe). It "
        "must be TOTAL — any failure means 'did not recover' (False), and `KnowledgeLayer._run` "
        "then degrades LOUD to the AST floor with a `note_degraded` notice. Silence is correct "
        "HERE because the caller announces the degrade; recover() is only the run-state signal."),
})

_register("execmode/review_graph.py", {
    "graph_verify": (SUPPRESS_OK,
        "GR.S2(m) THIN verification slice. Each per-symbol graph lookup is wrapped so ONE symbol's "
        "hiccup skips just that symbol and the bounded verification continues on the rest — it is "
        "NOT the enforcement gate (review's pass/fail is untouched; these are surfaced findings). "
        "The layer already degrades LOUD on a real backend failure inside `_run`; graph_verify's "
        "own `degraded` flag announces a graph-absent verify. So a skipped symbol is not a silent "
        "wrong answer — it is one fewer advisory note on a best-effort pass."),
})

_register("deprecation.py", {
    "warn_deprecated": (SUPPRESS_OK,
        "SIMP.S2 — the broad catch wraps ONLY the best-effort `ledger.record(deprecation_notice)` "
        "AFTER the notice has already printed to stderr (the user has SEEN the deprecation). The "
        "ledger row is a redundant audit trail of a visible event; a failure to write it must not "
        "crash the read hot path (this runs from `build_backend`) nor undo the warn the user "
        "already got. Silence is correct — nothing is hidden that was not already shown."),
    "warn_removed": (SUPPRESS_OK,
        "SIMP.S3 (0.0.18 stage 10) — `warn_deprecated`'s handler verbatim, one notice over, and "
        "for the same reason: the broad catch wraps ONLY the best-effort `ledger.record("
        "removal_notice)` AFTER the removal notice has already printed to stderr. ⚠ Note what "
        "this is NOT: the REFUSAL path (a repo that holds data in a removed channel) raises "
        "`RemovedChannelError` and is never routed through here — this handler only ever guards "
        "the audit row of a notice the user has already seen."),
})

_register("notify.py", {
    "notify": (SUPPRESS_OK,
        "Lane F — THE seam, and the single most load-bearing broad handler added this release. The "
        "module's whole contract is that a notification may never block, delay or fail the wait it "
        "announces: it rides `prompt.read_yes_no` (24 call sites) and `mcp.consent._propose` (20), "
        "and a notifier that could raise would convert every human gate in mokata into something "
        "that can die announcing itself. Broad ON PURPOSE and NOT narrowable — the callee spans "
        "`osascript`/`notify-send`/`afplay` across three OSes, a manifest read, an O_EXCL marker "
        "and a stamp file, and the failure classes of an arbitrary OS binary are not mokata's to "
        "enumerate. Silence is correct at the OUTER edge only: the OS-call failures INSIDE it are "
        "each named through `note_degraded` (`notify` / `notify-windows`), so a notifier that "
        "cannot notify says so once — this handler exists for the residue, not for the known "
        "failures. And nothing is hidden that matters: the wait itself is still loud in the tool "
        "result, on the statusline, and in `mokata doctor`. THIS channel is the redundant one."),
    "load_settings": (SUPPRESS_OK,
        "Lane F — reads three manifest scalars. Documented to degrade to the DOCUMENTED DEFAULTS "
        "(enabled, audio on, widest level) rather than to silence, which is the direction that "
        "matters: an unreadable manifest must not quietly cost a user the opt-OUT behaviour they "
        "never opted out of. Mirrors `progress.statusline_enabled`, whose broad handler makes the "
        "identical trade one setting over. Nothing is hidden — a manifest this cannot parse is "
        "already loud everywhere else in mokata."),
})

_register("knowledge/ts_edges.py", {
    "available": (DEGRADE_CLEAN,
        "0.0.20 stage 05. `[graph-ts]` is an OPTIONAL extra (doc 105 §9/G14), so 'can this process "
        "parse TypeScript' is a QUESTION, and False is its answer rather than a swallowed error. "
        "Broad because a partially-installed extra does not raise ImportError — a wheel built for "
        "another CPython, a grammar whose shared object will not dlopen, and a clean absence all "
        "mean the same thing to a caller: no parse here. ⭐ THE SIGNAL COMES OUT AT `mokata "
        "doctor`, which announces the degraded corpus; the ruling's clause 3 is that the "
        "degradation is announced up front rather than at emit, so this returning False is what "
        "the announcement is derived FROM, not something it hides."),
    "_grammar_for": (DEGRADE_CLEAN,
        "Same probe, same reason, one layer down: it returns the `Language` or None, and None "
        "propagates to `parse_source` returning None. ⛔ A caller must not read that as 'this file "
        "has no edges' — `available()` is the predicate that separates 'the parser is absent' from "
        "'this file did not parse', and a file with genuinely no symbols returns an EMPTY "
        "`FileEdges`, which is a different object. `test_a22.TheAbsentParserIsItsOwnAnswer` grades "
        "all three apart."),
    "parse_source": (DEGRADE_CLEAN,
        "A file that will not parse drops out of the graph rather than crashing the walk — the "
        "SAME contract `ast_backend._parse_file` already carries for Python, where a SyntaxError "
        "yields None and the indexing run continues. ⚠ Consistency with the existing walker is the "
        "justification, and it is a real one: a half-written file mid-edit must not fail an index, "
        "and a TS walker that raised where the Python walker returns None would make the graph's "
        "behaviour depend on which language the broken file happened to be in. Broad because "
        "tree-sitter's failure surface spans a decode error, a grammar load error and the parser "
        "itself."),
})
_register("knowledge/graph_adopt.py", {
    "adopt_graph": (SUPPRESS_OK,
        "GR.S2(j) best-effort semantic PROVISIONING after a successful adopt (operational, not "
        "the pin itself, which already committed through the gate). A failure here — e.g. the "
        "[embeddings] extra isn't installed — is announced with a legible note and leaves the "
        "graph structural-only; it must never fail the adoption that already landed. Silence is "
        "wrong (hence the note); the broad catch keeps a provisioning hiccup from unwinding a "
        "committed manifest write."),
})

# A1 (0.0.19) — THE ONE BOUNDED READ. `mcp_admin.handshake._reader` used to be registered here;
# it is gone from that file because it was EXTRACTED into `bounded_io`, which both stdio clients
# now share. Same handler, one copy, and the classification travelled with it.
_register("bounded_io.py", {
    "read_bounded._pump": (DEGRADE_CLEAN,
        "The bounded reader's thread body. It swallows NOTHING: the exception is CARRIED out in "
        "`BoundedReadResult(READ_ERROR, error=exc)` and every caller turns that into its own loud "
        "failure (`CrgUnavailable` for the CRG transport, a loud `error` HandshakeResult for the "
        "MCP status check). Broad because it runs a caller-supplied read on a stream that can be "
        "torn down mid-read by a process dying underneath it — the class is the OS's, not "
        "mokata's — and because a reader thread that raised UNCAUGHT would print a traceback to "
        "stderr and then look, to the joining thread, exactly like a timeout (§7g)."),
    "BoundedStderrTail._drain": (SUPPRESS_OK,
        "Draining a DOOMED subprocess's stderr for a diagnostic tail. The stream is closed under "
        "this thread every time the peer is killed — that is the NORMAL end of the drain, not a "
        "failure — and there is nothing to tell anyone: the caller is already raising the timeout "
        "that the tail merely decorates. Losing the tail costs a hint on a failure that is being "
        "reported loudly anyway."),
})

_register("knowledge/crg_client.py", {
    "_McpStdioSession.call": (SUPPRESS_OK,
        "0.0.26 O11 — the SAME guard as `_stderr_tail`, around the lazy secrets-scan import that "
        "checks an MCP `isError` text before it is put in the `CrgUnavailable` message. It fails "
        "CLOSED (the detail becomes `(withheld: ...)`) and the error is raised either way, so the "
        "swallow can only cost a hint, never hide the failure or leak the text."),
    "_McpStdioSession._stderr_tail": (SUPPRESS_OK,
        "A1 — guards ONLY the lazy `from ..govern.secrets import scan` used to check the "
        "subprocess's own stderr before it is shown. It fails CLOSED: an unimportable scanner "
        "returns `(withheld: ...)` and the tail is dropped, so the swallow can only ever cost a "
        "diagnostic hint, never leak one. Broad because the failure of a lazy import spans "
        "ImportError and whatever a half-installed package raises on the way up."),
    "CodeReviewGraphClient.health": (SUPPRESS_OK,
        "GR.S2 liveness pre-check — a TOTAL probe that must never raise (like a statusline read). "
        "It answers True/False; a broad failure IS unhealthy (False). Silence is correct HERE "
        "because the CALLER (the keep-functional machinery) is what announces the degrade LOUDLY "
        "and degrades to the AST floor — health() is only the cheap signal, never the enforcement."),
})

# 0.0.26 O13 (`CRG-AUTO-BUILD`) — code-review-graph's index: built by setup, on first use in the
# background, or by `mokata graph build`; its state reported by status/doctor/IDE.
_register("ide/search.py", {
    "_start_background.run": (DEGRADES_LOUD,
        "0.0.26 O13 — the background meaning-index build behind a query on a big repo. A failure "
        "is recorded as the build's state (`failed` + class and message), which the NEXT meaning "
        "query returns as its note and the IDE health panel shows as a BROKEN row with the "
        "rebuild action. A thread's exception would otherwise vanish with the thread."),
})

_register("knowledge/crg_build.py", {
    "_scan_tail": (SUPPRESS_OK,
        "The SAME guard as `crg_client._McpStdioSession._stderr_tail`: the lazy secrets-scan import "
        "that checks a failed build's last output lines before they go into the recorded error. "
        "Fails CLOSED (the tail becomes `(output withheld: ...)`); the failure itself is recorded "
        "and shown either way, so the swallow costs a hint, never the verdict or a leak."),
    "build_now": (SUPPRESS_OK,
        "0.0.26 P37 (R39) — cleanup-then-re-raise: an incremental update that ends by ANY exception "
        "(a Ctrl+C, the job's Cancel — a ControlSignal, hence BaseException) marks its update-attempt "
        "record ended, so the index it began from reads as a usable graph whose update did not "
        "finish, then re-raises unchanged. Nothing is swallowed."),
    "main": (DEGRADES_LOUD,
        "The detached background builder's last line of defence: whatever escapes `run_build` is "
        "RECORDED as a failed build (`last.json`, with the class and message) before the lock is "
        "released — which `mokata status`/`doctor`/the IDE health row and the next query's note all "
        "show, with the rebuild action. Without it a dying worker would leave no verdict and the "
        "repo would read as 'building' until the stale-lock reaper noticed."),
})

_register("ide/lsp.py", {
    "Server._watch_exit": (DEGRADES_LOUD,
        "0.0.29 A (verify-A r3 R3-4; re-classified at verify-A r4 R4-1, which found the round-4 "
        "DEGRADE_CLEAN claim wrong: the inner handler `continue`d for ever, unlogged and unpublished). "
        "Rebuilt at verify-A r5 against the whole matrix. Every handler SAYS the failure with its "
        "exception TYPE in the printed line (`_watch_say`, keyed per kind and per server, so the "
        "give-up and a second server's failure print too). The OS wait failing (anything) falls back "
        "to the poll; the poll retries an OSError at most WATCH_POLL_MISSES times and anything else "
        "not at all; a raising publish is said. The PUBLISH is a `finally` (no BaseException "
        "handler): the end is published exactly once with `exit_unknown` (exit_code None, never our "
        "-9) whatever is in flight, and a BaseException then propagates. Forced row by row: "
        "`test_g_lsp_call_hierarchy.WatcherPublishes` + `GoneOnce`."),
    "_watch_say": (SUPPRESS_OK,
        "0.0.29 A (verify-A r5 R5-1) — the exit watcher's notice is BEST-EFFORT by design: a notice "
        "that raises (a closed stderr under an IDE whose reader went away) must never decide whether "
        "the end is published, so it is dropped here. The failure is not secret: the published end "
        "carries the same type and message in its reason (`exit code unknown: …`), in `status()` "
        "and the `crashed` event. A KeyboardInterrupt is not caught: the watcher's finally "
        "publishes first. Forced: `WatcherPublishes.test_a_raising_notice_*`."),
})

_register("ide/nav.py", {
    "_Symbols._build": (DEGRADES_LOUD,
        "0.0.26 P35 — the ⌘P symbol build records ANY failure as the index's `error` (⌘P then says "
        "`symbols_state: failed` with the reason and the rebuild action, instead of 'loading' for "
        "ever — audit A #4) and RE-RAISES, so the job runner marks the job failed too. Nothing is "
        "swallowed; `Cancelled` is let through untouched by the handler above it."),
})

_register("knowledge/ast_backend.py", {
    "AstBackend._build_index": (SUPPRESS_OK,
        "0.0.26 P35 — cleanup-then-re-raise: a build that was CANCELLED (or died) part-way keeps the "
        "files it already parsed in memory (`_partial`) so the next build resumes instead of "
        "re-parsing from zero (audit A #4), then re-raises unchanged. 0.0.29 E: moved from `_ensure_index` to `_build_index` (single flight: only the owner builds). BaseException because the "
        "job's Cancel is a ControlSignal, which is exactly the case to keep the work for."),
})

_register("knowledge/crg_client.py", {
    "CodeReviewGraphClient.index_ready": (SUPPRESS_OK,
        "A read-only PROBE of the index state (the injected probe, normally a read-only sqlite "
        "open). An unknown state reads as NOT built — the safe direction: the floor answers with a "
        "note naming the graph and the build is (re)considered. It cannot hide a failure of the "
        "graph itself; it only decides whether the graph is asked."),
})

_register("governance_view.py", {
    "build_governance_view": (SUPPRESS_OK,
        "Guards ONLY the `compute_session_diff` block (the memory read beside it is now narrowly "
        "caught and LOUD). The callee is degrade-clean and emits its OWN classed notice for the "
        "failure that matters; this guard exists so a COSMETIC 'since last session' panel cannot "
        "take the whole governance view down. Broad because the callee spans memory + ledger + "
        "snapshot IO, and re-listing its classes here would drift from it."),
})

_register("working_set.py", {
    "working_set": (DEGRADE_CLEAN,
        "0.0.22 D2 (HP.S2) — two handlers around the DERIVED references (checkpoint; approach/spec/"
        "stage reads). A fault leaves those fields None AND sets `readable=False` in the returned "
        "object, so a working set that could not be read is visibly not an empty one (§7g)."),
    "_persisted": (DEGRADE_CLEAN,
        "0.0.22 D2 — the persisted extras' read; returns `({}, False)` and the caller carries the "
        "False out as `readable`, never as 'no files touched'."),
})
_register("live_context.py", {
    "live_context_lines": (SUPPRESS_OK,
        "0.0.22 D2 (HP.S1) — the live repo block's probes (git, test command, instruction files). "
        "Each is one command away for the reader, and the briefing must start: a probe that "
        "fails is omitted, and the block is omitted when nothing is known."),
})
_register("bootstrap.py", {
    "_render": (SUPPRESS_OK,
        "0.0.22 D2 (HP.S1) — the guard around the live repo block inside the briefing render. "
        "Its callee is already total; this keeps an import fault from breaking SessionStart. "
        "The block is a convenience and the first thing dropped under budget by design."),
})
_register("hook_cli.py", {
    "_record_working_set": (SUPPRESS_OK,
        "0.0.22 D2 (HP.S2) — the async PostToolUse lane appending written paths to the bound run's "
        "WorkingSet. It must never fail the tool call it follows; a lost path makes the touched "
        "list shorter, which is a convenience field, not evidence any gate reads."),
})

_register("govern/gate.py", {
    "_user_config_allowed": (SUPPRESS_OK,
        "0.0.22 D5 (HP.S4) — the user-harness-config allowance FAILS CLOSED: any fault reads as "
        "'not allowed', so containment holds and the write is refused with the rule-(c) message."),
})
_register("session_index.py", {
    "_update": (SUPPRESS_OK,
        "0.0.26 P33 — the session index is an OBSERVATION written from hooks that must exit 0; a "
        "row that cannot be written is skipped (the session still runs) and the IDE lists the "
        "session from its snapshots/claims/transcript instead."),
    "claude_process": (DEGRADE_CLEAN,
        "0.0.26 P33 — the Claude process cannot be told: the row records no process and its "
        "liveness falls back to the heartbeat, whose basis the row SAYS ('cannot be checked')."),
    "process_alive": (DEGRADE_CLEAN,
        "0.0.26 P33 — an unreadable process table answers None ('cannot check'), never a guess; "
        "the status then states its heartbeat basis."),
    "label_of": (SUPPRESS_OK,
        "0.0.26 P33 — a secret scan that cannot run stores NO label (WITHHELD) rather than an "
        "unscanned prompt: fails closed."),
    "_predecessor": (DEGRADE_CLEAN,
        "0.0.26 P33 — an unreadable transcript names no predecessor: the resumed session is its "
        "own row (still listed), exactly as before O10's join."),
})
_register("ide/activity.py", {
    "_phase": (DEGRADE_CLEAN,
        "0.0.27 P12 — a run with no readable lifecycle shows `phase: null` on its activity card; "
        "the card itself (state, files, gates, needs-you) is unaffected. The same reading as "
        "`ide/sessions.py:_stages` (0.0.26 P33) over the same `plans.lifecycle` call — one run's "
        "unreadable state must not 500 the whole live panel."),
})
_register("ide/features/usages.py", {
    "routes.usages.make.work": (SUPPRESS_OK,
        "0.0.27 P4 — `except BaseException: w.discard(); raise`: a Find Usages job that fails or is "
        "CANCELLED (a ControlSignal, hence BaseException) removes its half-written spill file and "
        "re-raises unchanged. Cleanup-then-re-raise; nothing is swallowed."),
})
_register("ide/features/activity.py", {
    "routes.live": (DEGRADES_LOUD,
        "0.0.27 P12 — the live panel's read. ActivityRefused / a bad request is a 400, a "
        "MokataError the usual `refused` answer, and anything else is a BUG: the same 500 + "
        "logged traceback (`crashed`) as `ide/server.py:build_app._json.handler`. Never a blank "
        "panel that reads as 'nothing is running'."),
})
_register("ide/features/lsp.py", {
    "graph_edge": (DEGRADE_CLEAN,
        "0.0.27 P24 — the LSP answer's graph edge (callers / blast radius / covering tests). An "
        "edge that cannot be computed sets `edge.note = \"graph unavailable: <type>: <message>\"` "
        "IN the answer the panel shows; the LSP's own result is unaffected and never relabelled."),
})
_register("oslock.py", {
    "_hold": (SUPPRESS_OK,
        "0.0.27 R7 (WIN-LOCK-WAIT) — `except BaseException: prim.close(main); raise`: closes the "
        "lock file's fd when the wait for it fails (LockTimeout, or a Ctrl-C mid-poll) and "
        "RE-RAISES. Cleanup-then-re-raise, nothing swallowed; the turnstile is released and "
        "closed by the enclosing `finally` blocks."),
})
_register("ide/sessions.py", {
    "_lookup": (DEGRADE_CLEAN,
        "0.0.26 P33 — no process table: rows fall back to the heartbeat basis, which they state."),
    "_stages": (DEGRADE_CLEAN,
        "0.0.26 P33 — a run with no readable lifecycle shows no stage on its row; the row itself "
        "and its diff are unaffected."),
})
_register("ide/diffs.py", {
    "_chain": (DEGRADE_CLEAN,
        "0.0.26 P33 — an unreadable claim store makes the session a chain of one: its own diff, "
        "without the resumed predecessor's."),
    "mokata_written": (DEGRADE_CLEAN,
        "0.0.26 P33 (G23) — a file whose mokata origin cannot be read is SHOWN in Live, never "
        "hidden on a guess."),
})
_register("hook_cli.py", {
    "_index_session_start": (SUPPRESS_OK,
        "0.0.26 P33 — SessionStart's index row is observability: the briefing still goes out; "
        "the session is still listed from its snapshots/claims/transcript."),
    "_index_prompt": (SUPPRESS_OK,
        "0.0.26 P33 — UserPromptSubmit must never eat the human's turn; an unlabelled row is "
        "still a row."),
    "_index_turn_or_end": (SUPPRESS_OK,
        "0.0.26 P33 — Stop/SessionEnd are drained observability; a lost end marker leaves the "
        "row's status to its process check / heartbeat, which states its basis."),
})
_register("ide/snapshots.py", {
    "capture": (SUPPRESS_OK,
        "0.0.22 E2 — a snapshot is an OBSERVATION of a write that already met its gates; one that "
        "cannot be taken is skipped and the write it observes is never affected. The review window "
        "then lacks that one point in time, and its live diff (the working tree) still shows it."),
    "capture_before_first_write": (SUPPRESS_OK,
        "0.0.22 E2 — the BEFORE of a session's first write: same as `capture` — never touches the "
        "write; a miss means that file's session diff starts from its first AFTER."),
})
_register("ide/launch.py", {
    "_open": (SUPPRESS_OK,
        "0.0.22 E2 — opening a browser is a convenience: the link is printed (CLI) or put in the "
        "turn's context (/mokata:review-window) either way, so a headless machine loses nothing."),
})
_register("ide/handoff.py", {
    "run_worker": (DEGRADES_LOUD,
        "0.0.26 P37 — the detached worker that finishes a job the closing IDE handed over: ANY "
        "exception is "
        "written to the job's record as `failed` with its class and message, which the next IDE "
        "start shows in Activity and Health with the retry action. The record IS the report. (A "
        "worker KILLED leaves `background` with a dead pid, which the next start reads as failed: "
        "'the background worker stopped without a verdict'.)"),
})
_register("ide/jobs.py", {
    "JobRegistry._run_work": (DEGRADES_LOUD,
        "0.0.26 P32 (IDE-JOBS) — a job's work (a graph view, impact, query, search, an index "
        "build, a health action) that raised: the job ends `failed` with the exception's class and "
        "message — shown in the Activity drawer and the view that asked, and re-raised to a "
        "request still inside its sync window so the route answers it as before (400/409/500). A "
        "bug (not a MokataError) also prints its traceback to stderr. Never a job stuck at "
        "`running`, never a silent success; a graph job's failure also feeds Health (R35)."),
})
_register("ide/server.py", {
    "build_app.health_route": (DEGRADES_LOUD,
        "INT-2a — the always-200 health read. A bug in the checks is the same 500 + logged "
        "traceback (`crashed`) as every core JSON read (`_json.handler` below); a MokataError is "
        "the usual `refused` answer. Never a blank panel that reads as 'all healthy'."),
    "build_app._json.handler": (DEGRADES_LOUD,
        "0.0.22 E2 — a read that fails returns a JSON error the page SHOWS ('could not read: …'), "
        "never a blank view that reads as 'nothing changed' (§7g)."),
    "build_app.quick": (DEGRADES_LOUD,
        "0.0.23 C1 — ⌘P that fails returns a JSON error the dialog SHOWS ('could not search: …'), "
        "never an empty list that reads as 'no match'."),
    "build_app.query": (DEGRADES_LOUD,
        "0.0.23 C1 — a structural question mokata cannot answer here (e.g. the folder is not a "
        "mokata repo) returns a 409 JSON error the references panel shows; never an empty answer."),
    "build_app.caps": (DEGRADES_LOUD,
        "0.0.23 C1 — the status bar's 'graph: …' (and, from C2, 'semantic: …') says "
        "'unavailable (<class>)' when the probe fails, instead of naming a backend it never reached."),
    "build_app.search_text": (DEGRADES_LOUD,
        "0.0.23 C2 — a word/regex search that fails returns a JSON error the search pane shows; "
        "a bad regex is a 400 with its reason. Never an empty result that reads as 'no match'."),
    "build_app.search_meaning": (DEGRADES_LOUD,
        "0.0.23 C2 — a meaning search that fails returns `available: false` with the error the "
        "Meaning pane shows — never word results, never an empty 'nothing found'."),
})
_register("ide/features/tabs.py", {
    "_run_of": (DEGRADES_LOUD,
        "0.0.26 P2 — the restore line's focused run: a sessions read that fails is put in "
        "`live.notes` (the page shows it) and the run is not named — never a silent 'no run'."),
    "_position": (DEGRADES_LOUD,
        "0.0.26 P2 — the run's pipeline position: an unknown/unreadable run answers "
        "`{current: null, note: <why>}` the page shows, never a made-up stage."),
    "_pending": (DEGRADES_LOUD,
        "0.0.26 P2 — approvals waiting on a person: an unreadable approval store is put in "
        "`live.notes` instead of reading as 'nothing waiting'."),
})
_register("ide/search.py", {
    "_load_embedder": (DEGRADES_LOUD,
        "0.0.23 C2 — a local model that will not load is re-raised as `ModelUnavailable`, shown the "
        "same way; nothing is cached, so the next request tries again."),
})
_register("ide/health.py", {
    "_graph_rows": (SUPPRESS_OK,
        "0.0.26 O13 — reading the code-review-graph index state for the health panel's graph row. "
        "Unreadable → the row falls back to the pre-O13 graph row (backend + index age + any "
        "degrade the IDE saw), which is still shown; a panel must never break on a status read."),
    "_doctor_rows": (DEGRADES_LOUD,
        "0.0.25 — `mokata doctor`'s checks could not run: the panel shows a `broken` row naming the "
        "exception and the command to run by hand. Never an empty list that reads as all-clear."),
    "_wiring_rows": (DEGRADES_LOUD,
        "0.0.25 — the cheap wiring-drift check could not run: a `broken` row with the reason and "
        "`mokata doctor --wiring`. Never silence that reads as current wiring."),
})
_register("ide/firstrun.py", {
    "_graph": (SUPPRESS_OK,
        "0.0.26 P39 — reading code-review-graph's index state for the Welcome screen's code-graph "
        "row (the same probe Health's `_graph_rows` makes). Unreadable → the row is decided by "
        "what IS known (installed? set up?) and still names the floor that answers and the fix; "
        "a first-run screen must never break on a status read."),
    "_active": (SUPPRESS_OK,
        "0.0.26 P39 — the job registry's listing, read to say whether an init / meaning build is "
        "already running. No answer reads as 'nothing running', so the Build button is offered "
        "and the gate (`start` re-checks via `consent`) still refuses a duplicate it can see."),
})
_register("ide/plans.py", {
    "team_runs": (DEGRADES_LOUD,
        "0.0.23 C5 — the team store (shared session bundles over the Postgres transport) could not "
        "be listed — no DSN, no driver, a refused connection, any driver error: answered as the "
        "explicit `team-unreachable` state the Plan view shows. Never local runs labelled team."),
    "_team_plan": (DEGRADES_LOUD,
        "0.0.23 C5 — the same, for one run's plan + spec: `team-unreachable` with the reason; the "
        "local plan stays under the Local source and is never substituted."),
})
_register("harvest.py", {
    "build_note": (SUPPRESS_OK,
        "0.0.22 D6 (H-1c) — five handlers, one per optional fact (position, working set, in-loop "
        "catches, subagents, review). A fact that cannot be read is left out of the DRAFT note; "
        "the note is a proposal a person reviews, never a memory, so a thinner draft is honest."),
    "harvest": (DEGRADES_LOUD,
        "0.0.22 D6 — a failed draft emits a `session-harvest` `local-io` notice (this session's "
        "note was not drafted; nothing else is affected) and returns None: a harvest never costs "
        "the human their turn."),
    "decide": (SUPPRESS_OK,
        "0.0.22 D6 — ledgering the decision is best-effort; the decision itself (the gated "
        "`remember`, or the drop) has already been made and recorded on the draft."),
    "_say_degraded": (SUPPRESS_OK,
        "0.0.22 D6 — the degrade notice itself is best-effort; the caller has already decided."),
})
_register("bash_lane.py", {
    "analyze": (SUPPRESS_OK,
        "0.0.22 D5 — a parser fault sees NOTHING (no targets, no unreadable reason), which is the "
        "behaviour before D5: the native-tool lane and SELF-PROTECT are untouched, and the hook's "
        "own fail-open floor holds. A parser that crashes a hook would cost the human the tool."),
})
_register("subagent_contract.py", {
    "start_contract": (DEGRADES_LOUD,
        "0.0.22 D4 (HP.S3) — a failed contract write emits a `subagent-contract` `local-io` notice "
        "naming the consequence (this subagent runs unpoliced) and the fix. Not recording a "
        "contract is the behaviour before this stage, never a blocked subagent."),
    "read_contract": (SUPPRESS_OK,
        "0.0.22 D4 — an unreadable contract reads as 'no contract': that subagent is unpoliced, which "
        "is what it was before D4. The run-state gates still decide its writes independently."),
    "ledger_unhonored": (SUPPRESS_OK,
        "0.0.22 D4 — ledgering a refusal is best-effort: the refusal itself has already been made "
        "(the block stands, or the subagent was let go) whether or not it is counted."),
    "_record_finished": (DEGRADES_LOUD,
        "0.0.22 D4 (H-3) — a failed `subagent_finished` append emits a `subagent-contract` notice: "
        "the run cannot count this subagent, so an independent review may show as 'claimed'."),
    "_say_degraded": (SUPPRESS_OK,
        "0.0.22 D4 — the degrade notice itself is best-effort; the caller has already decided."),
    "_record_usage": (DEGRADES_LOUD,
        "0.0.26 R6 — a failed usage write emits a `subagent-contract` local-io notice naming the "
        "consequence (the run's per-subagent model/token record is missing this subagent)."),
})
_register("stop_gate.py", {
    "_ledger": (SUPPRESS_OK,
        "0.0.26 R1 — ledgering a released stop is best-effort: the release has already been decided "
        "and the human has already been TOLD (the `systemMessage` names what is unverified)."),
    "block_or_release": (DEGRADE_CLEAN,
        "0.0.26 R1 — two handlers. An unwritable block counter falls back to Claude Code's own "
        "`stop_hook_active` one-shot (block once, then release LOUDLY with a systemMessage) — still "
        "fail-closed, never a trap; the in-loop `gate_block` progress event is a best-effort "
        "observability append beside a block the model already receives with its reason."),
    "decide": (DEGRADE_CLEAN,
        "0.0.26 R1 — FAIL CLOSED: an evidence check that raised (unreadable spec/TDD record, a scan "
        "out of time) BLOCKS the stop, and the block's reason names the exception class and text."),
})
_register("test_runs.py", {
    "read_test_record": (SUPPRESS_OK,
        "0.0.26 R1 — the Stop hook's read of the recorded test evidence never raises: an "
        "unreadable record reads as EMPTY, which the Stop gate then reports as 'no test run is "
        "recorded' and BLOCKS on — the silence here is the fail-closed answer, not a hidden one."),
})
_register("loop_guard.py", {
    "approach_signature": (SUPPRESS_OK,
        "0.0.26 R4 — an unreadable approach fingerprints as 'none'. At trip time that pins the "
        "breaker to 'no approach'; only a READABLE new approach then clears it, so the silence can "
        "never lift a tripped breaker by accident."),
    "ledger": (SUPPRESS_OK,
        "0.0.26 R4 — ledgering a breaker ruling is best-effort: the ruling (the trip, the refused "
        "review round) stands and was already said to the caller whether or not it is counted."),
    "tripped_failures": (SUPPRESS_OK,
        "0.0.26 R4 — the gate-guard's breaker read never raises: an unreadable record trips nothing, "
        "so a broken file can never block a write the breaker did not count (the TDD/scope gates "
        "still decide it). Mirrors `tdd_state.read_tdd_phase`'s fail-open read."),
})
_register("model_tiers.py", {
    "record_spawn": (SUPPRESS_OK,
        "0.0.26 R6 — the ledger row is a COPY of the run record written just above (which raises "
        "on its own failure into the hook's fail-open floor); losing the copy hides nothing."),
    "read_record": (SUPPRESS_OK,
        "0.0.26 R6 — a display read (`mokata progress models`): an unreadable record shows as no "
        "spawns recorded, which is what it is."),
})
_register("reanchor.py", {
    "next_write": (SUPPRESS_OK,
        "0.0.22 verification D-2 — an unreadable working set falls back to judging a NEW "
        "implementation file; the verdict is still the gate's own, so nothing is hidden."),
    "build_reanchor": (SUPPRESS_OK,
        "0.0.22 D2 — the WorkingSet line on the re-anchor block; omitted if it cannot be read, so "
        "the block's run/obligation lines (the part that matters after a compaction) still stand."),
    "position": (SUPPRESS_OK,
        "0.0.22 D1 (CP.S1) — reads this session's run position for the post-compaction re-anchor. "
        "A fault reads as 'no claim', which adds NOTHING to the briefing: the general briefing (the "
        "gate list, the rules) is still injected, and the gates themselves read their state "
        "independently, so a re-anchor that cannot read never weakens enforcement."),
    "write_anchor": (DEGRADES_LOUD,
        "0.0.22 D1 (H-1b) — two handlers: a failed anchor write emits a `compaction-anchor` "
        "`local-io` notice naming the consequence (the re-anchor cannot say whether anything moved) "
        "and the fix; the inner one keeps a failing notice from raising inside PreCompact."),
    "_read_anchor": (SUPPRESS_OK,
        "0.0.22 D1 — an unreadable anchor reads as absent, and the re-anchor then SAYS 'no "
        "pre-compaction anchor was recorded' rather than claiming the round trip held."),
})
_register("hook_cli.py", {
    "pre_compact_main": (SUPPRESS_OK,
        "0.0.22 D1 (H-1b) — the PreCompact hook's floor. It must never cost the human their "
        "compaction; the callee notes a failed write itself, and anything else (an unparseable "
        "envelope) only means the re-anchor says no anchor was recorded."),
})

_register("run_intent.py", {
    "run_claimants": (SUPPRESS_OK,
        "INT-2a (B-F4) — which sessions CLAIM a run. One unreadable claim record is skipped (one "
        "unknown claimant). Fail direction is safe: a missing claimant can only SHRINK the set, "
        "and an empty set keeps today's policing — a fault never widens the unbound-session "
        "exemption."),
    "record_intent": (DEGRADES_LOUD,
        "0.0.22 C1 RUN-REG — a failed intent write means the gate will NOT wait for the run this "
        "session asked for: the pre-stage fail-open, which is safe for the edit but a real loss of "
        "the new guard. It emits a `run-registration` `local-io` notice naming that and the fix, "
        "and never blocks: it runs in UserPromptSubmit / PreToolUse, where a raise eats a turn."),
    "bind_registered": (DEGRADES_LOUD,
        "0.0.22 C1 RUN-REG — a failed bind leaves an open intent waiting (the gate keeps blocking "
        "with its remedy), or, with no intent, today's fail-open. Same `run-registration` notice; "
        "it runs in a PostToolUse hook after the tool already succeeded, so it must not raise."),
    "session_claim": (SUPPRESS_OK,
        "0.0.22 C1 RUN-REG — the READ of this session's claim. Unreadable reads as NO claim, which "
        "is exactly the gate's pre-stage behaviour (the SI.1 fail-open floor, whose own unreadable-"
        "state notice the gate already prints). Blocking on a claim it cannot read would police a "
        "session that may never have asked for a pipeline."),
    "_say_degraded": (SUPPRESS_OK,
        "The notice for the two handlers above. Best-effort by definition: the caller has already "
        "decided, and a failing notice must not turn a degrade into a raise inside a hook."),
})

# 0.0.26 O10 IDE-RESUME-LOSES-RUN — SessionStart(resume|fork) keeps the conversation in its run.
_register("session_resume.py", {
    "on_session_start": (DEGRADES_LOUD,
        "O10 — an unexpected fault while carrying a resumed session's claim leaves the session with "
        "no claim: its writes are not attributed to the run and, with several runs in the repo, "
        "the gate falls open. It emits the `run-registration` notice naming that and never raises "
        "(SessionStart is the async/observability hook). Expected IO faults are narrowed inside."),
})


# 0.0.23 F1 SESSION-BIND-BY-ANCESTOR — the hooks record the Claude session per ancestor pid; the MCP
# server walks its own ancestors to find it. EVERY failure here lands on "no ancestry answer", and
# the caller then resolves through `run_resolver.resolve_run` exactly as before this stage — the
# AMBIGUOUS-and-refuse outcome, the strictest there is. So silence is correct throughout: nothing a
# real failure could hide can let a write through or pick a foreign run (the guards only ever turn
# an answer into NO answer). A notice per tool call would be noise on the hottest MCP path.
# 0.0.26 O12 USER-PROMPT-SUBMIT-6S — the per-prompt graph tier moved OFF the prompt path. The hook
# reads cached verdicts; a detached warmer computes them. Every failure lands on "no verdict", which
# the pack then SAYS ("code-graph ranking not applied / skipped") — the tier is never silently off.
_register("briefing_cache.py", {
    "lookup": (SUPPRESS_OK,
        "0.0.26 O12b — reading the cached briefing answers. Any fault reads as MISSING, and a "
        "missing answer is SAID in the briefing ('being checked in the background')."),
    "start_refresh": (SUPPRESS_OK,
        "0.0.26 O12b — starting the detached refresher after the briefing is emitted. On failure "
        "it returns False and SessionStart does the deferred work (calibration, baseline) itself; "
        "the cached answers stay as they are and keep saying how old they are."),
    "refresh_main": (SUPPRESS_OK,
        "0.0.26 O12b — the detached refresher's floor; no terminal. Its answers stay missing or "
        "stale, which the next briefing SAYS."),
})
_register("knowledge/structure_cache.py", {
    "cached_line": (SUPPRESS_OK,
        "0.0.26 O12 — the SessionStart briefing's cached structure line. Any fault costs the "
        "briefing that one advisory line (it was already fully guarded: `_graph_structure_line`); "
        "the next session retries, and a missing summary is SAID ('being summarised')."),
    "warm_main": (SUPPRESS_OK,
        "0.0.26 O12 — the detached structure refresher's floor; it has no terminal. The cache stays "
        "absent or stale, so the briefing keeps SAYING the summary is pending / refreshing."),
})
_register("memory/graph_anchors.py", {
    "CachedGraphScorer.request_warm": (SUPPRESS_OK,
        "Queueing a lookup / starting the warmer inside a hook that must exit 0. On failure the "
        "token stays without a verdict, so the NEXT turn's pack says again that the graph ranking "
        "was not applied and re-queues it — the gap is announced every turn it exists."),
    "warm": (SUPPRESS_OK,
        "One graph lookup in the background warmer. Any fault is recorded as a FAILED verdict with "
        "its time; the hook then says 'the graph did not answer (`mokata doctor`)' on every turn "
        "that needed it, and retries after RETRY_FAILED_SECS."),
    "warm_main": (SUPPRESS_OK,
        "The detached warmer's floor: it has no terminal and no caller to tell. Its tokens keep no "
        "verdict, so the hook's pack keeps saying the graph ranking was not applied (the signal)."),
})
_register("session_ancestry.py", {
    "system_lookup": (SUPPRESS_OK,
        "Platform probe for the process lookup. Any fault -> None -> no chain -> today's "
        "resolution byte for byte."),
    "ancestors": (SUPPRESS_OK,
        "The chain walk over an (injectable) lookup. A lookup that throws ends the walk with the "
        "chain so far; a shorter chain can only match LESS, never a foreign session."),
    "_alive_as": (SUPPRESS_OK,
        "Guard 2's liveness probe. An unreadable process reads as ALIVE, which makes the guard "
        "REFUSE the match — the fail-closed direction."),
    "record_session": (SUPPRESS_OK,
        "The hook-side write (SessionStart / UserPromptSubmit, which must exit 0). On failure the "
        "map is simply not refreshed and the MCP side resolves exactly as it did before."),
    "record_session.merge": (SUPPRESS_OK,
        "Prune-time liveness read inside the locked merge. Unreadable -> KEEP the entry; the reader "
        "re-checks every guard on its own fresh lookup, so a kept stale entry cannot match."),
    "session_for_process": (SUPPRESS_OK,
        "The MCP-side read. Any fault -> None -> the unchanged ladder (fail-closed)."),
})
_register("tree_scope.py", {
    "scope_for": (SUPPRESS_OK,
        "0.0.26 P41 — which tree a code question is about. Any fault in the ancestry / binding "
        "read -> the main checkout of `path`, with no claim about a worktree (never another "
        "session's worktree): the answer is exactly what it was before P41."),
})
_register("mcp/server.py", {
    "_tree_scope_for": (SUPPRESS_OK,
        "0.0.26 P41 — the per-call tree resolution in the dispatch wrapper. `scope_for` is itself "
        "total; this guards the import so a broken scope never fails the user's tool call — no "
        "scope is the main checkout's answer, as before P41."),
})
_register("run_resolver.py", {
    "_session_bound_run": (SUPPRESS_OK,
        "F1 — an unreadable claim falls to the general binding; an unreadable checkpoint reads as "
        "NOT bound. Both fall to the unchanged ladder — never a guessed run."),
    "process_session_run": (SUPPRESS_OK,
        "F1 — any fault in the ancestry lookup -> None -> `resolve_run` exactly as before."),
    "_held_by_another_live_session": (SUPPRESS_OK,
        "0.0.26 O16 — read-only liveness probe for the re-entry carve-out; any fault reads False, "
        "which keeps the PRE-EXISTING carve-out (hand over to the one evidence run) — the old "
        "behaviour, never a new guess."),
    "_was_resumed": (SUPPRESS_OK,
        "0.0.26 O16 — reads O10's resume record; unreadable reads False -> the pre-existing "
        "carve-out, exactly as before this stage."),
    "_run_created_at": (SUPPRESS_OK,
        "0.0.26 O18 — a run's registration time from its checkpoint; unreadable is no age, and no "
        "age keeps the pre-existing carve-out."),
    "_registered_after_mine": (SUPPRESS_OK,
        "0.0.26 O18 — read-only claim-time comparison for the re-entry carve-out; any fault reads "
        "False -> the pre-existing carve-out, exactly as before this stage."),
})
_register("hook_cli.py", {
    "_record_session_ancestry": (SUPPRESS_OK,
        "F1 — wraps `session_ancestry.record_session` (itself never-raising) inside SessionStart / "
        "UserPromptSubmit, which must always exit 0; a missed write only means the MCP side "
        "resolves as before."),
})

_register("progress_events.py", {
    "record_run_finished": (SUPPRESS_OK,
        "0.0.22 C1 — ONE handler, around the `completed_at` stamp AFTER the `run_finished` event "
        "is already on disk. The event is the record (every reader keys on it); the stamp is a "
        "display aid for `build_progress`. A stamp failure loses no signal the event does not "
        "carry, and must not turn a recorded finish into a reported failure."),
})

_register("hook_cli.py", {
    "_settings_route_owns": (SUPPRESS_OK,
        "0.0.23 B3 — answers \"does the settings route own this hook?\" and ANY doubt answers "
        "False, so the PLUGIN hook runs. The failure direction is a duplicate firing (the 0.0.22 "
        "behaviour), never a silenced gate — a gate that silently does not run is worse than one "
        "that runs twice."),
})

_register("progress_events.py", {
    "current_stage": (SUPPRESS_OK,
        "0.0.23 B3 — a display LABEL on an observability event. An unreadable log answers the "
        "pre-0.0.23 label (`develop`); the event itself is still written, so no signal is lost."),
})

_register("govern/enforce.py", {
    "promoted_gate_level": (SUPPRESS_OK,
        "0.0.23 D3 — reads the ledger for an APPROVED promotion. An unreadable ledger answers None, "
        "which means the gate's DECLARED level — and the ledger can only ever RAISE a level, so the "
        "failure direction is never a weaker gate."),
})

_register("install_isolation.py", {
    "warnings": (SUPPRESS_OK,
        "0.0.23 B4 — two ADVISORY install checks (in-project env, shadowed install) printed by "
        "doctor and setup. A diagnostic must never take its host down; a failed check prints "
        "nothing, which is the healthy-install output, and decides no exit code."),
})

_register("session_registry.py", {
    "_pid_alive_windows": (SUPPRESS_OK,
        "0.0.23 verification B2 — the Windows liveness probe (OpenProcess + GetExitCodeProcess). "
        "Failing to look answers 'gone', exactly as ESRCH does on POSIX; the callers treat a gone "
        "owner as reclaimable, which is the pre-existing semantics, never a security decision."),
})

_register("visibility.py", {
    "changed_since_line": (SUPPRESS_OK,
        "ONE cosmetic line in the SessionStart briefing, and the briefing must start even if it "
        "cannot. The callee already emits the classed notice for the failure that matters (an "
        "unreadable memory store) and now returns a `degraded` diff, which this function SURFACES "
        "rather than swallowing — so silence here loses no signal."),
})

_register("mcp/tools_read.py", {
    "progress_mark": (DEGRADE_CLEAN,
        "0.0.22 C1 — the in-harness twin of `mokata progress mark`. Two handlers: the best-effort "
        "`completed_at` stamp on `ship` (the CLI twin's own, SUPPRESS-shaped: the event is the "
        "record, the stamp a display aid), and the outer one, which RETURNS the failure — "
        "`recorded: false`, `status: 'error'`, a `reason` naming `{exc}` and the terminal remedy — "
        "rather than raising, because a stage mark must never break the phase it records."),
    "run_finish": (DEGRADE_CLEAN,
        "0.0.22 C1 — the in-harness twin of `mokata progress finish`. Returns the failure IN the "
        "result (`recorded: false`, `status: 'error'`) with the SAME `run_finish_refused_line` its "
        "CLI twin prints as it exits 1. Broad for the same reason as `review_record`: the append "
        "spans filesystem, locking and encoding faults."),
    "status": (SUPPRESS_OK,
        "Two handlers, both guarding ADDITIVE, optional keys on an otherwise-complete status "
        "response. (a) `pending`: `resolve_read_routing` never raises on the read path and carries "
        "its own DegradeNotice, so the degrade is reported elsewhere; the only thing this can lose "
        "is a COUNT. (b) DOC-ONBOARD `wiring`: `hook_wiring.wiring_drift` is itself never-raise "
        "(it returns `checked=False` rather than throwing), and the same verdict also reaches the "
        "user via the SessionStart briefing and `mokata doctor --wiring` — so this can only ever "
        "cost one advisory key on one of three surfaces."),
    "session_windows": (SUPPRESS_OK,
        "Two handlers: (a) `SR.touch` — WRITE-side self-registration inside a READ tool; failing to "
        "register affects only whether THIS window appears in the list, and corrupts nothing. (b) "
        "`SW.offer_text_once` — a one-time, purely ADDITIVE worktree offer (data, never an action). "
        "Both are broad because they span PID probing + transient-file IO across three OSes, and "
        "neither may break a listing that is otherwise complete."),
    # REVIEW-FIX.R3 (0.0.16) — the 6r review loop's in-harness half. Both mirror the CLI twins
    # registered above under `cli_commands/runviews.py`, deliberately: one truth source read and
    # written through two surfaces must not degrade in two different directions. R4 moved BOTH
    # pairs together, which is what R3 left the blur here FOR.
    "review_status": (DEGRADE_CLEAN,
        "Fail-CLOSED by construction, and that is where the signal comes out: the ONLY thing this "
        "handler can produce is `blocks: True` — a STOP the caller must act on — so an unreadable "
        "gate can never let an unreviewed change ship. Documented in the tool's own docstring "
        "('an unreadable gate reports a block rather than raising'), and it is the same contract "
        "the CLI twin `cmd_progress_review_status` carries. Broad because the span reaches run "
        "resolution (session registry + `state/` probing) and a JSONL scan across three OSes. "
        "`{exc}` is NOT echoed into the message — a parse error can quote the offending log line, "
        "and a `review_verdict` line carries FINDINGS text, which may quote project content; this "
        "tool's contract is that no findings reach any answer, including this one. REVIEW-FIX.R4 "
        "made that bar binding on the CLI twin too, and closed the last divergence: this answer no "
        "longer claims 'review hasn't run' when the read RAISED — it reports `readable: false` with "
        "the shared read-error sentences, the same pair the CLI prints."),
    "working_set": (DEGRADE_CLEAN,
        "0.0.22 D2 (HP.S2) — returns `status: 'error'` with `{exc}` IN the result; the note it may "
        "have been asked to append and the read share one handler, and either failing is reported, "
        "never raised. `{exc}` carries no content beyond the caller's own note."),
    "_caught_figures": (DEGRADE_CLEAN,
        "0.0.22 C2 (SL.S3) — the `caught` figures on `review_status`. Returns None IN the result "
        "when they cannot be read, so the gate fields beside it (the actual verdict) still stand; "
        "a None is visibly not a number, so it can never be read as a 0% rate."),
    "review_record": (DEGRADE_CLEAN,
        "Returns the failure IN the result, and REVIEW-FIX.R4 made it LOUD: `recorded: false`, "
        "`status: 'error'`, `satisfies_gate: false`, a `reason` naming `{exc}`, and a `message` "
        "from the SAME `review_record_failed_line` builder its CLI twin prints as it exits "
        "non-zero. Broad because appending to the shared progress-event JSONL spans filesystem, "
        "locking and encoding faults, and the review skill must never break on the act of writing "
        "down its own verdict. Safe in the same direction as its twin: nothing recorded means the "
        "ship gate finds no verdict and BLOCKS. Echoing `{exc}` is safe here (unlike "
        "`review_status`) because this is a WRITE fault carrying no log content, and the findings "
        "text is the CALLER'S OWN argument on this call."),
})

_register("hook_cli.py", {
    "_prefix_notice": (SUPPRESS_OK,
        "0.0.23 E1 — the per-turn caller of `observe_prefix` (itself a never-raiser). On the "
        "UserPromptSubmit lane an exception would eat the human's turn; the only thing withheld "
        "on failure is the optional one-line cache-prefix notice."),
})

_register("worktree_list.py", {
    "build_worktree_report": (DEGRADE_CLEAN,
        "The registry read behind the session half of the join. Where the signal comes out: this "
        "handler's ONLY effect is `registry_ok=False`, which is on the returned report, PRINTED by "
        "`render()` ('the session registry could not be read'), carried in the MCP payload, and — "
        "the part that makes it a (i) rather than a swallow — FORCES every unresolvable worktree to "
        "the `unknown` verdict instead of the false `no-session`. A read failure is reported as a "
        "read failure, never as evidence of absence (P16). The callee `list_sessions` contracts "
        "never to raise and emits its own classed notice on the way, so this guard is "
        "belt-and-braces over a documented never-raiser; broad because that callee spans PID "
        "probing + transient-file IO across three OSes."),
    "_row": (SUPPRESS_OK,
        "Guards `run_for_branch`, whose own contract is degrade-clean (it returns None on any "
        "registry/identity fault — session_worktree.py). The only outcome this handler can produce "
        "is 'no run resolved', which is the SAME state an unbound worktree already has and is "
        "handled explicitly below it; it can promote nothing and hide no verdict. Broad because "
        "the callee reaches the session registry + repo identity across three OSes, and a "
        "read-only lister must never traceback into the surface it is rendering."),
})

_register("govern/cache.py", {
    "_session_key": (SUPPRESS_OK,
        "0.0.23 E1 — mirrors `injection_ledger._sid`: the session-identity fallback for the "
        "prefix-watch bucket. Every failure lands in the ONE stable `default` bucket, whose worst "
        "case is two windows sharing a baseline (a spurious or missed one-line notice) — nothing "
        "is hidden, nothing is gated on it."),
    "observe_prefix": (SUPPRESS_OK,
        "0.0.23 E1 (HP.S5) — the cache-prefix observation runs on the SessionStart and "
        "UserPromptSubmit async lanes. Its ONLY output is an optional observability line; a "
        "failure returns None = no line, the briefing and the pack are byte-identical, and no "
        "gate reads it. Broad because it spans the rules/constitution read, hashing and "
        "temp_local IO; announcing a failed OBSERVATION every turn would be the louder harm "
        "(the user_prompt_submit_main reasoning)."),
})

_register("worktree_manage.py", {
    "new_worktree_notice": (SUPPRESS_OK,
        "0.0.23 E3 (WT.S3 FR-WT-4) — the SessionStart 'new git worktree(s)' line. Its ONLY output "
        "is an optional informational line inside the briefing; a failure yields no line and the "
        "briefing is byte-identical to a repo with no new worktree. Broad because it spans git's "
        "admin-file reads, the label resolver and temp_local IO, and the briefing must start."),
    "worktree_findings": (SUPPRESS_OK,
        "0.0.23 E3 (WT.S3 FR-WT-6) — guards `build_worktree_report`, itself documented "
        "never-raising, so an UNEXPECTED fault in the lister cannot take `mokata doctor` down. "
        "The only thing withheld is the warning-level worktree section; `mokata worktree list` "
        "renders the same report and states its own failure there."),
})

_register("axi_out.py", {
    "with_remedy": (SUPPRESS_OK,
        "0.0.23 E2 (AXI-OUT 10) — adds an OPTIONAL `remedyCommand` field to an MCP result on its "
        "way out of `_serve`. A failure returns the payload UNCHANGED — the same answer the tool "
        "gave, minus one convenience field; it can hide no verdict and promote nothing. Broad "
        "because the payload is any dict a tool returned, and an ergonomics field must never "
        "cost a tool its answer."),
})

_register("home.py", {
    "_line": (DEGRADE_CLEAN,
        "0.0.23 E2 (MOK-HOME) — one fact on the bare-`mokata` home screen. Where the signal comes "
        "out: the failed fact is REPLACED by its own named 'could not be read' line (with the "
        "command that checks it), so an unreadable fact is printed as unreadable, never as a "
        "healthy value. Broad because each fact reaches a different subsystem."),
    "_run": (DEGRADE_CLEAN,
        "0.0.23 E2 (MOK-HOME) — the active-run line. A failure prints 'run: could not be read' "
        "and points at `mokata doctor` (0.0.27 P14: the next pair is the derived hint, and an "
        "unreadable store is said by `hints.derive` naming it); it never claims 'none active'."),
    "build_home": (DEGRADE_CLEAN,
        "0.0.23 E2 (MOK-HOME) — an unloadable config is PRINTED with its exception text and the "
        "`mokata doctor` next step; the home screen never tracebacks on the first command a "
        "person types. Broad because Surface.load spans manifest parse, schema and IO."),
})

_register("schema.py", {
    "_optional_jsonschema_errors": (NARROW_IS_HONEST,
        "D5 TRIED to narrow this and was WRONG to. The failure it guards is 'a PRESENT but "
        "INCOMPATIBLE jsonschema', which fails from inside its OWN internals in its OWN classes — "
        "and the dep is lazily imported by design, so nothing is in scope at module level. "
        "`test_manifest.test_present_but_validator_raises_degrades` pins that contract. Silence is "
        "also correct: the pass is ADDITIVE polish, and the authoritative built-in structural checks "
        "below it ALWAYS run — losing it loses phrasing, never a verdict."),
})

_register("legibility.py", {
    "_color_enabled": (SUPPRESS_OK,
        "`stream` is ANY object an embedder handed us (a StringIO, a closed file, a custom writer "
        "with no `isatty`), so its failure class is not ours to name. Fail-safe by construction: "
        "every failure returns False = NO colour. The thing withheld is an ANSI escape, and "
        "withholding it is always safe — there is no state in which this hides a degrade."),
})

_register("crossplat.py", {
    "current_user": (SUPPRESS_OK,
        "`getpass.getuser()` raises DIFFERENT classes on different platforms for the SAME condition "
        "(KeyError from the POSIX `pwd` lookup with no passwd entry; OSError on Windows; OSError on "
        "POSIX from 3.13). Naming them would encode a version+platform matrix that goes stale. "
        "Nothing degrades: '' is the documented 'unresolvable user', and the callers that NEED an "
        "identity (team writes) fail-CLOSED on it with a named fix."),
})

_register("degrade.py", {
    "resolve_read_routing": (DEGRADE_CLEAN,
        "Guards the `team_health.check` probe and fails CLOSED to `HealthVerdict(OFFLINE, 'health "
        "check failed')`. OFFLINE is a TROUBLE state, so the verdict it produces is precisely the "
        "one that raises the ⚠ badge and drives this module's own DegradeNotice — the failure comes "
        "OUT as the loud signal. Broad because the probe reaches the optional psycopg driver, and "
        "because a routing decision on the memory read path must NEVER raise (a health check that "
        "died must not take the read with it). The `read_mode` handler beside it was narrowed."),
})

_register("team_health.py", {
    "check": (DEGRADE_CLEAN,
        "`except Exception as exc: HealthVerdict(OFFLINE, f'probe failed: {exc}')` — the verdict "
        "CARRIES the reason and renders as ⚠ + the work-locally offer on every surface. The probe is "
        "documented as itself fail-closed and this refuses to trust it; broad because a probe of an "
        "optional driver over a network can fail in the driver's classes. Nothing is hidden: the "
        "exception text is what the user reads."),
    "store": (SUPPRESS_OK,
        "A CACHE write, and the verdict it caches has ALREADY been returned to the caller — every "
        "surface renders the correct health with or without it. A failed write costs one extra "
        "≤500ms probe; it cannot make a broken connection look healthy (an un-cached read is "
        "UNKNOWN, which shows no ⚠ and claims nothing). Observability must not break what it "
        "observes. NOTE: `cached_or_neutral`'s handler was DELETED, not narrowed — `read_mode` "
        "cannot raise, so it was dead code that would have returned LOCAL (a clean, healthy-looking "
        "badge) to a team user whose mode lookup broke."),
})

_register("__init__.py", {
    "package_data_root": (SUPPRESS_OK,
        "`importlib.resources.files` is the OPTIMISTIC path; its failure classes belong to the "
        "packaging ecosystem (a zipimport/frozen loader, an embedder's custom finder). The fallback "
        "is not a degraded answer — it is the SAME answer by a more direct route (this module's "
        "directory IS the package directory), so there is nothing to announce."),
    "_force_utf8_io": (SUPPRESS_OK,
        "Runs at IMPORT time on whatever `sys.stdout` happens to be, which an embedder may have "
        "replaced. The failure class is the EMBEDDER's. Failing changes nothing about correctness — "
        "a glyph may fall back to the legacy Windows encoding, which is COSMETIC and which the "
        "`ascii_only` renderings exist for. An import-time raise would make mokata unimportable."),
})


def broad_handlers():
    """Every broad handler in src/, keyed by (relpath, qualname) -> list of (lineno, kind).

    AST, not grep: a `# except Exception` in a docstring or a comment must not count, and a handler
    nested three functions deep must not be attributed to the module."""
    found = {}
    # CORPUS: THE WORKING TREE. This asks what mokata SHIPS, and `sync-public.sh` mirrors
    # with `rsync`, which copies the working tree — an untracked `.py` under `src/` really is
    # published. The index would be blind to exactly the file most likely to break the rule.
    for root, _dirs, files in os.walk(SRC):
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            path = os.path.join(root, name)
            # POSIX-style, always: REGISTER's keys are the canonical form, and `os.path.relpath`
            # hands back `cli_commands\collab.py` on Windows — which matches no key, so every
            # handler reads as unregistered AND every entry reads as stale. Normalise here, at the
            # comparison boundary (the same `.replace(os.sep, "/")` the D1/D2 and SI.6 sweeps use).
            rel = _support.posix_rel(path, SRC).replace(os.sep, "/")
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), filename=path)
            _walk(tree, rel, [], found)
    return found


def _walk(node, rel, stack, found):
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            _walk(child, rel, stack + [child.name], found)
            continue
        if isinstance(child, ast.ExceptHandler):
            t = child.type
            if t is None or (isinstance(t, ast.Name) and t.id in ("Exception", "BaseException")):
                kind = "bare" if t is None else t.id
                qual = ".".join(stack) or "<module>"
                found.setdefault((rel, qual), []).append((child.lineno, kind))
        _walk(child, rel, stack, found)


# ------------------------------------------------------- the engine + governance internals (D5)
# The gate/ledger/enforcement CORE — `govern/gate.py`, `govern/ledger.py`, `govern/tdd.py`,
# `govern/trust.py`, `govern/resume.py`, `engine/spec.py`, `execmode/orchestrator.py` — holds ZERO
# broad handlers and appears nowhere in this register. That is worth stating out loud: the sweep
# expected the worst rot at the centre and found the centre clean. What it found instead was that
# the SURFACES which READ the governance substrate (doctor) and the LENSES which advise on it
# (spec-awareness, amend, decompose) were the ones swallowing.

_register("engine/amend.py", {
    "begin_amend": (DEGRADES_LOUD,
        "THE governance find of the stage. This is gate 2 — the BLAST-RADIUS lens — re-run "
        "precisely when an amendment WIDENS scope. It used to set `plan.impact = None`, leave "
        "`plan.ok = True`, record nothing, and approve the widened amendment AS IF THE LENS HAD RUN "
        "AND FOUND NOTHING. The inline comment excusing it ('degrade-clean: no graph → no lens') "
        "was factually false: `compute_impact` is itself degrade-clean and does NOT raise when the "
        "graph is missing, so nothing reaching this handler was ever the no-graph case. It now "
        "FAILS CLOSED (`plan.ok = False`, gate `blast-radius`) — a gate that fails open silently "
        "must not fail open at all. Stays broad because the graph backend is a pluggable optional "
        "dep; broad + fail-CLOSED is safe, broad + fail-open was the bug."),
    "_begin_committed_amend": (DEGRADES_LOUD,
        "0.0.30 G5 — the SAME gate 2 for an amendment to a COMMITTED spec with no run state (a "
        "fresh clone). Same posture as `begin_amend` above: a lens that raises on a "
        "scope-WIDENING amendment REFUSES it (`plan.ok = False`, gate `blast-radius`, the reason "
        "names the exception class) — fail CLOSED, never an approval as if the lens had run. Broad "
        "for the same reason: the graph backend is a pluggable optional dep."),
})
_register("engine/emit.py", {
    "mark_emitted": (DEGRADES_LOUD,
        "The resume checkpoint was lost silently, so P17's 'resume from the last PASSED gate' "
        "silently resumed from the WRONG point. `phases.py:_mark_gate_passed` already handled the "
        "IDENTICAL failure loudly via `session_flow.note_persist_failure`; emit simply never called "
        "it. Now it does — the existing channel, not a second one."),
    "note_supersede": (DEGRADES_LOUD,
        "SPEC-REEMIT-CLOBBER. The ledger entry is what makes a SUPERSEDED spec reachable (no "
        "archive-read tool ships), so losing it silently would leave the archived version sitting "
        "at a key nothing names — history that exists but cannot be found. The spec itself is "
        "already committed and must NOT be failed by its own bookkeeping, so this rides the same "
        "`session_flow.note_persist_failure` channel `mark_emitted` above uses, with its own key. "
        "BROAD ON PURPOSE, exactly as there: the ledger is a caller-supplied object whose failure "
        "modes are not knowable here."),
    "note_plan_approved": (DEGRADES_LOUD,
        "R2 (0.0.26) — the SHA-tied `plan_approved` ledger marker. The plan hash itself is sealed "
        "into the committed spec (that is what every stage attests), so a lost marker loses only "
        "the audit trail of WHICH hash was approved — but losing it silently would leave an "
        "approval with no record. The spec is already committed and must not be failed by its own "
        "bookkeeping, so it rides `session_flow.note_persist_failure` with its own key, exactly as "
        "`note_supersede` above. BROAD ON PURPOSE: the ledger and store are caller-supplied."),
})
_register("engine/phases.py", {
    "_mark_gate_passed": (DEGRADE_CLEAN,
        "The precedent emit.py was missing: already calls `note_persist_failure('gate:' + phase)`, "
        "a loud once-per-moment stderr warning. The phase itself succeeded; only its crash-safety "
        "checkpoint is best-effort, and the user is told when even that fails."),
})
_register("engine/spec_awareness.py", {
    "expand_touch_set": (DEGRADES_LOUD,
        "It returned `degraded=False` unconditionally, so when the graph was wired but every query "
        "raised, the report announced 'mode: graph-expanded touch-set' while running on the bare "
        "lexical floor — false confidence, and a spec about a CALLER of the change goes unseen. The "
        "flag now tells the truth and `note_degraded('code-graph')` says so. Broad: the graph "
        "backend is a pluggable optional dep whose error classes are not nameable at module "
        "scope."),
})
_register("execmode/decompose.py", {
    "_graph_expand": (DEGRADES_LOUD,
        "A faulting symbol was skipped while `graph_backed` stayed True if any OTHER symbol "
        "succeeded — so two dependent subtasks were declared independent and the plan recommended "
        "running them as RACING parallel subtasks, labelled 'graph-verified'. Now any fault drops "
        "`graph_backed` (and with it the parallel recommendation) and appends a warning. "
        "'Graph-verified' must mean the graph was actually asked."),
})
_register("govern/graph_required.py", {
    # `derive_graph_degraded`'s entry was REMOVED at 0.0.21 stage 14 Fix D: its body moved into the
    # detail form below (the mutant sweep insisted — two copies of the rule means a mutant cannot
    # say which copy it graded), so it holds no broad handler of its own any more, and D5's own
    # stale-entry check is what caught the leftover. A justification for a handler that does not
    # exist is a lie.
    "derive_graph_degraded_detail": (DEGRADE_CLEAN,
        "0.0.21 stage 14 Fix D — the DETAIL sibling of `derive_graph_degraded`, with the SAME two "
        "broad handlers for the same reason, and the entry above is the justification in full. "
        "One addition that is specific to this one: each handler now returns a REASON as well as "
        "the verdict — `(UNDERIVABLE, True, (DEGRADE_NO_LAYER,))` for an unbuildable layer and "
        "`(UNDERIVABLE, True, (DEGRADE_QUERY_FAULT,))` for a lens that raised — so the exception "
        "does not merely become the answer, it becomes a DISTINGUISHABLE answer, and 'no reason "
        "recorded' (an empty tuple) never shares a representation with 'could not look' (§7g). "
        "Fail-CLOSED in both: doubt refuses."),
    "graph_required_enabled": (SUPPRESS_OK,
        "An unreadable/absent manifest → the SAFE default (required-on). Mirrors "
        "`progress.statusline_enabled`: a config read that falls to its documented default, not a "
        "capability degrade. Broad because a malformed manifest can raise from any layer of the "
        "settings read."),
})
_register("govern/doctor.py", {
    "ts_parser_verdict": (DEGRADE_CLEAN,
        "0.0.20 stage 05, G14 clause 3. TWO broad handlers, one type, and neither swallows: each "
        "RETURNS `TS_UNDECIDABLE`, which `ts_parser_findings` renders as an `info` finding saying "
        "the check ran and answered nothing. ⛔ THE FAIL DIRECTION IS THE JUSTIFICATION: reporting "
        "the ABSENCE of TypeScript you could not look for would be indistinguishable from a repo "
        "that has none, and this check exists precisely so a user is not told 'fine' about a "
        "question nobody asked. The first wraps an `os.walk` of a user-supplied tree, which spans "
        "a permission error, a vanished directory and a decode error on a path — none of which may "
        "crash a read-only diagnostic. The second wraps `ts_edges.available()`, whose whole job is "
        "to survive a partially-installed optional extra."),
    "graph_floor_verdict": (DEGRADE_CLEAN,
        "0.0.20 stage 11c. TWO broad handlers, one type, and neither swallows: each RETURNS a "
        "verdict — `FLOOR_UNDECIDABLE` — that `graph_floor_findings` renders as an `info` finding "
        "saying the check ran and answered nothing. The signal comes out in doctor's own output, "
        "in the same posture `diagnose` already takes for the rule tiers (`rules-unverifiable`: "
        "*\"Could not check\" is a finding*). "
        "The first wraps the manifest read — a malformed manifest can raise from any layer of the "
        "schema/router stack, and `diagnose` ALREADY reports that as an ERROR through "
        "`schema.validate_manifest`, so this returns UNDECIDABLE rather than adding a second voice "
        "for one fault. The second wraps `Detector.is_present`, which spans every detect strategy "
        "in the catalog — a filesystem walk, a PATH lookup, an importlib probe — whose failure "
        "classes have nothing in common and none of which may crash a read-only diagnostic. "
        "⛔ SKIPPING the failed probe was the first draft and it was wrong: it made an unaskable "
        "question byte-identical to an answered one, so a user would read a clean doctor run as "
        "*your chain is fine*."),
})
_register("govern/gate.py", {
    "WriteGate._carried_forward_seq": (SUPPRESS_OK,
        "UX-CONFIRM (D7b) — reads the ledger to answer 'has this exact content already been "
        "approved in this run'. The guarded call is `ledger.entries()`, i.e. file I/O, and the "
        "failure direction is what makes silence correct: this function's only power is to say "
        "'do not ask again', so failing to read it means the human IS asked. An unreadable ledger "
        "costs an extra confirmation prompt — never a skipped one, never a skipped gate. That is "
        "the fail-CLOSED direction, and it is the same call `approval.from_state` makes (an "
        "unreadable record is not an approval, so it grants nothing). "
        "Nothing is suppressed about the WRITE: self-protect, the trust dial, the secret scan and "
        "governance enforcement all run BEFORE this is consulted and are untouched by it. "
        "Deliberately no notice — a degrade notice for 'you were asked to confirm something' would "
        "fire on exactly the safe outcome, and the extra prompt is itself the visible signal."),
})
_register("govern/enforce.py", {
    "evaluate": (DEGRADE_CLEAN,
        "Explicit fail-CLOSED: doubt becomes a VISIBLE, non-overridable HARD violation. The "
        "loudest possible outcome — the run stops and the user is told."),
})
_register("govern/hooks.py", {
    "run_async_hook": (DEGRADE_CLEAN,
        "The failure is captured into `HookResult.message` AND written to the ledger — that IS the "
        "contract of an async hook: it cannot block the run, so it reports instead."),
})
_register("govern/tokens.py", {
    "log_calibration": (SUPPRESS_OK,
        "Pure OBSERVABILITY (a token-count calibration row). Documented never-raises; the caller "
        "checks None. Nothing the user relies on degrades if it fails — losing a calibration sample "
        "changes no behaviour and no verdict, so there is no fallback to announce."),
    "log_bootstrap_calibration": (SUPPRESS_OK,
        "Same, on the SessionStart hot path — where an exception would cost the user their briefing "
        "to save a metrics row."),
})
_register("govern/calibration.py", {
    "observe": (DEGRADE_CLEAN,
        "H-2 — the function's whole CONTRACT is a verdict instead of an exception: it returns a "
        "`CalibrationOutcome` whose `reason` names which of the several different nothings "
        "happened (no transcript, unreachable file, no new records, records in a shape the "
        "adapter no longer understands). The inner handler is the ledger RESOLUTION, whose "
        "failure leaves `memory_stats.calibration` written and the audit row missing — the "
        "per-window warning is lost, the running aggregate is not, and `doctor` reads both."),
    "save_cursor": (SUPPRESS_OK,
        "A BOOKMARK, not state. Losing it re-reads one window, and the ratio is a quotient of "
        "totals — both move by the same window, so a repeated read cannot shift it (only the "
        "`samples` count, which is why the cursor advances before the fold is persisted). There "
        "is no fallback to announce because nothing behaved differently."),
})
_register("hook_cli.py", {
    "_calibrate_from_transcript": (SUPPRESS_OK,
        "H-2 — `govern.calibration.observe` is documented never-raises and returns a reason, so "
        "this guard is the async-lane floor rather than the error channel: a PostToolUse hook "
        "must never fail the tool call it follows. Losing a calibration sample changes no "
        "behaviour and no verdict — the same reason `log_bootstrap_calibration` carries one "
        "block up, on the hook event next door."),
})
_register("session_flow.py", {
    "SessionFlow.checkpoint": (DEGRADE_CLEAN,
        "Calls `note_persist_failure` — a loud, once-per-moment, secret-safe stderr warning. This "
        "is the channel `engine/emit.py` was missing."),
})

# ------------------------------------------------------------------------ MCP admin + the team DB
_register("mcp_admin.py", {
    # 0.0.28 I1 (round 2): `_terminate` and `handshake` carry no broad handler any more — the tree
    # ends through the door (`Jobbed.close`), the pipe closes catch `OSError`, and the died-path reap
    # catches `subprocess.TimeoutExpired`. Their rows went with the handlers (the stale-row check).
    "status_lines": (DEGRADE_CLEAN,
        "Returns `(False, ['mokata-mcp: status check skipped ({exc})'])` — not-connected AND the "
        "cause, printed."),
    "full_status": (DEGRADE_CLEAN,
        "Returns a FullStatus of all-False carrying 'status check skipped ({exc})'. An "
        "informational path that never raises, and never claims health it did not verify."),
    "grant_status": (DEGRADE_CLEAN,
        "Fail-CLOSED direction: a scope that cannot be read reads as NOT granted, so doctor prints "
        "`permitted ✗` plus the fix. Erring toward 'not granted' can only ever cost the user an "
        "unnecessary re-grant; erring the other way would claim a permission that does not exist."),
    "unreachable_registration": (SUPPRESS_OK,
        "A second net over a pure path-builder whose own reads already narrow-catch OSError and "
        "JSONDecodeError internally. Nothing can reach it, and nothing degrades if it does."),
    "version_parity": (SUPPRESS_OK,
        "B-VER — a second net over `resolve_registered` (whose own `_read_server` already "
        "narrow-catches OSError/JSONDecodeError, over a pure path-builder). If the impossible "
        "happened it falls to an `unregistered` finding, which `status_lines`/`full_status` "
        "already report on the same surfaces — nothing health-claiming is asserted, nothing lost."),
    "scope_shadow": (SUPPRESS_OK,
        "B-VER — a second net over the same pure path-builder + narrow-catching `_read_server`. "
        "The fail-clean direction is 'no shadow' (a MISSED warning, never a wrong action); a "
        "scope-shadow risk is advisory, so silence here can only cost an un-flagged duplicate, "
        "never a bad write."),
    "parity_lines": (DEGRADE_CLEAN,
        "B-VER — the shared reporter. Its `except Exception` RETURNS "
        "`['mokata-mcp: version-parity check skipped ({exc})']`, naming the cause on the same "
        "line it prints — the status_lines/full_status pattern. The failure is announced, not hid."),
})
_register("awaiting.py", {
    "pending_lines": (DEGRADE_CLEAN,
        "MCP-R.D2 — the shared 'waiting on you' reporter (the parity_lines / "
        "skills_visibility_lines pattern). Its `except Exception` RETURNS "
        "`['mokata pending: check skipped ({exc})']`, naming the cause on the line it prints. "
        "This one is load-bearing: the fail-clean direction MUST NOT be an empty list, because "
        "`pending_lines` renders empty as 'nothing is waiting on you ✓' — a health claim it did "
        "not verify, on the surface a stuck user runs to find out why they are blocked. Hence "
        "`_pending` does not catch at all and this handler announces instead of returning []."),
    "liveness_lines": (DEGRADE_CLEAN,
        "MCP-R.D2 — returns `['mokata liveness: budget check skipped ({exc})']`, naming the cause "
        "on the line it prints. It only reads two D0 budget CONSTANTS, so nothing can realistically "
        "reach it; if an import did break, saying so beats asserting a bound mokata could not read."),
    "statusline_segment": (SUPPRESS_OK,
        "MCP-R.D2 — the COSMETIC half of the same read. A statusline segment renders on every "
        "harness tick and must never break the statusline (nor print an error into a one-line "
        "badge), and its failure costs nothing that is not already reported: the same wait is "
        "carried by the tool result unconditionally and by `pending_lines` loudly. Silence here "
        "hides no state that another surface does not announce — which is exactly what makes it "
        "SUPPRESS_OK where the doctor reporter above is not."),
    "_rides_harness_prompt": (SUPPRESS_OK,
        "MCP-R.D2/UX-NOTIFY — classifying whether THIS wait raises a harness permission prompt. "
        "Fails toward 'no harness channel', which can only ever make mokata's OWN signal more "
        "visible, never less: the caller then relies on the statusline + the unconditional "
        "tool-result head. A second net besides — `mcp_admin.grant_status` (registered above) "
        "already never raises."),
    "_statusline_wired": (SUPPRESS_OK,
        "MCP-R.D2/UX-NOTIFY — 'will the statusline segment actually reach a human?'. Unknown reads "
        "as False, which only DROPS a channel from an advisory classification; it never suppresses "
        "the wait itself (the tool-result head is unconditional) and never gates a write."),
})
_register("hook_wiring.py", {
    "hook_wiring_report": (DEGRADES_LOUD,
        "HOOK-RESOLVE — the read-only wiring check that answers 'would the gates actually fire?'. "
        "Broad on purpose: it runs inside `mokata doctor`, the command you reach for when things "
        "are ALREADY wrong, so a hand-mangled settings.json or an exotic home must not crash the "
        "diagnosis. What it must never do is fall to a bare EMPTY report — empty is the honest "
        "answer for 'no mokata hooks are wired here', so returning it for 'the check blew up' "
        "would tell a plugin user their enforcement plane is fine when nobody looked, which is "
        "the exact class of silence this whole stage exists to kill. The failure is carried out "
        "as `HookWiringReport.unverifiable`, which `govern.doctor.hook_resolution_findings` "
        "reports as an error-severity `hooks-unverifiable` finding naming the cause. "
        "`_resolves` is NOT registered because it is no longer broad — it narrowed to "
        "(ImportError, OSError, ValueError), the whole of what a which/path-exists probe raises."),
    "wiring_drift": (SUPPRESS_OK,
        "DOC-ONBOARD — 'is the wiring STALE?', a different question from the one above and with a "
        "different honest failure answer. It runs on the SessionStart path and inside every MCP "
        "`status` call, so it is broad for the same reason `hook_wiring_report` is: a weird "
        "settings.json must not break a session. It cannot lose a verdict the way an empty report "
        "could, because it does NOT fall back to 'current' — it returns `checked=False`, which "
        "every caller renders as SILENCE, never as a clean bill of health. The loud story for an "
        "unreadable wiring surface is already owned by `hooks-unverifiable` above, and saying it "
        "twice in two voices is how a user learns to ignore both."),
})
_register("skills_visibility.py", {
    "skills_visibility": (DEGRADE_CLEAN,
        "B-SKILLS — the read-only visibility check. Its `except Exception` returns an "
        "`uncheckable` SkillsVisibilityFinding whose `render` prints `mokata skills: could not "
        "check visibility ({detail})` — the failure BECOMES the verdict, printed on a doctor root "
        "that must never crash. Nothing health-claiming is asserted; nothing is hidden."),
    "skills_visibility_lines": (DEGRADE_CLEAN,
        "B-SKILLS — the shared reporter (the parity_lines pattern). Its `except Exception` RETURNS "
        "`['mokata skills: visibility check skipped ({exc})']`, naming the cause on the line it "
        "prints. A second net over `skills_visibility` (which already never raises)."),
    "briefing_offer": (SUPPRESS_OK,
        "B-SKILLS — the SessionStart OFFER (the WT.S1 `offer_text_once` shape). On any failure it "
        "returns None (no offer). An offer is advisory: its absence costs nothing and must never "
        "break the briefing; the underlying `skills_visibility` never raises, so this is a second "
        "net."),
    "_plugin_shadow": (SUPPRESS_OK,
        "B-SKILLS — a second net over `mcp_admin.plugin_shadow` (whose own reads narrow-catch "
        "OSError/JSONDecodeError). Falls clean to None (no plugin note); the fail-clean direction "
        "is 'no shadow' — a MISSED advisory note, never a wrong action or a bad write."),
})
_register("teamdb.py", {
    "_read_schema_version": (NARROW_IS_HONEST,
        "It inspects `exc.sqlstate` and RE-RAISES anything it does not recognise — the opposite of "
        "swallowing. It cannot narrow to `psycopg.Error`: psycopg is an OPTIONAL extra, lazily "
        "imported by design, so naming its class at module scope would make the core depend on the "
        "very driver this branch exists to tolerate the absence of."),
    "_run_ddl": (NARROW_IS_HONEST,
        "Raises `ProvisionError` — DDL fails CLOSED and clean. Same optional-psycopg reason."),
    "table_present": (NARROW_IS_HONEST,
        "Raises the caller's typed `unavailable(...)`. Same optional-psycopg reason."),
    "probe": (SUPPRESS_OK,
        "An `importlib.util.find_spec` guard; falling through still yields the fail-closed probe "
        "verdict below."),
    "_server_major": (DEGRADE_CLEAN,
        "C1 — the PostgreSQL-floor CAPABILITY PROBE, and the handler IS the answer, in the "
        "`SQLiteBackend.fts5_available` sense: the question being asked is literally 'can this "
        "connection tell me its server version?', so every way it can fail gives the same true "
        "answer — no. What makes it CLEAN rather than a swallow is that the answer is a DECLARED "
        "outcome and not a hole: `None` is `teamdb.FLOOR_UNKNOWN`, one of FOUR named verdicts, and "
        "both consumers branch on it explicitly (`ensure_schema` does not refuse, `classify` "
        "renders nothing). It cannot be mistaken for a low version, which is the §7g failure that "
        "would matter — an unreadable version treated as below-floor would refuse a database "
        "nobody has shown to be old. Broad with no narrow class to name, for `_pg._is_live`'s "
        "reason verbatim: `conn.info` is a THIRD-PARTY (psycopg) property whose getter may raise a "
        "driver class mokata cannot import without a hard dependency on the optional extra. "
        "⚠ THE RESIDUAL, STATED RATHER THAN ARGUED AWAY: UNKNOWN is deliberately SILENT (the "
        "ruling is that it degrades to exactly the pre-C1 behaviour), so if `conn.info."
        "server_version` ever changes shape the floor enforcement lapses and no surface says so. "
        "That is a known gap in the C1 stage report, not an oversight here."),
    "probe._work": (DEGRADE_CLEAN,
        "Records `box['error'] = str(exc)`, which becomes `ProbeResult(reachable=False, error=…)` → "
        "`team_health.classify` → OFFLINE → the ⚠ badge. The model citizen of the codebase: the "
        "exception becomes the verdict."),
})
_register("db_doctor.py", {
    "deep_check": (DEGRADE_CLEAN,
        "DB.S1 — the DSN deep-check's fail-closed probe guard. `teamdb.probe` is itself fail-closed, "
        "but this never trusts it to be: any escape becomes "
        "`ProbeResult(reachable=False, conn_reason=CONN_NETWORK_UNREACHABLE, error=str(exc))`, which "
        "`classify` turns into the NAMED, printed `db-network` finding in doctor's `database (team "
        "DSN)` section (and flips `report.ok`). The exception becomes the verdict — nothing silent. "
        "Broad because `probe` may be an injected callable whose raisables are the caller's, not "
        "ours, and the real driver class (psycopg) is an optional, lazily-imported extra."),
})
_register("team.py", {
    "driver_present": (SUPPRESS_OK,
        "An `importlib.util.find_spec` probe — its whole purpose is to answer a yes/no question, and "
        "any failure IS the 'no'."),
    "_join_vault": (DEGRADE_CLEAN,
        "Returns `JoinStep('vault', 'skipped', '…not a readable mokata vault ({exc}) — skipped.')`, "
        "printed in the join report."),
    "_join_verify": (DEGRADE_CLEAN,
        "Returns `JoinStep('verify', 'skipped', 'doctor could not run ({exc}).')` — surfaced."),
})

# ---------------------------------------------------------- the never-raises contracts + cleanup
# THE LESSON OF THIS GROUP, and the one correction D5 had to make to its OWN sweep: a handful of
# these sites were first classified TOO-BROAD and narrowed — and the narrowing BROKE THEM, because
# their documented contract is not "catch the classes we predicted", it is literally "never raises,
# whatever the surface does". For a function on the hook hot path that is not sloppiness; it is the
# reason the hook is allowed to wrap the user's editor at all. Narrowing them made their docstrings
# lies and re-armed dead-code guards that `flush_liveness` had deleted precisely because
# `read_mode` cannot raise. They are registered SUPPRESS_OK, and the tests that pin them raise an
# ARBITRARY exception on purpose — that is the contract being asserted, not an accident of fixture.
_register("run_mode.py", {
    "stored_mode": (SUPPRESS_OK,
        "Documented 'never an exception'. Backs `read_mode`, which runs in the SessionStart / "
        "statusline / gate-guard hooks — separate short-lived processes wrapping Claude Code, where "
        "an escaping exception does not degrade a feature, it WEDGES THE EDITOR. Fail-CLOSED and "
        "therefore safe (absent → local; an unknown mode is NEVER team), and a surface broken enough "
        "to raise here is reported loudly by doctor's manifest checks on the next line — so silence "
        "costs the user no information."),
})
_register("dsn.py", {
    "_manifest_data": (SUPPRESS_OK,
        "Documented 'any broken/absent surface reads as an empty manifest → the default env name, "
        "never raises'. Same class as `run_mode.stored_mode`, and same reason not to narrow it: the "
        "contract IS the broad catch. Nothing is hidden — an unset/undiscovered DSN surfaces "
        "immediately and loudly downstream as the health verdict '$MOKATA_PG_DSN is not set'."),
})
_register("memory/access.py", {
    "AccessPolicy.roles_for": (DEGRADE_CLEAN,
        "Deliberate fail-CLOSED — deny on doubt, documented — and the denial reaches the user as an "
        "explicit refusal at every call site. Silence is impossible: the user is told NO."),
})
_register("atomicfile.py", {
    "atomic_write_text": (SUPPRESS_OK,
        "The one legitimate `except BaseException` in the codebase: unlink-the-temp-file then "
        "`raise`. It must be BaseException so a KeyboardInterrupt mid-write also cleans up, and "
        "nothing is swallowed — every exception is re-raised unchanged."),
    "_exclusive_copy": (SUPPRESS_OK,
        "0.0.30 C (ST-8) — the state door's aside copy: a partial aside is unlinked, then the "
        "exception is re-raised unchanged, so a torn copy is never read later as the kept bytes."),
})
_register("state.py", {
    "_door": (SUPPRESS_OK,
        "0.0.30 C (ST-8) — the SET_ASIDE temp write: the temp file is unlinked and the exception "
        "re-raised unchanged; the live file has not been touched yet (temp first, M21)."),
})
_register("briefing_cache.py", {
    "state_refused_lines": (SUPPRESS_OK,
        "0.0.30 C (ST-8) — the briefing's refused-state warning: a root the resolver cannot place "
        "has no store to list, and the briefing is never broken by its own warning. `mokata doctor` "
        "lists the same rows loudly."),
})
_register("govern/doctor.py", {
    "state_door_dirs": (SUPPRESS_OK,
        "0.0.30 C (ST-8) — choosing which directories to list for refused/aside state files. A root "
        "or optional surface the resolver cannot place has no files to list; two handlers, one type."),
})
_register("winacl.py", {
    "create_private_file": (SUPPRESS_OK,
        "0.0.28 C1 — cleanup-and-re-raise: a private file whose verification failed (or a Ctrl-C "
        "mid-verify) has its fd closed FIRST (Windows cannot unlink an open file) and the file unlinked, "
        "then the exception is re-raised unchanged. BaseException so an interrupt cleans up too."),
    "create_private_file.create": (SUPPRESS_OK,
        "0.0.28 C1 — the Windows handle is closed when wrapping it in a CRT fd fails, then re-raised; "
        "nothing is swallowed (the fd owns the handle once it exists)."),
    "_staged_create": (SUPPRESS_OK,
        "0.0.28 C1 — macOS staging: when linking the born-private file into place fails, its fd is "
        "closed and the exception re-raised; the stage's own cleanup runs in the `finally`."),
    "make_private_dir": (SUPPRESS_OK,
        "0.0.28 C1 — a private directory that could not be verified (or a Ctrl-C) is removed, then the "
        "exception is re-raised unchanged."),
})
_register("prompt.py", {
    "_console_answers": (DEGRADE_CLEAN,
        "0.0.29 H-a xplat — deliberate fail-CLOSED on Windows: a stream whose console cannot be asked "
        "(no kernel32, no handle, GetConsoleMode refused) is NOT a terminal, so the caller refuses "
        "with its own named message (`doctor --fix` says it needs an answer typed at a terminal)."),
})
# 0.0.29 lane G — `mcp_test_timeout` (baseline.py) and `_manifest_or_none` (mcp/server.py) were
# DELETED with the MCP baseline's wall clock (#82-1b); their rows went with them. The five below are
# the lane's new broad handlers.
_register("baseline.py", {
    "silence_seconds": (DEGRADE_CLEAN,
        "0.0.29 lane G — an unreadable `settings.baseline.silence_seconds` is the documented default "
        "(600 s); a knob is an optional change, never a reason a baseline cannot run."),
})
_register("govern/doctor.py", {
    "unused_settings_findings": (SUPPRESS_OK,
        "0.0.29 lane G (G-Q1) — informational: a manifest that cannot be read is reported by "
        "doctor's own manifest checks; this finding only names a left-over key, so it says nothing."),
})
_register("merge_gate.py", {
    "_spec_leg": (DEGRADE_CLEAN,
        "0.0.29 lane G — the decision store cannot be fingerprinted at judge time: the block says "
        "the spec legs' validity is UNKNOWN (with the exception's TYPE), which never passes. Broad "
        "because a store read can fail in any backend's way; every failure BLOCKS."),
})
_register("merge_spec.py", {
    "run_spec_leg": (DEGRADE_CLEAN,
        "0.0.29 lane G — the decision store cannot be fingerprinted before the leg: re-raised as "
        "`SpecLegError` naming the exception's TYPE; nothing is recorded, so the merge blocks."),
})
_register("session_save.py", {
    "save_session": (DEGRADES_LOUD,
        "0.0.29 lane G (#83) — each write (approach, progress, checkpoint) and the read-back is "
        "attempted on its own; a failure is RECORDED in `SaveResult.failed`, never swallowed: the "
        "reply is `ok:false`, `status:degraded`, names what is not on record and its remedy, and "
        "`SessionFlow` warns once. Broad so one failed write cannot abort the approval's."),
})
_register("brainstorm_impact.py", {
    "compute_impact": (DEGRADE_CLEAN,
        "Sets `degraded=True`, which the impact report renders as lowered confidence. This is the "
        "flag `spec_awareness.expand_touch_set` was NOT setting (see above) — same situation, and "
        "this module already got it right."),
    "_pinned_graph_tool": (SUPPRESS_OK,
        "0.0.21, REVIEW FINDING 3-1 — asks the LAYER which graph tool the committed manifest pins, "
        "which is ADOPTION rather than availability. Broad because the layer is duck-typed "
        "(`assess_impacts` declares `.blast_radius` as the only requirement) and the answer walks a "
        "manifest read, so it may raise anything. ⭐ Silence is correct and the DIRECTION is the "
        "justification, the same one `_reads_as_a_graph` carries: a layer that cannot say is a layer "
        "that did not say, so it reads as NOT adopted — which routes the user to `mokata graph "
        "adopt` (harmless for a repo that does have one) rather than to `mokata doctor` for a graph "
        "that may not exist. Nothing is masked: the degraded caveat comes from a different value and "
        "still rides the answer."),
    "_reads_as_a_graph": (SUPPRESS_OK,
        "0.0.21 stage 14, REVIEW FINDING B-F4 — the ONE reading of `layer.uses_graph`, replacing two "
        "with OPPOSITE defaults (True for the display caveat, False for the advice), which made the "
        "same object simultaneously 'a real graph' and 'no graph is wired' (§7g). Broad because the "
        "layer is duck-typed (`assess_impacts` declares `.blast_radius` as the only requirement), so "
        "`uses_graph` may be a property that raises anything at all. ⭐ Silence is correct and the "
        "DIRECTION is the justification: a layer that cannot say is a layer that did not say, so it "
        "reads as NO graph — which routes the user to `mokata graph adopt` (harmless for a repo that "
        "does have one) rather than to `mokata doctor` for a graph that may not exist. Nothing is "
        "masked: `degraded=True` follows from the same value and the caveat still rides the answer."),
})
_register("memory/intelligence.py", {
    "_field": (SUPPRESS_OK,
        "M-1/R9 (S2) — one provenance FIELD rendered as text for the gate's highlight block. The "
        "guarded call is `str(value)`, and the only way it raises is a value whose `__str__` does: "
        "a provenance dict is doc JSON, so it can be hand-edited, imported, or written by a build "
        "that modelled the field differently. It degrades to the literal word `unknown`, which is "
        "the module's honest answer for an absent fact anyway — so the failure mode and the "
        "no-data mode render identically, and neither overstates what mokata knows. Silence is "
        "right for the same reason as `_superseded_items`: this is the approval PROMPT being "
        "built, and a render that threw would deny the human the decision. Read-only — it computes "
        "nothing durable and mutates no item."),
})
_register("prior_art.py", {
    "_safe": (SUPPRESS_OK,
        "GR-PA — the per-query wrap for the prior-art step, the exact parallel of "
        "`review_graph.graph_verify`: ONE existing-implementations lookup failing skips just that "
        "query and the bounded, evidence-gathering pass continues. Prior art is ADVISORY and never "
        "the enforcement gate — the step-RAN gate refuses only a MISSING step, never a failed query, "
        "and the result's `tier` (+ empty `no prior art found via <tier>`) is honest about how hard "
        "mokata looked. So a skipped query is one fewer extend-candidate on a best-effort pass, not "
        "a silent wrong answer."),
})
_register("branch_protection.py", {
    "_read_json": (DEGRADE_CLEAN,
        "Moved here from `check_branch_protection` when the module was rebuilt into THREE states "
        "(0.0.18, 2026-08-17). Broad because it spans everything `gh` invocation can raise before a "
        "status exists. It swallows NOTHING: it returns `(read_ok=False, None, <the error>)`, and "
        "read_ok=False is the module's LOAD-BEARING signal, not a fallback — it is what routes the "
        "protection read into state 3, and what makes a failed CORROBORATING read a refusal. The "
        "error text is carried into the verdict and printed. ⚠ The reason this is (i) and not (ii) "
        "is exactly the reason the module was rebuilt: the old code turned this handler's result "
        "into `NOT safely protected`, i.e. it re-labelled an unreadable document as a read one. It "
        "now says 'unreadable' and the caller decides — never the other way round."),
})
_register("hook_cli.py", {
    "_record_in_loop_catch": (SUPPRESS_OK,
        "0.0.22 C2 (SL.S3) — records a BLOCK as an in-loop catch, inside gate-guard, just before "
        "the block is reported. The block stands whatever happens here; a lost record only makes "
        "the run's in-loop count smaller, which the rate states as a count, never as a verdict. "
        "A raise would turn a correct block into the gate's fail-open floor."),
    "_record_prompt_intent": (SUPPRESS_OK,
        "0.0.22 C1 — a wrapper around `run_intent.record_intent`, which emits its own degrade "
        "notice. This catch is for the import/parse fault around it, inside UserPromptSubmit, "
        "where a raise would eat the human's turn; silence leaves the gate at its pre-stage "
        "fail-open, never a block."),
    "_record_skill_intent": (SUPPRESS_OK,
        "0.0.22 C1 — the same, for the `Skill` arm of gate-guard (PreToolUse). The callee notes "
        "its own write fault; this catch keeps an import fault from failing the skill call."),
    "run_bind_main": (SUPPRESS_OK,
        "0.0.22 C1 — the PostToolUse run-bind hook's floor. The tool already ran; the callee "
        "(`bind_registered`) notes a failed write itself; anything else here (an unparseable "
        "envelope) leaves the gate exactly where it was, so exit 0 and silence lose no signal."),
})
_register("cli_commands/runviews.py", {
    "_print_review_yield": (SUPPRESS_OK,
        "0.0.22 C2 (SL.S3) — the opt-in `review-status --caught` figure, printed AFTER the gate's "
        "verdict line. A figure that cannot be read is omitted: the verdict above it is the gate "
        "and its exit code is already decided; a raise here would turn a passing gate into a "
        "crash over an informational line."),
    "cmd_progress_finish": (DEGRADES_LOUD,
        "0.0.22 C1 — the ship-completion event's CLI. A finish that could not be written PRINTS "
        "`did NOT record the finish — could not write it ({exc}). Nothing was written; the run "
        "still reads as unfinished.` and EXITS 1 — the `record-review` posture, not `mark`'s, "
        "because a finish is the record that the run is OVER and one that silently did not land "
        "is B-LIFE's bug one layer down. Broad because the append spans filesystem, locking and "
        "encoding faults; `{exc}` is echoed because this is a WRITE fault carrying no log content."),
    "cmd_progress_mark": (SUPPRESS_OK,
        "Two handlers: transient run-registry upkeep (commented 'registry upkeep never breaks "
        "recording a stage' — the stage IS recorded, only the index is best-effort), and one that "
        "PRINTS `could not record '{stage}' ({exc}); continuing`. REVIEW-FIX.R4 left the return-0 "
        "posture here DELIBERATELY while making its `record-review` sibling exit non-zero, and the "
        "code says why: a `stage_enter` moves a BADGE, a `review_verdict` is the GATE EVIDENCE ship "
        "refuses to proceed without. Losing the first costs a cosmetic; do not unify by symmetry."),
    "cmd_progress_record_review": (DEGRADES_LOUD,
        "REVIEW-FIX.R4 — was a (i): it printed `could not record the verdict ({exc}); continuing` "
        "and returned 0, so a review whose verdict was LOST exited GREEN and nothing reading the "
        "exit code could tell it from a recorded one. It now prints the shared "
        "`review_record_failed_line` — the failure, its CONSEQUENCE ('ship's review gate will BLOCK "
        "as if review never ran'), and the terminal remedy — and returns "
        "`RECORD_REVIEW_FAILED_EXIT` (1, not the cluster's gate-BLOCK 2; the reasoning is at the "
        "constant). Still broad, and still must not raise: appending to the shared JSONL spans "
        "filesystem, locking and encoding faults, and the review skill must not break on the act of "
        "writing down its own verdict. `{exc}` is echoed because this is a WRITE fault — it carries "
        "no log CONTENT, unlike the read path's (see `cmd_progress_review_status`)."),
    "cmd_progress_review_status": (DEGRADE_CLEAN,
        "Fail-CLOSED: returns 2, unchanged and non-negotiable — an unreadable gate can never let an "
        "unreviewed change ship. REVIEW-FIX.R4 fixed WHAT IT SAYS on the way out. It printed "
        "`review hasn't run — run /mokata:review first ({exc})`, which was two defects in one line: "
        "it named a remedy (re-run review) that cannot fix a log that will not read, and it echoed "
        "`{exc}` — a parse fault quotes the offending line, and a `review_verdict` line carries "
        "FINDINGS text, which may quote project content. It now prints the shared "
        "`review_read_error_message`/`_unblock` pair: fault named by KIND, located by PATH, no "
        "`{exc}`. Broad because the span reaches surface load, run resolution (session registry + "
        "`state/` probing) and a JSONL scan across three OSes. This handler covers only a read that "
        "RAISED; the unreadable/damaged-log distinction itself lives in `ship_review_gate`, so both "
        "surfaces get the same two answers from one place."),
    "cmd_windows": (SUPPRESS_OK,
        "Degrade-clean self-registration + a one-time worktree OFFER. The rows still list; the offer "
        "is advisory (P14) and asserts nothing when absent."),
})

_register("vault.py", {
    "_record_integrity_failure": (DEGRADES_LOUD,
        "DB.S9 — the audit record of a vault artifact that failed its content-hash check at pull. "
        "The REFUSAL is not in this handler: `vault_pull` raises `VaultError` regardless, and "
        "nothing is ever copied, so a swallow here can never turn a caught tamper into a served "
        "one. What it protects is the write TO the ledger, which may legitimately be impossible — "
        "`team join` hash-verifies a vault at a ref that is often a read-only or foreign checkout "
        "with no writable `.mokata/temp_local/`. Failing the pull because we could not write our "
        "own audit note would be the tail wagging the dog. Broad because the ledger's append path "
        "spans OSError (read-only fs, permissions), a corrupt sidecar counter, and a torn tail — "
        "and the ONE thing that must not happen is a novel exception class from the audit trail "
        "masking the integrity refusal with a stack trace. Loud: `note_degraded('vault', ...)` "
        "names the artifact and says the refusal still stands and nothing was copied."),
})


# ------------------------------------------------------------- GR.S4: the graph FRESHNESS contract
# Freshness is a READ-TIME enhancement (doc 85: no watcher, no daemon). Its whole contract is that
# it NEVER breaks a query and NEVER blocks a tool call — so every handler here is a best-effort
# transient-run-state / observability swallow, EXCEPT the one top-level reconcile guard, which is
# LOUD (a broken freshness reconcile could mask staleness, and that must not be a secret).
_register("knowledge/freshness.py", {
    "FreshnessController.ensure_fresh": (DEGRADES_LOUD,
        "The ONE top-level freshness guard. A crashed reconcile means the answer may not reflect "
        "the latest edits — the query STILL proceeds (freshness never blocks a query), but it says "
        "so once via `note_degraded('graph-freshness', UNREACHABLE)`. Broad because a reconcile "
        "spans git probes, StateStore I/O, and backend refresh — any of which may fail novelly, and "
        "none may become a reason a query can't answer."),
    "mark_dirty": (SUPPRESS_OK,
        "The PostToolUse ASYNC OBSERVABILITY append (doc 85). Its contract IS 'never raises, never "
        "blocks' — a failed dirty-set append just means the next query reconciles via the HEAD/mtime "
        "path instead. Silence is the correct loudness for the async lane."),
    "git_changed_since": (SUPPRESS_OK,
        "A degrade-clean git probe → [] on any error. [] means 'no changes detected via git'; the "
        "cold-walk baseline + dirty-set still catch edits, so a missing/broken git never masks "
        "staleness — it just narrows which signal caught it."),
    "stale_against": (SUPPRESS_OK,
        "0.0.21 stage 14, REVIEW FINDING A3 — the never-raising staleness predicate. `is_stale` ends "
        "in `file_fingerprint(ab)`, which OPENS the file, so an INDEXED but unreadable path (a "
        "`*.py` symlink to a directory, a mode-000 file) raised `IsADirectoryError` straight out of "
        "`_reconcile`; `ensure_fresh` then recorded a degrade and returned a silent `fresh=True` on "
        "every pass. ⭐ Silence is correct and the swallow is the ANSWER, not a loss: a read fault "
        "means 'cannot hash', and the handler returns stale=True unless the baseline already records "
        "the path as UNFINGERPRINTABLE — so a newly-broken path is REPORTED once and an already-"
        "reconciled one does not loop. A narrower catch would have to enumerate every OS error every "
        "platform can raise on every unreadable thing, and getting that list wrong fails OPEN into "
        "the crash this replaced. `is_stale` itself is deliberately unchanged — it is correct for "
        "its own callers (§7g)."),
    "git_untracked": (SUPPRESS_OK,
        "Same contract as `git_changed_since`, and the same reason: a degrade-clean git probe → [] "
        "on any error, which is ALSO the correct answer in a non-git tree (0.0.21 stage 14 Fix C). "
        "[] narrows which signal catches a brand-new file; it never asserts one is absent."),
    "_sid": (SUPPRESS_OK,
        "Session-id resolution falls back to 'default' if identity can't be resolved — cosmetic "
        "scoping of a transient run-state file; nothing is lost."),
    "_resolve_session": (SUPPRESS_OK,
        "0.0.21 stage 14 (Fix A, moved here by REVIEW FINDING A1) — asks `run_resolver` which run "
        "this caller is in so the hook's dirty-set and the reader's drain land on the SAME key. THE "
        "ONE body behind `resolve_freshness_session` (a caller's pin ⇒ the EXPLICIT rung) and "
        "`resolve_harness_session` (Claude Code's session id ⇒ the BOUND rung's input); they differ "
        "in one argument and that argument is the difference between signal 1 working and signal 1 "
        "being dead, so they are two entry points over one implementation rather than two copies "
        "(§7f/§7g). Broad because the ladder reads the StateStore, the registry and the environment, "
        "any of which may fail novelly. ⭐ Silence is correct HERE and only here: the fallback is "
        "not a guess, it is the `unbound` basis, and `_reconcile` renders a note whenever an "
        "in-harness record is filed under a key this process is not reading. So the swallow loses "
        "nothing — the caller is told by a different channel, which is the whole point of returning "
        "a basis rather than just an id (§7g)."),
    "FreshnessController._advance_baseline": (SUPPRESS_OK,
        "0.0.21 stage 14 (Fix B) — records the fingerprint of paths just reconciled so an ungated "
        "signal 2 does not re-report the same uncommitted edit forever. Broad because it stats and "
        "hashes arbitrary working-tree paths that may vanish mid-pass. ⭐ The failure is SAFE BY "
        "DIRECTION: a baseline that cannot be written costs a REDUNDANT REBUILD on the next query, "
        "never a missed edit — it fails toward doing more work, not toward answering stale. That "
        "asymmetry is why silence is right rather than a notice nobody can act on."),
    "FreshnessController._anchor_signal": (SUPPRESS_OK,
        "H-6 S2 — the code-anchor tripwire's input. It degrades to NO anchor signal, which is "
        "byte-identical to the pre-H-6 reconcile: the other three signals (dirty-set, HEAD, cold "
        "walk) still land, and a test pins exactly that rather than the weaker 'it still answers' "
        "(which `ensure_fresh`'s own DEGRADES_LOUD handler above would satisfy on its own — but "
        "only by ABANDONING a dirty-set `drain_dirty` has already consumed, losing the edit it "
        "named). Silent because the outcome is the ABSENCE of a fourth signal, not a wrong answer, "
        "and because `ensure_fresh` is already the loud voice for a reconcile that genuinely broke. "
        "Broad because the frame spans a JSON read, file hashing and a bounded scan, and none of "
        "those failures changes what the caller should do."),
    "FreshnessController._store": (SUPPRESS_OK,
        "Lazily resolves the transient StateStore; None ⇒ freshness simply doesn't persist state "
        "(byte-identical to no freshness). GR.S1-cache precedent."),
    "FreshnessController._load_state": (SUPPRESS_OK,
        "A torn/absent transient state file → a fresh FreshnessState (cold start re-seeds). Same "
        "silent-rebuild contract as the AST edge cache."),
    "FreshnessController._save_state": (SUPPRESS_OK,
        "Best-effort transient run-state write; a failure → the baseline isn't advanced and the next "
        "query re-reconciles. Never fatal (GR.S1-cache precedent)."),
    "FreshnessController._load_index": (SUPPRESS_OK,
        "A torn/absent transient cold-baseline index → None (rebuilt on the next cold start). "
        "Best-effort transient run-state."),
    "FreshnessController._save_index": (SUPPRESS_OK,
        "Best-effort transient write of the cold-baseline index; a failure only means the out-of-band "
        "recheck lacks a baseline this instance — the dirty-set/HEAD path still reconciles."),
    "FreshnessController._cold_walk": (SUPPRESS_OK,
        "Best-effort baseline seed. A failed walk → no baseline + no forced rebuild; fresh backend "
        "instances still re-parse changed files via the mtime-keyed on-disk cache, so staleness is "
        "not masked."),
    # `FreshnessController.for_root` was DELETED at 0.0.21 stage 14 Fix C (zero callers in src/
    # AND in tests/ — this register entry was the only thing in the repo that mentioned it, which
    # is §7i: a guard describing a handler nobody reaches grades nothing). Its entry went with it.
    "FreshnessController.for_surface": (SUPPRESS_OK,
        "Construction guard: an unreachable run-state surface → None, so freshness doesn't engage "
        "(byte-identical). Never a reason a layer can't be built."),
    "FreshnessController.recheck_after_answer": (SUPPRESS_OK,
        "Best-effort out-of-band catch (∝ result size). A failure → no requery; the dirty-set + HEAD "
        "reconcile still cover the common cases, so this never blocks or crashes a query."),
    "_invalidate_ast": (SUPPRESS_OK,
        "Per-backend best-effort AST invalidation; a failure leaves that one backend uninvalidated "
        "(its own mtime-keyed cache still re-parses on a fresh instance). Never fatal."),
    "_refresh_graph": (SUPPRESS_OK,
        "Best-effort proactive graph re-index; a failure returns False ⇒ `_rebuild` sets "
        "`answer_from_floor` and the AST-floor note is emitted downstream (the degrade IS announced, "
        "just not here)."),
})

_register("knowledge/graph_backend.py", {
    "CodeReviewGraphBackend.refresh_index": (SUPPRESS_OK,
        "GR.S4/GR.S2(k) proactive re-index. Degrade-clean → False, which the freshness controller "
        "treats as a rebuild failure ⇒ answer from the AST floor with a LOUD note (announced there, "
        "not swallowed here). Broad because the client's refresh spans subprocess/transport errors."),
    "CodeReviewGraphBackend.supports_kind": (SUPPRESS_OK,
        "CRG-NAV capability PROBE, not an operation: it asks an adopted client whether its interface "
        "maps a kind. It cannot hide a real failure — the fallback is the PERMISSIVE answer (True), "
        "which sends the query down the ordinary graph path where a genuine failure IS loud "
        "(BackendError → `note_degraded` in `_run`). Broad because the client is third-party."),
})

_register("knowledge/layer.py", {
    "_graph_failure_summary": (SUPPRESS_OK,
        "0.0.26 O15 — the secret check on the bounded cause the code-graph DEGRADED line now "
        "carries (which binary, and why). Fail CLOSED: when the scanner cannot be imported or "
        "raises, the cause is WITHHELD (the type name only) rather than shown unchecked — the "
        "`_McpStdioSession._stderr_tail` rule. The degrade itself is still announced."),
    "make_graph_scorer": (DEGRADE_CLEAN,
        "0.0.26 O12 — the ONE freshness reconcile before the live graph tier's lookups (it ran per "
        "token inside `_run`, whose rule this keeps: freshness never breaks a query). Unreadable "
        "freshness -> the lookups run as `_run`'s own floor would; a failed lookup still raises the "
        "`code-graph` degrade notice below."),
    "graph_index_line": (SUPPRESS_OK,
        "0.0.26 O13 (F2) — the status/doctor sentence for a graph whose index is building / unbuilt "
        "/ failed. A status read that fails returns None, and the caller prints its ordinary line "
        "for the backend that is wired; the index state is also read independently by the query "
        "path (which notes it on every floor answer) and by `mokata graph build`."),
    "KnowledgeLayer.pinned_graph_tool": (SUPPRESS_OK,
        "0.0.21, REVIEW FINDING 3-1 — the committed manifest's pinned graph tool, i.e. ADOPTION as "
        "opposed to the AVAILABILITY `uses_graph` answers. Broad because it is a file read plus a "
        "JSON parse plus a schema-shaped lookup, any layer of which can raise on an exotic or "
        "half-written manifest, and this property is read from inside a LENS — a raise here would "
        "propagate out of a blast-radius computation and be relabelled as a query fault, which is a "
        "worse answer than None. ⭐ None reads as NOT adopted, and that direction is the "
        "justification: it routes the user to `mokata graph adopt`, harmless for a repo that does "
        "have a graph, rather than to `mokata doctor` for one that may not exist. Nothing is masked "
        "— `mokata doctor` and `mokata graph status` read the manifest directly and report a broken "
        "one loudly."),
    "_supports_kind": (SUPPRESS_OK,
        "The layer-side half of the SAME CRG-NAV capability probe. Identical reasoning: it fails "
        "PERMISSIVE (assume the backend answers), so nothing is skipped silently — the query still "
        "runs and any real failure is announced by the loud degrade path below it."),
    "KnowledgeLayer._run": (SUPPRESS_OK,
        "Belt-and-braces around `ensure_fresh`, which is ITSELF the registered loud guard and never "
        "raises — so this is effectively unreachable; if freshness somehow raised, the query still "
        "answers (freshness never blocks a query)."),
    "KnowledgeLayer.semantic": (SUPPRESS_OK,
        "Same belt-and-braces around the already-guarded `ensure_fresh` on the semantic path."),
    "graph_structure_line": (SUPPRESS_OK,
        "The GR.S4 briefing structure line is a nicety — any failure → None, i.e. the line is absent "
        "and the briefing is byte-identical. A cosmetic derivation, never load-bearing."),
})

_register("hook_cli.py", {
    "dirty_track_main": (SUPPRESS_OK,
        "GR.S4 PostToolUse ASYNC OBSERVABILITY hook. By contract (doc 85) it NEVER blocks and NEVER "
        "fails a tool call — the outer `except` IS the exit-0 floor. A failed dirty-set append just "
        "means the next query reconciles via the HEAD/mtime path instead. Silence is the correct "
        "loudness for the async lane (mirrors `session_start`/`statusline`)."),
    "user_prompt_submit_main": (SUPPRESS_OK,
        "H-1a UserPromptSubmit ASYNC CONTEXT-INJECTION hook, and the ONE place where the usual D5 "
        "answer (`note_degraded`, so the fallback stops being a secret) is the WRONG one. The "
        "asymmetry is the event: this hook fires on EVERY prompt the human submits, so a notice "
        "here is not one line about a broken subsystem, it is a line in the human's transcript "
        "every single turn — and the thing being announced is that a turn got LESS context than "
        "it could have, never that a guarantee was broken. Nothing is enforced here and nothing "
        "the user relies on is lost: mokata's rules are still enforced by the gates, and the "
        "SessionStart briefing still carries the always-on set. Compare `gate_guard_main`, which "
        "IS loud for the opposite reason — a gate failing open enforces NOTHING while the badge "
        "says governance is on, which is a lie in the proof (P16). The outer `except` is also the "
        "FAIL-OPEN floor itself: on this event a non-zero exit does not block a tool call, it "
        "eats the human's turn, so every arm must reach `return 0`."),
})

_register("knowledge/anchor_fingerprints.py", {
    "read_record": (SUPPRESS_OK,
        "H-6 S1. Absent, unreadable and malformed all mean ONE thing to every caller — there is no "
        "baseline — and the module's central rule (decision #6, `memory.staleness.is_stale`'s "
        "direction) is that no baseline is NO OPINION. So the degrade is not a quieter version of "
        "the answer, it IS the answer: every anchor declines, no proposal is raised and no approval "
        "is refused. Nothing is lost that a human relies on, because the thing lost is a claim "
        "mokata would otherwise have had no evidence for. Broad because a corrupt JSON file, a "
        "permission error and a torn read are indistinguishable from the reader's side and none is "
        "nameable in a way that would change the outcome."),
    "_defining_paths": (SUPPRESS_OK,
        "The SYMBOL arm's graph read. A client/process failure yields `DECLINE_GRAPH_FAILED`, and "
        "the decline is REPORTED on the verdict rather than swallowed — `AnchorVerdict.reason` "
        "carries it to whichever surface asked. This is `memory/grounding.py` (`_check_symbol`)'s fail-OPEN rule, "
        "which is a governing contract rather than a degrade: mokata never manufactures a "
        "'this code moved' claim from a graph that could not answer. A `note_degraded` here would "
        "fire on every adopted-graph hiccup for a feature whose correct behaviour in that case is "
        "to say nothing at all."),
    "evaluate_anchors": (SUPPRESS_OK,
        "Per-anchor isolation on a batch read: one anchor that blows up must not cost the other "
        "anchors their verdicts. The failure is NOT silent — it becomes a DECLINED verdict carrying "
        "the exception text in `reason`, which is the same channel every other decline uses, and "
        "the surfaces above render it."),
    "record_anchors": (SUPPRESS_OK,
        "Derived bookkeeping on a read path — the `knowledge.freshness.mark_dirty` / "
        "`injection_ledger.record_injected` pattern, same class of transient-directory state. A "
        "failed mint degrades to 'no baseline for this anchor', which by decision #6 means the "
        "anchor declines: strictly the pre-H-6 behaviour, never a wrong claim. Announcing it would "
        "put a line in the human's transcript about a bookkeeping miss whose entire consequence is "
        "one more session with nothing to compare against."),
})

_register("injection_ledger.py", {
    "_sid": (SUPPRESS_OK,
        "Identical to `knowledge.freshness._sid`, which this module's whole shape is copied from, "
        "and registered for the same reason: resolving the session identity is a LOOKUP with a "
        "documented floor (`\"default\"`), so a failure is not a degraded capability — it is the "
        "fallback bucket the function already promises. There is nothing to announce."),
    "record_injected": (SUPPRESS_OK,
        "H-1a S4 bookkeeping on the async context-injection lane. A ledger write that fails "
        "degrades to \"we don't know what was injected this session\", whose entire consequence is "
        "that one item may be injected twice — the exact state this feature exists to improve on, "
        "and strictly no worse than not having the ledger at all. Announcing it would put a line "
        "in the human's transcript, potentially every turn, about a bookkeeping miss that costs "
        "them one duplicated memory line. Mirrors `knowledge.freshness.mark_dirty`, the same "
        "pattern on the same class of transient run-state."),
})

_register("bootstrap.py", {
    "_ranked_injection_items": (DEGRADE_CLEAN,
        "JIT-RECALL-STAMP-SEAM (2026-08-01), made LOUD by R6 (0.0.27 TIERED-RECALL-SILENT-OFF). A "
        "downgrade between two working routes: the tiered stack (`recall_relevant(stamp=False, "
        "kinds=…, exclude_ids=…)`) is an upgrade over the Jaccard floor (`jit_recall`); if it "
        "raises, the floor still returns the pack. It is broad for the reason the tiers below it "
        "are (a psycopg driver error is an OPTIONAL extra, not nameable at module scope; a sqlite3 "
        "error mid-migration; a duck-typed store; a doc decode). WHERE THE SIGNAL COMES OUT: the "
        "handler appends `bootstrap.TIERED_RECALL_FALLBACK_NOTE` (naming the exception class) to "
        "the pack's ranking notes, so the turn is TOLD its memory was ranked by keywords only. It "
        "was silent before R6, and a long session lost the tiered ranking on every turn unseen "
        "(`test_r6b_tiered_recall_long_session`)."),
    "build_injection": (SUPPRESS_OK,
        "H-1a's per-turn recall pack, and it shares its reasoning with — and is the OTHER HALF of "
        "— `hook_cli.user_prompt_submit_main` (see that entry). One thing worth stating separately: "
        "the memory-read failure this swallows is ALREADY announced loudly on the surface that owns "
        "it. `bootstrap._always_on_rule_lines` calls `note_degraded('memory-rules', …)` when the "
        "store cannot be read at SessionStart — the loudest degrade in the codebase, and rightly, "
        "because there it means the project's guardrails are not being applied. Repeating it here "
        "would not add information; it would add it ONCE PER PROMPT until the user stops reading "
        "the channel, which is how a warning that matters gets tuned out before the day it does. "
        "The pack degrades to EMPTY, the hook then emits no channel at all, and the turn proceeds "
        "exactly as it did before H-1a existed."),
    "_graph_structure_line": (SUPPRESS_OK,
        "The briefing wrapper for the GR.S4 structure line: None on any failure ⇒ absent line, "
        "byte-identical briefing. The briefing must never crash on a cosmetic addition."),
    "_wiring_drift_line": (SUPPRESS_OK,
        "DOC-ONBOARD. The briefing wrapper for the stale-wiring advisory: None on any failure ⇒ "
        "absent line, byte-identical briefing — the same shape (and the same reasoning) as "
        "`_graph_structure_line` directly above. Nothing is lost that the user relies on: the "
        "verdict it renders is `hook_wiring.wiring_drift`, which is itself never-raise, and the "
        "SAME verdict is carried by `mokata doctor --wiring` and the `status` MCP tool — so a "
        "swallow here costs one advisory line on one of three surfaces, never the answer. "
        "Broad because it spans settings.json parsing + `shutil.which` probing + the harness "
        "expectation import."),
})



# 0.0.23 lane D (D1/D4) — the develop-time per-turn evidence and the advisory spec anchors. Every one
# of these sits on a path that only ever ADDS context or an ADVISORY: none guards a write, a gate
# verdict, or a durable read a human relies on.
_register("engine/live_evidence.py", {
    "reverify_consumers": (SUPPRESS_OK,
        "0.0.23 D1 (LIVE-EVIDENCE) — one live blast_radius query (and its remedy) per target on the "
        "per-turn hook. A query that raises is omitted AND marks the STALE half undecidable for the "
        "turn (`complete = False`), so a failure can only remove findings, never invent one."),
    "run_in_develop": (DEGRADE_CLEAN,
        "0.0.23 D1 — the emitted-spec existence probe; unreadable reads as 'not in develop', which "
        "means no evidence lines this turn (the pre-D1 pack), never a wrong one."),
    "develop_turn_lines": (SUPPRESS_OK,
        "0.0.23 D1 — the per-turn develop evidence (approach/spec reads, lazy layer build, the "
        "`extra` hook, the outer floor). The UserPromptSubmit lane only ever adds context and must "
        "never eat the human's turn (H-1a's own floor, same reasoning)."),
})
_register("engine/spec_anchor.py", {
    "derive_anchors": (SUPPRESS_OK,
        "0.0.23 D4 (SPEC-ANCHOR S1) — anchors are ADVISORY locations derived from brainstorm "
        "artifacts; an unreadable handoff contributes none and the spec emits exactly as before. "
        "Anchors never gate an emit (the row's non-goal)."),
})
_register("engine/emit.py", {
    "_approved": (DEGRADE_CLEAN,
        "0.0.23 D4 — the approved-approach read that feeds anchor derivation ONLY. None means no "
        "approach-derived anchors; every gate that needs the approach reads it itself."),
    "structural_backend_available": (DEGRADE_CLEAN,
        "0.0.23 D4 (S3) — whether to WARN on an anchorless AC. Unknown reads as False: the quiet "
        "direction for an advisory that can never block."),
})
_register("hook_cli.py", {
    "_worktree_briefing": (SUPPRESS_OK,
        "0.0.26 P31 — the SessionStart worktree line (bind / EnterWorktree instruction). The "
        "briefing must start without it; the GATE still refuses a main-checkout edit under "
        "`always`, and says how to enter the worktree, so nothing is silently unenforced."),
})
_register("hook_cli.py", {
    "_develop_evidence": (SUPPRESS_OK,
        "0.0.23 D1 — the session→run claim + develop evidence on the per-turn hook. Fail-open to "
        "no evidence lines; the memory pack is unaffected (bounded separately)."),
})
_register("mcp/tools_spec.py", {
    "spec_emit": (SUPPRESS_OK,
        "0.0.23 D4 — the advisory anchor derivation before the completeness gate. A failure leaves "
        "the author's anchors as sent; the gate, the consent boundary and the commit are untouched "
        "(the committer derives again)."),
})

# 0.0.23 D5 (SQ.S1 + SQ-REGRESS) — the spec-quality battery and its loop bookkeeping.
_register("engine/spec_quality.py", {
    "_rules": (DEGRADES_LOUD,
        "0.0.23 D5 — the rules member could not run: it returns an ADVISORY finding that says so "
        "('not verified') on the battery's own output, never a silent all-clear."),
    "_failure_modes": (DEGRADE_CLEAN,
        "0.0.23 D5 — a handoff the pre-mortem cannot read has no probes; the structural and "
        "coherence members still run against it."),
    "cycles_so_far": (DEGRADE_CLEAN,
        "0.0.23 D5 — an unreadable loop counter reads as 0 cycles (a read-only view)."),
    "_record_quality": (DEGRADES_LOUD,
        "0.0.23 D5 — the cycle's audit row; a failure goes through `note_persist_failure` (the "
        "same channel as `mark_emitted`), and the verdict stands."),
    "_record_regress": (DEGRADES_LOUD,
        "0.0.23 D5 — the regression's audit row; the checkpoint roll-back already landed, and a "
        "lost row is said through `note_persist_failure`."),
    "quality_gate": (DEGRADE_CLEAN,
        "0.0.23 D5 — the approved-approach read; none on record means the battery runs as for a "
        "standalone spec (structural + rules), exactly the supported standalone path."),
    "_bump": (SUPPRESS_OK,
        "0.0.23 D5 — the loop counter write (observability). Unwritable means the loop never "
        "escalates on its own; the blocking findings still block, so nothing is let through."),
})
_register("engine/emit.py", {
    "run_quality_gate": (DEGRADE_CLEAN,
        "0.0.23 D5 — the rules member's inputs (spec corpus, memory decisions). Unreadable means "
        "an empty input to an ADVISORY member; no blocking member depends on them."),
})
_register("tour.py", {
    "_graph_built": (SUPPRESS_OK,
        "0.0.30 D (FR-3) — a status read that decides whether the tour ASKS the built graph. False "
        "means the lexical floor answers, and the tour's basis line names the floor, so the "
        "degraded answer is never presented as the graph's."),
    "_graph_label": (SUPPRESS_OK,
        "0.0.30 D (FR-3) — the tour's basis LABEL only: an unreadable build status leaves the "
        "ordinary 'not built' label with the fix door's command; nothing is answered from it."),
    "_graph_callers": (DEGRADES_LOUD,
        "0.0.30 D (FR-3) — a built graph that fails to answer is a real failure: `note_degraded` "
        "says so once on stderr and the tour falls back to the lexical floor, labelled as such."),
})
_register("quiet_spawn.py", {
    "spawn_jobbed": (SUPPRESS_OK,
        "0.0.28 lane B round 2 (verifier M1) — cleanup-then-re-raise: if the Jobbed handle cannot be "
        "built after the process exists (a kqueue at EMFILE, a Ctrl+C), the door ends what it started "
        "(closes the job, kills the group/process through signal_group/signal_pid, reaps it) and "
        "re-raises unchanged. BaseException because an interrupt there must not leave an orphan "
        "either. Nothing is swallowed. 0.0.29 lane B: the Popen→registration window is also a "
        "critical window — a second Ctrl-C delivered as it closes ends the tree just registered "
        "(`tree.close()`) and re-raises."),
    "_hold": (SUPPRESS_OK,
        "0.0.29 lane B (moved out of `spawn_jobbed`, same rule): cleanup-then-re-raise — a start "
        "the lifeline shim refused, a Jobbed that cannot be built, a Job Object Windows refuses: "
        "the door ends and reaps what it started, then re-raises unchanged. Nothing is swallowed."),
    "end_all": (SUPPRESS_OK,
        "0.0.29 lane B R-B6 — the MCP server's exit path ends every door tree it still holds. One "
        "tree's close failing (`close` itself never raises; this is the backstop) must not leave "
        "the next tree running: an exit path ends what it can."),
})

class TestTheSweepIsComplete(unittest.TestCase):
    """Every broad handler in src/ is classified. A new one that nobody classified FAILS."""

    def test_every_broad_handler_is_registered(self):
        sites = broad_handlers()
        unregistered = sorted(set(sites) - set(REGISTER))
        detail = "\n".join(
            f"    {rel}:{qual}  (line {sites[(rel, qual)][0][0]})" for rel, qual in unregistered)
        self.assertEqual(
            unregistered, [],
            "UNREGISTERED BROAD HANDLER(S) — a new `except Exception` appeared in src/ and nobody "
            "said what it is.\n\n" + detail + "\n\n"
            "Decide, then register it in test_d5_sweep_register.py:\n"
            "  * can a REAL failure pass through it unannounced? → it is a SILENT DEGRADE. Give it "
            "a `degrade.note_degraded(...)` notice (the fallback still falls back — it just stops "
            "being a secret) and register it DEGRADES_LOUD.\n"
            "  * is a narrower class the honest contract? → narrow it, and it leaves this sweep.\n"
            "  * is silence genuinely correct (cleanup, a cosmetic, a callee that never raises)? → "
            "register it SUPPRESS_OK with the reason.\n"
            "Do NOT add an entry just to turn CI green.")

    def test_the_register_carries_no_stale_entries(self):
        """A justification for a handler that no longer exists is a lie (the SI.6 rule)."""
        sites = broad_handlers()
        stale = sorted(set(REGISTER) - set(sites))
        self.assertEqual(stale, [],
                         f"these registered handlers no longer exist — remove them: {stale}")

    def test_every_entry_carries_a_justification(self):
        for key, (kind, why) in REGISTER.items():
            self.assertIn(kind, (DEGRADE_CLEAN, DEGRADES_LOUD, NARROW_IS_HONEST, SUPPRESS_OK))
            self.assertTrue(why.strip(), f"{key} has no justification")

    def test_there_are_no_bare_excepts(self):
        """`except:` also catches KeyboardInterrupt and SystemExit — it does not merely hide a bug,
        it makes the process unkillable at that line. There were zero at the head of D5; there must
        be zero after it."""
        sites = broad_handlers()
        bare = sorted(k for k, v in sites.items() if any(kind == "bare" for _line, kind in v))
        self.assertEqual(bare, [], f"bare `except:` — name the exception: {bare}")

    def test_BaseException_is_only_ever_cleanup_that_re_raises(self):
        """The only honest use: remove a temp file on the way out, then `raise`. Anything else that
        catches BaseException is swallowing a Ctrl-C."""
        sites = broad_handlers()
        for (rel, qual), handlers in sorted(sites.items()):
            for _line, kind in handlers:
                if kind == "BaseException":
                    self.assertEqual(
                        REGISTER[(rel, qual)][0], SUPPRESS_OK,
                        f"{rel}:{qual} catches BaseException — that is only ever correct for "
                        f"cleanup-then-re-raise")


class TestTheAuditReport(unittest.TestCase):
    """Prints the disposition of every broad handler. Runs in CI on every push, so the real numbers
    are in the output every time — including the ones we did not like."""

    def test_the_audit_report(self):
        sites = broad_handlers()
        total = sum(len(v) for v in sites.values())
        buckets = {DEGRADE_CLEAN: [], DEGRADES_LOUD: [], NARROW_IS_HONEST: [], SUPPRESS_OK: []}
        for key in sorted(sites):
            kind = REGISTER.get(key, ("?", ""))[0]
            if kind in buckets:
                buckets[kind].append(key)

        titles = {
            DEGRADE_CLEAN: "(i)   DEGRADE-CLEAN — already says so (prints / verdict / contract)",
            DEGRADES_LOUD: "(ii)  DEGRADES LOUD — was SILENT; D5 gave it a classed notice",
            NARROW_IS_HONEST: "(iii) BROAD IS HONEST — the real class is an optional, lazily "
                              "imported dep",
            SUPPRESS_OK: "(iv)  SUPPRESS-OK — silence is correct (cleanup / cosmetic / never-raises)",
        }
        lines = ["", "=" * 78,
                 f"D5 SWEEP — every broad exception handler in src/  [{total} handlers, "
                 f"{len(sites)} sites]", "=" * 78]
        for kind in (DEGRADES_LOUD, DEGRADE_CLEAN, NARROW_IS_HONEST, SUPPRESS_OK):
            lines.append(f"\n{titles[kind]}  [{len(buckets[kind])}]")
            for rel, qual in buckets[kind]:
                lines.append(f"    {rel}:{qual}")
        print("\n".join(lines))
        self.assertTrue(buckets[DEGRADES_LOUD], "D5 fixed at least one silent degrade")


if __name__ == "__main__":
    unittest.main()
