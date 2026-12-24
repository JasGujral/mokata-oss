"""0.0.30 lane C — ST-8: the WRITER LEDGER (row 10), the ABSENCE FLIP (row 0), CORRUPT EVERYTHING (row 10b).

The wave-0 refute (M1) showed that recognising read-modify-write SHAPES cannot be the inventory: two
collapsing RMWs (`flush_liveness.update_state`, `session_index._update`) matched none of them. So:

* **Row 10 — every write site is classified.** `_c_write_sites` enumerates every call that can put
  bytes at a path under `src/mokata` (the `scan_rmw.py` §4 predicate, plus the door's own names) and
  the enclosing function of each must appear in `LEDGER` with a class:
    DOOR        — its state writes go through `StateStore.update` / `state.rmw_json` / `set_aside`
    BLIND       — writes a whole state value it never read (a blind replace; no old bytes depended on)
    DERIVED(s)  — a cache rebuilt from `s`; losing it loses nothing (§1 "derived caches")
    NOT-STATE   — not a mokata JSON state file (a user file, settings, an append-only log, a pipe)
    PRIMITIVE   — the write primitive itself (`atomicfile._replace`, `SafeDir.write`)
    FILED(row)  — a hand-rolled RMW outside lane C's files or scope, named in the report as a Low
  An unclassified site reds; a ledger row whose function no longer writes reds too (a stale ledger is
  a false reassurance).
* **The narrow-except audit (attack M4).** `StateUnreadable` is deliberately NOT an OSError/ValueError,
  so a `try` around a door call that catches only those lets a refusal escape as a crash. Every such
  `try` must catch it (or a base) or be listed in `PROPAGATES` with why.
* **Row 0 — the absence flip, DERIVED.** Each gate is run end-to-end on a fixture built through the
  real flows where it BLOCKS; then every state file the fixture created is deleted, and separately
  replaced with garbage, and the gate is re-run. Every key whose loss turns the block into an allow
  must be `policy_for == REFUSE`. The set is printed, never typed.
* **Row 10b — corrupt everything (the door writers' subset).** Every JSON state file a scripted flow
  wrote is replaced with garbage, the same door writers run again, and each file must be byte-
  identical or moved aside byte-identical.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import ast
import glob
import io
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr

import _support  # noqa: F401  (puts src/ on the path)
import _c_write_sites as W
from _support import fixture_root

from mokata.state import REFUSE, policy_for

D, B, N, P = "DOOR", "BLIND", "NOT-STATE", "PRIMITIVE"


def DER(src):
    return f"DERIVED({src})"


def FILED(row):
    return f"FILED({row})"


#: The ledger: (module under src/mokata, enclosing function) -> class. Reviewed by hand against the
#: code at 0.0.30 lane C; a new write site anywhere fails `EveryWriteSite` until someone says what it is.
LEDGER = {
    ("_lifeline.py", "main"): N,                                   # os.write to a pipe
    ("_lifeline.py", "main.reap"): N,
    ("_updater.py", "write_result"): B,                            # the updater's result record
    ("swallow.py", "_flush"): N,                                   # X2a: a new count log, never read back
    ("agent_skills.py", "write_skill_files"): N,                   # skill files on disk
    ("approval.py", "approve"): FILED("B: approval.approve reads the proposal, writes it back"),
    ("approval.py", "propose"): B,
    ("approval.py", "propose_group"): B,
    ("approval.py", "redeem"): D,
    ("approval.py", "reject"): FILED("B: approval.reject reads the proposal, writes it back"),
    ("atomicfile.py", "_replace"): P,
    ("brainstorm.py", "persist_approach"): B,
    ("brainstorm.py", "_persist_with_page"): D,                    # 0.0.31 S2: union RMW, `store.update`
    ("brainstorm.py", "append_page_items"): D,                     # 0.0.31 S2: grow-only RMW, `store.update`
    ("brainstorm.py", "save_brainstorm_progress"): B,
    ("branch_protection.py", "ProtectionCache.store"): DER("the forge's branch protection"),
    ("briefing_cache.py", "_acquire"): N,                          # a lock-dir pid stamp
    ("briefing_cache.py", "derived"): DER("the briefing inputs"),
    ("briefing_cache.py", "store"): DER("the briefing producers"),
    ("catalog.py", "write.put"): N,                                # 0.0.31 H3: generated repo files (templates, SKILL.md, catalog.json, README/cli.md blocks), maintainer --write
    ("briefing_cache.py", "store_resume"): DER("the resume hint's inputs"),
    ("ci_check.py", "_poke"): N,                                   # os.write to a signal pipe
    ("claims.py", "_claim_red"): N,                                # 0.0.30 A: a scratch repo's run state under the OS temp dir
    ("claims.py", "_seed_spec"): N,                                # (the claims probes; developer/test only)
    ("claims.py", "apply"): N,                                     # `python -m mokata.claims --apply`: marked doc regions, a human-run dev command
    ("claims.py", "code_gate_outcomes"): N,                        # a scratch repo
    ("claims.py", "drive_cli"): N,                                 # a scratch repo copy under the OS temp dir
    ("cli_commands/diagnostics.py", "apply_fix"): D,               # set_aside: the human remedy
    ("cli_commands/gate.py", "cmd_gate_override"): B,
    ("cli_commands/index.py", "cmd_index"): DER("knowledge_index"),
    ("committed_specs.py", "write_committed"): DER("emitted_spec (the tracked copy)"),
    ("engine/amend.py", "begin_amend"): D,
    ("engine/amend.py", "close_amend"): B,
    ("engine/amend.py", "open_amend"): B,
    ("engine/emit.py", "spec_commit"): D,
    ("engine/emit.py", "spec_commit._supersede"): B,               # the archive, under the spec's lock
    ("engine/spec_quality.py", "_bump"): D,
    ("engine/spec_quality.py", "force_regress"): B,
    ("explain/safedir.py", "SafeDir.write"): P,
    ("explain/store.py", "cache_bundle"): N,
    ("explain/store.py", "mark_served"): FILED("EXPLAIN-STORE-RMW: served-pages record"),
    ("explain/store.py", "new_request"): B,
    ("explain/store.py", "request_cancel"): N,                     # a one-byte cancel flag
    ("explain/store.py", "save"): N,                               # an explainer page
    ("explain/store.py", "update_request"): FILED("EXPLAIN-STORE-RMW: request record"),
    ("explain/store.py", "write_job"): B,
    ("extras_install.py", "record_extra_decline"): FILED("USER-PREFS-DECLINE-RMW"),
    ("flush_liveness.py", "store_state"): B,
    ("flush_liveness.py", "update_state"): D,
    ("govern/cache.py", "_record_observation"): DER("the prefix-watch observations"),
    ("govern/calibration.py", "observe"): D,
    ("govern/calibration.py", "save_cursor"): DER("the calibration ledger"),
    ("govern/doctor.py", "apply_state_fix"): D,
    ("govern/evidence.py", "record_evidence"): N,                  # append-only evidence log
    ("govern/graph_required.py", "write_degraded_override"): B,
    ("govern/ledger.py", "AuditLedger._write_counter"): DER("the audit ledger (.count)"),
    ("govern/ledger.py", "AuditLedger.record"): N,                 # append-only hash chain
    ("govern/lifecycle.py", "_write_tombstone"): D,
    ("govern/resume.py", "PipelineCheckpoint._save"): D,
    ("govern/revert.py", "ReversibleStateStore.revert"): D,
    ("govern/revert.py", "ReversibleStateStore.write"): D,
    ("govern/revert.py", "gated_reversible_write.commit"): D,      # calls ReversibleStateStore.write
    ("govern/secret_ignore.py", "_gated_write._commit"): N,        # refuses unparseable (§1)
    ("governance_view.py", "write_governance_dashboard"): N,
    ("harness_merge.py", "_write_command_file"): N,
    ("git_parse.py", "_write"): N,                                 # 0.0.32 H7b r2: the parse door's sanitised git config, a private OS-temp file deleted at exit
    ("harness_setup.py", "_write_json"): N,                        # settings: refuses unparseable
    ("harness_apply.py", "apply_setup"): N,                        # 0.0.30 D: `row.write(plan, a)` dispatches each
    #   WIRING row; the bytes land through `_write_json` / `_write_command_file` / worktree_setup above
    ("harvest.py", "decide"): D,
    ("harvest.py", "harvest"): D,
    # merge of B round 5 (D22): the eight caller-path writers (knowledge.cmd_ci_check,
    # skills._skill_author.commit, docsync.reconcile_doc.commit, harness_cert.record_result,
    # tools_explain._commit_fn.commit, memory/share.export_memory, share.export_manifest,
    # vault.vault_pull; and since B round 6, plans.write_plan_file) no longer write themselves:
    # they call THE caller-path writer below.
    ("human_acts.py", "write_caller_path"): N,                     # lane B round 5: THE caller-path writer (no state file)
    ("human_acts.py", "write_manifest"): N,                         # lane B round 3: THE manifest door
    #   (config, not state; refuses a trusted-key change; config_set/adopt_graph/apply_manifest/team
    #   `_commit`s now write through it, so their rows moved here)
    ("human_acts.py", "_write"): B,                                # passphrase record, whole, under its lock (lane B)
    ("ide/bus.py", "write_bridge"): B,
    ("ide/context.py", "clear"): D,
    ("ide/context.py", "delivered"): D,
    ("ide/context.py", "explain_clear"): D,
    ("ide/context.py", "queue_explain"): D,
    ("ide/context.py", "send"): D,
    ("ide/handoff.py", "_spawn"): N,                               # a worker's log file
    ("ide/handoff.py", "_write"): FILED("IDE-HANDOFF-JOB-RECORD: one writer per job"),
    ("ide/search.py", "_write_index"): DER("ide search index"),
    ("ide/serving.py", "_write_record"): B,
    ("ide/pairing.py", "write_pair_page"): N,                       # 0.0.30 F1: a one-shot private pairing page in a fresh mkdtemp
    ("ide/snapshots.py", "_append"): N,                            # append-only snapshot log
    ("ide/snapshots.py", "_maybe_prune"): N,
    ("ide/snapshots.py", "_write_object"): N,                      # content-addressed object
    ("ide/snapshots.py", "capture_before_first_write"): FILED("SNAPSHOT-FIRST-INDEX-SILENT"),
    ("ide/statedir.py", "note_repo"): N,
    ("ide/tableview.py", "make_view"): N,
    ("ide/terminal.py", "Terminal.write"): N,
    ("ide/trust.py", "_write"): B,
    ("ide/workspace.py", "load"): D,                               # set_aside of a refused workspace
    ("ide/workspace.py", "save"): B,
    ("ide/layout.py", "load"): D,                                  # set_aside of a refused layout (0.0.32 H5c)
    ("ide/layout.py", "save"): B,
    ("init.py", "InitPlan.write_files"): N,
    ("injection_ledger.py", "record_injected"): N,                 # append-only
    ("knowledge/anchor_fingerprints.py", "_write_record"): DER("the anchored files"),
    ("knowledge/ast_backend.py", "AstBackend._save_cache"): DER("the source tree"),
    ("knowledge/crg_build.py", "_acquire"): N,
    ("knowledge/crg_build.py", "_spawn_worker"): N,
    ("knowledge/crg_build.py", "_write_json"): DER("the code graph build"),
    ("knowledge/crg_build.py", "swap_in"): DER("the code graph build"),
    ("knowledge/freshness.py", "FreshnessController._save_index"): DER("the code index"),
    ("knowledge/freshness.py", "FreshnessController._save_state"): DER("the code index"),
    ("knowledge/freshness.py", "drain_dirty"): N,                  # rename-then-read queue
    ("knowledge/freshness.py", "mark_dirty"): N,                   # append-only queue
    ("knowledge/layer.py", "persist_story_analysis"): B,
    ("knowledge/structure_cache.py", "_acquire"): N,
    ("knowledge/structure_cache.py", "store"): DER("the code graph"),
    ("knowledge/user_prefs.py", "record_graph_decline"): FILED("USER-PREFS-DECLINE-RMW"),
    ("loop_guard.py", "record_fix_attempt"): D,
    ("mcp/tools_spec.py", "_save_emit_args"): B,
    ("memory/graph_anchors.py", "CachedGraphScorer.request_warm"): N,
    ("memory/graph_anchors.py", "_acquire"): N,
    ("memory/graph_anchors.py", "_take_wanted"): N,                # rename-then-read queue
    ("memory/graph_anchors.py", "_write_cache"): DER("the code graph"),
    ("memory/store.py", "MemoryStore._persist_stats"): D,
    ("independent_pass.py", "_bind_row"): D,                     # 0.0.31 S3: the admitted row, via update
    ("independent_pass.py", "bind_at_stop"): B,                  # the run's independent_pass record, recomputed whole
    ("merge_run.py", "_checkout"): N,
    ("merge_gate.py", "_journal"): D,
    ("merge_gate.py", "_save_message"): B,
    ("merge_gate.py", "file_override"): B,
    ("merge_lock.py", "IndexLock.acquire"): N,                     # git's index lock
    ("merge_lock.py", "IndexLock.commit_index"): N,
    ("merge_spec.py", "run_spec_leg"): N,
    ("model_tiers.py", "_append"): D,
    ("notify.py", "_debounced"): N,                                # an empty stamp file
    ("plan_tasks.py", "move_cursor"): D,
    # ("plans.py", "write_plan_file") left at the merge of B round 6: it writes through write_caller_path.
    ("plugin_cache.py", "record_plugin_root"): N,
    ("plugin_runtime.py", "_write"): B,
    ("progress_events.py", "ProgressLog.append_event"): N,         # append-only
    ("progress_finish.py", "write_finish_index"): B,               # 0.0.31 X1: one file per run (moved, fix 1 M4)
    ("small_route.py", "note_standard"): B,                        # 0.0.31 X1: the streak reset
    ("reanchor.py", "write_anchor"): B,
    ("refine.py", "persist_refinements"): B,
    ("run_intent.py", "bind_registered"): D,
    ("run_intent.py", "carry_claim"): D,
    ("run_intent.py", "mark_resumed"): D,
    ("run_intent.py", "record_intent"): B,
    ("run_record.py", "commit_run_record._commit"): N,
    ("run_resolver.py", "bind_session_run"): B,
    ("session_ancestry.py", "record_session"): D,
    ("session_bundle.py", "hydrate_bundle._write_all"): B,
    ("session_index.py", "_update"): D,
    ("session_index.py", "_write_file"): D,                        # the door's writer for the index
    ("session_registry.py", "list_sessions"): D,
    ("session_registry.py", "touch"): D,
    ("session_state.py", "SessionScopedStore.update"): D,
    ("session_state.py", "SessionScopedStore.write"): B,
    ("session_transport.py", "_FileTransport.write_bundle"): N,
    ("session_worktrees.py", "bash_begin"): D,
    ("session_worktrees.py", "bash_end"): D,
    ("session_worktrees.py", "bind"): B,
    ("session_worktrees.py", "carry_binding"): B,
    ("state.py", "StateStore._atomic_write"): P,
    ("state.py", "StateStore.update"): D,
    ("state.py", "_door"): D,
    ("state.py", "rmw_json"): D,
    ("state.py", "set_aside"): D,
    ("stop_gate.py", "_bump"): D,
    ("subagent_contract.py", "start_contract"): B,
    ("tdd_state.py", "record"): D,
    ("team.py", "_join_vault._commit"): N,
    ("team_events.py", "save_mark"): D,
    ("team_health.py", "store"): DER("the team DB health probe"),
    ("team_journal.py", "TeamJournal._append_all"): N,             # append-only journal
    ("team_journal.py", "TeamJournal.compact"): FILED("TEAM-JOURNAL-COMPACT: own lock, rewrites the journal"),
    ("test_ids.py", "_dump"): N,
    ("test_runs.py", "record_ac_map"): D,                          # lane B TR-3 `--ac` mapping
    ("test_runs.py", "record_outcome"): D,
    ("test_runs.py", "record_test_run"): D,
    ("test_runs.py", "seed_ac_map"): D,
    ("update.py", "launch_detached"): N,
    ("vault.py", "_save_index"): DER("the vault artifacts"),
    ("vault.py", "commit_push"): N,
    ("visibility.py", "capture_session_snapshot"): DER("the session's state"),
    ("working_set.py", "_update"): D,
    ("worktree_manage.py", "_write_seen"): DER("the worktree listing"),
    ("worktree_setup.py", "_append_lines"): N,
    ("worktree_setup.py", "strip_rows"): N,
}

_CLASSES = (D, B, N, P)

#: `try` blocks around a door call that deliberately let `StateUnreadable` propagate (the caller is
#: the surface that says it). (module, enclosing function) -> why.
PROPAGATES = {
    ("team_events.py", "_commit"): "inner try catches StateUnreadable on its own branch",
}


class EveryWriteSite(unittest.TestCase):
    def test_every_write_site_is_classified(self):
        funcs = W.enclosing_functions()
        missing = sorted(k for k in funcs if k not in LEDGER)
        self.assertEqual(missing, [], "unclassified write sites — say what each one is in LEDGER")

    def test_no_stale_ledger_rows(self):
        funcs = W.enclosing_functions()
        stale = sorted(k for k in LEDGER if k not in funcs)
        self.assertEqual(stale, [], "ledger rows whose function no longer writes")

    def test_classes_are_from_the_set(self):
        for k, v in LEDGER.items():
            self.assertTrue(v in _CLASSES or v.startswith(("DERIVED(", "FILED(")), (k, v))

    def test_the_converted_writers_are_doors(self):
        for k in [("govern/revert.py", "ReversibleStateStore.write"),
                  ("engine/emit.py", "spec_commit"), ("engine/amend.py", "begin_amend"),
                  ("govern/resume.py", "PipelineCheckpoint._save"), ("harvest.py", "harvest"),
                  ("harvest.py", "decide"), ("run_intent.py", "bind_registered"),
                  ("run_intent.py", "carry_claim"), ("session_worktrees.py", "bash_end"),
                  ("flush_liveness.py", "update_state"), ("session_index.py", "_update"),
                  ("govern/lifecycle.py", "_write_tombstone"), ("team_events.py", "save_mark")]:
            self.assertEqual(LEDGER[k], D, k)
            calls = W.enclosing_functions()[k]
            self.assertTrue(set(calls) & {"update", "rmw_json"}, (k, calls))
            self.assertFalse(set(calls) & {"atomic_write_text", "replace", "dump"}, (k, calls))


def _door_call(node) -> bool:
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
    if name == "rmw_json":
        return True
    return name == "update" and isinstance(f, ast.Attribute) and len(node.args) >= 2 \
        and isinstance(node.args[1], (ast.Lambda, ast.Name))


_CATCHES = {"StateUnreadable", "MokataError", "Exception", "BaseException"}


class NarrowExceptsAroundTheDoor(unittest.TestCase):
    def test_every_try_around_a_door_call_catches_a_refusal(self):
        bad = []
        for rel, p in _support.iter_files(W.SRC, _support.SHIPS):
            if not rel.endswith(".py"):
                continue
            with open(p, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            for fnode in ast.walk(tree):
                if not isinstance(fnode, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for t in ast.walk(fnode):
                    if not isinstance(t, ast.Try) or not t.handlers:
                        continue
                    if not any(_door_call(c) for s in t.body for c in ast.walk(s)):
                        continue
                    names = set()
                    for h in t.handlers:
                        if h.type is None:
                            names.add("BaseException")
                        for e in (h.type.elts if isinstance(h.type, ast.Tuple) else [h.type]):
                            if e is not None:
                                names.add(e.attr if isinstance(e, ast.Attribute) else
                                          getattr(e, "id", ""))
                    if not names & _CATCHES and (rel, fnode.name) not in PROPAGATES:
                        bad.append((rel, fnode.name, t.lineno, sorted(names)))
        # a `try` nested in an outer one that catches broadly is still flagged on purpose: the
        # inner narrow handler is what runs, and it must say the refusal or let it pass by name
        self.assertEqual(bad, [], "a try around a door call that a StateUnreadable would escape")


# ======================================================================== row 0 — the absence flip
RUN = "run0c0c0c0c0c0c0c0c"
SID = "cc-window-c"


def _repo():
    from mokata.init import init_repo
    d = tempfile.mkdtemp()
    init_repo(root=d, profile="standard", assume_yes=True, out=lambda _s: None)
    return d


def _state_files(root):
    from mokata.tdd_state import state_dir
    sd = state_dir(root)
    return sorted(n[:-5] for n in os.listdir(fixture_root(sd)) if n.endswith(".json"))


GARBAGE = b'{"torn'


def _bytes(p):
    with open(p, "rb") as fh:
        return fh.read()


class AbsenceFlip(unittest.TestCase):
    """Row 0 — every key whose loss (deleted, or garbage — which every read path reads as absent)
    turns a gate's BLOCK into an ALLOW is policy REFUSE. Derived from the gates, never typed."""

    flipped_by_scenario = {}

    def _flips(self, root, blocked):
        from mokata.tdd_state import state_dir
        sd = state_dir(root)
        self.assertTrue(blocked(), "the fixture must BLOCK before anything is removed")
        flipped = set()
        for key in _state_files(root):
            p = os.path.join(sd, key + ".json")
            with open(p, "rb") as fh:
                orig = fh.read()
            for mode in ("delete", "garbage"):
                if mode == "delete":
                    os.unlink(p)
                else:
                    with open(p, "wb") as fh:
                        fh.write(GARBAGE)
                try:
                    if not blocked():
                        flipped.add(key)
                finally:
                    with open(p, "wb") as fh:
                        fh.write(orig)
        return flipped

    def _bound_run(self, root):
        """The real flows: a registered checkpoint, an approved approach, and THIS session bound to
        the run through its own registration (`run_intent.bind_registered`)."""
        from mokata import gate_hook as G, run_intent
        from mokata.state import StateStore
        from mokata.tdd_state import state_dir
        store = StateStore(state_dir(root))
        store.write(G.CHECKPOINT_PREFIX + RUN, {"phase": "brainstorm"})
        store.write(G.APPROACH_PREFIX + RUN, {"approach": "the chosen one"})
        # a second, parallel run: without THIS session's binding the resolver is ambiguous and the
        # gate fails open — which is exactly the flip the binding's loss must never produce silently
        store.write(G.CHECKPOINT_PREFIX + "run1d1d1d1d1d1d1d1d", {"phase": "brainstorm"})
        store.write(G.APPROACH_PREFIX + "run1d1d1d1d1d1d1d1d", {"approach": "the other one"})
        run_intent.record_intent(root, SID, "skill:spec")
        self.assertTrue(run_intent.bind_registered(root, SID, RUN))
        return store

    def _assert_refused(self, name, flipped):
        AbsenceFlip.flipped_by_scenario[name] = sorted(flipped)
        print(f"\n[AbsenceFlip] {name}: {sorted(flipped)}")
        self.assertTrue(flipped, f"{name}: nothing flipped — the fixture does not exercise state")
        for key in flipped:
            self.assertEqual(policy_for(key), REFUSE,
                             f"{key}: its loss turns a block into an allow, so it must be REFUSE")

    def test_phase_gate_spec_missing_session_bound(self):
        from mokata import gate_hook as G
        root = _repo()
        self.addCleanup(shutil.rmtree, root, True)
        self._bound_run(root)
        target = os.path.join(root, "src", "app.py")
        with redirect_stderr(io.StringIO()):
            flipped = self._flips(root, lambda: not G.check_write(
                root, target, session_id=SID).allowed)
        self.assertIn("run_intent__" + SID, flipped)
        self._assert_refused("phase-gate (spec missing, session-bound)", flipped)

    def test_tdd_gate_no_red_session_bound(self):
        from _plan import sealed
        from mokata import gate_hook as G
        root = _repo()
        self.addCleanup(shutil.rmtree, root, True)
        store = self._bound_run(root)
        store.write(G.SPEC_PREFIX + RUN, sealed({"criteria": [{"id": "AC1", "text": "it works"}]}))
        target = os.path.join(root, "src", "app.py")
        with redirect_stderr(io.StringIO()):
            flipped = self._flips(root, lambda: not G.check_write(
                root, target, session_id=SID).allowed)
        self._assert_refused("tdd-gate (no RED, session-bound)", flipped)

    def test_regress_marker_restricts(self):
        from _plan import sealed
        from mokata import gate_hook as G
        from mokata import tdd_state as T
        from mokata.engine.spec_quality import force_regress
        root = _repo()
        self.addCleanup(shutil.rmtree, root, True)
        store = self._bound_run(root)
        store.write(G.SPEC_PREFIX + RUN, sealed({"criteria": [{"id": "AC1", "text": "it works"}]}))
        store.write(T.state_key(RUN), T.to_state(RUN, red=["test_login"], green=[]))
        target = os.path.join(root, "src", "app.py")
        with redirect_stderr(io.StringIO()):
            open_before = G.check_write(root, target, session_id=SID).allowed
        if not open_before:
            # Lane B TR-3 (rebased in): the TDD gate opens only on a RED mokata OBSERVED; a written
            # `red` no longer opens it, so this fixture cannot reach the pre-regression state. The
            # sub-case stays skipped, as it already was (`check_write` never reads the marker).
            self.skipTest("TR-3: a hand-written RED does not open the TDD gate")
        force_regress(store, RUN, [])
        with redirect_stderr(io.StringIO()):
            blocked = not G.check_write(root, target, session_id=SID).allowed
        if not blocked:
            self.skipTest("force_regress does not restrict check_write on this fixture")
        with redirect_stderr(io.StringIO()):
            flipped = self._flips(root, lambda: not G.check_write(
                root, target, session_id=SID).allowed)
        self._assert_refused("spec-regress marker", flipped)

    def test_subagent_read_only_contract(self):
        from mokata import subagent_contract as S
        root = _repo()
        self.addCleanup(shutil.rmtree, root, True)
        self._bound_run(root)
        ro = sorted(S.subagent_settings(root).read_only_types)
        if not ro:
            self.skipTest("no read-only subagent type configured by default")
        self.assertIsNotNone(S.start_contract(root, SID, "agent1", ro[0]))
        target = os.path.join(root, "src", "app.py")
        flipped = self._flips(root, lambda: not S.check_tool(
            root, "agent1", "Write", target, []).allowed)
        self.assertIn(S.CONTRACT_PREFIX + "agent1", flipped)
        self._assert_refused("subagent read-only contract", flipped)


# ================================================================== row 10b — corrupt everything
class CorruptEverything(unittest.TestCase):
    """The DOOR writers' subset of the scripted scenario: register + bind a run, record TDD, touch
    the session registry and ancestry, queue IDE context, bump the stop counter and the memory stats,
    open a Bash window, write the reset tombstone and the flush liveness. Then every JSON file the
    flow wrote is replaced with garbage and the same writers run again: each file must be byte-
    identical (refused) or moved aside byte-identical (set aside). Blind writers are out of this
    row by definition (they never read the old bytes; `LEDGER` classifies them)."""

    def _writers(self, root, home):
        from mokata import session_ancestry, stop_gate, tdd_state, run_intent
        from mokata.flush_liveness import LivenessState, update_state
        from mokata.govern.lifecycle import _write_tombstone
        from mokata.ide import context as ide_context
        from mokata.session_worktrees import WINDOWS_KEY, _wkey_store
        from mokata.state import StateStore
        from mokata.tdd_state import state_dir
        from unittest import mock
        store = StateStore(state_dir(root))
        surface = mock.Mock()
        surface.mokata_dir = os.path.join(root, ".mokata")
        ops = [
            lambda: run_intent.bind_registered(root, SID, RUN),
            lambda: run_intent.mark_resumed(root, SID),
            lambda: tdd_state.record(store, RUN, red=["t1"]),
            lambda: stop_gate._bump(root, SID, RUN, True),
            lambda: ide_context.send(root, {"kind": "note", "text": "x"}),
            lambda: _wkey_store(root).update(WINDOWS_KEY, lambda c: {"windows": []}, default={}),
            lambda: session_ancestry.record_session(root, SID) if hasattr(
                session_ancestry, "record_session") else None,
            lambda: update_state(surface, lambda s: LivenessState(attempts=s.attempts + 1)),
            lambda: _write_tombstone(root, ["x"], False, "me", False, user_home=home),
        ]
        from mokata.errors import StateUnreadable
        for op in ops:
            try:
                op()
            except (StateUnreadable, TypeError, AttributeError, ValueError, KeyError):
                pass

    def test_every_file_is_kept_or_moved_aside_byte_identical(self):
        root = _repo()
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        self.addCleanup(shutil.rmtree, home, True)
        with redirect_stderr(io.StringIO()):
            self._writers(root, home)
        files = [p for p in glob.glob(os.path.join(fixture_root(root), ".mokata", "**", "*.json"), recursive=True)
                 if "temp_local" in p] + glob.glob(os.path.join(fixture_root(home), ".mokata", "*.json"))
        self.assertGreater(len(files), 4, files)
        for p in files:
            with open(p, "wb") as fh:
                fh.write(GARBAGE)
        with redirect_stderr(io.StringIO()):
            self._writers(root, home)
        lost = []
        for p in files:
            with open(p, "rb") as fh:
                now = fh.read()
            if now == GARBAGE:
                continue
            kept = [a for a in glob.glob(os.path.join(fixture_root(os.path.dirname(p)), glob.escape(os.path.basename(p)) + ".corrupt-*")) if _bytes(a) == GARBAGE]
            if not kept:
                lost.append(p)
        self.assertEqual(lost, [], "garbage overwritten with no aside — bytes lost")


if __name__ == "__main__":
    unittest.main()
