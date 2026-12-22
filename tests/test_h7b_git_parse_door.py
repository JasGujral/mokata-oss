"""0.0.32 H7b round 1, F1 — the CLASS: the user's and the system's git config never change what
mokata parses out of git (`mokata.git_parse`, the parse door).

The verifier's instance: `diff.suppressBlankEmpty=true` in `~/.gitconfig` makes git print a BARE
empty line for a blank context line; `diffs.parse_unified` skipped it, and every line after a blank
was mis-numbered. Seven pinned keys did not cover it, and a list of pins never will.

The cells:
  * `SuppressBlankEmpty` — the verifier's probe (RED on 9b40d82, `0032-evidence/H7b/r1-F1-*.txt`).
  * `AHostileHomeChangesNoAnswer` — every parse call, run under a hostile global AND system config
    (`HOSTILE`: diff, status, log, grep, colour, quoting keys) and a hostile `GIT_CONFIG_PARAMETERS`,
    answers byte-for-byte what it answers under an empty one.
  * `ABrokenConfigIsNeverRead` — the same calls under a global and system config git cannot even
    PARSE. git dies on a config file it reads, so an identical answer proves the file was never
    read — for every key there is, including one git adds next year (no list to keep current).
  * `TheMeaningKeysStillCount` — what the door deliberately keeps: the user's `core.excludesFile`
    still hides what it hides, and `safe.directory` is honoured (a dubious-owner repo is read).
  * r2, the designed matrix (verifier F1'/F2'/F3', RED on 95d8aa8,
    `0032-evidence/H7b/r2-*-red-on-95d8aa8.txt`); the door's answer must equal the USER's own git:
      - `AFilterDriverStillApplies` — an LFS-style clean/smudge driver in the user's global config:
        a filter-managed file is not shown modified.
      - `TheRepoConfigOutranksTheUsers` — a repo-local `core.autocrlf` and `core.excludesFile`
        beat the user's conflicting global ones; an `includeIf` that applies is resolved.
      - `TheSanitisedGlobal` — the synthesised file: meaning keys only, private, outside HOME,
        cached per config stamp (one `git config` read), deleted at exit.
      - `AWorktreeWithUntrackedWorkIsKept` — the dirtiness probe that decides a worktree DELETE
        goes through the door with every under-reporting option stated.
  * `EveryGitCallIsClassified` — every git spawn in `src/` (a list or tuple argv headed by `"git"`
    or by a name bound to git, at function OR module level, or a shell string starting `git `) is
    built by the door or inside a declared `git_parse.USER_FACING` function; a function that
    builds the door's argv also passes its env. `ThePlantedShapesAreSeen` plants one of each.
  * `TheParserReadsHunksByCount` — the parser half: a bare empty line inside a hunk is blank context
    (the repo's OWN config can still set the key), a removed `-- x` line is a hunk line.
"""
import ast
import os
import shutil
import tempfile
import unittest
from unittest import mock

import _support  # noqa: F401
import _h7a_probe as H
from mokata.ide import diffs as D

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")

#: Keys that shape git's OUTPUT. Adding one here needs no product change — that is the claim.
HOSTILE = {
    "diff.suppressBlankEmpty": "true", "diff.noprefix": "true", "diff.mnemonicPrefix": "true",
    "diff.srcPrefix": "SRC/", "diff.dstPrefix": "DST/", "diff.relative": "true",
    "diff.renames": "copies", "diff.algorithm": "patience", "diff.context": "0",
    "diff.interHunkContext": "9", "diff.indentHeuristic": "false", "diff.orderFile": "/nonexistent",
    "diff.ignoreSubmodules": "all", "diff.colorMoved": "zebra", "diff.wsErrorHighlight": "all",
    "color.ui": "always", "color.diff": "always", "color.status": "always", "color.grep": "always",
    "core.quotePath": "false", "core.pager": "rev", "core.abbrev": "4",
    "status.short": "true", "status.branch": "true", "status.showUntrackedFiles": "no",
    "status.relativePaths": "false", "status.renames": "copies", "status.aheadBehind": "false",
    "log.showSignature": "true", "log.decorate": "full", "log.abbrevCommit": "true",
    "log.date": "relative", "format.pretty": "oneline", "grep.lineNumber": "false",
    "grep.fullName": "false", "grep.patternType": "perl", "grep.column": "true",
    "grep.extendedRegexp": "true", "core.whitespace": "cr-at-eol",
}


def _write_config(path, settings):
    with open(path, "w", encoding="utf-8") as fh:
        for key, value in settings.items():
            section, name = key.rsplit(".", 1)
            fh.write("[%s]\n\t%s = %s\n" % (section, name, value))
    return path


class _Fixture(unittest.TestCase):
    """A repo with blank lines in context, a modification, an untracked file, a rename, a non-ASCII
    name and a subdirectory, and a feature branch — every shape the hostile keys reshape."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="h7b-door-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo, self.home = os.path.join(self.tmp, "repo"), os.path.join(self.tmp, "home")
        os.makedirs(self.repo)
        os.makedirs(self.home)
        H.pin_process(self, self.home)
        H.git(self.repo, "init", "-q", "-b", "main")
        H.commit_file(self.repo, "a.txt", "a\n\nb\nc\n\nd\n")
        H.commit_file(self.repo, "sub/old.txt", "one\ntwo\nthree\nfour\n")
        H.commit_file(self.repo, "café.txt", "x\n")
        self.base = H.git(self.repo, "rev-parse", "HEAD").stdout.strip()
        H.git(self.repo, "checkout", "-q", "-b", "feature")
        H.git(self.repo, "mv", "sub/old.txt", "sub/new.txt")
        H.commit_file(self.repo, "a.txt", "a\n\nb\nC\n\nd\n", "f")
        self.head = H.git(self.repo, "rev-parse", "HEAD").stdout.strip()
        with open(os.path.join(self.repo, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("a\n\nB\nC\n\nd\n")
        with open(os.path.join(self.repo, "café.txt"), "w", encoding="utf-8") as fh:
            fh.write("y\n")
        with open(os.path.join(self.repo, "sub", "untracked.txt"), "w", encoding="utf-8") as fh:
            fh.write("u\n")


def _answers(repo, base, head):
    """Every parse call, one answer each (the git-calling modules' readers)."""
    from mokata import harness_setup, live_context, project, session_worktrees, test_ids, tour
    from mokata.cli_commands import knowledge
    from mokata.explain import bundle
    from mokata.ide import imagediff, review_context
    from mokata.knowledge import freshness_git
    from mokata.memory import grounding, intentions
    return {
        "diffs.live": D.live(repo).facts(),
        "diffs.refs": D.refs(repo, base, head).facts(),
        "diffs.show_text": D.show_text(repo, head, "a.txt"),
        "session_worktrees.worktree_changes": session_worktrees.worktree_changes(repo, base),
        "session_worktrees._git_bytes": session_worktrees._git_bytes(
            repo, "status", "--porcelain=v2", "-z", "--untracked-files=all"),
        "live_context.git_line": live_context.git_line(repo),
        "intentions.session_signals": repr(intentions.session_signals(repo)),
        "freshness_git.changed": freshness_git.git_changed_since(repo, base),
        "freshness_git.untracked": freshness_git.git_untracked(repo),
        "test_ids.tracked_ending": test_ids.tracked_ending(repo, "new.txt"),
        "grounding.resolve_shas": grounding.resolve_shas([base, "f" * 40], repo),
        "grounding._is_ancestor": grounding._is_ancestor(repo, base),
        "tour._git_pages": list(tour._git_pages(repo)),
        "bundle._git_z": bundle._git_z(repo, "diff", base),
        "review_context._streamed": review_context._streamed(repo, ["log", "-p", "-2"]),
        "imagediff._git_size": imagediff._git_size(repo, head, "a.txt"),
        "knowledge._git_changed_files": knowledge._git_changed_files(repo, base),
        "project._default_git": project._default_git(["log", "-1", "--stat"], repo),
        "harness_setup.local_settings_ignored": harness_setup.local_settings_ignored(repo),
    }


class SuppressBlankEmpty(_Fixture):
    """The verifier's probe: blank context lines keep their numbers under the user's key."""

    def test_every_line_keeps_its_number(self):
        with H.user_gitconfig(self.home, {"diff.suppressBlankEmpty": "true"}):
            ds = D.live(self.repo)
        f = [x for x in ds.files if x.path == "a.txt"][0]
        got = [(ln.op, ln.old, ln.new, ln.text) for h in f.hunks for ln in h.lines]
        self.assertIn((" ", 2, 2, ""), got, "the blank line 2 is context")
        self.assertIn(("-", 3, None, "b"), got, "b is line 3, not 2")
        self.assertIn((" ", 5, 5, ""), got, "the blank line 5 is context")
        self.assertIn((" ", 6, 6, "d"), got, "d is line 6")


class AHostileHomeChangesNoAnswer(_Fixture):
    def test_byte_identical(self):
        clean = _answers(self.repo, self.base, self.head)
        hostile = _write_config(os.path.join(self.home, "hostile.gitconfig"), HOSTILE)
        params = " ".join("'%s'='%s'" % kv for kv in HOSTILE.items())
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": hostile, "GIT_CONFIG_SYSTEM": hostile,
                                          "GIT_CONFIG_PARAMETERS": params}):
            os.environ.pop("GIT_CONFIG_NOSYSTEM", None)
            got = _answers(self.repo, self.base, self.head)
        self.assertTrue(clean["diffs.live"]["files"], "the fixture has changes to reshape")
        for name in clean:
            self.assertEqual(got[name], clean[name], name)

    def test_the_hostile_config_bites_a_plain_git(self):
        """Anti-vacuity: the same config DOES change git's output when git is let read it."""
        hostile = _write_config(os.path.join(self.home, "hostile.gitconfig"), HOSTILE)
        plain = H.git(self.repo, "diff", self.base).stdout
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": hostile}):
            import subprocess
            bitten = subprocess.run(["git", "-C", self.repo, "diff", self.base],
                                    capture_output=True, text=True, stdin=subprocess.DEVNULL,
                                    env=_support.child_env(dict(os.environ))).stdout
        self.assertNotEqual(plain, bitten)


class ABrokenConfigIsNeverRead(_Fixture):
    def test_unparseable_global_and_system(self):
        clean = _answers(self.repo, self.base, self.head)
        broken = os.path.join(self.home, "broken.gitconfig")
        with open(broken, "w", encoding="utf-8") as fh:
            fh.write("[diff\n\tthis is = not [ a config\n")
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": broken,
                                          "GIT_CONFIG_SYSTEM": broken}):
            os.environ.pop("GIT_CONFIG_NOSYSTEM", None)
            got = _answers(self.repo, self.base, self.head)
            import subprocess
            plain = subprocess.run(["git", "-C", self.repo, "status"], capture_output=True,
                                   stdin=subprocess.DEVNULL,
                                   env=_support.child_env(dict(os.environ)))
        self.assertNotEqual(plain.returncode, 0, "anti-vacuity: a git that reads it dies")
        for name in clean:
            self.assertEqual(got[name], clean[name], name)


class TheMeaningKeysStillCount(_Fixture):
    def test_the_users_excludes_file_still_hides(self):
        from mokata import session_worktrees
        ignore = os.path.join(self.home, "global-ignore")
        with open(ignore, "w", encoding="utf-8") as fh:
            fh.write("untracked.txt\n")
        cfg = _write_config(os.path.join(self.home, "u.gitconfig"),
                            {"core.excludesFile": ignore, "diff.noprefix": "true"})
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": cfg}):
            files = session_worktrees.worktree_changes(self.repo, self.base)["files"]
        self.assertNotIn("sub/untracked.txt", [f["path"] for f in files])

    def test_safe_directory_rides_the_global_file_not_the_command_line(self):
        from mokata import git_parse
        cfg = _write_config(os.path.join(self.home, "u.gitconfig"),
                            {"safe.directory": "/srv/shared", "diff.noprefix": "true"})
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": cfg}):
            argv = git_parse.argv(self.repo, "status")
            path = git_parse.env(self.repo)["GIT_CONFIG_GLOBAL"]
        self.assertEqual(argv, ["git", "-C", self.repo, "status"], "no `-c`: command scope "
                                                                     "outranks the repo")
        with open(path, encoding="utf-8") as fh:
            body = fh.read()
        self.assertIn('directory = "/srv/shared"', body)
        self.assertNotIn("noprefix", body)

    def test_a_user_marked_safe_dubious_repo_is_read(self):
        from mokata import live_context
        cfg = _write_config(os.path.join(self.home, "u.gitconfig"),
                            {"safe.directory": os.path.realpath(self.repo)})
        with mock.patch.dict(os.environ, {"GIT_TEST_ASSUME_DIFFERENT_OWNER": "1"}):
            refused = live_context.git_line(self.repo)
            with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": cfg}):
                read = live_context.git_line(self.repo)
        self.assertIsNone(refused, "anti-vacuity: an unmarked dubious repo is refused")
        self.assertIsNotNone(read, "the user's global safe.directory is honoured")

    def test_the_parse_env_reads_no_global_or_system(self):
        from mokata import git_parse
        env = git_parse.env(self.repo, {"GIT_CONFIG_PARAMETERS": "'a.b'='c'",
                                        "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "a.b",
                                        "PATH": "/p", "GIT_DIR": "/d"})
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], os.devnull, "nothing to forward: no file")
        self.assertEqual(env["GIT_CONFIG_SYSTEM"], os.devnull)
        self.assertEqual(env["GIT_CONFIG_NOSYSTEM"], "1")
        for gone in ("GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0"):
            self.assertNotIn(gone, env)
        self.assertEqual((env["PATH"], env["GIT_DIR"]), ("/p", "/d"))


def _users_git(repo, *args):
    """What the USER's own git says, under the config `os.environ` points at now."""
    import subprocess
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, env=_support.child_env(dict(os.environ))).stdout


def _modified(repo):
    """Every path the parse door reports as changed, from three of its readers."""
    from mokata import live_context, session_worktrees
    live = sorted(f.path for f in D.live(repo).files)
    status = session_worktrees._git_bytes(repo, "status", "--porcelain=v1", "-z",
                                          "--untracked-files=all")[1].decode("utf-8")
    return {"diffs.live": live,
            "session_worktrees status": sorted(e[3:] for e in status.split("\0") if e),
            "live_context.git_line": live_context.git_line(repo)}


def _rewrite(path, data):
    """A fresh write of `data` (bytes) with a new mtime, so git must re-read the file."""
    import time
    with open(path, "wb") as fh:
        fh.write(data)
    later = time.time() + 5
    os.utime(path, (later, later))


class _Plain(unittest.TestCase):
    """A one-commit repo and a private HOME, the process pinned (no global or system config)."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="h7b-r2-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo, self.home = os.path.join(self.tmp, "repo"), os.path.join(self.tmp, "home")
        os.makedirs(self.repo)
        os.makedirs(self.home)
        H.pin_process(self, self.home)
        H.git(self.repo, "init", "-q", "-b", "main")
        H.commit_file(self.repo, "keep.txt", "k\n")

    def user_global(self, settings):
        return mock.patch.dict(os.environ, {
            "GIT_CONFIG_GLOBAL": _write_config(os.path.join(self.home, "user.gitconfig"),
                                               settings)})


class AFilterDriverStillApplies(_Plain):
    """F1': `git lfs install` puts `filter.lfs.clean/smudge/process/required` in ~/.gitconfig. A
    door that drops them shows every filter-managed file as modified."""

    DRIVER = {"filter.up.clean": "tr a-z A-Z", "filter.up.smudge": "tr A-Z a-z",
              "filter.up.required": "true"}

    def test_a_filter_managed_file_is_not_modified(self):
        H.commit_file(self.repo, ".gitattributes", "*.dat filter=up\n")
        with open(os.path.join(self.repo, "big.dat"), "w", encoding="utf-8") as fh:
            fh.write("hello\n")
        H.git(self.repo, *[x for k, v in self.DRIVER.items() for x in ("-c", "%s=%s" % (k, v))],
              "add", "big.dat")
        H.git(self.repo, "commit", "-q", "-m", "dat")
        _rewrite(os.path.join(self.repo, "big.dat"), b"hello\n")
        bare = _users_git(self.repo, "status", "--porcelain")
        self.assertIn("big.dat", bare, "anti-vacuity: without the driver git calls it modified")
        with self.user_global(self.DRIVER):
            self.assertEqual(_users_git(self.repo, "status", "--porcelain"), "",
                             "the user's own git: clean")
            got = _modified(self.repo)
        self.assertEqual(got["diffs.live"], [])
        self.assertEqual(got["session_worktrees status"], [])
        self.assertNotIn("modified", got["live_context.git_line"] or "")


class TheRepoConfigOutranksTheUsers(_Plain):
    """F2': the user's meaning keys sit in the GLOBAL scope, below the repo's own config — exactly
    where the user's own git puts them. Round 1's `-c` (command scope) outranked the repo."""

    def _crlf(self, *conf):
        """A CRLF file committed as LF under `input`, then re-written byte-for-byte (same size, so
        git must compare CONTENT, through the conversion the config in force says)."""
        path = os.path.join(self.repo, "crlf.txt")
        _rewrite(path, b"a\r\nb\r\n")
        H.git(self.repo, *conf, "add", "crlf.txt")
        H.git(self.repo, "commit", "-q", "-m", "crlf")
        self.assertEqual(H.git(self.repo, "show", "HEAD:crlf.txt").stdout, "a\nb\n")
        _rewrite(path, b"a\r\nb\r\n")

    def test_repo_local_autocrlf_beats_the_users_global(self):
        H.git(self.repo, "config", "core.autocrlf", "input")
        self._crlf()
        with self.user_global({"core.autocrlf": "false"}):
            users = _users_git(self.repo, "status", "--porcelain")
            got = _modified(self.repo)
            bitten = _users_git(self.repo, "-c", "core.autocrlf=false", "status", "--porcelain")
        self.assertIn("crlf.txt", bitten, "anti-vacuity: the global's value WOULD show it")
        self.assertEqual(users, "", "the user's own git: the repo's `input` wins")
        self.assertEqual(got["diffs.live"], [])
        self.assertEqual(got["session_worktrees status"], [])

    def test_repo_local_excludes_file_beats_the_users_global(self):
        local, glob = os.path.join(self.tmp, "local-ignore"), os.path.join(self.home, "g-ignore")
        with open(local, "w", encoding="utf-8") as fh:
            fh.write("a.tmp\n")
        with open(glob, "w", encoding="utf-8") as fh:
            fh.write("a.log\n")
        H.git(self.repo, "config", "core.excludesFile", local)
        for name in ("a.tmp", "a.log"):
            with open(os.path.join(self.repo, name), "w", encoding="utf-8") as fh:
                fh.write("x\n")
        with self.user_global({"core.excludesFile": glob}):
            users = _users_git(self.repo, "status", "--porcelain")
            got = _modified(self.repo)
        self.assertEqual(users, "?? a.log\n", "the user's own git: the repo's list wins")
        self.assertEqual(got["session_worktrees status"], ["a.log"])
        self.assertIn("a.log", got["diffs.live"])
        self.assertNotIn("a.tmp", got["diffs.live"])

    def test_an_include_if_that_applies_is_resolved(self):
        inc = _write_config(os.path.join(self.home, "work.gitconfig"), {"core.autocrlf": "input"})
        cfg = os.path.join(self.home, "user.gitconfig")
        with open(cfg, "w", encoding="utf-8") as fh:
            fh.write('[includeIf "gitdir:%s/"]\n\tpath = %s\n' % (self.repo, inc))
        self._crlf("-c", "core.autocrlf=input")
        self.assertIn("crlf.txt", _users_git(self.repo, "status", "--porcelain"), "anti-vacuity")
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": cfg}):
            self.assertEqual(_users_git(self.repo, "status", "--porcelain"), "")
            self.assertEqual(_modified(self.repo)["diffs.live"], [])


class TheSanitisedGlobal(_Plain):
    def _file(self):
        from mokata import git_parse
        return git_parse.env(self.repo)["GIT_CONFIG_GLOBAL"]

    def test_meaning_keys_only_private_and_outside_home(self):
        settings = dict(HOSTILE)
        settings.update({"core.autocrlf": "input", "core.excludesFile": "~/g-ignore",
                         "filter.lfs.process": "git-lfs filter-process", "lfs.fetchexclude": "x",
                         "safe.directory": "/srv/a"})
        with self.user_global(settings):
            path = self._file()
        with open(path, encoding="utf-8") as fh:
            body = fh.read()
        for want in ('autocrlf = "input"', 'excludesfile = "%s"' % os.path.join(
                os.path.expanduser("~"), "g-ignore"), '[filter "lfs"]',
                'process = "git-lfs filter-process"', 'fetchexclude = "x"',
                'directory = "/srv/a"'):
            self.assertIn(want, body)
        for key in HOSTILE:
            self.assertNotIn(key.rsplit(".", 1)[1].lower() + " =", body.lower(), key)
        self.assertFalse(os.path.realpath(path).startswith(os.path.realpath(self.home) + os.sep),
                         "never under the user's HOME")
        if os.name == "posix":
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            self.assertEqual(os.stat(os.path.dirname(path)).st_mode & 0o777, 0o700)

    def test_one_read_per_config_stamp(self):
        import subprocess
        from mokata import git_parse
        real, reads = subprocess.run, []

        def counting(argv, *a, **k):
            if list(argv[3:5]) == ["config", "--show-scope"]:
                reads.append(argv)
            return real(argv, *a, **k)
        cfg = os.path.join(self.home, "user.gitconfig")
        with self.user_global({"core.autocrlf": "input"}), \
                mock.patch.object(subprocess, "run", counting):
            first = git_parse.env(self.repo)["GIT_CONFIG_GLOBAL"]
            again = git_parse.env(self.repo)["GIT_CONFIG_GLOBAL"]
            self.assertEqual((first, len(reads)), (again, 1), "cached: one read")
            with open(cfg, "a", encoding="utf-8") as fh:
                fh.write("[core]\n\teol = lf\n")
            edited = git_parse.env(self.repo)["GIT_CONFIG_GLOBAL"]
        self.assertEqual(len(reads), 2, "an edited global config is read again")
        with open(edited, encoding="utf-8") as fh:
            self.assertIn('eol = "lf"', fh.read())

    def test_removed_by_a_temp_cleaner_it_is_written_again(self):
        with self.user_global({"core.autocrlf": "input"}):
            path = self._file()
            os.remove(path)
            self.assertEqual(self._file(), path)
            self.assertTrue(os.path.exists(path))

    def test_deleted_when_the_process_exits(self):
        import subprocess
        import sys
        code = ("import sys; sys.path.insert(0, %r)\nfrom mokata import git_parse\n"
                "print(git_parse.env(%r)['GIT_CONFIG_GLOBAL'])\n" % (os.path.normpath(SRC),
                                                                       self.repo))
        with self.user_global({"core.autocrlf": "input"}):
            out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                                 stdin=subprocess.DEVNULL,
                                 env=_support.child_env(dict(os.environ))).stdout.strip()
        self.assertTrue(out.endswith(".gitconfig"), out)
        self.assertFalse(os.path.exists(out))
        self.assertFalse(os.path.exists(os.path.dirname(out)))

    def test_render_quotes_every_value(self):
        from mokata import git_parse
        text = git_parse.render([("filter.a b.clean", 'sh -c "x \\ y"\tz'),
                                 ("filter.a b.required", None), ("core.eol", " lf ")])
        cfg = os.path.join(self.home, "r.gitconfig")
        with open(cfg, "w", encoding="utf-8") as fh:
            fh.write(text)
        got = _users_git(self.repo, "config", "--file", cfg, "--null", "--list")
        self.assertEqual(got.split("\0")[:3], ['filter.a b.clean\nsh -c "x \\ y"\tz',
                                                "filter.a b.required", "core.eol\n lf "])


class AWorktreeWithUntrackedWorkIsKept(_Plain):
    """F3': `WorktreeManager.remove` deletes a worktree whose `git status --porcelain` is empty. A
    user's `status.showUntrackedFiles=no` emptied it with untracked work present: data loss."""

    def test_untracked_work_under_a_hostile_config_is_not_removed(self):
        from mokata.worktree import WorktreeManager
        mgr = WorktreeManager(self.repo)
        wt = mgr.create("h7b-r2")
        self.assertIsNotNone(wt)
        with open(os.path.join(wt.path, "notes.txt"), "w", encoding="utf-8") as fh:
            fh.write("unsaved work\n")
        with self.user_global({"status.showUntrackedFiles": "no", "status.short": "true"}):
            self.assertEqual(_users_git(wt.path, "status", "--porcelain"), "",
                             "anti-vacuity: the user's own git hides it")
            res = mgr.remove(wt)
            changed = mgr.is_changed(wt) if os.path.isdir(wt.path) else None
        self.assertTrue(os.path.exists(os.path.join(wt.path, "notes.txt")), "the work is gone")
        self.assertEqual((res.removed, res.changed, changed), (False, True, True))
        mgr.remove(wt, force=True)

    def test_the_probe_states_every_under_reporting_option(self):
        from mokata import worktree as W
        seen = []
        mgr = W.WorktreeManager(self.repo, git=lambda a, cwd=None: seen.append(a) or
                                W.GitResult(0, ""))
        mgr.is_changed(W.Worktree("x", self.repo))
        self.assertIn("--untracked-files=all", seen[0])
        self.assertIn("--ignore-submodules=none", seen[0])
        self.assertIs(W.WorktreeManager(self.repo)._probe_git, W._parse_git)


_SPAWNERS = {"run", "Popen", "call", "check_call", "check_output", "system", "popen",
             "getoutput", "getstatusoutput", "run_jobbed", "shell_line"}
_GIT = ("git", "git.exe")


def _fold(node):
    """The string a constant expression folds to (`"gi" + "t"`), else None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = _fold(node.left), _fold(node.right)
        return a + b if a is not None and b is not None else None
    return None


def _names_bound_to_git(tree):
    """Every name assigned git: a constant (`"git"`, `"gi" + "t"`) or `shutil.which("git")`."""
    out = {"git"}
    for n in ast.walk(tree):
        if not isinstance(n, (ast.Assign, ast.AnnAssign)) or n.value is None:
            continue
        v = n.value
        if isinstance(v, ast.Call) and v.args and (
                getattr(v.func, "attr", None) == "which" or getattr(v.func, "id", None) == "which"):
            v = v.args[0]
        if _fold(v) in _GIT:
            for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                if isinstance(t, ast.Name):
                    out.add(t.id)
    return out


def _is_git_argv(node, names):
    """A list or tuple whose head is the git program: a literal or a name bound to git."""
    if not isinstance(node, (ast.List, ast.Tuple)) or not node.elts:
        return False
    head = node.elts[0]
    return _fold(head) in _GIT or (isinstance(head, ast.Name) and head.id in names)


def _is_git_shell(node):
    """A spawn whose first argument is a shell string starting `git ` (plain or f-string)."""
    if not isinstance(node, ast.Call) or not node.args:
        return False
    name = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
    if name not in _SPAWNERS:
        return False
    first = node.args[0]
    if isinstance(first, ast.JoinedStr) and first.values:
        first = first.values[0]
    text = _fold(first)
    return text is not None and text.split(None, 1)[:1] in (["git"], ["git.exe"])


def _not_an_argv(parent, node):
    """A git-headed tuple that is no argv: a membership test (`x in ("git", "git.exe")`) or the
    right side of an unpacking (`GIT, MCP = "git", "mcp"`)."""
    return isinstance(parent, ast.Compare) or (
        isinstance(parent, ast.Assign) and parent.value is node
        and all(isinstance(t, (ast.Tuple, ast.List)) for t in parent.targets))


def _git_spawn_sites(tree):
    """The qualname (`<module>` at module level) enclosing every git spawn in `tree`."""
    names = _names_bound_to_git(tree)
    sites = []

    def walk(node, qual):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                walk(child, (qual + "." if qual != "<module>" else "") + child.name)
            elif isinstance(child, ast.ClassDef):
                walk(child, (qual + "." if qual != "<module>" else "") + child.name)
            else:
                if (_is_git_argv(child, names) and not _not_an_argv(node, child)) \
                        or _is_git_shell(child):
                    sites.append(qual)
                walk(child, qual)
    walk(tree, "<module>")
    return sites


def _functions(tree):
    """(qualname, node) for every function, methods as `Class.method`."""
    out = []

    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out.append((prefix + child.name, child))
                walk(child, prefix + child.name + ".")
            elif isinstance(child, ast.ClassDef):
                walk(child, prefix + child.name + ".")
    walk(tree, "")
    return out


def _calls(node, attr):
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
               and n.func.attr == attr and isinstance(n.func.value, ast.Name)
               and n.func.value.id == "git_parse" for n in ast.walk(node))


def _strays(rel, tree, user_facing):
    """The git spawn sites of one module that are neither the door nor declared user-facing."""
    if rel == "mokata/git_parse.py":
        return [], set()
    sites = set(_git_spawn_sites(tree))
    seen = {(rel, q) for q in sites if (rel, q) in user_facing}
    return sorted("%s:%s" % (rel, q) for q in sites if (rel, q) not in user_facing), seen


class EveryGitCallIsClassified(unittest.TestCase):
    """A STATIC check: it sees a git argv built as a list or tuple (headed by a literal or a name
    bound to git), at function or module level, and a shell string starting `git ` handed to a
    spawn. An argv assembled any other way (`"git -C x".split()`) is not seen."""

    def _sources(self):
        for rel, path in _support.iter_files(os.path.normpath(SRC), _support.SHIPS):
            if rel.endswith(".py"):
                with open(path, encoding="utf-8") as fh:
                    yield rel, ast.parse(fh.read())

    def test_every_git_argv_is_the_door_or_declared_user_facing(self):
        from mokata import git_parse
        stray, seen = [], set()
        for rel, tree in self._sources():
            s, k = _strays(rel, tree, git_parse.USER_FACING)
            stray += s
            seen |= k
        self.assertEqual(stray, [], "a git argv outside the parse door: route it through "
                                    "`git_parse.argv` + `env=git_parse.env(root)`, or declare it "
                                    "in `git_parse.USER_FACING` with the reason it needs the "
                                    "user's config")
        # `Git._argv` builds `[self.exe, …]`, not a git-bound name: it is checked by name instead.
        stale = [k for k in git_parse.USER_FACING
                 if k not in seen and k != ("mokata/git_safe.py", "Git._argv")]
        self.assertEqual(stale, [], "a USER_FACING row names no git call")

    def test_the_door_argv_travels_with_the_door_env(self):
        lonely = []
        for rel, tree in self._sources():
            for qual, fn in _functions(tree):
                if rel != "mokata/git_parse.py" and _calls(fn, "argv") and not _calls(fn, "env"):
                    lonely.append("%s:%s" % (rel, qual))
        # `pinned_argv` builds diffs' argv; its one caller `_git` passes the env.
        self.assertEqual(lonely, ["mokata/ide/diffs.py:pinned_argv"])


class ThePlantedShapesAreSeen(unittest.TestCase):
    """Verifier F4': one new unclassified git spawn of each shape the literal-only check missed.
    Each must be a stray; the door's own call and a non-git argv must not be."""

    PLANTS = {
        "which-name list": "import shutil\ndef f(root):\n    git = shutil.which('git')\n"
                           "    return run([git, '-C', root, 'status'])\n",
        "folded-name list": "def f():\n    g = 'gi' + 't'\n    return run([g, 'log'])\n",
        "tuple": "def f(root):\n    return run(('git', '-C', root, 'status'))\n",
        "module-level list": "_STATUS = ['git', 'status', '--porcelain']\n",
        "shell string": "import subprocess\ndef f():\n"
                        "    return subprocess.run('git -C . log', shell=True)\n",
        "f-string shell": "import os\ndef f(root):\n    os.system(f'git -C {root} status')\n",
        "concatenated list": "def f():\n    return run(['git'] + ['status'])\n",
        "unpacked then run": "def f():\n    a, b = ('git', 'status'), 1\n    return run(a)\n",
    }
    CLEAN = {
        "the door": "from mokata import git_parse\ndef f(root):\n"
                    "    return run(git_parse.argv(root, 'status'), env=git_parse.env(root))\n",
        "another program": "def f(exe):\n    return run([exe, '--version'])\n",
        "a docstring": "def f():\n    'git -C . status is what we run'\n",
        "a membership test": "def f(v):\n    return v in ('git', 'git.exe')\n",
        "a name unpacking": "GIT, MCP = 'git', 'mcp'\n",
    }

    def test_each_plant_is_a_stray(self):
        for shape, src in self.PLANTS.items():
            with self.subTest(shape=shape):
                self.assertTrue(_strays("mokata/planted.py", ast.parse(src), {})[0], shape)

    def test_the_door_and_other_programs_are_not(self):
        for shape, src in self.CLEAN.items():
            with self.subTest(shape=shape):
                self.assertEqual(_strays("mokata/planted.py", ast.parse(src), {})[0], [], shape)


class TheParserReadsHunksByCount(unittest.TestCase):
    def test_bare_empty_line_is_blank_context(self):
        text = ("diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n"
                "@@ -1,4 +1,4 @@\n a\n\n-b\n+B\n c\n")
        lines = [(ln.op, ln.old, ln.new, ln.text) for ln in D.parse_unified(text)[0].hunks[0].lines]
        self.assertEqual(lines, [(" ", 1, 1, "a"), (" ", 2, 2, ""), ("-", 3, None, "b"),
                                 ("+", None, 3, "B"), (" ", 4, 4, "c")])

    def test_removed_dash_dash_line_is_a_hunk_line(self):
        text = ("diff --git a/a.sql b/a.sql\n--- a/a.sql\n+++ b/a.sql\n"
                "@@ -1,2 +1,2 @@\n--- a comment\n+++ added\n x\n")
        lines = [(ln.op, ln.text) for ln in D.parse_unified(text)[0].hunks[0].lines]
        self.assertEqual(lines, [("-", "-- a comment"), ("+", "++ added"), (" ", "x")])


if __name__ == "__main__":
    unittest.main()
