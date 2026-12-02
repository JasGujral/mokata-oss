"""0.0.27 P21 — mokata's full-suite runner: the only test run the gated merge counts (P2).

It runs the project's configured test command (`settings.baseline.test_command`) UNFILTERED — no
test ids appended — in the session worktree, in the project's env, without a shell. Around the run
it stamps the tree as git says it is (worktree, HEAD, clean incl. untracked) BEFORE and AFTER, and
records the run with `source="runner"` and that stamp. A run whose HEAD moved, or whose tree was
dirty, is recorded honestly and then refused by the merge gate; a cancelled run records nothing.

When the run passes, the tests mapped to the run's acceptance criteria that EXIST at that head
(`test_runs.stamps_of` finds them) are recorded green — the suite ran them. A failing run records
only that it failed: which test failed is the runner's output, never a guess.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import os
import subprocess
import time
from typing import Any, Dict, List, Optional

from .errors import MokataError
from .knowledge.cancel import checkpoint, report

OUTPUT_TAIL = 64 * 1024


class SuiteError(MokataError):
    """The full suite cannot be run as asked (no test command, shell syntax in it, no run bound to
    the worktree). The message names the fix."""


def _mapped_existing(worktree: str, main: str, run_id: str) -> List[str]:
    from .state import StateStore
    from .tdd_state import state_dir
    from .test_runs import _map, key, stamps_of
    rec = StateStore(state_dir(main)).read(key(run_id)) or {}
    ids = sorted({t for v in _map(rec.get("ac_tests")).values() for t in v}
                 | {t for v in _map(rec.get("planned")).values() for t in v})
    stamps = stamps_of(worktree, ids)
    return [t for t in ids if stamps.get(t) is not None]


def run_full_suite(root: str, target: str, *, environ: Optional[Dict[str, str]] = None
                   ) -> Dict[str, Any]:
    """Run the full suite in the session worktree `target` and record it against the run bound to
    that worktree. Returns `{passed, exit_code, command, tree, output, recorded}`."""
    from .git_safe import Git
    from .ide.review_context import (_drive, _env_bins, _manifest, _path_of, ide_actor,
                                     resolve_runner, test_command)
    from .merge_gate import _runs_bound, find_target, tree_stamp
    from .quiet_spawn import spawn_jobbed
    from .repo_identity import canonical_repo_root
    from . import project_env
    from .test_runs import record_test_run
    main = canonical_repo_root(root)
    with Git(main) as git:
        row, why = find_target(git, main, target)
        if row is None:
            raise SuiteError(why)
        wt = os.path.realpath(str(row["worktree"]))
        runs = _runs_bound(main, wt)
        if len(runs) != 1:
            raise SuiteError("no mokata run is bound to this worktree — there is no record to put "
                             "the run in" if not runs else
                             f"{len(runs)} runs are bound to this worktree — ambiguous")
        cmd = test_command(main)
        if not cmd["runnable"]:
            raise SuiteError(cmd["note"])
        before = tree_stamp(wt, git)
    man, _problem = _manifest(main)
    base_env = dict(os.environ if environ is None else environ)
    penv = project_env.resolve(main, project_env.settings_python(man), base_env)
    run_env = project_env.activated(base_env, penv)
    # The ONE resolver the preflight and the IDE re-run use: a bare name from the project env, then
    # absolute PATH entries outside the repo (never the cwd); an explicit relative runner against
    # the repo root; on Windows only a real .exe/.com (npm/npx/pnpm/yarn through node and their
    # own JS entry) — a batch file is never started (cmd.exe would re-parse the arguments).
    head, why = resolve_runner(main, cmd["argv"][0], _path_of(run_env),
                               project_bins=_env_bins(penv))
    if head is None:
        raise SuiteError(why or "the test command could not be resolved")
    argv = [*head, *cmd["argv"][1:]]
    out = {"tail": bytearray(), "bytes": 0, "part": b""}
    # 0.0.30 TR-3: the runner's own count of what ran, read line by line (bounded memory)
    from .test_ids import ReportScan, runner_of
    runner = runner_of(cmd["argv"])
    scan = ReportScan(runner, ()) if runner else None

    def take(chunk: bytes) -> None:
        out["bytes"] += len(chunk)
        out["tail"].extend(chunk)
        if len(out["tail"]) > OUTPUT_TAIL:
            del out["tail"][:len(out["tail"]) - OUTPUT_TAIL]
        if scan is not None:
            *done, rest = (out["part"] + chunk).split(b"\n")
            for ln in done:
                scan.feed(ln.decode("utf-8", "replace"))
            out["part"] = rest if len(rest) <= OUTPUT_TAIL else b""

    def tick() -> None:
        report(note="running the full suite", partial={
            "output": out["tail"].decode("utf-8", "replace"), "output_bytes": out["bytes"]})

    checkpoint()
    report(note=f"running `{cmd['text']}` in {wt}")
    try:
        # The process door (0.0.28 lane B, `WIN-MERGE-SUITE-NO-JOB`): on Windows the suite is in a
        # KILL_ON_JOB_CLOSE Job Object before its first instruction, so nothing it starts survives
        # the run, holds the worktree, or keeps the run alive by writing to the pipe; POSIX its own
        # session. A job Windows refuses is a SuiteError naming why — nothing ran.
        proc_tree = spawn_jobbed(argv, cwd=wt, env=run_env,  # nosec B603 — argv, no shell
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT)
    except OSError as exc:
        raise SuiteError(f"the test command could not start: {exc}") from exc
    try:
        rc = _drive(proc_tree, take, tick)      # a Cancel ends the tree and records nothing
    finally:
        proc_tree.close()
    ended = proc_tree.last_end
    if ended is not None and not ended.ok:
        # Reported, never swallowed: a run whose processes may still hold the worktree is not a
        # result the merge can count.
        raise SuiteError(f"the suite exited {rc}, but {ended.why}; the run is not counted — end "
                         f"those processes (or reboot) and run the suite again")
    if scan is not None and out["part"]:
        scan.feed(out["part"].decode("utf-8", "replace"))
    if rc is None or rc < 0:
        # TR-3: a run ended by a signal (an agent's `kill`, a crash) is not a result either way
        raise SuiteError(f"the suite was ended by a signal ({rc}) before it finished; the run is "
                         f"not counted — run the suite again")
    after = tree_stamp(wt)
    tree = {"scope": "full", "worktree": wt,
            "head_before": before.get("head"), "head_after": after.get("head"),
            "clean_before": before.get("clean"), "clean_after": after.get("clean"),
            "base": after.get("base")}
    # GREEN is rc 0 AND, for a runner mokata reads, a report of at least one test run (pytest
    # rc 5 / unittest "Ran 0 tests" is not a passing suite); a runner with no parser: exit code.
    ran_none = scan is not None and not scan.ran
    passed = rc == 0                      # the runner's word for the run; with no test reported it
    greens = _mapped_existing(wt, main, runs[0]) if passed and not ran_none else []  # not-all-ran
    from .knowledge.cancel import commit
    with commit("the suite run"):            # 0.0.29 R-B1: a Ctrl-C here waits for the record
        record_test_run(wt, runs[0], passed=passed, command=cmd["text"],
                        results={t: True for t in greens} or None, origin="merge",
                        actor=ide_actor(), exit_code=rc, tree=tree, at=time.time(),
                        basis={t: "report" if scan is not None else "exit-code" for t in greens},
                        not_run={"(suite)": "the runner reported no test run"} if rc == 0 and
                        ran_none else None)
    passed = passed and not ran_none
    return {"passed": passed, "exit_code": rc, "command": cmd["text"], "tree": tree,
            "run": runs[0], "greened": greens, "output": out["tail"].decode("utf-8", "replace"),
            "output_bytes": out["bytes"], "recorded": True}


__all__ = ["SuiteError", "run_full_suite"]
