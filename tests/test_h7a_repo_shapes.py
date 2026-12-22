"""0.0.32 H7a (ST-18) — the probe floor, repository shapes: one fixture repo and one probe per shape.

Each probe asserts mokata WORKS (the diff / briefing / signals answer is the right one) or REFUSES
WITH A NAMED MESSAGE (a `note`, never a bare empty answer, never a traceback). "It did not crash" is
not the assertion. Shapes (doc 114 §7.4): empty repo with no commits, a repo mid-rebase, LFS
pointers, sparse checkout, NFC/NFD names (ST-12), Windows reserved names and long paths.

Fixtures are built here, in tmp dirs. A probe that reds on today's tree is NOT in this file: it is a
finding (ST-18), recorded with the lane's evidence for the fixing lane.

Hermetic: `H.pin_process` gives every test a private HOME and no global/system git config, so the
in-process subjects (`diffs.live`, `intentions.session_signals`) answer the same on any runner.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)
import _h7a_probe as H

from mokata.ide import diffs as D
from mokata.memory import intentions as I


class _Shape(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="h7a-shape-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        H.git(self.repo, "init", "-q", "-b", "main")
        H.pin_process(self, self.home)

    def init_mokata(self):
        rc, out = H.mokata(self.repo, self.home, "init", "--yes", "--profile", "minimal")
        self.assertEqual(rc, 0, out)

    def session_start(self):
        rc, out = H.mokata(self.repo, self.home, "status")
        return rc, out

    def paths(self, ds):
        return {f.path: f for f in ds.files}


class EmptyRepoNoCommits(_Shape):
    """A fresh `git init`: no HEAD, nothing committed."""

    def test_live_diff_shows_untracked_work_against_the_empty_tree(self):
        with open(os.path.join(self.repo, "a.py"), "w", encoding="utf-8") as fh:
            fh.write("x = 1\n")
        ds = D.live(self.repo)
        self.assertEqual(ds.note, "", ds.note)
        self.assertIn("a.py", self.paths(ds))
        self.assertEqual(self.paths(ds)["a.py"].status, "added")

    def test_a_staged_file_with_no_head_still_diffs(self):
        with open(os.path.join(self.repo, "b.py"), "w", encoding="utf-8") as fh:
            fh.write("y = 2\n")
        H.git(self.repo, "add", "b.py")
        ds = D.live(self.repo)
        self.assertEqual(ds.note, "", ds.note)
        self.assertIn("b.py", self.paths(ds))

    def test_status_and_doctor_answer_in_words(self):
        self.init_mokata()
        for cmd in ("status", "doctor"):
            rc, out = H.mokata(self.repo, self.home, cmd)
            self.assertEqual(H.named_outcome(rc, out), "", cmd)
            self.assertEqual(rc, 0, out)

    def test_intention_signals_do_not_break_on_no_head(self):
        with open(os.path.join(self.repo, "a.py"), "w", encoding="utf-8") as fh:
            fh.write("x = 1\n")
        sig = I.session_signals(self.repo)
        self.assertIn("a.py", sig.paths)


class MidRebase(_Shape):
    """A rebase stopped on a conflict: HEAD detached, `.git/rebase-merge` present, markers in the file."""

    def setUp(self):
        super().setUp()
        H.commit_file(self.repo, "a.txt", "base\n")
        H.git(self.repo, "checkout", "-q", "-b", "feature")
        H.commit_file(self.repo, "a.txt", "feature\n", "f")
        H.git(self.repo, "checkout", "-q", "main")
        H.commit_file(self.repo, "a.txt", "main\n", "m")
        H.git(self.repo, "checkout", "-q", "feature")
        r = H.git(self.repo, "rebase", "main", check=False)
        self.assertNotEqual(r.returncode, 0, "the fixture must stop mid-rebase")
        self.assertTrue(os.path.isdir(os.path.join(self.repo, ".git", "rebase-merge")))

    def test_live_diff_answers_with_the_conflicted_file(self):
        ds = D.live(self.repo)
        self.assertEqual(ds.note, "", ds.note)
        self.assertIn("a.txt", self.paths(ds))

    def test_branches_listing_does_not_raise(self):
        self.assertIn("main", D.branches(self.repo))

    def test_signals_name_the_changed_path(self):
        sig = I.session_signals(self.repo)
        self.assertIn("a.txt", sig.paths)

    def test_status_answers_in_words(self):
        self.init_mokata()
        rc, out = H.mokata(self.repo, self.home, "status")
        self.assertEqual(H.named_outcome(rc, out), "")
        self.assertEqual(rc, 0, out)


class LfsPointerFiles(_Shape):
    """A tree whose large files are LFS pointers (the smudge filter never ran)."""

    POINTER = "version https://git-lfs.github.com/spec/v1\noid sha256:%s\nsize 734003200\n"

    def setUp(self):
        super().setUp()
        with open(os.path.join(self.repo, ".gitattributes"), "w", encoding="utf-8") as fh:
            fh.write("*.bin filter=lfs diff=lfs merge=lfs -text\n")
        H.commit_file(self.repo, "model.bin", self.POINTER % ("a" * 64), "ptr")

    def test_a_changed_pointer_diffs_as_text_not_as_a_700mb_file(self):
        with open(os.path.join(self.repo, "model.bin"), "w", encoding="utf-8") as fh:
            fh.write(self.POINTER % ("b" * 64))
        ds = D.live(self.repo)
        self.assertEqual(ds.note, "", ds.note)
        f = self.paths(ds)["model.bin"]
        self.assertFalse(f.too_large)
        self.assertGreater(f.added + f.removed, 0)

    def test_status_answers_in_words(self):
        self.init_mokata()
        rc, out = H.mokata(self.repo, self.home, "status")
        self.assertEqual(rc, 0, out)
        self.assertEqual(H.named_outcome(rc, out), "")


class SparseCheckout(_Shape):
    """Cone-mode sparse checkout: most of the tree is not on disk, and is not 'deleted'."""

    def setUp(self):
        super().setUp()
        H.commit_file(self.repo, "keep/a.py", "a = 1\n")
        H.commit_file(self.repo, "skip/b.py", "b = 2\n")
        H.commit_file(self.repo, "skip/deep/c.py", "c = 3\n")
        H.git(self.repo, "sparse-checkout", "set", "--cone", "keep")
        self.assertFalse(os.path.exists(os.path.join(self.repo, "skip", "b.py")))

    def test_files_outside_the_cone_are_not_reported_deleted(self):
        with open(os.path.join(self.repo, "keep", "a.py"), "w", encoding="utf-8") as fh:
            fh.write("a = 2\n")
        ds = D.live(self.repo)
        self.assertEqual(ds.note, "", ds.note)
        self.assertEqual(sorted(self.paths(ds)), ["keep/a.py"])

    def test_signals_name_the_change_in_the_cone_and_nothing_outside_it(self):
        with open(os.path.join(self.repo, "keep", "a.py"), "w", encoding="utf-8") as fh:
            fh.write("a = 2\n")
        sig = I.session_signals(self.repo)
        self.assertEqual(sig.paths, ["keep/a.py"])      # non-vacuous: the one real change, only it

    def test_status_answers_in_words(self):
        self.init_mokata()
        rc, out = H.mokata(self.repo, self.home, "status")
        self.assertEqual(rc, 0, out)


class NfcNfdFilenames(_Shape):
    """ST-12 — a non-ASCII name arrives BYTE-EXACT, in each form. The live diff (which parses with
    `-z`) does; the intention signals (porcelain without `-z`) do not: that probe is a recorded red.

    NFD is probed for real: the fixture repo sets `core.precomposeunicode=false` in its OWN config, so
    git on macOS reports the NFD bytes it finds on disk instead of precomposing them (Linux git never
    precomposes). No normalization on either side of any comparison."""

    def _write(self, form):
        name = unicodedata.normalize(form, "caf\u00e9.py")
        with open(os.path.join(self.repo, name), "w", encoding="utf-8") as fh:
            fh.write("x = 1\n")
        return name

    def test_live_diff_names_an_nfc_file_byte_exact(self):
        name = self._write("NFC")
        ds = D.live(self.repo)
        self.assertEqual(ds.note, "")
        self.assertEqual([p.encode("utf-8") for p in self.paths(ds)], [name.encode("utf-8")])

    def test_live_diff_names_an_nfd_file_byte_exact(self):
        H.git(self.repo, "config", "core.precomposeunicode", "false")
        name = self._write("NFD")
        self.assertNotEqual(name, unicodedata.normalize("NFC", name))
        ds = D.live(self.repo)
        self.assertEqual(ds.note, "")
        self.assertEqual([p.encode("utf-8") for p in self.paths(ds)], [name.encode("utf-8")])

    def test_the_nfc_and_nfd_spellings_of_one_name_are_two_files(self):
        H.git(self.repo, "config", "core.precomposeunicode", "false")
        nfc = self._write("NFC")
        nfd = unicodedata.normalize("NFD", nfc)
        if os.path.exists(os.path.join(self.repo, nfd)):
            self.skipTest("this filesystem is normalization-insensitive (APFS, NTFS): the two "
                          "spellings are one file here, so the fixture cannot be built")
        self._write("NFD")
        ds = D.live(self.repo)
        self.assertEqual(ds.note, "")
        self.assertEqual(sorted(p.encode("utf-8") for p in self.paths(ds)),
                         sorted([nfc.encode("utf-8"), nfd.encode("utf-8")]))


#: The fixture's own git may write names this OS cannot create: Git for Windows refuses `aux.txt`
#: in the index under `core.protectNTFS` (on by default there). The PRODUCT's git gets no such
#: override — this is only how the fixture builds a tree another OS committed.
_FIXTURE_GIT = ("-c", "core.protectNTFS=false", "-c", "core.longpaths=true")


def _track_without_checkout(case, repo, rel, body):
    """Commit `rel` into the tree WITHOUT materializing it on disk: the shape of a repository whose
    HEAD holds a path this OS cannot create (a Windows reserved name, a path past MAX_PATH). Nothing
    is ever written to the working tree, so nothing needs removing. If git refuses to build the
    fixture at all, the test SKIPS naming git's refusal — it never errors before reaching mokata."""
    sha = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=repo, input=body, text=True,
                         capture_output=True, check=True, env=H.clean_env(tempfile.gettempdir())
                         ).stdout.strip()
    for args in (("update-index", "--add", "--cacheinfo", "100644,%s,%s" % (sha, rel)),
                 ("commit", "-q", "-m", "tracked %d chars" % len(rel))):
        r = H.git(repo, *_FIXTURE_GIT, *args, check=False)
        if r.returncode:
            case.skipTest("git on this OS refuses to build the fixture (%s): %s"
                          % (args[0], r.stderr.strip()[:200]))


class TrackedPathsThisOsCannotCreate(_Shape):
    """The same fact on every OS, observed where it bites (Windows): HEAD holds `aux.txt` and a
    300-character path, the working tree does not. mokata must answer with the files as deleted (or a
    named note) and never a traceback. Where the OS can create them they are simply removed."""

    LONG = "/".join(["d" * 40] * 7 + ["leaf.py"])

    def _fixture(self):
        _track_without_checkout(self, self.repo, "aux.txt", "v = 1\n")
        _track_without_checkout(self, self.repo, self.LONG, "v = 2\n")

    def test_the_live_diff_names_them_deleted(self):
        self._fixture()
        ds = D.live(self.repo)
        self.assertEqual(ds.note, "", ds.note)
        got = self.paths(ds)
        self.assertEqual(got["aux.txt"].status, "deleted")
        self.assertIn(self.LONG, got)

    def test_status_answers_in_words(self):
        self._fixture()
        self.init_mokata()
        rc, out = H.mokata(self.repo, self.home, "status")
        self.assertEqual(H.named_outcome(rc, out), "")
        self.assertEqual(rc, 0, out)


class TheProbesAreHermetic(unittest.TestCase):
    """The pin is what makes every in-process probe here answer the same on any runner: a runner's
    own `~/.gitconfig` or system gitconfig with `diff.noprefix` reaches `diffs.live` unpinned, and
    does not pinned."""

    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="h7a-herm-")
        self.addCleanup(shutil.rmtree, tmp, True)
        self.repo, self.hostile, self.private = (os.path.join(tmp, n)
                                                 for n in ("repo", "hostile", "private"))
        for d in (self.repo, self.hostile, self.private):
            os.makedirs(d)
        self.cfg = os.path.join(self.hostile, ".gitconfig")
        with open(self.cfg, "w", encoding="utf-8") as fh:
            fh.write("[diff]\n\tnoprefix = true\n[core]\n\tquotepath = false\n")
        H.git(self.repo, "init", "-q", "-b", "main")
        H.commit_file(self.repo, "a.txt", "a\n")
        with open(os.path.join(self.repo, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("a2\n")

    def _bitten_then_pinned(self, arrangement):
        """`arrangement` is the runner's hostile config, stated as the `mock.patch.dict` the
        hermetic-door sweep accepts; every other GIT_CONFIG* is dropped (the runner has no door).
        The product's own output pins (`diffs.OUTPUT_PINS`, 0.0.32 H7b) are emptied and its git
        parse door is opened (`git_parse.env` passes the env through, H7b r1) here: this test is
        about the PROBE's env pin alone, which must hold even where the product has neither."""
        from mokata import git_parse
        with arrangement, mock.patch.object(D, "OUTPUT_PINS", ()), \
                mock.patch.object(git_parse, "env",
                                  lambda root, environ=None: dict(os.environ if environ is None
                                                                  else environ)):
            for k in [k for k in os.environ if k.upper().startswith("GIT_CONFIG")
                      and k not in arrangement.values]:
                del os.environ[k]
            bitten = sorted(f.path for f in D.live(self.repo).files)
            with mock.patch.dict(os.environ, H.pinned_env(self.private)):
                pinned = sorted(f.path for f in D.live(self.repo).files)
        self.assertEqual(bitten, ["a.txt a.txt"], "anti-vacuity: the hostile config must bite")
        self.assertEqual(pinned, ["a.txt"])

    def test_a_hostile_runner_home_gitconfig_reaches_nothing_once_pinned(self):
        self._bitten_then_pinned(mock.patch.dict(os.environ, {
            "HOME": self.hostile, "USERPROFILE": self.hostile,
            "XDG_CONFIG_HOME": os.path.join(self.hostile, ".config")}))

    def test_a_hostile_system_gitconfig_reaches_nothing_once_pinned(self):
        self._bitten_then_pinned(mock.patch.dict(os.environ, {"GIT_CONFIG_SYSTEM": self.cfg}))

    def test_pin_process_lays_the_pinned_env_over_this_process(self):
        H.pin_process(self, self.private)
        for key, value in H.pinned_env(self.private).items():
            self.assertEqual(os.environ.get(key), value, key)


class UserGitConfigKeepsTheAnswer(_Shape):
    """A user's `~/.gitconfig` must not change what mokata reports. These keys do not (each is a
    passing probe); the keys that DO break the live diff (`diff.noprefix`, `diff.mnemonicPrefix`,
    `diff.srcPrefix`/`dstPrefix`) are recorded reds for the fixing lane."""

    KEYS = (("color.ui", "always"), ("color.diff", "always"), ("color.status", "always"),
            ("core.quotepath", "false"), ("status.showUntrackedFiles", "no"),
            ("status.branch", "true"), ("status.short", "true"), ("status.relativePaths", "true"),
            ("diff.relative", "true"), ("diff.renames", "copies"), ("diff.external", "false"))

    def setUp(self):
        super().setUp()
        H.commit_file(self.repo, "a.txt", "a\n")
        with open(os.path.join(self.repo, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("a2\n")
        os.makedirs(os.path.join(self.repo, "sub"))
        with open(os.path.join(self.repo, "sub", "n.py"), "w", encoding="utf-8") as fh:
            fh.write("n = 1\n")

    def test_the_live_diff_and_the_signals_are_unchanged_by_each_key(self):
        want_live = {"a.txt": ("modified", 1, 1), "sub/n.py": ("added", 1, 0)}
        for key, value in self.KEYS:
            with self.subTest(key=key):
                with H.user_gitconfig(self.home, {key: value}):
                    ds = D.live(self.repo)
                    sig = I.session_signals(self.repo)
                self.assertEqual(ds.note, "", ds.note)
                self.assertEqual({f.path: (f.status, f.added, f.removed) for f in ds.files},
                                 want_live)
                self.assertEqual(sorted(sig.paths), ["a.txt", "sub/n.py"])

    def test_the_arrangement_reaches_git(self):
        """Anti-vacuity: the user config above is really read — a key that changes git's answer
        does change what git prints under the same arrangement."""
        with H.user_gitconfig(self.home, {"diff.noprefix": "true"}):
            out = subprocess.run(["git", "-C", self.repo, "diff"], capture_output=True,
                                 text=True, stdin=subprocess.DEVNULL).stdout
        self.assertIn("--- a.txt", out)


@unittest.skipIf(sys.platform == "win32", "POSIX cell: Windows cannot create these names; the "
                 "Windows cell is TrackedPathsThisOsCannotCreate")
class WindowsReservedNamesAndLongPaths(_Shape):
    """Names Windows refuses (`CON`, `aux.txt`, a trailing dot) and a path past MAX_PATH. On POSIX they
    are ordinary files and mokata must treat them so; whether Windows refuses them is the mirror
    probe branch's cell, never marked passed here."""

    NAMES = ("CON", "aux.txt", "nul.py", "com1.md", "trailing.")

    def test_reserved_names_diff_like_any_other_file(self):
        for n in self.NAMES:
            with open(os.path.join(self.repo, n), "w", encoding="utf-8") as fh:
                fh.write("v = 1\n")
        ds = D.live(self.repo)
        self.assertEqual(ds.note, "", ds.note)
        self.assertEqual(sorted(self.paths(ds)), sorted(self.NAMES))

    def test_a_path_longer_than_260_characters_diffs(self):
        deep = os.path.join(*(["d" * 40] * 7), "leaf.py")
        self.assertGreater(len(deep), 260)
        full = os.path.join(self.repo, deep)
        os.makedirs(os.path.dirname(full))
        with open(full, "w", encoding="utf-8") as fh:
            fh.write("v = 1\n")
        ds = D.live(self.repo)
        self.assertEqual(ds.note, "", ds.note)
        self.assertIn(deep.replace(os.sep, "/"), self.paths(ds))

    def test_a_reserved_name_is_readable_through_the_contained_door(self):
        with open(os.path.join(self.repo, "CON"), "w", encoding="utf-8") as fh:
            fh.write("v = 1\n")
        with D.contained_text(self.repo, "CON") as fh:
            self.assertEqual(fh.read(), "v = 1\n")


if __name__ == "__main__":
    unittest.main()
