"""0.0.30 lane B round 4 (D21 M2) — every file-writing call site in `src/mokata`, CLASSED by where its
destination comes from. Replaces round 3's `_manifest_writers`, which matched manifest NAMES and so
found only the writers that announced themselves (the verifier's five planted shapes: a `_save`
helper, `Path.write_text`, `shutil.copy`, a `listdir` loop, a `%`-built name — it saw one).

The SITES are not enumerated here. They come from SI.6's `_durable_write_sites` (the writer register
that already walks every write primitive in `src/`), filtered to the FILE writes D21 names: `open`
w/a/x, `write_text`/`write_bytes`, `os.replace`/`os.rename`, `shutil` copy/move, the atomic helpers.
This file only CLASSES them:

  DOOR         the one manifest writer, `human_acts.write_manifest`;
  HELPER       the one caller-path writer, `human_acts.write_caller_path` (round 5, D22): refuse the
               protected folders, refuse an existing name that is another name for a file, write a
               temp and `os.replace` it over the NAME — never through it;
  FIXED-PATH   the destination is built from module constants (mokata's own state files, the
               passphrase file, setup's own wiring) — no caller names it;
  CALLER-PATH  a caller names the destination, so EVERY file write at the site goes through
               `write_caller_path` (round 5: not "calls the refusal somewhere in the function" —
               a check on the name does not guard the inode, and there is no via-a-caller carve-out).

An unclassed site reds; a CALLER-PATH site with any other file write reds; a second door or helper
reds; a stale entry reds. Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import ast
import os
from typing import Dict, List, Optional, Set, Tuple

import test_si_6_writegate_side_doors as SI6

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "mokata")
HELPER_FN = "write_caller_path"
FILE_LABELS = ("atomic_write_text", "atomic_write_bytes", "open(", "write_text", "write_bytes",
               "shutil.copy", "shutil.copy2", "shutil.copytree", "shutil.move", "os.rename",
               "os.replace", "shutil.copyfile", "shutil.copyfileobj", "os.link", "os.symlink",
               "hardlink_to", "symlink_to", "tempfile.NamedTemporaryFile", "os.open(w)", HELPER_FN)
DOOR, HELPER, FIXED, CALLER = "DOOR", "HELPER", "FIXED-PATH", "CALLER-PATH"

Site = Tuple[str, str]

_STATE = "mokata's own state file under .mokata/, path from module constants"
_LOCK = "os.open O_EXCL: the cache's own lock file under .mokata/temp_local/ (a module constant)"
_MARK = "os.open O_EXCL: a once-only notice marker under mokata's own state dir (a module constant)"

#: (file, qualname) -> (class, why).
CLASSES: Dict[Site, tuple] = {
    ("human_acts.py", "write_manifest"): (DOOR, "THE manifest door (trusted keys, R-MAN atomic)"),
    ("human_acts.py", "write_caller_path"): (HELPER, "THE caller-path writer (D22)"),
    ("git_parse.py", "_write"): (FIXED, "the parse door's sanitised git config: a content-hash name in a "
                                         "private mkdtemp directory the module makes; no caller names it"),
    # ---- CALLER-PATH: the destination is a caller's argument
    ("vault.py", "vault_pull"): (CALLER, "`dest` (MCP vault_pull / CLI vault pull)"),
    ("memory/share.py", "export_memory"): (CALLER, "`dest` (memory export --file); own=backups"),
    ("share.py", "export_manifest"): (CALLER, "`dest` (mokata export --file); own=mokata-stack.json"),
    ("docsync.py", "reconcile_doc.commit"): (CALLER, "the doc path the caller names"),
    ("cli_commands/skills.py", "_skill_author.commit"): (CALLER, "`--out`; own=skills"),
    ("cli_commands/knowledge.py", "cmd_ci_check"): (CALLER, "--comment-file / --evidence-file"),
    ("harness_cert.py", "record_result"): (CALLER, "the matrix path scripts/harness_cert.py is given"),
    ("mcp/tools_explain.py", "_commit_fn.commit"): (CALLER, "explain_commit's `dest`"),
    ("plans.py", "export_plan"): (CALLER, "`plan export --to`"),
    ("plans.py", "write_plan_file"): (CALLER, "round 6 (D23 M-2): the plans dir — caller-steerable, so "
                                             "not a fixed path; own=temp_local"),
    # ---- FIXED-PATH
    ("explain/safedir.py", "SafeDir.write"): (
        FIXED, "a dir-fd write into an `open_chain` whose first part is `.mokata` (the explainer "
               "store, run records) — pinned by TheChainsAreFixed; explain_commit no longer uses it"),
    ("agent_skills.py", "copy_skill_references"): (FIXED, "setup's own skills dir for a harness target"),
    ("agent_skills.py", "install_domain_skills"): (FIXED, "setup's own skills dir for a harness target"),
    ("agent_skills.py", "install_shared_layers"): (FIXED, "setup's own skills dir for a harness target "
                                                              "(0.0.31 SX-5: skills/_shared/)"),
    # ---- round 5 (lane C's finding): raw `os.open` with a write flag. Every one below creates with
    # O_CREAT|O_EXCL (refuses an existing name — a link included) or opens mokata's own lock file.
    ("atomicfile.py", "_exclusive_temp.create"): (FIXED, "os.open O_EXCL: the atomic helper's own temp "
                                                         "beside the file it replaces"),
    ("briefing_cache.py", "_acquire"): (FIXED, _LOCK),
    ("knowledge/structure_cache.py", "_acquire"): (FIXED, _LOCK),
    ("memory/graph_anchors.py", "_acquire"): (FIXED, _LOCK),
    ("knowledge/crg_build.py", "_acquire"): (FIXED, _LOCK),
    ("merge_lock.py", "IndexLock.acquire"): (FIXED, "os.open O_EXCL: git's index.lock beside the index"),
    ("oslock.py", "_open"): (FIXED, "os.open O_RDWR|O_CREAT: the advisory lock sidecar of a store whose "
                                    "path is mokata's own"),
    ("deprecation.py", "warn_deprecated"): (FIXED, _MARK),
    ("deprecation.py", "warn_removed"): (FIXED, _MARK),
    ("gate_hook.py", "notice_once"): (FIXED, _MARK),
    ("govern/graph_required.py", "fire_upgrade_notice_once"): (FIXED, _MARK),
    ("knowledge/graph_adopt.py", "disclose_first_use"): (FIXED, _MARK),
    ("notify.py", "claim_first_notice"): (FIXED, _MARK),
    ("winacl.py", "_probe"): (FIXED, "os.open O_EXCL: a random probe file in the folder being made "
                                     "private, removed at once"),
    ("winacl.py", "create_private_file"): (FIXED, "os.open O_EXCL: the owner-only file creator; every "
                                                  "caller is a FIXED-PATH store (passphrase record, "
                                                  "SafeDir private stores, atomic temp)"),
    ("ide/tableview.py", "spool_revision"): (FIXED, "round 5 label (NamedTemporaryFile): a side file "
                                                   "in the TemporaryDirectory diff_files made"),
    ("winacl.py", "_staged_create"): (FIXED, "round 5 label (os.link): links a file it just made into "
                                             "a NEW name (`link` refuses an existing one) for the "
                                             "private-file creator"),
    # ---- FIXED-PATH
    ("claims.py", "drive_cli"): (FIXED, "a scratch repo copy under the OS temp dir (developer/test probe)"),
    ("claims.py", "fresh_copy"): (FIXED, "a scratch repo copy under the OS temp dir (developer/test probe)"),
    ("claims.py", "apply"): (FIXED, "0.0.30 A: the claims.BLOCK_HOMES files under the root given (a developer door)"),
    ("_updater.py", "write_result"): (FIXED, "update.result_path(home) carried in the job record"),
    ("swallow.py", "_flush"): (FIXED, "os.open O_EXCL: a new count file under <user cache>/mokata/"
                                      "swallowed/ (module constants over the user cache base)"),
    ("route_ledger.py", "_mark_failure"): (FIXED, "0.0.32 G1: os.open O_EXCL: an empty mark under <user "
                                                  "cache>/mokata/route-failures/<hashed repo root>/ "
                                                  "(module constants over the user cache base)"),
    ("agent_skills.py", "write_skill_files"): (FIXED, "setup's own skills dir for a harness target"),
    ("catalog.py", "write.put"): (FIXED, "0.0.31 H3: the maintainer `--write` regenerates the GENERATED files under the checkout given — names from module constants and the catalog's own units, none from a caller"),
    ("atomicfile.py", "_replace"): (FIXED, "the atomic helper's own rename of its temp file"),
    ("branch_protection.py", "ProtectionCache.store"): (FIXED, _STATE),
    ("briefing_cache.py", "derived"): (FIXED, _STATE),
    ("briefing_cache.py", "store"): (FIXED, _STATE),
    ("briefing_cache.py", "store_resume"): (FIXED, _STATE),
    ("committed_specs.py", "write_committed"): (FIXED, "the run's committed spec, path from run id"),
    ("extras_install.py", "record_extra_decline"): (FIXED, "a user-home preference file"),
    ("flush_liveness.py", "store_state"): (FIXED, _STATE),
    ("govern/cache.py", "_record_observation"): (FIXED, _STATE),
    ("govern/calibration.py", "save_cursor"): (FIXED, _STATE),
    ("govern/evidence.py", "record_evidence"): (FIXED, "evidence_root_for_state + run id"),
    ("govern/ledger.py", "AuditLedger._write_counter"): (FIXED, "the ledger's own counter file"),
    ("govern/ledger.py", "AuditLedger.record"): (FIXED, "the ledger's own file"),
    ("govern/lifecycle.py", "_remove"): (FIXED, "reset moves mokata's own listed files to backup"),
    ("govern/secret_ignore.py", "_gated_write._commit"): (FIXED, "the repo's secret-ignore file"),
    ("governance_view.py", "write_governance_dashboard"): (FIXED, _STATE),
    ("harness_merge.py", "_write_command_file"): (FIXED, "setup's own command files"),
    ("harness_setup.py", "_write_json"): (FIXED, "setup's own wiring (settings / .mcp.json)"),
    ("human_acts.py", "_write"): (FIXED, "the approval passphrase file under the config home"),
    ("ide/bus.py", "write_bridge"): (FIXED, _STATE),
    ("ide/handoff.py", "_spawn"): (FIXED, "the handoff log under the IDE state dir"),
    ("ide/handoff.py", "_write"): (FIXED, "the handoff record under the IDE state dir"),
    ("ide/search.py", "_write_index"): (FIXED, _STATE),
    ("ide/serving.py", "_write_record"): (FIXED, _STATE),
    ("ide/pairing.py", "write_pair_page"): (FIXED, "0.0.30 F1: the pairing page, a random name in a "
                                                  "fresh mkdtemp — no caller names it"),
    ("ide/snapshots.py", "_append"): (FIXED, _STATE),
    ("ide/snapshots.py", "_maybe_prune"): (FIXED, _STATE),
    ("ide/snapshots.py", "_write_object"): (FIXED, _STATE),
    ("ide/snapshots.py", "capture_before_first_write"): (FIXED, "the snapshot store; `path` is the "
                                                                "SOURCE being snapshotted"),
    ("ide/statedir.py", "note_repo"): (FIXED, "the IDE state dir"),
    ("ide/launch.py", "_fault_log"): (FIXED, "the server's stderr log under the IDE state dir"),
    ("ide/trust.py", "_write"): (FIXED, _STATE),
    ("ide/workspace.py", "save"): (FIXED, _STATE),
    ("ide/layout.py", "save"): (FIXED, _STATE),
    ("init.py", "InitPlan.write_files"): (FIXED, "the constitution and .gitignore (its manifest "
                                                 "write is the door)"),
    ("injection_ledger.py", "record_injected"): (FIXED, _STATE),
    ("knowledge/anchor_fingerprints.py", "_write_record"): (FIXED, _STATE),
    ("knowledge/ast_backend.py", "AstBackend._save_cache"): (FIXED, _STATE),
    ("knowledge/crg_build.py", "_spawn_worker"): (FIXED, "the build log"),
    ("knowledge/crg_build.py", "_write_json"): (FIXED, "the build's own lock/last/update files"),
    ("knowledge/crg_build.py", "swap_in"): (FIXED, "the graph db swap"),
    ("knowledge/freshness.py", "drain_dirty"): (FIXED, _STATE),
    ("knowledge/freshness.py", "mark_dirty"): (FIXED, _STATE),
    ("knowledge/structure_cache.py", "store"): (FIXED, _STATE),
    ("knowledge/user_prefs.py", "record_graph_decline"): (FIXED, "a user-home preference file"),
    ("memory/graph_anchors.py", "CachedGraphScorer.request_warm"): (FIXED, _STATE),
    ("memory/graph_anchors.py", "_take_wanted"): (FIXED, _STATE),
    ("memory/graph_anchors.py", "_write_cache"): (FIXED, _STATE),
    ("merge_run.py", "_checkout"): (FIXED, "the merged commit's own tree, under a human-approved "
                                            "merge — no caller argument names a path"),
    ("merge_lock.py", "IndexLock.commit_index"): (FIXED, "git's index file"),
    ("notify.py", "_debounced"): (FIXED, _STATE),
    ("plugin_cache.py", "record_plugin_root"): (FIXED, "a user-home cache file"),
    ("plugin_runtime.py", "_write"): (FIXED, "the plugin data dir's status files"),
    ("progress_events.py", "ProgressLog.append_event"): (FIXED, _STATE),
    ("session_index.py", "_write_file"): (FIXED, _STATE),
    ("session_transport.py", "_FileTransport.write_bundle"): (FIXED, "the transport dir + a safe tag"),
    ("state.py", "StateStore._atomic_write"): (FIXED, _STATE),
    # 0.0.30 C (merge of B round 4): THE state door. `StateStore.update` writes the store's own
    # `<key>.json`; `rmw_json` writes the path its four callers build from their own constants
    # (team publish marks, flush liveness, session index, reset tombstone) — no caller-named
    # destination reaches either, so both are FIXED. flush_liveness.update_state,
    # lifecycle._write_tombstone, ide/workspace.load and team_events.save_mark now write THROUGH
    # them, so their own rows moved here.
    ("atomicfile.py", "_exclusive_copy"): (FIXED, "the SET_ASIDE copy: `<live path>.corrupt-<ms>-<pid>-<n>` "
        "beside the live state file, O_EXCL (merge of B round 5: `os.open(w)` is now a label)"),
    ("atomicfile.py", "copy_aside"): (FIXED, "the aside of a symlinked state file, a link beside it"),
    ("state.py", "_note_sidecar"): (FIXED, "the `.<key>.json.unreadable` note beside a state file"),
    ("state.py", "StateStore.update"): (FIXED, "THE state door: the store's own <key>.json"),
    ("state.py", "rmw_json"): (FIXED, "THE state door: paths its callers build from their constants"),
    ("team.py", "_join_vault._commit"): (FIXED, _STATE),
    ("team_health.py", "store"): (FIXED, _STATE),
    ("team_journal.py", "TeamJournal._append_all"): (FIXED, _STATE),
    ("team_journal.py", "TeamJournal.compact"): (FIXED, _STATE),
    ("update.py", "launch_detached"): (FIXED, "the update job file under the user home"),
    ("vault.py", "_save_index"): (FIXED, _STATE),
    ("vault.py", "commit_push"): (FIXED, "the vault's own artifact path from a safe name"),
    ("visibility.py", "capture_session_snapshot"): (FIXED, _STATE),
    ("worktree_manage.py", "_write_seen"): (FIXED, _STATE),
    ("worktree_setup.py", "_append_lines"): (FIXED, "the worktree include / .gitignore files"),
    ("worktree_setup.py", "strip_rows"): (FIXED, "the worktree include file"),
}


def file_write_sites(root: Optional[str] = None) -> Set[Site]:
    """Every site SI.6 finds that writes a FILE (not a db row, not a delete)."""
    return {k for k, labels in SI6._durable_write_sites(root).items()
            if any(lab.startswith(FILE_LABELS) for lab in labels)}


def _writes_through_helper(labels: List[str]) -> bool:
    """Is EVERY file write at a CALLER-PATH site a call of `write_caller_path`? (round 5, D22 L5)"""
    files = [lab for lab in labels if lab.startswith(FILE_LABELS)]
    return bool(files) and all(lab.startswith(HELPER_FN + "@") for lab in files)


def file_write_labels(root: Optional[str] = None) -> Dict[Site, List[str]]:
    return {k: labels for k, labels in SI6._durable_write_sites(root).items()
            if any(lab.startswith(FILE_LABELS) for lab in labels)}


def problems(root: Optional[str] = None, classes: Optional[Dict[Site, tuple]] = None) -> List[str]:
    """Everything wrong with the classification of `root` (default `src/mokata`), as sentences."""
    root = root or SRC
    classes = CLASSES if classes is None else classes
    labels = file_write_labels(None if root == SRC else root)
    sites = set(labels)
    out = [f"UNCLASSED {r}:{q} — class it DOOR / FIXED-PATH / CALLER-PATH"
           for r, q in sorted(sites - set(classes))]
    out += [f"STALE {r}:{q} — no longer a file write" for r, q in sorted(set(classes) - sites)]
    doors = {s for s, c in classes.items() if c[0] == DOOR}
    if doors - {("human_acts.py", "write_manifest")}:
        out.append(f"SECOND DOOR {sorted(doors)} — the manifest has one writer")
    helpers = {s for s, c in classes.items() if c[0] == HELPER}
    if helpers - {("human_acts.py", HELPER_FN)}:
        out.append(f"SECOND HELPER {sorted(helpers)} — a caller's path has one writer")
    for site in sorted(sites & set(classes)):
        if classes[site][0] == CALLER and not _writes_through_helper(labels[site]):
            out.append(f"UNGUARDED {site[0]}:{site[1]} — a caller-named path is written only "
                       f"through {HELPER_FN} ({', '.join(labels[site])})")
    return out


if __name__ == "__main__":
    for line in problems():
        print(line)
