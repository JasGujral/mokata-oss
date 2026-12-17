"""0.0.31 X1 — scratch repos for the small-route cells: a main checkout with a tracked `tests/` and a
`src/` package, a linked worktree, a registered run whose claimant session is bound to a tree.

Everything lives under one `tempfile.mkdtemp()` root (the M0 door and the X1 store door both allow it).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

import os
import shutil
import subprocess
import tempfile

import _support  # noqa: F401 — the suite's hermetic environment and audit doors

from _hermetic_git import git_env


def git(cwd, *args, check=True):
    env = git_env()
    p = subprocess.run(["git", "-c", "init.defaultBranch=main", "-c", "commit.gpgSign=false",
                        "-c", "core.autocrlf=false", *args], cwd=cwd, env=env,
                       capture_output=True, text=True)
    if check and p.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {p.stderr}")
    return p.stdout.strip()


def write(root, rel, text, mode="w"):
    full = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, mode, encoding=None if "b" in mode else "utf-8",
              newline=None if "b" in mode else "") as fh:
        fh.write(text)
    return full


def lines(n, tag="x"):
    return "".join(f"{tag} = {i}\n" for i in range(n))


class Repo:
    """A main checkout at `self.main`; `self.wt` a linked worktree on branch `feat`."""

    def __init__(self, linked=True):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="mokata-x1-"))
        self.main = os.path.join(self.tmp, "main")
        os.makedirs(self.main)
        git(self.main, "init", "-q")
        write(self.main, "src/pkg/a.py", lines(20, "a"))
        write(self.main, "src/pkg/b.py", lines(20, "b"))
        write(self.main, "src/pkg/c.py", lines(20, "c"))
        write(self.main, "src/pkg/d.py", lines(20, "d"))
        write(self.main, "src/pkg/merge_spec.py", lines(20, "m"))
        write(self.main, "docs/guide.md", "# guide\n")
        write(self.main, "pyproject.toml", "[project]\nname = 'p'\n")
        write(self.main, "setup.py", "x = 1\n")
        write(self.main, ".github/workflows/ci.yml", "on: push\n")
        write(self.main, "tests/test_a.py", "def test_a():\n    assert True\n")
        write(self.main, ".gitignore", ".mokata/\n")
        from mokata.init import init_repo
        init_repo(root=self.main, profile="minimal", assume_yes=True, out=lambda *a, **k: None)
        git(self.main, "add", "-A")
        git(self.main, "commit", "-qm", "base")
        self.base = git(self.main, "rev-parse", "HEAD")
        self.wt = None
        if linked:
            self.wt = os.path.join(self.tmp, "wt")
            git(self.main, "worktree", "add", "-q", "-b", "feat", self.wt)
        self.tree = self.wt or self.main

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def register(self, run="R1", sid="S1", bind_tree=True):
        """The run's claimant session `sid`, bound (by the hook's own writer) to the tree."""
        from mokata import run_intent, session_worktrees
        run_intent.bind_registered(self.main, sid, run)
        if bind_tree and self.wt:
            session_worktrees.bind(self.main, sid, self.wt)
        return run

    def commit(self, msg="c"):
        git(self.tree, "add", "-A")
        git(self.tree, "commit", "-qm", msg)


def set_setting(root, section, key, value):
    """Edit `.mokata/manifest.json` directly (a test arranging the human's prior act)."""
    import json
    path = os.path.join(root, ".mokata", "manifest.json")
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    data.setdefault("settings", {}).setdefault(section, {})[key] = value
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
