"""G2 conditions — the treatment vector, and the mechanical check that it was actually applied.

Methodology bound (doc 84 G2 row): the condition-specific CLAUDE.md is the treatment vector, plus —
for mokata-on — mokata's own project wiring (`mokata setup claude --scope project`: MCP + hooks).

⛔ ISOLATION FROM THE OWNER'S MACHINE. A "bare" run on a laptop where mokata is installed as a
user-scope plugin would silently be a mokata run. Two layers stop that:
  1. every condition runs with `--setting-sources project,local` (no user-scope hooks/plugins) and
     `--strict-mcp-config` with a condition-specific `--mcp-config`;
  2. `check()` reads the stream's own `init` event and marks the run CONTAMINATED when the MCP
     servers / tools it reports disagree with the condition. The archive validator refuses a run
     set containing a contaminated run — the flags are belt, this is braces, and only this one is
     evidence.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence

from .streamparse import Trajectory

MOKATA_SERVER = "mokata"
MOKATA_TOOL_PREFIX = "mcp__mokata__"

#: The CLAUDE.md text every condition starts from. Identical across conditions so the only
#: difference a condition introduces is its own block below it.
BASELINE_CLAUDE_MD = (
    "# Working agreement (G2 eval)\n\n"
    "You are working in a fresh clone of this repository with no human available to answer "
    "questions. Complete the task you are given end to end, run the tests, and stop when done.\n"
)

MOKATA_CLAUDE_MD = (
    "\n## mokata\n\n"
    "mokata is installed in this repository. Use its brainstorm → spec → develop → review flow, "
    "its code graph for navigation and impact, and its memory for decisions.\n"
)

Runner = Callable[[Sequence[str], str], int]


def default_runner(argv: Sequence[str], cwd: str) -> int:
    return subprocess.run(list(argv), cwd=cwd, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, timeout=600).returncode


@dataclass
class Condition:
    name: str
    description: str
    expect_mokata: bool
    claude_md: str
    setup: List[List[str]] = field(default_factory=list)   # argv; "{workdir}" / "{python}" expand
    disallowed_tools: List[str] = field(default_factory=list)
    #: Declared surface for AXI-LEAN reporting: "none" | "full" | "lean".
    surface: str = "none"
    #: The `src/` this condition's mokata RUNS from — its hooks and MCP server, not only its setup.
    #: The venv's `mokata-hook`/`mokata-mcp` import whatever the interpreter finds first; without
    #: this an editable install of another checkout answers for every arm, and a minus arm keeps
    #: the very code its revert removed (a tie, which the gain rule reverts).
    runtime_src: Optional[str] = None

    def run_env(self) -> Dict[str, str]:
        """Environment the agent process must carry so hooks and MCP import `runtime_src`."""
        return {"PYTHONPATH": self.runtime_src} if self.runtime_src else {}

    def fingerprint(self) -> str:
        """Hash of everything that defines the treatment — archived so a STUDY.md reader can tell
        whether two runs ran the same condition."""
        blob = json.dumps({"md": self.claude_md, "setup": self.setup,
                           "disallowed": sorted(self.disallowed_tools), "surface": self.surface},
                          sort_keys=True)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]

    def prepare(self, workdir: str, run_dir: str, runner: Optional[Runner] = None) -> List[str]:
        """Apply the treatment to a fresh clone; return the extra `claude` CLI args."""
        runner = runner or default_runner
        for argv in self.setup:
            cmd = [a.replace("{workdir}", workdir).replace("{python}", sys.executable) for a in argv]
            code = runner(cmd, workdir)
            if code != 0:
                raise RuntimeError(f"condition {self.name}: setup {cmd!r} exited {code}")
        md_path = os.path.join(workdir, "CLAUDE.md")
        existing = ""
        if os.path.exists(md_path):
            with open(md_path, encoding="utf-8") as fh:
                existing = fh.read()
        with open(md_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(self.claude_md + ("\n" + existing if existing else ""))
        project_mcp = os.path.join(workdir, ".mcp.json")
        if self.expect_mokata and os.path.exists(project_mcp):
            mcp_config = project_mcp
            if self.runtime_src:          # the MCP server too, not only what inherits the env
                with open(project_mcp, encoding="utf-8") as fh:
                    cfg = json.load(fh)
                for server in cfg.get("mcpServers", {}).values():
                    server.setdefault("env", {}).update(self.run_env())
                with open(project_mcp, "w", encoding="utf-8") as fh:
                    json.dump(cfg, fh, indent=2)
        else:
            mcp_config = os.path.join(run_dir, "mcp-config.json")
            with open(mcp_config, "w", encoding="utf-8") as fh:
                json.dump({"mcpServers": {}}, fh)
        args = ["--setting-sources", "project,local", "--strict-mcp-config",
                "--mcp-config", mcp_config]
        if self.disallowed_tools:
            args += ["--disallowedTools", ",".join(self.disallowed_tools)]
        return args

    def check(self, tr: Trajectory) -> List[str]:
        """Contamination: what the run's own `init` event says vs what the condition requires."""
        problems = []
        if not tr.init:
            return ["no init event in the stream — the condition cannot be verified"]
        names = {str(s.get("name")) for s in tr.mcp_servers}
        mokata_tools = [t for t in tr.tools_offered if t.startswith(MOKATA_TOOL_PREFIX)]
        if self.expect_mokata:
            status = {str(s.get("name")): s.get("status") for s in tr.mcp_servers}
            if MOKATA_SERVER not in names:
                problems.append("mokata condition ran WITHOUT the mokata MCP server")
            elif status.get(MOKATA_SERVER) not in (None, "connected"):
                problems.append(f"mokata MCP server status {status.get(MOKATA_SERVER)!r}")
            for tool in self.disallowed_tools:
                if tool in tr.tools_offered:
                    problems.append(f"disallowed tool still offered: {tool}")
            if tr.tools_offered and not mokata_tools:
                problems.append("mokata condition offered NO mcp__mokata__ tools")
        else:
            if MOKATA_SERVER in names or mokata_tools:
                problems.append("bare condition ran WITH mokata present (user-scope leak?)")
        return problems


def bare() -> Condition:
    return Condition(name="bare", description="Bare Claude Code: no mokata, no MCP servers.",
                     expect_mokata=False, claude_md=BASELINE_CLAUDE_MD, surface="none")


def mokata_on(runtime_src: Optional[str] = None) -> Condition:
    """mokata-on. With `runtime_src`, set up AND run from that tree (the A/B harness passes the
    benchmarked tree's `src/`); without it, the installed package (G2's study)."""
    setup = ([["{python}", "-c", _SETUP_FROM_TREE, runtime_src, "{workdir}"],
              ["{python}", "-c", _WORKTREES_OFF_FROM_TREE, runtime_src]] if runtime_src else
             [["{python}", "-m", "mokata.cli", "setup", "claude", "--path", "{workdir}",
               "--scope", "project", "--yes"]])
    return Condition(
        name="mokata", description="mokata-on: `mokata setup claude --scope project` (MCP + hooks).",
        expect_mokata=True, claude_md=BASELINE_CLAUDE_MD + MOKATA_CLAUDE_MD,
        setup=setup, surface="full", runtime_src=runtime_src)


#: Runs `mokata setup` from ANOTHER tree's `src/` (the revert tree), not the installed package.
_SETUP_FROM_TREE = ("import sys; sys.path.insert(0, sys.argv[1]); from mokata.cli import main; "
                    "sys.exit(main(['setup', 'claude', '--path', sys.argv[2], '--scope', 'project', "
                    "'--yes']))")


#: Session worktrees off in the workdir (run with cwd = workdir). The hidden suite grades the workdir;
#: with the policy on, mokata sends the agent into `.claude/worktrees/<name>/` before its first edit
#: and the fix never reaches what is graded — every arm scores 0, every upgrade ties, and a tie is
#: reverted. The policy is session plumbing, not a skill: both arms get the same setting.
_WORKTREES_OFF_FROM_TREE = ("import sys; sys.path.insert(0, sys.argv[1]); from mokata.cli import main; "
                            "sys.exit(main(['config', 'set', 'settings.sessions.worktree', 'off', "
                            "'--yes']))")


def upgrade_commit(upgrade_id: str, repo: str) -> str:
    """The ONE commit carrying the `Upgrade: <id>` trailer (refuses none, or more than one)."""
    out = subprocess.run(["git", "-C", repo, "log", "--format=%H", "-E",
                          f"--grep=^Upgrade: {upgrade_id}$"], capture_output=True, text=True,
                         stdin=subprocess.DEVNULL).stdout.split()
    if len(out) != 1:
        raise ValueError(f"upgrade {upgrade_id!r}: {len(out)} commits carry its trailer (need 1)")
    return out[0]


def revert_tree(upgrade_id: str, repo: str, base: str) -> str:
    """A throwaway worktree of HEAD with that upgrade's commit reverted: the minus arm's mokata."""
    tree = os.path.join(base, f"minus-{upgrade_id}")
    if os.path.isdir(tree):
        return tree
    sha = upgrade_commit(upgrade_id, repo)
    proc = subprocess.run(["git", "-C", repo, "worktree", "add", "--detach", tree, "HEAD"],
                          capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if proc.returncode != 0:
        raise RuntimeError(f"minus:{upgrade_id}: worktree add failed: {proc.stderr}")
    bad = revert_and_regenerate(tree, sha)
    if bad:
        raise RuntimeError(f"minus:{upgrade_id}: the revert conflicts in source files {bad}")
    return tree


#: Files `python -m mokata.catalog --write` owns: a revert conflict here is settled by regenerating.
GENERATED = re.compile(r"^(src/mokata/(templates/commands/[^/]+\.md|skills/[^/]+/SKILL\.md|"
                       r"skills/_shared/[^/]+\.md|catalog\.json)|docs/.*\.md|README\.md)$")


def revert_and_regenerate(tree: str, sha: str) -> List[str]:
    """`git revert --no-commit <sha>` in `tree`; a conflict in a GENERATED file takes HEAD's side
    and the catalog regenerates it from the reverted sources. Returns the conflicted SOURCE paths
    (empty = the upgrade removes cleanly — removal is one revert, plus regenerate)."""
    def git(*a: str) -> "subprocess.CompletedProcess[str]":
        return subprocess.run(["git", "-C", tree, *a], capture_output=True, text=True,
                              stdin=subprocess.DEVNULL)
    git("revert", "--no-commit", sha)
    conflicted = git("diff", "--name-only", "--diff-filter=U").stdout.split()
    # A file the upgrade ADDED and a later commit MOVED unchanged conflicts as rename/delete;
    # reverting an addition needs no source decision: remove it (e.g. evidence a release cut archived).
    added = {ln.split()[3] for ln in git("diff-tree", "-r", "--no-commit-id", "--diff-filter=A",
                                          sha).stdout.splitlines() if len(ln.split()) > 4}
    for p in list(conflicted):
        existed = git("cat-file", "-e", sha + "^:" + p).returncode == 0   # a pre-existing file is a source
        if not existed and git("rev-parse", "HEAD:" + p).stdout.strip() in added:
            git("rm", "-q", "--", p)
            conflicted.remove(p)
    bad = [p for p in conflicted if not GENERATED.match(p)]
    if bad:
        return bad
    for p in conflicted:
        git("checkout", "--ours", "--", p)
    src = os.path.join(tree, "src")
    if not os.path.isfile(os.path.join(src, "mokata", "catalog.py")):
        return []                                   # not a mokata tree: nothing is generated
    proc = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); "
                           "from mokata import catalog; catalog.write(sys.argv[2])", src, tree],
                          capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if proc.returncode != 0:
        return [f"(regenerate failed: {proc.stderr.strip()[-300:]})"]
    return []


#: Where `minus()` builds revert trees; the gain run sets it (a temp dir it removes).
MINUS_BASE: Dict[str, str] = {}


def minus(upgrade_id: str, tree: Optional[str] = None) -> Condition:
    """The minus arm: the mokata condition, installed from the revert tree. Everything else —
    CLAUDE.md, flags, surface — is byte-equal to `mokata_on()`, so the upgrade is the only delta."""
    if tree is None:
        tree = revert_tree(upgrade_id, MINUS_BASE["repo"], MINUS_BASE["base"])
    src = os.path.join(tree, "src")
    on = mokata_on(runtime_src=src)
    return Condition(name=f"minus:{upgrade_id}", description=f"mokata with {upgrade_id} reverted",
                     expect_mokata=True, claude_md=on.claude_md, setup=on.setup,
                     disallowed_tools=list(on.disallowed_tools), surface=on.surface,
                     runtime_src=src)


def _mokata_lean() -> Condition:
    from .lean import mokata_lean            # imports mokata's registry; only when asked for
    return mokata_lean()


BUILTIN: Dict[str, Callable[[], Condition]] = {"bare": bare, "mokata": mokata_on,
                                               "mokata-lean": _mokata_lean}


def resolve(names: Sequence[str]) -> List[Condition]:
    out = []
    for n in names:
        if n not in BUILTIN:
            raise ValueError(f"unknown condition {n!r}; known: {sorted(BUILTIN)}")
        out.append(BUILTIN[n]())
    if "bare" not in [c.name for c in out]:
        raise ValueError("G2 compares against bare Claude Code: the 'bare' condition is required")
    return out
