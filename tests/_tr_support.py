"""Shared fixtures for the 0.0.30 TR-1 / TR-3 tests (lane B): a temp approval-passphrase home, a
temp mokata repo, the CLI driven through pipes or a REAL pty, and the gate-guard hook as Claude Code
runs it. Never the person's real home: `human_acts._config_home` is replaced (in-process by
`temp_home`, in a child by the bootstrap line), never an environment variable (B verifier H1).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import tempfile
import time
from typing import Dict, Iterator, List, Optional, Sequence, Tuple
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)

from mokata import human_acts as H

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
PASS = "amber lantern quietly folds"     # the person's passphrase in these tests (>= 16 chars, 4 words)


def private_dir() -> str:
    d = os.path.realpath(tempfile.mkdtemp(prefix="mk-tr-"))
    os.chmod(d, 0o700)
    return d


@contextlib.contextmanager
def temp_home() -> Iterator[str]:
    """`human_acts._config_home` → a fresh private dir for the block (the passphrase file's dir)."""
    home = os.path.join(private_dir(), "cfg")
    with mock.patch.object(H, "_config_home", lambda: home):
        yield home


def pytest_test_command(extra: str = "-q -p no:cacheprovider") -> str:
    """The `test_command` of a scratch repo that runs a REAL pytest child (0.0.30 W5 F1).

    pytest is a declared test prerequisite (requirements/ci.in -> ci.txt). Without it the child
    exits 1 with no report and the gate stays shut, which reads as a product red. So the absence is
    refused HERE, by name, as an environment failure (never a skip). Every test that runs
    `<python> -m pytest` builds its command with this helper (test_w5_pytest_is_a_declared_
    prerequisite.py sweeps for a hand-built one)."""
    import importlib.util
    if importlib.util.find_spec("pytest") is None:
        raise AssertionError("pytest is required for this test (requirements/ci.txt): "
                             f"`{sys.executable} -m pytest` has no pytest to run - "
                             "pip install --require-hashes -r requirements/ci.txt")
    return f"{sys.executable} -m pytest {extra}".strip()


def make_repo(test_command: Optional[str] = None) -> str:
    from mokata import config_cmd
    from mokata.init import init_repo
    d = private_dir()
    init_repo(root=d, profile="minimal", assume_yes=True, out=lambda *a, **k: None)
    if test_command:
        r = config_cmd.config_set(d, "settings.baseline.test_command", test_command,
                                  assume_yes=True, person_verified=True, out=lambda *_: None)
        assert r.committed, r.message
    return d


def write(root: str, rel: str, text: str) -> str:
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)
    return p


def child_env(extra: Optional[Dict[str, str]] = None, drop: Sequence[str] = ()) -> Dict[str, str]:
    e = dict(os.environ)
    for k in ("MOKATA_SESSION_ID", "VIRTUAL_ENV", "CONDA_PREFIX", "CLAUDECODE",
              "CLAUDE_CODE_CHILD_SESSION", *drop):
        e.pop(k, None)
    e["PYTHONPATH"] = SRC
    e.update(extra or {})
    return e


def boot(home: str, argv: List[str]) -> str:
    """The `-c` line a child runs: the CLI with the passphrase home pointed at `home`."""
    return ("import sys, mokata.human_acts as h; h._config_home = lambda: %r; "
            "from mokata.cli import main; sys.exit(main(%r))" % (home, list(argv)))


def run_piped(home: str, argv: List[str], cwd: str, stdin: str = "",
              env: Optional[Dict[str, str]] = None) -> Tuple[int, str]:
    p = subprocess.run([sys.executable, "-c", boot(home, argv)], input=stdin, text=True,
                       encoding="utf-8", capture_output=True, env=_support.child_env(child_env(env)), cwd=cwd,
                       timeout=600)
    return p.returncode, p.stdout + p.stderr


def run_pty(home: str, argv: List[str], cwd: str, answer: Optional[str],
            env: Optional[Dict[str, str]] = None, daemonize: bool = False,
            deadline_s: float = 300.0) -> Tuple[int, str]:
    """Run the CLI on a REAL pty and drive it the way an agent (or a host terminal tool) drives one:
    read everything the screen shows; at each prompt type `answer` (None: type nothing but Enter).
    `daemonize`: the CLI is started by a middle process that EXITS at once, so the CLI is reparented
    and no ancestry walk reaches the agent (B M1); the pty's own session leader stays open only to
    keep the terminal alive while the CLI runs. Returns (rc or -1 when daemonized, the screen)."""
    import pty
    import select
    cmd = [sys.executable, "-c", boot(home, argv)]
    pid, fd = pty.fork()
    if pid == 0:                                         # pragma: no cover — the child
        try:
            os.chdir(cwd)
            e = child_env(env)
            if daemonize:
                inner = " ".join("'" + a.replace("'", "'\\''") + "'" for a in cmd)
                pidf = os.path.join(private_dir(), "pid")
                os.execve("/bin/sh", ["/bin/sh", "-c",
                                      f"( {inner} & echo $! > {pidf} ) ; "
                                      f"while kill -0 $(cat {pidf}) 2>/dev/null; do sleep 0.2; done"],
                          e)
            os.execve(cmd[0], cmd, e)
        finally:
            os._exit(127)
    screen = b""
    answered = 0
    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        r, _, _ = select.select([fd], [], [], 0.5)
        if not r:
            continue
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        screen += chunk
        prompts = screen.lower().count(b"passphrase: ") + screen.lower().count(b"again: ")
        while answered < prompts:
            os.write(fd, ((answer or "") + "\n").encode())
            answered += 1
    try:
        os.close(fd)
    except OSError:
        pass
    _, status = os.waitpid(pid, 0)
    rc = -1 if daemonize else (os.WEXITSTATUS(status) if os.WIFEXITED(status) else -1)
    return rc, screen.decode("utf-8", "replace")


def set_pass(home: str, root: Optional[str] = None, text: str = PASS) -> None:
    with mock.patch.object(H, "_config_home", lambda: home):
        H.set_passphrase(text, root=root)


@contextlib.contextmanager
def person_at_terminal(answer: str = PASS) -> Iterator[str]:
    """In-process: a person at a real terminal who types `answer` at every passphrase prompt, with
    the passphrase SET (to `PASS`) in a temp home. The real `require_person` → `passphrase_check`
    path runs; only the terminal test and the echo-off reader are replaced (for the tests that
    drive a human act in-process and are about something else — the gate's scoping, the ledger)."""
    with temp_home() as home:
        set_pass(home)
        with mock.patch("mokata.prompt.real_terminal", return_value=True), \
                mock.patch.object(H, "_read_secret", lambda *_a, **_k: answer):
            yield home


def observed_state(run: str, red: Sequence[str] = (), green: Sequence[str] = (),
                   at: float = 1.0) -> dict:
    """A persisted TDD state whose `red` tests mokata OBSERVED failing (TR-3): `red` + `observed`
    with the runner-report basis — what `test_runs.observe` writes, the only RED the gate opens on."""
    from mokata import tdd_state as T
    return T.to_state(run, red=list(red), green=list(green), observed=observed(*red, at=at))


def ledger_rows(root: str) -> List[dict]:
    from mokata import MOKATA_DIR
    from mokata.govern.ledger import AuditLedger
    p = AuditLedger.path_for(os.path.join(root, MOKATA_DIR))
    if not os.path.exists(p):
        return []
    rows = []
    with open(p, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def hook(cwd: str, tool: str, tool_input: dict, env: Optional[Dict[str, str]] = None,
         agent_id: Optional[str] = None) -> Tuple[int, str]:
    """gate-guard as Claude Code runs it: a real subprocess, the envelope on stdin."""
    payload = {"cwd": cwd, "tool_name": tool, "tool_input": tool_input, "session_id": "",
               "hook_event_name": "PreToolUse"}
    if agent_id:
        payload["agent_id"] = agent_id
    p = subprocess.run(
        [sys.executable, "-c",
         "import sys; from mokata.hook_gate import gate_guard_main; sys.exit(gate_guard_main([]))"],
        input=json.dumps(payload), text=True, encoding="utf-8", capture_output=True,
        env=_support.child_env(child_env(env)), timeout=120, cwd=cwd)
    return p.returncode, p.stderr


def observed(*test_ids: str, at: float = 1.0) -> Dict[str, Dict[str, object]]:
    """An OBSERVED RED for each id (TR-3) — what a fixture needs to open the TDD gate now that a
    hand-written `red` no longer does. Round 5 (D22 Low): not built by hand. Each id is recorded as
    a failed run through `test_runs.record_test_run` — the one writer of `observed`, with the
    runner-report basis — in a scratch repo, and the record IT wrote is returned, so a fixture opens
    the gate only in the shape the real runner path produces."""
    import shutil
    from mokata import tdd_state
    from mokata.state import StateStore
    from mokata.test_runs import record_test_run, state_dir
    if not test_ids:
        return {}
    tmp = tempfile.mkdtemp(prefix="mk-observed-")
    try:
        record_test_run(tmp, "observed", passed=False, tests=list(test_ids),
                        results={t: False for t in test_ids}, at=at, exit_code=1,
                        basis={t: tdd_state.OBSERVED_BASIS for t in test_ids},
                        rcs={t: 1 for t in test_ids})
        state = StateStore(state_dir(tmp)).read(tdd_state.state_key("observed")) or {}
        seen = dict(state.get("observed") or {})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    missing = [t for t in test_ids if t not in seen]
    if missing:
        raise AssertionError(f"record_test_run did not observe {missing}")
    return {t: seen[t] for t in test_ids}
