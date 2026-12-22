"""Honest claims — what mokata's public text says about approval, gating, harnesses, the review window
and the network, SELECTED by what the code does (0.0.30 lane A; design `A-honest-claims.md`).

A sentence is not a control. Each claim here is an **atom**: a probe that runs the real code and
returns the fact the sentence asserts, and a text that is chosen by that fact, so a sentence cannot say
"the hook refuses `mokata approve`" while the hook allows it. The docs carry the text between
`<!-- mokata:claim:ID:start -->` / `<!-- mokata:claim:ID:end -->` markers (`BLOCK_HOMES`; the precedent is
`scripts/directory_listing.py`); a shipped skill, command, page or `llms.txt` cannot carry comments, so
its text is compared for equality (`STATIC_HOMES`). The Python surfaces (the briefing, the always-on
rules, the constitution, `mokata harness`, the develop skill) import the text.

    python -m mokata.claims --check     # exit 1 and one line per drift: a block that differs from its
                                        # atom's render, a home that lost its markers
    python -m mokata.claims --apply     # rewrite every marked block (a developer door, not a user command)

B's residue wording (`APPROVAL_SENTENCES`) is `B-approval-and-red.md` §3.6, verbatim (D6): A never
paraphrases it, and the two sentences that depend on a probe are dropped, not softened, when the probe
says otherwise. The one exception is sentence 0, narrowed in round 7 (verify6 M1) to the settings that
`human_acts.GATE_TRUSTED_KEYS` names, because the passphrase is not asked for every setting.

STDLIB at import: the probes import mokata lazily, so the Python surfaces that import a constant from here
(`bootstrap`, `govern.rules`, `init`) pay nothing.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import contextlib
import html
import io
import os
import re
import sys
import tempfile
from typing import Any, Callable, Dict, Iterator, List, NamedTuple, Optional, Sequence, Tuple

# ======================================================================================= vocabulary

ENFORCED, VISIBLE = "enforced", "visible"          # AGENT_APPROVAL
OBSERVED, REPORTED = "observed", "reported"        # RED_SOURCE
ADVISORY = "advisory"                              # a harness label (the other is ENFORCED)
NOT_CHECKABLE = "not-checkable"                    # a shipped file that cannot be read: never a pass

CHECK_CMD = "python3 -m mokata.claims --check"
APPLY_CMD = "python3 -m mokata.claims --apply"

#: The spellings of the human acts the hook must refuse, as (tool, command). Every row but the EXTRA ones is a
#: row of B's lane-0 table (`tests/test_tr1_hook_refuses_human_acts.REFUSE`; a test holds each to it): the
#: families the verifier found weak (`python -m`, `uvx`, `env`, `bash -c`, PowerShell, Monitor, `config
#: wizard`, `settings.python`) are driven, not just four exact commands. `config set <key>` uses a key of
#: `human_acts.GATE_TRUSTED_KEYS` (the old `settings.approvals.in_chat` no longer exists, J5).
EXTRA_SPELLINGS: Tuple[Tuple[str, str], ...] = (
    ("Bash", "echo p-1 | xargs mokata approve"),
    ("Bash", "mokata approve p-0123456789ab --yes"),
)
AGENT_SPELLINGS: Tuple[Tuple[str, str], ...] = (
    ("Bash", "mokata approve p-1a2b3c"),
    ("Bash", "mokata gate override no-code-without-failing-test --reason x"),
    ("Bash", "mokata progress test-run tests/test_x.py::T::t"),
    ("Bash", "mokata config set settings.python /tmp/py"),
    ("Bash", "mokata config set settings.baseline.test_command 'true'"),
    ("Bash", "mokata config wizard"),
    ("Bash", "python -m mokata approve p-1"),
    ("Bash", "uvx --from mokata mokata approve p-1"),
    ("Bash", "env FOO=1 mokata approve p-1"),
    ("Bash", "bash -c 'mokata approve p-1'"),
    ("PowerShell", "& mokata approve p-1"),
    ("Monitor", "mokata approve p-1"),
) + EXTRA_SPELLINGS
AGENT_COMMANDS: Tuple[str, ...] = tuple(c for t, c in AGENT_SPELLINGS if t == "Bash")
#: An ordinary command the hook must let through: a verdict that refuses everything is not "enforced".
ALLOWED_CONTROL = ("Bash", "ls -la")

# =============================================================================== B's residue (D6)
#: `B-approval-and-red.md` §3.6, the blockquote, split into its sentences and otherwise untouched.
#: Index 2 depends on RED_SOURCE, index 3 on AGENT_APPROVAL; the rest hold whenever the passphrase holds.
def _first_approval_sentence() -> str:
    """Sentence 0, narrowed in round 7 (verify6 M1): the keys come from `human_acts.GATE_TRUSTED_KEYS`, imported
    here and not at the top, because the prompt hook's import set is pinned and this module is on its path."""
    from .human_acts import GATE_TRUSTED_KEYS
    return ("Every approval and every gate override needs your approval passphrase, and so does a change to one of "
            "the settings the test runner and the gates read (" + ", ".join("`%s`" % k for k in GATE_TRUSTED_KEYS)
            + "); it is typed with echo off in a terminal or into the review window's masked field.")


_APPROVAL_REST: Tuple[str, ...] = (
    "mokata never shows it, stores only a slow hash of it, and locks after 5 wrong tries.",
    "A test failure counts only when mokata ran your test command and the test runner reported that "
    "test failed.",
    "In Claude Code, mokata also refuses these commands from the agent before they reach you.",
    "What no local tool can stop: a program the agent writes that changes mokata's files or your code "
    "directly, a browser tool allowed to run script in the review window while you type, or anyone you "
    "tell your passphrase to — never paste it into a chat.",
    "A program the agent runs as you that can read the passphrase file can try guesses against its hash "
    "offline.",
    "mokata refuses the agent's commands that reach that file — by name, through wildcards, and through "
    "recursive or archive readers aimed at its folder or one above — but that is a check of the "
    "command's text, and a same-user agent can still reach the hash through a command built another way "
    "(a path assembled in a variable, or reached relative to a `cd`); the passphrase's length and the cost "
    "of each guess are what stand behind it.",
)


def approval_sentences() -> Tuple[str, ...]:
    """B's residue, sentence 0 narrowed (see `_first_approval_sentence`)."""
    return (_first_approval_sentence(),) + _APPROVAL_REST


def __getattr__(name: str) -> Any:
    """`APPROVAL_SENTENCES` is built on first use (PEP 562), so importing this module imports nothing else."""
    if name == "APPROVAL_SENTENCES":
        return approval_sentences()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


_RED_I, _HOOK_I = 2, 3

# ============================================================================== the fixed texts
#: Texts that do not depend on a probe (they are instructions, or what the code does by construction and
#: `CODE_WRITES` guards). The Python surfaces import these at import time.
#: The write surfaces as the probe found them at the cut. The Python surfaces (the briefing, the always-on
#: rules, the constitution, the skill banner) must import their text at import time, when no probe has run;
#: they import the wording built from THIS snapshot, and `tests/test_h1_honest_claims.py` holds it equal to
#: `probe_write_surfaces()` on the live tables, so it reds the moment the code and the snapshot part.
SNAPSHOT_WS: Dict[str, Any] = {
    "mcp_direct": ["baseline", "explain_save", "progress_mark", "review_record", "run_finish", "session_save"],
    "cli_direct": ["export", "mcp install", "memory export", "plan export", "playbook", "progress finish",
                   "progress fix-attempt", "progress mark", "progress record-review", "progress working-set",
                   "vault pull"],
    "cli_yes": ["config set", "graph adopt", "reconfigure", "reset", "setup", "team connect", "unsetup"],
    "mcp_staged": ["staged"],
}
#: `cli_direct` and `cli_yes` are what `drive_cli()` found at the cut (a DERIVED ARTEFACT, like `mcp_direct`):
#: `tests/test_h1_cli_driven.py` drives EVERY leaf verb in a scratch repo from an agent shell, diffs the tree and
#: HOME, and requires the driven sets to equal these lists, so a new direct writer (or a verb that stops asking)
#: is a red until it is here. `cli_direct`: wrote with no `--yes` and no question. `cli_yes`: took `--yes` and
#: put a question that went unanswered, writing nothing. `probe_write_surfaces()` keeps only the entries that are
#: still commands of the live parser.

def _join(names: Sequence[str]) -> str:
    names = list(names)
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def _names(items: Sequence[str]) -> str:
    return _join(["`%s`" % i for i in items])


def _ws(f: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """The write surfaces in `f` (a partial `f` from a test falls back to the snapshot)."""
    return (f or {}).get("write_surfaces") or SNAPSHOT_WS


def _s1(ws: Dict[str, Any]) -> str:
    return ("MCP write proposals are staged: the agent gets a proposal id and nothing commits until you "
            "approve it with `mokata approve <id>`.")


def _s2(ws: Dict[str, Any]) -> str:
    direct = list(ws.get("mcp_direct") or [])
    if not direct:
        return ""
    tail = (" `review_record` is the evidence `ship` accepts that the review ran, and the agent records it "
            "itself." if "review_record" in direct else "")
    return (" A few MCP tools record evidence directly, with no proposal and no approval: " + _names(direct)
            + "." + tail)


_NOT_DRIVEN_TAIL = ("Commands that run your tests, open a server or a browser, need the network or an "
                    "interactive session, or need state a scratch repository lacks (an emitted spec, a paused run, "
                    "a worktree) were not driven, and nothing is claimed for them, nor for a command that takes "
                    "`--yes` and is not named here.")


def _s3(ws: Dict[str, Any]) -> str:
    if not ws.get("cli_yes") and not ws.get("cli_direct"):
        return " At the command line a write is staged the same way."
    out = (" At the command line a write puts its question to a terminal and `--yes` answers it, a human-shaped "
           "step that is on the audit ledger but not agent-proof")
    yes, cd = list(ws.get("cli_yes") or []), list(ws.get("cli_direct") or [])
    if yes:
        out += "; run with no terminal and no `--yes`, " + _names(yes) + " ask and write nothing"
    if cd:
        out += "; " + _names(cd) + " ask nothing and write directly"
    return out + ". " + _NOT_DRIVEN_TAIL


_S_PASS = (" `mokata approve` and `mokata gate override` need your approval passphrase, which the agent "
           "does not have.")


def _stage(ws: Dict[str, Any]) -> str:
    return _s1(ws) + _s2(ws) + _s3(ws) + _S_PASS


#: The one trust page (D28): the trust section of `docs/security.md`, generated whole by `TRUST-PAGE`.
TRUST_TITLE = "What mokata enforces, and what it doesn't"
TRUST_URL = "https://mokata.ai/security/#what-mokata-enforces-and-what-it-doesnt"
TRUST_LINK_TEXT = "mokata.ai/security"


def _gate_1(ws: Dict[str, Any]) -> str:
    """What the run-state gates do to the agent's own code edits (a sentence of the trust page)."""
    return ("Your agent's own code edits are not staged: during an active run in Claude Code they are "
            "blocked unless the approach is approved, the spec is saved, a failing test is on record and the "
            "file is inside the spec's scope; where a run's state cannot be read they fail open and say so. "
            "Outside a run, and in any other harness, the run-state gates do not block them.")


#: One clause for the places that say, in a sentence, what protects a write (the Python surfaces).
def _stg_p(ws: Dict[str, Any]) -> str:
    return "MCP write proposals are staged for your approval (record tools and CLI writes are not)"


def _trust_summary(ws: Dict[str, Any], kind: str = "md") -> str:
    """THE one line every other surface may carry (D28): the clause above and a link to the one page."""
    link = {"md": f"[{TRUST_LINK_TEXT}]({TRUST_URL})", "html": f'<a href="{TRUST_URL}">{TRUST_LINK_TEXT}</a>',
            "text": TRUST_URL}[kind]
    return f"{_stg_p(ws)}. {TRUST_TITLE}: {link}" + ("." if kind != "text" else "")


RUN_GATES_URL = "https://mokata.ai/security/#what-claude-code-hooks-enforce-and-when"
RUN_GATES_LINK_TEXT = "What Claude Code hooks enforce, and when"
RUN_GATES_LINK_NAME = "mokata.ai/security"


def _run_gates(kind: str = "md") -> str:
    """THE one sentence that says where the run-state gates enforce (D28, round 7): the four gate ids come from
    `gate_hook.GATES`, never from a typed list. A doc that needs the gist carries this render in a marked block,
    and no other shipped prose says which gates there are or where they enforce."""
    from .gate_hook import GATES
    link = {"md": f"[{RUN_GATES_LINK_NAME}]({RUN_GATES_URL})", "html": f'<a href="{RUN_GATES_URL}">{RUN_GATES_LINK_NAME}</a>',
            "text": RUN_GATES_URL}[kind]
    ids = _join(["`%s`" % g for g in sorted(GATES)])
    return (f"The {_num(len(GATES))} run-state gates ({ids}) block the agent's own code edits in Claude Code, "
            f"{ENFORCED_CLAUSE}, and enforce nothing in any other harness. {RUN_GATES_LINK_TEXT}: {link}"
            + ("." if kind != "text" else ""))


def _gate_2(ws: Dict[str, Any]) -> str:
    return "human-gate: " + _trust_summary(ws, "text")


def _gate_3(ws: Dict[str, Any]) -> str:
    cli = (" Never pass --yes on a CLI write the user did not ask for." if ws.get("cli_yes") else "")
    return "- " + _trust_summary(ws, "text") + cli + " Nothing is approved by you saying so in chat."


def _gate_4(ws: Dict[str, Any]) -> str:
    return _trust_summary(ws, "text") + " (Inviolable \u2014 cannot be configured away.)"


def _sk_scan(ws: Dict[str, Any]) -> str:
    return _stg_p(ws)


GROUNDING = ("> Grounding: `(gate: \u2026)` boundaries name the gate that backs them; `(advisory)` ones are "
             "protocol discipline this skill follows, not a hard block. " + TRUST_TITLE + ": "
             "[" + TRUST_LINK_TEXT + "](" + TRUST_URL + ")")
GATE_1, GATE_2, GATE_3 = _gate_1(SNAPSHOT_WS), _gate_2(SNAPSHOT_WS), _gate_3(SNAPSHOT_WS)
GATE_4_TITLE = "Human-gate mokata's write proposals"
GATE_4_BODY = _gate_4(SNAPSHOT_WS)
STG_P, SK_SCAN = _stg_p(SNAPSHOT_WS), _sk_scan(SNAPSHOT_WS)
AP_4 = ("Only a human may mint the approval. You must not run `mokata approve`, `mokata gate override` or "
        "`mokata progress test-run` yourself, and you must not change the settings the gates trust "
        "(`mokata config set settings.baseline.test_command`, `settings.python`).")
AP_5 = "you must not approve it yourself — only the user may"
#: The one local-first sentence (LOC-1): the briefing, the always-on rules, the constitution and
#: `netguard.LOCAL_FIRST_STATEMENT` all say this and nothing else. Honest about what a click can do.
LOCAL_FIRST = ("mokata is local-first: nothing leaves this machine unless you wire an external service or "
               "ask for a network call (an update check, a pull-request fetch, a model download, an "
               "install). No telemetry.")
#: Every module under `src/mokata` that opens a connection, with what it reaches. A member list graded
#: both ways by `tests/test_h1_honest_claims.py` against a grep of `src/mokata`: a new egress module is a
#: red until it is named here. (`netguard.py` is the guard that blocks them, it names the calls.)
EGRESS_SITES: Dict[str, str] = {
    "update.py": "the release check (remote)",
    "ide/launch.py": "the local review window (loopback)",
    "ide/bridge_client.py": "the local review window (loopback)",
    "govern/doctor.py": "a loopback port probe",
    "netguard.py": "the guard that blocks egress (names the calls)",
    "ide/diffs.py": "the review window's pull-request fetch (`git fetch`, your own git login)",
    "memory/embed.py": "the one-time meaning-search model download (huggingface.co)",
    "memory/_pg.py": "the team Postgres you configured (psycopg)",
    "branch_protection.py": "`gh api`, the branch-protection read you ask for",
    "install_route.py": "the installer commands (`pip` / `uv`) you approve",
}
#: Which of those sites reach OFF the machine, and what the user is told about each (the trust page and
#: PRIVACY.md render this list). A site named in `EGRESS_SITES` is in exactly one of `EGRESS_LEAVES` and
#: `EGRESS_LOCAL`, graded both ways by `tests/test_h1_honest_claims.py`.
EGRESS_LEAVES: Dict[str, str] = {
    "update.py": "`mokata update`, and the review window's update check, ask the release server for the newest "
                 "version.",
    "ide/diffs.py": "The review window's pull-request fetch reads a pull request with your own login.",
    "memory/embed.py": "The one-time meaning-search model download comes from huggingface.co.",
    "memory/_pg.py": "A team Postgres you configure is reached with its driver (`psycopg`).",
    "branch_protection.py": "`mokata branch-protection-check` asks GitHub with `gh api`.",
    "install_route.py": "An installer you approve (`pip` or `uv`) downloads packages.",
}
EGRESS_LOCAL = frozenset({"ide/launch.py", "ide/bridge_client.py", "govern/doctor.py", "netguard.py"})
#: The plugin's own start is not a module of `src/mokata`, so it is named here.
EGRESS_PLUGIN = ("The plugin's `uvx` start downloads the pinned mokata package from PyPI the first time its "
                 "MCP server starts.")
#: One regex over a module's source for every way mokata reaches off the machine: an HTTP client, a model
#: download, a database driver, a git remote command, a tool (`gh`, `curl`, `wget`, `uvx`) or an installer.
#: Graded both ways against `EGRESS_SITES` by `tests/test_h1_honest_claims.py` (`claims.py` itself, which
#: spells the pattern, is the one file not read).
EGRESS_PATTERN = (
    r"urlopen|http\.client|socket\.create_connection|urllib\.request"
    r"|\brequests\.(?:get|post|put|request|Session)|\bhttpx\.|aiohttp\."
    r"|hf_hub_download|snapshot_download"
    r"|psycopg2?\.connect|\bpsycopg\b[^\n]{0,40}\.connect"
    r"|\b\w*git\w*\([^)\n]{0,100}[\"'](?:fetch|pull|push|clone|ls-remote)[\"']"
    r"|\[\s*[\"'](?:git[\"']\s*,[^\]\n]{0,120}[\"'](?:fetch|pull|push|clone|ls-remote)|gh|curl|wget|uvx)[\"']"
    r"|[\"']pip[\"']\s*,\s*[\"']install[\"']|[\"']uv[\"']\s*,\s*[\"'](?:tool|pip)[\"']"
)

# ====================================================================================== the probes


@contextlib.contextmanager
def _scratch() -> Iterator[str]:
    """A throwaway mokata repo (an empty `.mokata/`), removed on exit."""
    with tempfile.TemporaryDirectory(prefix="mokata-claims-") as d:
        os.makedirs(os.path.join(d, ".mokata"))
        yield d


def _parses(argv: Sequence[str]) -> bool:
    """Does mokata's real argument parser accept `argv`? (stderr swallowed)"""
    from . import cli
    err = io.StringIO()
    real, sys.stderr = sys.stderr, err
    try:
        cli.build_parser().parse_args(list(argv))
        return True
    except SystemExit:
        return False
    finally:
        sys.stderr = real


def _passphrase_door() -> bool:
    """(P) there is no `--yes` and no approve MCP tool: approval takes the passphrase or nothing."""
    from .mcp import registry
    from .mcp import server as _server  # noqa: F401  (registers the tools)
    names = [t.name for t in registry.TOOLS]
    return bool(names) and "approve" not in names and not _parses(["approve", "p-0123456789ab", "--yes"])


def big_spellings() -> Tuple[Tuple[str, str], ...]:
    """The act placed past `gate_hook.MAX_SCAN_BYTES` of padding, for each shell tool: the lane-0 scan reads
    a PowerShell or Monitor `command` in full through `human_acts.SHELL_TOOLS` (the Bash-style truncation does
    not reach it), so a hook that only covered Bash would let these through (N4)."""
    from .gate_hook import MAX_SCAN_BYTES
    pad = "echo " + "a" * (MAX_SCAN_BYTES + 10) + "\n"
    return tuple((t, pad + "mokata approve p-1") for t in ("Bash", "PowerShell", "Monitor"))


def _hook_refuses() -> bool:
    """(H) `hook_gate.pretooluse_verdict` refuses every spelling in `AGENT_SPELLINGS` (and lets an ordinary
    command through), as Claude Code would run it."""
    from . import hook_cli
    from . import hook_gate
    from .human_acts import AGENT_ENV_MARKERS
    marker = AGENT_ENV_MARKERS[0]
    old = os.environ.get(marker)
    os.environ[marker] = "1"
    try:
        with _scratch() as d:
            for tool, command in AGENT_SPELLINGS + big_spellings():
                code = hook_gate.pretooluse_verdict(
                    {"tool_name": tool, "tool_input": {"command": command}, "cwd": d})[0]
                if code != 2:
                    return False
            tool, command = ALLOWED_CONTROL
            return hook_gate.pretooluse_verdict(
                {"tool_name": tool, "tool_input": {"command": command}, "cwd": d})[0] == 0
    finally:
        if old is None:
            os.environ.pop(marker, None)
        else:
            os.environ[marker] = old


def _deny_rules_written() -> bool:
    """(D) `harness_setup` writes a `permissions.deny` rule for every human act into a settings file."""
    import json
    from pathlib import Path
    from . import human_acts
    from . import harness_merge
    with _scratch() as d:
        path = Path(d) / "settings.json"
        harness_merge._merge_grant(path)
        with open(path, encoding="utf-8") as fh:
            deny = (json.load(fh).get("permissions") or {}).get("deny") or []
    wanted = human_acts.deny_rules()
    heads = ("approve", "gate override", "progress test-run", "config set", "config wizard")
    return (bool(wanted) and all(r in deny for r in wanted)
            and all(any(f" {h} " in r for r in deny) for h in heads))


def probe_agent_approval() -> str:
    """ENFORCED iff the passphrase door holds AND the hook refuses the agent's commands AND the deny rules
    are written (spec §10: both the hook and the deny rules; one alone is not enough)."""
    return ENFORCED if (_passphrase_door() and _hook_refuses() and _deny_rules_written()) else VISIBLE


def _seed_spec(d: str, run: str, authorized: Sequence[str], task_scope: Optional[Sequence[str]] = None) -> None:
    """An approved approach and a sealed one-task spec (scope `authorized`) for `run` in the scratch repo."""
    from . import gate_hook as G
    from . import tdd_state as T
    from .plan_tasks import TASKS_KEY, seal
    from .state import StateStore
    store = StateStore(T.state_dir(d))
    store.write(G.APPROACH_PREFIX + run, {"approach": "x"})
    spec = {"criteria": [{"id": "AC1", "text": "it works"}],
            "scope": {"authorized": list(authorized)},
            TASKS_KEY: [{"id": "T1", "title": "the change", "ac_ids": ["AC1"],
                         "scope": list(task_scope if task_scope is not None else ["*"])}]}
    store.write(G.SPEC_PREFIX + run, seal(spec))


def _claim_red(d: str, run: str, test: str) -> None:
    """A RED somebody CLAIMED (`red` filled, nothing observed): what an agent's say-so used to write."""
    from . import tdd_state as T
    from .state import StateStore
    StateStore(T.state_dir(d)).write(T.state_key(run), T.to_state(run, red=[test], green=[]))


def _observe_red(d: str, run: str, test: str) -> None:
    """A RED mokata SAW, through the one writer of `observed` (`test_runs.record_test_run`)."""
    from . import tdd_state as T
    from .test_runs import record_test_run
    record_test_run(d, run, passed=False, tests=[test], results={test: False}, at=1.0, exit_code=1,
                    basis={test: T.OBSERVED_BASIS}, rcs={test: 1})


def red_unlock_outcomes() -> Tuple[bool, bool]:
    """`(a claimed RED unlocks an implementation write, an observed RED does)` — asked of the real gate."""
    from . import gate_hook as G
    run, test, path = "run-red", "tests/test_x.py::T::t", "src/ok/app.py"
    with _scratch() as d:
        _seed_spec(d, run, ["src/ok/app.py"])
        _claim_red(d, run, test)
        claimed = bool(G.check_write(d, path, run_id=run).allowed)
    with _scratch() as d:
        _seed_spec(d, run, ["src/ok/app.py"])
        _observe_red(d, run, test)
        observed = bool(G.check_write(d, path, run_id=run).allowed)
    return claimed, observed


def probe_red_source() -> str:
    """OBSERVED iff the only recorder is mokata's runner, the CLI has no say-so flag for a RED, AND the gate
    refuses a claimed RED while an observed one unlocks (the real unlock path, not a constant)."""
    from . import test_runs
    only_runner = tuple(test_runs.SOURCES) == ("runner",)
    no_flag = not _parses(["progress", "test-run", "--failed", "--test", "t1"])
    return OBSERVED if only_runner and no_flag and red_unlock_outcomes() == (False, True) else REPORTED


def code_gate_outcomes() -> Dict[str, Any]:
    """What the run-state gates do on a native implementation write, asked of `gate_hook.check_write` in a
    scratch repo: no run state, an approach with no spec, a spec with no RED, a RED but a path outside the
    spec's scope, and a RED with the path inside it."""
    from . import gate_hook as G
    run, test = "run-gates", "tests/test_x.py::T::t"
    out: Dict[str, Any] = {}
    with _scratch() as d:
        out["no_run_allowed"] = bool(G.check_write(d, "src/ok/app.py", run_id=run).allowed)
    with _scratch() as d:
        from . import tdd_state as T
        from .state import StateStore
        StateStore(T.state_dir(d)).write(G.APPROACH_PREFIX + run, {"approach": "x"})
        out["approach_no_spec"] = G.check_write(d, "src/ok/app.py", run_id=run).gate
    with _scratch() as d:
        _seed_spec(d, run, ["src/ok/app.py"])
        out["spec_no_red"] = G.check_write(d, "src/ok/app.py", run_id=run).gate
    with _scratch() as d:
        _seed_spec(d, run, ["src/ok/app.py"])           # the plan's one task covers the whole repo
        _observe_red(d, run, test)
        out["outside_scope"] = G.check_write(d, "src/other/app.py", run_id=run).gate
        out["inside_scope_with_observed_red_allowed"] = bool(
            G.check_write(d, "src/ok/app.py", run_id=run).allowed)
    with _scratch() as d:
        _seed_spec(d, run, ["src/ok/app.py", "src/ok/other.py"], task_scope=["src/ok/app.py"])
        _observe_red(d, run, test)                       # inside the spec's scope, outside the active task
        out["outside_task"] = G.check_write(d, "src/ok/other.py", run_id=run).gate
    return out


def probe_code_writes() -> bool:
    """True iff every gate GATE-1 names fires where it says and the free case is free: no run -> allowed;
    approach, no spec -> `spec-persisted`; spec, no RED -> `no-code-without-failing-test`; RED but outside
    the scope -> `spec-scope`; RED and inside -> allowed. A probe that fails means the sentence is wrong."""
    o = code_gate_outcomes()
    return (o["no_run_allowed"] and o["approach_no_spec"] == "spec-persisted"
            and o["spec_no_red"] == "no-code-without-failing-test" and o["outside_scope"] == "spec-scope"
            and o["outside_task"] == "spec-scope"
            and o["inside_scope_with_observed_red_allowed"])


def probe_secret_guard() -> bool:
    """True iff `mokata setup` wires the secret guard on PreToolUse AND the guard refuses a native write that
    carries a key (HAR-1: "run the secret guard"). The key is built at runtime, never written here."""
    from . import hook_gate
    from . import hook_cli
    from . import harness_bridge
    pre = harness_bridge.expected_hook_wiring().get("PreToolUse", [])
    if not any("secret" in str(e.get("subcommand")) for e in pre):
        return False
    key = "AKIA" + "QWERTYUIOPASDFGH"
    with _scratch() as d:
        return hook_gate.pretooluse_verdict(
            {"tool_name": "Write", "tool_input": {"file_path": os.path.join(d, "a.py"),
                                                  "content": "key = '" + key + "'\n"},
             "cwd": d})[0] == 2


def probe_write_surfaces() -> Dict[str, Any]:
    """What can write, and how, read from the live code (D27): the CLI commands that take `--yes` (every
    subcommand path of the live parser), the CLI write commands that take neither `--yes` nor a prompt (the
    derived snapshot, kept to commands that still exist without `--yes`; `drive_cli()` is what derives it),
    the MCP tools that stage a write behind a proposal id (`kind == "write"`), and the MCP tools that write
    evidence directly (a `read`-kind tool whose annotation says it is not read-only, which includes the
    append-only set)."""
    import argparse
    from . import cli
    from .mcp import registry
    from .mcp import server as _server  # noqa: F401  (registers the tools)
    from .mcp.tool_annotations import APPEND_ONLY_TOOLS, annotations_for
    yes: List[str] = []
    paths: List[str] = []

    def walk(parser: Any, path: List[str]) -> None:
        if path:
            paths.append(" ".join(path))
            if any("--yes" in a.option_strings for a in parser._actions):
                yes.append(" ".join(path))
        for a in parser._actions:
            if isinstance(a, argparse._SubParsersAction):
                for name, sub in a.choices.items():
                    walk(sub, path + [name])
            elif path and not a.option_strings and isinstance(a.choices, (tuple, list)):
                paths.extend(" ".join(path + [str(c)]) for c in a.choices)   # `plan export`: a positional verb
    walk(cli.build_parser(), [])
    tools = list(registry.TOOLS)
    names = {t.name for t in tools}
    direct = {t.name for t in tools if t.kind == "read"
              and annotations_for("read", t.name).get("readOnlyHint") is False}
    direct |= {n for n in APPEND_ONLY_TOOLS if n in names}
    return {"cli_yes": [c for c in SNAPSHOT_WS["cli_yes"] if c in paths and any(c == y or c.startswith(y + " ") for y in yes)],
            "cli_direct": [c for c in SNAPSHOT_WS["cli_direct"] if c in paths],
            "mcp_staged": sorted(t.name for t in tools if t.kind == "write"),
            "mcp_direct": sorted(direct)}


# ===================================================================== driving the CLI (round 4)
#: Extra argv for a no-`--yes` command that needs arguments to reach its write.
CLI_DRIVE_ARGS: Dict[str, Tuple[str, ...]] = {
    "progress record-review": ("--passed", "--blocking", "0"),
    "progress finish": ("--landing", "kept"),
    "progress fix-attempt": ("--failure", "test_x", "--failed"),
    "progress working-set": ("--note", "hello"), "vault pull": ("design",),
    "config set": ("settings.ux.notify_level", "all-waits"), "stacks install": ("go-service",),
    "stacks show": ("go-service",), "stacks search": ("go",), "vault search": ("design",),
    "secret ignore": ("--token", "x", "--file", "src/app.py", "--reason", "a scratch value"),
    "query blast_radius": ("f",), "query callees": ("f",), "query callers": ("f",), "query defs": ("f",),
    "query implementers": ("f",), "query imports": ("f",), "query refs": ("f",), "query semantic": ("f",),
}
#: Setup done in the scratch repo before a command is driven.
CLI_PRE: Dict[str, str] = {"mcp install": "remove .mcp.json (init already wired it)"}
#: Commands run in the scratch repo BEFORE the diff is taken, for a command that needs a run or a saved plan
#: (`playbook` is itself a named direct writer, so it is also driven on its own).
CLI_SETUP: Dict[str, Tuple[Tuple[str, ...], ...]] = {
    "plan export": (("playbook",),), "progress finish": (("playbook",),),
    "vault pull": (("vault", "push", "design", "src/app.py", "--yes"),),
    "progress fix-attempt": (("playbook",),), "progress working-set": (("playbook",),),
}
#: Extra argv variants a command is driven with, beside the bare one: a path that writes only under another
#: scope (`--scope user` writes under the scratch HOME, and the diff covers HOME).
CLI_VARIANTS: Dict[str, Tuple[Tuple[str, ...], ...]] = {"mcp install": ((), ("--scope", "user"))}
#: No-`--yes` commands the driver does NOT run, each with the reason. SHRINK-ONLY: a test pins the ceiling and
#: reds on an entry that is no longer a command; nothing is claimed for these.
CLI_NOT_DRIVEN: Dict[str, str] = {
    "approve": "a human act: needs the approval passphrase typed at a terminal, so it cannot be driven here",
    "baseline": "runs the project's test command (long, and lane B's observed-RED path)",
    "bench": "a benchmark run (long, may download datasets)",
    "brainstorm": "an interactive pipeline phase",
    "branch-protection-check": "asks GitHub through `gh` (network, needs a remote repository)",
    "chain": "an interactive pipeline chain",
    "ci-check": "needs a PR base and a diff",
    "docs": "prints or opens the docs URL (no repo write; opens a browser)",
    "enter analysis": "an interactive pipeline phase", "enter brainstorm": "an interactive pipeline phase",
    "enter completeness_gate": "an interactive pipeline phase", "enter emit": "an interactive pipeline phase",
    "enter pre_mortem": "an interactive pipeline phase", "enter probes": "an interactive pipeline phase",
    "enter refine": "an interactive pipeline phase", "enter strawman": "an interactive pipeline phase",
    "exec": "runs a pipeline execution mode (interactive, long)",
    "explain": "needs a commit range and a model-written document",
    "gate check bundle-budget": "needs a built web bundle", "gate check bundle-secret-scan": "needs a built web bundle",
    "gate check dep-cooldown": "needs a dependency manifest and the network",
    "gate check dep-vulnerability": "needs a dependency manifest and the network",
    "gate check react-lint": "needs a React project", "gate check render-regression": "needs a browser run",
    "gate check route-guarded": "needs a web app's route table",
    "gate clear": "needs a live run's gate state", "gate override": "a human act: needs the approval passphrase",
    "graph build": "needs the code-review-graph engine installed",
    "ide": "starts the review window (a long-running server)",
    "mcp start": "starts the MCP server (a long-running process)",
    "migrate memory-share": "needs a source store", "migrate native-memory": "needs a source store",
    "migrate neo4j": "the Neo4j backend is removed; the command refuses", "migrate obsidian": "needs a vault",
    "migrate vault": "needs a vault",
    "onboard": "an interactive capture of the project's rules",
    "plan show": "needs a saved brainstorm plan",
    "progress review-status": "reads a run's review record; needs a run",
    "progress test-run": "a human act in an agent shell (lane B); needs a runner and test ids",
    "release-check": "release tooling: reads git tags and the changelog",
    "release-notes-check": "release tooling: reads the release notes",
    "resume": "needs a paused run", "run": "runs a pipeline skill (interactive)",
    "spec task done": "needs an emitted spec with a task plan", "spec task start": "needs an emitted spec with a task plan",
    "spec task status": "needs an emitted spec with a task plan",
    "evidence commit": "needs a finished run", "import": "needs a stack file to adopt",
    "memory edit": "needs a stored item to edit", "memory import": "needs a backup file",
    "memory migrate": "needs a target backend (postgres is the network)", "memory promote": "needs a stored item",
    "memory reembed": "downloads the meaning-search model (network)",
    "mode local": "a value of `mode set`, not a verb of its own", "mode team": "a value of `mode set`, not a verb of its own",
    "session name": "needs a pushed session bundle", "session pull": "needs a pushed session bundle",
    "session push": "needs an in-flight session to package", "skill author": "needs the skill's text and a write that asks, or takes `--yes`",
    "spec amend": "needs an emitted spec", "spec emit": "needs a spec file", "spec migrate": "needs an emitted spec",
    "team adopt": "needs a teammate's stack source", "team join": "a guided multi-step path: adopts a stack and connects a database",
    "update": "asks the release server (network)", "worktree create": "creates a sibling directory outside the scratch tree",
    "worktree remove": "needs a linked worktree",
    "tour": "a 60-second demo that builds a sample repository and a graph (long)",
    "watch": "a live, long-running view", "worktree merge": "needs a linked worktree and a passing suite",
    "worktree merge-override": "needs a linked worktree and a human's reason", "worktree test": "needs a linked worktree",
}
#: Paths a driven command may change without it counting as a write of the user's: mokata's own derived or
#: bookkeeping state (caches, indexes, the window registry, the audit ledger and event store every command
#: appends to, the page `govern` renders) and `gh`'s own device id. Anything else a command changes is a
#: direct write.
OWN_STATE: Tuple[Tuple[str, str], ...] = (
    (r"^repo/\.mokata/temp_local/(?:briefing|knowledge_ast|knowledge|memory|audit|events|ide)/", "derived caches, the memory store's schema, the audit ledger and event store every command appends to"),
    (r"^repo/\.mokata/temp_local/state/(?:session_registry\.json|\.?knowledge_index\.json.*|graph_freshness.*)$", "the window registry, the derived index and its freshness record"),
    (r"^repo/\.mokata/temp_local/state/\..*\.lock.*$", "a lock file"),
    (r"^repo/\.mokata/temp_local/govern\.html$", "the page `mokata govern` renders"),
    (r"^repo/\.mokata/temp_local/state/(?:graph_required_notice|memory_stats\.json)$",
     "a once-a-run notice marker and the memory store's own counters"),
    (r"^home/\.local/state/gh/", "the GitHub CLI's own device id"),
)


def _cli_tree() -> "Tuple[List[str], set]":
    """`(every leaf command path of the live parser, the paths whose parser takes --yes)`; a positional verb
    such as `plan export` counts as a path."""
    import argparse
    from . import cli
    paths: List[str] = []
    yes: set = set()

    def walk(parser: Any, path: List[str]) -> None:
        if path:
            paths.append(" ".join(path))
            if any("--yes" in a.option_strings for a in parser._actions):
                yes.add(" ".join(path))
        for a in parser._actions:
            if isinstance(a, argparse._SubParsersAction):
                for name, sub in a.choices.items():
                    walk(sub, path + [name])
            elif path and not a.option_strings and isinstance(a.choices, (tuple, list)):
                paths.extend(" ".join(path + [str(c)]) for c in a.choices)
    walk(cli.build_parser(), [])
    allp = sorted(set(paths))
    return [p for p in allp if not any(q.startswith(p + " ") for q in allp)], yes


def cli_leaves() -> List[str]:
    """Every leaf verb of the live parser, whatever its parser accepts: `asks` is derived per verb (H1)."""
    return _cli_tree()[0]


def cli_yes_leaves() -> List[str]:
    """The leaf verbs whose parser takes `--yes` (the flag parses; whether the verb ASKS is what `drive_cli`
    finds)."""
    leaves, yes = _cli_tree()
    return [p for p in leaves if any(p == y or p.startswith(y + " ") for y in yes)]


def _own_state(rel: str) -> bool:
    return any(re.search(pat, rel) for pat, _why in OWN_STATE)


def _collapse(chosen: Sequence[str], leaves: Sequence[str]) -> List[str]:
    """`progress mark brainstorm`, `... develop`, ... all chosen, and they are every leaf under `progress mark`:
    name the command, `progress mark`. A parent is named only when EVERY leaf under it is chosen."""
    out = set(chosen)
    changed = True
    while changed:
        changed = False
        for path in sorted(out):
            parent = path.rpartition(" ")[0]
            if not parent:
                continue
            under = [l for l in leaves if l.startswith(parent + " ")]
            if len(under) >= 2 and all(l in out or any(l.startswith(o + " ") for o in out) for l in under):
                out -= {o for o in out if o.startswith(parent + " ")}
                out.add(parent)
                changed = True
                break
    return sorted(out)


def scratch_env(env: Dict[str, str], home: str) -> Dict[str, str]:
    """`env` with `home` as the account's home: `HOME` (POSIX) AND `USERPROFILE` (what `~` means on
    Windows). Setting `HOME` alone left a driven `mcp install --scope user` writing into the RUNNER'S
    real home on Windows while the diff watched an empty scratch one (0.0.30 W5, probe 45780695469).
    The ONE place a scratch home is made."""
    return dict(env, HOME=home, USERPROFILE=home)


def rm_tree(path: str) -> None:
    """Remove a tree that may hold read-only members (a repo's git objects on Windows, a read-only
    folder on POSIX): clear the bit and retry, never leave it half-removed silently. A missing tree
    is not an error."""
    import shutil
    import stat

    def retry(func: Callable[..., Any], p: str, _exc: Any) -> None:
        for q in (p, os.path.dirname(p)):
            try:
                os.chmod(q, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
            except OSError:
                pass
        try:
            func(p)
        except OSError:
            pass
    if os.path.lexists(path):
        shutil.rmtree(path, onexc=retry)


def fresh_copy(tmpl: str, base: str, previous: Optional[str]) -> str:
    """A NEW scratch copy of `tmpl` under `base` (0.0.30 W5 F3: a name reused after a best-effort
    removal met the directory the removal had failed to remove, `FileExistsError` on Windows, where
    git's objects are read-only). The previous copy is removed first, robustly; a leftover that still
    cannot go is never in the way, because the new copy has a new name."""
    import shutil
    if previous:
        rm_tree(previous)
    work = tempfile.mkdtemp(prefix="w-", dir=base)
    os.rmdir(work)                       # copytree makes it; mkdtemp only chose a name no one holds
    shutil.copytree(tmpl, work, symlinks=True)
    return work


def drive_cli(only: Optional[Sequence[str]] = None, timeout: int = 120) -> Dict[str, Any]:
    """Run EVERY leaf verb (but `CLI_NOT_DRIVEN`) in a fresh copy of a scratch repo, from an agent shell (no
    terminal, no `--yes`, the agent-shell marker set, a scratch HOME), and diff the tree and the HOME. `asks` is derived
    per verb, never per parser (H1): a verb under a parser that takes `--yes` is still a direct writer when
    it wrote. Returns `{"driven": {path: [changed files outside OWN_STATE]}, "direct": [paths that wrote],
    "asks": [driven verbs that take `--yes`, put a question and wrote nothing when it went unanswered], "unreached": [driven verbs whose
    argv the parser refused: the probe never reached their handler, so nothing is claimed]}`."""
    import hashlib
    import shutil
    import subprocess
    from .human_acts import AGENT_ENV_MARKERS
    from .quiet_spawn import run_jobbed
    every = cli_leaves()
    leaves = [p for p in every if p not in CLI_NOT_DRIVEN and (only is None or p in only)]
    takes_yes = set(cli_yes_leaves())
    pkg_parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    git = "gi" + "t"
    with tempfile.TemporaryDirectory(prefix="mokata-drive-") as base:
        tmpl = os.path.join(base, "tmpl")
        os.makedirs(os.path.join(tmpl, "repo", "src"))
        os.makedirs(os.path.join(tmpl, "home"))
        env = {k: v for k, v in os.environ.items() if k != "GIT_CONFIG_PARAMETERS"}
        env.update({AGENT_ENV_MARKERS[0]: "1"}, PYTHONPATH=pkg_parent, PYTHONDONTWRITEBYTECODE="1", GIT_AUTHOR_NAME="t",
                   GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        repo0 = os.path.join(tmpl, "repo")
        with open(os.path.join(repo0, "src", "app.py"), "w", encoding="utf-8") as fh:
            fh.write("def f():\n    return 1\n")

        def run(argv: List[str], cwd: str, e: Dict[str, str]) -> "Tuple[int, str, str]":
            return run_jobbed(argv, timeout=timeout, cwd=cwd, env=e)
        e0 = scratch_env(env, os.path.join(tmpl, "home"))
        for argv in ([git, "init", "-q", "."], [git, "add", "-A"], [git, "commit", "-qm", "init"],
                     [sys.executable, "-B", "-m", "mokata", "init", "--profile", "standard", "--yes"],
                     [git, "add", "-A"], [git, "commit", "-qm", "mokata"]):
            run(argv, repo0, e0)

        from mokata.repo_paths import name_of

        def snap(root: str) -> Dict[str, str]:
            out: Dict[str, str] = {}
            for d, dn, fn in os.walk(root):
                dn[:] = [x for x in dn if x != ".git"]
                for f in fn:
                    p = os.path.join(d, f)
                    try:
                        with open(p, "rb") as fh:
                            out[str(name_of(p, root))] = hashlib.sha1(fh.read()).hexdigest()
                    except OSError:
                        pass
            return out
        driven: Dict[str, List[str]] = {}
        unreached: set = set()
        prompted: set = set()
        scratch: List[Optional[str]] = [None]      # the last scratch copy (removed before the next)

        def once(c: str, extra: Sequence[str] = ()) -> List[str]:
            work = fresh_copy(tmpl, base, scratch[0])
            scratch[0] = work
            repo, home = os.path.join(work, "repo"), os.path.join(work, "home")
            if c in CLI_PRE:
                try:
                    os.remove(os.path.join(repo, ".mcp.json"))
                except OSError:
                    pass
            for pre in CLI_SETUP.get(c, ()):
                try:
                    run([sys.executable, "-B", "-m", "mokata", *pre], repo, scratch_env(env, home))
                except subprocess.TimeoutExpired:
                    pass
            before = snap(work)
            try:
                rc, out, err = run([sys.executable, "-B", "-m", "mokata", *c.split(), *CLI_DRIVE_ARGS.get(c, ()),
                                    *extra], repo, scratch_env(env, home))
                if rc == 2 and "usage:" in err:
                    unreached.add(c)
                if "defaulting to" in out + err:        # `prompt.py`: no terminal, so the question answered itself
                    prompted.add(c)
            except subprocess.TimeoutExpired:
                pass
            after = snap(work)
            changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
            return [re.sub(r"\d{8}T\d{6}(?:_\d+)?Z", "<ts>", re.sub(r"[0-9a-f]{32}", "<id>", k))
                    for k in changed if not _own_state(k)]
        for c in leaves:
            found: set = set()
            for extra in CLI_VARIANTS.get(c, ((),)):
                first = once(c, extra)
                # a writer writes every time: a file that changed in only one of two runs was a fluke (a
                # cache refreshed by the clock), so a command is direct only for what BOTH runs changed
                found |= (set(first) & set(once(c, extra))) if first else set()
            driven[c] = sorted(found)
    wrote = sorted(c for c, ch in driven.items() if ch)
    asks = sorted(c for c, ch in driven.items() if not ch and c in takes_yes and c in prompted)
    return {"driven": driven, "direct": _collapse(wrote, every), "asks": _collapse(asks, every),
            "unreached": sorted(unreached - set(wrote))}


def harness_labels() -> Dict[str, str]:
    """`{harness name: 'enforced' | 'advisory'}` for every registered harness, from `supports('hooks')`."""
    from .harness import available_harnesses, get_harness
    return {n: (ENFORCED if get_harness(n).supports("hooks") else ADVISORY) for n in available_harnesses()}


def _mcp_auto() -> Dict[str, bool]:
    from .harness_setup import _HARNESS_MCP_AUTO
    return dict(_HARNESS_MCP_AUTO)


def _native_notes() -> Dict[str, str]:
    from .harness_setup import _HARNESS_NATIVE_NOTE
    return dict(_HARNESS_NATIVE_NOTE)


def facts() -> Dict[str, Any]:
    """Run every probe once. `render` selects text from this dict, so a test can pass a doctored one."""
    return {"agent_approval": probe_agent_approval(), "red_source": probe_red_source(),
            "code_writes": probe_code_writes(), "labels": harness_labels(),
            "ide_routes": ide_action_routes(), "write_surfaces": probe_write_surfaces(),
            "secret_guard": probe_secret_guard()}


# ====================================================================================== harness text
#: Display names. Graded both ways against `harness.available_harnesses()`.
HARNESS_NAMES: Dict[str, str] = {
    "claude": "Claude Code", "codex": "Codex", "cowork": "Cowork", "cursor": "Cursor",
    "copilot": "GitHub Copilot", "windsurf": "Windsurf", "gemini": "Gemini CLI", "aider": "Aider",
}
ENFORCED_CLAUSE = "while a run is active and the hooks are wired"
_NUMBER_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
                 "eleven", "twelve")


def _num(n: int) -> str:
    return _NUMBER_WORDS[n] if 0 <= n < len(_NUMBER_WORDS) else str(n)


def _split(labels: Dict[str, str]) -> Tuple[List[str], List[str]]:
    enforced = [HARNESS_NAMES.get(n, n) for n, v in labels.items() if v == ENFORCED]
    advisory = [HARNESS_NAMES.get(n, n) for n, v in labels.items() if v == ADVISORY]
    return enforced, advisory


def _har_1(f: Dict[str, Any]) -> str:
    enforced, advisory = _split(f["labels"])
    total = len(enforced) + len(advisory)
    return (f"**Works with {_num(total)} agents, enforced in {_num(len(enforced))}.** {_join(enforced)} "
            f"is **enforced** {ENFORCED_CLAUSE} (`mokata doctor` says whether they are): hooks block native "
            f"edits that break the run-state gates"
            + (" and run the secret guard" if f.get("secret_guard", True) else "")
            + f". {_join(advisory)} are "
            f"**advisory**: mokata gives them its commands, context and (where wired) its MCP server, but "
            f"no hook runs there, so a native edit is not blocked or scanned. `mokata harness` shows the "
            f"label.")


def _har_s(f: Dict[str, Any]) -> str:
    enforced, advisory = _split(f["labels"])
    return (f"Enforced {ENFORCED_CLAUSE} in {_join(enforced)}; advisory (commands and context, no hook) in "
            f"{_join(advisory)} — `mokata harness` shows each label")


def _what_runs(name: str, f: Dict[str, Any]) -> str:
    from .harness import HARNESS_CAPABILITIES, get_harness
    h = get_harness(name)
    words = {"commands": "commands", "context_injection": "context",
             "hooks": "hooks (secret guard + run-state gates)", "subagents": "subagents"}
    have = [words[c] for c in HARNESS_CAPABILITIES if h.supports(c)]
    out = ", ".join(have)
    if not h.supports("hooks"):
        out += ". No hook: native edits are not blocked or scanned"
    auto = _mcp_auto()
    if name in auto:
        out += ". MCP auto-wired" if auto[name] else ". MCP: add it yourself"
    return out


def _har_table(f: Dict[str, Any]) -> str:
    rows = ["| Harness | Label | What runs |", "|---|---|---|"]
    for n, label in f["labels"].items():
        rows.append(f"| {HARNESS_NAMES.get(n, n)} | {label} | {_what_runs(n, f)} |")
    return "\n".join(rows)


def _har_2(f: Dict[str, Any]) -> str:
    from .harness import get_harness
    yes, no = "✅", "❌"
    notes, auto = _native_notes(), _mcp_auto()
    rows = ["| Agent | Label | Commands | Context | PreToolUse hooks | Subagents | MCP server | "
            "Where mokata writes |", "|---|---|---|---|---|---|---|---|"]
    for n, label in f["labels"].items():
        h = get_harness(n)
        mcp = "—" if n not in auto else ("auto" if auto[n] else "manual")
        hooks = (yes + " secret-guard + run-state gate-guard") if h.supports("hooks") else (no + " *degrades*")
        rows.append("| **{}** (`{}`) | {} | {} | {} | {} | {} | {} | {} |".format(
            HARNESS_NAMES.get(n, n), n, label,
            yes if h.supports("commands") else no, yes if h.supports("context_injection") else no,
            hooks, yes if h.supports("subagents") else no + " *degrades*", mcp,
            notes.get(n, "its plugin host")))
    return "\n".join(rows)


def harness_report_lines(names: Optional[Sequence[str]] = None) -> List[str]:
    """What `mokata harness` prints: one block per harness headed by its label, then the footer (HAR-3)."""
    from .harness import HARNESS_CAPABILITIES, get_harness
    labels = harness_labels()
    out: List[str] = []
    for nm in (names if names is not None else list(labels)):
        h = get_harness(nm)
        out.append(f"harness '{nm}' ({h.name}) — {labels[nm]}:")
        for cap in HARNESS_CAPABILITIES:
            out.append(f"  [{'yes' if h.supports(cap) else 'no '}] {cap}")
    out.append(HAR_3_FOOTER)
    return out


HAR_3_FOOTER = (f"('enforced' holds {ENFORCED_CLAUSE}. A harness without hooks does not run the gate-guard or the "
                "secret guard on native edits. " + TRUST_TITLE + ": " + TRUST_URL + ")")

# ======================================================================================= the IDE terminal
#: 0.0.31 S4 (J3 + J13) — the embedded terminal's unlock re-locks after this many minutes without
#: typing. ONE home: `ide/server.py` reads it from here; `TERM_1` says it. Not a setting (every repo
#: setting store is reachable by an agent's proposal path).
TERMINAL_UNLOCK_IDLE_MIN = 10
#: The process reaper's number (`ide/terminal.py` IDLE_SECS): a page that stops polling this long has
#: its terminals ended. Stated beside the grant's so the two are never confused.
TERMINAL_REAP_S = 45
TERM_1 = (f"The embedded terminal needs your approval passphrase once per window session; it locks again "
          f"after {TERMINAL_UNLOCK_IDLE_MIN} minutes without typing or when you press Lock, a running "
          f"program keeps running, and closing the window ends its terminals after {TERMINAL_REAP_S} "
          f"seconds. While it is unlocked, an agent driving your browser, or another process running as "
          f"you, can use it, and the terminal is a shell the gates do not see.")

# ======================================================================================= IDE writes
#: The ids and sentences of what the review window can change, in the order the page lists them.
IDE_CATEGORIES: Dict[str, str] = {
    "approve": "Approve or reject a proposed write. It needs your approval passphrase, typed into the "
               "card's masked field.",
    "worktree": "Merge, sync, delete or clean a worktree. The window proposes, you approve it with "
                "`mokata approve <id>` in a terminal or on the window's approvals card, then one git job runs.",
    "setup": "Set up mokata here. It shows what it will write and what it costs, and the click must "
             "carry that plan back.",
    "update": "Update mokata. It shows the exact command and the click must carry it back.",
    "rebuild": "Rebuild the code graph, the AST index, the search index or the meaning-search index (a "
               "meaning search builds it when it is missing). It writes derived data under `.mokata/`.",
    "explain-save": "Save a review page. `explain_commit` stages a proposal for `mokata approve`.",
    "run": "Run a terminal, the project's tests or a language server you trusted. What runs has your "
           "rights and is not gated by mokata; the terminal is unlocked with your approval passphrase "
           f"and locks after {TERMINAL_UNLOCK_IDLE_MIN} minutes without typing.",
    "own-state": "Keep its own state: open tabs, context you send to a session, trust and pairing "
                 "records, in mokata's own folders and never in your source files.",
}
#: Network calls the window makes, each on a click.
IDE_NETWORK: Dict[str, str] = {
    "net-update": "Check for a newer mokata release.",
    "net-pr": "Fetch a pull request, with your own git login.",
    "net-model": "Download the meaning-search model once, from huggingface.co.",
}
#: A route that shows something and writes nothing, even though it is a POST.
IDE_READ = "read"
#: Helper names that write through a gate or a door, beyond the leaf names of every writer class in
#: `tests/_writer_classes.py`: a route labelled `read` whose handler reaches one of them is red.
WRITE_DOORS: Tuple[str, ...] = ("_gated_write", "gated_write", "run_merge", "submit", "propose",
                                "write_caller_path", "atomic_write_text", "build_index")

#: `"METHOD path"` of every `kind="action"` route of the IDE -> the categories it can act in. Graded both
#: ways by `tests/test_h1_honest_claims.py` against the live route table; a route with no entry is red.
IDE_WRITE_CATEGORIES: Dict[str, Tuple[str, ...]] = {
    "POST /api/approvals/decide": ("approve",),
    "POST /api/context": ("own-state",),
    "POST /api/context/clear": ("own-state",),
    "POST /api/focus": ("own-state",),
    "POST /api/health/action": ("rebuild", "update"),
    "POST /api/health/check-update": ("net-update",),
    "POST /api/join": ("own-state",),
    "POST /api/meaning": ("rebuild",),
    "POST /api/open": ("own-state",),
    "POST /api/pair-link": ("own-state",),
    "POST /api/pr": ("net-pr",),
    "POST /api/quickopen": ("rebuild",),
    "POST /api/search": (IDE_READ,),
    "POST /api/semantic/fetch": ("net-model", "rebuild"),
    "POST /api/term/close": ("run",),
    "POST /api/term/input": ("run",),
    "POST /api/term/open": ("run",),
    "POST /api/term/resize": ("run",),
    "POST /api/ticket": ("own-state",),
    "POST /pair": ("own-state",),
    "POST /api/diff/intraline": (IDE_READ,),
    "POST /api/explain/cancel": ("own-state",),
    "POST /api/explain/commit": ("explain-save",),
    "POST /api/explain/request": ("own-state",),
    "POST /api/highlight/diff": (IDE_READ,),
    "POST /api/highlight/snippet": (IDE_READ,),
    "POST /api/jobs": ("own-state",),
    "POST /api/jobs/leave": ("own-state",),
    "POST /api/jobs/{id}/cancel": ("own-state",),
    "POST /api/jobs/{id}/leave": ("own-state",),
    "POST /api/layout": ("own-state",),
    "POST /api/locate": (IDE_READ,),
    "POST /api/lsp/start": ("run",),
    "POST /api/lsp/stop": ("run",),
    "POST /api/lsp/trust": ("run", "own-state"),
    "POST /api/lsp/trust/code": ("run", "own-state"),
    "POST /api/review/tests/run": ("run",),
    "POST /api/table/export": (IDE_READ,),
    "POST /api/workspace": ("own-state",),
    "POST /api/copy-context": ("own-state",),
    "POST /api/copy-context/discard": ("own-state",),
    "POST /api/usages": ("own-state",),
    "POST /api/usages/discard": ("own-state",),
    "POST /api/welcome/run": ("setup", "rebuild"),
    "POST /api/whats-new": ("own-state",),
    "POST /api/worktree/clean": ("worktree",),
    "POST /api/worktree/delete": ("worktree",),
    "POST /api/worktree/merge": ("worktree",),
    "POST /api/worktree/merge-override": ("worktree",),
    "POST /api/worktree/merge-recover": ("worktree",),
    "POST /api/worktree/suite": ("run",),
    "POST /api/worktree/sync": ("worktree",),
}


def ide_action_routes() -> List[str]:
    """`"METHOD path"` for every `kind="action"` route the IDE serves, read from its contract (which
    `tests/test_p0_ide_api_contract.py` holds equal to the app's registry, both ways)."""
    from .ide import contract
    idx = contract.route_index(contract.load())
    return sorted(f"{m} {p}" for (p, m), e in idx.items() if e.get("kind") == "action")


def _ide_1(f: Dict[str, Any]) -> str:
    used = {c for cats in IDE_WRITE_CATEGORIES.values() for c in cats}
    def _h(t: str) -> str:
        return re.sub(r"`([^`]*)`", r"<code>\1</code>", html.escape(t, quote=False))
    items = [_h(t) for k, t in IDE_CATEGORIES.items() if k in used]
    net = [_h(t) for k, t in IDE_NETWORK.items() if k in used]
    return (
        '<details class="small dim"><summary>What can this window write?</summary><ul>\n'
        + "".join(f"          <li>{t}</li>\n" for t in items)
        + "        </ul><p>Network, each on your click:</p><ul>\n"
        + "".join(f"          <li>{t}</li>\n" for t in net)
        + "        </ul></details>")


IDE_3_HELP = "open the review window (live diff, any point in time, per session, PRs); if it is already open, re-focus it"

# ================================================================================= approval wording


def _residue(f: Dict[str, Any], *, tail_from: int = 0, tail_to: Optional[int] = None) -> str:
    """B's sentences from `tail_from` up to (not including) `tail_to`, minus the two a probe can switch off."""
    out = []
    for i, s in enumerate(approval_sentences()):
        if i < tail_from or (tail_to is not None and i >= tail_to):
            continue
        if i == _RED_I and f["red_source"] != OBSERVED:
            continue
        if i == _HOOK_I and f["agent_approval"] != ENFORCED:
            continue
        out.append(s)
    return " ".join(out)


def _ap_1(f: Dict[str, Any]) -> str:
    ws = _ws(f)
    lead = (_s1(ws) + _s2(ws) + _s3(ws)).strip() + " "
    if f["agent_approval"] == ENFORCED:
        return lead + _residue(f)
    return (lead + "A tool call cannot approve itself: `approve=true` commits nothing. "
            "mokata does not stop an agent with a shell from trying the approve command itself, so do not "
            "give an agent a shell you are not watching.")


def _ap_1s(f: Dict[str, Any]) -> str:
    if f["agent_approval"] == ENFORCED:
        return "approvals that take a passphrase only you type"
    return "how writes are approved and what an agent's shell can do"


def _ap_2(f: Dict[str, Any]) -> str:
    if f["agent_approval"] == ENFORCED:
        return ("The agent proposes a write and gets back a proposal id; you run `mokata approve <id>` in "
                "your own terminal and type your **approval passphrase** (set once with `mokata approve "
                "--set-passphrase`), which the model never sees. There is no approve tool or slash command "
                "for the agent to call, and in Claude Code mokata's hook refuses the command if it tries "
                "from its shell. " + approval_sentences()[4])
    return ("The agent proposes a write and gets back a proposal id; you run `mokata approve <id>` in your "
            "own terminal. There is no approve tool or slash command for the agent to call, but mokata does "
            "not stop an agent with a shell from trying the command itself, so do not give it a shell you "
            "are not watching.")


def _ap_3(f: Dict[str, Any]) -> str:
    if f["agent_approval"] == ENFORCED:
        return ("Every approval takes your **approval passphrase**: a secret you set once "
                "(`mokata approve --set-passphrase`) and type with echo off, at a terminal or into the review "
                "window's masked field ([details below](#approving-from-the-ide)). The agent never sees it. A "
                "terminal alone is not enough: an agent can open its own. There is no `--yes`, no in-chat "
                "approve tool, and no approve slash command. In Claude Code, mokata also refuses `mokata "
                "approve`, `mokata gate override`, `mokata progress test-run` and a change to the settings the "
                "gates trust when the agent runs them, before they reach the passphrase prompt. Five wrong "
                "answers lock the passphrase for 15 minutes, doubling up to a day. "
                + _residue(f, tail_from=4))
    return ("`mokata approve` is the one door. mokata's early refusal of the agent's approve commands is not "
            "in place in this build, so an agent with a shell can reach the approve prompt, and the audit "
            "ledger records what it did. Treat an agent you give a shell as able to try to approve.")


def _red_1(f: Dict[str, Any]) -> str:
    if f["red_source"] == OBSERVED:
        return ("No code ships until every acceptance criterion maps to a test. RED before GREEN: mokata "
                "runs your test command and records the failure itself; the agent's own report is not RED.")
    return ("No code ships until every acceptance criterion maps to a test. RED before GREEN (the failing "
            "test your agent reports is accepted as RED; the merge re-runs the suite).")


def _egress_list() -> str:
    items = [EGRESS_LEAVES[k] for k in EGRESS_SITES if k in EGRESS_LEAVES] + [EGRESS_PLUGIN]
    return "\n".join("- " + t for t in items)


def _loc_2(f: Dict[str, Any]) -> str:
    return ("## When you ask it to\n\nmokata sends no telemetry. A network call happens only when you ask for "
            "one, or through a tool you wire:\n\n" + _egress_list())


def _git_control_text() -> str:
    """The `git-control` gate and what it does not see: `git_control.HONEST_BOUNDS`, quoted verbatim."""
    from .git_control import HONEST_BOUNDS
    return ("While the hooks are wired in Claude Code, an agent's write to a git hooks directory, to this "
            "repository's git config files, or to the global or system `core.hooksPath` goes through the human "
            "gate (`git-control`): the refusal records a proposal, and the human runs `mokata approve <id>` in "
            "their own terminal, which shows the write in full. What this gate does not see:\n\n"
            + "\n".join("- " + b for b in HONEST_BOUNDS))


TRUST_DIAL = ("`settings.trust` is the trust dial of the MCP surface: `settings.trust.mcp`, or the key of one MCP tool, "
              "is set to `read-only`, `propose-only` or `gated-write` (the default). `read-only` refuses that tool's "
              "writes. On the MCP surface `propose-only` and `gated-write` behave the same, because an MCP write that "
              "goes through the gate already stages a proposal for `mokata approve <id>`. `settings.trust.cli` is "
              "accepted and enforces nothing. Changing the dial is `mokata config set settings.trust.mcp <level> "
              "--yes`, which takes no passphrase, so an agent with a shell can change it too.")


def _trust_page(f: Dict[str, Any]) -> str:
    """The trust section of `docs/security.md`, generated whole (D28): the one place mokata's public text says
    what it enforces. Six parts, each built from a probe or a derived list."""
    ws = _ws(f)
    staged = list(ws.get("mcp_staged") or [])
    direct = list(ws.get("mcp_direct") or [])
    yes = list(ws.get("cli_yes") or [])
    cli_direct = list(ws.get("cli_direct") or [])
    out = [f"## {TRUST_TITLE}", "",
           "This section is generated from what mokata's code does, and its test suite fails when the text "
           f"and the code differ (`{CHECK_CMD}`). It is the one place the docs say what mokata writes, what it asks you "
           "about, what leaves the machine and what its hooks enforce.", "",
           "### What waits for your approval", "",
           _s1(ws) + (" The tools that stage a proposal are " + _names(staged) + "." if staged else "") + _S_PASS,
           "", _residue(f, tail_to=4), ""]
    out += ["### What writes directly", ""]
    if direct:
        out += [_s2(ws).strip(), ""]
    if cli_direct:
        out += ["Run from an agent shell with no terminal and no `--yes`, these commands ask nothing and write "
                "directly: " + _names(cli_direct) + ".", ""]
    if yes:
        out += ["### CLI writes ask, or take `--yes`", "",
                "At the command line a write puts its question to a terminal, and `--yes` answers it. That is a "
                "human-shaped step on the audit ledger, not agent-proof: an agent with a shell can pass `--yes`. "
                "Run from an agent shell with no terminal and no `--yes`, these commands ask and write nothing: "
                + _names(yes) + ".", ""]
    out += [_NOT_DRIVEN_TAIL, ""]
    out += ["### What leaves the machine", "",
            "mokata sends no telemetry. A network call happens only when you ask for one, or through a tool "
            "you wire:", "", _egress_list(), ""]
    out += ["### What Claude Code hooks enforce, and when", "", _har_1(f), "",
            "Two hooks can block a tool call: `secret-guard` (a credential is about to be written, committed or "
            "sent) and `gate-guard` (the run-state gates, which `mokata gate override <gate> --reason \"<why>\"` "
            "lifts for a session, on the audit ledger).", "", _gate_1(ws), "", _har_table(f), "",
            "### The trust dial", "", TRUST_DIAL, "",
            "### Git hooks and git config", "", _git_control_text(), ""]
    out += ["### What no local tool can stop", ""]
    if f["agent_approval"] == ENFORCED:
        out += [_residue(f, tail_from=4)]
    else:
        out += ["mokata does not stop an agent with a shell from trying the approve command itself, so do not "
                "give an agent a shell you are not watching. " + _residue(f, tail_from=4)]
    return "\n".join(out).rstrip()


# ===================================================================================== the registry
#: block id -> renderer(facts). One text per atom; a Python surface or a doc carries it.
RENDER: Dict[str, Callable[[Dict[str, Any]], str]] = {
    "TRUST-PAGE": _trust_page,
    "TRUST-SUMMARY": lambda f: _trust_summary(_ws(f), "md"),
    "TRUST-SUMMARY-H": lambda f: _trust_summary(_ws(f), "html"),
    "TRUST-SUMMARY-T": lambda f: _trust_summary(_ws(f), "text"),
    "RUN-GATES": lambda f: _run_gates("md"), "RUN-GATES-H": lambda f: _run_gates("html"),
    "RUN-GATES-T": lambda f: _run_gates("text"),
    "AP-4": lambda f: AP_4, "AP-5": lambda f: AP_5,
    "GATE-2": lambda f: _gate_2(_ws(f)), "GATE-3": lambda f: _gate_3(_ws(f)),
    "GATE-4": lambda f: f"## Article 1 \u2014 {GATE_4_TITLE}\n{_gate_4(_ws(f))}",
    "STG-P": lambda f: _stg_p(_ws(f)), "SK-SCAN": lambda f: _sk_scan(_ws(f)),
    "GROUNDING": lambda f: GROUNDING,
    "HAR-TABLE": _har_table, "HAR-2": _har_2,
    "IDE-1": _ide_1,
    "TERM-1": lambda f: TERM_1,
    "LOC-1": lambda f: LOCAL_FIRST, "LOC-2": _loc_2,
}

#: id -> the files whose `<!-- mokata:claim:ID:start -->…<!-- mokata:claim:ID:end -->` region is that
#: text. A shipped file with a marker not named here is a red; so is a named file without the marker.
BLOCK_HOMES: Dict[str, Tuple[str, ...]] = {
    'HAR-2': ('docs/how-to/use-with-other-agents.md',),
    'HAR-TABLE': ('README.md',),
    'LOC-2': ('PRIVACY.md',),
    'RUN-GATES': ('README.md', 'docs/concepts/governance.md', 'docs/getting-started.md', 'docs/index.md', 'docs/how-it-works/index.md', 'docs/how-it-works/skills-and-gates.md', 'docs/how-to/use-the-plugin.md', 'docs/how-to/use-with-other-agents.md', 'docs/how-to/use-without-plugin.md', 'docs/reference/cli.md', 'docs/reference/platform-support.md', 'docs/tutorials/catches-a-bad-change.md', 'docs/tutorials/run-a-story.md'),
    'TRUST-PAGE': ('docs/security.md',),
    'TRUST-SUMMARY': ('README.md', 'docs/index.md'),
    'TRUST-SUMMARY-H': ('overrides/home.html',),
}
#: id -> the files that must contain the rendered text verbatim (a skill or command is linted for HTML
#: comments, `llms.txt` is read by a model, the IDE page is static): compared, never rewritten.
STATIC_HOMES: Dict[str, Tuple[str, ...]] = {
    'AP-5': ('src/mokata/skills/develop/SKILL.md', 'src/mokata/templates/commands/develop.md'),
    'IDE-1': ('src/mokata/ide/static/index.html',),
    'TERM-1': ('src/mokata/ide/static/index.html', 'docs/security.md', 'docs/reference/cli.md',
               'docs/how-to/review-agent-work.md'),
    'RUN-GATES-T': ('llms.txt',),
    'TRUST-SUMMARY-T': ('llms.txt',),
    'GROUNDING': ('src/mokata/skills/api/SKILL.md', 'src/mokata/skills/backend-nestjs/SKILL.md', 'src/mokata/skills/brainstorm/SKILL.md', 'src/mokata/skills/browser-testing/SKILL.md', 'src/mokata/skills/ci-cd/SKILL.md', 'src/mokata/skills/debug/SKILL.md', 'src/mokata/skills/deprecation/SKILL.md', 'src/mokata/skills/develop/SKILL.md', 'src/mokata/skills/docs-adr/SKILL.md', 'src/mokata/skills/docsync/SKILL.md', 'src/mokata/skills/frontend-a11y/SKILL.md', 'src/mokata/skills/frontend-react/SKILL.md', 'src/mokata/skills/git/SKILL.md', 'src/mokata/skills/govern/SKILL.md', 'src/mokata/skills/mcp-repair/SKILL.md', 'src/mokata/skills/onboard/SKILL.md', 'src/mokata/skills/performance/SKILL.md', 'src/mokata/skills/playbook/SKILL.md', 'src/mokata/skills/refine/SKILL.md', 'src/mokata/skills/review/SKILL.md', 'src/mokata/skills/security/SKILL.md', 'src/mokata/skills/session/SKILL.md', 'src/mokata/skills/ship/SKILL.md', 'src/mokata/skills/spec/SKILL.md', 'src/mokata/skills/test/SKILL.md'),
}

_MARK = r"<!-- mokata:claim:{id}:{edge} -->"
MARKER_ANY = re.compile(r"<!-- mokata:claim:([A-Za-z0-9-]+):(start|end) -->")


def render(block_id: str, f: Dict[str, Any]) -> str:
    """The text of `block_id`, selected by the probe results `f` (`facts()`)."""
    if block_id not in RENDER:
        raise KeyError(f"no claim {block_id!r}; known: {', '.join(sorted(RENDER))}")
    return RENDER[block_id](f)


def render_live(block_id: str) -> str:
    """`render` under the probes run now."""
    return render(block_id, facts())


class Problem(NamedTuple):
    kind: str          # "drift" | "no-markers" | "not-checkable" | "static-drift" | "unhomed"
    path: str
    block: str
    detail: str = ""

    def line(self) -> str:
        return f"{self.kind}: {self.path} [{self.block}] {self.detail}".rstrip() + f"  -> {APPLY_CMD}"


def _read(path: str) -> Optional[Tuple[str, str]]:
    """`(text with \\n line ends, the file's raw text)`; None when it cannot be read."""
    try:
        with open(path, "rb") as fh:
            raw = fh.read().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    return raw.replace("\r\n", "\n"), raw


def regions(text: str) -> Dict[str, List[Tuple[int, int, str]]]:
    """`{id: [(start of body, end of body, body)]}` for every marked region in `text` (normalised)."""
    out: Dict[str, List[Tuple[int, int, str]]] = {}
    pat = re.compile(r"<!-- mokata:claim:([A-Za-z0-9-]+):start -->(.*?)<!-- mokata:claim:\1:end -->", re.S)
    for m in pat.finditer(text):
        out.setdefault(m.group(1), []).append((m.start(2), m.end(2), m.group(2)))
    return out


def check(root: str, f: Optional[Dict[str, Any]] = None) -> List[Problem]:
    """Every drift between the homes and the atoms. Empty means the docs carry what the code does."""
    f = facts() if f is None else f
    problems: List[Problem] = []
    for bid, files in BLOCK_HOMES.items():
        want = render(bid, f).strip()
        for rel in files:
            got = _read(os.path.join(root, rel))
            if got is None:
                problems.append(Problem("not-checkable", rel, bid, "the file cannot be read"))
                continue
            found = regions(got[0]).get(bid)
            if not found:
                problems.append(Problem("no-markers", rel, bid, "the file has no marked region for it"))
                continue
            for _s, _e, body in found:
                if body.strip() != want:
                    problems.append(Problem("drift", rel, bid, "the region differs from what the code says"))
    for bid, files in STATIC_HOMES.items():
        want = render(bid, f).strip()
        for rel in files:
            got = _read(os.path.join(root, rel))
            if got is None:
                problems.append(Problem("not-checkable", rel, bid, "the file cannot be read"))
            elif want not in got[0]:
                problems.append(Problem("static-drift", rel, bid, "the file does not carry the text verbatim"))
    return problems


def apply(root: str, f: Dict[str, Any]) -> List[str]:
    """Rewrite every marked region to its render under the facts `f` (the caller runs the probes, so this
    writer never reaches one); return the files changed. Idempotent, and a file keeps its own line endings
    line by line: only the region's body is replaced, in the ending that body already used. A home with no
    markers is left alone (it is reported by `check`): the markers are placed by a person."""
    changed: List[str] = []
    pat = r"(<!-- mokata:claim:{id}:start -->)(.*?)(<!-- mokata:claim:{id}:end -->)"
    for bid, files in BLOCK_HOMES.items():
        want = render(bid, f).strip()
        for rel in files:
            path = os.path.join(root, rel)
            got = _read(path)
            if got is None:
                continue
            raw = got[1]

            def body_for(m: "re.Match[str]") -> str:
                old = m.group(2)
                eol = "\r\n" if "\r\n" in old else "\n"
                text = want.replace("\n", eol)
                lead = eol if old.startswith(("\r\n", "\n")) else ""
                tail = eol if old.endswith("\n") else ""
                return m.group(1) + lead + text + tail + m.group(3)
            new = re.sub(pat.format(id=re.escape(bid)), body_for, raw, flags=re.S)
            if new != raw:
                from .atomicfile import atomic_write_text
                atomic_write_text(path, new, newline="")
                changed.append(rel)
    return changed


def main(argv: Optional[Sequence[str]] = None, f: Optional[Dict[str, Any]] = None) -> int:
    """`f` (the probe results) lets a caller that has already run the probes reuse them."""
    args = list(sys.argv[1:] if argv is None else argv)
    root = os.getcwd()
    if "--root" in args:
        i = args.index("--root")
        if i + 1 >= len(args):
            print("usage: python -m mokata.claims --check | --apply [--root DIR]", file=sys.stderr)
            return 2
        root = args[i + 1]
    if "--apply" in args:
        for rel in apply(root, facts() if f is None else f):
            print(f"rewrote {rel}")
        bad = check(root, f)
        for p in bad:
            print(p.line())
        return 1 if bad else 0
    if "--check" in args:
        bad = check(root, f)
        for p in bad:
            print(p.line())
        if not bad:
            print("claims: every block carries what the code does")
        return 1 if bad else 0
    print("usage: python -m mokata.claims --check | --apply [--root DIR]", file=sys.stderr)
    return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
