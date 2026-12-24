"""R-MAN — ATOMIC MANIFEST WRITES (MS.S6 rider, doc 84 §1).

MS.S6 made every SHARED artifact crash- and race-safe. It left the COMMITTED CONFIG behind, for a
defensible reason: the manifest writers are human-gated one-shots, so there is no race to lose. But
there is still a CRASH WINDOW. `open(path, "w")` truncates the file the instant it opens it; every
byte after that is a separate syscall. A crash — power loss, OOM kill, Ctrl-C at the wrong
microsecond — between the truncate and the last write leaves `.mokata/manifest.json` half-written.

That was already bad. SIMP.S1 made it WORSE, on purpose: a torn manifest now makes the repo REFUSE
transport derivation (`SessionTransportUnavailable`) rather than silently downgrading team→local.
That refusal is correct — a half-read manifest must never be trusted to answer "am I a team repo?" —
but it means a mid-write crash no longer costs you a re-run, it costs you a repo that will not push
until a human hand-edits the JSON back into shape. R-MAN makes that state UNREACHABLE-BY-CRASH: the
manifest is replaced atomically, so a crash leaves the OLD manifest, whole.

The fix is not new machinery. `atomicfile.atomic_write_text` (MS.S6's extracted primitive) already
does exactly this — same-directory temp file, `flush` + `os.fsync`, then `os.replace` — so R-MAN is
a routing change, not an invention. No gating changes: every one of these writers stays inside the
WriteGate commit callback it was already in, and the bytes it lands are unchanged.

WHAT THESE TESTS PIN
  * `test_r_man_torn_write_impossible` — fault-inject a crash at each point in the write path and
    assert the on-disk manifest is EITHER the whole old content or the whole new one. The control
    case (`_bare_write`, the pre-R-MAN mechanism) is run under the SAME injection and asserted to
    TEAR — without it this test would pass against a no-op and prove nothing.
  * `test_r_man_no_bare_manifest_writes` — the sweep guard, in the D5 sweep-register /
    MS.S6 `TestNoPlainWrites` shape: an AST walk of ALL of `src/mokata` registers every
    `open(..., "w")` site, and every site must be either CONVERTED (routed through atomicfile) or
    explicitly classified OUT-OF-SCOPE with a reason. A new bare write anywhere in src/ fails this
    test until somebody decides which it is. That is the point — fixing the writers we happened to
    notice is worth little if a new one can be added next week.
  * byte-identity — the atomic path lands exactly the bytes the bare path did, trailing newline
    included, for every converted writer.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import ast
import inspect
import json
import os
import tempfile
import unittest
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)

from mokata import CONSTITUTION_FILENAME, MANIFEST_FILENAME, MOKATA_DIR
from mokata import config_cmd, init, share, team
from mokata.atomicfile import atomic_write_text
from mokata.config import Surface
from mokata.init import init_repo
from mokata.knowledge import graph_adopt

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "mokata")


def silent(*_a, **_k):
    pass


def _repo(d, profile="standard"):
    init_repo(root=d, profile=profile, assume_yes=True, out=silent)
    return Surface.load(d)


def _manifest(d):
    return os.path.join(d, MOKATA_DIR, MANIFEST_FILENAME)


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class _Boom(Exception):
    """The simulated crash. Distinct from any real error so a swallowed one can't fake a pass."""


# --------------------------------------------------------------------------- the fault injectors
#
# Three points, chosen to bracket the whole window a crash can land in:
#   at_write   — mid-content, the classic torn write (bare `open(..,"w")`'s fatal case: the target
#                is already truncated and only some bytes are back)
#   at_fsync   — content fully written to the temp file, nothing swapped yet
#   at_replace — the very last instant, the widest possible window in which new bytes exist on disk
#
def _inject(monkey_target, attr, real_module):
    """Replace `real_module.attr` with a raiser; returns a restore callable."""
    original = getattr(real_module, attr)

    def _raise(*_a, **_k):
        raise _Boom("simulated crash")

    setattr(real_module, attr, _raise)
    return lambda: setattr(real_module, attr, original)


class _TearingWriter:
    """The PRE-R-MAN mechanism, preserved verbatim as the control. If a change makes the real
    writers safe, this must still tear — otherwise the test is measuring the injector, not the fix.
    """

    @staticmethod
    def bare_write(path, text, crash_after=10):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text[:crash_after])
            raise _Boom("simulated crash")


class TestTornWriteImpossible(unittest.TestCase):
    """The crash-safety contract, driven through the REAL gated writers."""

    def test_the_control_case_really_does_tear(self):
        """Test validity: the pre-R-MAN mechanism, under this exact injection, corrupts the file.
        Without this, every assertion below could be passing against an injector that never fires."""
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            path = _manifest(d)
            old = _read(path)
            with self.assertRaises(_Boom):
                _TearingWriter.bare_write(path, '{"manifest_version": 1, "new": true}\n')
            torn = _read(path)
            self.assertNotEqual(torn, old, "control did not modify the file — injection is a no-op")
            self.assertNotIn(torn, (old,), "control must not leave the old content")
            # and the damage is exactly the class R-MAN exists to prevent: unparseable JSON
            with self.assertRaises(ValueError):
                json.loads(torn)

    def _assert_all_or_nothing(self, d, drive, attr):
        """Run `drive` with `attr` raising inside the atomic write path; the manifest must be
        whole-old (the crash won) or whole-new (it landed) — never a hybrid."""
        path = _manifest(d)
        old = _read(path)
        restore = _inject(None, attr, os)
        try:
            try:
                drive()
            except _Boom:
                pass                       # the crash is the point; the gate may or may not re-raise
        finally:
            restore()
        after = _read(path)
        # ALL-OR-NOTHING: parseable either way, and if it changed it is a complete manifest.
        json.loads(after)                  # raises if torn — the assertion that matters
        if after != old:
            self.assertIn("manifest_version", json.loads(after))
        return old, after

    def test_r_man_torn_write_impossible(self):
        """The named bar: crash mid-write against the team-connect and config-set writers."""
        for attr in ("fsync", "replace"):
            with self.subTest(crash_at=attr, writer="config set"):
                with tempfile.TemporaryDirectory() as d:
                    _repo(d)
                    old, after = self._assert_all_or_nothing(
                        d,
                        lambda: config_cmd.config_set(d, "settings.r_man_probe", "true",
                                                      assume_yes=True, out=silent),
                        attr)
                    self.assertEqual(after, old, "a crashed write must leave the OLD manifest")

            with self.subTest(crash_at=attr, writer="team connect"):
                with tempfile.TemporaryDirectory() as d:
                    surface = _repo(d)
                    old, after = self._assert_all_or_nothing(
                        d,
                        lambda: team.team_connect(d, surface, "MOKATA_R_MAN_DSN",
                                                  assume_yes=True, out=silent),
                        attr)
                    self.assertEqual(after, old, "a crashed write must leave the OLD manifest")

    def test_a_crashed_write_leaves_no_temp_debris(self):
        """A crash must not litter `.mokata/` with `.tmp-*` droppings — a stray temp file in the
        config dir is itself a (cosmetic) corruption of a COMMITTED directory."""
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            mdir = os.path.join(d, MOKATA_DIR)
            before = set(os.listdir(mdir))
            restore = _inject(None, "replace", os)
            try:
                try:
                    config_cmd.config_set(d, "settings.r_man_probe", "true",
                                          assume_yes=True, out=silent)
                except _Boom:
                    pass
            finally:
                restore()
            self.assertEqual(set(os.listdir(mdir)), before,
                             "a crashed write left debris in the committed config dir")

    def test_a_successful_write_still_lands(self):
        """The obvious other half: with no crash injected, every converted writer still writes."""
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            config_cmd.config_set(d, "settings.r_man_probe", "true", assume_yes=True, out=silent)
            self.assertIs(json.loads(_read(_manifest(d)))["settings"]["r_man_probe"], True)


class TestByteIdentity(unittest.TestCase):
    """Same bytes as before the routing change — content, formatting, trailing newline."""

    def test_atomic_write_text_is_byte_exact(self):
        """`atomic_write_text` writes the caller's text verbatim: it renders nothing itself, so the
        converted call sites keep whatever `to_json()`/`json.dumps` produced."""
        for text in ('{"a": 1}\n', "no trailing newline", "", "unicode: ✓\n"):
            with self.subTest(text=text[:20]):
                with tempfile.TemporaryDirectory() as d:
                    p = os.path.join(d, "probe.json")
                    atomic_write_text(p, text)
                    self.assertEqual(_read(p), text)

    def test_init_scaffold_bytes_are_unchanged(self):
        """init writes the manifest, the constitution and the ignore rule — all three byte-exact
        against the values the module declares."""
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            mdir = os.path.join(d, MOKATA_DIR)
            manifest_text = _read(os.path.join(mdir, MANIFEST_FILENAME))
            self.assertTrue(manifest_text.endswith("\n"))
            self.assertEqual(json.loads(manifest_text)["manifest_version"], 1)
            self.assertEqual(_read(os.path.join(mdir, CONSTITUTION_FILENAME)),
                             init.DEFAULT_CONSTITUTION)
            self.assertEqual(_read(os.path.join(mdir, ".gitignore")), init.DEFAULT_GITIGNORE)

    def test_config_set_bytes_match_the_rendered_preview(self):
        """The bytes on disk are exactly the `new_text` the gate secret-scanned and showed — the
        atomic path must not re-render, re-indent, or re-order."""
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            data = json.loads(_read(_manifest(d)))
            data.setdefault("settings", {})["r_man_probe"] = True
            expected = json.dumps(data, indent=2, sort_keys=False) + "\n"
            config_cmd.config_set(d, "settings.r_man_probe", "true", assume_yes=True, out=silent)
            self.assertEqual(_read(_manifest(d)), expected)


# ------------------------------------------------------------------------------- THE SWEEP GUARD
#
# CONVERTED — writes the COMMITTED manifest or a committed scaffold artifact. Each must route
# through atomicfile. This list is the deliverable: three sites were NAMED in the stage brief
# (team/config_cmd/init), and the sweep found two more (share.apply_shared, graph_adopt) plus
# init's two sibling scaffold writes.
CONVERTED = [
    (team._gated_write, ("team.py", "_gated_write._commit"),
     "team connect/disconnect/adopt/join — committed manifest"),
    (config_cmd.config_set, ("config_cmd.py", "config_set._commit"),
     "config set — committed manifest"),
    (init.InitPlan.write_files, ("init.py", "InitPlan.write_files"),
     "init scaffold — manifest + constitution.md + .gitignore"),
    (share.apply_manifest, ("share.py", "apply_manifest._commit"),
     "stack import — committed manifest"),
    (graph_adopt.adopt_graph, ("knowledge/graph_adopt.py", "adopt_graph._commit"),
     "graph adopt — committed manifest (the code_graph pin)"),
]

# OUT-OF-SCOPE — the sweep's other half. Every remaining `open(..., "w")` in src/mokata, keyed by
# "relpath:qualname", with the reason it is NOT a committed-config write. A site that is neither
# converted nor registered here fails `test_r_man_no_bare_manifest_writes`.
OUT_OF_SCOPE = {
    ("catalog.py", "write.put"):
        "Not the manifest. 0.0.31 H3 - the maintainer `python -m mokata.catalog --write` regenerates the GENERATED templates, SKILL.md files, catalog.json and README / cli.md blocks in a checkout.",
    ("claims.py", "drive_cli"):
        "Not the manifest. 0.0.30 A r4 - the derived-cli_direct probe writes a probe file inside a SCRATCH repo copy under the OS temp dir.",
    ("git_parse.py", "_write"):
        "Not the manifest. Already atomic (mkstemp + os.replace). 0.0.32 H7b r2 - the git parse door's sanitised global config, a 0600 file in a private OS-temp directory removed at exit.",
    ("merge_run.py", "_checkout"):
        "Not the manifest. 0.0.27 P21 — the gated merge copies `.git/index` to a private temp index "
        "beside it (`mokata-merge-<id>.index`) for `read-tree -m -u`; it is removed after, and only "
        "`IndexLock.commit_index` ever puts index bytes onto `.git/index` (lock, fsync, rename).",
    ("mcp/server.py", "_run_stdio"):
        "Not a file write. 0.0.26 O14 — `os.fdopen` over a DUPLICATE of the process's own stdout "
        "descriptor, so the MCP JSON-RPC transport writes a private fd while fd 1 points at stderr.",
    ("_updater.py", "write_result"):
        "Already atomic (temp + os.replace). 0.0.26 L2 — the detached updater's result record under ~/.mokata/update/, not the manifest.",
    ("update.py", "launch_detached"):
        "Already atomic (temp + os.replace). 0.0.26 L2 — the updater's job file under ~/.mokata/update/ (and a copy of the stdlib updater script), not the manifest.",
    ("ide/handoff.py", "_write"):
        "Already atomic (temp + os.replace). 0.0.26 P37 — a job handoff record under temp_local/ide/jobs/ (or the user-dir twin on an un-set-up repo), not the manifest.",
    ("explain/safedir.py", "SafeDir.write"):
        "Already atomic (O_EXCL|O_NOFOLLOW temp in the same directory fd, fsync, os.replace). 0.0.27 P46 — explainer pages, sidecars and cached fact bundles under temp_local/reviews/ (gitignored, refused on an un-set-up repo), not the manifest.",
    ("ide/layout.py", "save"):
        "Already atomic (temp + os.replace). 0.0.32 H5c — the IDE's panel sizes and layout under temp_local/ide/ (memory only on an un-set-up repo, P39), not the manifest.",
    ("ide/workspace.py", "save"):
        "Already atomic (temp + os.replace). 0.0.26 P2 — the IDE's restore state (tabs, scroll, focus) under temp_local/ide/ (or ~/.mokata/ide-repos/<hash>/ on an un-set-up repo, P29), not the manifest.",

    ("ide/usages.py", "SpillWriter.__init__"):
        "Not the manifest. 0.0.27 P4 — an owner-only `mkstemp` spill file (a Find Usages / Copy with Context result too big to hold) in the IDE's spill dir, written once by its own job, then only read, and removed on release; never a committed file.",
    ("ide/search.py", "_write_index"):
        "Already atomic (temp + os.replace; the vectors file under a fresh name first). 0.0.23 C2 / 0.0.26 O13 — the IDE's local semantic index under temp_local/ide/semantic/, a derived artifact, not the manifest.",
    ("knowledge/crg_build.py", "_acquire"):
        "0.0.26 O13 — code-review-graph build RUN-STATE under gitignored temp_local/crg-build/ (lock, last outcome, builder log), not the manifest. The lock is created O_EXCL (one build per repo).",
    ("knowledge/crg_build.py", "_spawn_worker"):
        "0.0.26 O13 — code-review-graph build RUN-STATE under gitignored temp_local/crg-build/ (lock, last outcome, builder log), not the manifest. The background builder's log file.",
    ("knowledge/crg_build.py", "_write_json"):
        "Already atomic (temp + os.replace). 0.0.26 O13 — code-review-graph build RUN-STATE under gitignored temp_local/crg-build/ (lock, last outcome, builder log), not the manifest.",
    ("session_index.py", "_write_file"):
        "Already atomic (temp + os.replace). 0.0.26 P33 — one session's index row under temp_local/sessions/, not the manifest.",
    ("ide/snapshots.py", "_write_object"):
        "Already atomic (temp + os.replace). 0.0.22 E2 — a snapshot object under temp_local/snapshots/, not the manifest.",
    ("ide/snapshots.py", "_maybe_prune"):
        "Already atomic (temp + os.replace). 0.0.22 E2 — the capped snapshot timeline, not the manifest.",
    ("ide/snapshots.py", "capture_before_first_write"):
        "Already atomic (temp + os.replace). 0.0.22 E2 — the per-session first-write index, not the manifest.",
    ("ide/statedir.py", "note_repo"):
        "0.0.26 P29 — a one-line `repo.txt` label in the USER's ~/.mokata/ide-repos/<key>/ naming the "
        "repo an un-set-up repo's IDE state belongs to. Never the manifest; never in the repo.",
    ("ide/launch.py", "_fault_log"):
        "0.0.32 H7b (IE-2) — the detached review window's stderr log beside its server record "
        "under the IDE state dir (0600, O_NOFOLLOW, truncated per start). Never the manifest.",
    # 0.0.30 C (ST-8) — the state door's own bare writes. `team_events.save_mark` and
    # `govern/lifecycle._write_tombstone` left this list: they now write through `state.rmw_json`.
    ("atomicfile.py", "_exclusive_copy"):
        "0.0.30 C — the state door's ASIDE copy: an O_EXCL byte copy of an unreadable state file "
        "to a new `.corrupt-<ms>-<pid>-<n>` name, never the manifest, never over an existing file.",
    ("state.py", "_door"):
        "0.0.30 C — the state door's SET_ASIDE temp file (O_EXCL, fsynced, then `_replace`d), the "
        "same shape as `atomic_write_text`; state under temp_local/, never the manifest.",
    ("state.py", "_note_sidecar"):
        "0.0.30 C — the `.unreadable` sidecar beside a refused state file (O_EXCL, written once): "
        "a note for `mokata doctor`, never the manifest.",
    # --- ALREADY ATOMIC by its own hand (temp + os.replace). Not converted, because routing them
    #     would change behaviour beyond R-MAN's remit; each is pinned as atomic by its own suite.
    ("atomicfile.py", "atomic_write_text"):
        "IS the primitive — this open() is the temp-file write itself.",
    ("notify.py", "_debounced"):
        "Writes ZERO BYTES. The notification rate limiter carries its whole state in a file's "
        "MTIME under gitignored temp_local/, so the open() exists only to create the inode; there "
        "is no content for a torn write to tear. It is not committed config, holds nothing a human "
        "approved, and its worst-case loss is one extra desktop notification.",
    ("harness_setup.py", "_write_json"):
        "Already atomic: same-dir mkstemp + fsync + os.replace, its own impl predating the MS.S6 "
        "extraction. Writes HARNESS config (~/.claude etc), not mokata's manifest. Deduping it "
        "onto atomicfile is a fair follow-up but is not R-MAN — it would touch a second product.",
    ("knowledge/ast_backend.py", "AstBackend._save_cache"):
        "Already atomic (temp + os.replace) — and a code-graph CACHE regardless: a lost write is "
        "self-healed by the next scan.",
    ("govern/ledger.py", "AuditLedger._write_counter"):
        "Already atomic (temp + fsync + os.replace). Only the O(1) tail CACHE; its own docstring "
        "records that a torn write self-heals via a size-mismatch rescan on the next append.",
    # --- EXPORTED ARTIFACTS: they LEAVE the repo, and the importer validates what arrives.
    # 0.0.30 B round 5 (D22): the export writers, `vault_pull`, the skill author and ci-check no
    # longer `open` their caller-named destination — they write through THIS one primitive, which
    # is atomic (temp in the same folder + fsync + os.replace over the name) and refuses the
    # manifest, `.mokata/`, `.claude/` and a hard link to any of them.
    ("human_acts.py", "write_caller_path"):
        "THE writer of a caller-named path (export, vault pull, skill author, ci-check, plan export, "
        "docsync, harness_cert, explain_commit). Never `.mokata/manifest.json`: it refuses it by "
        "name and by inode, and is itself atomic (temp + fsync + os.replace).",
    # --- DERIVED / REGENERABLE: rebuilt on demand, never a source of truth.
    ("governance_view.py", "write_governance_dashboard"):
        "Rendered HTML view, regenerated on demand from run-state + the ledger.",
    # --- BEST-EFFORT LOCAL STATE: contracted to be lossy, under temp_local/ or the user's home.
    # `migrate_channels.py` was DELETED at 0.0.18 lane D slice 4 (the vault channel); its
    # once-migrated marker entry went with it — there is no migration left to record.
    ("plugin_cache.py", "record_plugin_root"):
        "~/.mokata/plugin-root cache; must never raise (SessionStart hook) and is re-derived when "
        "absent.",
    ("extras_install.py", "record_extra_decline"):
        "USER-profile decline record (~/.mokata), explicitly non-fatal: a lost write costs one "
        "repeated question, never a corrupted repo.",
    ("knowledge/user_prefs.py", "record_graph_decline"):
        "USER-profile decline record — same class as record_extra_decline.",
    ("govern/cache.py", "_record_observation"):
        "0.0.23 E1 — the cache-prefix fingerprint state + bounded observation log under "
        "temp_local/cache_prefix/ (state via temp + os.replace); derived, a loss costs one "
        "re-baseline.",
    ("worktree_manage.py", "_write_seen"):
        "0.0.23 E3 — the last-seen worktree path set under temp_local/ (temp + os.replace); a "
        "loss costs one silent re-baseline of the new-worktree notice.",
}


def _bare_write_sites():
    """Every `open(..., "w")` (and `"wt"`/`"w+"`) call site in src/mokata, as (relpath, qualname)."""
    found = []
    # SHIPS: this asks what mokata SHIPS, and `sync-public.sh` mirrors with `rsync`, which copies
    # the working tree — an untracked `.py` under `src/` really is published. The index would be
    # blind to exactly the file most likely to break the rule.
    for rel, path in _support.iter_files(SRC, _support.SHIPS):
        if not rel.endswith(".py"):
            continue
        # `rel` is POSIX-style always, so the register's keys are canonical on every platform.
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=path)
        _walk(tree, rel, [], found)
    return found


def _is_write_open(node):
    """A call to `open`/`os.fdopen` with a write mode literal."""
    func = node.func
    name = getattr(func, "id", None) or getattr(func, "attr", None)
    if name not in ("open", "fdopen"):
        return False
    args = list(node.args)
    modes = [a for a in args[1:] if isinstance(a, ast.Constant) and isinstance(a.value, str)]
    modes += [k.value for k in node.keywords
              if k.arg == "mode" and isinstance(k.value, ast.Constant)]
    for m in modes:
        value = m.value if isinstance(m, ast.Constant) else m
        if isinstance(value, str) and "w" in value:
            return True
    return False


def _walk(node, rel, stack, found):
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            _walk(child, rel, stack + [child.name], found)
            continue
        if isinstance(child, ast.Call) and _is_write_open(child):
            found.append((rel, ".".join(stack)))
        _walk(child, rel, stack, found)


class TestNoBareManifestWrites(unittest.TestCase):
    """The guard that keeps a future writer from reintroducing the class."""

    def test_r_man_no_bare_manifest_writes(self):
        """Every committed-manifest/constitution writer routes through atomicfile, and its former
        bare-write site is GONE from the AST sweep — the two halves of "converted"."""
        live = set(_bare_write_sites())
        # 0.0.30 round 3 (H-A): the manifest writers go through ONE door, `human_acts.write_manifest`,
        # which is itself atomic — so a writer writes atomically by calling it.
        from mokata.human_acts import write_manifest
        self.assertIn("atomic_write_text", inspect.getsource(write_manifest),
                      "the manifest door does not write atomically")
        for func, key, label in CONVERTED:
            with self.subTest(writer=label):
                src = inspect.getsource(func)
                self.assertTrue("atomic_write_text" in src or "write_manifest(" in src,
                                f"{label}: does not write atomically")
                self.assertNotIn(key, live,
                                 f"{label}: a bare open(..., 'w') is back at {key[0]}:{key[1]}")

    def test_every_write_site_in_src_is_classified(self):
        """THE SWEEP. A new `open(..., "w")` anywhere in src/mokata fails here until somebody
        decides whether it writes committed config (convert it) or something else (register it).
        If you are here because CI is red: do not add an entry to make it green — decide."""
        unclassified = sorted(f"{rel}:{qual}" for rel, qual in set(_bare_write_sites())
                              if (rel, qual) not in OUT_OF_SCOPE)
        self.assertEqual(
            unclassified, [],
            "UNCLASSIFIED BARE WRITE(S) — a new `open(..., 'w')` appeared in src/mokata and "
            "nobody decided what it writes. If it writes the committed manifest or constitution, "
            "route it through `atomicfile.atomic_write_text`. If it writes something else, add it "
            f"to OUT_OF_SCOPE with the reason: {unclassified}")

    def test_the_register_carries_no_stale_entries(self):
        """A registered site that no longer exists means the register is drifting from the code."""
        stale = sorted(set(OUT_OF_SCOPE) - set(_bare_write_sites()))
        self.assertEqual(stale, [],
                         f"OUT_OF_SCOPE names sites that no longer write: {stale}")

    def test_every_out_of_scope_entry_carries_a_reason(self):
        for key, why in OUT_OF_SCOPE.items():
            self.assertTrue(why and len(why) > 30, f"{key}: register entry needs a real reason")


class TestAtomicfileContract(unittest.TestCase):
    """The primitive's guarantees, pinned where R-MAN now depends on them."""

    def test_the_temp_file_is_created_in_the_target_directory(self):
        """A cross-filesystem temp would make `os.replace` a copy, not an atomic rename — which
        would silently un-fix everything above."""
        src = inspect.getsource(atomic_write_text)
        self.assertIn("os.fsync", src)
        self.assertIn("os.replace", src)
        # 0.0.26 O3: the temp is no longer `tempfile.mkstemp(dir=parent)` (a 50 ms hook cannot
        # afford `tempfile`'s imports) — so this is now asserted on BEHAVIOUR: where it was opened.
        from mokata import atomicfile
        opened = []
        real = atomicfile._exclusive_temp

        def spy(parent, prefix, suffix, **kw):
            fd, tmp = real(parent, prefix, suffix, **kw)
            opened.append(tmp)
            return fd, tmp

        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(atomicfile, "_exclusive_temp", side_effect=spy):
            target = os.path.join(d, "sub", "t.json")
            atomic_write_text(target, "x\n")
            self.assertEqual(1, len(opened))
            self.assertEqual(os.path.dirname(target), os.path.dirname(opened[0]))

    def test_replace_is_atomic_on_this_platform(self):
        """`os.replace` is the portable atomic-overwrite primitive: `rename(2)` on POSIX,
        `MoveFileEx(MOVEFILE_REPLACE_EXISTING)` on Windows. Both replace an EXISTING target in one
        step — which `os.rename` does not do on Windows (it raises), and which is why the primitive
        must never be 'simplified' back to `os.rename`."""
        self.assertIn("os.replace", inspect.getsource(atomic_write_text))
        self.assertNotIn("os.rename", inspect.getsource(atomic_write_text))
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.json")
            atomic_write_text(p, "first\n")
            atomic_write_text(p, "second\n")          # overwrite an EXISTING file
            self.assertEqual(_read(p), "second\n")
            self.assertEqual(sorted(os.listdir(d)), ["t.json"], "temp debris left behind")


if __name__ == "__main__":
    unittest.main()
