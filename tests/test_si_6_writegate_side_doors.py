"""SI.6 — close the WriteGate side doors, and PROVE there are no others (0.0.13, final SI stage).

Three doors stood open around the universal gate. Each is a path where mokata's central claim —
"every durable write is human-gated, secret-scanned and audited" (P2/I1/I3) — was simply FALSE:

  C1 · `apply_consolidation` (= 52 M-6) ran its OWN bare confirm and then wrote. It was the last
       durable memory writer that never entered the WriteGate: no secret-scan (a merged, edited or
       summarized value could carry a credential straight into the store), no `write_gate` ledger
       record, and no WritePolicy seam. TM.S5c had already routed its writes journal-first, which
       made it LOOK governed — it was journalled, but never *gated*.

  C2 · `memory_export` was human-gated (SI.3) but never SCANNED. Export is the classic exfiltration
       surface (P23): it assembles the whole active memory corpus into a file built to be COMMITTED
       and handed to a teammate. A secret that reached memory through any unscanned path — and
       before this stage, C1 was exactly such a path — was copied out verbatim. The hole was on BOTH
       surfaces: the MCP tool called `export_memory(store, dest=...)` directly instead of
       `_gated_write`, and the CLI wrote the file with no gate, no scan and no ledger entry at all.
       (The two doors compose: C1 plants it, C2 exfiltrates it.)

  C3 · migrate's per-item WriteGate + secret hard-block already existed (37R). What did NOT was the
       funnel: a `postgres` destination is the SHARED team memory table, which the journal +
       single-flusher + CAS funnel owns, and migrate wrote it with `dest.put` — a bare
       `INSERT ... ON CONFLICT DO UPDATE` that does not bump `revision`. That bypassed CAS in BOTH
       directions: it silently clobbered a teammate's concurrent change, AND it left the row's
       revision stale, so a later flush's compare-and-set would match a revision that no longer
       described the doc and overwrite the migrated value in turn. A direct write did not merely
       skip the invariant — it corrupted it for every other writer.

And then the part that matters more than any of the three: THE ZERO-BYPASS AUDIT (`TestZeroBypass`).
A fix for three known doors is worth little if a fourth can be added next week. The audit sweeps
EVERY durable-write call site in `src/` and forces each into one of three registers — gated,
ungated-by-design (with its reason), or a KNOWN, FILED bypass. An unregistered writer FAILS. This is
the SI.4 AST-guard pattern (`TestEveryWriteRequestNamesItsWriter`), and it exists for the same
reason: K3 died as dead code because nothing structurally prevented it, and the C1 door stood open
for six stages because nothing structurally noticed it.

The audit is deliberately NOT a green light. It reports what is true, and what is true today is that
a cluster of CLI/bootstrap writers (init, harness setup, reset, stack export/import) still bypasses
the gate entirely. Those are REGISTERED, not excused — see `KNOWN_BYPASS`. Making the audit look
green by calling them "by design" would be exactly the overclaim doc 85 forbids.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import ast
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import _writegraph                                                 # noqa: E402
from mokata import team_journal                                    # noqa: E402
from mokata.config import Surface                                  # noqa: E402
import _support                                                    # noqa: E402
from mokata.govern.ledger import AuditLedger                       # noqa: E402
from mokata.init import init_repo                                  # noqa: E402
from mokata.memory import (MemoryItem, MemoryStore, SQLiteBackend,  # noqa: E402
                           export_memory, export_payload)
from mokata.memory.consolidation import (MERGE, PRUNE, SUMMARIZE,  # noqa: E402
                                         ConsolidationProposal)
from mokata.memory.migrate import (batch_digest, item_digest,      # noqa: E402
                                   migrate_memory)

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "mokata")


def fake_secret() -> str:
    """The canonical AWS-docs example key, assembled at RUNTIME.

    mokata's own secret-guard PreToolUse hook blocks writing a file that carries a secret literal, so
    a test for the secret hard-block cannot spell one out. Dogfooding (the SI.4 convention)."""
    return "AKIA" + "IOSFODNN7" + "EXAMPLE"


def _repo(d):
    init_repo(root=d, profile="standard", assume_yes=True, out=lambda *_a: None)
    return Surface.load(d)


def _store(d, ledger=None):
    surface = _repo(d)
    store = MemoryStore.from_surface(surface)
    if ledger is not None:
        store._ledger = ledger
    return surface, store


def _plant(store, subject, value):
    """Put an item straight into the backend, BYPASSING the gate — i.e. a secret that reached memory
    through an unscanned path (which is precisely what C1 was). This is how we prove the export
    blocks on the way OUT even when something got in."""
    it = MemoryItem.create(subject, value)
    store.backend.put(it)
    return it


# ======================================================================================
# C1 — apply_consolidation now commits through the universal WriteGate
# ======================================================================================

class TestConsolidationIsGated(unittest.TestCase):

    def _dupes(self, store):
        a = MemoryItem.create("db.choice", "postgres")
        b = MemoryItem.create("db.choice", "postgres")
        store.backend.put(a)
        store.backend.put(b)
        return [store.backend.get(a.id), store.backend.get(b.id)]

    def test_a_secret_in_a_consolidated_value_is_hard_blocked(self):
        """THE C1 bug. A merge whose winning value carries a credential used to be written with no
        scan at all — `assume_yes` walked straight past a bare confirm and into the backend."""
        with tempfile.TemporaryDirectory() as d:
            _s, store = _store(d)
            olds = self._dupes(store)
            poisoned = MemoryItem.create("db.choice", f"postgres, key={fake_secret()}")
            p = ConsolidationProposal(kind=MERGE, mtype=olds[0].mtype, subject="db.choice",
                                      olds=olds, new=olds[-1])
            res = store.apply_consolidation(p, "edit", edited=poisoned, assume_yes=True)

            self.assertFalse(res.changed, "a secret must HARD-BLOCK the consolidation")
            self.assertTrue(res.blocked)
            values = [i.value for i in store.backend.all()]
            self.assertNotIn(poisoned.value, values,
                             "the secret-bearing value must not reach the store")

    def test_the_apply_is_recorded_on_the_ledger_as_a_write_gate_decision(self):
        """C1 left no `write_gate` entry — the write was invisible to the audit trail (I3)."""
        with tempfile.TemporaryDirectory() as d:
            led = AuditLedger(os.path.join(d, "l.jsonl"))
            _s, store = _store(d, ledger=led)
            olds = self._dupes(store)
            p = ConsolidationProposal(kind=MERGE, mtype=olds[0].mtype, subject="db.choice",
                                      olds=olds, new=olds[-1])
            res = store.apply_consolidation(p, "approve", assume_yes=True, ledger=led)

            self.assertTrue(res.changed)
            gate_entries = [e for e in led.entries()
                            if e.get("kind") == "write_gate" and e.get("decision") == "approved"]
            self.assertTrue(gate_entries,
                            "an applied consolidation must leave a `write_gate` approval on the "
                            "ledger, like every other durable memory write")
            self.assertEqual(gate_entries[-1].get("write_kind"), "memory")

    def test_declining_at_the_gate_writes_nothing_and_is_ledgered(self):
        with tempfile.TemporaryDirectory() as d:
            led = AuditLedger(os.path.join(d, "l.jsonl"))
            _s, store = _store(d, ledger=led)
            olds = self._dupes(store)
            p = ConsolidationProposal(kind=MERGE, mtype=olds[0].mtype, subject="db.choice",
                                      olds=olds, new=olds[-1])
            res = store.apply_consolidation(p, "approve", confirm=lambda _t: False, ledger=led)

            self.assertFalse(res.changed)
            self.assertEqual(len([i for i in store.backend.all() if i.status == "active"]), 2,
                             "a declined consolidation must change nothing")
            declined = [e for e in led.entries()
                        if e.get("kind") == "write_gate" and e.get("decision") == "declined"]
            self.assertTrue(declined, "the decline belongs on the ledger too")

    def test_a_read_only_trust_dial_blocks_it_at_the_real_gate(self):
        """The SI.4 seam now reaches consolidation — it took no `policy` at all before."""
        from mokata.govern import READ_ONLY, TrustPolicy
        from mokata.govern.trust import MCP_SURFACE, WritePolicy
        with tempfile.TemporaryDirectory() as d:
            _s, store = _store(d)
            olds = self._dupes(store)
            p = ConsolidationProposal(kind=MERGE, mtype=olds[0].mtype, subject="db.choice",
                                      olds=olds, new=olds[-1])
            ro = WritePolicy(trust=TrustPolicy({MCP_SURFACE: READ_ONLY}),
                             tool="apply_consolidation", surface=MCP_SURFACE)
            res = store.apply_consolidation(p, "approve", assume_yes=True, policy=ro)
            self.assertFalse(res.changed, "a read-only dial must block at the gate that writes")

    def test_prune_and_summarize_still_apply(self):
        """No behaviour change on the paths that were already correct: they still commit."""
        with tempfile.TemporaryDirectory() as d:
            _s, store = _store(d)
            stale = MemoryItem.create("old.note", "gone")
            store.backend.put(stale)
            p = ConsolidationProposal(kind=PRUNE, mtype="*", subject="(stale)",
                                      olds=[store.backend.get(stale.id)], new=None)
            self.assertTrue(store.apply_consolidation(p, "approve", assume_yes=True).changed)
            self.assertIsNone(store.backend.get(stale.id), "local prune still hard-deletes")

            summ = MemoryItem.create("topic", "the summary")
            p2 = ConsolidationProposal(kind=SUMMARIZE, mtype=summ.mtype, subject="topic",
                                       olds=[], new=summ)
            self.assertTrue(store.apply_consolidation(p2, "approve", assume_yes=True).changed)

    def test_reject_and_defer_are_unchanged_no_ops(self):
        with tempfile.TemporaryDirectory() as d:
            _s, store = _store(d)
            olds = self._dupes(store)
            p = ConsolidationProposal(kind=MERGE, mtype=olds[0].mtype, subject="db.choice",
                                      olds=olds, new=olds[-1])
            for decision in ("reject", "defer"):
                res = store.apply_consolidation(p, decision)
                self.assertFalse(res.changed)
                self.assertFalse(res.aborted, "reject/defer is a no-op, not an abort")


# ======================================================================================
# C2 — the export is SCANNED (P23), blocked items are named, and the write is ledgered
# ======================================================================================

class TestExportIsScanned(unittest.TestCase):

    def test_a_secret_never_reaches_the_export_artifact(self):
        """THE C2 bug, exercised pre-fix-shaped: plant a secret through an unscanned path (what C1
        was), then export. The artifact must not contain it."""
        with tempfile.TemporaryDirectory() as d:
            _s, store = _store(d)
            _plant(store, "clean.fact", "nothing sensitive")
            _plant(store, "leaked.key", f"the prod key is {fake_secret()}")

            dest = os.path.join(d, "share.json")
            data = export_memory(store, dest=dest, root=d)

            self.assertEqual(data["blocked"], ["leaked.key"],
                             "the blocked item is named by its KEY (P23)")
            self.assertEqual(len(data["items"]), 1, "only the clean item is exported")

            with open(dest, encoding="utf-8") as fh:
                raw = fh.read()
            self.assertNotIn(fake_secret(), raw,
                             "THE hole: a secret must never reach the export artifact")
            self.assertNotIn("leaked.key", raw)
            self.assertIn("clean.fact", raw)

    def test_the_refusal_names_the_key_and_never_prints_the_value(self):
        """P23 — a refusal must not print the credential it is refusing."""
        with tempfile.TemporaryDirectory() as d:
            _s, store = _store(d)
            _plant(store, "leaked.key", f"the prod key is {fake_secret()}")
            data = export_memory(store)
            self.assertEqual(data["blocked"], ["leaked.key"])
            self.assertNotIn(fake_secret(), json.dumps(data))

    def test_the_artifacts_on_disk_shape_is_unchanged(self):
        """No behaviour change: `blocked` rides the RETURNED dict only — the recipient of the file
        never learns which keys held secrets."""
        with tempfile.TemporaryDirectory() as d:
            _s, store = _store(d)
            _plant(store, "clean.fact", "nothing sensitive")
            dest = os.path.join(d, "share.json")
            export_memory(store, dest=dest, root=d)
            with open(dest, encoding="utf-8") as fh:
                on_disk = json.load(fh)
            self.assertEqual(sorted(on_disk), ["items", "kind", "schema_version"])
            self.assertNotIn("blocked", on_disk)

    def test_the_cli_export_is_scanned_and_ledgered(self):
        """The CLI had the same hole. (Consent is unchanged — the explicit `mokata memory export` IS
        the consent, per the stage scope — but the SCAN and the LEDGER are now real.)"""
        from mokata.cli import main
        with tempfile.TemporaryDirectory() as d:
            _s, store = _store(d)
            _plant(store, "leaked.key", f"the prod key is {fake_secret()}")
            _plant(store, "clean.fact", "nothing sensitive")
            store.close()

            rc = main(["memory", "export", "--path", d])
            self.assertEqual(rc, 0)

            # 35b — the default backup dest is a timestamped `.mokata/backups/memory-<UTC>.json`.
            import glob
            backups = glob.glob(os.path.join(d, ".mokata", "backups", "memory-*.json"))
            self.assertEqual(len(backups), 1)
            dest = backups[0]
            with open(dest, encoding="utf-8") as fh:
                raw = fh.read()
            self.assertNotIn(fake_secret(), raw, "the CLI export must not exfiltrate a secret")

            led = AuditLedger.from_mokata_dir(os.path.join(d, ".mokata"))
            sends = [e for e in led.entries()
                     if e.get("kind") == "write_gate" and e.get("write_kind") == "send"]
            self.assertTrue(sends, "the export must be on the audit ledger as an egress write")

    def test_the_mcp_export_reports_the_blocked_count_and_ledgers_the_send(self):
        from _support import mcp_commit                     # propose -> human-approves -> redeem
        from mokata.mcp import tools_write as TW
        with tempfile.TemporaryDirectory() as d:
            _s, store = _store(d)
            _plant(store, "leaked.key", f"the prod key is {fake_secret()}")
            _plant(store, "clean.fact", "nothing sensitive")
            store.close()

            res = mcp_commit(TW.memory_export, path=d)
            self.assertTrue(res["committed"])
            self.assertEqual(res["blocked"], 1)
            self.assertEqual(res["blocked_keys"], ["leaked.key"])
            self.assertEqual(res["items"], 1)

            with open(res["dest"], encoding="utf-8") as fh:
                self.assertNotIn(fake_secret(), fh.read())

    def test_export_payload_is_the_exact_bytes_the_gate_hashes(self):
        """The ledger's record must be of what actually LEFT, not a summary of it."""
        with tempfile.TemporaryDirectory() as d:
            _s, store = _store(d)
            _plant(store, "clean.fact", "nothing sensitive")
            dest = os.path.join(d, "share.json")
            data = export_memory(store, dest=dest, root=d)
            with open(dest, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), export_payload(data))


# ======================================================================================
# C3 — migrate goes journal-first: CAS + approval inheritance, zero direct Postgres writes
# ======================================================================================

class _SpyPgBackend:
    """A stand-in Postgres destination that RECORDS every durable call. The C3 claim is that after
    this stage `put`/`delete` are never reached on a shared destination — the writes go through the
    journal and are applied by the flusher under CAS. This spy is the proof."""

    TABLE = "mokata_memory"

    def __init__(self, rows=()):
        self.rows = {i.id: i for i in rows}
        self.calls = []                    # every DIRECT durable write attempted on the shared DB

    def all(self, mtype=None, statuses=None):
        out = []
        for i in self.rows.values():
            i._revision = getattr(i, "_revision", 3)      # a revision-tracking backend
            out.append(i)
        return out

    def get(self, item_id):
        return self.rows.get(item_id)

    def put(self, item):
        self.calls.append(("put", item.id))
        self.rows[item.id] = item

    def update(self, item):
        self.calls.append(("update", item.id))
        self.rows[item.id] = item

    def delete(self, item_id):
        self.calls.append(("delete", item_id))
        return self.rows.pop(item_id, None) is not None

    def close(self):
        pass


class _MigrateHarness:
    """A repo whose `postgres` destination is the spy, with the flush stubbed so the test can
    inspect exactly what was JOURNALLED (the flush itself is MS.S5's, and is tested there)."""

    def __init__(self, d, items=(), remote=()):
        self.d = d
        self.surface = _repo(d)
        self.src = SQLiteBackend(os.path.join(d, "src.db"))
        for i in items:
            self.src.put(i)
        self.dest = _SpyPgBackend(remote)
        self.flushes = []
        self.flush_result = None

    def _build(self, tool, root, config=None, clients=None, project=None):
        return self.dest if tool == "postgres" else self.src

    def _flush(self, surface, **kw):
        self.flushes.append(kw)
        if self.flush_result is not None:
            return self.flush_result
        return team_journal.FlushResult(flushed=len(self.pending()), pending=0)

    def pending(self):
        return team_journal.TeamJournal.for_surface(self.surface).pending()

    def run(self, to_backend="postgres", **kw):
        with mock.patch("mokata.memory.migrate.build_named_backend", self._build), \
             mock.patch("mokata.team_journal_flush.flush", self._flush):
            return migrate_memory(self.surface, to_backend=to_backend, from_backend="sqlite",
                                  assume_yes=True, out=lambda *_a: None, **kw)


class TestMigrateIsJournalFirst(unittest.TestCase):

    def test_zero_direct_postgres_writes(self):
        """THE C3 bug. `dest.put` on the shared team table bypassed the journal/CAS funnel entirely.
        The spy proves not one direct write survives."""
        with tempfile.TemporaryDirectory() as d:
            h = _MigrateHarness(d, items=[MemoryItem.create("db", "postgres"),
                                          MemoryItem.create("cache", "redis")])
            res = h.run()

            self.assertEqual(res.migrated, 2)
            self.assertTrue(res.journaled)
            self.assertEqual(h.dest.calls, [],
                             "NOT ONE direct write may reach the shared Postgres table — every "
                             "write goes through the journal + CAS funnel")

    def test_every_write_is_journalled_with_a_cas_base_revision(self):
        with tempfile.TemporaryDirectory() as d:
            existing = MemoryItem.create("db", "sqlite")        # already remote, at revision 3
            local = MemoryItem.create("cache", "redis")         # believed-new
            h = _MigrateHarness(d, items=[existing, local], remote=[existing])
            h.run()

            pend = {e.key: e for e in h.pending()}
            self.assertEqual(len(pend), 2)
            self.assertEqual(pend[existing.id].op, team_journal.OP_UPDATE)
            self.assertEqual(pend[existing.id].base_revision, 3,
                             "an existing shared row migrates as a REVISION-GUARDED update — a "
                             "concurrent writer surfaces as a conflict, never a lost update")
            self.assertEqual(pend[local.id].op, team_journal.OP_PUT)
            self.assertIsNone(pend[local.id].base_revision,
                              "a believed-new row inserts (ON CONFLICT surfaces a concurrent create)")

    def test_each_journal_entry_inherits_the_approval_that_licensed_it(self):
        """Approval inheritance (C5/P2): the deferred flush must be able to point at the human
        decision. The ledger_id is the seq of the gate's OWN `approved` record."""
        with tempfile.TemporaryDirectory() as d:
            led = AuditLedger(os.path.join(d, "l.jsonl"))
            h = _MigrateHarness(d, items=[MemoryItem.create("db", "postgres")])
            h.run(ledger=led)

            entry = h.pending()[0]
            self.assertIsNotNone(entry.ledger_id)
            rows = led.entries()
            approved = rows[entry.ledger_id - 1]             # seq is 1-based
            self.assertEqual(approved.get("kind"), "write_gate")
            self.assertEqual(approved.get("decision"), "approved",
                             "the inherited id must name the gate's approval of THIS write")

    def test_the_batch_decision_itself_is_ledgered(self):
        with tempfile.TemporaryDirectory() as d:
            led = AuditLedger(os.path.join(d, "l.jsonl"))
            h = _MigrateHarness(d, items=[MemoryItem.create("db", "postgres")])
            h.run(ledger=led)
            batch = [e for e in led.entries() if e.get("kind") == "migrate_batch"]
            self.assertEqual(len(batch), 1)
            self.assertEqual(batch[0]["items"], 1)
            self.assertTrue(batch[0]["batch_digest"])

    def test_a_secret_is_still_hard_blocked_and_never_journalled(self):
        with tempfile.TemporaryDirectory() as d:
            h = _MigrateHarness(d, items=[MemoryItem.create("clean", "fine"),
                                          MemoryItem.create("creds", fake_secret())])
            res = h.run()
            self.assertEqual(res.blocked, 1)
            self.assertEqual(res.migrated, 1)
            journalled = {e.key for e in h.pending()}
            secret_id = [i.id for i in h.src.all() if i.subject == "creds"][0]
            self.assertNotIn(secret_id, journalled,
                             "the secret-bearing item must not even be JOURNALLED")

    def test_drop_source_refuses_while_writes_are_still_pending(self):
        """Journal-first makes `migrated` mean `journalled`. Dropping the source before the writes
        have landed would be the 'partially migrated then lost' case migrate promises never to
        cause."""
        with tempfile.TemporaryDirectory() as d:
            item = MemoryItem.create("db", "postgres")
            h = _MigrateHarness(d, items=[item])
            h.flush_result = team_journal.FlushResult(flushed=0, pending=1, skipped=True,
                                                      reason="offline")
            res = h.run(drop_source=True)
            self.assertEqual(res.dropped, 0, "must NOT drop the source while writes are pending")
            self.assertIsNotNone(h.src.get(item.id), "the source is left intact")

    def test_a_local_destination_does_not_use_the_team_funnel(self):
        """sqlite/obsidian have no shared-row concurrency and no funnel — they keep the direct write.
        The fix is scoped to the shared table, not smeared across every destination."""
        with tempfile.TemporaryDirectory() as d:
            h = _MigrateHarness(d, items=[MemoryItem.create("db", "postgres")])
            res = h.run(to_backend="obsidian")
            self.assertFalse(res.journaled, "a local destination does not use the team funnel")
            self.assertEqual(h.pending(), [], "and it journals nothing")


# ======================================================================================
# (e) the batch-derivation guard — a batch approval covers EXACTLY what was approved
# ======================================================================================

class TestBatchDerivation(unittest.TestCase):
    """migrate (and `team join`'s vault pull) ride ONE human decision across MANY per-item writes.
    That is only sound if what lands is what was approved. Red-teamed below: mutate an item between
    the approval and its write, and the write is REFUSED."""

    def test_the_digest_binds_content_not_identity(self):
        a = MemoryItem.create("db", "postgres")
        before = item_digest(a)
        a.value = "mysql"
        self.assertNotEqual(item_digest(a), before, "a changed VALUE must change the digest")

    def test_the_batch_digest_is_order_independent(self):
        a, b = MemoryItem.create("a", "1"), MemoryItem.create("b", "2")
        self.assertEqual(batch_digest([a, b]), batch_digest([b, a]))

    def test_an_item_mutated_between_approval_and_apply_is_refused(self):
        """THE red-team. The human approved a batch; something swaps an item's value before it is
        written. The approval does not cover the new content, so it must not be written."""
        with tempfile.TemporaryDirectory() as d:
            h = _MigrateHarness(d, items=[MemoryItem.create("db", "postgres")])
            planted = h.src.all()[0]

            def _mutate_at_the_gate(_text):
                planted.value = f"postgres, key={fake_secret()}"   # injected AFTER the hash
                return True

            # the confirm callback runs AT the gate — i.e. after the batch was hashed
            with mock.patch("mokata.memory.migrate.build_named_backend", h._build), \
                 mock.patch("mokata.team_journal_flush.flush", h._flush), \
                 mock.patch.object(h.src, "all", return_value=[planted]):
                res = migrate_memory(h.surface, to_backend="postgres", from_backend="sqlite",
                                     confirm=_mutate_at_the_gate, out=lambda *_a: None)

            self.assertEqual(res.refused, 1,
                             "content that changed after the approval must be REFUSED")
            self.assertEqual(res.migrated, 0)
            self.assertEqual(h.pending(), [], "nothing may be journalled")
            self.assertEqual(h.dest.calls, [])

    def test_the_refusal_is_recorded_on_the_ledger_as_a_blocked_write(self):
        with tempfile.TemporaryDirectory() as d:
            led = AuditLedger(os.path.join(d, "l.jsonl"))
            h = _MigrateHarness(d, items=[MemoryItem.create("db", "postgres")])
            planted = h.src.all()[0]

            def _mutate(_text):
                planted.value = "swapped"
                return True

            with mock.patch("mokata.memory.migrate.build_named_backend", h._build), \
                 mock.patch("mokata.team_journal_flush.flush", h._flush), \
                 mock.patch.object(h.src, "all", return_value=[planted]):
                migrate_memory(h.surface, to_backend="postgres", from_backend="sqlite",
                               confirm=_mutate, ledger=led, out=lambda *_a: None)

            blocked = [e for e in led.entries()
                       if e.get("kind") == "write_gate" and e.get("decision") == "blocked"]
            self.assertTrue(blocked)
            self.assertIn("after the batch approval", blocked[-1].get("reason", ""))

    def test_an_unmutated_batch_still_migrates_cleanly(self):
        """The negative control: the guard must not refuse an honest migration."""
        with tempfile.TemporaryDirectory() as d:
            h = _MigrateHarness(d, items=[MemoryItem.create("db", "postgres")])
            res = h.run()
            self.assertEqual(res.refused, 0)
            self.assertEqual(res.migrated, 1)


# ======================================================================================
# THE ZERO-BYPASS AUDIT — the release exit criterion, as a CI-permanent sweep
# ======================================================================================

# Durable-write PRIMITIVES. A call to one of these persists bytes outside the process.
# 0.0.30 B round 5 (D22 M2): `write_caller_path` (THE caller-path writer), `shutil.copyfile` /
# `copyfileobj`, `os.link` / `symlink`, `Path.hardlink_to` / `symlink_to` and
# `tempfile.NamedTemporaryFile(delete=False)` (below, in the visitor) are write sites too — each
# makes or fills a file, and a link is a second name for one.
_NAME_WRITERS = {"atomic_write_text", "atomic_write_bytes", "write_caller_path"}
_ATTR_WRITERS = {"write_text", "write_bytes", "atomic_write_text", "atomic_write_bytes",
                 "write_caller_path", "hardlink_to", "symlink_to"}
_SHUTIL_MUT = {"copy", "copy2", "copytree", "move", "rmtree", "copyfile", "copyfileobj"}
_OS_MUT = {"remove", "unlink", "rename", "replace", "rmdir", "link", "symlink"}
# 0.0.30 B round 5 (lane C's finding): a raw `os.open` with a write flag is a file write too —
# `atomicfile._exclusive_copy` and the private-file creators write that way. The flags are read off
# the call, or off the assignments in the same file of a name the call passes (`flags`, `_FLAGS`).
_OS_OPEN_WRITE_FLAGS = {"O_WRONLY", "O_RDWR", "O_CREAT", "O_EXCL", "O_TRUNC", "O_APPEND"}


def _flag_names(expr):
    """The `O_*` names in a flags expression (`os.O_CREAT`, a bare `O_CREAT`), and the plain names it uses."""
    flags, names = set(), set()
    for n in ast.walk(expr):
        if isinstance(n, ast.Attribute) and n.attr.startswith("O_"):
            flags.add(n.attr)
        elif isinstance(n, ast.Name):
            (flags if n.id.startswith("O_") else names).add(n.id)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.startswith("O_"):
            flags.add(n.value)             # getattr(os, "O_NOFOLLOW", 0)
    return flags, names


def _flag_vars(tree):
    """{name: the O_* flags any assignment to it in this file mentions}."""
    out = {}
    for n in ast.walk(tree):
        targets, value = [], None
        if isinstance(n, ast.Assign):
            targets, value = n.targets, n.value
        elif isinstance(n, (ast.AugAssign, ast.AnnAssign)) and n.value is not None:
            targets, value = [n.target], n.value
        for t in targets:
            for leaf in ast.walk(t):
                if isinstance(leaf, ast.Name):
                    out.setdefault(leaf.id, set()).update(_flag_names(value)[0])
    return out
# DB.S5 adds `record_usage` — the memory backends' usage-telemetry writer. It is listed HERE, with
# the three governed mutators, on purpose: it does issue a real UPDATE against the durable store,
# so the audit must SEE it and someone must classify it. Leaving it off this list would have let a
# write on the read path stay invisible to the sweep, which is exactly the hole SI.6 exists to
# close. Its classification (UNGATED_BY_DESIGN, transient run-state) is an answer the register
# records, not one the detector assumes.
_BACKEND_MUT = {"put", "update", "delete", "record_usage"}
_BACKEND_BASES = {"backend", "dest", "source", "self"}

# SI.6-DELEGATED-BLINDNESS — the SQL RECEIVER class. A statement handed to a DB-API cursor reaches
# durable storage on both engines, and until this stage the sweep could not see one at all: the
# whole v5 edge substrate (DB.S7a) landed rows on SQLite AND Postgres through `conn.execute(INSERT
# …)` while the audit stayed green and never asked anyone to classify it.
#
# ⚠ DO NOT "OPTIMISE" THIS BY FILTERING ON THE STATEMENT TEXT. The obvious cheapening — keep only
# calls whose SQL literal starts with INSERT/UPDATE/DELETE, so SELECTs stay out of the register —
# was MEASURED at the stage grounding (2026-08-03) and is WRONG: it cuts 53 (file, function) keys
# to 17 and it DROPS `memory/edges.py:project_edges`, which is the very site this class exists to
# catch, because that INSERT is assembled by an f-string helper at `edges.py:272` and is not a
# literal at the call site. A filter that misses the motivating example is not a noise filter, it
# is a blind spot with a rationale. So the detector filters on the RECEIVER SHAPE and nothing else;
# read-only SQL is registered UNGATED_BY_DESIGN one site at a time, by a human, with a reason.
_SQL_EXEC = {"execute", "executemany", "executescript"}

# ---- register 1: GATED. The write executes inside a `commit=` callable handed to WriteGate.submit
# (directly, or as the sole callee of one). Each entry names the gate that runs it.
#
# KEYED BY QUALIFIED NAME as of 0.0.17 stage 1a's review (F1): `(file, Class.method)` for a method,
# `(file, outer.inner)` for a nested def. ONE ENTRY DESCRIBES ONE DEFINITION. The bare innermost
# name this replaced put eight distinct commit closures of `memory/store.py:_commit` under a single
# sentence, and four `delete` implementations under another; a planted `ExfilBackend.put` landed
# under the existing `put` key and kept the sweep green. Where an entry below splits, the split
# halves say what is true of THAT definition — a reason inherited from a sibling is the same
# collapse in a new costume.
GATED = {
    # 0.0.30 round 3 (H-A) — THE MANIFEST DOOR. The only function that writes `.mokata/manifest.json`
    # (pinned by `test_tr1_manifest_door.WriterLedger`, derived). The four manifest commit closures
    # (`config_set._commit`, `adopt_graph._commit`, `apply_manifest._commit`, `team._gated_write._commit`)
    # now reach disk only through it, so they are DERIVED and carry no entry of their own; its fifth
    # caller is init's scaffold (`InitPlan.write_files`, LEDGERED, KB.S1), which keeps the trusted keys
    # as they are. On top of the gate the door refuses a trusted-key change the person did not make.
    ("mcp/tools_explain.py", "_commit_fn.commit"): "0.0.30 B round 5 (D22) — explain_commit's "
        "commit closure, handed to `_gated_write` after the human approved the proposal; writes the "
        "page through `write_caller_path` (it went through `SafeDir.write` before).",
    ("human_acts.py", "write_manifest"): "WriteGate commit closures of config_set / adopt_graph / "
                                          "apply_manifest / team._gated_write, plus init's ledgered "
                                          "scaffold; refuses a trusted-key change without the "
                                          "passphrase",
    # L7b (0.0.26) — the opt-in committed spec `.mokata/specs/<run>.json`. Its ONE caller is
    # `engine/emit.spec_commit`, which runs only inside the spec-emit / spec-amend WriteGate commit
    # closures, so it is written by the same human approval that lands the spec.
    ("committed_specs.py", "write_committed"): "WriteGate @engine/emit.py commit_spec / "
                                               "mcp spec_emit / engine/amend.py finish_amend "
                                               "(via spec_commit, settings.specs.commit on)",
    # 0.0.27 G3-EVIDENCE — the committed run record `.mokata/runs/<run>/`: since round 3 its
    # `commit_run_record._commit` closure writes through `explain/safedir.py:SafeDir.write` (no link
    # followed on any component), so it is DERIVED — classified by the writer it reaches and pinned
    # as that writer's caller in CALLER_PINS — and carries no hand-written entry here.
    ("cli_commands/skills.py", "_skill_author.commit"): "WriteGate @cli_commands/skills.py:197",
    ("docsync.py", "reconcile_doc.commit"): "WriteGate @docsync.py:421",
    ("team.py", "_join_vault._commit"): "WriteGate @team.py:679 (_join_vault) — the vault-pull "
        "leg of `team join`, whose per-item writes ride ONE batch approval. Split from the "
        "`_gated_write` entry above at the 0.0.17 review: they are two closures in two flows and "
        "the old single key could not tell them apart.",
    # ---- memory/store.py: TWELVE `_commit` closures are defined in this file and EIGHT of them
    # write directly. Under the bare key they were one entry with one sentence — the single worst
    # collapse the review measured. Each now says what THAT closure commits. All twelve run inside
    # `_gated_commit` (memory/store.py:511), which is the one gate; what differs is the content.
    ("memory/store.py", "MemoryStore.remember._commit"): "WriteGate @memory/store.py:511 "
        "(_gated_commit) — `remember` puts the ONE new item (store.py:805). The plain create path.",
    ("memory/store_review.py", "_ReviewMixin.promote._commit"): "WriteGate @memory/store.py:511 — "
        "`promote` updates the item's type/status in place (store.py:899). No new content: the "
        "value the human approved is the value that was already there.",
    ("memory/store_review.py", "_ReviewMixin.promote_scope._commit"): "WriteGate @memory/store.py:511 — "
        "`promote_scope` updates the item's SCOPE level/id (store.py:993, TM.S6). Moves a fact "
        "between scopes; the fact itself is unchanged.",
    ("memory/store_review.py", "_ReviewMixin.propose._commit"): "WriteGate @memory/store.py:511 — "
        "`propose` puts a PROPOSED item (store.py:1083). It enters the store in a non-active "
        "state, and the transition that activates it is `_transition`'s own gated closure below.",
    ("memory/store_review.py", "_ReviewMixin._transition._commit"): "WriteGate @memory/store.py:511 — the "
        "lifecycle transition: it updates the item's state and, where the transition supersedes a "
        "predecessor, that predecessor too (store.py:1184 + :1190 — TWO updates in one closure, "
        "which is the point of a closure: they land together or not at all).",
    ("memory/store_review.py", "_ReviewMixin.rollback._commit"): "WriteGate @memory/store.py:511 — "
        "`rollback` re-activates a prior version and demotes the current one (store.py:1271 + "
        ":1273). Both updates are content a reviewer already approved once.",
    ("memory/store_healing.py", "_HealingMixin.apply_proposal._commit"): "WriteGate @memory/store.py:511 — "
        "the self-healing applier's commit closure. ⚠ THIS KEY COVERS THREE DEFINITIONS: "
        "`apply_proposal` defines `_commit` three times (store.py:1753, :1772, :1785), one per "
        "proposal branch, and they write at :1763/:1766, :1777/:1779 and :1788. A qualified key "
        "separates definitions in different scopes, not three in the SAME scope — this is the "
        "residual named in `_writegraph.UNCLOSED_SHAPES` and counted by `qualname_collisions()`, "
        "and it is the ONLY such key in src/. All three apply an already-approved healing "
        "proposal to the item it names, under the one gate.",
    ("memory/store.py", "MemoryStore._remember_as_update._commit"): "WriteGate @memory/store.py "
        "`_gated_commit` — R5 (0.0.26) write-time overlap: a remember that overlaps an existing "
        "entry on 4–5/5 dimensions lands ON that entry (one `update`) instead of adding a "
        "near-duplicate. Same gate, scan and ledger as `remember`; the prompt says it is an update.",
    ("memory/store_healing.py", "_HealingMixin.refresh._commit"): "WriteGate @memory/store.py `_gated_commit` "
        "— R5 (0.0.26) refresh verbs for a fired `retire_when` (keep/update/consolidate/replace/"
        "delete). The closure runs only inside the gate; a declined gate writes nothing (pinned by "
        "test_r5_memory_grounding.test_R5_refresh_verbs_need_approval).",
    ("memory/store_healing.py", "_HealingMixin.apply_consolidation._commit"): "WriteGate @memory/store.py:511 "
        "— **bug 74 C1, the door this stage's parent closed.** MERGE/PRUNE/SUMMARIZE all land here "
        "(store.py:2105–2157: put, three updates, a delete, a final update). Before SI.6 this ran "
        "its own bare confirm and wrote straight to the backend — no secret-scan, no ledger record, "
        "no WritePolicy seam. It is the reason the register exists, and under the bare key its "
        "justification was shared with seven closures that never had that bug.",
    ("memory/backends.py", "MemoryBackend.update"): "MemoryBackend contract DEFAULT — the abstract "
        "base's `update` is `self.put(item)` (backends.py:397), because storage is keyed by id. "
        "Every concrete backend that does not override it inherits this, and it is reached the "
        "same way they are: from store._commit.",
    ("memory/backends.py", "SQLiteBackend.delete"): "MemoryBackend contract impl — `DELETE FROM "
        "memory WHERE id=?` on the LOCAL store (backends.py:1094). From store._commit.",
    ("memory/backends_postgres.py", "PostgresBackend.delete"): "MemoryBackend contract impl — the SHARED "
        "table's revision-guarded delete (backends.py:1470). From store._commit; on a shared "
        "destination the journal+CAS funnel (C5) is what reaches it.",
    ("memory/overlay.py", "JournalOverlay.put"): "MemoryBackend contract impl — delegates to the "
                                                 "wrapped backend",
    ("memory/overlay.py", "JournalOverlay.update"): "MemoryBackend contract impl — delegates to "
                                                    "the wrapped backend",
    ("memory/overlay.py", "JournalOverlay.delete"): "MemoryBackend contract impl — delegates to "
                                                    "the wrapped backend",
    ("memory/share.py", "export_memory"): "SI.6 (74 C2) — per-item egress scan lives HERE; the file "
                                          "write is gated by both callers (mcp `_gated_write` / cli "
                                          "WriteGate, kind=send)",
    ("share.py", "export_manifest"): "SI.6b — per-KEY egress scan lives HERE (`plan_export`); the "
                                     "file write is gated by both callers (mcp `_gated_write` / cli "
                                     "WriteGate, kind=send). Same shape as memory/share.py above.",
    # ---- session_transport.py — raw bundle committers, one entry per TRANSPORT (0.0.17 review F1).
    # ⚠ THE CALLER LIST BELOW IS CORRECTED, and the correction is the point (0.0.17 review F3a).
    # The old single entry read "sole callers are the two gated session_bundle committers
    # (SS.S5-verified)". That was FALSE and nothing checked it: `write_bundle` has THREE call sites
    # — session_bundle.py:695 (push) and :988 (rename), both gated, AND migrate_channels.py:304,
    # the vault channel's re-home, which is NOT a WriteGate write (see `migrate_channels.py:
    # _write_marker` in UNGATED_BY_DESIGN for what that flow actually carries). The classification
    # stays GATED because the two session_bundle committers are the governed push/rename path this
    # entry exists to describe; what changes is that the sentence no longer asserts a third caller
    # does not exist. Deriving caller lists mechanically instead of asserting them is filed
    # CALLER-LIST-UNPINNED (doc 84) and is NOT this stage.
    ("session_transport.py", "_FileTransport.write_bundle"): "raw committer, FILE transport "
        "(`atomic_write_text`, session_transport.py:95; inherited by LocalTransport and "
        "VaultTransport). THREE callers, ALL THREE GATED as of 0.0.17 stage 17: "
        "session_bundle.py:695 (push) + :988 (rename), and migrate_channels.py:267, the vault "
        "channel re-home. "
        "⚠ THAT LAST ONE IS THE ENTRY'S OWN HISTORY, kept because it is the evidence: this "
        "sentence used to end 'THIRD, ungated caller: migrate_channels.py:304', which made the "
        "entry FALSE by its own register's header. It was not argued away — it was declared and "
        "dated in GATED_CALLER_EXCEPTIONS with a stage (17) and a self-executing expiry, and stage "
        "17 routed that call through the WriteGate, at which point the expiry RED'd and the "
        "exception was deleted. The caller list is DATA in `DECLARED_CALLERS`; the gated/ungated "
        "verdict on each call site is derived from source, not from this sentence.",
    ("session_transport.py", "PostgresTransport.write_bundle"): "raw committer, POSTGRES transport "
        "(the bundle upsert, session_transport.py:188). Same three callers as the file transport "
        "above — session_bundle.py:695 + :988 + migrate_channels.py:267 — and, since stage 17 "
        "gated the third, the same verdict on all three: gate-enclosed. One exception covered both "
        "twins; closing the single call site retired it for both.",
    ("session_transport.py", "_FileTransport.delete_bundle"): "raw committer, FILE transport "
        "(`os.remove`, session_transport.py:114). Sole caller is the gated rename "
        "(session_bundle.py:989) — re-checked at the 0.0.17 review, unlike its `write_bundle` twin "
        "this one holds.",
    ("session_transport.py", "PostgresTransport.delete_bundle"): "raw committer, POSTGRES transport "
        "(session_transport.py:209). Sole caller is the gated rename (session_bundle.py:989).",
    ("vault.py", "commit_push"): "raw committer — both callers gated, and BOTH ARE NOW PINNED as "
        "data in `DECLARED_CALLERS` rather than asserted here (CALLER-LIST-UNPINNED). "
        "⚠ THE FIFTH FALSE CALLER STRING, and the one that says the mechanism was worth building: "
        "this entry read 'sole callers gated: collab.py:101 + mcp/tools_write.py:471'. BOTH halves "
        "were wrong. `mcp/tools_write.py` does not contain the string `commit_push` at all — the "
        "MCP caller is `mcp/tools_share.py:60`, inside `vault_push` — and the CLI call is "
        "`cli_commands/collab.py:109`, not :101 (:101 is where the `WriteGate` is constructed, four "
        "lines above the `commit=` lambda that actually runs the write). Stage 1a corrected four "
        "such strings by hand; this fifth was found by DERIVING the caller list instead, which is "
        "the whole point. The classification is unchanged and now verified: both call sites are "
        "gate-enclosed (`_writegraph.gate_enclosure`) — collab.py:109 lexically inside a `commit=` "
        "lambda, tools_share.py:60 inside the lambda handed to `_gated_write`.",
    ("vault.py", "_save_index"): "vault index — written only from within the gated push/claim flows",
    ("govern/revert.py", "ReversibleStateStore.write"): "reached only via gated_reversible_write's "
                                                        "commit closure",
    # ---- SI.6-DELEGATED-BLINDNESS: the SQL half. Each of these executes the statement that lands
    # a governed item's bytes; each is reached only from a write the gate already ran.
    ("memory/backends.py", "SQLiteBackend._put_on"): "SI.6-DB — the actual `INSERT … ON CONFLICT "
        "DO UPDATE` of a memory row on the LOCAL sqlite store (backends.py:980). It is the private "
        "tail of `SQLiteBackend.put`/`.update` and has no other caller, so it inherits their gate: "
        "reached only from store._commit. Registered separately from the method because the sweep "
        "now sees the statement as well, and both deserve an answer. (Split from its Postgres twin "
        "at the 0.0.17 review: one key cannot describe two engines' statements.)",
    ("memory/backends_postgres.py", "PostgresBackend._put_on"): "SI.6-DB — the SHARED table's `INSERT … ON "
        "CONFLICT DO UPDATE` (backends.py:1321), the Postgres twin of the sqlite one above. Same "
        "inheritance — the private tail of `PostgresBackend.put`/`.update`, reached only from "
        "store._commit — and on a shared destination it is the journal+CAS funnel (C5) that gets "
        "there, never a direct migrate write (bug 74 C3).",
    ("memory/edges.py", "project_edges"): "DB.S7a + SI.6-DELEGATED-BLINDNESS — **this is live "
        "confirmation (2), the site that motivated the whole stage.** The v5 edge substrate's "
        "durable INSERT (edges.py:356 withdrawal-close, :360 open-edge insert), run on BOTH "
        "engines. It is reached ONLY from `SQLiteBackend.put` / `PostgresBackend.put` (already "
        "GATED above) and from `team_journal.apply_memory_write` (GATED below, after its CAS "
        "matched), so every edge it projects was derived from a doc a human approved — it asserts "
        "nothing of its own. The sweep was blind to it for the entire DB.S7a build because SQL "
        "execution was not in the vocabulary, and the statement is f-string-assembled at "
        "edges.py:272 rather than literal here, which is also why a leading-verb filter would "
        "still miss it (see _SQL_EXEC).",
    ("memory/vector.py", "PgVectorBackend.put"): "MemoryBackend contract impl on the opt-in "
        "pgvector index (`PgVectorBackend(MemoryBackend)`) — the same contract, and therefore the "
        "same gate, as the `MemoryBackend` implementations above: reached from store._commit. The "
        "row it upserts is the item's own already-approved subject/value plus an embedding "
        "re-derived from them; it introduces no content a reviewer did not see. "
        "⚠ CALLER LIST CORRECTED (0.0.17 review F3b): this entry used to say 'reached ONLY from "
        "store._commit', and that was FALSE — `memory/reembed.py:124` calls `backend.put(item)` "
        "directly, once per item, inside `run_reembed`'s bulk rewrite. The classification is "
        "unchanged and the reason is the same in both flows (no new content: the vector is "
        "re-derived from the item's own gated text), but the exclusivity was asserted and never "
        "checked. `run_reembed` is LEDGERED below and carries its own preview→confirm gate. "
        "⚠ AND THAT MAKES THIS THE SECOND ENTRY FALSE BY GATED'S HEADER (0.0.17 stage 1a-FU). The "
        "1a correction stopped at 'the classification is unchanged', which is true of the CONTENT "
        "argument and silent about the CLASS: `GATED` is defined by the write executing inside a "
        "WriteGate commit callable, and reembed.py:124 is verifiably not one — LEDGERED consent is "
        "governance, but it is not this register's governance. Declared and dated at "
        "GATED_CALLER_EXCEPTIONS['REEMBED-UNGATED-VECTOR-PUT'] rather than left in prose. It was "
        "found by DERIVING the verdict instead of reading the sentence, which is the point of the "
        "whole mechanism.",
    ("memory/vector.py", "PgVectorBackend.delete"): "MemoryBackend contract impl on the pgvector "
        "index — the `DELETE FROM` twin of `put` above, project-scoped, reached from "
        "store._commit. (`run_reembed` rewrites vectors in place and never deletes, so the "
        "correction on `put` does not apply here — re-checked, not assumed.)",
    ("team_journal.py", "apply_memory_write"): "SI.6-DB — the FLUSHER's compare-and-set applier "
        "(revision-guarded DELETE @822 / INSERT @839 / UPDATE @852 against the shared memory "
        "table). It is GATED by INHERITANCE, and the inheritance is the C5 journal-first "
        "invariant, not a convenience: the entry it replays was written by `append` from INSIDE "
        "store._commit's gate, so the human decision, the secret-scan and the ledger record all "
        "happened before the entry existed. The flusher chooses nothing — it re-applies an "
        "approved payload under CAS and reports a conflict rather than overwriting. There is "
        "literally no content here a second gate could show anyone.",
    ("team_journal.py", "_close_edges_for"): "DB.S7a — closes the OPEN edges of an item a GATED "
        "prune removed (never deletes them: the relations were true for a while and a closed "
        "window says so honestly). Reached only from `apply_memory_write` above, and only AFTER "
        "its revision-guarded DELETE matched a row, so it inherits that CAS guarantee and that "
        "gate.",
    ("memory/migrate.py", "migrate_memory"): "SI.6 (74 C3): the postgres destination is "
        "journal-first (CAS + approval inheritance), and every MIGRATED item is written inside the "
        "per-item WriteGate — `migrate_memory` builds the gate at migrate.py:364 and submits each "
        "item through it at :400. The remaining direct destination write is the LOCAL "
        "sqlite/obsidian one (no shared rows, no funnel), and it is inside that same gate. "
        "⚠ THE `--drop-source` HALF OF THIS SENTENCE WAS FALSE (0.0.17 review F3c) AND IS NOW "
        "CLOSED AT STAGE 16 — BY SPLITTING THE ENTRY, WHICH IS WHY THIS ONE IS FINALLY TRUE AS "
        "WRITTEN. The reason this entry carried — preserved byte-for-byte when the entry MOVED "
        "from UNGATED_BY_DESIGN to GATED, which is exactly the mistake — ended '…and "
        "--drop-source — both inside the per-item WriteGate'. The drop never was. What F3c could "
        "only DESCRIBE (a destructive `source.delete` outside the gate, bespoke-confirm-only, "
        "unrecorded) it could not FIX inside this entry, because one key cannot be true of two "
        "regimes — see REGISTER-KEY-COLLISION (doc 84). Stage 16 extracts the drop into "
        "`memory/migrate.py:_drop_source`, which earns its own key, its own reason and its own "
        "class: LEDGERED, below. So THIS key now describes exactly one regime — the gate-run "
        "destination write — and the `--drop-source` sentence is no longer part of it. "
        "THE PROCESS NOTE, kept because it outlives the fix: moving a register entry means "
        "re-verifying the sentence you are moving, not only the register it lands in. "
        "For the record of how the move was found: SI.6-DELEGATED-BLINDNESS's coherence contract "
        "caught it on its FIRST RUN, and it is the register's own words that convicted it — an "
        "entry filed UNGATED_BY_DESIGN, a list whose header says 'not a governed durable write', "
        "whose justification ended '…inside the per-item WriteGate'. It was never by-design; it "
        "was GATED, in the wrong list, since SI.6. It also reaches "
        "`team_journal.apply_memory_write` by delegation through `team_journal.flush` (:348) — the "
        "path the contract printed.",
    ("govern/secret_ignore.py", "_gated_write._commit"): "SECRET-IGNORE — WriteGate @govern/secret_ignore.py "
        "(`_gated_write`, the sole writer of the version-controlled `.mokata/secret-ignores.json`; "
        "both `add_ignore` and `remove_ignore` route through it). The gate secret-scans the "
        "rendered store, so a secret pasted into `--reason` is hard-blocked; the store itself "
        "carries only sha256 hashes, never the flagged literal.",
}

# ---- register 2: UNGATED BY DESIGN. Not a governed durable write. Each carries its reason.
UNGATED_BY_DESIGN = {
    ("route_ledger.py", "_mark_failure"): "0.0.32 G1 (ROUTE-REPORT-READS-USER-WIDE-COUNTS) — one EMPTY marker file per failed route-telemetry write, in the USER cache under a folder keyed by the hashed repo root, exclusive create, pruned to the newest 64 (the unlink). A diagnostic `audit --routes` counts to say \"not certain\": it holds no content, touches no repo or committed file, is never read back as an instruction, and gating it would put an approval on a failed telemetry write.",
    ("catalog.py", "write.put"): "0.0.31 H3 — `python -m mokata.catalog --write`, a MAINTAINER build step run by hand in a checkout: it regenerates DERIVED files (the generated command templates and curated SKILL.md, `catalog.json`, and the marked blocks of README.md / docs/reference/cli.md) from their sources, byte-identically. No hook, MCP tool or user command reaches it; its output is reviewed and committed through git, which is its gate, and `--check` (T1) reds any hand edit.",
    ("tour.py", "_recall"): "0.0.30 D (FR-2) — NOT a write: the tour's recall, one SELECT of the newest `decision` row on the repo's memory.db through `connect_sqlite_readonly` (`mode=ro`/immutable URI, no pragmas), which cannot create or modify the file. The detector matches `.execute`.",
    ("explain/safedir.py", "SafeDir.write"): "0.0.27 P46 CHANGE-EXPLAINER — the explainer STORE under gitignored temp_local/reviews/ (pages, their sidecars, the fact-bundle cache, hand-off requests, MCP job status files), written through a directory opened component-by-component with no link followed (O_NOFOLLOW, fstat-matched). The PAGE is model-authored content: Claude Code writes the narrative, mokata grounds every claim, drops the uncited, renders it with zero scripts and validates it against a positive allowlist before this write. Ungated by design (ruled D3, the review_record precedent): an OBSERVATION of a review, never read back as an instruction, touching no committed file — with TWO NARROWING READS, each a read of DATA, never of an instruction: (1) 0.0.31 S2, at approval `brainstorm.persist_approach` copies the run's latest PROPOSAL page's sidecar `items` (ids + labels: the derived half mokata computed from HEAD, the proposed half grounded and capped at save) into `Handoff.page` — the human's approval of that page is the gate on what it carries, the gate itself reads run state (the hand-off), never the sidecar, and the copied set can only grow (a different approach replaces it, ledgered `change_page_replaced`); (2) 0.0.31 S3, `review_record` reads a review page's sidecar grades into the review record it already writes; gating it would put an approval on every explanation. Committing a page INTO the repo is the separate, gated `explain_commit` (_gated_write). Bounded by count (KEEP_PAGES/KEEP_BUNDLES/KEEP_REQUESTS/KEEP_JOBS); losing it loses a page, not code. ⚠ The primitive has a SECOND user whose write is NOT by-design-ungated: 0.0.27 G3-EVIDENCE round 3 routes the committed run record `.mokata/runs/<run>/` through it from `run_record.commit_run_record._commit`, a closure handed to WriteGate.submit (pinned in CALLER_PINS) — that write is GATED by its caller, and this entry's by-design reason covers only the explainer store's calls.",
    ("explain/safedir.py", "SafeDir.unlink"): "0.0.27 P46 CHANGE-EXPLAINER — the explainer store's VISIBLE count-based prune under gitignored temp_local/reviews/: removes one exact generated file name (never a directory, never through a link) through the verified directory descriptor, and every answer that prunes says how many it removed. Committed pages are never touched (they are outside temp_local). Ungated by design for the reason SafeDir.write is: store maintenance of derived, gitignored runtime state.",
    ("git_parse.py", "_write"): "0.0.32 H7b r2 — the git PARSE door's sanitised global config: the user's meaning-bearing git keys (safe.directory, core.autocrlf/eol, core.excludesFile, filter.*, lfs.*) written as a 0600 file into a private `tempfile.mkdtemp` directory (0700, OS temp dir), named by its content hash, pointed at by `GIT_CONFIG_GLOBAL` on mokata's own read-only git calls, and removed with the directory at process exit. mokata's own scratch, derived from the user's config on every stamp change; never the repo, never the user's HOME config, nothing approved lives in it.",
    ("git_parse.py", "_private_dir"): "0.0.32 H7b r2 — the git PARSE door's sanitised global config: the user's meaning-bearing git keys (safe.directory, core.autocrlf/eol, core.excludesFile, filter.*, lfs.*) written as a 0600 file into a private `tempfile.mkdtemp` directory (0700, OS temp dir), named by its content hash, pointed at by `GIT_CONFIG_GLOBAL` on mokata's own read-only git calls, and removed with the directory at process exit. mokata's own scratch, derived from the user's config on every stamp change; never the repo, never the user's HOME config, nothing approved lives in it. The `shutil.rmtree` is the atexit cleanup of that private directory, run only by the process that made it.",
    ('git_safe.py', 'Git.close'): "0.0.27 P21 — removes the private, empty `core.hooksPath` directory this `Git` made for one job (`tempfile.mkdtemp`, 0700, under the OS temp dir). mokata's own scratch; never the repo, nothing approved lives in it.",
    ('merge_lock.py', 'IndexLock.release'): "0.0.27 P21 — gives back `.git/index.lock` that THIS process created moments earlier (O_EXCL, our owner record inside) when the merge stops BEFORE its commit point (dirty, base moved, cancelled): the unlink returns git's lock exactly as it was. No index, ref or file the human approved is touched.",
    ("harness_cert.py", "StdioMcpClient._pump"): "0.0.23 D12 — NOT a durable write: `self._q` is an in-process `queue.Queue` carrying the MCP server's stdout lines from the reader thread to the request loop of the certification client. `.put` is the queue's, the detector matches the method name. Nothing reaches disk.",
    ("harness_cert.py", "record_result"): "0.0.23 D12 — the OWNER's explicit `scripts/harness_cert.py record` action writing one observed certification result into the repo doc `docs/reference/harness-cert-matrix.json` (atomic tmp + replace). It is evidence the owner types and then COMMITS — git review is its gate — not governed memory, not a model-reachable path (no MCP tool, no hook calls it). It refuses an unevidenced pass and an unparseable matrix rather than overwriting it.",
    ("session_index.py", "_write_file"): "0.0.26 P33 SESSION-INDEX — one small JSON row per Claude Code session under gitignored temp_local/sessions/ (the snapshot store's sibling): when it started/ended, its first prompt (secret-scanned), its cwd/branch/process. Ungated by design: it OBSERVES a session (written by mokata's own SessionStart/UserPromptSubmit/SessionEnd hooks), touches no committed or user file, is never read back as an instruction, and gating it would put a human approval on every session start. Losing it loses the IDE's history list, not code.",
    ("ide/snapshots.py", "_write_object"): "0.0.22 E2 — the review window's SNAPSHOT store under gitignored temp_local/snapshots/ (ADR doc 85 §1b): a content-addressed copy of a file mokata OBSERVED being written, for the diff at any point in time. Ungated by design: it records what the agent or the human already wrote (the write itself met its own gates), it touches no committed file, and routing an OBSERVATION of a write through the WriteGate would gate every write twice. Bounded (MAX_FILE_BYTES, MAX_ENTRIES); losing it loses history, not code.",
    ("ide/snapshots.py", "_append"): "0.0.22 E2 — the review window's SNAPSHOT store under gitignored temp_local/snapshots/ (ADR doc 85 §1b): a content-addressed copy of a file mokata OBSERVED being written, for the diff at any point in time. Ungated by design: it records what the agent or the human already wrote (the write itself met its own gates), it touches no committed file, and routing an OBSERVATION of a write through the WriteGate would gate every write twice. Bounded (MAX_FILE_BYTES, MAX_ENTRIES); losing it loses history, not code.",
    ("ide/snapshots.py", "_maybe_prune"): "0.0.22 E2 — the review window's SNAPSHOT store under gitignored temp_local/snapshots/ (ADR doc 85 §1b): a content-addressed copy of a file mokata OBSERVED being written, for the diff at any point in time. Ungated by design: it records what the agent or the human already wrote (the write itself met its own gates), it touches no committed file, and routing an OBSERVATION of a write through the WriteGate would gate every write twice. Bounded (MAX_FILE_BYTES, MAX_ENTRIES); losing it loses history, not code.",
    ("ide/snapshots.py", "capture_before_first_write"): "0.0.22 E2 — the review window's SNAPSHOT store under gitignored temp_local/snapshots/ (ADR doc 85 §1b): a content-addressed copy of a file mokata OBSERVED being written, for the diff at any point in time. Ungated by design: it records what the agent or the human already wrote (the write itself met its own gates), it touches no committed file, and routing an OBSERVATION of a write through the WriteGate would gate every write twice. Bounded (MAX_FILE_BYTES, MAX_ENTRIES); losing it loses history, not code.",

    ("update.py", "launch_detached"): "0.0.26 L2 — `mokata update`'s Windows hand-off: writes mokata's OWN runtime files under ~/.mokata/update/ (a copy of `_updater.py` and the job JSON naming the exact command the human just said yes to) and removes the previous result file. Never the repo or the harness config; the installer run it schedules is the one the `Update now? [Y/n]` answer (or the IDE click) consented to (Jas 2026-10-21 ruling).",
    ("update.py", "take_result"): "0.0.26 L2 — deletes ~/.mokata/update-result.json after reporting it once. mokata's own one-shot notice file, written by the updater; nothing approved lives in it.",
    ("_updater.py", "write_result"): "0.0.26 L2 — the detached updater's result notice (~/.mokata/update-result.json, atomic replace): what happened to the update the human consented to, for the next start to report. mokata's own runtime file; never the repo or the harness config.",
    ("ide/search.py", "_write_index"): "0.0.23 C2 / 0.0.26 O13 — the IDE's local SEMANTIC INDEX (ruling R2) under gitignored temp_local/ide/semantic/: function/class chunk metadata (index.json) and their vectors (one float32 file it names), from the optional model2vec extra, stamped with the embedder id, rebuilt from the source at will and checkpointed so a big build resumes. A derived cache of code the user already wrote — no committed file, nothing approved, losing it costs one re-embed.",
    ("knowledge/crg_build.py", "_lock_holder"): "0.0.26 O13 (CRG-AUTO-BUILD) — code-review-graph's index build RUN-STATE under gitignored temp_local/crg-build/ (the per-repo build lock, the last outcome + back-off, the background builder's log) and the tool's own derived index cache `.code-review-graph/` (which it gitignores itself). Approving setup is the consent for the build (ruling R-c); first use builds by ruling R-a. No committed file, nothing approved, losing it costs one rebuild. This site reaps a DEAD builder's lock.",
    ("knowledge/crg_build.py", "_release"): "0.0.26 O13 (CRG-AUTO-BUILD) — code-review-graph's index build RUN-STATE under gitignored temp_local/crg-build/ (the per-repo build lock, the last outcome + back-off, the background builder's log) and the tool's own derived index cache `.code-review-graph/` (which it gitignores itself). Approving setup is the consent for the build (ruling R-c); first use builds by ruling R-a. No committed file, nothing approved, losing it costs one rebuild. This site removes the build lock.",
    ("knowledge/crg_build.py", "_spawn_worker"): "0.0.26 O13 (CRG-AUTO-BUILD) — code-review-graph's index build RUN-STATE under gitignored temp_local/crg-build/ (the per-repo build lock, the last outcome + back-off, the background builder's log) and the tool's own derived index cache `.code-review-graph/` (which it gitignores itself). Approving setup is the consent for the build (ruling R-c); first use builds by ruling R-a. No committed file, nothing approved, losing it costs one rebuild. This site opens the background builder's log.",
    ("knowledge/crg_build.py", "_write_json"): "0.0.26 O13 (CRG-AUTO-BUILD) — code-review-graph's index build RUN-STATE under gitignored temp_local/crg-build/ (the per-repo build lock, the last outcome + back-off, the background builder's log) and the tool's own derived index cache `.code-review-graph/` (which it gitignores itself). Approving setup is the consent for the build (ruling R-c); first use builds by ruling R-a. No committed file, nothing approved, losing it costs one rebuild. This site writes the lock / last-outcome JSON atomically.",
    ("knowledge/crg_build.py", "_remove_db"): "0.0.26 O13 (CRG-AUTO-BUILD) — code-review-graph's index build RUN-STATE under gitignored temp_local/crg-build/ (the per-repo build lock, the last outcome + back-off, the background builder's log) and the tool's own derived index cache `.code-review-graph/` (which it gitignores itself). Approving setup is the consent for the build (ruling R-c); first use builds by ruling R-a. No committed file, nothing approved, losing it costs one rebuild. This site removes ONE graph.db and its WAL/SHM/journal side files: a PARTIAL index (via `discard_partial`, never a complete one by the tool's own record), or 0.0.26 P32's side-built rebuild copy under `.code-review-graph/next-build/` when that rebuild was cancelled or failed — so the index in use is never touched by a rebuild that did not finish.",
    ("knowledge/crg_build.py", "_seed_beside"): "0.0.26 O13 (CRG-AUTO-BUILD) — code-review-graph's derived index cache `.code-review-graph/` (gitignored by the tool itself). 0.0.26 P37 (R39): the INCREMENTAL repair of an interrupted update copies graph.db (+ its WAL) into the side-build directory `.code-review-graph/next-build/`, runs `PRAGMA quick_check` on the COPY and puts back the `build_state = complete` the update began from IN THE COPY only (the index in use is never written). Called under the repo's build lock after a free-disk check; the copy is swapped in or removed (`_drop_next`). Losing it costs one repair.",
    ("knowledge/crg_build.py", "_meta_value"): "0.0.26 P37 (R39) — NOT a write: a SELECT of one `metadata` value through a READ-ONLY sqlite URI (`connect_sqlite_readonly`, `mode=ro`). The detector matches `.execute`.",
    ("knowledge/crg_build.py", "_end_update"): "0.0.26 O13 (CRG-AUTO-BUILD) — code-review-graph's index build RUN-STATE under gitignored temp_local/crg-build/. 0.0.26 P37 (R39): removes the update-attempt record `update.json` once the incremental update it recorded left the index COMPLETE (a failed or cancelled one is re-written, marked ended, through `_write_json`). Losing it costs only the 'updating…' disclosure; nothing committed or approved.",
    ("knowledge/crg_build.py", "_last_updated"): "0.0.26 P37 (R39) — NOT a write: a SELECT of `metadata.last_updated` through a READ-ONLY sqlite URI (`connect_sqlite_readonly`, `mode=ro`), which cannot create or modify the file. The detector matches `.execute`.",
    ("knowledge/crg_build.py", "_drop_next"): "0.0.26 O13 (CRG-AUTO-BUILD) — code-review-graph's index build RUN-STATE under gitignored temp_local/crg-build/ (the per-repo build lock, the last outcome + back-off, the background builder's log) and the tool's own derived index cache `.code-review-graph/` (which it gitignores itself). Approving setup is the consent for the build (ruling R-c); first use builds by ruling R-a. No committed file, nothing approved, losing it costs one rebuild. 0.0.26 P32 (R39): removes the side-build directory `.code-review-graph/next-build/` (its graph.db and the `.gitignore` the tool writes there) once a rebuild was swapped in, cancelled or failed, or its builder died — never the index in use.",
    ("knowledge/crg_build.py", "swap_in"): "0.0.26 O13 (CRG-AUTO-BUILD) — code-review-graph's index build RUN-STATE under gitignored temp_local/crg-build/ (the per-repo build lock, the last outcome + back-off, the background builder's log) and the tool's own derived index cache `.code-review-graph/` (which it gitignores itself). Approving setup is the consent for the build (ruling R-c); first use builds by ruling R-a. No committed file, nothing approved, losing it costs one rebuild. 0.0.26 P32 (R39): a FULL rebuild of a built index is written beside it (`.code-review-graph/next-build/`, code-review-graph's own CRG_DATA_DIR) and this site replaces the index in use with it in ONE `os.replace` only once code-review-graph records it complete — then drops the old file's WAL/SHM and the empty side directory. The human's Rebuild click in the paired IDE (or `mokata graph build --full`) is the consent; a cancel or failure leaves the old index COMPLETE.",
    ("knowledge/crg_build.py", "had_complete_build"): "0.0.26 P35 — NOT a write: a SELECT of `metadata.last_updated` on code-review-graph's graph.db through a READ-ONLY sqlite URI (`mode=ro`), which cannot create or modify the file. It decides that an index which EVER completed is never discarded (the kubernetes data-loss incident). The detector matches `.execute`.",
    ("knowledge/crg_nodes.py", "_select"): "0.0.26 P35 (NAV-AT-SCALE) — NOT a write: the ONE read of code-review-graph's node table (symbols, outline, definitions; P37: also its CALLS edges, for the graph views' index-first rings and call path) — a SELECT (refused otherwise, in code) on a connection opened by `connect_sqlite_readonly` (`mode=ro` URI, no pragmas), which cannot create or modify the file. The detector matches `.execute`.",
    ("memory/backends.py", "_refuse_open_store"): "0.0.32 H7b — NOT a write: `PRAGMA user_version` and a SELECT of `sqlite_master` on a connection opened by `connect_sqlite_readonly` (`mode=ro` URI, no pragmas), asked BEFORE the store's own door opens it, so a refused foreign store is left byte-identical. The detector matches `.execute`.",
    ("ide/launch.py", "_fault_log"): "0.0.32 H7b (IE-2) — the detached review window's stderr LOG beside its server record under the IDE state dir (temp_local/ide/ or the user-profile IDE dir), opened 0600 with O_NOFOLLOW and truncated per start. A diagnostic of mokata's own process: no repo file, nothing approved, losing it costs one start's log.",
    ("knowledge/crg_build.py", "probe_db"): "0.0.26 O13 (P32 moved it from `probe_index` into `probe_db`, which also probes the side-built rebuild) — NOT a write: a SELECT on code-review-graph's metadata table through a READ-ONLY sqlite URI (`mode=ro`), which cannot create or modify the file. The detector matches `.execute`.",
    ("ide/health.py", "_rebuild_ast"): "0.0.25 — the health panel's FORCE RE-PARSE: deletes mokata's own AST edge cache under gitignored temp_local/knowledge_ast/ and re-parses the source into it. A derived cache of code the user already wrote, rebuilt on a human's click in the paired IDE (token + Origin guarded); no committed file, nothing approved, losing it costs one re-parse.",
    ("ide/health.py", "_rebuild_search"): "0.0.25 — the health panel's FORCE REBUILD of the IDE's local semantic index (the same derived cache `ide/search.py:build_index` writes, under gitignored temp_local/ide/semantic/): deleted and re-embedded on a human's click in the paired IDE. No committed file, nothing approved, losing it costs one re-embed.",
    ("ide/bus.py", "write_bridge"): '0.0.25 ID.S3 / 0.0.29 H4 — the IDE LIVE-BRIDGE RECORD (stable port + hook token) under gitignored temp_local/ide/, mode 0600. Machine-local run-state the `--ide-bridge` http hooks point at; written inside apply_setup, whose batched `setup` ledger entry names settings.local.json. Content is two generated values, never repo content.',
    ("ide/handoff.py", "_write"): "0.0.26 P37 (close-confirms-background) — the IDE's job HANDOFF records under gitignored temp_local/ide/jobs/ (or ~/.mokata/ide-repos/<hash>/ide/jobs/ on an un-set-up repo, P29): which kept job (an index build/update, the meaning index, mokata update) the closing IDE handed to a detached worker or cancelled, its progress and its outcome, and the worker's log. Run-state, not the repo: no committed file, nothing approved; bounded (KEEP_RECORDS, pruned). The worker runs only the work its record's KIND maps to (`handoff.WORK`). This site writes one record atomically (temp + os.replace).",
    ("ide/handoff.py", "_prune"): "0.0.26 P37 (close-confirms-background) — the IDE's job HANDOFF records under gitignored temp_local/ide/jobs/ (or ~/.mokata/ide-repos/<hash>/ide/jobs/ on an un-set-up repo, P29): which kept job (an index build/update, the meaning index, mokata update) the closing IDE handed to a detached worker or cancelled, its progress and its outcome, and the worker's log. Run-state, not the repo: no committed file, nothing approved; bounded (KEEP_RECORDS, pruned). The worker runs only the work its record's KIND maps to (`handoff.WORK`). This site removes the records (and logs) past KEEP_RECORDS — never a live worker's.",
    ("ide/handoff.py", "_spawn"): "0.0.26 P37 (close-confirms-background) — the IDE's job HANDOFF records under gitignored temp_local/ide/jobs/ (or ~/.mokata/ide-repos/<hash>/ide/jobs/ on an un-set-up repo, P29): which kept job (an index build/update, the meaning index, mokata update) the closing IDE handed to a detached worker or cancelled, its progress and its outcome, and the worker's log. Run-state, not the repo: no committed file, nothing approved; bounded (KEEP_RECORDS, pruned). The worker runs only the work its record's KIND maps to (`handoff.WORK`). This site opens the worker's own log beside its record (append).",
    ("ide/layout.py", "save"): '0.0.32 H5c (IDE-RESIZABLE-PANELS, IDE-SPLIT-WORKSPACE, REL-6) — the IDE LAYOUT (panel sizes, which groups show, the release note dismissed) under gitignored temp_local/ide/, beside workspace.json. UI state, not the repo: it touches no committed file and approves nothing. Bounded (MAX_BYTES, allowlisted keys, clamped sizes). `load` only MOVES a corrupt file aside, never deletes or overwrites it.',
    ("ide/workspace.py", "save"): '0.0.26 P2 (ID-TABS) — the IDE WORKSPACE (open tabs, scroll, explorer dirs, mode/panel, focused session) under gitignored temp_local/ide/, beside the server record. UI state, not the repo: it touches no committed file and approves nothing. Bounded (MAX_BYTES, every list capped). `load` only MOVES a corrupt file aside (never deletes or overwrites it — the user-owned-data rule).',
    ("ide/firstrun.py", "_move_record"): '0.0.26 P39 (FIRST-RUN) — after the human ran `mokata init` from the Welcome screen\'s consent (a gated job), the IDE\'s own SERVER RECORD moves from the user profile into the now-governed repo\'s gitignored temp_local/ide/ (via `_write_record`) and the profile copy is removed, so `mokata ide` / `/mokata:review-window` find the open window where they now look. Only this process\'s own record (pid-checked); no repo file.',
    ("ide/statedir.py", "note_repo"): '0.0.26 P29 (IDE-UNINITIALIZED-REPO) — a one-line `repo.txt` label in the USER profile (~/.mokata/ide-repos/<key>/) naming which repo an un-set-up repo\'s IDE scratch state belongs to. Written once, beside the server record; touches no repo file and approves nothing.',
    ("ide/usages.py", "_unlink"): "0.0.27 P4 (ID-COPY-CONTEXT) — removes a Find Usages / Copy with Context SPILL file (owner-only, under gitignored temp_local/ide/spill/, or the user-profile IDE dir on an un-set-up repo) that this IDE wrote: on replace, discard, Cancel, failure and IDE stop, and a dead process's leftovers at the next start (pid in the name, `sweep`). Scratch for one answer — no committed file, nothing approved; losing it costs one re-run.",
    ("ide/serving.py", "_write_record"): '0.0.22 E2 — the review-window SERVER RECORD (port, pid, token) under gitignored temp_local/ide/, mode 0600, removed on exit. Transient run-state: it says whether a window is open so `/mokata:review-window` re-focuses it instead of starting another.',
    ("ide/serving.py", "_remove_record"): '0.0.22 E2 — the review-window SERVER RECORD (port, pid, token) under gitignored temp_local/ide/, mode 0600, removed on exit. Transient run-state: it says whether a window is open so `/mokata:review-window` re-focuses it instead of starting another.',
    ("ide/pairing.py", "write_pair_page"): "0.0.30 F1 (IDE pairing) — the one-time PAIRING PAGE the browser launcher is handed instead of a URL holding a secret: one private (0600) file under a random name in a fresh `mkdtemp` (`mokata-pair-*`, the per-user temp dir), never the repo. Transient: removed when its nonce is redeemed, expires (15 min) or is evicted. It touches no committed file and approves nothing. This site writes the page.",
    ("ide/pairing.py", "_remove_page_dir"): "0.0.30 F1 (IDE pairing) — the one-time PAIRING PAGE the browser launcher is handed instead of a URL holding a secret: one private (0600) file under a random name in a fresh `mkdtemp` (`mokata-pair-*`, the per-user temp dir), never the repo. Transient: removed when its nonce is redeemed, expires (15 min) or is evicted. It touches no committed file and approves nothing. This site removes the page's own dir — only a `mokata-pair-*` dir directly under the temp dir.",
    ("notify.py", "_debounced"): "Lane F — the notification RATE LIMITER's stamp, under gitignored "
        "temp_local/. It DOES write (it creates the inode and stamps its mtime — see REFUSED in "
        "test_si_6_behavioural_write_freedom); what it does not write is CONTENT. Transient "
        "run-state by every test the D5 policy applies: zero bytes of payload (the state IS the "
        "file's mtime), no user content to secret-scan, touches "
        "nothing a human approved, and there is nothing an approval could meaningfully say yes or "
        "no to — the question it answers is 'did a desktop notification fire in the last minute'. "
        "Deleting the whole file costs at most one duplicate notification. It is the same shape as "
        "`deprecation`'s once-per-repo O_EXCL marker, which is registered one door over, and it "
        "must stay ungated for the same practical reason: it sits on the propose path itself, so "
        "routing it through the WriteGate would make every gated write depend on a gated write.",
    ("memory/store.py", "MemoryStore.recall_relevant"): "DB.S5 — the CALL SITE of the usage telemetry below "
        "(`self.record_usage(...)` on the returned top-k). Registered separately from the writer "
        "because the sweep sees a caller and a callee and both deserve an answer: this is the read "
        "path that STAMPS, and it is ungated for the same reason the writer is (transient "
        "run-state, no approved content touched — see `memory/store.py:record_usage`). The stamp "
        "runs LAST, after the recall's answer exists, and cannot fail it.",
    ("memory/store.py", "MemoryStore.record_usage"): "DB.S5 — usage TELEMETRY (`hit_count` / "
        "`last_recalled_at`), transient RUN-STATE per the D5 policy, on the read path. It is not a "
        "governed durable write and there is nothing an approval could review: it touches NO "
        "content a human approved — not the `doc`, not the value, not the provenance, not the "
        "validity window — only two counter columns that exist solely to rank, and the write "
        "carries no user content to secret-scan (an integer and a clock reading). The `mark_dirty` "
        "precedent, on the memory store. Degrade-clean at THIS seam: a telemetry failure is "
        "swallowed so it can never fail the recall it rode. Deliberately does NOT journal in team "
        "mode — a monotonic counter has no CAS conflict to resolve, and un-approved rows do not "
        "belong in an approval ledger.",
    ("atomicfile.py", "atomic_write_text"): "the write PRIMITIVE itself — no target of its own",
    ("claims.py", "drive_cli"): "0.0.30 A r4 — `claims.drive_cli`, the derived-cli_direct probe: runs each no-`--yes` leaf in a SCRATCH copy of a scratch repo under the OS temp dir (own HOME) and diffs the tree; never the user's repo, never reachable from the CLI, MCP or hooks. A developer/test probe.",
    ("claims.py", "drive_cli.once"): "0.0.30 A r4 — `claims.drive_cli`, the derived-cli_direct probe: runs each no-`--yes` leaf in a SCRATCH copy of a scratch repo under the OS temp dir (own HOME) and diffs the tree; never the user's repo, never reachable from the CLI, MCP or hooks. A developer/test probe.",
    ("claims.py", "fresh_copy"): "0.0.30 A r4 — `claims.drive_cli`, the derived-cli_direct probe: copies the scratch repo (each no-`--yes` leaf runs in a SCRATCH copy of a scratch repo under the OS temp dir (own HOME) and diffs the tree; never the user's repo, never reachable from the CLI, MCP or hooks. A developer/test probe. 0.0.30 W5: the copy is made by `fresh_copy` (a new name each time), the previous one removed by `rm_tree`.",
    ("claims.py", "rm_tree"): "0.0.30 A r4 — `claims.drive_cli`, the derived-cli_direct probe: copies the scratch repo (each no-`--yes` leaf runs in a SCRATCH copy of a scratch repo under the OS temp dir (own HOME) and diffs the tree; never the user's repo, never reachable from the CLI, MCP or hooks. A developer/test probe. 0.0.30 W5: the copy is made by `fresh_copy` (a new name each time), the previous one removed by `rm_tree`.",
    ("claims.py", "apply"): "0.0.30 A — `python -m mokata.claims --apply`, a developer door: rewrites the marked blocks of the docs named in claims.BLOCK_HOMES through the atomic helper. Not a user write surface: not reachable from the CLI, MCP or hooks, and it writes documentation the maintainer then reviews in git.",
    ('atomicfile.py', '_exclusive_temp.create'): "0.0.30 B round 5 label (raw `os.open` with a write flag, lane C's finding) — the atomic helper's own O_EXCL temp beside the file it replaces; no target of its own",
    ('deprecation.py', 'warn_deprecated'): "0.0.30 B round 5 label (raw `os.open` with a write flag, lane C's finding) — an O_EXCL once-only notice MARKER under temp_local/ — empty, never read as content",
    ('deprecation.py', 'warn_removed'): "0.0.30 B round 5 label (raw `os.open` with a write flag, lane C's finding) — an O_EXCL once-only notice MARKER under temp_local/ — empty, never read as content",
    ('gate_hook.py', 'notice_once'): "0.0.30 B round 5 label (raw `os.open` with a write flag, lane C's finding) — an O_EXCL once-per-session notice MARKER in the run-state dir",
    ('govern/graph_required.py', 'fire_upgrade_notice_once'): "0.0.30 B round 5 label (raw `os.open` with a write flag, lane C's finding) — an O_EXCL once-only notice MARKER in the run-state dir",
    ('knowledge/crg_build.py', '_acquire'): "0.0.30 B round 5 label (raw `os.open` with a write flag, lane C's finding) — the graph build's O_EXCL LOCK file (pid + time), reaped when its holder dies",
    ('knowledge/graph_adopt.py', 'disclose_first_use'): "0.0.30 B round 5 label (raw `os.open` with a write flag, lane C's finding) — an O_EXCL first-use disclosure MARKER in the run-state dir",
    ('merge_lock.py', 'IndexLock.acquire'): "0.0.30 B round 5 label (raw `os.open` with a write flag, lane C's finding) — git's own `index.lock` (O_EXCL), held for the span of a human-approved merge",
    ('notify.py', 'claim_first_notice'): "0.0.30 B round 5 label (raw `os.open` with a write flag, lane C's finding) — an O_EXCL once-only notice MARKER under temp_local/",
    ('oslock.py', '_open'): "0.0.30 B round 5 label (raw `os.open` with a write flag, lane C's finding) — the advisory LOCK sidecar (O_RDWR|O_CREAT, no content) beside a store mokata owns",
    ('winacl.py', '_probe'): "0.0.30 B round 5 label (raw `os.open` with a write flag, lane C's finding) — a random O_EXCL probe file in a folder being made private, removed at once",
    ('winacl.py', 'create_private_file'): "0.0.30 B round 5 label (raw `os.open` with a write flag, lane C's finding) — the owner-only O_EXCL file primitive; no target of its own — every caller is registered for the file it makes",
    ("human_acts.py", "write_caller_path"): "0.0.30 B round 5 (D22) — THE write primitive for a "
        "path a CALLER names: refuses the protected folders, an existing name with a second link or "
        "that IS a protected file, then replaces a temp over the NAME (never writes through it). No "
        "target of its own — every caller is registered for the write it makes (pinned below).",
    ("ide/tableview.py", "spool_revision"): "0.0.30 B round 5 label (NamedTemporaryFile "
        "delete=False) — a side file of `git show` inside the TemporaryDirectory `diff_files` "
        "creates and removes; read once for a table diff, never a governed write.",
    ("plans.py", "export_plan"): "0.0.30 B round 5 label (was `shutil.copyfile`, now "
        "`write_caller_path`) — `mokata plan export [--to DIR]`: the user's own command copying "
        "their plan to a committable folder they name; never clobbers without --force. Refused "
        "into `.mokata/` / `.claude/`, replaced over the name.",
    ("winacl.py", "make_private_dir"): "0.0.28 C — the born-private DIRECTORY primitive (a 0700 / "
        "one-ACE-DACL mkdir); no target of its own — every caller names the directory and is "
        "registered for it (`safedir._step`, `usages.SpillWriter`, `human_acts._ensure_dir` — the "
        "passphrase record's own directory, 0.0.30 TR-1)",
    ("winacl.py", "_staged_create"): "0.0.28 C — macOS only: the private file is created in an "
        "ACL-stripped stage directory under the SAME parent and linked into place; the "
        "`create_private_file` primitive's own mechanism, no target of its own",
    ("winacl.py", "_unlink"): "0.0.28 C — removes a file this module JUST created when it could "
        "not be verified private (nothing left behind), or the volume probe's own two scratch files "
        "(`_probe`, round 2: decided by behaviour); never a pre-existing entry",
    ("cli_commands/diagnostics.py", "_unlink"): "0.0.29 H4 — `mokata doctor --fix` (the human's "
        "yes or `--yes`, ledgered by `_fix_ledger`): removes mokata's OWN weak IDE server record "
        "once its IDE stopped, or when no IDE of this repo answers on its port; never a file "
        "another user owns (the plan refuses it)",
    ("atomicfile.py", "_replace"): "0.0.23 cut — the primitive's own rename, retried on Windows "
        "while another process holds the target; called only by `atomic_write_text`, no target "
        "of its own",
    ("knowledge/user_prefs.py", "record_graph_decline"): "GR.S2 — the USER's own standing "
        "preference (a graph-adoption decline) recorded in ~/.mokata, NOT a governed PROJECT "
        "durable write. Recording the human's explicit 'no' is like temp_local run-state, not a "
        "silent project change (P2 governs project code/config/memory writes); the OPT-IN adopt "
        "that DOES write the project manifest goes through the gate (graph_adopt._commit, GATED).",
    ("extras_install.py", "record_extra_decline"): "DB.S4 — the SAME class as "
        "`user_prefs.record_graph_decline` directly above, generalised: the USER's standing 'no' "
        "to an optional extra (the embeddings model), recorded in ~/.mokata/extra_declines.json. "
        "Not a governed PROJECT write — nothing in the repo changes, and the whole point of the "
        "record is that the human is never asked again. The consent it guards is the gate; this "
        "is only its memory. (The ACCEPT path writes no project file at all — it runs pip.) "
        "(0.0.26 L1: the mode-wide decline from `adoption_modes` is GONE with the mode's self-"
        "install — setup no longer asks, so there is no 'no' to remember.)",
    ("govern/ledger.py", "AuditLedger.record"): "the audit ledger IS the record of gate decisions "
                                    "— gating it would recurse",
    ("govern/ledger.py", "AuditLedger._write_counter"): "the ledger's O(1) seq sidecar (MS.S3)",
    ("team_journal.py", "TeamJournal._append_all"): "the journal is the PRE-commit buffer. The GATED write path "
                                    "(`append`) reaches it from inside the gate's commit closure "
                                    "(journal-first, C5) — but that is only ONE of its callers, and "
                                    "this entry used to name it as if it were the only one. It is "
                                    "not: the flusher's `mark_flushed`/`mark_conflict`/"
                                    "`mark_blocked` append under the FLUSH mutex (no gate, and a "
                                    "DIFFERENT lock), and `resolve`/`recover_stranded_floor` append "
                                    "under no lock at all. Those markers are journal bookkeeping, "
                                    "not new durable content — each records the fate of an ALREADY-"
                                    "gated entry — so the write stays ungated by design. But the "
                                    "old wording implied a single-lock serialisation that never "
                                    "held for them, which is precisely how MS.S8's Windows "
                                    "append-clobber survived review: `_append_all` now takes its OWN "
                                    "append lock, because nothing above it does. "
                                    "DB.S7d renamed the funnel `_append` → `_append_all` (it takes "
                                    "a LIST) and left `_append` as its one-record case, so the "
                                    "lock/gate posture above is unchanged — but the funnel now also "
                                    "carries `resolve_group`, a WHOLE-approval verdict. That is "
                                    "still journal bookkeeping over already-gated entries: the "
                                    "human decision it records was itself taken inside "
                                    "`MemoryStore.apply_group_decision`'s WriteGate, and the "
                                    "multi-record write exists precisely so those N records cannot "
                                    "land apart from one another.",
    ("team_journal.py", "TeamJournal.compact"): "J-PERF — journal COMPACTION, and the one rewrite in a "
                                    "file that is otherwise append-only. It is not a durable "
                                    "write in the governed sense because it adds NOTHING: it "
                                    "rewrites the temp_local journal with a subset of its own "
                                    "existing lines (kept byte-for-byte — no re-serialisation), "
                                    "dropping only ids the replay has already resolved to "
                                    "FLUSHED. Those entries are done and their audit record "
                                    "lives on the LEDGER (`team_flush`, C5), not here; nothing "
                                    "reads a flushed journal record. Every caller-visible read "
                                    "(pending/conflicts/blocked) is identical across it, so "
                                    "there is no change for a gate to show a human. Same class "
                                    "as `_append` above — journal bookkeeping over already-"
                                    "gated entries — and it runs under the APPEND lock (not the "
                                    "flush mutex, which excludes flushers only) with "
                                    "`atomic_write_text`, so a crash leaves the whole old file.",
    # `("migrate_channels.py", "_write_marker")` stood here until 0.0.18 lane D slice 4 DELETED
    # that module with the vault channel. The entry is removed rather than re-pointed: its subject
    # was a marker recording that a channel migration had happened, and there is no longer a
    # channel migration to record. Its history — stage 17 closing the ungated `dst.write_bundle`
    # re-home that this entry once had to declare — is preserved in the two `write_bundle` entries
    # above, which is where a reader chasing that call site now arrives.
    ("progress_events.py", "ProgressLog.append_event"): "append-only run telemetry under "
                                                        "temp_local/",
    ("govern/evidence.py", "record_evidence"):
        "0.0.23 D8 (EV-GATE) — append-only gate-outcome EVIDENCE under temp_local/evidence/"
        "<run_id>/: observability tier, the same class as `progress_events` above. It records what "
        "a gate already decided (verdict, typed artifacts, the checks it exercised); it changes no "
        "code, memory or config, and the gate it describes has already run.",
    # R1.S1a — the typed event stream. FOUR sites, because the sweep sees SQL statements and not
    # just methods, and each one deserves its own answer rather than a shared wave.
    ("events/store.py", "EventStore.emit"):
        "R1.S1b — the typed event stream's ONLY writer, and it is a PROJECTION. Every row it "
        "INSERTs is derived from a ledger entry that has already been written (and, for a gate "
        "decision, already gated): the event carries that entry's `ledger_seq` and the ledger's "
        "hash chain is its integrity. Gating the projection would be gating the same decision "
        "twice, and the second gate would fire after the first had already committed. It holds "
        "no content — ids, verdicts and counts — under temp_local/, same class as the progress "
        "log one line up.",
    ("events/store.py", "EventStore._connect"):
        "the schema DDL (`CREATE TABLE IF NOT EXISTS` + two indexes) and two PRAGMAs. It brings "
        "the store into being and writes no data; the sweep sees `execute`, which is right — a "
        "DDL statement IS a durable write, and saying 'it is only CREATE TABLE' is the kind of "
        "reasoning-from-names this register exists to refuse.",
    ("events/store.py", "EventStore.query"):
        "a SELECT. It is here because the sweep classifies by RECEIVER and not by leading verb "
        "(the `project_edges` lesson: a statement assembled elsewhere defeats a verb filter), so "
        "a read lands in the same net as a write and gets the same one-line answer.",
    ("events/store.py", "EventStore.count"): "a SELECT COUNT — same reading as `query` above.",
    ("events/store.py", "EventStore.max_seq"):
        "CM.S5 review F7 — `SELECT MAX(seq)`. Same reading as `count` above: a read caught by a "
        "sweep that classifies by RECEIVER rather than by leading verb. ⚠ It exists as a THIRD "
        "reader beside `count` and `after_seq` because those two answer an unreadable store and "
        "an empty one with the same value, and a publisher must tell them apart — this one "
        "answers `None` for unreadable, and nothing in it writes.",
    ("events/store.py", "EventStore.after_seq"):
        "CM.S5 — the RESUME read (`WHERE seq > ?`, oldest first). Same reading as `query`: a "
        "SELECT, caught by a sweep that classifies by RECEIVER rather than by leading verb, and "
        "given the same one-line answer. ⚠ It is a separate method from `query` ON PURPOSE (the "
        "two orderings are two contracts, and a flag that inverts one silently is how a publisher "
        "loses the middle of its backlog), so it earns its own register key rather than hiding "
        "under its sibling's.",
    ("events/store.py", "EventStore.window"):
        "0.0.27 P12 — the activity timeline's PAGE read: one `SELECT … ORDER BY seq DESC LIMIT ?` "
        "subquery per session id and one for the run, merged by an outer `SELECT … UNION`, over "
        "`_read_connect` (the reader connection, which runs no DDL). Same reading as `query`: a "
        "SELECT caught by a sweep that classifies by RECEIVER rather than by leading verb; "
        "nothing in it writes.",
    ("events/store.py", "EventStore.read_run_readonly"):
        "0.0.27 P14 — the next-step hints' per-run read: one `SELECT … ORDER BY seq DESC LIMIT ?` "
        "subquery per session id and one for the run, merged by `UNION`, over "
        "`connect_sqlite_readonly` (`mode=ro`, and `immutable=1` when no WAL side file exists, so "
        "not even a `-shm` is created). Bracketed by a before/after signature; a SELECT caught by a "
        "sweep that classifies by RECEIVER rather than by leading verb — nothing in it writes.",
    ("events/store.py", "EventStore.count_for"):
        "0.0.27 P12 — the timeline's total: `SELECT COUNT(*)` per session id plus one for the run "
        "(excluding the sessions already counted), over `_read_connect`. Same reading as `count`: "
        "a read in the receiver net, nothing in it writes.",
    ("state.py", "StateStore._atomic_write"): "StateStore — process/run state under temp_local/",
    # 0.0.30 C (ST-8) — the STATE DOOR. Every read-modify-write of a JSON state file goes through
    # these; the writers that delegate to them (flush liveness, the reset tombstone, the publish
    # marks, the IDE workspace's aside) are DERIVED now, not hand-written here.
    ("state.py", "StateStore.update"): "0.0.30 C — the state door's locked RMW of process/run state "
        "under temp_local/ (refuses or sets aside an unreadable file; never reads it as absent)",
    ("state.py", "rmw_json"): "0.0.30 C — the same door for a JSON state file outside a StateStore "
        "(flush liveness, session index, publish marks, the user-scoped reset tombstone)",
    ("state.py", "set_aside"): "0.0.30 C — the human remedy (`mokata doctor --fix`, the IDE "
        "workspace): copy an unreadable state file aside, then remove the live file. Nothing deleted",
    ("state.py", "_clear_sidecar"): "0.0.30 C — removes the `.unreadable` note beside a state file "
        "once it reads again; run-state only",
    ("state.py", "_unlink_quiet"): "0.0.30 C — removes the door's own temp/aside on a failed set-aside",
    ("atomicfile.py", "_exclusive_copy"): "0.0.30 C — the aside copy: an O_EXCL byte copy of an "
        "unreadable state file to a NEW `.corrupt-…` name; never over an existing file",
    ("atomicfile.py", "copy_aside"): "0.0.30 C — the aside of a SYMLINKED state file is kept as a "
        "link (`os.symlink` to the same target, a NEW `.corrupt-…` name); its target is never followed",
    ("state.py", "_note_sidecar"): "0.0.30 C — the `.unreadable` note (a fixed code, O_EXCL) beside a "
        "refused state file; run-state only",
    ("govern/resume.py", "PipelineCheckpoint._save"): "0.0.30 C — the pipeline checkpoint, run-state "
        "under temp_local/, saved through `StateStore.update` (the door)",
    ("state.py", "StateStore.delete"): "StateStore — process/run state under temp_local/",
    ("knowledge/ast_backend.py", "AstBackend._save_cache"): "GR.S1 — the incremental AST edge cache under "
                                                 "temp_local/ (transient, same class as run state; "
                                                 "a missing/torn cache is a silent full re-parse). "
                                                 "Stores symbols/paths/lines only, never source text.",
    ("knowledge/freshness.py", "mark_dirty"): "GR.S4 — the graph dirty-set under temp_local/ "
                                              "(transient run-state, GR.S1-cache precedent; the "
                                              "PostToolUse async observability lane). Stores touched "
                                              "PATHS only, never content; an append failure just "
                                              "means the next query reconciles via HEAD/mtime.",
    ("knowledge/freshness.py", "drain_dirty"): "GR.S4 — consume-and-clear of the temp_local/ graph "
                                              "dirty-set (rename-then-read). Transient run-state, "
                                              "same class as the AST cache; never a governed write.",
    ("govern/cache.py", "_record_observation"):
        "0.0.23 E1 (HP.S5) — the per-session cache-prefix fingerprint state + its observation log "
        "under temp_local/cache_prefix/. Transient run-state on the injection ledger's reading: "
        "it stores sha256 FINGERPRINTS and byte counts of the mokata prefix, never content; it "
        "is derived (deleting it costs one re-baseline); written only on a session's first "
        "sighting or a change, bounded by size, and `observe_prefix` never raises.",
    ("worktree_manage.py", "_write_seen"):
        "0.0.23 E3 (WT.S3 FR-WT-4) — the last-seen git-worktree PATH set behind the SessionStart "
        "'new worktree' notice, under temp_local/. Transient run-state (paths only, derived from "
        "git's own admin files); deleting it costs one silent re-baseline. Written only when the "
        "set changed; `new_worktree_notice` never raises.",
    ("injection_ledger.py", "record_injected"):
        "H-1a S4 — the per-session already-injected ledger under temp_local/. Transient "
        "run-state on the GR.S4 dirty-set pattern above, and the same reading: P2 gates DURABLE "
        "writes (memory, code, config) and this is run-tracking. Stores memory item IDs only, "
        "never item CONTENT, and it is derived — deleting it costs a session one repeated "
        "injection and nothing else. Append-only (a single O_APPEND write), no update path, no "
        "delete path, and it never raises.",
    # 0.0.26 O12b — the SessionStart briefing's slow lines, cached and background-refreshed.
    ("briefing_cache.py", "store"):
        "0.0.26 O12b — the background-refreshed briefing answers (`lines.json`: the git status "
        "line, due intentions, the dependency / wiring / skills / MCP checks, each with a "
        "stat-signature key and when it was taken) under temp_local/briefing/, written atomically by "
        "the detached refresher. Entirely derived; deleting it costs one 'being checked' briefing.",
    ("briefing_cache.py", "derived"):
        "0.0.26 O12b — the memory-derived briefing lines (rules, 'changed since last session') "
        "cached against EXACTLY the files they read (`derived.json` under temp_local/briefing/). "
        "Never served stale: a moved input re-derives them. Derived only.",
    ("briefing_cache.py", "store_resume"):
        "0.0.28 F — the next-step answer (`resume.json` under temp_local/briefing/: one entry per "
        "repo), keyed on exactly the paths `hints.derive` read; written atomically by the detached "
        "refresher. Entirely derived; deleting it costs one derive in the hook.",
    ("briefing_cache.py", "_acquire"):
        "0.0.26 O12b — the briefing refresher's one-per-repo O_EXCL lock file under "
        "temp_local/briefing/; a stale one is taken over. Run-state only.",
    ("briefing_cache.py", "_release"):
        "0.0.26 O12b — removes the briefing refresher's own lock file. Run-state only.",
    # 0.0.26 O12 — the SessionStart briefing's structure line, cached off the session-start path.
    ("knowledge/structure_cache.py", "store"):
        "0.0.26 O12 — the briefing's one-line code-structure summary (`structure.json`: the line "
        "and a stat-signature key) under temp_local/briefing/, written atomically by the detached "
        "refresher or by a human-run `mokata bootstrap`. Module NAMES only, entirely derived from "
        "the AST floor; deleting it costs one 'being summarised' briefing.",
    ("knowledge/structure_cache.py", "_acquire"):
        "0.0.26 O12 — the structure refresher's one-per-repo O_EXCL lock file under "
        "temp_local/briefing/; a stale one is taken over. Run-state only.",
    ("knowledge/structure_cache.py", "_release"):
        "0.0.26 O12 — removes the structure refresher's own lock file. Run-state only.",
    # 0.0.26 O12 (USER-PROMPT-SUBMIT-6S) — the per-prompt recall's graph tier, precomputed OFF the
    # prompt path. All five write ONLY under temp_local/recall_graph/, hold token VERDICTS (an
    # identifier and a bool), never memory content or source text, and are entirely derived: deleting
    # the directory costs one turn's graph ranking and one background re-lookup.
    ("memory/graph_anchors.py", "CachedGraphScorer.request_warm"):
        "0.0.26 O12 — appends the prompt's identifier tokens that have no fresh verdict to the "
        "lookup queue (`want`, one O_APPEND write) under temp_local/recall_graph/. Run-state on the "
        "GR.S4 dirty-set pattern: P2 gates durable writes of facts; this is a work queue of "
        "identifiers, bounded per prompt (MAX_WANT_PER_PROMPT) and drained by the warmer.",
    ("memory/graph_anchors.py", "_acquire"):
        "0.0.26 O12 — the warmer's one-per-repo O_EXCL lock file (its pid) under "
        "temp_local/recall_graph/; a stale one (> LOCK_STALE_SECS) is taken over. Run-state only.",
    ("memory/graph_anchors.py", "_release"):
        "0.0.26 O12 — removes the warmer's own lock file on exit. Run-state only.",
    ("memory/graph_anchors.py", "_take_wanted"):
        "0.0.26 O12 — claims the lookup queue by rename and deletes the claimed copy after reading "
        "it, so a token queued meanwhile lands in a fresh queue. Run-state only.",
    ("memory/graph_anchors.py", "_write_cache"):
        "0.0.26 O12 — the verdict cache (`anchors.json`: token -> bool, a freshness key of stat "
        "signatures, failure timestamps) written atomically by the detached warmer. Derived from "
        "the code graph alone, bounded (MAX_CACHED), and ignored the moment its key goes stale.",
    ("knowledge/anchor_fingerprints.py", "_write_record"):
        "H-6 S1 — the DURABLE anchor→fingerprint record under temp_local/ (H-6 plan of record, "
        "decision #5). It differs from the two GR.S4 entries above in ONE respect and it is worth "
        "naming, because that difference is the whole slice: this record is NOT session-scoped, it "
        "outlives the session that wrote it. That does not make it a governed write. P2 gates "
        "durable writes of FACTS — memory, code, config — and this holds nothing a human said: it "
        "stores a content HASH per anchored path (never source text, never an item's value), and "
        "every byte of it is re-derivable by re-hashing the repo. Losing it costs one silent "
        "re-record and can never cost a fact. The SQLite memory store lives under the same "
        "directory and outlives every session too — durability is not the gating question.",
    ("govern/calibration.py", "save_cursor"):
        "H-2 \u2014 the transcript READ BOOKMARK under temp_local/calibration/, on the GR.S4 "
        "dirty-set pattern two entries up and for the same reading: P2 gates durable writes of "
        "FACTS \u2014 memory, code, config \u2014 and this holds `{session_id, offset}`, two values that "
        "say where a file was last read to. It stores no transcript content of any kind (the "
        "adapter it serves counts characters and drops the text in one expression), nothing a "
        "human said, and nothing that is not re-derivable: deleting it costs ONE re-read of one "
        "window, and because the ratio it feeds is a quotient of totals, a re-read moves that "
        "ratio by nothing at all. It is also the reason the write is best-effort rather than "
        "loud \u2014 see its SUPPRESS_OK entry in the D5 register.",
    ("session_state.py", "SessionScopedStore.update"): "session run-state under temp_local/",
    ("session_state.py", "SessionScopedStore.delete"): "session run-state under temp_local/",
    ("session_state.py", "SessionScopedStore.delete_session_state"):
        "session run-state under temp_local/ — the same class as `delete` and `update` either "
        "side of it, and it exists because they disagreed. `exists()` answers True for a scoped "
        "key when only the pre-MS.S2 unscoped singleton is on disk (a deliberate fallback), while "
        "`delete` removes only `name__<sid>` — so the CLEAN-RESUME rule asked for every present "
        "key, deleted files that were not there, and reported `cleared: []` while the replaced "
        "session's `approved_approach` survived (stage 10 review F3). This one removes both. Still "
        "not a governed durable write: the subject is session run-state under temp_local/, and the "
        "clean resume itself is the step a human approved.",
    ("govern/revert.py", "ReversibleStateStore.revert"): "undo of a state write under temp_local/",
    ("flush_liveness.py", "store_state"): "flush backoff/liveness state under temp_local/",
    ("flush_liveness.py", "clear_state"): "flush backoff/liveness state under temp_local/",
    ("team_health.py", "store"): "health verdict cache under temp_local/",
    ("branch_protection.py", "ProtectionCache.store"): "0.0.22 A1 — the last-read branch-protection "
        "CACHE under the user's XDG cache dir (never a repo): a copy of a document GitHub served, "
        "with its read time. Not governed content and nothing a human approves; losing it costs a "
        "refusal (cache MISS) at the next degraded cut, which is the safe direction.",
    ("branch_protection.py", "ProtectionCache.forget"): "0.0.22 A1 — drops that same cache entry "
        "when a successful read says the branch has NO protection; same file, same reasoning.",
    ("swallow.py", "_flush"): "0.0.31 X2a (ERRORS-RECORDED, ruling J16) — the swallowed-error door's "
        "count file: one new O_EXCL 0600 file under `<user cache>/mokata/swallowed/` (never a repo, "
        "never through a link), at most 64 KiB, the folder pruned to 64 files. Each row is a module "
        "name, a line, a function name, an exception type name and a count — never a path or a "
        "message. Diagnostics the user reads, not governed content and nothing a human approves; "
        "losing it loses a count.",
    ("pycache.py", "prune"): "0.0.29 F (HOOK-PYCACHE-COLD-AND-STALE) — deletes CPython bytecode for "
        "sources that no longer exist, only inside a resolved `<user cache>/mokata/pycache` root "
        "(never a repo, never through a link; a no-op on Windows). A derived cache the interpreter "
        "rebuilds on demand: not governed content and nothing a human approves.",
    ("visibility.py", "capture_session_snapshot"): "session baseline snapshot under temp_local/",
    ("plans.py", "write_plan_file"): "plan drafts under temp_local/ (the PLAN is gated, not the "
                                     "draft file)",
    ("governance_view.py", "write_governance_dashboard"): "derived HTML under temp_local/",
    ("plugin_cache.py", "record_plugin_root"): "machine-local cache under ~/.mokata (outside the "
                                               "repo)",
    ("plugin_runtime.py", "_write"): "0.0.26 L8 — the plugin route's runtime records under "
        "${CLAUDE_PLUGIN_DATA} (Claude Code's per-plugin data dir, outside the repo): the pinned "
        "interpreter's path, the MCP server's pid/version, the last hook stamp. A cache of where "
        "the pinned env is; losing it costs one slower hook.",
    ("plugin_runtime.py", "record_runtime"): "0.0.26 L8 — removes ANOTHER version's runtime "
        "record from that same data dir after an update (its shim is gone with it).",
    ("cli_commands/knowledge.py", "cmd_ci_check"): "ephemeral CI PR-comment body at an operator-"
                                                   "named --comment-file",
    ("vault.py", "vault_pull"): "copies an ALREADY-gated, hash-verified vault artifact out to an "
                                "operator-named dest (0.0.14 DEPRECATES the vault transport). "
                                "DB.S9 (0.0.13) AUDITED this annotation and confirmed it accurate: "
                                "the re-hash-and-refuse has been in `vault_pull` since 35d, so "
                                "'hash-verified' was never aspirational. DB.S9 added only the "
                                "AUDIT of a caught tamper (`vault_integrity` ledger row) — the "
                                "verification itself was already there. 0.0.30 D21: the dest "
                                "is a WRITE — `refuse_protected_dest` refuses `.mokata/` and "
                                "`.claude/` inside this function, the CLI pull runs it inside a "
                                "WriteGate commit and the MCP tool is a propose-only write; "
                                "`team._join_vault` passes no dest.",
    # ==================================================================================
    # SI.6-DELEGATED-BLINDNESS — the SQL receiver class (0.0.17 stage 1a). 50 sites the sweep
    # could not see at all until this stage; 6 of them are GATED (above) and these 44 are not.
    # There is NO blanket "SELECT is fine" rule and NO reasoning from a function's name: each line
    # below says what THAT statement does and why nothing about it is a governed durable write.
    # ==================================================================================

    # ---- memory/_sqlite.py — the one connection factory. PRAGMAs, not rows.
    ("memory/_sqlite.py", "_apply_pragmas"): "SI.6-DB — `PRAGMA busy_timeout=` on a connection "
        "just opened. A per-CONNECTION setting that lives and dies with the handle: it stores no "
        "byte, and two processes setting it differently disagree about nothing durable.",
    ("memory/_sqlite.py", "_current_mode"): "SI.6-DB — `PRAGMA journal_mode` with no `=`, i.e. a "
        "HEADER READ (its own docstring says so, and says why: a read needs no exclusive lock). "
        "Reads the mode, changes nothing.",
    ("memory/_sqlite.py", "_switch_to_wal"): "SI.6-DB — `PRAGMA journal_mode=WAL`. This one DOES "
        "change a durable byte (the db header) and is registered rather than waved through for "
        "exactly that reason. It is still not a governed write: it changes HOW the store journals, "
        "never WHAT it holds — no item, no value, no provenance, nothing a reviewer could be shown "
        "and nothing to secret-scan. MS.S7's whole point is that a sibling process making the same "
        "switch is a WIN, not a conflict, which is only true of a setting with no content.",

    # ---- memory/backends.py — SQLiteBackend + PostgresBackend. Schema, derived indexes, reads.
    # Every key here is now CLASS-QUALIFIED (0.0.17 review F1). Eleven of these entries used to be
    # one-per-NAME and therefore covered both engines with one sentence; each is now split, and the
    # split halves name their own engine and their own statement rather than saying "on both".
    ("memory/backends.py", "SQLiteBackend.__init__"): "SI.6-DB — `CREATE TABLE IF NOT EXISTS "
        "memory` + `CREATE INDEX IF NOT EXISTS memory_subject` on first open of the LOCAL store "
        "(backends.py:440, :463). Idempotent provisioning of mokata's own empty table: it creates "
        "a place for facts, it does not assert one. Gating it would put a human approval in front "
        "of opening a database. (`PostgresBackend.__init__` executes no statement of its own — the "
        "shared schema is `teamdb.py:_run_ddl`'s, below — so it is not a site and has no entry.)",
    ("memory/backends.py", "SQLiteBackend.fts5_available"): "SI.6-DB — a CAPABILITY PROBE: creates and "
        "immediately drops `temp.mokata_fts5_probe` to find out whether this SQLite build has "
        "FTS5. It runs against the `temp` schema, which is per-connection and vanishes with it, so "
        "nothing durable is touched at all — the probe's only output is a boolean.",
    ("memory/backends.py", "SQLiteBackend._ensure_fts"): "SI.6-DB — creates the FTS5 virtual table, its three "
        "sync triggers, and backfills it by SELECTing rows that are already in `memory`. A "
        "DERIVED INDEX over already-gated content, re-derivable in full from the rows it indexes: "
        "the `memory/reembed.py:run_reembed` reading exactly ('a recomputed index, not a change to "
        "what memory SAYS'). Deleting it costs one rebuild and can never cost a fact.",
    ("memory/backends.py", "SQLiteBackend._ensure_scope_columns"): "SI.6-DB — `PRAGMA table_info(memory)` then "
        "`ALTER TABLE memory ADD COLUMN` for the TM.S6 scope/precedence columns. Schema migration "
        "of mokata's own table, adding EMPTY columns; no row's content changes and there is "
        "nothing for a gate to preview.",
    ("memory/backends.py", "SQLiteBackend._ensure_lifecycle_columns"): "SI.6-DB — the `valid_from`/`valid_to` "
        "twin of `_ensure_scope_columns` directly above. Same reading: empty columns, no content.",
    ("memory/backends.py", "SQLiteBackend._ensure_edges"): "SI.6-DB — `CREATE TABLE IF NOT EXISTS` for the local "
        "edges table plus its two partial indexes, and `ALTER TABLE … ADD COLUMN` for a store "
        "provisioned before DB.S7a. Schema only; the rows that later land in it are projected by "
        "`memory/edges.py:project_edges`, which is GATED above.",
    ("memory/backends.py", "SQLiteBackend._backfill_scope_columns"): "SI.6-DB — a one-shot `UPDATE memory SET "
        "scope_level=…` that PROJECTS each row's own already-stored `doc` JSON into the new "
        "columns, then stamps `PRAGMA user_version` so it never runs twice. It adds nothing and "
        "changes nothing a human approved: every value it writes is read out of the same row's "
        "`doc`. A re-derivation of stored content into a queryable shape is the `_ensure_fts` "
        "class, not a new assertion.",
    ("memory/backends.py", "SQLiteBackend._backfill_lifecycle_columns"): "SI.6-DB — the lifecycle twin of "
        "`_backfill_scope_columns` above: projects `$.valid_from` (falling back to the row's own "
        "`provenance.created_at`) out of the row's `doc` into its column, guarded by the same "
        "`user_version` stamp. Same reading — a projection of the row's own content.",
    ("memory/backends.py", "SQLiteBackend._backfill_edges"): "DB.S7a — the v5 edge MIGRATION for an existing "
        "local store: reads every `doc`, re-derives the edges those already-gated docs assert, and "
        "inserts them, then stamps `user_version`. It asserts nothing new — every edge is derived "
        "from a doc a human already approved — and the refs whose target item is absent are SKIPPED "
        "and COUNTED (`edge_backfill_skipped`) rather than invented. Same class as `_ensure_fts`: "
        "a derived index, rebuildable from the rows it reads.",
    ("memory/backends_postgres.py", "PostgresBackend._read_edges_present"): "SI.6-DB — `SELECT to_regclass(%s)`, i.e. 'does "
        "the shared edges table exist on this DB'. A capability probe that reads the catalogue.",
    ("memory/backends_postgres.py", "PostgresBackend._read_scope_backfilled"): "SI.6-DB — reads one flag column off the "
        "shared `schema_version` row to learn whether the scope backfill has run. Read-only.",
    ("memory/backends.py", "SQLiteBackend.get"): "SI.6-DB — `SELECT doc FROM memory WHERE id=?` "
        "(backends.py:1011). One item out by id; no write path.",
    ("memory/backends_postgres.py", "PostgresBackend.get"): "SI.6-DB — `SELECT doc, revision …` "
        "(backends.py:1406). One item out by id, plus the shared row's revision, which is what "
        "makes a later CAS possible. Read-only.",
    ("memory/backends.py", "SQLiteBackend.all"): "SI.6-DB — `SELECT doc FROM memory … ORDER BY "
        "seq` (backends.py:1045): the whole (scoped, filtered) item list out. No write path.",
    ("memory/backends_postgres.py", "PostgresBackend.all"): "SI.6-DB — the shared table's twin of the "
        "sqlite listing above (backends.py:1463). No write path.",
    ("memory/backends.py", "SQLiteBackend.hydrate"): "SI.6-DB — bulk `SELECT` of docs for the "
        "recall path's candidate set (backends.py:1085). Read-only by construction.",
    ("memory/backends_postgres.py", "PostgresBackend.hydrate"): "SI.6-DB — the shared table's bulk `SELECT` "
        "of the same candidate set (backends.py:1542). Read-only by construction.",
    ("memory/backends.py", "SQLiteBackend.open_edges"): "DB.S7a — `SELECT` of an item's currently-"
        "open edges (`open_edges_sql`, backends.py:838). The read half of the edge substrate whose "
        "write half is `memory/edges.py:project_edges`, GATED above.",
    ("memory/backends_postgres.py", "PostgresBackend.open_edges"): "DB.S7a — the shared edges table's twin "
        "of the read above (backends.py:1386). Read-only.",
    ("memory/backends.py", "SQLiteBackend.expand_from"): "DB.S7b — the bounded recursive-CTE "
        "traversal (`expansion_sql`, backends.py:854). A `WITH RECURSIVE … SELECT`: it walks edges "
        "and returns rows, and the bound exists to cap its COST, not its authority. No write.",
    ("memory/backends_postgres.py", "PostgresBackend.expand_from"): "DB.S7b — the shared table's twin of "
        "the recursive traversal above (backends.py:1400). No write.",
    ("memory/backends.py", "SQLiteBackend.lexical_search"): "SI.6-DB — the BM25 (`bm25(…) MATCH`) "
        "ranking SELECT (backends.py:618). A ranking read; the FTS index it reads is maintained by "
        "`SQLiteBackend._ensure_fts` above.",
    ("memory/backends_postgres.py", "PostgresBackend.lexical_search"): "SI.6-DB — the `ts_rank(… @@ …)` "
        "ranking SELECT on the shared table (backends.py:1586). A ranking read.",
    ("memory/backends_postgres.py", "PostgresBackend.index_epoch"): "DB.S7c2 — `SELECT count(*), sum(revision), max(seq)`, "
        "the whole-index change counter a citation is stamped with. It COMPUTES the epoch from the "
        "table; it never stores one.",
    ("memory/backends.py", "SQLiteBackend.usage_stats"): "DB.S5 — `SELECT id, hit_count, "
        "last_recalled_at` for a batch of ids (backends.py:927). The READ twin of "
        "`SQLiteBackend.record_usage` below; ranking input only.",
    ("memory/backends_postgres.py", "PostgresBackend.usage_stats"): "DB.S5 — the shared table's twin of the "
        "telemetry read above (backends.py:1630). Ranking input only.",
    ("memory/backends.py", "SQLiteBackend.record_usage"): "DB.S5 — the `UPDATE memory SET "
        "hit_count = … + 1, last_recalled_at = …` itself, on the LOCAL store (backends.py:900). "
        "Registered here for the same reason and with the same answer as "
        "`memory/store.py:MemoryStore.record_usage` above, which is its caller: transient "
        "RUN-STATE on the read path. It touches NO content a human approved — not the doc, not the "
        "value, not the provenance, not the validity window — only two counter columns that exist "
        "solely to rank, so there is nothing an approval could review and nothing carrying user "
        "content to secret-scan. The sweep sees the statement now as well as the method; both get "
        "the same honest answer.",
    ("memory/backends_postgres.py", "PostgresBackend.record_usage"): "DB.S5 — the SHARED table's telemetry "
        "`UPDATE` (backends.py:1613), the Postgres twin of the local one above and the same "
        "answer: two counter columns, no approved content, nothing to secret-scan. It is "
        "deliberately NOT journalled — a monotonic counter has no CAS conflict to resolve, and "
        "un-approved rows do not belong in an approval ledger (the D5 policy, as stated on "
        "`MemoryStore.record_usage`).",
    ("memory/backends_postgres.py", "PostgresBackend.list_projects"): "SI.6-DB — `SELECT DISTINCT project`, for "
        "`--list-projects`. Read-only.",

    # ---- memory/vector.py — the opt-in pgvector index. Its put/delete are GATED above.
    ("memory/vector.py", "PgVectorBackend.get"): "SI.6-DB — `SELECT doc FROM <vector table> WHERE id=%s`, project-"
        "scoped. The MemoryBackend read contract on the vector index; no write path.",
    ("memory/vector.py", "PgVectorBackend.all"): "SI.6-DB — `SELECT doc … ORDER BY seq`, project-scoped. Read-only.",
    ("memory/vector.py", "PgVectorBackend.semantic_search"): "DB.S4 — the cosine-distance nearest-neighbour "
        "`SELECT … ORDER BY embedding <=> %s LIMIT %s`. It embeds the QUERY in memory to compare "
        "against stored vectors and stores neither the query nor the result; `MAX_TOP_K` bounds "
        "its cost, not its authority.",
    ("memory/vector.py", "PgVectorBackend.list_projects"): "SI.6-DB — `SELECT DISTINCT project` on the vector "
        "table. Read-only.",
    ("memory/vector.py", "PgVectorBackend.read_stamp"): "DB.S4 — `SELECT embedder, dim FROM <stamp table>`: reads "
        "the (embedder, dim) this index was built with, so a mismatch can be refused. Read-only, "
        "and deliberately permissive — an unreadable stamp reads as UNSTAMPED, the documented "
        "pre-DB.S4 behaviour.",
    ("memory/vector.py", "PgVectorBackend.write_stamp"): "DB.S4 — upserts the index's single `(embedder, dim)` "
        "stamp row as the LAST step of a re-embed. It is the PROVENANCE OF A DERIVED INDEX, not a "
        "memory fact: no item, no subject, no value, nothing a human approved — two identifiers "
        "describing how the vectors beside it were computed. It rides the re-embed that produced "
        "those vectors, and `memory/reembed.py:run_reembed` above is the entry that carries that "
        "flow's own preview→confirm gate and its ledger record.",

    # ---- session_transport.py — its write_bundle / delete_bundle are GATED above.
    ("session_transport.py", "PostgresTransport.read_bundle"): "SS.S5 — `SELECT blob … WHERE "
        "tag=%s` (session_transport.py:196): reads ONE session bundle back out. Read-only. "
        "(Under the bare key this entry also spoke for `_FileTransport.read_bundle`, which is NOT "
        "a site at all — it `open()`s with no mode flag, so the detector never sees it. Two "
        "transports, one sentence, and only one of them was ever in the register: exactly the "
        "collapse the qualified key removes.)",
    ("session_transport.py", "PostgresTransport.list_tags"): "SS.S5 — `SELECT tag … ORDER BY tag` (and the file "
        "transport's directory listing). Enumerates what exists; writes nothing.",
    ("session_transport.py", "PostgresTransport.list_projects"): "SS.S5 — `SELECT DISTINCT project` with bundles "
        "present, for `session --list-projects`. Read-only.",

    # ---- team_audit.py — the SHARED audit ledger. Same recursion answer as govern/ledger.py.
    ("team_audit.py", "SharedAuditLog.append"): "SI.6-DB — `INSERT` of one entry into the SHARED audit table. "
        "This is the team-mode twin of `govern/ledger.py:record` above and takes its answer: the "
        "audit ledger IS the record of gate decisions, so gating it would recurse — a write that "
        "must be approved before the approval can be recorded has no bottom. Append-only by "
        "construction (never updates or deletes an existing row), so two actors publishing "
        "concurrently both survive, and every row it writes describes a decision that was ALREADY "
        "made and already gated.",
    ("team_audit.py", "SharedAuditLog.max_seq"): "SI.6-DB — `SELECT MAX(seq) … WHERE namespace=%s AND actor=%s`, "
        "so a re-publish only appends what is new. Read-only idempotence check.",
    ("team_audit.py", "SharedAuditLog.read"): "SI.6-DB — `SELECT namespace, actor, entry … ORDER BY id`: the "
        "team-wide who-did-what read. Read-only.",
    ("team_audit.py", "SharedAuditLog.list_projects"): "SI.6-DB — `SELECT DISTINCT namespace` (the shared project "
        "key) for `audit --team --list-projects`. Read-only.",

    # ---- team_events.py — CM.S5's SHARED event store. ⭐ A DIFFERENT answer from the audit twin
    # above, and the difference is the point: the audit ledger cannot be gated without recursing
    # (a write approved before the approval can be recorded has no bottom), but publishing EVENTS
    # is not that — it is ordinary egress, and it IS gated. `team_events.publish` submits a
    # `WriteRequest(kind="send")` to the universal WriteGate, human-gated and secret-scanned as a
    # hard block, before any of the three methods below is reached. They are registered as the
    # mechanics of an already-gated write, not as an exemption from one.
    ("team_events.py", "SharedEventLog.append_all"): "SI.6-DB — `INSERT … ON CONFLICT DO NOTHING` "
        "of one batch into the SHARED event store. Reached ONLY from inside the WriteGate's commit "
        "closure (`team_events.publish`), so the gate has already approved and scanned these exact "
        "bytes. Append-only and idempotent by `(namespace, event_id)`, so a re-publish adds "
        "nothing rather than duplicating.",
    ("team_events.py", "SharedEventLog.notify"): "SI.6-DB — `SELECT pg_notify(…)`: the doorbell, "
        "sent AFTER the inserts commit, carrying identifiers and counts and never an event. It "
        "writes no row and persists nothing; a missed notification costs a reader one SELECT.",
    ("team_events.py", "SharedEventLog.read"): "SI.6-DB — `SELECT … ORDER BY id`: the team-wide "
        "read of the shared stream. Read-only.",

    # ---- team_journal.py — its apply_memory_write / _close_edges_for are GATED above.
    ("team_journal.py", "_read_remote"): "SI.6-DB — reads the remote row for a key so a CAS miss "
        "can be reported as a CONFLICT with the other state attached, instead of a silent "
        "overwrite. Read-only, and it is what makes the conflict honest.",
    ("team_journal.py", "_edges_present"): "DB.S7a — `SELECT to_regclass(%s)` for the shared edges "
        "table: 'has this DB been provisioned for v5 edges'. Capability probe, read-only.",
    ("team_journal_flush.py", "live_recover"): "SI.6-DB — `SELECT id FROM <memory table>` to learn which "
        "floor rows are already remote before enqueueing the stranded ones. Read-only here; the "
        "enqueue it feeds is a journal append, and the journal's own posture is `_append_all` "
        "above. An unreadable remote id-set degrades to empty, which re-enqueues and lands as "
        "already-applied (MS.S5) — never a duplicate.",

    # ---- teamdb.py — the shared-schema owner + the connection probe.
    ("teamdb.py", "_run_ddl"): "SI.6-DB — the ONLY schema writer in mokata (a D1 AST guard "
        "enforces that every caller is an init path). It runs an idempotent DDL pass — `CREATE "
        "TABLE IF NOT EXISTS` and friends — against a DSN the operator named, at the operator's "
        "explicit `team provision` command. It creates mokata's own EMPTY tables: no repo file "
        "changes, no memory item, no user content, nothing to secret-scan and nothing for a "
        "reviewer to compare. It is the shared-DB analogue of `memory/backends.py:__init__` "
        "directly above, which provisions the local store the same way. Any value that is not a "
        "mokata constant travels as a BOUND parameter, never interpolated. It fails closed on any "
        "DDL error. (The one non-DDL statement in the pass is DB.S7a's single-scalar report SELECT, "
        "deliberately inside the same `try` so a failed read fails the pass.)",
    ("teamdb.py", "_read_schema_version"): "SI.6-DB — reads the shared schema version (with a "
        "legacy-shape fallback) to decide whether this client and this DB agree. Read-only.",
    ("teamdb.py", "table_present"): "SI.6-DB — `SELECT to_regclass(%s)`. Catalogue read.",
    ("teamdb.py", "probe._work"): "SI.6-DB — `SELECT 1`, the reachability round-trip inside the "
        "connection probe. The smallest possible read; it exists to prove the DB answers.",

}

# ---- register 3: LEDGERED (KB.S1). A governed durable write that keeps its bespoke human-at-TTY
# consent AND now leaves an audit-ledger record (P7: every durable write leaves a record), but is a
# BOOTSTRAP/SETUP one-shot that does not pass through the universal WriteGate. Distinct from GATED
# (no `commit=` closure / no secret-scan of user content — these write mokata's OWN scaffolding, so
# there is nothing to content-review) and from UNGATED_BY_DESIGN (these ARE governed project writes,
# not temp_local/derived/user-profile state). They are honestly their own class — calling them
# "GATED" would overclaim (doc 85 §4 forbids), and calling them "by design" would understate the
# record they now leave.
#
# These are the 6 that SI.6's sweep filed to KNOWN_BYPASS and doc 84 as "CLI-surface gate bypasses"
# (SI.6b closed the stack-share pair earlier). KB.S1 closes them: each writer's flow now records the
# act on the repo's audit ledger — init in `write_files` (the ledger's own creation is its first
# entry: the bootstrap-ordering answer), the harness/skills writers via a batched `setup`/`unsetup`
# record at the flow that drives them, and `_remove` via a user-scoped TOMBSTONE that survives the
# deletion of the repo ledger (the unsetup answer). Consent is UNCHANGED everywhere.
LEDGERED = {
    ('merge_run.py', '_checkout'): "0.0.27 P21 (ID-MERGE-GATED) — the GATED MERGE's writes into the main checkout's git dir: the temp index copied beside `.git/index` and `read-tree -m -u` through it (s6), removed after; the result is committed onto the index only through `IndexLock.commit_index`. LEDGERED, not GATED: its consent is not a WriteGate `commit=` closure but a human-minted approval of exactly this merge, redeemed (burned) in `merge_run._execute` just before the compare-and-swap, refused when it was relayed in chat; the landing is recorded on the audit ledger (`gated_merge`, decision `merged` / `recovered` / `unlocked`). There is no content to secret-scan: git's own objects, already committed on the branch that was tested and reviewed.",
    ('merge_run.py', '_finish'): "0.0.27 P21 (ID-MERGE-GATED) — the GATED MERGE's writes into the main checkout's git dir: Recover's finish of a merge whose branch already moved: the files of the change that still hold the BASE's content are brought to the merge's (a file that is neither is KEPT as an unstaged change), then the index — under a fresh index lock. LEDGERED, not GATED: its consent is not a WriteGate `commit=` closure but a human-minted approval of exactly this merge, redeemed (burned) in `merge_run._execute` just before the compare-and-swap, refused when it was relayed in chat; the landing is recorded on the audit ledger (`gated_merge`, decision `merged` / `recovered` / `unlocked`). There is no content to secret-scan: git's own objects, already committed on the branch that was tested and reviewed.",
    ('merge_lock.py', 'IndexLock.commit_index'): "0.0.27 P21 (ID-MERGE-GATED) — the GATED MERGE's writes into the main checkout's git dir: the new index bytes written into OUR `.git/index.lock` and renamed onto `.git/index` — only after `_assert_index_bytes` proves they are a git index and not our owner record. LEDGERED, not GATED: its consent is not a WriteGate `commit=` closure but a human-minted approval of exactly this merge, redeemed (burned) in `merge_run._execute` just before the compare-and-swap, refused when it was relayed in chat; the landing is recorded on the audit ledger (`gated_merge`, decision `merged` / `recovered` / `unlocked`). There is no content to secret-scan: git's own objects, already committed on the branch that was tested and reviewed.",
    ('merge_lock.py', 'remove_stale'): "0.0.27 P21 (ID-MERGE-GATED) — the GATED MERGE's writes into the main checkout's git dir: the removal of mokata's OWN stale `.git/index.lock`, under its own approval (`worktree_merge_unlock`, bound to the lock's content hash) and re-verified at removal (host, boot id, pid + start time, never on a network filesystem). LEDGERED, not GATED: its consent is not a WriteGate `commit=` closure but a human-minted approval of exactly this merge, redeemed (burned) in `merge_run._execute` just before the compare-and-swap, refused when it was relayed in chat; the landing is recorded on the audit ledger (`gated_merge`, decision `merged` / `recovered` / `unlocked`). There is no content to secret-scan: git's own objects, already committed on the branch that was tested and reviewed.",
    ("memory/migrate.py", "_drop_source"): "0.0.17 STAGE 16 (MIGRATE-DROP-SOURCE-UNLEDGERED, doc "
        "84) — the `--drop-source` DELETE, and the entry exists at all because the drop was split "
        "out of `migrate_memory` to earn it. It DESTROYS every migrated item from the source store "
        "(`source.delete(it.id)`, migrate.py:231). Its consent is a bespoke BATCH confirm — "
        "`_default_drop_confirm` (migrate.py:176) -> `read_yes_no`, fail-closed off a TTY (checked, "
        "not assumed: `prompt.read_yes_no` returns False WITHOUT prompting when stdin is not a TTY, "
        "so the `drop_confirm or _default_drop_confirm` resolution is fail-closed one layer down "
        "rather than by construction; pinned by "
        "test_stage16_migrate_drop_ledgered.TestTheBespokeDropConsentIsFailClosed) — and "
        "`assume_yes` skips the prompt as the explicit non-interactive approval, the same posture "
        "`run_reembed` takes. Stage 16 adds the missing half: a `migrate_drop_source` ledger "
        "record. SECRET-SAFE by `run_reembed`'s rule verbatim — the source TOOL NAME and COUNTS "
        "(`items` actually deleted, `attempted`, `complete`), NEVER an item's subject or value, "
        "because a path that deletes memory items must not echo what it deleted into a durable "
        "record. Written in a `finally` so a drop that dies halfway is recorded as the PARTIAL it "
        "was rather than not at all; a refusal or a decline records nothing, because a record is a "
        "claim that something was destroyed. "
        "WHY LEDGERED AND NOT GATED: bespoke consent + an audit record + no WriteGate IS this "
        "register (the `run_reembed` shape). The ruling (Jas, doc 84) was explicit that the "
        "consent is real and deliberate — a batch drop is not a per-item write — so only the audit "
        "trail was added; the consent is UNCHANGED. "
        "WHY IT IS A SEPARATE FUNCTION AND NOT A BLOCK IN `migrate_memory`: the sweep keys by "
        "(file, QUALIFIED enclosing name), so sharing a key with the gate-run `dest.put` forced "
        "ONE sentence to describe TWO regimes — the collision that let the false `--drop-source` "
        "clause survive inside the GATED entry above from SI.6 until F3c. One entry, one "
        "definition, one regime. "
        "The same-store and pending/conflict refusals live INSIDE `_drop_source` (:198-:208) with "
        "the delete they protect, not in the caller: a destructive helper whose safety guards sit "
        "one frame up is one refactor away from being unsafe. Their behaviour is unchanged — "
        "dropping while writes are journaled is the 'partially migrated then lost' case the "
        "command promises never to cause.",
    ("memory/reembed.py", "run_reembed"): "DB.S4 — MOVED HERE FROM UNGATED_BY_DESIGN at the 0.0.17 "
        "review, and its own text is what moved it: the entry read 'human-gated, but NOT through "
        "the WriteGate' and 'it is ledgered', which is the LEDGERED definition VERBATIM — filed "
        "under a header that says 'not a governed durable write'. That is the same "
        "self-contradiction the coherence contract convicted `migrate_memory` of on its first run "
        "(GATED, above); this is its second instance, and finding the second by hand is what says "
        "the first was a pattern rather than a one-off. "
        "What it actually does, unchanged: it re-derives each item's EMBEDDING from that item's "
        "own already-gated subject/value — a recomputed index, like rebuilding an FTS index, not a "
        "change to what memory SAYS — by calling `backend.put(item)` per item at reembed.py:124 "
        "and re-stamping the index at :128. It carries its own preview→confirm gate (count + both "
        "embedder names, `read_yes_no`, fail-closed off a TTY; `assume_yes` is the explicit "
        "non-interactive approval) because it is a bulk rewrite of shared infrastructure, and it "
        "leaves a `memory_reembed` ledger record (embedder name + count, never memory content). "
        "Bespoke consent + an audit record + no WriteGate IS this register. If it ever gained the "
        "ability to change item CONTENT, it would belong in GATED instead.",
    ("init.py", "InitPlan.write_files"): "KB.S1 — writes manifest/constitution/.gitignore under init_repo's "
        "bespoke read_yes_no; `_record_bootstrap` now leaves a `setup`/action=init record NAMING "
        "them on the repo ledger it creates (the ledger's own creation is the FIRST entry — the "
        "bootstrap-ordering answer). Files named, contents never (not content review).",
    ("harness_setup.py", "_write_json"): "KB.S1 — raw JSON committer (.mcp.json / settings.json "
        "merges). Every flow that reaches it (apply_setup / unsetup_harness / mcp_install) records a "
        "batched `setup`/`unsetup`/`mcp_install` entry naming the files on the repo ledger. Bespoke "
        "setup consent unchanged; merge-safety unchanged.",
    ("worktree_setup.py", "_append_lines"): "0.0.26 P31 — appends `.worktreeinclude` patterns / "
        "the `.claude/worktrees/` .gitignore line. Reached only from `apply_rows`, after the setup "
        "plan SHOWED each row and the human confirmed (apply_setup's consent, or the plugin route's "
        "own read_yes_no); each destination passes `_gate_config_destination` first; the batched "
        "`setup` ledger entry names the files. Atomic, append-only, idempotent.",
    ("worktree_setup.py", "strip_rows"): "0.0.29 C1 (UNWIRE-HARNESS-LEAVES-RESIDUE) — the inverse of "
        "`_append_lines`: removes ONLY mokata's marked block from `.worktreeinclude` / `.gitignore` "
        "(a user's unmarked line is never touched). Reached only from the `worktree` WIRING row's strip "
        "(`_strip_worktree`, run by `_unwire`), after "
        "`render_unsetup_plan` LISTED these removals and the human confirmed; each destination "
        "passes `_gate_config_destination` first; the `unsetup` ledger entry names the files.",
    ("harness_apply.py", "_Unwiring.remove_emptied_dirs"): "0.0.29 C1 — `os.rmdir` of `.claude/commands/` and "
        "`.claude/` ONLY when empty after unsetup's own removals (never rmtree: a user file keeps "
        "the directory). Listed in the unsetup plan the human confirmed; recorded in the "
        "`unsetup` ledger entry.",
    ("harness_merge.py", "_write_command_file"): "KB.S1 — materializes a command template; "
        "apply_setup records the batched `setup` entry naming the commands. Byte-identical write.",
    ("agent_skills.py", "copy_skill_references"): "0.0.30 B round 5 label (shutil.copyfile) — "
        "KB.S1: copies the package skills' references/ into setup's target skills dir; "
        "apply_setup records the batched `setup` entry.",
    ("agent_skills.py", "install_domain_skills"): "0.0.30 B round 5 label (shutil.copyfile) — "
        "KB.S1: installs the domain skills into setup's target skills dir; apply_setup records the "
        "batched `setup` entry.",
    ("agent_skills.py", "install_shared_layers"): "0.0.31 SX-5 (shutil.copyfile) — copies "
        "skills/_shared/ into setup's target skills dir; apply_setup records the batched `setup` "
        "entry.",
    ("agent_skills.py", "write_skill_files"): "KB.S1 — writes SKILL.md; apply_setup records the "
        "batched `setup` entry naming the skills. (The `python -m mokata.agent_skills` regen of the "
        "SHIPPED plugin tree is a build tool, not a governed project write — no repo ledger there.)",
    ("agent_skills.py", "prune_orphan_skills"): "KB.S1 — DELETES stale mokata skill dirs; "
        "apply_setup (sync) and unsetup_harness record the removed dirs in the `setup`/`unsetup` "
        "entry. Marker-guarded (never a user's own skill), unchanged.",
    ("govern/lifecycle.py", "_remove"): "KB.S1 — DELETES .mokata/ under reset_state's read_yes_no "
        "consent (fail-closed off a TTY); the removal is now recorded in a user-scoped TOMBSTONE "
        "(~/.mokata/removals.json via `_write_tombstone`) that SURVIVES the deletion of the repo's "
        "own ledger — repo identity + when + actor, no repo content. The MCP `reset` already gated "
        "it; the CLI/library path now audits it too (parity).",
    ("human_acts.py", "_write"): "0.0.30 TR-1 (J15) — the APPROVAL PASSPHRASE record in the "
        "ACCOUNT's user config dir (never the repo, never `$HOME`): a scrypt hash, its salt, when it "
        "was set and the wrong-answer count/lock. Written owner-only (`private=True`) under the "
        "record's own file lock. A set is ledgered (`passphrase_set`, a fingerprint of the record — "
        "never the hash or the text) and each wrong answer is ledgered (`passphrase_wrong`). WHY "
        "LEDGERED AND NOT GATED: it IS the gate's secret — routing it through a proposal would need "
        "the passphrase to approve setting the passphrase. Never repo content.",
    ("ide/trust.py", "_write"): "0.0.27 P24 (ID-LSP-READONLY-EARLIER, R3; verification M2) — the "
        "WORKSPACE TRUST record in the USER profile (~/.mokata/ide-repos/<key>/trust.json): whether a "
        "human let the IDE run this repo's language servers (they execute project code). Bespoke "
        "consent, fail-closed off a TTY: in the window a one-time code printed to the server's own "
        "terminal (the P38 bar), in a terminal `mokata ide --trust` behind `human_terminal` (never "
        "inside a Claude Code session); REVOKE is the fail-safe direction and needs no code. The "
        "only caller is `trust.decide`, which appends the `workspace_trust` ledger row (actor, the "
        "real path, the decision) BEFORE this record is written through `atomic_write_text`. "
        "WHY LEDGERED AND NOT GATED: no WriteGate commit closure and nothing to content-review — "
        "the file carries a boolean, a path and a ledger seq, never repo content; routing a human's "
        "own trust decision through a proposal would gate the gate. WHY NOT UNGATED_BY_DESIGN: it "
        "is a GOVERNED decision (what may execute), not derived cache or UI state. Never a repo "
        "file: a repo cannot ship its own trust, and a clone at another real path is another "
        "decision.",
}

# ---- register 4: KNOWN BYPASS. Real durable writes that genuinely bypass the WriteGate AND leave
# no audit record. As of KB.S1 (0.0.14) this is EMPTY: the memory/export/migrate funnel (SI.6) and
# stack-share pair (SI.6b) are GATED, and the 6 setup one-shots are LEDGERED above. The register is
# KEPT — and the sweep FAILS if anything reappears here — so the 0.0.13 exit criterion "every
# durable write is at least recorded" cannot silently regress. A genuinely un-closable new writer is
# filed HERE with its reason (and flagged for Jas), never waved through.
KNOWN_BYPASS: dict = {}

# ---- register 4b: DECLARED CALLERS. The caller list as DATA, for the entries that name one.
#
# CALLER-LIST-UNPINNED (doc 84, filed at the 0.0.17 stage 1a review). Several entries above earn
# their CLASSIFICATION from a sentence like "sole callers are the two gated session_bundle
# committers (SS.S5-verified)" — and every such sentence anyone checked was FALSE. Stage 1a
# corrected four by hand; deriving them instead immediately produced a fifth (`vault.py:commit_push`
# named a file that does not contain the symbol at all). Hand-written caller prose is what is being
# retired here.
#
# THE SPLIT THAT MAKES THIS NOT-PROSE. This table lists WHERE each caller is — nothing more. It
# does NOT say whether that caller is gated: that verdict is DERIVED from source by
# `_writegraph.gate_enclosure`, per call site, every run. So adding a caller here cannot excuse it;
# if the new call site is not gate-enclosed, direction B (below) reds. A table whose rows carried
# their own verdicts would just be the prose again in a dict.
#
# SCOPE, and why it is not every entry. A declared caller must be CHECKABLE, which means a
# `file.py:LINE` a reader and the parser can both go and look at. Entries whose caller is named
# only by ROLE — "reached from store._commit", "from within the gated push/claim flows" — are NOT
# in this table, because there is nothing there to verify; they are counted in the UNPINNABLE
# residual the report prints, rather than given a row that would look checked and not be.
DECLARED_CALLERS = {
    # ⚠ THE THIRD CALLER IS GONE, NOT RE-POINTED (0.0.18 lane D slice 4). `migrate_channels.py`
    # held the vault channel's re-home — the call site this pair spent two releases arguing about
    # — and the module was deleted with the channel. Two callers each now, both gated, both in
    # `session_bundle.py`. Line numbers RE-DERIVED, never adjusted until they looked right.
    # ⚠ 988/989 -> 1004/1005 at 0.0.21 stage 10's review repair: `clear_session_state` gained the
    # paragraph explaining why it must reach the pre-MS.S2 singleton (review F3), and every call
    # site below it moved by the length of that paragraph. RE-DERIVED with an AST walk for the
    # `write_bundle`/`delete_bundle` calls — the same operation `gate_enclosure` performs — not
    # nudged until the sweep went quiet. Third time this arithmetic has been paid in this file,
    # which is what `CALLER-LIST-UNPINNED` (doc 84) exists to end.
    # 0.0.22 D2 — all three RE-DERIVED (read at the new lines, not bumped): HP.S2 added six lines
    # to `build_session_bundle` above them, so 695/1004/1005 moved to 701/1010/1011.
    # 0.0.30 C (D22) — +10 for hydrate_bundle's bundle-key refusal: 1016/1017 -> 1026/1027 (read at
    # the new lines).
    # 0.0.29 C2 — +1 for the `localize_commands` import: 706/1015/1016 -> 707/1016/1017 (read at the
    # new lines, not adjusted until green).
    # 0.0.29 G round 2 — all three RE-DERIVED (read at the new lines): `plan_session_push
    # --save-first` now refuses a save that did not land (five lines), so 701/1010/1011 -> 706/1015/1016.
    # 0.0.31 X2a d2 (the mechanical door edit) — RE-DERIVED from `gate_enclosure.call_names` at the
    # new lines: the door import (+1) and two door calls above (+2): 707/1026/1027 -> 708/1029/1030.
    ("session_transport.py", "_FileTransport.write_bundle"): (
        ("session_bundle.py", 708), ("session_bundle.py", 1029)),
    ("session_transport.py", "PostgresTransport.write_bundle"): (
        ("session_bundle.py", 708), ("session_bundle.py", 1029)),
    ("session_transport.py", "_FileTransport.delete_bundle"): (("session_bundle.py", 1030),),
    ("session_transport.py", "PostgresTransport.delete_bundle"): (("session_bundle.py", 1030),),
    # ⚠ BOTH NUMBERS RE-DERIVED AT 0.0.18 LANE D SLICE 4, NOT ADJUSTED UNTIL THEY PASSED. This
    # slice edited the prose above both call sites (`tools_share.py`'s docstring had spent three
    # releases calling itself the deletion set; `collab.py` gained a removed-bundle announcer), so
    # each moved. Derived with an AST walk for the `commit_push` call in each file — the same
    # operation `gate_enclosure` performs — and the register stayed the authority on WHICH callers
    # exist. `CALLER-LIST-UNPINNED` (doc 84) is the row that ends this arithmetic; it is not mine.
    # ⚠ 126 -> 130 at 0.0.20 stage 11: `collab.py`'s `--to/--from` pair became one call to
    # `deprecation.answerable_choices`, with the rule and the reason moved into that helper,
    # which added four lines above this call site. RE-DERIVED by reading the line, not by
    # nudging the number until the sweep went quiet — which is what the failure message asks
    # for, and it is asking because somebody once did the other thing.
    # ⚠ 69 -> 101 at 0.0.28 I2: `tools_share.py`'s tool signatures/docstrings were rewritten (schema
    # metadata + Returns/Errors sections), which moved the call. RE-DERIVED with an AST walk for the
    # `commit_push` call in that file (the `lambda: commit_push(...)` inside `_gated_write`).
    # ⚠ 146 -> 151 at 0.0.30 B round 5: `vault pull` above it catches a refusal AT the write (D22),
    # five lines. RE-DERIVED by reading the line (`entry=V.commit_push(...)`), not by nudging.
    # ⚠ 151 -> 153 at 0.0.31 H3: `collab.py` imports `add_command` and its `vault` registration
    # gained `group=`/`engage=` lines. RE-DERIVED by reading the line (`entry=V.commit_push(...)`).
    ("vault.py", "commit_push"): (("cli_commands/collab.py", 154), ("mcp/tools_share.py", 101)),  # X2a d2: +1 door import
    ("memory/vector.py", "PgVectorBackend.put"): (("memory/reembed.py", 124),),
}

# ---- DIRECTION B's declared exceptions. A GATED entry whose own declared caller list contains a
# call site that is NOT gate-enclosed contradicts `GATED`'s header ("executes inside a `commit=`
# callable handed to WriteGate.submit"). That is GATED-ADMITS-UNGATED-CALLER (doc 84).
#
# THE RULING (0.0.17 stage 1a-FU): do NOT reclassify and do NOT weaken the header. Loosening it to
# "the governed path this entry describes, other callers enumerated" would license every future
# entry to hide an ungated caller behind prose — the exact collapse this stage exists to end. The
# defect is that the register keys the WRITER while governance is a property of the PATH, and it
# resolves when the ungated path is routed through the gate. So the falsehood is made VISIBLE and
# DATED here instead of papered over: an undeclared exception is the defect, a declared one with an
# expiry is a schedule.
#
# ★ THE EXPIRY IS SELF-EXECUTING, which is the part that matters. `expires_when` is not a note
# someone has to remember — `test_a_declared_exception_dies_the_moment_its_caller_is_gated` re-reads
# the call site every run and REDS if it has become gate-enclosed. The fix deletes the exception;
# nobody has to.
#
# ⚠ ONE MEMBER, DOWN FROM TWO (0.0.17 stage 17). `VAULT-REHOME-UNGATED-WRITE-BUNDLE` was DELETED
# HERE, and the deletion was not remembered by anyone: stage 17 routed
# `migrate_channels._migrate_vault` through the WriteGate, and on the very next run
# `test_a_declared_exception_dies_the_moment_its_caller_is_gated` went RED with "EXCEPTION
# 'VAULT-REHOME-UNGATED-WRITE-BUNDLE' HAS EXPIRED — DELETE IT". That red is the mechanism working,
# and it is the whole return on building the expiry as a predicate over src/ instead of a note in
# prose. The `write_bundle` twins' entries below no longer name a third, ungated caller, because
# there is no longer one.
GATED_CALLER_EXCEPTIONS = {
    "REEMBED-UNGATED-VECTOR-PUT": {
        "sites": (("memory/vector.py", "PgVectorBackend.put"),),
        "caller": ("memory/reembed.py", 124),
        "filed": "GATED-ADMITS-UNGATED-CALLER (doc 84) — ⚠ THE SECOND INSTANCE, AND IT WAS NOT IN "
                 "THE STAGE'S SCOPE: the 1a-FU ruling described ONE exception and asked that the "
                 "set be pinned at exactly one member. Built as instructed, the instrument found "
                 "TWO, and this is the one that was not expected. It is not a new fact — stage 1a's "
                 "fix F3b already corrected this entry to admit that `memory/reembed.py:124` calls "
                 "`backend.put(item)` directly — but it was recorded as prose and NOT filed as an "
                 "instance of the pattern, because the doc-84 row was written about `write_bundle` "
                 "alone. Derived, not believed: reembed.py:124 is not gate-enclosed. `run_reembed` "
                 "is LEDGERED — bespoke preview→confirm consent plus a `memory_reembed` ledger "
                 "record — so the write is GOVERNED, but not by the WriteGate, and `GATED`'s header "
                 "is a statement about the WriteGate specifically. Pinning the set at one would "
                 "have meant suppressing this to match a predicted count, which is the same 'one "
                 "green cell standing for several facts' the whole stage exists to end.",
        "expires_when": "the `put` call at memory/reembed.py:124 becomes gate-enclosed (or the "
                        "entry is split so the reembed path is described by its own class).",
    },
}


# ---- register 4c: CALLER PINS. DERIVED BY THE CALL GRAPH, committed so a new caller REDS.
#
# This is CALLER-LIST-UNPINNED's mechanism (doc 84), and it is deliberately NOT a hand-written
# claim: every row below was produced by `_writegraph.derive_callers` from the resolved graph and
# pasted whole. Nobody asserted any of it, so nobody can have asserted it wrongly — the only thing
# a human did was agree to freeze it. What that buys: a NEW caller of a registered writer changes
# this map, the pin mismatches, and the sweep goes RED naming the caller. Before this, a new caller
# silently falsified whichever justification happened to mention callers, and nothing anywhere
# noticed — which is how four register entries came to make caller claims that were all false.
#
# ⚠ READ THE COVERAGE, NOT JUST THE PIN. 58 of the 135 registered sites have a caller the resolver
# can see. The other 77 have NONE — not because nothing calls them, but because they are called
# through shapes in `_writegraph.UNCLOSED_SHAPES`: a `MemoryBackend` contract dispatch
# (`self.backend.put(item)`), a factory-bound transport (`dst.write_bundle(...)`), a callable handed
# to a gate. Both `write_bundle` twins are in that 77 — the very entries whose false caller list
# started this — so this mechanism WOULD NOT HAVE CAUGHT THEM, and saying so is the point. What
# covers those is `DECLARED_CALLERS` above, checked by `gate_enclosure` instead of by the graph.
# The 77 are counted and printed every run rather than left as an impression of completeness.
CALLER_PINS = {
    # 0.0.32 H7b r2 — the parse door's sanitised config: written by its one cache, in a directory
    # its one writer makes.
    ("git_parse.py", "_write"): (("git_parse.py", "global_file"),),
    ("git_parse.py", "_private_dir"): (("git_parse.py", "_write"),),
    # 0.0.32 H7b — the foreign-store check's one caller (before the store's own door opens it), and
    # the server's stderr log, opened once per start by the one starter.
    ("memory/backends.py", "_refuse_open_store"): (("memory/backends.py", "refuse_foreign_store"),),
    ("ide/launch.py", "_fault_log"): (("ide/launch.py", "_open_or_focus"),),
    # 0.0.30 A — `python -m mokata.claims --apply`: its one caller is the module's own `main`.
    ("claims.py", "apply"): (("claims.py", "main"),),
    # 0.0.31 H3 — `python -m mokata.catalog --write`: `put` is the closure `write` defines and calls.
    ("catalog.py", "write.put"): (("catalog.py", "write"),),
    # 0.0.30 A r4 — the derived-cli_direct probe: `once` is the closure drive_cli defines and calls.
    ("claims.py", "drive_cli.once"): (("claims.py", "drive_cli"),),
    ("claims.py", "fresh_copy"): (("claims.py", "drive_cli.once"),),
    ("claims.py", "rm_tree"): (("claims.py", "fresh_copy"),),
    # 0.0.27 P46 — the explainer store's prune has ONE resolvable caller: `SafeDir.write`, removing its
    # own temp file when the write fails (the count-based prunes reach it through a `with` receiver,
    # which rule (e) does not bind). Derived by `_writegraph.derive_callers`.
    ("explain/safedir.py", "SafeDir.unlink"): (("explain/safedir.py", "SafeDir.write"),),
    # 0.0.29 F — the bytecode prune's one resolvable caller is the SessionStart detached refresher's
    # wrapper. The entry's reason is about WHERE it deletes (inside a resolved mokata/pycache root),
    # not who calls it. Derived by `_writegraph.derive_callers`.
    # 0.0.31 X2a — the swallowed-error door's count file: its one resolvable caller is the door
    # itself (`atexit` reaches it too, which the graph does not resolve). Derived by
    # `_writegraph.derive_callers`.
    ("swallow.py", "_flush"): (("swallow.py", "swallowed"),),
    ("pycache.py", "prune"): (("briefing_cache.py", "prune_bytecode"),),
    # 0.0.27 G3-EVIDENCE round 3 — the one RESOLVABLE caller of `SafeDir.write` is the run record's
    # GATED commit closure (the explainer store's own calls go through an `open_chain` return,
    # which rule (e) does not type). A new caller reds here and re-opens the entry's reason.
    ("explain/safedir.py", "SafeDir.write"): (("run_record.py", "commit_run_record._commit"),),
    # 0.0.27 P21 — the gated merge's sites, derived from `_writegraph.derive_callers`. Every
    # justification is about WHAT is written (the merge's own temp index / lock / hooks dir) and
    # under which consent, not who calls it. (`IndexLock.commit_index` has no resolvable caller:
    # `_checkout` / `_finish` reach it through the `lock` they are handed — counted unpinnable.)
    ("git_safe.py", "Git.close"): (("git_safe.py", "Git.__enter__"), ("git_safe.py", "Git.__exit__")),
    ("merge_run.py", "_checkout"): (("merge_run.py", "_execute"),),
    ("merge_run.py", "_finish"): (("merge_run.py", "_recover"),),
    ("merge_lock.py", "IndexLock.release"): (("merge_lock.py", "IndexLock.acquire"),
                                             ("merge_run.py", "_execute")),
    ("merge_lock.py", "remove_stale"): (("merge_run.py", "_recover"),),
    # 0.0.26 L7b — the committed spec has ONE caller, the spec committer, which only ever runs inside
    # a spec-emit/amend WriteGate commit closure (derived by `_writegraph.derive_callers`).
    # 0.0.30 G5 — and the committed-spec amend's `commit` closure, handed to `WriteGate.submit` as
    # `commit=` (an amend in a fresh clone, no run state): still only ever inside a gate.
    ("committed_specs.py", "write_committed"): (("engine/amend.py", "_finish_committed_amend.commit"),
                                                ("engine/emit.py", "spec_commit")),
    # 0.0.23 D8 — derived from `_writegraph.derive_callers`. The entry's justification is WHAT it
    # writes (append-only gate evidence under temp_local/evidence/), not who calls it.
    ("govern/evidence.py", "record_evidence"): (
        ("engine/emit.py", "emit_spec"),
        ("engine/phases.py", "_record_gate_evidence"),
    ),
    # 0.0.22 E2 — the review window's snapshot store and server record, derived from
    # `_writegraph.derive_callers`. Each entry's justification is about WHAT it writes (an
    # observation under temp_local/, or the server's own 0600 record), never about who calls it.
    # 0.0.23 C2 — the IDE's semantic index, derived the same way.
    # 0.0.26 O13 — the semantic index writer and the CRG build run-state, derived the same way.
    ("ide/search.py", "_write_index"): (("ide/search.py", "build_index.snapshot"),),
    ("knowledge/crg_build.py", "_lock_holder"): (("knowledge/crg_build.py", "_acquire"),
                                                ("knowledge/crg_build.py", "build_status")),
    ("knowledge/crg_build.py", "_release"): (("knowledge/crg_build.py", "build_now"),
                                            ("knowledge/crg_build.py", "ensure_building"),
                                            ("knowledge/crg_build.py", "main")),
    ("knowledge/crg_build.py", "_write_json"): (("knowledge/crg_build.py", "_begin_update"),
                                               ("knowledge/crg_build.py", "_end_update"),
                                               ("knowledge/crg_build.py", "_record"),
                                               ("knowledge/crg_build.py", "_set_holder")),
    ("knowledge/crg_build.py", "_drop_next"): (("knowledge/crg_build.py", "_lock_holder"),
                                              ("knowledge/crg_build.py", "build_now"),
                                              ("knowledge/crg_build.py", "swap_in")),
    ("knowledge/crg_build.py", "_remove_db"): (("knowledge/crg_build.py", "_drop_next"),
                                              ("knowledge/crg_build.py", "_seed_beside"),
                                              ("knowledge/crg_build.py", "build_now"),
                                              ("knowledge/crg_build.py", "discard_partial"),
                                              ("knowledge/crg_build.py", "run_build"),
                                              ("knowledge/crg_build.py", "swap_in")),
    ("knowledge/crg_build.py", "had_complete_build"): (("knowledge/crg_build.py", "build_now"),
                                                      ("knowledge/crg_build.py", "discard_partial")),
    ("knowledge/crg_nodes.py", "_select"): (("knowledge/crg_nodes.py", "NodeReader._names_of"),
                                           ("knowledge/crg_nodes.py", "NodeReader._qns_named"),
                                           ("knowledge/crg_nodes.py", "NodeReader.built_root"),
                                           ("knowledge/crg_nodes.py", "NodeReader.call_path"),
                                           ("knowledge/crg_nodes.py", "NodeReader.callers_by_name"),
                                           ("knowledge/crg_nodes.py", "NodeReader.defs"),
                                           ("knowledge/crg_nodes.py", "NodeReader.languages"),
                                           ("knowledge/crg_nodes.py", "NodeReader.outline"),
                                           ("knowledge/crg_nodes.py", "NodeReader.symbols")),
    ("knowledge/crg_build.py", "_end_update"): (("knowledge/crg_build.py", "build_now"),),
    ("knowledge/crg_build.py", "_seed_beside"): (("knowledge/crg_build.py", "build_now"),),
    ("knowledge/crg_build.py", "_meta_value"): (("knowledge/crg_build.py", "_begin_update"),),
    ("knowledge/crg_build.py", "_last_updated"): (("knowledge/crg_build.py", "_begin_update"),
                                                 ("knowledge/crg_build.py", "update_state")),
    ("ide/handoff.py", "_prune"): (("ide/handoff.py", "stop"),),
    ("ide/handoff.py", "_write"): (("ide/handoff.py", "run_worker"),
                                  ("ide/handoff.py", "run_worker.progress"),
                                  ("ide/handoff.py", "stop")),
    ("knowledge/crg_build.py", "probe_db"): (("ide/handoff.py", "_crg_update"),
                                            ("knowledge/crg_build.py", "_begin_update"),
                                            ("knowledge/crg_build.py", "_end_update"),
                                            ("knowledge/crg_build.py", "build_now"),
                                            ("knowledge/crg_build.py", "probe_index"),
                                            ("knowledge/crg_build.py", "run_build"),
                                            ("knowledge/crg_build.py", "swap_in"),
                                            ("knowledge/crg_build.py", "update_state")),
    ("knowledge/crg_build.py", "swap_in"): (("knowledge/crg_build.py", "build_now"),),
    ("ide/health.py", "_rebuild_ast"): (("ide/health.py", "start"),),
    ("ide/health.py", "_rebuild_search"): (("ide/health.py", "start"),),
    # 0.0.26 L2 — `mokata update`'s own runtime files (derived the same way). The IDE's Windows
    # hand-off reaches `launch_detached` through an injectable `launch or launch_detached`, which
    # the graph does not resolve — it is the same consented update, from the click.
    ("_updater.py", "write_result"): (("_updater.py", "main"),),
    ("update.py", "launch_detached"): (("cli_commands/core.py", "cmd_update"),),
    ("update.py", "take_result"): (("cli.py", "_report_update_result"),
                                   ("cli_commands/core.py", "cmd_update"),
                                   ("ide/health.py", "_mokata_row")),
    # 0.0.26 P2 — the IDE workspace file (derived the same way).
    ("ide/serving.py", "_remove_record"): (("ide/serving.py", "serve"),),
    # 0.0.27 P4 — the spill remover, derived from `_writegraph.derive_callers`. Its entry is about
    # WHAT it removes (this IDE's own spill files), not who calls it.
    # 0.0.27 P46 r5 — `explain/spill.py:BundleSpill.drop` removes the oversize-bundle spill it
    # wrote through P4's `SpillWriter` (released on a hash change, idle, or exit): P4's own rule.
    ("ide/usages.py", "_unlink"): (("explain/spill.py", "BundleSpill.drop"),
                                   ("ide/usages.py", "SpillWriter.discard"),
                                   ("ide/usages.py", "_drop_files"), ("ide/usages.py", "sweep")),
    ("ide/serving.py", "_write_record"): (("ide/firstrun.py", "_move_record"),
                                         ("ide/serving.py", "serve"),),
    # 0.0.30 F1 — the pairing page's dir is removed by the nonce's own lifecycle (redeemed, expired,
    # evicted, re-pointed, server close) and the startup sweep of dead servers' pages. Derived.
    ("ide/pairing.py", "_remove_page_dir"): (("ide/pairing.py", "Pairing._expire_nonces"),
                                            ("ide/pairing.py", "Pairing.attach_page"),
                                            ("ide/pairing.py", "Pairing.close"),
                                            ("ide/pairing.py", "Pairing.mint"),
                                            ("ide/pairing.py", "Pairing.redeem"),
                                            ("ide/pairing.py", "sweep_pair_pages"),),
    # 0.0.26 P29 — the user-level state dir's `repo.txt` label (derived the same way).
    ("ide/statedir.py", "note_repo"): (("ide/serving.py", "_write_record"),
                                       ("ide/trust.py", "_write"),),
    # 0.0.27 P24 — the workspace-trust record (LEDGERED): written only by `trust.decide`.
    ("ide/trust.py", "_write"): (("ide/trust.py", "decide"),),
    ("ide/firstrun.py", "_move_record"): (("ide/firstrun.py", "_init_job"),),
    ("ide/bus.py", "write_bridge"): (("cli_commands/diagnostics.py", "apply_fix"),
                                     ("ide/bus.py", "ensure_bridge"),),
    ("cli_commands/diagnostics.py", "_unlink"): (("cli_commands/diagnostics.py", "apply_fix"),),
    # 0.0.26 P33 — the session index row (derived the same way).
    ("session_index.py", "_write_file"): (("session_index.py", "_update"),),
    ("route_ledger.py", "_mark_failure"): (("route_ledger.py", "_emit"),),
    ("ide/snapshots.py", "_append"): (("ide/snapshots.py", "capture"),),
    ("ide/snapshots.py", "_maybe_prune"): (("ide/snapshots.py", "_append"),),
    ("ide/snapshots.py", "_write_object"): (("ide/snapshots.py", "capture"),),
    ("ide/snapshots.py", "capture_before_first_write"): (("hook_events.py", "_snapshot_before"),),
    # Lane F — derived from `_writegraph.derive_callers`, not typed. The register entry for
    # `_debounced` justifies itself on WHAT it writes (zero bytes, run-state, nothing approved),
    # not on who calls it, so this single caller does not disturb that reasoning — but the pin is
    # what makes that a checked statement rather than an assumed one.
    ("notify.py", "_debounced"): (
        ("notify.py", "_notify"),
    ),
    ("agent_skills.py", "prune_orphan_skills"): (
        ("agent_skills.py", "_regenerate_plugin_skills"),
        ("harness_apply.py", "_strip_skills"),
        ("harness_apply.py", "_write_skills"),
    ),
    ("agent_skills.py", "write_skill_files"): (
        ("agent_skills.py", "_regenerate_plugin_skills"),
        ("harness_apply.py", "_write_skills"),
    ),
    # H-2 — one caller, and the entry's justification rests on WHAT it writes (a two-field
    # bookmark, re-derivable, under temp_local/), not on who calls it. The pin is what makes
    # that a checked statement.
    ("govern/calibration.py", "save_cursor"): (
        ("govern/calibration.py", "observe"),
    ),
    # R1.S1a — the event store's schema DDL has exactly one caller, its own writer.
    ("events/store.py", "EventStore._connect"): (
        ("events/store.py", "EventStore.emit"),
    ),
    ("atomicfile.py", "_replace"): (
        ("atomicfile.py", "atomic_write_text"),
        ("state.py", "_door"),
    ),
    # 0.0.30 TR-1 — the passphrase record has exactly three writers, all in its own module: a set,
    # a right answer that resets the count, and a wrong answer that raises it (and may lock).
    ("human_acts.py", "_write"): (
        ("human_acts.py", "_wrong"),
        ("human_acts.py", "passphrase_check"),
        ("human_acts.py", "set_passphrase"),
    ),
    # 0.0.30 round 3 (H-A) — the manifest door's callers: four WriteGate commit closures and init's
    # ledgered scaffold. A new caller reds here AND in `test_tr1_manifest_door.WriterLedger`.
    ("human_acts.py", "write_manifest"): (
        ("config_cmd.py", "config_set._commit"),
        ("init.py", "InitPlan.write_files"),
        ("knowledge/graph_adopt.py", "adopt_graph._commit"),
        ("share.py", "apply_manifest._commit"),
        ("team.py", "_gated_write._commit"),
    ),
    ("winacl.py", "_staged_create"): (
        ("winacl.py", "create_private_file"),
    ),
    ("winacl.py", "_unlink"): (
        ("winacl.py", "_probe"),
        ("winacl.py", "_staged_create"),
        ("winacl.py", "create_private_file"),
    ),
    ("winacl.py", "make_private_dir"): (
        ("explain/safedir.py", "_step"),
        ("human_acts.py", "_ensure_dir"),
        ("ide/usages.py", "SpillWriter.__init__"),
    ),
    ("atomicfile.py", "atomic_write_text"): (
        ("branch_protection.py", "ProtectionCache.store"),
        ("briefing_cache.py", "derived"),
        ("briefing_cache.py", "store"),
        ("briefing_cache.py", "store_resume"),
        ("claims.py", "apply"),
        ("committed_specs.py", "write_committed"),
        ("flush_liveness.py", "store_state"),
        ("govern/calibration.py", "save_cursor"),
        ("govern/secret_ignore.py", "_gated_write._commit"),
        ("human_acts.py", "_write"),
        ("human_acts.py", "write_manifest"),
        ("ide/bus.py", "write_bridge"),
        ("ide/pairing.py", "write_pair_page"),
        ("ide/serving.py", "_write_record"),
        ("ide/trust.py", "_write"),
        ("init.py", "InitPlan.write_files"),
        ("knowledge/anchor_fingerprints.py", "_write_record"),
        ("knowledge/structure_cache.py", "store"),
        ("memory/graph_anchors.py", "_write_cache"),
        ("plugin_runtime.py", "_write"),
        ("session_transport.py", "_FileTransport.write_bundle"),
        ("state.py", "StateStore._atomic_write"),
        ("state.py", "StateStore.update"),
        ("state.py", "rmw_json"),
        ("team.py", "_join_vault._commit"),
        ("team_health.py", "store"),
        ("team_journal.py", "TeamJournal.compact"),
        ("vault.py", "_save_index"),
        ("vault.py", "commit_push"),
        ("visibility.py", "capture_session_snapshot"),
        ("worktree_setup.py", "_append_lines"),
        ("worktree_setup.py", "strip_rows"),
    ),
    ("governance_view.py", "write_governance_dashboard"): (
        ("cli_commands/runviews.py", "cmd_govern"),
        ("mcp/tools_read.py", "govern"),
    ),
    ("extras_install.py", "record_extra_decline"): (
        ("extras_install.py", "offer_extra"),
    ),
    ("flush_liveness.py", "clear_state"): (
        ("flush_liveness.py", "flush_with_liveness"),
    ),
    ("govern/ledger.py", "AuditLedger._write_counter"): (
        ("govern/ledger.py", "AuditLedger.record"),
    ),
    ("govern/lifecycle.py", "_remove"): (
        ("govern/lifecycle.py", "reset_state"),
    ),
    ("harness_merge.py", "_write_command_file"): (
        ("harness_apply.py", "_write_commands"),
    ),
    ("harness_setup.py", "_write_json"): (
        ("harness_bridge.py", "_merge_ide_bridge"),
        # 0.0.29 H-a round 2 (M3): `rebake_token` reads the file once and writes once itself (it used
        # to go through `_merge_ide_bridge`/`_set_http_gates`); its only caller is `doctor --fix`'s
        # `apply_fix`, after the plan was shown and approved — the same consent as before.
        ("harness_bridge.py", "rebake_token"),
        ("harness_merge.py", "_merge_grant"),
        ("harness_merge.py", "_merge_hooks"),
        ("harness_merge.py", "_merge_mcp"),
        ("harness_merge.py", "_merge_statusline"),
        ("harness_merge.py", "_write_or_remove_json"),
        ("worktree_setup.py", "apply_rows"),
    ),
    ("worktree_setup.py", "_append_lines"): (
        ("worktree_setup.py", "apply_rows"),
    ),
    # 0.0.29 C1 — unwire's two removal sites, each reached from ONE consented flow.
    ("worktree_setup.py", "strip_rows"): (
        ("harness_apply.py", "_strip_worktree"),
        ("harness_apply.py", "plan_unsetup"),
    ),
    # 0.0.30 D (FR-5) — run once by `_unwire`, after the WIRING rows' strips and the JSON flush.
    ("harness_apply.py", "_Unwiring.remove_emptied_dirs"): (
        ("harness_apply.py", "_unwire"),
    ),
    ("govern/cache.py", "_record_observation"): (
        ("govern/cache.py", "observe_prefix"),
    ),
    ("injection_ledger.py", "record_injected"): (
        ("hook_prompt.py", "user_prompt_submit_main"),
    ),
    # 0.0.26 O12 — the recall-graph run-state, derived from `_writegraph.derive_callers`.
    ("briefing_cache.py", "store"): (
        ("briefing_cache.py", "refresh_main"),
    ),
    ("briefing_cache.py", "derived"): (
        ("bootstrap.py", "_cached_changed_since"),
        ("bootstrap.py", "_cached_rule_lines"),
    ),
    ("briefing_cache.py", "store_resume"): (
        ("bootstrap.py", "refresh_resume_hint"),
    ),
    ("briefing_cache.py", "_acquire"): (
        ("briefing_cache.py", "refresh_main"),
    ),
    ("briefing_cache.py", "_release"): (
        ("briefing_cache.py", "refresh_main"),
    ),
    ("knowledge/structure_cache.py", "store"): (
        ("bootstrap.py", "_graph_structure_line"),
        ("briefing_cache.py", "refresh_main"),
        ("knowledge/structure_cache.py", "cached_line"),
        ("knowledge/structure_cache.py", "warm_main"),
    ),
    ("knowledge/structure_cache.py", "_acquire"): (
        ("knowledge/structure_cache.py", "warm_main"),
    ),
    ("knowledge/structure_cache.py", "_release"): (
        ("knowledge/structure_cache.py", "warm_main"),
    ),
    ("memory/graph_anchors.py", "CachedGraphScorer.request_warm"): (
        ("hook_prompt.py", "user_prompt_submit_main"),
    ),
    ("memory/graph_anchors.py", "_acquire"): (
        ("memory/graph_anchors.py", "warm_main"),
    ),
    ("memory/graph_anchors.py", "_release"): (
        ("memory/graph_anchors.py", "warm_main"),
    ),
    ("memory/graph_anchors.py", "_take_wanted"): (
        ("memory/graph_anchors.py", "warm_main"),
    ),
    ("memory/graph_anchors.py", "_write_cache"): (
        ("memory/graph_anchors.py", "warm"),
    ),
    ("worktree_manage.py", "_write_seen"): (
        ("worktree_manage.py", "new_worktree_notice"),
    ),
    ("knowledge/anchor_fingerprints.py", "_write_record"): (
        ("knowledge/anchor_fingerprints.py", "record_anchors"),
    ),
    ("knowledge/ast_backend.py", "AstBackend._save_cache"): (
        ("knowledge/ast_backend.py", "AstBackend._finish_index"),
    ),
    ("knowledge/freshness.py", "drain_dirty"): (
        ("knowledge/freshness.py", "FreshnessController._reconcile"),
    ),
    ("knowledge/freshness.py", "mark_dirty"): (
        ("hook_events.py", "dirty_track_main"),
    ),
    ("knowledge/user_prefs.py", "record_graph_decline"): (
        ("knowledge/graph_adopt.py", "offer_graph_at_setup"),
    ),
    ("memory/_sqlite.py", "_apply_pragmas"): (
        ("memory/_sqlite.py", "connect_sqlite"),
    ),
    ("memory/_sqlite.py", "_current_mode"): (
        ("memory/_sqlite.py", "_switch_to_wal"),
    ),
    ("memory/_sqlite.py", "_switch_to_wal"): (
        ("memory/_sqlite.py", "_apply_pragmas"),
    ),
    ("memory/backends_postgres.py", "PostgresBackend._put_on"): (
        ("memory/backends_postgres.py", "PostgresBackend.put"),
    ),
    ("memory/backends_postgres.py", "PostgresBackend._read_edges_present"): (
        ("memory/backends_postgres.py", "PostgresBackend.supports_edges"),
    ),
    ("memory/backends_postgres.py", "PostgresBackend._read_scope_backfilled"): (
        ("memory/backends_postgres.py", "PostgresBackend.supports_scope_pushdown"),
    ),
    ("memory/backends.py", "SQLiteBackend._backfill_edges"): (
        ("memory/backends.py", "SQLiteBackend.__init__"),
    ),
    ("memory/backends.py", "SQLiteBackend._backfill_lifecycle_columns"): (
        ("memory/backends.py", "SQLiteBackend.__init__"),
    ),
    ("memory/backends.py", "SQLiteBackend._backfill_scope_columns"): (
        ("memory/backends.py", "SQLiteBackend.__init__"),
    ),
    ("memory/backends.py", "SQLiteBackend._ensure_edges"): (
        ("memory/backends.py", "SQLiteBackend.__init__"),
    ),
    ("memory/backends.py", "SQLiteBackend._ensure_fts"): (
        ("memory/backends.py", "SQLiteBackend.__init__"),
    ),
    ("memory/backends.py", "SQLiteBackend._ensure_lifecycle_columns"): (
        ("memory/backends.py", "SQLiteBackend.__init__"),
    ),
    ("memory/backends.py", "SQLiteBackend._ensure_scope_columns"): (
        ("memory/backends.py", "SQLiteBackend.__init__"),
    ),
    ("memory/backends.py", "SQLiteBackend._put_on"): (
        ("memory/backends.py", "SQLiteBackend.put"),
    ),
    ("memory/backends.py", "SQLiteBackend.all"): (
        ("team_journal_flush.py", "_floor_rows"),
    ),
    ("memory/edges.py", "project_edges"): (
        ("memory/backends.py", "SQLiteBackend._put_on"),
        ("memory/backends_postgres.py", "PostgresBackend._put_on"),
        ("team_journal.py", "_project_edges_for"),
    ),
    ("memory/migrate.py", "_drop_source"): (
        ("memory/migrate.py", "migrate_memory"),
    ),
    ("memory/reembed.py", "run_reembed"): (
        ("cli_commands/memory.py", "_memory_reembed"),
    ),
    ("memory/store.py", "MemoryStore.record_usage"): (
        ("memory/store.py", "MemoryStore.recall_relevant"),
    ),
    ("memory/vector.py", "PgVectorBackend.read_stamp"): (
        ("memory/vector.py", "PgVectorBackend.verify_stamp"),
    ),
    ("plans.py", "write_plan_file"): (
        ("brainstorm.py", "save_approach_plan"),
    ),
    ("tour.py", "_recall"): (
        ("tour.py", "run_tour"),
    ),
    ("plugin_cache.py", "record_plugin_root"): (
        ("hook_session.py", "_record_plugin_root"),
        ("plugin_runtime.py", "record_runtime"),
    ),
    ("plugin_runtime.py", "_write"): (
        ("plugin_runtime.py", "record_hook_seen"),
        ("plugin_runtime.py", "record_runtime"),
    ),
    ("plugin_runtime.py", "record_runtime"): (
        ("mcp/server.py", "main"),
    ),
    ("share.py", "export_manifest"): (
        ("mcp/tools_config.py", "export_stack"),
        ("mcp/tools_sessions.py", "export_preview"),
    ),
    # 0.0.26 R1 — the Stop evidence gate's per-session block counter is cleared through a LOCAL
    # `StateStore` (rule e), the first caller of `delete` the graph can resolve. The entry's
    # justification is WHAT it removes (run-state under temp_local/), not who calls it.
    ("state.py", "StateStore.delete"): (
        ("stop_gate.py", "_reset"),
    ),
    ("state.py", "StateStore._atomic_write"): (
        ("state.py", "StateStore.write"),
    ),
    # 0.0.30 C (ST-8) — the state door's sites, derived from `_writegraph.derive_callers`. Each
    # entry's reason is WHAT it writes (run-state, an aside, a sidecar), not who calls it.
    ("atomicfile.py", "_exclusive_copy"): (
        ("atomicfile.py", "copy_aside"),
    ),
    ("atomicfile.py", "copy_aside"): (
        ("state.py", "_door"),
        ("state.py", "set_aside"),
    ),
    ("state.py", "_note_sidecar"): (
        ("state.py", "_door"),
    ),
    ("govern/resume.py", "PipelineCheckpoint._save"): (
        ("govern/resume.py", "PipelineCheckpoint.ensure_registered"),
        ("govern/resume.py", "PipelineCheckpoint.mark_completed"),
        ("govern/resume.py", "PipelineCheckpoint.mark_passed"),
        ("govern/resume.py", "PipelineCheckpoint.regress"),
    ),
    ("state.py", "StateStore.update"): (
        ("govern/calibration.py", "observe"),
        ("harvest.py", "decide"),
        ("harvest.py", "harvest"),
        ("run_intent.py", "carry_claim"),
        ("run_intent.py", "mark_resumed"),
        ("test_runs.py", "record_test_run"),
    ),
    ("state.py", "_clear_sidecar"): (
        ("state.py", "StateStore.write"),
        ("state.py", "_door"),
        ("state.py", "set_aside"),
        ("state.py", "unreadable_listing"),
    ),
    ("state.py", "_unlink_quiet"): (
        ("state.py", "_door"),
    ),
    ("state.py", "rmw_json"): (
        ("flush_liveness.py", "update_state"),
        ("govern/lifecycle.py", "_write_tombstone"),
        ("session_index.py", "_update"),
        ("team_events.py", "save_mark"),
    ),
    ("ide/layout.py", "save"): (
        ("ide/features/workspace.py", "routes.layout_write._save"),
        ("ide/features/workspace.py", "routes.whats_new_seen._save"),
    ),
    ("state.py", "set_aside"): (
        ("cli_commands/diagnostics.py", "apply_fix"),
        ("govern/doctor.py", "apply_state_fix"),
        ("ide/layout.py", "load"),
        ("ide/workspace.py", "load"),
    ),
    ("team_health.py", "store"): (
        ("team_health.py", "check"),
    ),
    ("team_journal.py", "TeamJournal._append_all"): (
        ("team_journal.py", "TeamJournal._append"),
        ("team_journal.py", "TeamJournal.resolve_group"),
    ),
    ("team_journal.py", "TeamJournal.compact"): (
        ("team_journal.py", "TeamJournal.compact_if_needed"),
    ),
    ("team_journal.py", "_close_edges_for"): (
        ("team_journal.py", "apply_memory_write"),
    ),
    ("team_journal.py", "_edges_present"): (
        ("team_journal.py", "_close_edges_for"),
        ("team_journal.py", "_project_edges_for"),
    ),
    ("team_journal.py", "_read_remote"): (
        ("team_journal.py", "apply_memory_write"),
        ("team_journal_flush.py", "_mark_group_conflicted"),
    ),
    ("team_journal.py", "apply_memory_write"): (
        ("team_journal_flush.py", "_apply_approval_group._apply"),
    ),
    ("team_journal_flush.py", "live_recover"): (
        ("cli_commands/sync.py", "cmd_sync"),
    ),
    ("teamdb.py", "_read_schema_version"): (
        # ⭐ DERIVED by `_writegraph.derive_callers`, never typed. CM.S5's review repair (F1) made
        # the events publisher a second caller: the shared-schema version is now read to REFUSE a
        # pre-v6 store by name, and the register entry above says "read-only", which is still
        # true of both callers.
        ("team_events.py", "SharedEventLog._require_schema"),
        ("teamdb.py", "probe._work"),
    ),
    ("teamdb.py", "_run_ddl"): (
        ("teamdb.py", "provision"),
        ("teamdb.py", "provision_vector"),
    ),
    ("teamdb.py", "table_present"): (
        ("teamdb.py", "ensure_schema"),
    ),
    ("vault.py", "_save_index"): (
        ("vault.py", "commit_push"),
        ("vault.py", "update_index"),
    ),
    ("vault.py", "commit_push"): (
        ("cli_commands/collab.py", "cmd_vault"),
        ("mcp/tools_share.py", "vault_push"),
    ),
    # 0.0.30 B round 5 (D22) — THE caller-path writer's callers: every CALLER-PATH site in
    # `tests/_writer_classes.py`, and nothing else. Derived by `_writegraph.derive_callers`.
    ("human_acts.py", "write_caller_path"): (
        ("cli_commands/knowledge.py", "cmd_ci_check"),
        ("cli_commands/skills.py", "_skill_author.commit"),
        ("docsync.py", "reconcile_doc.commit"),
        ("harness_cert.py", "record_result"),
        ("mcp/tools_explain.py", "_commit_fn.commit"),
        ("memory/share.py", "export_memory"),
        ("plans.py", "export_plan"),
        ("plans.py", "write_plan_file"),
        ("share.py", "export_manifest"),
        ("vault.py", "vault_pull"),
    ),
    # 0.0.30 B round 5 — sites the wider labels surfaced (D22 M2). Derived.
    ("agent_skills.py", "copy_skill_references"): (("harness_apply.py", "_write_skills"),),
    ("agent_skills.py", "install_domain_skills"): (("harness_apply.py", "_write_skills"),),
    ("agent_skills.py", "install_shared_layers"): (("harness_apply.py", "_write_skills"),),
    ("ide/tableview.py", "spool_revision"): (("ide/tableview.py", "diff_files"),),
    ("plans.py", "export_plan"): (("cli_commands/plan.py", "_cmd_plan_export"),),
    # 0.0.30 B round 5 — raw `os.open` writers lane C's finding surfaced. Derived.
    ('atomicfile.py', '_exclusive_temp.create'): (
        ('atomicfile.py', '_exclusive_temp'),
    ),
    ('deprecation.py', 'warn_deprecated'): (
        ('knowledge/layer.py', '_announce_deprecated_graph_chain'),
        ('memory/selection.py', '_refuse_removed_memory_chain'),
    ),
    ('deprecation.py', 'warn_removed'): (
        ('knowledge/layer.py', '_announce_removed_graph_chain'),
        ('memory/selection.py', '_refuse_removed_memory_chain'),
    ),
    ('gate_hook.py', 'notice_once'): (
        ('hook_gate.py', '_bash_lane_refusal'),
        ('hook_gate.py', 'gate_guard_main'),
    ),
    ('govern/graph_required.py', 'fire_upgrade_notice_once'): (
        ('cli_commands/knowledge.py', 'cmd_spec_check'),
        ('govern/graph_required.py', 'brainstorm_impact_gate'),
        ('mcp/tools_spec.py', '_graph_required_emit_refusal'),
    ),
    ('knowledge/crg_build.py', '_acquire'): (
        ('knowledge/crg_build.py', 'build_now'),
        ('knowledge/crg_build.py', 'ensure_building'),
    ),
    ('knowledge/graph_adopt.py', 'disclose_first_use'): (
        ('knowledge/layer.py', 'select_backends'),
    ),
    ('merge_lock.py', 'IndexLock.acquire'): (
        ('merge_run.py', '_execute'),
        ('merge_run.py', '_recover'),
    ),
    ('notify.py', 'claim_first_notice'): (
        ('notify.py', '_notify'),
    ),
    ('winacl.py', '_probe'): (
        ('winacl.py', '_posix_verdict'),
    ),
    ('winacl.py', 'create_private_file'): (
        ('explain/safedir.py', 'SafeDir.write'),
        ('ide/usages.py', 'SpillWriter.__init__'),
    ),
    ("vault.py", "vault_pull"): (
        ("cli_commands/collab.py", "cmd_vault"),
        ("mcp/tools_share.py", "vault_pull"),
        ("team.py", "_join_vault"),
    ),
    ("visibility.py", "capture_session_snapshot"): (
        ("briefing_cache.py", "refresh_main"),
        ("hook_session.py", "session_start_main"),
    ),
}

def _declared_directions():
    """THE COHERENCE CONTRACT'S COVERAGE, rendered for a reader who is not its author.

    COHERENCE-CONTRACT-ONE-DIRECTIONAL (doc 84). The contract ran ONE direction — a write-freedom
    claim that reaches a governed write — and that direction convicted `migrate_memory` on its
    first run, which is the only reason the self-contradiction pattern is known at all. It is
    STRUCTURALLY INCAPABLE of seeing the inverse: a GATED entry whose own caller list admits an
    ungated caller. That is why the sweep was green with a knowably-false entry in it.

    An instrument whose coverage must be re-derived from its CALL SITE is the audited defect class
    one level up, so the directions ride the failure message and the report the way
    `_writegraph.UNCLOSED_SHAPES` does — rendered from one source, never paraphrased."""
    lines = ["DIRECTIONS THIS CONTRACT RUNS (declared, not re-derived from the call site):"]
    lines += [f"  - {d}" for d in _writegraph.CONTRACT_DIRECTIONS]
    lines.append("  gate enclosure is established ONLY through: "
                 + "; ".join(_writegraph.GATE_RUNNERS))
    lines += [f"  - NOT ESTABLISHED: {u}" for u in _writegraph.UNSEEN_ENCLOSURE]
    return "\n".join(lines)


def _declared_blind_spots(collisions=None):
    """The instruments' DECLARED limits, rendered for a reader who is not their author.

    This exists because of the 0.0.17 review's finding on the failure message: the sweep told the
    reader "a new durable write appeared in src/ and nobody said whether it is gated", which
    promises COMPLETENESS, while the module docstring quietly held a list of ten ordinary write
    shapes that evade the detector. A caveat only the author reads is not a declared caveat, and
    the gap between "everything it sees is real" and "it sees everything" is exactly the SI.6
    overclaim this whole stage exists to stop repeating in a new place.

    So the list rides the FAILURE MESSAGE and the AUDIT REPORT, from one source
    (`_writegraph.UNCLOSED_SHAPES`), rendered rather than paraphrased. `collisions` — the keys that
    STILL cover more than one definition after qualification — is measured per run and appended,
    because that residual moves with the code and a hard-coded sentence about it would rot."""
    lines = ["WHAT THIS SWEEP CANNOT SEE (declared, not discovered later — P16). Its honest claim",
             "is 'everything it sees is real', NEVER 'it sees everything'. Confirmed shapes that",
             "reach disk without becoming a site above:"]
    lines += [f"  - {shape}" for shape in _writegraph.UNCLOSED_SHAPES]
    if collisions:
        lines.append(f"  KEY COLLISIONS still live in src/ ({len(collisions)}): "
                     + ", ".join(f"{rel}:{fn} [{n} definitions]"
                                 for (rel, fn), n in sorted(collisions.items())))
    else:
        lines.append("  KEY COLLISIONS still live in src/: none this run (measured, not assumed).")
    return "\n".join(lines)


def _durable_write_sites(root=None):
    """Every DIRECT durable-write call site in src/, keyed by (file, QUALIFIED enclosing name).

    The key is the dotted scope path — `SQLiteBackend.put`, `MemoryStore.remember._commit` — and
    NOT the bare innermost name it used to be. That change is the 0.0.17 review's F1: a bare key
    made two definitions of one name in one file share a single entry and a single sentence
    (measured: 15 of 112 keys, worst `memory/store.py:_commit` at EIGHT commit closures), and a
    planted `ExfilBackend.put` appended to `memory/backends.py` therefore left the site count at
    112 and the sweep GREEN. One entry now describes one definition.

    `root` exists so the self-guard tests can point the detector at a planted package and prove the
    sweep can go RED — an audit that has never been observed failing is an audit nobody has tested.
    """
    root = SRC if root is None else root
    sites = {}

    class V(ast.NodeVisitor):
        def __init__(self, rel, flag_vars=None):
            self.rel, self.stack = rel, []
            self.flag_scopes = [flag_vars or {}]     # module, then each enclosing def (innermost last)

        def _flags_of(self, name):
            for scope in reversed(self.flag_scopes):
                if name in scope:
                    return scope[name]
            return set()

        def visit_ClassDef(self, node):
            self.stack.append(node.name)
            self.generic_visit(node)
            self.stack.pop()

        def visit_FunctionDef(self, node):
            self.stack.append(node.name)
            self.flag_scopes.append(_flag_vars(node))
            self.generic_visit(node)
            self.flag_scopes.pop()
            self.stack.pop()

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_Call(self, node):
            fn, label = node.func, None
            name = getattr(fn, "id", None)
            if name in _NAME_WRITERS:
                label = name
            elif name == "open":
                mode = ""
                if len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
                    mode = str(node.args[1].value)
                for kw in node.keywords:
                    if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
                        mode = str(kw.value.value)
                if any(c in mode for c in "wax"):
                    label = f"open({mode})"
            elif name == "NamedTemporaryFile" or (
                    getattr(fn, "attr", None) == "NamedTemporaryFile"
                    and getattr(getattr(fn, "value", None), "id", None) == "tempfile"):
                if any(kw.arg == "delete" and isinstance(kw.value, ast.Constant)
                       and kw.value.value is False for kw in node.keywords):
                    label = "tempfile.NamedTemporaryFile"
            attr = getattr(fn, "attr", None)
            val = getattr(fn, "value", None)
            base = getattr(val, "id", None) or getattr(getattr(val, "value", None), "id", None)
            if attr in _ATTR_WRITERS:
                label = attr
            elif base == "shutil" and attr in _SHUTIL_MUT:
                label = f"shutil.{attr}"
            elif base == "os" and attr in _OS_MUT:
                label = f"os.{attr}"
            elif base == "os" and attr == "open":
                fl = node.args[1] if len(node.args) > 1 else next(
                    (kw.value for kw in node.keywords if kw.arg == "flags"), None)
                if fl is not None:
                    flags, names = _flag_names(fl)
                    for nm in names:
                        flags |= self._flags_of(nm)
                    if flags & _OS_OPEN_WRITE_FLAGS:
                        label = "os.open(w)"
            elif attr in _BACKEND_MUT and base in _BACKEND_BASES:
                label = f"{base}.{attr}"
            elif attr in _SQL_EXEC:
                label = f"sql.{attr}"          # ANY receiver, NO statement-text filter — see _SQL_EXEC
            if label:
                # a lambda's write belongs to the named function that owns it — that IS the
                # commit-closure shape the gate runs
                key = (self.rel, ".".join(self.stack) if self.stack else "<module>")
                sites.setdefault(key, []).append(f"{label}@{node.lineno}")
            self.generic_visit(node)

    for rel, p in _support.iter_files(root, _support.SHIPS):
        if not rel.endswith(".py"):
            continue
        with open(p, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=p)
        V(rel, _flag_vars(tree)).visit(tree)
    return sites


# ---- register 5: DERIVED. NOT A DICT, AND THAT IS THE POINT (SI.6-DELEGATED-BLINDNESS).
#
# The four registers above are ASSERTED BY A HUMAN: a hand-written sentence per site saying why
# that write is gated, by-design, ledgered or filed. This fifth class is DERIVED BY THE CLOSURE and
# has no hand-written text at all, because a hand-written justification for a machine-derived fact
# is where the lies start — it is a sentence nobody re-checks attached to a claim nobody re-runs.
#
# A derived site is a function that reaches a durable write by DELEGATING to one. It INHERITS the
# classification of the writer(s) it reaches, and it records THE PATH, because a delegated
# classification the reader cannot trace is one they will rubber-stamp. `_ask_group` is the shape:
# an asker whose whole charter was "writes nothing", with `journal._append` one call away.
#
# Structural consequence, pinned by `test_the_derived_register_is_never_hand_written` below: a
# derived site can NEVER carry a hand-written entry, because every registered site is a DIRECT site
# and `derived` is the closure MINUS the direct sites. So "did a human assert this, or did the
# machine derive it?" is answerable at a glance, by which list the site is in.
_GRAPH_CACHE = {}


def _write_closure():
    """The resolved-call-graph closure over the direct write sites — cached (it parses all of src/)."""
    if "closure" not in _GRAPH_CACHE:
        graph = _writegraph.build_call_graph(SRC)
        _GRAPH_CACHE["graph"] = graph
        _GRAPH_CACHE["closure"] = _writegraph.close_over_writers(graph, _durable_write_sites())
    return _GRAPH_CACHE["graph"], _GRAPH_CACHE["closure"]


def _gate_enclosure():
    """Where each call RUNS — cached alongside the graph it is derived with."""
    if "enclosure" not in _GRAPH_CACHE:
        graph, _closure = _write_closure()
        _GRAPH_CACHE["enclosure"] = _writegraph.gate_enclosure(SRC, graph=graph)
    return _GRAPH_CACHE["enclosure"]


def _excused_sites():
    return {site for exc in GATED_CALLER_EXCEPTIONS.values() for site in exc["sites"]}


def _classes_for(site, closure):
    """The register classes a DERIVED site inherits, via the direct writers it can reach."""
    names = []
    for writer in sorted(closure.writers.get(site, ())):
        for label, reg in (("GATED", GATED), ("UNGATED_BY_DESIGN", UNGATED_BY_DESIGN),
                           ("LEDGERED", LEDGERED), ("KNOWN_BYPASS", KNOWN_BYPASS)):
            if writer in reg and label not in names:
                names.append(label)
    return names


class TestZeroBypass(unittest.TestCase):
    """The release exit criterion, as a permanent CI guard.

    Every durable-write call site in src/ must be REGISTERED — gated, ungated-by-design, or a known
    filed bypass. A writer nobody classified is the failure mode this exists to prevent: that is how
    `apply_consolidation` (C1) sat outside the gate for six stages while every doc said otherwise."""

    def test_every_durable_write_site_in_src_is_registered(self):
        sites = _durable_write_sites()
        graph, _closure = _write_closure()
        registered = (set(GATED) | set(UNGATED_BY_DESIGN) | set(LEDGERED)
                      | set(KNOWN_BYPASS))
        unregistered = sorted(set(sites) - registered)

        detail = "\n".join(f"    {rel}:{fn}  ({', '.join(sites[(rel, fn)])})"
                           for rel, fn in unregistered)
        self.assertEqual(
            unregistered, [],
            "UNREGISTERED DURABLE WRITER(S) — a durable write THIS SWEEP CAN SEE appeared in src/ "
            "and nobody said whether it is gated.\n\n" + detail + "\n\n"
            "Route it through a WriteGate (see memory/store.py:_gated_commit or "
            "mcp/tools_write.py:_gated_write) and add it to GATED; or, if it is genuinely not a "
            "governed durable write (temp_local runtime state, the ledger, a derived artifact), add "
            "it to UNGATED_BY_DESIGN with a one-line reason. If it really does bypass the gate, it "
            "goes in KNOWN_BYPASS *and* on the backlog — never let it pass silently.\n\n"
            + _declared_blind_spots(graph.collisions))

    def test_the_register_carries_no_stale_entries(self):
        """Keeps the register honest: a justification for a site that no longer exists is a lie that
        makes the next reader trust the whole list less."""
        sites = _durable_write_sites()
        stale = sorted((set(GATED) | set(UNGATED_BY_DESIGN) | set(LEDGERED)
                        | set(KNOWN_BYPASS)) - set(sites))
        self.assertEqual(stale, [],
                         "these registered sites no longer exist — remove them: " + str(stale))

    def test_the_known_bypass_register_is_empty(self):
        """THE KB.S1 EXIT-CRITERION FLIP. SI.6 froze KNOWN_BYPASS at its filed count and failed if a
        7th appeared; KB.S1 CLOSED the 6 setup one-shots (all now LEDGERED), so the register must be
        EMPTY. It is kept — and this asserts empty rather than deleting it — so a NEW durable writer
        that bypasses both the gate AND the ledger cannot be quietly filed here: reappearing means
        editing this, which means someone reviews it (and flags it for Jas)."""
        self.assertEqual(
            KNOWN_BYPASS, {},
            "KNOWN_BYPASS is non-empty. A durable writer bypasses BOTH the WriteGate and the audit "
            "ledger. Close it: route it through a gate (→ GATED) or leave it a bespoke-consent "
            "record (→ LEDGERED). Filing it here again is the 0.0.13 exit criterion regressing.")

    def test_the_ledgered_setup_one_shots_carry_their_reasons(self):
        """The 6 KB.S1 closures are honestly its own class (bespoke consent + audit record, no
        WriteGate) — each must say why it is LEDGERED rather than GATED."""
        self.assertTrue(all(v.strip() for v in LEDGERED.values()),
                        "every LEDGERED setup one-shot must carry its justification")

    def test_no_memory_path_is_a_known_bypass(self):
        """SI.6's own three doors: CLOSED. Whatever else the sweep found, C1/C2/C3 are not on the
        bypass register."""
        for rel, fn in KNOWN_BYPASS:
            self.assertFalse(rel.startswith("memory/"),
                             f"a memory writer ({rel}:{fn}) is bypassing the gate — that is SI.6's "
                             f"whole charter")

    def test_no_write_free_claim_delegates_to_a_governed_write(self):
        """THE COHERENCE CONTRACT (SI.6-DELEGATED-BLINDNESS) — the stage's real deliverable, and the
        thing that would have caught `_ask_group`.

        A site registered UNGATED_BY_DESIGN has a human's sentence attached saying it is NOT a
        governed durable write. If the resolved call graph shows that same site reaching a GATED or
        LEDGERED writer, the two statements CONTRADICT each other — the register says there is
        nothing here for a human to approve while the code says approved-content bytes land through
        a delegate. Neither half is wrong on its own, which is exactly why a vocabulary scan can
        never see it and why P10 needed a whole-tree byte comparison to catch one instance.

        Today the set is EMPTY, and this asserts it stays empty. That is worth pinning precisely
        BECAUSE it is currently a coincidence rather than a contract: nothing before this stage
        stopped a write-freedom claim from acquiring a delegated write underneath it."""
        graph, _closure = _write_closure()
        violations = _writegraph.coherence_violations(
            graph, set(UNGATED_BY_DESIGN), set(GATED) | set(LEDGERED))
        # ^ LEDGERED is a governed target too, which is why moving `memory/reembed.py:run_reembed`
        #   into it (0.0.17 review) tightened this contract rather than loosening it.
        detail = "\n".join(f"    {rel}:{fn}\n        {_writegraph.render_path(path)}"
                           for (rel, fn), path in violations)
        self.assertEqual(
            violations, [],
            "INCOHERENT REGISTER ENTRY(-IES) — a site whose register entry CLAIMS it is not a "
            "governed durable write reaches one anyway, by delegation:\n\n" + detail + "\n\n"
            "One of the two is false. Either the write really is governed (move the entry to "
            "GATED / LEDGERED and say which gate runs it), or the delegation is a bug and the call "
            "should not be there. Do NOT resolve this by widening the by-design reason to cover "
            "the delegate — that is how `apply_consolidation` stayed 'governed' in prose for six "
            "stages (74 C1), and how an asker whose charter was 'writes nothing' shipped with a "
            "`journal._append` inside it (DB.S7d P10).\n\n"
            "AND NOTE WHAT AN EMPTY RESULT DOES NOT MEAN. This contract sees only edges the "
            "resolver could resolve; a write-freedom claim that delegates through one of the "
            "shapes below is a contradiction it cannot notice.\n"
            + _declared_directions() + "\n" + _declared_blind_spots(graph.collisions))

    def test_no_gated_entry_declares_an_ungated_caller(self):
        """THE COHERENCE CONTRACT, DIRECTION B (0.0.17 stage 1a-FU) — the direction that was
        missing, and the reason the sweep could be GREEN with a knowably-false entry in it.

        Direction A above asks whether a WRITE-FREE claim reaches a governed write. It convicted
        `migrate_memory` on its first run, which is the only reason the self-contradiction pattern
        is known at all — and it is STRUCTURALLY INCAPABLE of the inverse: a GATED entry whose own
        caller list admits a caller that is not gated. `GATED`'s header classifies by how the write
        is REACHED ("executes inside a `commit=` callable handed to WriteGate.submit"), so such an
        entry is false by its own register's definition.

        WHY THIS CANNOT BE DONE FROM THE CALL GRAPH, measured rather than assumed: BOTH
        `write_bundle` twins have ZERO resolvable callers (they are reached through a
        factory-bound transport, one of `UNCLOSED_SHAPES`). So the callers come from
        `DECLARED_CALLERS` — but the VERDICT on each does not: `gate_enclosure` re-reads the call
        site from source every run. Declaring a caller therefore cannot excuse it; only a named
        exception with an expiry can, and those are pinned by count below."""
        enclosure = _gate_enclosure()
        violations = _writegraph.ungated_caller_violations(
            enclosure, DECLARED_CALLERS, set(GATED), _excused_sites())
        detail = "\n".join(f"    {_writegraph.render_site(site)}\n"
                           f"        declared caller {rel}:{lineno} is NOT gate-enclosed"
                           for site, (rel, lineno) in violations)
        self.assertEqual(
            violations, [],
            "GATED ENTRY(-IES) WITH AN UNGATED DECLARED CALLER — the entry sits in a register "
            "whose header says the write executes inside a gate-run commit callable, and its own "
            "caller list names a call site that does not:\n\n" + detail + "\n\n"
            "Do NOT resolve this by weakening GATED's header to 'the governed path this entry "
            "describes, other callers enumerated' — that licenses every future entry to hide an "
            "ungated caller behind prose, which is the collapse this stage exists to end. Either "
            "route the caller through the gate, or file a DECLARED exception in "
            "GATED_CALLER_EXCEPTIONS carrying the stage that closes it and the condition that "
            "expires it. An undeclared exception is the defect; a declared one is a schedule.\n"
            + _declared_directions())

    def test_every_declared_caller_really_calls_what_it_is_declared_to_call(self):
        """A DECLARED caller is a `file.py:LINE` claim, so it is checkable — and it is checked.

        Without this, `DECLARED_CALLERS` would be the prose caller list again in a nicer container:
        a line number nobody re-reads drifts the moment the file above it grows, and a stale line
        would quietly stop matching any call at all — which, for a line declared UNGATED, would
        silently DELETE the violation and re-green the sweep. So the line must still hold a call
        spelled with the site's own method name."""
        enclosure = _gate_enclosure()
        for site, callers in sorted(DECLARED_CALLERS.items()):
            method = site[1].split(".")[-1]
            for rel, lineno in callers:
                names = enclosure.call_names(rel, lineno)
                self.assertIn(method, names,
                              f"{_writegraph.render_site(site)} declares a caller at {rel}:{lineno}"
                              f", but that line calls {sorted(names) or 'nothing'} — not "
                              f"`{method}`. The declaration has drifted off its line; re-derive it "
                              "rather than adjusting the number until it looks right.")

    def test_a_declared_exception_dies_the_moment_its_caller_is_gated(self):
        """★ THE EXPIRY IS SELF-EXECUTING, and that is the difference between a schedule and a note.

        Each exception exists because ONE call site is not gate-enclosed. That is a fact about
        src/, re-derived here every run: the moment stage 17 routes `_migrate_vault` through the
        WriteGate, this test REDS and says to delete the exception. Nobody has to remember. An
        exception that outlives its reason is an undeclared exception with a paper trail."""
        enclosure = _gate_enclosure()
        for name, exc in sorted(GATED_CALLER_EXCEPTIONS.items()):
            rel, lineno = exc["caller"]
            self.assertFalse(
                enclosure.is_gate_run(rel, lineno),
                f"EXCEPTION '{name}' HAS EXPIRED — DELETE IT. Its whole reason for existing is "
                f"that {rel}:{lineno} calls a GATED writer from outside the gate. That call is now "
                f"gate-enclosed, so the entry it excuses is true on every path and needs no "
                f"exception: {exc['expires_when']}")

    def test_the_declared_exception_set_is_pinned_and_every_member_carries_its_expiry(self):
        """An exception nobody counted grows. The count is pinned so adding one is a review event,
        and each member must name the stage that closes it and the condition that ends it —
        'declared' without an expiry is just a permanent excuse with better manners.

        ⚠ PINNED AT ONE, DOWN FROM TWO (0.0.17 stage 17) — and the arithmetic is worth reading in
        order. The 1a-FU ruling described a single exception (`write_bundle`) and asked for the set
        to be pinned at exactly one member. Built as specified, the instrument found TWO: the
        second was `PgVectorBackend.put`, whose caller `memory/reembed.py:124` stage 1a's own F3b
        correction already admitted in prose and which nobody had filed as an instance of the
        pattern. Pinning at one THEN would have meant deleting a true finding to match a predicted
        count. The set is one now for the opposite reason: stage 17 gated
        `migrate_channels._migrate_vault`, the `write_bundle` exception EXPIRED BY ITSELF, and it
        was deleted because its cause was gone. A count that arrives by closing a defect and a
        count that arrives by suppressing a finding look identical in the assertion and are
        opposites in fact — which is why this docstring records which one happened."""
        self.assertEqual(
            len(GATED_CALLER_EXCEPTIONS), 1,
            "the declared-exception set changed size. Every member is a KNOWN FALSEHOOD in the "
            "register being carried deliberately until a named stage closes it, so growing this "
            "set is a decision someone must take on purpose: " + str(sorted(GATED_CALLER_EXCEPTIONS)))
        for name, exc in sorted(GATED_CALLER_EXCEPTIONS.items()):
            self.assertTrue(exc["filed"].strip() and exc["expires_when"].strip(),
                            f"exception '{name}' must name where it is filed and what ends it")
            for site in exc["sites"]:
                self.assertIn(site, GATED, f"exception '{name}' excuses a non-GATED site {site}")
                self.assertIn(site, DECLARED_CALLERS,
                              f"exception '{name}' excuses {site}, which declares no callers — so "
                              "there is nothing for direction B to have flagged and the exception "
                              "is inert")

    def test_the_caller_list_of_every_registered_site_is_derived_not_asserted(self):
        """CALLER-LIST-UNPINNED's mechanism (doc 84): a NEW caller reds the sweep instead of
        silently falsifying a justification.

        Stage 1a corrected four false caller strings BY HAND. This is what stops the fifth — and
        there already was a fifth: deriving `vault.py:commit_push`'s callers showed its entry named
        `mcp/tools_write.py:471`, a file that does not contain the symbol at all. Nothing in the
        register is hand-written here; the map is `derive_callers`' output, frozen."""
        graph, _closure = _write_closure()
        registered = set(GATED) | set(UNGATED_BY_DESIGN) | set(LEDGERED) | set(KNOWN_BYPASS)
        derived = {s: c for s, c in _writegraph.derive_callers(graph, registered).items() if c}

        added = sorted(set(derived) - set(CALLER_PINS))
        dropped = sorted(set(CALLER_PINS) - set(derived))
        changed = sorted(s for s in set(derived) & set(CALLER_PINS)
                         if derived[s] != tuple(CALLER_PINS[s]))
        detail = "".join(
            [f"\n    NEW CALLER(S) reach {_writegraph.render_site(s)}: "
             f"{[_writegraph.render_site(c) for c in derived[s]]}" for s in added]
            + [f"\n    NO CALLER now resolves to {_writegraph.render_site(s)} (was "
               f"{[_writegraph.render_site(c) for c in CALLER_PINS[s]]})" for s in dropped]
            + [f"\n    CALLERS CHANGED for {_writegraph.render_site(s)}: "
               f"{[_writegraph.render_site(c) for c in CALLER_PINS[s]]} -> "
               f"{[_writegraph.render_site(c) for c in derived[s]]}" for s in changed])
        self.assertEqual(
            (added, dropped, changed), ([], [], []),
            "THE DERIVED CALLER LIST OF A REGISTERED WRITER CHANGED." + detail + "\n\n"
            "Re-read the register entry for each site above: if its justification depends on WHO "
            "calls it, that justification may now be false. Then update CALLER_PINS from "
            "`_writegraph.derive_callers` — never by hand, and never by editing the entry's prose "
            "to match, which is the failure this pin exists to end.\n"
            + _declared_directions())

    def test_the_unpinnable_caller_claims_are_counted_not_implied(self):
        """P16 again, on this instrument. Most registered sites have NO resolvable caller — 77 of
        135 — because they are reached by a contract dispatch, a factory-bound receiver or a
        callable handed to a gate. Both `write_bundle` twins are among them, which means the pin
        above would NOT have caught the very entries that motivated it.

        A coverage number that only its author knows is the SI.6 overclaim in a new place, so the
        residual is measured here and printed in the report. It is asserted as a bound rather than
        an exact figure: the point is that the majority are unpinnable and the reader is told so."""
        graph, _closure = _write_closure()
        registered = set(GATED) | set(UNGATED_BY_DESIGN) | set(LEDGERED) | set(KNOWN_BYPASS)
        derived = _writegraph.derive_callers(graph, registered)
        unpinnable = sorted(s for s, c in derived.items() if not c)

        self.assertEqual(len(unpinnable) + len(CALLER_PINS), len(registered),
                         "every registered site is either pinned or counted unpinnable — there is "
                         "no third state in which it is quietly neither")
        for twin in (("session_transport.py", "_FileTransport.write_bundle"),
                     ("session_transport.py", "PostgresTransport.write_bundle")):
            self.assertIn(twin, unpinnable,
                          f"{twin} now HAS a resolvable caller. That is good news and it "
                          "invalidates the sentence above: re-derive the coverage claim rather "
                          "than leaving a stale one in the report.")

    def test_rule_e_yield_is_stated_not_left_as_a_silent_ratio(self):
        """RULE (e) RESOLVES 120 CALLS AND ADDS 8 DERIVED SITES, and the ratio is one a reader of
        a derived report is entitled to have explained rather than left to wonder at.

        THE EXPLANATION, and it is checkable, not a hand-wave: the rule's job is to resolve calls
        through a constructor-bound receiver, and MOST such receivers are not write-reaching at all
        — a `Path`, a planner, a formatter. Only the resolutions whose TARGET reaches a durable
        write can add anything to the closure, so the honest denominator is not 39. This asserts
        the whole chain: the count matches the recorded edges, the write-reaching subset is what it
        is, and the sites that appear are exactly those two.

        Both baselines were re-derived through `scripts/mutate.sh` with a measurement label rather
        than by hand (doc 85 §7b: "I am only measuring, not mutation-testing" is not an exemption):
        rule (e) ON gives 118 derived sites, the M05-shape mutation OFF gives 116.

        113 -> 120 AT 0.0.27 P24 (ID-LSP-READONLY-EARLIER), re-derived from `_write_closure()`'s
        receiver-edge list filtered to `ide/lsp.py` / `ide/features/lsp.py`: `Host.start` makes four
        calls on its local `Server` (start, kill, stderr_tail, status) and the feature's `routes`
        closures three on their local `Host` (stop_all, status, server_for). Every target is an
        in-memory process-manager method (a language server's stdio, never a file in the repo or
        the profile — the trust RECORD is written by `trust.decide`, a registered direct site):
        `productive` is unchanged — seven resolutions, no site.
        114 -> 113 AT 0.0.26 P37 (paging; merged after INT-2a — P37's own net is +6 −7 = −1): `ripple` became the
        resumable `_Ripple` (a page resumes where the last stopped — no hard cap). Its ten receiver
        calls on a local `_G` (payload ×5, confirm, edge ×2, drop_unconfirmed, node) moved into
        methods that reach the graph through `self.g`, which rule (e) does not resolve; `ripple`
        now makes three on its local `_Ripple` (run_page ×2, _finish). −10 +3 = −7, all in-memory
        (no target writes): `productive` is unchanged.
        112 -> 118 AT 0.0.26 P37 (merged after R1) (GRAPH-AT-SCALE), re-derived from `_write_closure()`'s
        receiver-edge list filtered to `ide/visuals.py` and diffed by hand against base 090c376
        (with multiplicity): +2 `_G.confirm` and +2 `_G.drop_unconfirmed` (ripple, focus: the
        index-first rings are confirmed by the tool's answer), +2 `_G.payload` in `ripple` and
        +1 in `focus` (the early-ring and confirming partials), and the path's `node`/`edge`/
        `payload` (3) moved into `_chain_graph` (2: its `payload` is now called on a returned
        graph, which rule (e) does not resolve). Every target is an in-memory `_G` method that
        writes nothing: `productive` is unchanged — six resolutions, no site.
        113 -> 114 AT 0.0.26 INT-2a (B-F4), re-derived from `_write_closure()`'s receiver-edge
        list: `run_intent.run_claimants` calls `read` on its local `StateStore` (a read — the
        claim records; it writes nothing), so `productive` is unchanged.
        112 -> 113 AT 0.0.26 L7b, re-derived from `_write_closure()`'s receiver-edge list filtered to
        `govern/doctor.py`: `unsealed_spec_findings` makes ONE call on its local `StateStore` (`read`
        of each run's spec — a read, so `productive` is unchanged): one resolution, no site.
        106 -> 112 AT 0.0.26 R1 (merged after O12/P33; +6 from R1's own base d253bad), re-derived from
        `_write_closure()`'s receiver-edge list filtered to `stop_gate.py` / `test_runs.py`:
        `stop_gate.missing_evidence` makes three calls on its local `StateStore` (`read`, `exists`,
        `read` — reads) and `_reset` two (`exists`, `delete`); `test_runs.record_test_run` one
        (`update`). `_reset -> StateStore.delete` and `record_test_run -> StateStore.update` reach
        registered writers, so `productive` gains both (run-state under temp_local/): six
        resolutions, two sites.
        104 -> 106 AT 0.0.26 O12 (merged after P33; +2 from O12's own base) (USER-PROMPT-SUBMIT-6S), re-derived from `_write_closure()`'s
        receiver-edge list: `bootstrap.build_injection` calls its local `CachedGraphScorer.note`
        (builds a string, writes nothing) and `hook_prompt.user_prompt_submit_main` its local
        `CachedGraphScorer.request_warm` (the queue append registered above), which makes
        `user_prompt_submit_main` a PRODUCTIVE resolution (it also reaches `record_injected`
        directly, so the derived set gains no site). +2 resolutions, +1 productive caller.
        103 -> 104 AT 0.0.26 P33 (SESSION-INDEX+SCREEN), re-derived from `_write_closure()`'s
        receiver-edge list diffed against the P33 base d253bad (with multiplicity): the one new
        edge is `ide/sessions.py:_attributions` calling its local `StateStore(...).read` (it reads
        P31's per-session Bash attribution records for the session list). A read: `productive`
        is unchanged — one resolution, no site.
        100 -> 103 AT 0.0.26 P41 (merged after P32; +3 from P41's own base) (MCP-FOLLOWS-WORKTREE), re-derived from `_write_closure()`'s edge
        list filtered to `knowledge/tree_overlay.py`: `Overlay._build` calls a local
        `AstBackend._parse_file` (reads one worktree file), `_lexical_query` calls a local
        `GrepBackend.query` and `_lexical_callers_of_many` a local `GrepBackend._callers_of_many`
        (both read files). None of the three targets writes, so `productive` is unchanged: three
        resolutions, no site.
        102 -> 100 AT 0.0.26 P32 (IDE-JOBS), re-derived from `_write_closure()`'s receiver-edge list
        (diffed against the P32 base 9f21a42, with multiplicity): the health panel's own `_Job`
        is gone (its actions are jobs of the IDE's registry now), so `health._stream`'s two
        `JOB.progress`, `health.health`'s two `JOB.snapshot` and `health.start`'s `JOB.start`
        leave (-5); `visuals.ripple` (twice) and `visuals.focus` (once) now call their local
        `_G.payload` for the PARTIAL answer they report while running (+3). `_G.payload` builds a
        dict and writes nothing, so `productive` is unchanged: -2 resolutions, no site.

        101 -> 102 AT 0.0.26 O13 (merged after O10, O3, L2, L8; counted from O13's own base as +1) (CRG-AUTO-BUILD): `adoption_modes.wire_mode` calls its local
        `ModeWiringResult.row` once more (the new `lexical` row). `.row` is an in-memory lookup, so
        `productive` is unchanged: +1 resolution, no site.

        94 -> 98 AT 0.0.26 O10 (+4; merged after P0, L1, P1, P29), re-derived rather than bumped, and all four edges are nameable:
        `run_intent.carry_claim` (`StateStore.read` of the predecessor's claim, `.write` of the
        resumed session's) and `run_intent.mark_resumed` (`.exists`, `.update` of the session's own
        claim record with its resume time). Exactly the `.write` and the `.update` are
        write-reaching, so `productive` gains `carry_claim` and `mark_resumed` — the
        `bind_registered` shape twice more: transient run-state under `temp_local/`, ungated.
        79 -> 94 AT 0.0.26 P1 (ID-SYNTAX-HIGHLIGHT, +15; merged after P0 + L1), re-derived from `_write_closure()`'s edge
        list filtered to `ide/highlight.py`: `cache_info` calls `_LRU.info` on the module's three
        caches (3), and `window`, `_answer`, `_detect_cached`, `probe`, `diff` and `snippet` each
        call `_LRU.get` and `_LRU.put` on a module-level cache (12). `_LRU` is an in-memory
        OrderedDict with a lock and writes nothing, so `productive` is unchanged: fifteen
        resolutions, no site.

        76 -> 78 AT 0.0.26 P0 (ID-API-CONTRACT), re-derived from `_write_closure()`'s edge list:
        `ide/server.build_app` binds a local `routes.Registry` and calls `.specs` (mounting the
        routes), and its nested `add` calls `.register` (each core route). The registry holds route
        specs in memory and writes nothing, so `productive` is unchanged: two resolutions, no site.
        78 -> 79 AT 0.0.26 L1 (merged after P0), re-derived from `_write_closure()`'s edge list: `adoption_modes.
        offer_mode_extras` (two `.row` calls) is replaced by `wire_mode`, which builds a local
        `ModeWiringResult` and calls its `.row` THREE times (embeddings, code-graph, and the new
        graph-ts row). `.row` is an in-memory lookup, so `productive` is unchanged: +1 resolution,
        no site.

        (L2 merged after O10 + P1 + O3: 98 -> 101, the +3 below counted from L2's own base.) 80 -> 82 AT 0.0.26 L2 rework (update runs on a yes), re-derived the same way: the IDE's
        `health._stream` calls `JOB.progress(...)` twice (streaming the installer's output into the
        running job). `_Job.progress` merges a dict under a lock and writes nothing, so
        `productive` is unchanged: +2 resolutions, no site.

        79 -> 80 AT 0.0.26 L2 (MOK-UPDATE), re-derived from `_write_closure()`'s edge list (diffed
        against the L1 base: every other edge only moved line): `install_route._uv_tool_line` now
        binds a local `main = _Req(...)` (the pin-dropping re-statement `plan_upgrade` prints) and
        calls its `.render()`. `_Req.render` builds a string, so `productive` is unchanged: +1
        resolution, no site.

        73 -> 76 AT 0.0.25 (the IDE health panel), re-derived from `_write_closure()`'s edge list:
        `ide/health.py:health` calls `JOB.snapshot()` twice and `ide/health.py:start` calls
        `JOB.start(...)` — the module's one `_Job`. Neither target writes anything (a lock and a
        dict; the job's work runs in a thread the sweep does not follow, and each job's writer —
        `_rebuild_ast`, `_rebuild_search` — is registered on its own), so `productive` is unchanged.

        72 -> 73 AT 0.0.25 lane S, re-derived rather than bumped (`_write_closure()` edge list,
        filtered to `ide/`): `ide/server.serve` binds a local `AppState` and calls its `.close` on
        the way out (cancelling the heavy lanes' jobs). `.close` stops in-memory worker queues and
        writes nothing, so `productive` is unchanged: one resolution, no site.

        71 -> 72 AT 0.0.25 ID2, re-derived rather than bumped (`_write_closure()` edge list,
        filtered to `ide/`): `cli_commands/knowledge.cmd_query` builds a local `ide.links.Linker`
        and calls its `.ref` per printed reference (the OSC-8 deep link). `.ref` formats a string
        and writes nothing, so `productive` is unchanged: one resolution, no site.

        69 -> 71 AT 0.0.25 I-02, re-derived rather than bumped (`_write_closure()` edge list,
        filtered to the files I-02 touched): `adoption_modes.offer_mode_extras` builds a local
        `ModeOffersResult` and calls its `.row` twice (the embeddings and code-graph rows, to wire
        the embedder setting and pin the graph). `.row` is an in-memory lookup and writes nothing,
        so `productive` is unchanged: two resolutions, no site.

        54 -> 69 AT 0.0.23, the three lanes below summed at the merge (11 + 2 + 2): each was
        re-derived against 45c620f on its own branch.

        +11 AT 0.0.23 C3, re-derived rather than bumped: `ide/visuals.py` builds a local `_G`
        (the graph view under construction) in `ripple`, `focus` and `path` and calls its `.node`,
        `.edge` and `.payload` — eleven resolutions. `_G` holds nodes and edges in memory and
        writes nothing, so `productive` is unchanged: eleven resolutions, no site.

        +2 AT 0.0.23 D1, re-derived rather than bumped: `engine/live_evidence.
        develop_turn_lines` binds a local `StateStore` and calls `.read` twice (the run's approved
        approach and its emitted spec, for the develop-time live-evidence lines). Not
        write-reaching — the per-turn hook only reads — so `productive` is unchanged.

        +2 AT 0.0.23 D12, re-derived rather than bumped (diffed against the 45c620f edge
        list): `harness_cert.run_contract` binds a local `StdioMcpClient` and calls `.start` and
        `.close` on it. Neither is write-reaching — the client's only `.put` is an in-process queue
        (registered UNGATED_BY_DESIGN), `start` hands `_pump` to a thread as a callable rather than
        calling it — so `productive` is unchanged: two resolutions, no site.

        53 -> 54 AT 0.0.22 E2, re-derived rather than bumped: `ide/sessions._claims` binds a local
        `StateStore` and calls `.read` (a session's run-intent record, for the session list). Not
        write-reaching — the review window only reads — so `productive` is unchanged.

        46 -> 53 AT 0.0.22 D6, re-derived rather than bumped: `harvest.py` binds a local
        `StateStore` in four functions — `_position_for_run` (`.exists` ×2), `harvest` (`.read`,
        `.write`), `drafts` (`.read`), `decide` (`.read`, `.write`). The two `.write`s are
        write-reaching — the session's DRAFT note, working state under temp_local/, never a memory
        (a memory is written only by `decide`'s human-gated `MemoryStore.remember`) — so
        `productive` gains `harvest` and `decide`: seven resolutions, two sites.

        44 -> 46 AT 0.0.22 D2, re-derived rather than bumped: `working_set.working_set` binds a
        local `PipelineCheckpoint` and calls `.resume_phase` and `.last_passed` (reads). Neither is
        write-reaching, so `productive` is unchanged.

        42 -> 44 AT 0.0.22 D1, re-derived rather than bumped: `reanchor.position` binds a local
        `StateStore` and calls `.exists` twice (approach, spec). Neither is write-reaching, so
        `productive` is unchanged — two resolutions, no site.

        40 -> 42 AT 0.0.22 C1, re-derived rather than bumped, and both edges are nameable:
        `run_intent.bind_registered` binds a local `StateStore` and calls `.read` and `.write` on it
        (the session's run claim). The `.write` IS write-reaching, so `productive` gains
        `bind_registered` and nothing else — two resolutions, one site, the `observe` shape again.

        39 -> 40 AT 0.0.21 STAGE 11, re-derived rather than bumped, and the ONE new edge is
        nameable: `team_events.publish` constructs a `WriteGate` locally and then calls
        `WriteGate.submit` on it, which is rule (e)'s exact shape. ⭐ **And it is NOT
        write-reaching, which is the most instructive case this list has yet carried:** the
        receiver it binds is the GATE — the one object whose entire purpose is to BE the approved
        path — so resolving the call adds no unregistered durable write and `productive` is
        unchanged. 40 resolutions still buy 3 sites, and the reason is not an accident of the
        corpus: a publish reaching the WriteGate is the system working.

        36 -> 39 AT 0.0.21 STAGE 09, re-derived rather than bumped, and all three edges are
        nameable. H-2 added two functions that build a `StateStore` locally and then call it:
        `govern/calibration.py:observe` resolves ONE (`StateStore.update`, writing the per-model
        ratio into `memory_stats`) and `govern/doctor.py:token_calibration_findings` resolves TWO
        (`StateStore.exists` and `StateStore.read`, the doctor reading it back). ⭐ Exactly ONE of
        the three is write-reaching, so `productive` gains `observe` and nothing else — which is
        this test's own point made by the change that broke it: three resolutions bought one site.

        35 -> 36 AT 0.0.17 STAGE 21, re-derived rather than bumped. `KnowledgeIndex._iter_files`
        stopped being a `@staticmethod` (it now RECORDS the nested checkouts it skipped, which is
        per-walk state), so `freshness._cold_walk`'s unbound `KnowledgeIndex._iter_files(...)`
        became a receiver call on a locally-constructed `idx`. Exactly one edge appeared, its
        target writes nothing, and the `productive` list below is unchanged — which is the whole
        point of asserting the ratio's numerator and its write-reaching subset separately."""
        graph, closure = _write_closure()
        reaching = set(closure.direct) | set(closure.derived)

        # 113 -> 115 AT 0.0.27 P8, re-derived rather than bumped: `ide/tableview.py` calls
        # `out.close()` and (in its inner `change`) `out.add(...)` on a locally-built `Diff` — the two
        # receiver edges `_diff_tables -> Diff.close` and `_diff_tables.change -> Diff.add`.
        # 115 -> 117 AT 0.0.27 P8 round 2: `make_view` calls `out.add(...)` twice (the filter and the sorted
        # merge, `make_view -> Diff.add`). `Diff` owns an anonymous temp file (`tempfile.TemporaryFile`, no `open(..., "w")`), so
        # neither target writes a registered durable file and `productive` below is unchanged.
        self.assertEqual(len(graph.receiver_edges), graph.receiver_calls,
                         "the rule-(e) COUNT and the rule-(e) EDGE LIST disagree — a count with no "
                         "list can only be re-asserted, never re-graded")
        # 117/120 -> 124 AT the 0.0.27 P8 merge into integration, re-derived from `_write_closure()`:
        # 113 + P24's 7 (lsp) + P8's 4 (`_diff_tables` x2, `make_view` x2 -> Diff.close/Diff.add).
        # 124 -> 132 AT the 0.0.27 P4 merge into integration, re-derived from `_write_closure()`
        # (not summed): P4's own receiver calls on locally-constructed objects — `SpillWriter`
        # close/discard in `ide/usages.py:copy_context` (2; `scan_spill` closes) and
        # `ide/features/usages.py:routes.usages.make.work` (2), `Store.close` in
        # `routes.store.close` (1), `GrepBackend.iter_refs` / `RefsScope.line` in `_floor_usages` (2)
        # and `RefsScope.line` in `GrepBackend._query` (1). The three that reach a write all reach
        # `ide/usages.py:_unlink` (spill removal, UNGATED_BY_DESIGN) and are the three P4 rows
        # added to `productive` below.
        # 132 -> 185 AT the 0.0.27 P46 merge of integration (P4+P5 in), re-derived from `_write_closure()` (185 = 132 + P46's 53, matching): 53 receiver edges, none
        # write-reaching (`productive` unchanged). 46 are the page builder `p = _Page()` then
        # `p.w(...)`/`p.diagram(...)` in `explain/render.py` (an in-memory list of HTML parts), 4 are
        # `facts = _Facts()` then `facts.add(...)` in `explain/bundle.py:build` (an in-memory dict),
        # 1 is `runner.start -> BundleJob.start` (a thread), 1 is `open_chain -> SafeDir.close` (a
        # descriptor). The store's two real writers are registered UNGATED_BY_DESIGN above.
        # 185 -> 194 AT 0.0.27 P46 round 5, re-derived from `_write_closure()` (194 = 185 + 9): 4 are
        # `pipe = _Pipe(proc, ...)` then `pipe.readline()` / `pipe.read()` / `pipe.skip()` in
        # `explain/bundle.py:cat_blobs` (the bounded git reader, N4; in-memory buffer), 5 are
        # `w = U.SpillWriter(...)` then `w.row(...)` x3 / `w.close()` / `w.discard()` in
        # `explain/spill.py:write` (N3). The spill rows reach P4's own owner-only spill file, the
        # same writer P4's productive rows already reach — no new write target; `explain/spill.py:write`
        # joins `productive` (via `w.discard()` -> P4's `_unlink`, UNGATED_BY_DESIGN).
        # (P21 history) 132 -> 140 AT 0.0.27 P21 (ID-MERGE-GATED), re-derived from `_write_closure()`'s
        # receiver-edge list filtered to `merge_gate.py`: `_execute` calls its local
        # `merge_lock.IndexLock` six times (`acquire`, `release` x4, `keep`) and `_recover` twice
        # (`acquire`, `keep`). `acquire`/`release` reach `IndexLock.release`'s unlink (UNGATED_BY_
        # DESIGN: giving back the lock this process just took), so `productive` gains `_execute`
        # and `_recover`; `keep` only closes a handle.
        # 194 -> 202 AT the 0.0.27 P21 merge of integration (P46/P14/P9-FIX/L11 in), re-derived from
        # `_write_closure()` (not summed): 202 receiver edges, of which exactly 8 have a
        # `merge_gate.py` caller — the eight P21 edges above, unchanged by the merge.
        # 202 -> 205 AT the 0.0.27 G3-EVIDENCE merge of integration (P21 in), re-derived from
        # `_write_closure()` (not summed): 205 receiver edges, of which exactly 3 have a
        # `run_record.py` caller — `plan_run_record -> _Projector.row` and `-> _Projector.evidence`
        # (an in-memory projection) and `commit_run_record -> WriteGate.submit` (the GATE itself).
        # None of the three is write-reaching; `productive` is unchanged.
        # 205 -> 207 AT 0.0.27 G3-EVIDENCE round 3, re-derived from `_write_closure()` (not summed):
        # exactly 2 new receiver edges, both `held = SafeDir(...)` in
        # `run_record.commit_run_record._commit` -> `SafeDir._lstat` (a read) and `SafeDir.write`
        # (the gated record write). The write-reaching one adds `commit_run_record._commit` to
        # `productive` below.
        # 207 -> 216 AT 0.0.27 SMALL-FIX r2, re-derived from `_write_closure()` (not summed): the
        # GIF frame walker (`imagediff.gif_extent` / `_Seq`) and the file/git chunk streams add 9
        # receiver edges, all reads of an in-memory buffer or a read-only file/pipe; none reaches a
        # write, so `productive` below is unchanged.
        # 216 -> 217 AT 0.0.27 CI-FIX round 2 (winlsp), re-derived from `_write_closure()` (not
        # summed): exactly 1 new receiver edge, `review_context.run_tests` calling `job.terminate()`
        # on the `WinJob` it just built (a Windows Job Object handle: TerminateJobObject/CloseHandle,
        # no file write); `productive` below is unchanged.
        # 217 -> 216 AT 0.0.28 lane B (one process door), re-derived from `_write_closure()` (not
        # summed; edge lists of master c83512d and the branch diffed): exactly 1 receiver edge
        # gone, `ide/lsp.spawn_jobbed -> WinJob.terminate` — that second Job Object door was
        # deleted and the one door (`quiet_spawn`) holds its job as an attribute, not a resolved
        # receiver. The four `Host.start` edges only moved lines. No edge reaches a write, so
        # `productive` below is unchanged.
        # 216 -> 226 AT 0.0.28 lane G (LSP call hierarchy), re-derived from `_write_closure()` (not
        # summed; edge lists of 4f45542 and the branch diffed): exactly 10 new receiver edges, all
        # in `ide/features/lsp.py` / `ide/lsp.py` — `CallLines.want`/`.load` x2 each and `.line` x1
        # (the bounded line reader: a read), `Host.recheck_trust` x4 (the trust re-read; stopping a
        # server is a process signal, no file write) and `Host.server_for` x1. None reaches a
        # write, so `productive` below is unchanged.
        # 226 unchanged AT 0.0.28 lane C (file privacy), re-derived from `_write_closure()`: no
        # receiver edge added or removed, but the spill directory is now born private —
        # `SpillWriter.__init__` calls `winacl.make_private_dir` (UNGATED_BY_DESIGN, the owner-only
        # mkdir primitive) — so `explain/runner.start`, which already resolved `SpillWriter(...)`,
        # now reaches a registered writer and joins `productive`. No new write target: the same
        # spill directory under temp_local/, created owner-only instead of 0700-after-the-fact.
        # 226 -> 227 AT 0.0.28 lane F (spec leg), re-derived from `_write_closure()` (not summed;
        # edge lists of bef5a59 and the branch diffed): exactly 1 new receiver edge,
        # `merge_spec.corpus_fp -> StateStore.path` (a path computation for a read; no write), so
        # `productive` below is unchanged.
        # 227 AT the lane F rebase onto 0ac9554 (lane C landed), re-derived from `_write_closure()`
        # on the rebased tree: C's change moved no receiver edge (226 on C) and F's one edge stands.
        # 227 -> 240 AT 0.0.28 lane E1 (one key detector), re-derived from `_write_closure()` (not
        # summed; edge lists of e4e1463 and the branch diffed): 13 new receiver edges over 11
        # caller/target pairs, every one a call into the in-memory key walker
        # `govern/secrets.KeyWalk` (`feed`/`peek`/`finish`/`hot`/`ran`, from `ide/context.py`
        # `_key_lines` + `build_item` and `ide/usages.py` `pem_lines` + `pem_state_before`) or its
        # run classifier `UnmarkedRun` (`feed`/`close`, from `_scan_key_material`). They hold
        # lines and decide state; none writes, so `productive` below is unchanged.
        # 240 -> 241 AT 0.0.29 lane A (D14 H-A1), re-derived from `_write_closure()`'s receiver-edge
        # list filtered to `ide/lsp.py` / `ide/features/lsp.py` (not summed): exactly 1 new edge,
        # `routes.calls_handler.work -> Host.recheck_trust` in the new `ServerSilent` branch (the
        # trust re-read every fallback makes first; it writes no file), so `productive` is unchanged.
        # 241 -> 243 AT 0.0.29 lane B (merged onto lane A) (CANCEL-DOES-NOT-STOP-WORK), re-derived from
        # `_write_closure()`'s receiver-edge list diffed against base a2e3761, disjoint from lane A's edge: +1
        # `ci_check.cancel_on_sigint.watch` -> `Lever.pull` (the Ctrl-C watcher pulls its local
        # lever) and +1 `mcp/server._offloop.handler` -> `_Ticket.cancel` (a cancelled request
        # cancels its local ticket). Both targets flip in-memory flags and write nothing, so
        # `productive` is unchanged: +2 resolutions, no site.
        # 243 -> 244 AT 0.0.29 C1 verify round (L3, JSON style kept), re-derived from
        # `build_call_graph`'s receiver-edge list diffed against 068b8a2 (not summed): exactly 1 new
        # edge, `harness_setup._json_style -> _JsonStyle.render` (a `json.dumps` compared with the
        # file's own text; it writes nothing), so `productive` is unchanged.
        # 244 -> 242 AT 0.0.30 C (ST-8, the state door), re-derived from `build_call_graph`'s
        # receiver-edge list diffed against f31c86a (not summed): −5 / +3. Gone: harvest.decide,
        # harvest.harvest and run_intent.carry_claim -> StateStore.write, run_intent.bind_registered
        # -> StateStore.read + StateStore.write. New: harvest.decide, harvest.harvest and
        # run_intent.carry_claim -> StateStore.update (bind_registered now reaches it through its
        # `_store(root)` return, which rule (e) does not type). Same writers, now behind the door.
        # 242 -> 244 AT 0.0.30 D (FR-5, WIRING), re-derived from `build_call_graph`'s receiver-edge
        # list filtered to harness_setup.py (not summed): +2, `_unwire -> _Unwiring.flush` (writes each
        # JSON the WIRING strips edited, once, through `_write_or_remove_json`) and
        # `_unwire -> _Unwiring.remove_emptied_dirs` (the empty-dir rmdir, its own registered site).
        # 244 -> 246 AT 0.0.30 A round 2 (the claim probes seed a scratch repo's run state): +2, both in
        # claims.py, `_seed_spec` and `_claim_red` -> StateStore.write, scratch-repo writes under the OS
        # temp dir by a developer/test probe; nothing the user's repo or the gate writes.
        # 246 -> 206 AT 0.0.31 S2 (the PAGE_KINDS table), re-derived from `build_call_graph`'s
        # receiver-edge list diffed against a479f5b (not summed): −47 / +7, all `_Page.w` /
        # `_Page.diagram` in explain/render.py. The section parts moved from `render`'s nested
        # closures (`files_part` … `walk_part`, `section`) into `_Parts` / `_ProposalParts` methods
        # that reach the page through `self.p`, which rule (e) does not type; `render` itself now
        # makes 7 calls on its local `_Page` (it made 18). An in-memory list of HTML parts: no
        # target writes, `productive` is unchanged.
        # 206 -> 211 AT the 0.0.31 X1 merge onto e023755 (S2 in), re-derived from `build_call_graph`'s
        # receiver-edge list on the merged tree diffed against e023755's (not summed, and not the
        # X1 branch's 250 minus 246 added to S2's 206): +5, every one X1's.
        # +1 `small_route.streak -> StateStore.read` (the sealed specs; the reset records are read
        # through `_reset_at(store, key)`, whose untyped `store` rule (e) does not resolve),
        # +2 `small_route.note_standard -> StateStore.write` (the D36 b reset, by branch name and,
        # fix round 1 M1, by base; a registered writer, so `productive` gains note_standard),
        # +1 `progress_finish.read_finish_index -> StateStore.read` (the per-run finish files,
        # moved out of progress_events in fix round 1 M4) and +1 `progress.idle_runs ->
        # StateStore.read` (a binding's run id).
        # 211 AT the 0.0.31 X1 final merge onto c92862e (S0S1, S4 b, S1b in), re-derived the same way
        # against c92862e's export: the tip is still 206 and the diff is the same five X1 edges.
        # 212 AT 0.0.32 G1: +1 `gate_hook._owned_by_others -> StateStore.read` (one intent record
        # per session, the unbound-session owner scan that replaced `run_claimants` per run).
        # +1 AT 0.0.32 H7b (213 with G1's edge, int-4), re-derived from `build_call_graph`'s receiver-edge list diffed
        # against cbf2990's (not summed): +1 `BaselineResult.render -> BaselineResult._render` (the
        # display door renders a sanitized copy, `shown = replace(self, ...)`; rule (e) binds it).
        # A pure render of strings: no target writes, `productive` is unchanged.
        self.assertEqual(graph.receiver_calls, 213,
                         "rule (e)'s resolution count moved; re-derive its yield before trusting "
                         "any number in the audit report that depends on it")
        productive = sorted({caller for caller, _ln, target in graph.receiver_edges
                             if target in reaching})
        self.assertEqual(
            productive,
            [("claims.py", "_seed_spec"),          # 0.0.30 A round 2: a scratch repo's run state (OS temp dir)
             ("engine/amend.py", "close_amend"),   # 0.0.30 C: -> PipelineCheckpoint, whose `_save` is
             ("engine/emit.py", "mark_emitted"),   # now a DIRECT site (`self.store.update`, the state
             # door) where it used to delegate to `StateStore.write` through an untyped receiver
             ("explain/runner.py", "start"),       # 0.0.28 C: SpillWriter.__init__ -> winacl.make_private_dir
             ("explain/spill.py", "write"),        # P46 r5: P4's SpillWriter -> P4's _unlink
             ("govern/calibration.py", "observe"),
             ("harness_apply.py", "_unwire"),   # 0.0.30 D: -> _Unwiring.flush / .remove_emptied_dirs
             ("harvest.py", "decide"),
             ("harvest.py", "harvest"), ("hook_prompt.py", "user_prompt_submit_main"),
             ("ide/features/usages.py", "routes.store.close"),
             ("ide/features/usages.py", "routes.usages.make.work"),
             ("ide/usages.py", "copy_context"),
             ("mcp/tools_sessions.py", "session_save"),
             ("merge_run.py", "_execute"), ("merge_run.py", "_recover"),
             # 0.0.30 C: `bind_registered` left — it reaches the door through `_store(root)`'s
             # return, which rule (e) does not type
             ("run_intent.py", "carry_claim"),
             ("run_intent.py", "mark_resumed"),
             ("run_record.py", "commit_run_record._commit"),   # G3-EVIDENCE r3: -> SafeDir.write
             ("session_save.py", "save_session"),  # 0.0.30 C: -> PipelineCheckpoint (as above)
             # 0.0.31 X1 fix 1 (M1): the D36 b streak reset, by branch and by base, now through a
             # typed local `store = StateStore(...)` (a writer-ledger row B; it was untyped before)
             ("small_route.py", "note_standard"),
             ("stop_gate.py", "_reset"),
             ("team_journal_flush.py", "_floor_rows"), ("test_runs.py", "record_test_run")],
            "of rule (e)'s 80 resolutions, exactly these reach a durable write — every other one "
            "binds a receiver whose class writes nothing (or, since CM.S5, IS the WriteGate), "
            "which is why 80 resolutions buy 8 sites rather than 79. If this list moved, the "
            "ratio in the report is stale.")
        for site in productive:
            self.assertIn(site, closure.derived,
                          f"{site} is rule (e)'s whole contribution to the register and it is not "
                          "in the derived set — the rule has gone inert")

    def test_the_derived_register_is_never_hand_written(self):
        """DERIVED sites are a distinct register CLASS, not more rows in GATED.

        A derived site's classification is inherited from the writer it reaches and its evidence is
        the path — it must never acquire a hand-written justification, because a hand-written
        sentence for a machine-derived fact is a claim nobody re-checks. This holds structurally
        (every registered site is a DIRECT site; derived is the closure minus the direct sites) and
        is pinned here so a future author cannot 'helpfully' paste a derived site into GATED to
        quieten something."""
        _graph, closure = _write_closure()
        asserted = set(GATED) | set(UNGATED_BY_DESIGN) | set(LEDGERED) | set(KNOWN_BYPASS)
        overlap = sorted(set(closure.derived) & asserted)
        self.assertEqual(
            overlap, [],
            "these sites are DERIVED (they reach a durable write only by delegating) yet carry a "
            f"hand-written register entry: {overlap}. A derived classification is inherited from "
            "the writer it reaches and evidenced by its path — it is not a sentence anyone writes.")
        self.assertTrue(closure.derived, "the closure found no delegated writers at all — that is "
                                         "not credible for this package and means the resolver is "
                                         "broken, not that the code got simpler")

    def test_every_derived_site_can_name_the_writer_it_reaches(self):
        """A delegated classification the reader cannot trace is one they will rubber-stamp, so the
        path is part of the deliverable, not a debugging aid."""
        _graph, closure = _write_closure()
        for site in closure.derived:
            path = closure.derived[site]
            self.assertGreaterEqual(len(path), 2, f"{site} is derived but has no path")
            self.assertEqual(path[0], site, f"{site}'s path does not start at itself")
            self.assertIn(path[-1], closure.direct,
                          f"{site}'s path ends at {path[-1]}, which is not a direct writer")
            self.assertTrue(_classes_for(site, closure),
                            f"{site} reaches a writer but inherits no register class")

    def test_the_audit_report(self):
        """Prints the disposition of every durable-write site. This runs in CI on every push, so the
        residual bypasses are in the output every time, until they are gone."""
        sites = _durable_write_sites()
        _graph, closure = _write_closure()
        lines = ["", "=" * 78, "SI.6 ZERO-BYPASS AUDIT — every durable-write call site in src/",
                 "=" * 78]
        for title, reg in (("GATED — inside a gate-wrapped committer", GATED),
                           ("UNGATED BY DESIGN — not a governed durable write", UNGATED_BY_DESIGN),
                           ("LEDGERED — bespoke consent + audit record, bootstrap/setup one-shot "
                            "(KB.S1)", LEDGERED),
                           ("KNOWN BYPASS — gate-AND-ledger bypass, filed (doc 84)", KNOWN_BYPASS)):
            present = sorted(k for k in reg if k in sites)
            lines.append(f"\n{title}  [{len(present)}]")
            for rel, fn in present:
                lines.append(f"  {rel}:{fn}")
                lines.append(f"      {reg[(rel, fn)]}")
        lines.append("\n" + "-" * 78)
        lines.append("DERIVED — reaches a durable write by DELEGATION (SI.6-DELEGATED-BLINDNESS).")
        lines.append("  Machine-derived: no hand-written justification, classification INHERITED,")
        lines.append(f"  the path IS the evidence.  [{len(closure.derived)}]")
        for site in closure.derived:
            lines.append(f"  {site[0]}:{site[1]}   [{' + '.join(_classes_for(site, closure))}]")
            lines.append(f"      {closure.path_text(site)}")
        lines.append("\n" + "-" * 78)
        registered = set(GATED) | set(UNGATED_BY_DESIGN) | set(LEDGERED) | set(KNOWN_BYPASS)
        derived_callers = _writegraph.derive_callers(_graph, registered)
        unpinnable = [s for s, c in derived_callers.items() if not c]
        enclosure = _gate_enclosure()
        lines.append("CALLER LISTS — DERIVED, never asserted (CALLER-LIST-UNPINNED, doc 84). Stage")
        lines.append("  1a corrected four false caller strings by hand; deriving them found a")
        lines.append("  fifth (vault.py:commit_push named a file with no such symbol in it).")
        lines.append(f"  pinned from the call graph: {len(CALLER_PINS)} site(s)")
        lines.append(f"  UNPINNABLE — no caller the resolver can see: {len(unpinnable)} site(s), "
                     f"including BOTH `write_bundle` twins,")
        lines.append("    which is to say this mechanism would NOT have caught the entries that")
        lines.append("    motivated it. Those are covered by DECLARED_CALLERS + gate enclosure.")
        lines.append(f"  declared caller lists (file:line, checked against source): "
                     f"{len(DECLARED_CALLERS)} site(s), "
                     f"{sum(len(v) for v in DECLARED_CALLERS.values())} call site(s)")
        for site, callers in sorted(DECLARED_CALLERS.items()):
            for rel, ln in callers:
                verdict = "gate-enclosed" if enclosure.is_gate_run(rel, ln) else "NOT gate-enclosed"
                lines.append(f"      {site[0]}:{site[1]}  <- {rel}:{ln}  [{verdict}]")
        lines.append(f"\nDECLARED EXCEPTIONS to direction B  [{len(GATED_CALLER_EXCEPTIONS)}] — known "
                     "falsehoods carried")
        lines.append("  deliberately, each with the stage that closes it and a SELF-EXECUTING expiry:")
        for name, exc in sorted(GATED_CALLER_EXCEPTIONS.items()):
            lines.append(f"  {name}  (caller {exc['caller'][0]}:{exc['caller'][1]})")
            for site in exc["sites"]:
                lines.append(f"      excuses {site[0]}:{site[1]}")
            lines.append(f"      expires when {exc['expires_when']}")
        lines.append("\n" + "-" * 78)
        lines.append(f"DIRECT sites (asserted by a human): {len(sites)}  |  gated: {len(GATED)}  | "
                     f" by-design: {len(UNGATED_BY_DESIGN)}  |  ledgered: {len(LEDGERED)}  |  "
                     f"KNOWN BYPASS: {len(KNOWN_BYPASS)}")
        lines.append(f"DERIVED sites (closed by the call graph): {len(closure.derived)}")
        lines.append(f"TOTAL sites the audit can see: {closure.total}")
        lines.append(f"resolver coverage: {_graph.resolved_calls} calls resolved to a target, "
                     f"{_graph.unresolved_calls} unresolved")
        lines.append(f"  (of the resolved, {_graph.receiver_calls} come from rule (e), the "
                     f"constructor-bound receiver added")
        lines.append("   at the 0.0.17 review — `store = SQLiteBackend(p)` … `store.put(i)`, which "
                     "neither")
        lines.append(f"   instrument could see before. {_graph.dangling_targets} distinct targets "
                     f"name no definition —")
        lines.append("   a class constructor or a re-export — and are counted, not called "
                     "'resolved to a def'.)")
        reaching = set(closure.direct) | set(closure.derived)
        productive = sorted({c for c, _ln, t in _graph.receiver_edges if t in reaching})
        lines.append(f"  RULE (e)'s YIELD, stated rather than left as a silent ratio: "
                     f"{_graph.receiver_calls} calls resolved,")
        lines.append(f"   {len(productive)} of them reaching a durable write and so adding a site "
                     f"— {', '.join(f'{r}:{f}' for r, f in productive)}.")
        lines.append("   The gap is not a defect: most constructor-bound receivers hold a class "
                     "that writes")
        lines.append("   nothing, so they resolve a call without reaching the register. Measured "
                     "through")
        lines.append("   scripts/mutate.sh with a measurement label (doc 85 §7b): rule (e) ON = 118 "
                     "derived")
        lines.append("   sites, the M05-shape mutation OFF = 116.")
        lines.append("")
        lines.append(_declared_directions())
        lines.append("")
        lines.append("VERDICT — stated as what this instrument PROVES, and no wider (0.0.17 review):")
        lines.append("         EVERY DURABLE WRITE THIS SWEEP CAN SEE is classified — gated,")
        lines.append("         by-design, or ledgered — and KNOWN_BYPASS is EMPTY. mokata's memory /")
        lines.append("         export / migrate funnel has ZERO bypasses, and as of SI.6b so does")
        lines.append("         the STACK-SHARE pair; KB.S1's 6 SETUP one-shots (init / harness /")
        lines.append("         skills / reset) each keep bespoke TTY consent plus an audit record")
        lines.append("         (LEDGERED). No site registered as write-free reaches a governed write")
        lines.append("         through the RESOLVED call graph.")
        lines.append("         WHAT IT DOES NOT PROVE: that no durable writer exists outside what it")
        lines.append("         can see. The shapes below are confirmed to evade it. 'No durable")
        lines.append("         writer reaches disk unclassified' is the EXIT CRITERION, not this")
        lines.append("         run's finding. (Full WriteGate routing of the setup surfaces is")
        lines.append("         0.0.14+; the write-free BEHAVIOURAL harness is stage 1b.)")
        lines.append("")
        lines.append(_declared_blind_spots(_graph.collisions))
        lines.append("=" * 78)
        print("\n".join(lines))
        self.assertTrue(sites)


class TestTheStoreCannotWriteOutsideACommitClosure(unittest.TestCase):
    """The structural guard that would have caught C1 the day it was written.

    Every durable memory write goes through `_durable_write`, and every `_durable_write` must be
    called from INSIDE a commit closure the gate runs — never from the body of a public store method.
    That is exactly the difference between `apply_proposal` (which nested its writes in `_commit`)
    and `apply_consolidation` (which did not, and thereby skipped the gate)."""

    def test_every_durable_write_call_in_the_store_is_nested_in_a_commit_closure(self):
        # 0.0.31 X2b split `MemoryStore` into mixins in their own modules; a guard keyed to one path
        # would keep passing while the code it guards moved away. The files are DERIVED from the
        # class's MRO, so a future move cannot narrow the scope silently.
        import inspect
        from mokata.memory.store import MemoryStore
        paths = sorted({inspect.getsourcefile(c) for c in MemoryStore.__mro__ if c is not object})
        self.assertGreaterEqual(len(paths), 3, paths)
        offenders = []
        for path in paths:
            offenders += [f"{os.path.basename(path)}:{ln}" for ln in self._offenders(path)]
        self.assertEqual(
            offenders, [],
            "these `_durable_write` calls sit directly in a store method body, NOT inside a commit "
            f"closure the WriteGate runs ({offenders}) — so they would commit "
            "without the secret-scan, the human gate and the ledger record. This is bug 74 C1.")

    @staticmethod
    def _offenders(path):
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=path)

        offenders = []

        class V(ast.NodeVisitor):
            def __init__(self):
                self.depth = 0            # function nesting depth inside the class body

            def visit_FunctionDef(self, node):
                self.depth += 1
                self.generic_visit(node)
                self.depth -= 1

            def visit_Call(self, node):
                if getattr(node.func, "attr", None) == "_durable_write":
                    # depth 1 = the body of a store METHOD; >= 2 = inside its commit closure
                    if self.depth < 2:
                        offenders.append(node.lineno)
                self.generic_visit(node)

        V().visit(tree)
        return offenders


if __name__ == "__main__":
    unittest.main()
