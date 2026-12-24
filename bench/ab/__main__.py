"""`python -m bench.ab …` — the R7 A/B benchmark CLI (NOT part of the `mokata` CLI).

    plan          print the matrix and what a live run would spend; runs nothing
    check-corpus  prove every task discriminates: hidden suite fails on repo/, passes on reference/
    run           run the matrix: `--agent dry` (default; no model call — what CI runs) or
                  `--agent live --yes` (your own `claude` login, headless; refused under CI)
    summarize     re-derive summary.json + RESULTS.md from a committed raw.jsonl (replay)
    verdict       0.0.31 gain rule: grade `--suite gain` raw rows per upgrade -> verdict.json, and
                  print one `git revert <sha>` per no-gain upgrade (`--check`: the release refusal;
                  a no-gain upgrade the human kept is listed with its reason in exceptions.json)

`--suite gain` runs `bench/ab/gain/<id>/` tasks on two arms each: `mokata` and `minus:<id>`
(mokata installed from a throwaway worktree of HEAD with that upgrade's commit reverted).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import List, Optional

from . import gain as G
from . import harness as H


def _git(repo: str, *args: str) -> str:
    import subprocess
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL).stdout.strip()


def still_shipped(upgrade_id: str, repo: str) -> Optional[str]:
    """The upgrade's commit sha when it is in HEAD's history and not reverted, else None."""
    from bench.g2.conditions import upgrade_commit
    try:
        sha = upgrade_commit(upgrade_id, repo)
    except ValueError:
        return None
    if _git(repo, "log", "--format=%H", f"--grep=This reverts commit {sha}"):
        return None
    return sha


def live_tree_problem(cwd: str, porcelain: str) -> Optional[str]:
    """A live run measures ONE tree: the mokata arm runs `harness.TREE_SRC` (working files) and each
    minus arm is a worktree of the cwd's committed HEAD. They agree only from the tree's root with
    nothing uncommitted; anything else adds a delta beyond the reverted upgrade."""
    root = os.path.dirname(H.TREE_SRC)
    if os.path.realpath(cwd) != os.path.realpath(root):
        return f"refused: run a live gain run from {root} (the tree it measures), not {cwd}"
    if porcelain.strip():
        return "refused: the tree has uncommitted changes; the minus arms would not see them — commit first"
    return None


def _shipped_upgrade_ids(repo: str) -> List[str]:
    """Every `Upgrade: <id>` trailer in HEAD's history whose commit is still shipped."""
    import re
    body = _git(repo, "log", "-E", "--grep=^Upgrade: ", "--format=%B")
    ids = sorted(set(re.findall(r"^Upgrade: (\S+)$", body, re.M)))
    return [u for u in ids if still_shipped(u, repo)]


def _carried_verdict(out: str, repo: str) -> "tuple[Optional[str], Optional[str]]":
    """A release with no verdict of its own is governed by the newest EARLIER `<ver>-gain` verdict —
    but only when that verdict grades every upgrade still shipped. Returns (out dir, refusal)."""
    import re
    m = re.match(r"^(\d+(?:\.\d+)*)-gain$", os.path.basename(os.path.normpath(out)))
    parent = os.path.dirname(os.path.normpath(out))
    if not m or not os.path.isdir(parent):
        return None, None
    mine = tuple(int(x) for x in m.group(1).split("."))
    earlier = []
    for name in os.listdir(parent):
        n = re.match(r"^(\d+(?:\.\d+)*)-gain$", name)
        v = tuple(int(x) for x in n.group(1).split(".")) if n else None
        if v and v < mine and os.path.isfile(os.path.join(parent, name, "verdict.json")):
            earlier.append((v, os.path.join(parent, name)))
    if not earlier:
        return None, None
    prev = max(earlier)[1]
    with open(os.path.join(prev, "verdict.json"), encoding="utf-8") as fh:
        graded = set(json.load(fh))
    ungraded = [u for u in _shipped_upgrade_ids(repo) if u not in graded]
    if ungraded:
        return None, (f"refused: {', '.join(ungraded)} shipped since {os.path.basename(prev)} and no "
                      f"verdict grades it — run the gain suite and `verdict` for {os.path.basename(out)}")
    return prev, None


def _verdict(out: str, repo: str, check: bool) -> int:
    path = os.path.join(out, "verdict.json")
    if check:
        if not os.path.isfile(path):
            prev, refusal = _carried_verdict(out, repo)
            if refusal:
                print(refusal)
                return 1
            if prev is None:
                print(f"refused: {path} is missing — run the gain suite and `verdict` first")
                return 1
            print(f"no upgrade since {os.path.basename(prev)}: its verdict still governs")
            out, path = prev, os.path.join(prev, "verdict.json")
        with open(path, encoding="utf-8") as fh:
            result = json.load(fh)
        exc_path = os.path.join(out, "exceptions.json")
        exceptions = {}
        if os.path.isfile(exc_path):
            with open(exc_path, encoding="utf-8") as fh:
                exceptions = json.load(fh)
        shipped = [u for u in G.no_gain_ids(result) if still_shipped(u, repo)]
        refusals, kept = G.check_shipped(result, shipped, exceptions)
        for line in kept:
            print(line)
        for line in refusals:
            uid = line.split(":", 1)[0]
            sha = still_shipped(uid, repo)
            print(f"refused: {line}" + (f" — git revert {sha}, or record an exception" if sha and
                                        "still shipped" in line else ""))
        return 1 if refusals else 0
    rows = H.read_raw(os.path.join(out, "raw.jsonl"))
    _tasks, upgrades = H.load_gain()
    result = G.verdicts([vars(r) for r in rows], upgrades)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(result, fh, indent=2, sort_keys=True)
        fh.write("\n")
    for uid, v in result.items():
        print(f"{uid}: {v['verdict']} — {v['reason']}")
    for uid in G.no_gain_ids(result):
        sha = still_shipped(uid, repo)
        if sha:
            print(f"git revert {sha}    # {uid}: no gain")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="python -m bench.ab", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "check-corpus", "run"):
        sp = sub.add_parser(name)
        sp.add_argument("--tasks", default=None)
        sp.add_argument("--suite", choices=("ab", "gain"), default="ab")
        sp.add_argument("--only", nargs="*", default=None)
        if name in ("plan", "run"):
            sp.add_argument("--repeats", type=int, default=H.MIN_PUBLISHABLE_REPEATS)
        if name == "run":
            sp.add_argument("--agent", choices=("dry", "live"), default="dry")
            sp.add_argument("--yes", action="store_true",
                            help="required for --agent live: a live run spends YOUR plan quota")
            sp.add_argument("--out", required=True)
            sp.add_argument("--claude-bin", default="claude")
    sp = sub.add_parser("summarize")
    sp.add_argument("--raw", required=True)
    sp.add_argument("--out", default=None)
    sp = sub.add_parser("verdict")
    sp.add_argument("--out", required=True)
    sp.add_argument("--repo", default=os.getcwd())
    sp.add_argument("--check", action="store_true")
    args = p.parse_args(argv)

    if args.cmd == "verdict":
        return _verdict(args.out, args.repo, args.check)

    if args.cmd == "summarize":
        rows = H.read_raw(args.raw)
        out = args.out or os.path.dirname(os.path.abspath(args.raw))
        run_json = os.path.join(out, "run.json")
        meta = json.load(open(run_json, encoding="utf-8")) if os.path.exists(run_json) else {}
        summary = H.write_report(out, rows, meta)
        print(json.dumps(summary.get("overall", {}), indent=2, sort_keys=True))
        return 0

    gain = args.suite == "gain"
    if gain:
        tasks, _ups = H.load_gain(args.tasks or H.GAIN_DIR)
        tasks = [t for t in tasks if not args.only or t.id in set(args.only)]
    else:
        tasks = H.load_tasks(args.tasks or H.DEFAULT_TASKS_DIR, args.only)
    if args.cmd == "plan":
        runs = len(tasks) * len(H.ARMS) * args.repeats
        print(f"{len(tasks)} tasks × {len(H.ARMS)} arms × {args.repeats} repeats = {runs} agent runs")
        print(f"turn ceiling: {sum(t.max_turns for t in tasks) * len(H.ARMS) * args.repeats} "
              f"model turns · billing: your Claude login (API-key env scrubbed)")
        return 0
    if args.cmd == "check-corpus":
        problems = H.check_corpus(tasks)
        for line in problems:
            print("CORPUS:", line)
        print(f"{len(tasks)} task(s) checked, {len(problems)} problem(s)")
        return 1 if problems else 0

    if args.agent == "live":
        if os.environ.get("CI"):
            print("refused: a live A/B run spends a person's own Claude login; it never runs in CI")
            return 2
        if not args.yes:
            print("refused: --agent live needs --yes (it spends your plan quota)")
            return 2
        if gain:
            problem = live_tree_problem(os.getcwd(), _git(os.getcwd(), "status", "--porcelain"))
            if problem:
                print(problem)
                return 2
        agent = H.LiveAgent(args.claude_bin)
        if not agent.available():
            print(f"refused: `{args.claude_bin}` is not on PATH")
            return 2
    else:
        agent = H.DryAgent()
    if gain:
        import tempfile
        from bench.g2 import conditions as C
        C.MINUS_BASE.update(repo=os.getcwd(), base=tempfile.mkdtemp(prefix="ab-minus-"))
    rows = H.run_matrix(tasks, repeats=args.repeats, agent=agent, out_dir=args.out,
                        prepare=args.agent == "live", arms_for=H.gain_arms if gain else None)
    summary = H.write_report(args.out, rows, H.make_meta(tasks, agent, args.repeats))
    print(json.dumps(summary.get("overall", {}), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
