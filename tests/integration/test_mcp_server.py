"""Stage 21 — the plugin-first MCP surface.

Proves the MCP server is a thin, safe wrapper over the engine: it exposes the right tools,
READ tools return real data, and every WRITE tool is human-gated. Since SI.3 that gate is one the
MODEL CANNOT OPEN: a write tool is PROPOSE-ONLY, `approve`/`confirm` are accepted but commit
nothing, and only an approval a human minted out-of-band (`mokata approve <id>`, replayed here by
`_support.mcp_commit`) lets a write land — after which a secret is STILL hard-blocked, because
approval is a methodology gate and never a security override. The tool functions are SDK-free, so
these run with the MCP SDK absent; the server-construction test runs only when the optional
SDK is installed.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import os
import tempfile
import unittest

from _support import mcp_commit, write_sample_repo
import _mcp_sdk  # noqa: E402 - the MCP SDK disposition gate

from mokata import mcp_server as M
from mokata.mcp import tools_read, tools_write
from mokata.mcp import registry as mcp_registry
from mokata.config import Surface
from mokata.init import init_repo
from mokata.memory import DECISION, MemoryItem, MemoryStore
from mokata.share import export_manifest

EXPECTED_READ = {"query", "recall", "doctor", "coverage", "budget", "audit",
                 "status", "preview", "progress",
                 "lanes", "govern",                   # Stage 54d — parallel-agent observability
                 "vault_list", "vault_search",
                 # Stage 54e — command-parity read tools
                 "rules", "skills", "suggest", "lat_check", "index_status",
                 "baseline", "sessions", "config_get", "export_preview",
                 "decompose",                          # Stage 54f — task decomposition (read)
                 "spec_show",                          # HANDOFF.G1 — the run's own spec (read)
                 # REVIEW-FIX.R3 — the 6r review loop in-harness. `review_record` APPENDS the
                 # verdict event and is still a READ-kind tool: observability-tier, append-only +
                 # UNGATED, mirroring `mokata progress record-review` (the `session_save` shape).
                 "review_status", "review_record",
                 "ide_status", "ide_open", "ide_sessions",  # 0.0.25 ID3 — ID.S3's IDE tools (read)
                 # 0.0.22 C1 — the stage mark and the ship-completion event, in-harness. READ kind
                 # for the same reason: append-only + UNGATED, like their CLI twins.
                 "progress_mark", "run_finish",
                 "working_set",                        # 0.0.22 D2 — HP.S2 (read; note appends)
                 "session_list",                       # Stage 55a — portable sessions (read)
                 "session_windows",                    # MS.S2 — live-window registry (read)
                 "worktree_list",                      # WT-LIST — worktree×session join (read)
                 "session_save",                       # SS.S0 — ungated in-flight save (read)
                 "tour",                                # Stage 56 — read-only first-run demo
                 "ci_check",                            # Stage 58 — mokata-as-a-PR-check (read)
                 "stacks_list", "stacks_search",        # Stage 70 — community stacks (read)
                 "stacks_show",
                 "plan_list", "plan_show",               # Stage 6p — brainstorm plan file (read)
                 # M-4/R5 — PHASE 1 of the drafted-summary flow: which episodic clusters want a
                 # summary, and the turns to draft one from. Read-kind because asking what to
                 # draft proposes nothing and writes nothing; the SUBMIT is the gated write below.
                 "consolidate_proposals",
                 # 0.0.27 P46 — the change explainer: the fact bundle (a job, paged) and the
                 # grounded save of Claude's page under gitignored temp_local/. Read-kind: the
                 # save is observability-tier scratch, the `review_record` precedent.
                 "explain_bundle", "explain_save",
                 # 0.0.31 RT-4 — the tier loader: lists more of the registry, changes nothing.
                 "tools_load"}
EXPECTED_WRITE = {"remember", "import_stack", "reset", "apply_proposal", "init",
                  "memory_export", "memory_import", "vault_push", "spec_check",
                  "config_set", "export_stack",       # Stage 54e — command-parity write tools
                  "session_push", "session_pull",     # Stage 55a — portable sessions (gated)
                  "session_name",                     # Stage 55b — rename (gated)
                  "reconfigure",                      # Stage 56b — reconfigure wizard (gated)
                  "stacks_install",                   # Stage 70 — community stacks (gated install)
                  "audit_share",                      # Stage 71 — team audit shared publish (gated)
                  "spec_emit",                        # SI-DEV.0 — THE spec-emit surface (gated)
                  "spec_amend",                       # SI-DEV — the forced scope regression (gated)
                  # M-4/R5 — PHASE 2: the agent submits the summary it DRAFTED. Propose-only and
                  # human-gated like every write here; the model may reference consent, never mint
                  # it, so it cannot approve the text it just wrote.
                  "consolidate",
                  # CM.S5 (0.0.21) — publish typed events to the team's shared store. Propose-only
                  # + human-gated (kind `send`). Registered in 0.0.21 and absent here because this
                  # suite could not IMPORT on the release invocation until the cut
                  # (`THE-PRECUT-PATH-MASKED-THE-RELEASE-PATH`): the list went stale unread.
                  "events_share",
                  # WT.S3 (0.0.23 E3) — the gated destructive half of the worktree surface.
                  "worktree_clean", "worktree_remove",
                  # 0.0.27 P46 — commit a saved explainer page into the repo (P2-gated durable write).
                  "explain_commit",

                  # 0.0.27 P21 — the gated merge of a session worktree.
                  "worktree_merge",

                  # 0.0.27 G3-EVIDENCE — commit a run's ledger + evidence record (P2-gated).
                  "evidence_commit",

                  # 0.0.30 D21 — moved from the read tools: a `dest` is a write.
                  "vault_pull"}
# 0.0.30 J5 (lane B): the in-chat approve tool is DELETED — an approval takes the person's
# passphrase, which no tool call carries. No third kind remains.
EXPECTED_APPROVE: set = set()


def _silent(_):
    pass


def _init(d, profile="standard"):
    init_repo(root=d, profile=profile, assume_yes=True, out=_silent)
    return Surface.load(d)


class TestToolRegistry(unittest.TestCase):
    def test_read_and_write_tools_are_registered_and_classified(self):
        self.assertEqual(set(mcp_registry.read_tool_names()), EXPECTED_READ)
        self.assertEqual(set(mcp_registry.write_tool_names()), EXPECTED_WRITE)
        # AP-MCP: `approve` is its own kind — in neither name list, so the SI.3 write sweeps skip it.
        self.assertNotIn("approve", set(mcp_registry.read_tool_names()) | set(mcp_registry.write_tool_names()))
        # the registry is the union of all three kinds, with no overlap between them.
        self.assertEqual(set(mcp_registry.tool_names()), EXPECTED_READ | EXPECTED_WRITE | EXPECTED_APPROVE)
        self.assertFalse(EXPECTED_READ & EXPECTED_WRITE)


class TestReadToolsReturnData(unittest.TestCase):
    def test_status_and_doctor_and_query_return_real_data(self):
        with tempfile.TemporaryDirectory() as d:
            _init(d, "standard")
            write_sample_repo(d)

            status = tools_read.status(path=d)
            self.assertEqual(status["profile"], "standard")
            self.assertTrue(status["capabilities"])

            self.assertTrue(tools_read.doctor(path=d)["ok"])

            q = tools_read.query(path=d, kind="callers", target="compute")
            self.assertEqual(q["kind"], "callers")
            self.assertIsInstance(q["references"], list)

    def test_recall_reflects_committed_memory(self):
        with tempfile.TemporaryDirectory() as d:
            surface = _init(d, "standard")
            store = MemoryStore.from_surface(surface)
            store.remember(MemoryItem.create("decision:db", "postgres", mtype=DECISION),
                           assume_yes=True)
            store.close()

            recalled = tools_read.recall(path=d, subject="decision:db")
            self.assertTrue(recalled["enabled"])
            self.assertEqual([i["value"] for i in recalled["items"]], ["postgres"])


class TestWriteToolsAreHumanGated(unittest.TestCase):
    def test_remember_is_propose_only_without_confirm(self):
        with tempfile.TemporaryDirectory() as d:
            _init(d, "standard")
            res = tools_write.remember(path=d, subject="decision:db", value="postgres")
            self.assertEqual(res["status"], "proposed")
            # nothing was written
            store = MemoryStore.from_surface(Surface.load(d))
            self.assertEqual(store.all_active(), [])
            store.close()

    def test_a_model_typed_confirm_does_not_write(self):
        """SI.3 — `confirm`/`approve` were a consent flag the MODEL typed; consent is minted
        out-of-band by a human. 0.0.28 I2: the flags are DELETED (no longer "accepted but demoted"),
        so a typed one is a TypeError and nothing is written."""
        with tempfile.TemporaryDirectory() as d:
            _init(d, "standard")
            for flag in ("confirm", "approve"):
                with self.assertRaises(TypeError):
                    tools_write.remember(path=d, subject="decision:db", value="postgres", **{flag: True})
            store = MemoryStore.from_surface(Surface.load(d))
            self.assertEqual(store.all_active(), [])    # nothing landed on the model's say-so
            store.close()

    def test_remember_writes_only_with_a_human_minted_approval(self):
        with tempfile.TemporaryDirectory() as d:
            _init(d, "standard")
            # propose -> the HUMAN approves out-of-band (`mokata approve <id>`) -> redeem by id.
            res = mcp_commit(tools_write.remember, path=d, subject="decision:db", value="postgres")
            self.assertEqual(res["status"], "committed")
            self.assertTrue(res["committed"])
            store = MemoryStore.from_surface(Surface.load(d))
            self.assertEqual([i.value for i in store.recall("decision:db")], ["postgres"])
            store.close()

    def test_secret_is_blocked_even_when_a_human_approved_it(self):
        """A real human approval still cannot override a security block (P2/I1)."""
        with tempfile.TemporaryDirectory() as d:
            _init(d, "standard")
            res = mcp_commit(tools_write.remember, path=d, subject="creds",
                             value="AKIAIOSFODNN7EXAMPLE")
            self.assertEqual(res["status"], "blocked")
            self.assertFalse(res["committed"])
            self.assertTrue(res["findings"])
            store = MemoryStore.from_surface(Surface.load(d))
            self.assertEqual(store.recall("creds"), [])     # the secret never landed
            store.close()

    def test_import_stack_is_propose_only_without_confirm(self):
        with tempfile.TemporaryDirectory() as src, \
                tempfile.TemporaryDirectory() as dst:
            surface = _init(src, "full")
            shared = os.path.join(src, "stack.json")
            export_manifest(surface, dest=shared)

            res = tools_write.import_stack(path=dst, file=shared)
            self.assertEqual(res["status"], "proposed")
            self.assertTrue(res["valid"])
            # no config was written to the destination
            self.assertFalse(os.path.exists(os.path.join(dst, ".mokata", "manifest.json")))

    def test_reset_is_propose_only_without_confirm(self):
        with tempfile.TemporaryDirectory() as d:
            _init(d, "standard")
            res = tools_write.reset(path=d)
            self.assertEqual(res["status"], "proposed")
            self.assertTrue(res["targets"])
            # the state dir is still there
            self.assertTrue(os.path.exists(os.path.join(d, ".mokata")))

    def test_apply_proposal_is_propose_only_without_confirm(self):
        with tempfile.TemporaryDirectory() as d:
            surface = _init(d, "standard")
            store = MemoryStore.from_surface(surface)
            store.remember(MemoryItem.create("decision:db", "postgres", mtype=DECISION),
                           assume_yes=True)
            store.remember(MemoryItem.create("decision:db", "mysql", mtype=DECISION),
                           assume_yes=True)
            store.close()

            res = tools_write.apply_proposal(path=d, subject="decision:db", decision="approve")
            self.assertEqual(res["status"], "proposed")
            self.assertEqual(res["kind"], "contradiction")
            # both facts still active — nothing resolved without confirm
            store2 = MemoryStore.from_surface(Surface.load(d))
            self.assertEqual(len(store2.recall("decision:db")), 2)
            store2.close()


@_mcp_sdk.requires_mcp_sdk
class TestServerConstructsWithSdk(unittest.TestCase):
    def test_server_builds_and_lists_every_tool(self):
        import asyncio

        server = M.build_server()
        # 0.0.28 I1: the server is `_MokataFastMCP`, a FastMCP subclass carrying the front door
        from mcp.server.fastmcp import FastMCP
        self.assertIsInstance(server, FastMCP)
        names = {t.name for t in asyncio.run(server.list_tools())}
        self.assertEqual(names, EXPECTED_READ | EXPECTED_WRITE | EXPECTED_APPROVE)


if __name__ == "__main__":
    unittest.main()
