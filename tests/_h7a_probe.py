"""H7a probe floor — shared fixture builders and the one runner every shape probe uses.

A probe asserts that mokata WORKS or REFUSES WITH A NAMED MESSAGE on a repository shape; "it did not
crash" is not an assertion. The shapes are built by the test in tmp dirs (never committed blobs).
Every run gets its own HOME so a probe can never touch the real ~/.claude or ~/.mokata.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import os
import subprocess
import sys
import tempfile

import _support  # noqa: F401  (puts src/ on the path)

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))

GIT_ID = ["-c", "user.name=probe", "-c", "user.email=probe@example.invalid",
          "-c", "commit.gpgsign=false", "-c", "protocol.file.allow=always"]


def clean_env(home, extra=None):
    import _hermetic_git
    env = _hermetic_git.git_env()
    env.update({"HOME": home, "USERPROFILE": home, "PYTHONPATH": SRC})
    env.pop("CLAUDE_PROJECT_DIR", None)
    env.update(extra or {})
    # 0.0.32 T1: a Python child of this probe is still seen by the child-site (every caller's env)
    return _support.child_env(env)


def pinned_env(home):
    """What `pin_process` lays over `os.environ`: the hermetic git door's keys (no global or system
    config, the test identity) and a private HOME."""
    import _hermetic_git
    return dict(_hermetic_git.GIT_ENV, HOME=home, USERPROFILE=home,
                XDG_CONFIG_HOME=os.path.join(home, ".config"))


def pin_process(case, home):
    """Pin THIS process's git environment for one test. The in-process subjects (`diffs.live`,
    `intentions.session_signals`, the IDE app under a TestClient) spawn git with `os.environ`, which
    `clean_env` never reaches: without this a runner's own `~/.gitconfig` (`diff.noprefix`,
    `core.quotepath` ...) changes a probe's answer. A private HOME and no global or system config."""
    from unittest import mock
    patcher = mock.patch.dict(os.environ, pinned_env(home))
    patcher.start()
    case.addCleanup(patcher.stop)


def write_gitconfig(path, settings):
    """`settings` as a git config file, escaped the way git writes one: a bare backslash (every Windows path)
    is a bad escape, and git refuses the whole file. Returns `path`."""
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        for key, value in settings.items():
            section, name = key.rsplit(".", 1)
            fh.write("[%s]\n\t%s = %s\n" % (section, name, value.replace("\\", "\\\\")))
    return path


def user_gitconfig(home, settings):
    """A USER git config (`{"diff.noprefix": "true"}`) for the in-process subjects, the way a user's
    `~/.gitconfig` reaches them: use as `with H.user_gitconfig(home, {...}):` after `pin_process`."""
    from unittest import mock
    path = os.path.join(home, "user.gitconfig")
    write_gitconfig(path, settings)
    return mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": path})


def seed_timeline(repo, sessions, per=2):
    """`sessions` recorded sessions, `per` timeline captures each — the shape a long-lived repo's
    snapshot store has. Returns (session ids, capture ids)."""
    import json
    import time
    from mokata.ide import snapshots as S
    sd = S.store_dir(repo)
    os.makedirs(sd, exist_ok=True)
    t0 = time.time() - 10 * sessions * per
    sids, ids = [], []
    with open(os.path.join(sd, "timeline.jsonl"), "w", encoding="utf-8") as fh:
        for i in range(sessions):
            sid = "sess-%05d" % i
            sids.append(sid)
            for k in range(per):
                cid = "%s-%d" % (sid, k)
                ids.append(cid)
                fh.write(json.dumps({"id": cid, "t": t0 + i * per + k, "session": sid, "run": "",
                                     "path": "a.py", "kind": "after" if k else "before",
                                     "sha": "", "state": "absent", "size": 0}) + "\n")
    return sids, ids


def seed_saved_plans(repo, n):
    """`n` exported plan files under the repo's `plans/`; returns their slugs."""
    d = os.path.join(repo, "plans")
    os.makedirs(d, exist_ok=True)
    slugs = []
    for i in range(n):
        slug = "plan-%05d" % i
        with open(os.path.join(d, slug + ".md"), "w", encoding="utf-8") as fh:
            fh.write("# %s\n" % slug)
        slugs.append(slug)
    return slugs


def git(repo, *args, check=True, home=None):
    r = subprocess.run(["git", *GIT_ID, *args], cwd=repo, capture_output=True, text=True,
                       env=clean_env(home or tempfile.gettempdir()), stdin=subprocess.DEVNULL)
    if check and r.returncode:
        raise RuntimeError("git %s failed: %s" % (args, r.stderr))
    return r


def mokata(repo, home, *args, stdin=None, extra_env=None):
    """Run `python -m mokata ...` in `repo`; returns (rc, combined output). No timeout: a hang is
    caught by the test runner's own lack-of-progress watch, not a guessed cap."""
    r = subprocess.run([sys.executable, "-m", "mokata", *args], cwd=repo, capture_output=True,
                       text=True, env=clean_env(home, extra_env), input=stdin,
                       stdin=None if stdin is not None else subprocess.DEVNULL)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def named_outcome(rc, out, cause=None):
    """The probe's assertion: it worked (rc 0) or refused (rc != 0) with words — and never a raw
    traceback either way. Returns a failure string, or '' when the outcome is acceptable."""
    if "Traceback (most recent call last)" in out:
        return "raw traceback: " + out.strip().splitlines()[-1]
    if rc != 0 and not out.strip():
        return "rc=%s with no message" % rc
    if cause and rc != 0 and cause.lower() not in out.lower():
        return "refusal does not name its cause %r: %s" % (cause, out.strip()[:200])
    return ""


def commit_file(repo, name, body="x\n", msg="c"):
    p = os.path.join(repo, name)
    os.makedirs(os.path.dirname(p) or repo, exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(body)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg)


def initialized_repo(root, profile="standard"):
    """A git repo with one commit and `mokata init --yes` run in it; returns (repo, home)."""
    import shutil as _sh
    repo = os.path.join(root, "repo")
    home = os.path.join(root, "home")
    os.makedirs(repo)
    os.makedirs(home)
    git(repo, "init", "-q", "-b", "main")
    commit_file(repo, "a.py", "x = 1\n")
    rc, out = mokata(repo, home, "init", "--yes", "--profile", profile)
    if rc:
        raise RuntimeError("init failed: " + out)
    return repo, home


def make_read_only(path):
    """chmod a tree read-only (dirs 0555, files 0444); returns a restore callable."""
    seen = []
    for dp, dn, fn in os.walk(_support.fixture_root(path)):
        for n in dn + fn:
            p = os.path.join(dp, n)
            seen.append((p, os.stat(p).st_mode))
            os.chmod(p, 0o555 if os.path.isdir(p) else 0o444)
    seen.append((path, os.stat(path).st_mode))
    os.chmod(path, 0o555)

    def restore():
        for p, mode in reversed(seen):
            try:
                os.chmod(p, mode)
            except OSError:
                pass
    return restore


def enospc_cli(repo, home, *args):
    """Run the mokata CLI in a child whose `os.fsync` raises ENOSPC — a full disk at the write layer."""
    code = ("import errno, os, sys\n"
            "def _full(fd):\n    raise OSError(errno.ENOSPC, 'No space left on device')\n"
            "os.fsync = _full\n"
            "from mokata.cli import main\nsys.exit(main(sys.argv[1:]))\n")
    r = subprocess.run([sys.executable, "-c", code, *args], cwd=repo, capture_output=True, text=True,
                       env=clean_env(home), stdin=subprocess.DEVNULL)
    return r.returncode, (r.stdout or "") + (r.stderr or "")
