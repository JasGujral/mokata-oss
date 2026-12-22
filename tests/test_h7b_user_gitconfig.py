"""0.0.32 H7b — H7a's RED probe, fixed in the product and moved here with its assertions as filed
(its RED run is kept with H7a's evidence). It was: a user's ~/.gitconfig changes what the review window reports (fix round 1).

`mokata.ide.diffs` runs `git diff` with the user's config in force and parses the `diff --git a/X b/X`
header. Four ordinary user settings rename every modified file: `diff.noprefix=true` -> path
'a.txt a.txt'; `diff.mnemonicPrefix=true` -> 'c/a.txt w/a.txt'; `diff.srcPrefix` / `diff.dstPrefix`
the same way. Three call sites, one each probed here: `live` (diffs.py `git diff <base>`), `refs`
(`git diff base...head`), `_worktree_diff` (a session worktree since its base). The fix is the
product's (pin `--src-prefix=a/ --dst-prefix=b/` or `-c diff.noprefix=false ...` on every parse
call), not this probe's.
Checked and NOT broken (passing probes in tests/test_h7a_repo_shapes.py UserGitConfigKeepsTheAnswer):
color.ui/diff/status=always, core.quotepath=false, status.showUntrackedFiles=no, status.branch,
status.short, status.relativePaths, diff.relative, diff.renames=copies, diff.external.
Run: env -u GIT_CONFIG_PARAMETERS PYTHONPATH=tests <venv>/bin/python -m unittest <this file>
"""
import os
import shutil
import tempfile
import unittest

import _support  # noqa: F401
import _h7a_probe as H
from mokata.ide import diffs as D

BREAKERS = {"diff.noprefix": "true", "diff.mnemonicPrefix": "true",
            "diff.srcPrefix": "SRC/", "diff.dstPrefix": "DST/"}


class _Repo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="h7a-ucfg-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo, self.home = os.path.join(self.tmp, "repo"), os.path.join(self.tmp, "home")
        os.makedirs(self.repo)
        os.makedirs(self.home)
        H.pin_process(self, self.home)
        H.git(self.repo, "init", "-q", "-b", "main")
        H.commit_file(self.repo, "a.txt", "a\n")
        self.base = H.git(self.repo, "rev-parse", "HEAD").stdout.strip()

    def modify(self):
        with open(os.path.join(self.repo, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("a2\n")

    def paths(self, ds):
        return sorted(f.path for f in ds.files)


class LiveDiffUnderUserConfig(_Repo):
    def _probe(self, key):
        self.modify()
        with H.user_gitconfig(self.home, {key: BREAKERS[key]}):
            ds = D.live(self.repo)
        self.assertEqual(self.paths(ds), ["a.txt"], "%s=%s" % (key, BREAKERS[key]))

    def test_noprefix(self):
        self._probe("diff.noprefix")

    def test_mnemonic_prefix(self):
        self._probe("diff.mnemonicPrefix")

    def test_src_prefix(self):
        self._probe("diff.srcPrefix")

    def test_dst_prefix(self):
        self._probe("diff.dstPrefix")


class RefsDiffUnderUserConfig(_Repo):
    def test_noprefix(self):
        H.git(self.repo, "checkout", "-q", "-b", "feature")
        H.commit_file(self.repo, "a.txt", "a2\n", "f")
        with H.user_gitconfig(self.home, {"diff.noprefix": "true"}):
            ds = D.refs(self.repo, "main", "feature")
        self.assertEqual(self.paths(ds), ["a.txt"])


class WorktreeDiffUnderUserConfig(_Repo):
    def test_noprefix(self):
        self.modify()
        with H.user_gitconfig(self.home, {"diff.noprefix": "true"}):
            ds = D._worktree_diff(self.repo, "probe-session", {"path": self.repo,
                                                               "base": self.base})
        self.assertEqual(ds.note, "", ds.note)
        self.assertEqual(self.paths(ds), ["a.txt"])


class Control(_Repo):
    """The same three surfaces with NO user config answer 'a.txt' — the reds above are the config."""

    def test_without_the_user_config_every_surface_names_the_file(self):
        self.modify()
        self.assertEqual(self.paths(D.live(self.repo)), ["a.txt"])
        wt = D._worktree_diff(self.repo, "probe-session", {"path": self.repo, "base": self.base})
        self.assertEqual(self.paths(wt), ["a.txt"])


if __name__ == "__main__":
    unittest.main()
