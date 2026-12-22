"""WRITE / durable tools — the thin AGGREGATOR over the per-domain write-tool modules.

Every tool here is PROPOSE-ONLY and ALWAYS human-gated, with an approval THE MODEL CANNOT MINT
(SI.3). Calling one without an approved `proposal_id` returns the staged change (or a read-only answer) and commits nothing. The only thing that commits it is
an approval a HUMAN minted out-of-band, in a process this one is not driving:

    1. the model calls the tool                  -> status "proposed" + a proposal_id. Nothing writes.
    2. the HUMAN runs `mokata approve <id>`      -> a separate process, a TTY re-confirm, ledgered.
    3. the model re-calls with proposal_id=<id>  -> verified, committed once, approval BURNED.

`approve`/`confirm` arguments were deleted (0.0.28): a call carrying one is refused as an unknown argument and commits
nothing. The consent lives in `approval.py`, and the whole consent boundary lives in `mcp/consent.py`.

Layout (PRE-SIMP, release 0.0.15 — split for the SIMP.S3 removal)
-----------------------------------------------------------------
This module used to hold the consent boundary AND all the tool bodies (1.3k LOC). It is now a thin
aggregator: the consent boundary is `mcp/consent.py`, and the tools live in per-domain modules —

  * `tools_memory`  — memory writes: core (remember, apply_proposal) + the BACKUP surface
                      (memory_export, memory_import) re-homed here at 35b (it survives SIMP)
  * `tools_share`   — the artifact-VAULT tool (vault_push): a SURVIVING gated write. ⚠ It was
                      described here as the SIMP.S3 deletion set; the deletion lane arrived and it
                      stayed — see that module's docstring
  * `tools_session` — portable-session share/hydrate/rename
  * `tools_team`    — shared-audit publish
  * `tools_spec`    — spec emit/amend/check (+ the GR emit backstops)
  * `tools_config`  — repo setup, reconfigure, config-set, stacks

Registration stays REGISTRY-DRIVEN and its ORDER is unchanged: the domain modules define the tool
functions, and THIS module registers each into the shared `TOOLS` list (via `@_tool`'s `_tool`) in
the exact historical sequence — so `build_server` sees the identical ordered tool set. `__all__` and
every tool function remain importable from `mokata.mcp.tools_write` exactly as before. (`mokata.mcp_server`
re-exports none of them since 0.0.32 SPLIT: it is the `mokata-mcp` entry point and binds only that.)

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

from .registry import _tool
from .tools_config import (config_set, export_stack, import_stack, init,
                           reconfigure, reset, stacks_install)
from .tools_memory import (apply_proposal, consolidate, memory_export,
                           memory_import, remember)
from .tools_session import session_name, session_pull, session_push
from .tools_share import vault_pull, vault_push
from .tools_spec import spec_amend, spec_check, spec_emit
from .tools_team import audit_share, events_share
from .tools_worktree import worktree_clean, worktree_merge, worktree_remove

__all__ = [
    "remember", "import_stack", "reset", "apply_proposal", "memory_export",
    "memory_import", "vault_push", "session_push", "session_pull", "session_name",
    "audit_share", "spec_check", "init", "reconfigure", "config_set", "export_stack",
    "stacks_install",
    "consolidate",          # M-4/R5 — appended, matching the registration discipline below
    "events_share",         # CM.S5 — appended, same discipline
    "worktree_clean",       # WT.S3 (0.0.23 E3) — appended, same discipline
    "worktree_remove",      # WT.S3 (0.0.23 E3) — appended, same discipline
    "worktree_merge",       # 0.0.27 P21 — appended, same discipline
    "vault_pull",           # 0.0.30 D21 — moved from the read tools: a dest is a write
]

# ---- registration: registry-driven, in the EXACT historical order (parity with the pre-split
# single-file registration). The domain modules define the functions; the `@_tool` mechanism
# (registry._tool) records each ToolSpec into the shared TOOLS list here, once, on import.
# ⚠ SIMP.S3 DID NOT DROP `vault_push`. This comment said it would — the removal took the vault
# session-TRANSPORT kind, not the design-artifact vault this tool fronts (0.0.18 lane D slice 4).
_tool("remember", "write", group="knowledge")(remember)
_tool("import_stack", "write", group="team")(import_stack)
_tool("reset", "write")(reset)
_tool("apply_proposal", "write", group="knowledge")(apply_proposal)
_tool("memory_export", "write", group="knowledge")(memory_export)
_tool("memory_import", "write", group="knowledge")(memory_import)
_tool("vault_push", "write", group="team")(vault_push)
_tool("session_push", "write", group="sessions")(session_push)
_tool("session_pull", "write", group="sessions")(session_pull)
_tool("session_name", "write", group="sessions")(session_name)
_tool("audit_share", "write", group="governance")(audit_share)
_tool("spec_emit", "write", group="pipeline")(spec_emit)
_tool("spec_amend", "write", group="pipeline")(spec_amend)
_tool("spec_check", "write")(spec_check)
_tool("init", "write")(init)
_tool("reconfigure", "write")(reconfigure)
_tool("config_set", "write", group="setup")(config_set)
_tool("export_stack", "write", group="team")(export_stack)
_tool("stacks_install", "write", group="team")(stacks_install)
# M-4/R5 (0.0.16) — APPENDED, not slotted beside `apply_proposal` where it belongs by domain: the
# registry snapshot pins tool order and its rule is that a new tool keeps every existing position.
_tool("consolidate", "write", group="knowledge")(consolidate)      # submit an agent-DRAFTED summary (human-gated)
# CM.S5 (0.0.21 stage 11) — APPENDED to the tail of the write block rather than slotted
# beside `audit_share`, which is where it belongs by domain. The registry snapshot
# (`test_pre_simp_tool_registry_parity`) is append-only on purpose: slotting it by domain
# moves every position after it, and that ordering is a public surface.
_tool("events_share", "write", group="team")(events_share)    # publish the typed stream (human-gated)
# WT.S3 (0.0.23 E3) — the gated, destructive half of the worktree surface. APPENDED (same rule).
_tool("worktree_clean", "write", group="sessions")(worktree_clean)    # remove merged/vanished worktrees (gated)
_tool("worktree_remove", "write", group="sessions")(worktree_remove)  # remove ONE worktree (gated)
# 0.0.27 P46 — committing an explainer page INTO the repo (gated, P2). APPENDED (same rule).
from .tools_explain import explain_commit  # noqa: E402
_tool("explain_commit", "write", group="pipeline")(explain_commit)    # a page into the repo (gated)
# 0.0.27 P21 (ID-MERGE-GATED) — the gated merge. APPENDED (same rule).
_tool("worktree_merge", "write", group="sessions")(worktree_merge)    # merge ONE worktree's branch (gated)
# 0.0.27 G3-EVIDENCE — committing a run's ledger + gate evidence for the PR check (gated, P2).
# APPENDED (same rule).
from .tools_evidence import evidence_commit  # noqa: E402
_tool("evidence_commit", "write", group="sessions")(evidence_commit)  # a run record into the repo (gated)
# 0.0.30 D21 (H1) — `vault_pull` MOVED from the read block: with a `dest` it writes a path the
# caller chose, and a write is a write. APPENDED (same rule).
_tool("vault_pull", "write", group="team")(vault_pull)            # an artifact out to a dest (gated)
