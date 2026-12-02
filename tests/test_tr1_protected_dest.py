"""0.0.30 TR-1 round 4 (lane B, D21 H1) — a write to a caller-supplied path is a write.

`vault.vault_pull(root, name, dest=…)` wrote any path with a bare `open(dest, "w")`; the MCP tool was
classed READ and no hook saw it, so `vault_pull(dest=".mokata/manifest.json")` replaced the manifest —
trusted keys and all — with no passphrase (the verifier's `b3/vault.py`). Now ONE function,
`human_acts.refuse_protected_dest`, refuses any destination that resolves (realpath, case-folded on a
case-insensitive volume) into `.mokata/` or `.claude/`; `vault_pull` is a gated WRITE tool; the CLI
pull goes through the WriteGate; and every other caller-path writer calls the same function
(`_writer_classes` pins that, `test_tr1_manifest_door.WriterLedger` runs it).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

import _support  # noqa: F401  (puts src/ on the path)
from _support import mcp_commit
from mokata import cli, human_acts as H, vault as V
from mokata.mcp import registry

ARTIFACT = "# Payments redesign\n\nA brainstorm.\n"


def _repo():
    d = os.path.realpath(tempfile.mkdtemp(prefix="mk-pd-"))
    with redirect_stdout(io.StringIO()):
        cli.main(["init", "--path", d, "--yes"])
    src = os.path.join(d, "a.md")
    with open(src, "w", encoding="utf-8") as fh:
        fh.write(ARTIFACT)
    V.commit_push(d, V.plan_push(d, "design", src), author="a", now="2026-11-20T00:00:00+00:00")
    return d


def _manifest_text(d):
    with open(os.path.join(d, ".mokata", "manifest.json"), encoding="utf-8") as fh:
        return fh.read()


class RefuseProtectedDest(unittest.TestCase):
    """The one function: every spelling that lands in `.mokata/` or `.claude/` is refused."""

    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="mk-pd-"))
        os.makedirs(os.path.join(self.d, ".mokata", "backups"))
        os.makedirs(os.path.join(self.d, ".claude"))
        os.makedirs(os.path.join(self.d, "out"))

    def test_refused_spellings(self):
        j = lambda *p: os.path.join(self.d, *p)  # noqa: E731
        link = j("out", "lk")
        os.symlink(j(".mokata", "manifest.json"), link)
        dlink = j("out", "dl")
        os.symlink(j(".claude"), dlink)
        rows = {
            "the manifest": j(".mokata", "manifest.json"),
            "inside .mokata": j(".mokata", "x.json"),
            "settings": j(".claude", "settings.json"),
            "dot-dot back in": j("out", "..", ".mokata", "manifest.json"),
            "a symlink to the manifest": link,
            "a symlinked .claude": os.path.join(dlink, "settings.local.json"),
            "a nested project's own .mokata": os.path.join(self.d, "out", "sub", ".mokata", "m.json"),
        }
        os.makedirs(j("out", "sub", ".mokata"))            # round 5 (D22 M4): a project, not a name
        rows["case-folded"] = j(".MOKATA", "Manifest.json")       # refused on EVERY disk (0.0.30 W5 F4)
        rows["case-folded .claude"] = j(".Claude", "settings.json")
        for why, p in rows.items():
            with self.subTest(why):
                with self.assertRaises(H.ProtectedDestination):
                    H.refuse_protected_dest(p, root=self.d)

    def test_allowed(self):
        j = lambda *p: os.path.join(self.d, *p)  # noqa: E731
        for p in (j("out", "a.md"), j("design.md"), j("out", "mokata-other", "x"),
                  j("out", ".mokatax", "y"), j("claude", "z")):
            with self.subTest(p):
                self.assertEqual(os.path.realpath(p), H.refuse_protected_dest(p, root=self.d))

    def test_own_names_only_that_entry_directly_under_mokata(self):
        j = lambda *p: os.path.join(self.d, *p)  # noqa: E731
        self.assertTrue(H.refuse_protected_dest(j(".mokata", "backups", "m.json"), root=self.d,
                                                own=("backups",)))
        for p in (j(".mokata", "manifest.json"), j(".mokata", "x", "backups", "m.json"),
                  j(".claude", "backups", "m.json")):
            with self.subTest(p), self.assertRaises(H.ProtectedDestination):
                H.refuse_protected_dest(p, root=self.d, own=("backups",))

    def test_a_case_spelling_is_refused_on_every_disk(self):
        """0.0.30 W5 F4: one contract (test_w5_protected_dest_one_case_contract); no per-disk probe."""
        with self.assertRaises(H.ProtectedDestination):
            H.refuse_protected_dest(os.path.join(self.d, ".MOKATA", "x"), root=self.d)


class VaultPullIsAWrite(unittest.TestCase):

    def test_library_refuses_the_manifest_and_leaves_it_whole(self):
        d = _repo()
        before = _manifest_text(d)
        settings = os.path.join(d, ".claude", "settings.local.json")
        for dest in (os.path.join(d, ".mokata", "manifest.json"), settings):
            with self.subTest(dest), self.assertRaises(H.ProtectedDestination):
                V.vault_pull(d, "design", dest=dest)
        self.assertEqual(before, _manifest_text(d))
        self.assertFalse(os.path.exists(settings))

    def test_library_writes_an_ordinary_dest(self):
        d = _repo()
        dest = os.path.join(d, "pulled", "design.md")
        V.vault_pull(d, "design", dest=dest)
        with open(dest, encoding="utf-8") as fh:
            self.assertEqual(ARTIFACT, fh.read())

    def test_the_mcp_tool_is_classed_write(self):
        from mokata import mcp_server  # noqa: F401  (registers every tool)
        self.assertIn("vault_pull", registry.write_tool_names())
        self.assertNotIn("vault_pull", registry.read_tool_names())

    def test_mcp_without_dest_returns_the_content_and_writes_nothing(self):
        from mokata import mcp_server as M
        d = _repo()
        r = M.vault_pull(path=d, name="design")
        self.assertEqual(("ok", ARTIFACT), (r["status"], r["content"]))

    def test_mcp_with_dest_proposes_then_writes_once_approved(self):
        from mokata import mcp_server as M
        d = _repo()
        dest = os.path.join(d, "pulled.md")
        first = M.vault_pull(path=d, name="design", dest=dest)
        self.assertEqual("proposed", first["status"])
        self.assertFalse(os.path.exists(dest), "nothing is written before a human approves")
        done = mcp_commit(M.vault_pull, path=d, name="design", dest=dest)
        self.assertTrue(done["committed"], done)
        with open(dest, encoding="utf-8") as fh:
            self.assertEqual(ARTIFACT, fh.read())

    def test_mcp_refuses_a_protected_dest_before_any_proposal(self):
        from mokata import mcp_server as M
        from mokata.mcp.validation import ValidationError
        d = _repo()
        before = _manifest_text(d)
        with self.assertRaises(ValidationError):
            M.vault_pull(path=d, name="design", dest=os.path.join(d, ".mokata", "manifest.json"))
        self.assertEqual(before, _manifest_text(d))

    def test_cli_refuses_a_protected_dest(self):
        d = _repo()
        before = _manifest_text(d)
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            rc = cli.main(["vault", "pull", "design", "--path", d, "--yes",
                           "--dest", os.path.join(d, ".mokata", "manifest.json")])
        self.assertEqual(1, rc)
        self.assertIn(".mokata/ or .claude/", err.getvalue())
        self.assertEqual(before, _manifest_text(d))

    def test_cli_pull_goes_through_the_gate_and_is_ledgered(self):
        d = _repo()
        dest = os.path.join(d, "pulled.md")
        with redirect_stdout(io.StringIO()):
            rc = cli.main(["vault", "pull", "design", "--path", d, "--yes", "--dest", dest])
        self.assertEqual(0, rc)
        from mokata.govern.ledger import AuditLedger
        rows = AuditLedger.from_mokata_dir(os.path.join(d, ".mokata")).entries()
        self.assertTrue(any(r.get("kind") == "write_gate" and r.get("target") == dest
                            and r.get("decision") == "approved" for r in rows),
                        "the pull is a gated, ledgered write: " + json.dumps(rows[-1:])[:200])


class TheOtherCallerPathWriters(unittest.TestCase):
    """The sweep: each caller-path writer refuses a protected destination through the same function."""

    def test_memory_export_refuses_settings_but_keeps_its_backups_folder(self):
        from mokata.memory import share as MS
        d = os.path.realpath(tempfile.mkdtemp())

        class _Backend:
            def all(self, **_k):
                return []

        class _Store:
            backend = _Backend()
            enabled_types = ()
        store = _Store()
        own = os.path.join(d, ".mokata", "backups", "m.json")
        MS.export_memory(store, dest=own, root=d)
        self.assertTrue(os.path.exists(own), "the backups folder is memory export's own")
        with self.assertRaises(H.ProtectedDestination):
            MS.export_memory(store, dest=os.path.join(d, ".claude", "settings.json"), root=d)

    def test_stack_export_refuses_the_manifest(self):
        d = _repo()
        from mokata.config import Surface
        from mokata.share import export_manifest
        with self.assertRaises(H.ProtectedDestination):
            export_manifest(Surface.load(d), dest=os.path.join(d, ".mokata", "manifest.json"))

    def test_harness_cert_refuses_a_protected_matrix_path(self):
        from mokata import harness_cert as HC
        d = os.path.realpath(tempfile.mkdtemp())
        os.makedirs(os.path.join(d, ".claude"))    # round 5 (D22 M4): a project's own .claude/
        with self.assertRaises(H.ProtectedDestination):
            HC.record_result(os.path.join(d, ".claude", "m.json"), next(iter(HC.CERT_CLIENTS)),
                             HC.CRITERION_IDS[0], HC.PASS, client_version="1", recorder="r",
                             date="2026-11-20", root=d)

    def test_docsync_refuses_a_doc_under_claude(self):
        from mokata import docsync
        d = os.path.realpath(tempfile.mkdtemp())
        p = os.path.join(d, ".claude", "CLAUDE.md")
        os.makedirs(os.path.dirname(p))
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("x\n")
        with self.assertRaises(H.ProtectedDestination):
            docsync.reconcile_doc(p, assume_yes=True, root=d)

    def test_explain_commit_refuses_a_claude_dest(self):
        from mokata.mcp import tools_explain as TE
        from unittest import mock
        d = _repo()
        with mock.patch("mokata.explain.store.read_page", lambda *_a: b"<html></html>"):
            r = TE.explain_commit(path=d, review="s/1", dest=".claude/x.html")
        self.assertEqual("refused", r["status"])
        self.assertIn(".claude/", r["message"])



# ============================================================================= round 5 (D22)
def _git(*args, cwd):
    import subprocess
    env = {k: v for k, v in os.environ.items() if k != "GIT_CONFIG_PARAMETERS"}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                    *args], cwd=cwd, check=True, env=env, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)


class TheInodeNotTheName(unittest.TestCase):
    """H1: a hard link to the manifest is a NAME that passes every check on names. The write goes
    through `write_caller_path`, which refuses an existing name with a second link or one that IS a
    protected file, and replaces a temp over the NAME — never writing through it."""

    def test_vault_pull_onto_a_hard_link_to_the_manifest_is_refused(self):
        """The verifier's repro: `ln .mokata/manifest.json innocent.json`, then pull onto it."""
        d = _repo()
        before = _manifest_text(d)
        inno = os.path.join(d, "innocent.json")
        os.link(os.path.join(d, ".mokata", "manifest.json"), inno)
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            rc = cli.main(["vault", "pull", "design", "--path", d, "--yes", "--dest", inno])
        self.assertEqual(1, rc)
        self.assertIn("another name for a file", err.getvalue())
        self.assertEqual(before, _manifest_text(d))
        with self.assertRaises(H.ProtectedDestination):
            V.vault_pull(d, "design", dest=inno)
        self.assertEqual(before, _manifest_text(d))

    def test_mcp_vault_pull_onto_a_hard_link_is_refused_before_a_proposal(self):
        from mokata import mcp_server as M
        from mokata.mcp.validation import ValidationError
        d = _repo()
        inno = os.path.join(d, "innocent.json")
        os.link(os.path.join(d, ".mokata", "manifest.json"), inno)
        with self.assertRaises(ValidationError):
            M.vault_pull(path=d, name="design", dest=inno)

    def test_a_second_link_to_any_file_is_refused(self):
        """`st_nlink > 1` alone: a hard link to a slash command is not a protected FILE by name."""
        d = _repo()
        cmd = os.path.join(d, ".claude", "commands", "x.md")
        os.makedirs(os.path.dirname(cmd), exist_ok=True)
        with open(cmd, "w", encoding="utf-8") as fh:
            fh.write("mine\n")
        inno = os.path.join(d, "x.md")
        os.link(cmd, inno)
        with self.assertRaises(H.ProtectedDestination):
            H.write_caller_path(inno, "evil\n", root=d)
        with open(cmd, encoding="utf-8") as fh:
            self.assertEqual("mine\n", fh.read())

    def _swap_in(self, d, target):
        """A link planted at the name AFTER the name check passed (the TOCTOU window)."""
        from unittest import mock
        real_check = H.refuse_protected_dest

        def check_then_plant(path, **kw):
            out = real_check(path, **kw)
            os.symlink(target, path)
            return out
        return mock.patch.object(H, "refuse_protected_dest", check_then_plant)

    def test_a_link_to_the_manifest_swapped_in_after_the_check_is_refused(self):
        d = _repo()
        before = _manifest_text(d)
        dest = os.path.join(d, "late.json")
        with self._swap_in(d, os.path.join(d, ".mokata", "manifest.json")):
            with self.assertRaises(H.ProtectedDestination):
                H.write_caller_path(dest, "{}", root=d)
        self.assertEqual(before, _manifest_text(d))

    def test_a_hard_link_swapped_in_after_the_check_is_refused_at_the_write(self):
        """Round 6: a hard link IS a regular file, so only the write-time re-check (through the held
        folder) sees it — the name check had already passed."""
        from unittest import mock
        d = _repo()
        manifest = os.path.join(d, ".mokata", "manifest.json")
        before = _manifest_text(d)
        dest = os.path.join(d, "late-hl.json")
        real_check = H.refuse_protected_dest

        def check_then_link(path, **kw):
            out = real_check(path, **kw)
            os.link(manifest, path)
            return out
        with mock.patch.object(H, "refuse_protected_dest", check_then_link):
            with self.assertRaises(H.ProtectedDestination) as cm:
                H.write_caller_path(dest, "{}", root=d)
        self.assertEqual(H.ProtectedDestination.LINKED, cm.exception.why)
        self.assertEqual(before, _manifest_text(d))

    def test_a_spelling_the_name_check_misses_is_still_caught_by_file_identity(self):
        """`samefile` is the backstop for a name the folder check cannot see as protected — a bind
        mount, an 8.3 short name. Simulated by blinding the name check: the manifest itself, one
        link, is still refused, and is unchanged."""
        from unittest import mock
        from mokata import fs_identity as FI
        d = _repo()
        before = _manifest_text(d)
        with mock.patch.object(FI, "refuse_if_inside", lambda *_a, **_k: False):
            with self.assertRaises(H.ProtectedDestination) as cm:
                H.write_caller_path(os.path.join(d, ".mokata", "manifest.json"), "{}", root=d)
        self.assertEqual(H.ProtectedDestination.LINKED, cm.exception.why)
        self.assertEqual(before, _manifest_text(d))

    def test_a_link_swapped_in_after_the_check_is_refused_not_written_through(self):
        """Round 6 (D23): what sits at the name at the write is re-read through the held folder —
        a symlink there is not a regular file, so it is refused, and nothing goes through it."""
        d = _repo()
        outside = os.path.join(d, "victim.txt")
        with open(outside, "w", encoding="utf-8") as fh:
            fh.write("untouched\n")
        dest = os.path.join(d, "late.txt")
        with self._swap_in(d, outside):
            with self.assertRaises(H.ProtectedDestination):
                H.write_caller_path(dest, "new\n", root=d)
        with open(outside, encoding="utf-8") as fh:
            self.assertEqual("untouched\n", fh.read(), "the write went THROUGH the link")
        self.assertTrue(os.path.islink(dest))

    def test_an_existing_ordinary_file_is_replaced_and_keeps_its_mode(self):
        d = os.path.realpath(tempfile.mkdtemp())
        dest = os.path.join(d, "a.txt")
        with open(dest, "w", encoding="utf-8") as fh:
            fh.write("old")
        os.chmod(dest, 0o640)
        if os.name == "nt":      # Windows refuses to replace a file another handle holds open
            H.write_caller_path(dest, b"new", root=d)
        else:
            with open(dest, encoding="utf-8") as held:      # held open: its inode cannot be reused
                H.write_caller_path(dest, b"new", root=d)
                self.assertEqual("old", held.read(), "REPLACED over the name, never written through")
        with open(dest, encoding="utf-8") as fh:
            self.assertEqual("new", fh.read())
        if os.name != "nt":
            self.assertEqual(0o640, os.stat(dest).st_mode & 0o777)
        self.assertEqual(["a.txt"], os.listdir(d), "no temp file left behind")

    def test_plan_export_writes_through_the_helper(self):
        from mokata import plans as P
        d = _repo()
        plans_dir = os.path.join(d, ".mokata", "plans")
        os.makedirs(plans_dir, exist_ok=True)
        with open(os.path.join(plans_dir, "alpha.md"), "w", encoding="utf-8") as fh:
            fh.write("# plan alpha\n")
        with self.assertRaises(H.ProtectedDestination):
            P.export_plan(plans_dir, os.path.join(d, ".claude", "commands"), "alpha", root=d)
        before = _manifest_text(d)
        out = os.path.join(d, "plans")
        os.makedirs(out)
        os.link(os.path.join(d, ".mokata", "manifest.json"), os.path.join(out, "alpha.md"))
        with self.assertRaises(H.ProtectedDestination):
            P.export_plan(plans_dir, out, "alpha", force=True, root=d)
        self.assertEqual(before, _manifest_text(d))

    def test_the_owned_entry_is_never_the_manifest(self):
        d = _repo()
        with self.assertRaises(H.ProtectedDestination):
            H.refuse_protected_dest(os.path.join(d, ".mokata", "manifest.json"), root=d,
                                    own=("manifest.json",))


class TheProtectedSetIsAnchored(unittest.TestCase):
    """M4: the root's own `.mokata/` and `.claude/`, and the user's `~/.claude/` — never any
    ancestor component spelled so. Claude Code's `<repo>/.claude/worktrees/<name>` must work."""

    def setUp(self):
        self.repo = os.path.realpath(tempfile.mkdtemp(prefix="mk-anc-"))
        _git("init", "-q", cwd=self.repo)
        _git("commit", "-q", "--allow-empty", "-m", "init", cwd=self.repo)
        self.w1 = os.path.join(self.repo, ".claude", "worktrees", "w1")
        _git("worktree", "add", "-q", "-b", "w1", self.w1, cwd=self.repo)
        with redirect_stdout(io.StringIO()):
            cli.main(["init", "--path", self.w1, "--yes"])

    def test_a_worktree_under_the_repos_claude_folder_is_its_own_root(self):
        out = os.path.join(self.w1, "out.md")
        self.assertEqual(out, H.refuse_protected_dest(out, root=self.w1))
        for p in (os.path.join(self.w1, ".mokata", "manifest.json"),
                  os.path.join(self.w1, ".claude", "settings.json"),
                  os.path.join(self.repo, ".claude", "settings.json"),
                  os.path.join(self.repo, ".claude", "commands", "x.md")):
            with self.subTest(p), self.assertRaises(H.ProtectedDestination):
                H.refuse_protected_dest(p, root=self.w1)

    def test_memory_export_from_the_worktree_works(self):
        """The verifier's row: `mokata memory export --path <repo>/.claude/worktrees/w1`."""
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            rc = cli.main(["memory", "export", "--path", self.w1])
        self.assertEqual(0, rc, err.getvalue())
        backups = os.path.join(self.w1, ".mokata", "backups")
        self.assertTrue(os.listdir(backups), "the export landed in w1's own backups folder")

    def test_a_planted_claude_folder_does_not_unprotect_the_repos_own(self):
        os.makedirs(os.path.join(self.repo, ".claude", ".claude"))
        with self.assertRaises(H.ProtectedDestination):
            H.refuse_protected_dest(os.path.join(self.repo, ".claude", "settings.json"), root=self.repo)

    def test_the_users_claude_folder_is_protected(self):
        """Computed only — nothing is written under the real home; a temp home stands in for the
        account's. Round 6: the uncut walk already covers a path under `~/.claude`; the explicit
        anchor is what the worktree carve-out can NEVER skip — a home kept in git (dotfiles) with
        a linked worktree under `~/.claude/` stays protected even with that worktree as the root."""
        from unittest import mock
        with self.assertRaises(H.ProtectedDestination):
            H.refuse_protected_dest(os.path.join(os.path.expanduser("~"), ".claude", "x.json"),
                                    root=self.repo)
        home = os.path.realpath(tempfile.mkdtemp(prefix="mk-home-"))
        dot = os.path.join(home, ".claude")
        _git("init", "-q", cwd=home)
        _git("commit", "-q", "--allow-empty", "-m", "init", cwd=home)
        os.makedirs(os.path.join(dot, "worktrees"))
        wt = os.path.join(dot, "worktrees", "wt")         # D24 clause (1): Claude Code's layout
        _git("worktree", "add", "-q", "-b", "wt", wt, cwd=home)
        with mock.patch.object(H, "_user_homes", lambda: [home]):
            for dest, root in ((os.path.join(dot, "settings.json"), self.repo),
                               (os.path.join(wt, "commands", "x.md"), wt)):
                with self.subTest(dest), self.assertRaises(H.ProtectedDestination):
                    H.refuse_protected_dest(dest, root=root)


class TheCarveOutIsClaudeCodesWorktreeLayout(unittest.TestCase):
    """Round 7 (D24): `<repo>/.claude` is skipped only for a root that IS
    `<repo>/.claude/worktrees/<name>`, that git says is a linked worktree of `<repo>`, and only for a
    destination inside that root; never `~/.claude`. The coordinator's c6 forged a `.git` FILE at
    `.claude/` and at `.claude/commands/` (plus `.git/worktrees/x/{gitdir,commondir,HEAD}`) and wrote
    `.claude/settings.local.json` and `.claude/commands/evil3.md`."""

    def setUp(self):
        self.repo = os.path.realpath(tempfile.mkdtemp(prefix="mk-r7-"))
        _git("init", "-q", cwd=self.repo)
        _git("commit", "-q", "--allow-empty", "-m", "init", cwd=self.repo)
        os.makedirs(os.path.join(self.repo, ".mokata"))
        os.makedirs(os.path.join(self.repo, ".claude", "commands"))
        os.makedirs(os.path.join(self.repo, ".claude", "worktrees"))
        with open(os.path.join(self.repo, ".mokata", "manifest.json"), "w", encoding="utf-8") as fh:
            fh.write('{"orig":1}')
        self.w1 = os.path.join(self.repo, ".claude", "worktrees", "w1")
        _git("worktree", "add", "-q", "-b", "w1", self.w1, cwd=self.repo)

    def _forge(self, root):
        """c6: a `.git` FILE at `root` naming `<repo>/.git/worktrees/x`, and git's own files forged."""
        admin = os.path.join(self.repo, ".git", "worktrees", "x")
        os.makedirs(admin, exist_ok=True)
        for name, text in (("gitdir", os.path.join(root, ".git") + "\n"), ("commondir", "../..\n"),
                           ("HEAD", "ref: refs/heads/master\n")):
            with open(os.path.join(admin, name), "w", encoding="utf-8") as fh:
                fh.write(text)
        with open(os.path.join(root, ".git"), "w", encoding="utf-8") as fh:
            fh.write("gitdir: " + admin + "\n")

    def _refused(self, dest, root):
        with self.assertRaises(H.ProtectedDestination):
            H.write_caller_path(dest, "x", root=root)
        self.assertFalse(os.path.exists(dest), dest)

    def test_c6_a_forged_worktree_at_claude_or_claude_commands_is_refused(self):
        claude = os.path.join(self.repo, ".claude")
        for root in (os.path.join(claude, "commands"), claude):
            self._forge(root)
            for dest in (os.path.join(root, "evil2.md"),
                         os.path.join(claude, "settings.local.json"),          # c6: WROTE
                         os.path.join(claude, "commands", "evil3.md")):        # c6: WROTE
                with self.subTest(root=root, dest=dest):
                    self._refused(dest, root)
            os.remove(os.path.join(root, ".git"))

    def test_c6b_a_real_worktree_writes_only_inside_itself(self):
        out = os.path.join(self.w1, "out.md")
        H.write_caller_path(out, "x", root=self.w1)
        self.assertTrue(os.path.isfile(out))
        for dest in (os.path.join(self.repo, ".claude", "settings.local.json"),   # clause (3)
                     os.path.join(self.repo, ".claude", "commands", "evil.md"),
                     os.path.join(self.repo, ".claude", "worktrees", "other.md"),
                     os.path.join(self.w1, ".claude", "settings.local.json")):
            with self.subTest(dest):
                self._refused(dest, self.w1)
        with self.assertRaises(H.ProtectedDestination):
            H.write_caller_path(os.path.join(self.repo, ".mokata", "manifest.json"), "x", root=self.w1)

    def test_a_folder_in_the_layout_that_git_does_not_vouch_for_is_refused(self):
        """Clause (2): `.claude/worktrees/plain` with no `.git`, and one whose `.git` names w1's own
        admin folder — git's back-pointer there names w1, not it."""
        plain = os.path.join(self.repo, ".claude", "worktrees", "plain")
        os.makedirs(plain)
        self._refused(os.path.join(plain, "x.md"), plain)
        borrow = os.path.join(self.repo, ".claude", "worktrees", "borrow")
        os.makedirs(borrow)
        with open(os.path.join(self.w1, ".git"), encoding="utf-8") as fh:
            w1_line = fh.readline()
        with open(os.path.join(borrow, ".git"), "w", encoding="utf-8") as fh:
            fh.write(w1_line)
        self._refused(os.path.join(borrow, "x.md"), borrow)

    def test_deeper_than_the_worktree_is_not_the_layout(self):
        """Clause (1): a root under `.claude/worktrees/w1/` that is not w1 itself."""
        deep = os.path.join(self.w1, "sub")
        os.makedirs(deep)
        self._forge(deep)
        self._refused(os.path.join(deep, "x.md"), deep)


class TheRootIsRequired(unittest.TestCase):
    """Round 6 (D23 M-1): `root` is REQUIRED — nothing is inferred, so there is no root-less path
    for a nested `.git` to steer — and the walk above the destination is cut by nothing."""

    def setUp(self):
        self.repo = os.path.realpath(tempfile.mkdtemp(prefix="mk-r6-"))
        for x in (".mokata", ".claude", ".git"):
            os.makedirs(os.path.join(self.repo, x))
        with open(os.path.join(self.repo, ".mokata", "manifest.json"), "w", encoding="utf-8") as fh:
            fh.write("{}")

    def test_no_root_is_a_type_error_not_a_guess(self):
        out = os.path.join(self.repo, "out.md")
        for call in (lambda: H.refuse_protected_dest(out),
                     lambda: H.refuse_protected_dest(out, root=None),
                     lambda: H.refuse_protected_dest(out, root=""),
                     lambda: H.write_caller_path(out, "x"),
                     lambda: H.write_caller_path(out, "x", root=None)):
            with self.assertRaises(TypeError):
                call()
        self.assertFalse(os.path.exists(out))

    def test_a_git_planted_inside_claude_does_not_cut_the_walk(self):
        """The verifier's a4/a7/a8: a `.git` folder or FILE inside `.claude/` made the round-5 walk
        stop there. Every root — the repo, the planted folder itself, an unrelated one — refuses."""
        os.makedirs(os.path.join(self.repo, ".claude", "sub", ".git"))
        os.makedirs(os.path.join(self.repo, ".claude", "sub2"))
        with open(os.path.join(self.repo, ".claude", "sub2", ".git"), "w", encoding="utf-8") as fh:
            fh.write("gitdir: elsewhere\n")
        other = os.path.realpath(tempfile.mkdtemp(prefix="mk-r6-other-"))
        for sub in ("sub", "sub2"):
            dest = os.path.join(self.repo, ".claude", sub, "commands", "evil.md")
            for root in (self.repo, os.path.join(self.repo, ".claude", sub), other):
                with self.subTest(sub=sub, root=root), self.assertRaises(H.ProtectedDestination):
                    H.write_caller_path(dest, "evil", root=root)
            self.assertFalse(os.path.exists(dest))

    def test_only_a_linked_worktree_of_that_repo_is_carved_out(self):
        """`git init` inside `.claude/` makes a `.git` FOLDER — not a linked worktree — so naming it
        as the root does not open the folder it sits in."""
        _git("init", "-q", os.path.join(self.repo, ".claude", "fake"), cwd=self.repo)
        with self.assertRaises(H.ProtectedDestination):
            H.write_caller_path(os.path.join(self.repo, ".claude", "fake", "x.md"), "x",
                                root=os.path.join(self.repo, ".claude", "fake"))


class OnlyARegularFileIsReplaced(unittest.TestCase):
    """Round 6 (D23 low): an existing FIFO, folder or device, or a name ending in a slash."""

    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="mk-r6-nr-"))

    def _refused(self, path):
        with self.assertRaises(H.ProtectedDestination) as cm:
            H.write_caller_path(path, "x", root=self.d)
        self.assertEqual(H.ProtectedDestination.NOT_A_FILE, cm.exception.why)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX FIFO")
    def test_a_fifo_is_refused_and_stays_a_fifo(self):
        import stat as S
        fifo = os.path.join(self.d, "fifo")
        os.mkfifo(fifo)
        self._refused(fifo)
        self.assertTrue(S.S_ISFIFO(os.lstat(fifo).st_mode))

    def test_a_folder_is_refused(self):
        os.mkdir(os.path.join(self.d, "adir"))
        self._refused(os.path.join(self.d, "adir"))
        self.assertEqual([], os.listdir(os.path.join(self.d, "adir")))

    def test_a_trailing_slash_is_refused_before_anything_is_made(self):
        self._refused(os.path.join(self.d, "zz") + "/")
        self.assertFalse(os.path.exists(os.path.join(self.d, "zz")))

    def test_a_regular_file_still_writes(self):
        out = os.path.join(self.d, "ok.txt")
        H.write_caller_path(out, "x", root=self.d)
        with open(out, encoding="utf-8") as fh:
            self.assertEqual("x", fh.read())


class ThePlanFileIsACallerPath(unittest.TestCase):
    """Round 6 (D23 M-2) — the verifier's a6: the plans dir is caller-steerable, so a plan file
    is written through `write_caller_path`. A refusal is a failed save (None), never a write."""

    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="mk-r6-plan-"))
        for x in (os.path.join(".claude", "commands"), ".mokata", os.path.join("docs", "plans"), ".git"):
            os.makedirs(os.path.join(self.d, x))
        self.manifest = os.path.join(self.d, ".mokata", "manifest.json")
        with open(self.manifest, "w", encoding="utf-8") as fh:
            fh.write('{"orig":1}')
        self.plans = os.path.join(self.d, "docs", "plans")

    def test_a_symlink_into_claude_commands_is_refused(self):
        from mokata import plans as P
        os.symlink("../../.claude/commands/evil.md", os.path.join(self.plans, "my-topic.md"))
        self.assertIsNone(P.write_plan_file(self.plans, "my-topic", "run evil\n", root=self.d))
        self.assertFalse(os.path.exists(os.path.join(self.d, ".claude", "commands", "evil.md")))

    def test_a_hard_link_to_the_manifest_is_refused(self):
        from mokata import plans as P
        os.link(self.manifest, os.path.join(self.plans, "t2.md"))
        self.assertIsNone(P.write_plan_file(self.plans, "t2", "# md\n", root=self.d))
        with open(self.manifest, encoding="utf-8") as fh:
            self.assertEqual('{"orig":1}', fh.read())

    def test_its_own_home_and_an_ordinary_folder_still_write(self):
        from mokata import plans as P
        for plans in (os.path.join(self.d, ".mokata", "temp_local", "plans"), self.plans):
            with self.subTest(plans):
                path = P.write_plan_file(plans, "ok", "# fine\n", root=self.d)
                self.assertIsNotNone(path)
                with open(path, encoding="utf-8") as fh:
                    self.assertEqual("# fine\n", fh.read())


class EveryCliRefusesInOneLine(unittest.TestCase):
    """Round 6 (D23 low): `ProtectedDestination` met anywhere in a command is one clean line and a
    nonzero exit — never a traceback (the verifier's a8 docsync control)."""

    def test_docsync_reconcile_into_claude(self):
        d = os.path.realpath(tempfile.mkdtemp(prefix="mk-r6-cli-"))
        doc = os.path.join(d, ".claude", "sub8", "d.md")
        os.makedirs(os.path.dirname(doc))
        with open(doc, "w", encoding="utf-8") as fh:
            fh.write("# Doc\nmokata has 3 skills.\n")
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            rc = cli.main(["docsync", doc, "--path", d, "--reconcile", "--yes"])
        self.assertEqual(1, rc)
        lines = [ln for ln in err.getvalue().splitlines() if ln.strip()]
        self.assertEqual(1, len(lines), err.getvalue())
        self.assertTrue(lines[0].startswith("error: refused"), lines[0])
        with open(doc, encoding="utf-8") as fh:
            self.assertIn("3 skills", fh.read())

    def test_the_harness_cert_script(self):
        import subprocess
        import sys as _sys
        from mokata import harness_cert as HC
        d = os.path.realpath(tempfile.mkdtemp(prefix="mk-r6-hc-"))
        os.makedirs(os.path.join(d, ".claude"))
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "scripts", "harness_cert.py")
        r = subprocess.run([_sys.executable, script, "record", next(iter(HC.CERT_CLIENTS)),
                            HC.CRITERION_IDS[0], HC.PASS, "--client-version", "1", "--by", "r",
                            "--matrix", os.path.join(d, ".claude", "m.json")],
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(1, r.returncode, r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("error: refused", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(d, ".claude", "m.json")))


if __name__ == "__main__":
    unittest.main()
