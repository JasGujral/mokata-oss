"""PRE-SIMP (0.0.15) — the MCP tool registry is byte-identical after the tools_write split.

`mcp/tools_write.py` was split into per-domain modules; registration stays registry-driven and the
aggregator registers each tool into the shared `TOOLS` list in the EXACT historical order. This pins
the recorded PRE-STAGE snapshot: the server's registered tool set + ORDER (which `build_server`
iterates verbatim) is unchanged, with no duplicates and no drops.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import unittest

import _support  # noqa: F401 - puts src/ on the path

# The recorded PRE-STAGE snapshot (captured from the single-file tools_write.py before the split):
# the full ordered tool set the server registers (read tools, then the 19 write tools, then approve).
SNAPSHOT_FULL = [
    'query', 'recall', 'doctor', 'coverage', 'budget', 'audit', 'status', 'preview', 'progress',
    'lanes', 'govern', 'rules', 'skills', 'suggest', 'lat_check', 'index_status', 'tour',
    'ci_check', 'baseline', 'sessions', 'session_windows',
    # WT-LIST (FR-WT-1, 0.0.16) — the read-only worktree×session join, registered beside the
    # window listing it joins to. APPENDED to the snapshot, not a reorder: every pre-existing
    # entry keeps its position, which is what this test exists to protect.
    'worktree_list',
    'session_save', 'plan_list', 'plan_show',
    'session_list', 'config_get', 'export_preview', 'decompose',
    'spec_show',                       # HANDOFF.G1 (0.0.16) — the run's spec, as a read tool
    # REVIEW-FIX.R3 (0.0.16) — the 6r review loop in-harness. Both are READ-kind: recording a
    # verdict is observability-tier (append-only + UNGATED, like the CLI twin), so neither joins
    # SNAPSHOT_WRITE and neither faces the SI.3 propose-only sweep.
    'review_status', 'review_record',
    'vault_list', 'vault_search',
    # 0.0.30 D21 — `vault_pull` LEFT the read block (it is a write now, appended at the WRITE tail)
    'stacks_list', 'stacks_search', 'stacks_show',
    # M-4/R5 (0.0.16) — the drafting-request read tool, appended to the tail of the READ block
    # (reads register before writes), so no pre-existing position moves.
    'consolidate_proposals',
    # 0.0.22 C1 — `progress_mark` + `run_finish` (the stage mark and the ship-completion event,
    # observability-tier READ kind like `review_record`), APPENDED to the READ block's tail.
    'progress_mark', 'run_finish',
    'working_set',                     # 0.0.22 D2 (HP.S2) — appended to the READ tail
    # 0.0.25 ID3 — ID.S3's `ide_*` tools (read: a loopback UI round trip / a derived listing),
    # appended to the READ tail (`tools_read` imports `tools_ide` last), so no position moves.
    'ide_status', 'ide_open', 'ide_sessions',
    # 0.0.27 P46 — the change explainer's read pair, APPENDED to the READ tail after ide_*.
    'explain_bundle', 'explain_save',
    'remember', 'import_stack', 'reset', 'apply_proposal', 'memory_export', 'memory_import',
    'vault_push', 'session_push', 'session_pull', 'session_name', 'audit_share', 'spec_emit',
    'spec_amend', 'spec_check', 'init', 'reconfigure', 'config_set', 'export_stack',
    'stacks_install',
    # M-4/R5 (0.0.16) — the drafted-summary submit, appended to the tail of the WRITE block rather
    # than slotted beside the memory tools it belongs with by domain, so every pre-existing
    # position is unchanged (the rule this snapshot exists to enforce, same as WT-LIST above).
    'consolidate',
    # CM.S5 (0.0.21 stage 11) — `events_share`, publishing the typed event stream to the team's own
    # store. APPENDED to the tail of the WRITE block, not slotted beside `audit_share` where it
    # belongs by domain, for exactly the reason the two notes above give: every pre-existing
    # position must be unchanged. (The first draft DID slot it by domain, and this snapshot caught
    # it — which is the whole value of recording an order rather than a set.)
    'events_share',
    # WT.S3 (0.0.23 E3) — `worktree_clean` + `worktree_remove`, the gated destructive half of the
    # worktree surface. APPENDED to the WRITE tail (same rule as the notes above).
    'worktree_clean', 'worktree_remove',
    'explain_commit',                  # 0.0.27 P46 — a page into the repo (gated), appended
    # 0.0.27 P21 — `worktree_merge`, the gated merge. APPENDED to the WRITE tail (same rule).
    'worktree_merge',
    'evidence_commit',                 # 0.0.27 G3-EVIDENCE — a run record (gated), appended
    # 0.0.30 J5 — the in-chat `approve` tool is DELETED (an approval takes the passphrase).
    'vault_pull',                      # 0.0.30 D21 — a dest is a write; appended
    'tools_load',                      # 0.0.31 R4 — the tier loader (read), appended
]
SNAPSHOT_WRITE = [
    'remember', 'import_stack', 'reset', 'apply_proposal', 'memory_export', 'memory_import',
    'vault_push', 'session_push', 'session_pull', 'session_name', 'audit_share', 'spec_emit',
    'spec_amend', 'spec_check', 'init', 'reconfigure', 'config_set', 'export_stack',
    'stacks_install',
    'consolidate',                     # M-4/R5 — appended, see SNAPSHOT_FULL
    'events_share',                    # CM.S5 — appended, see SNAPSHOT_FULL
    'worktree_clean', 'worktree_remove',  # WT.S3 (0.0.23 E3) — appended, see SNAPSHOT_FULL
    'explain_commit',                  # 0.0.27 P46 — appended, see SNAPSHOT_FULL
    'worktree_merge',                  # 0.0.27 P21 — appended, see SNAPSHOT_FULL
    'evidence_commit',                 # 0.0.27 G3-EVIDENCE — appended, see SNAPSHOT_FULL
    'vault_pull',                      # 0.0.30 D21 — appended, see SNAPSHOT_FULL
]


class TestToolRegistryParity(unittest.TestCase):
    def test_full_registered_order_matches_snapshot(self):
        from mokata.mcp.registry import tool_names
        self.assertEqual(tool_names(), SNAPSHOT_FULL)

    def test_write_registered_order_matches_snapshot(self):
        from mokata.mcp.registry import write_tool_names
        self.assertEqual(write_tool_names(), SNAPSHOT_WRITE)

    def test_no_duplicate_registrations(self):
        from mokata.mcp.registry import tool_names
        names = tool_names()
        self.assertEqual(len(names), len(set(names)),
                         "a tool was registered twice by the aggregator")


if __name__ == "__main__":
    unittest.main()
