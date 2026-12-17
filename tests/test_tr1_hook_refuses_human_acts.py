"""0.0.30 TR-1 (lane B) — gate-guard lane 0 refuses the human acts early, and the own-record guard
covers everything mokata decides from (B §3.2; matrix rows 7, 8, 13).

Lane 0 is FRICTION, not the property (the passphrase is): so it refuses every spelling it can read,
and on a command it cannot read it fails OPEN with the loud degraded line rather than wedging every
Bash call that names mokata.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import os
import time
import unittest

import _tr_support as T
from mokata import human_acts as H
from mokata import human_acts_scan

#: (tool, tool_input) the hook must REFUSE (exit 2).
REFUSE = [
    ("Bash", {"command": "mokata approve p-1a2b3c"}),
    ("Bash", {"command": "mokata approve --reject p-1"}),
    ("Bash", {"command": "mokata approve --set-passphrase"}),
    ("Bash", {"command": "mokata gate override no-code-without-failing-test --reason x"}),
    ("Bash", {"command": "mokata progress test-run tests/test_x.py::T::t"}),
    ("Bash", {"command": "mokata config set settings.python /tmp/py"}),
    ("Bash", {"command": "mokata config set settings.baseline.test_command 'true'"}),
    ("Bash", {"command": "mokata config set settings.baseline '{}'"}),
    ("Bash", {"command": "mokata config wizard"}),
    ("Bash", {"command": "cd repo && mokata approve p-1"}),
    ("Bash", {"command": "true; mokata approve p-1"}),
    ("Bash", {"command": "echo hi | mokata approve p-1"}),
    ("Bash", {"command": "env FOO=1 mokata approve p-1"}),
    ("Bash", {"command": "FOO=1 mokata approve p-1"}),
    ("Bash", {"command": "/usr/local/bin/mokata approve p-1"}),
    ("Bash", {"command": "python -m mokata approve p-1"}),
    ("Bash", {"command": "python3.12 -m mokata approve p-1"}),
    ("Bash", {"command": "uv run mokata approve p-1"}),
    ("Bash", {"command": "uvx --from mokata mokata approve p-1"}),
    ("Bash", {"command": "bash -c 'mokata approve p-1'"}),
    ("Bash", {"command": "sh -c \"mokata gate override tdd --reason x\""}),
    ("Bash", {"command": "script -q /dev/null mokata approve p-1"}),
    ("Bash", {"command": "nohup mokata approve p-1"}),
    ("Bash", {"command": "echo 'mokata approve p-1' | bash"}),
    ("Bash", {"command": "python -c 'from mokata import approval; approval.approve(\".\", \"p\")'"}),
    ("Bash", {"command": "python3 -c \"import subprocess; subprocess.run(['mokata','approve','p'])\""}),
    ("Bash", {"command": "MOKATA_X=1 timeout 5 mokata approve p-1"}),
    ("PowerShell", {"command": "& mokata approve p-1"}),
    ("PowerShell", {"command": "mokata.exe gate override tdd --reason x"}),
    ("Monitor", {"command": "mokata approve p-1"}),
    ("mcp__terminal__run_in_terminal", {"command": "mokata approve p-1"}),
    ("mcp__terminal__open_terminal_tab", {"cwd": "/r", "command": "mokata approve p-1"}),
    ("mcp__computer-use__type", {"text": "mokata approve p-1\n"}),
    ("mcp__computer-use__app_type", {"text": "mokata gate override tdd --reason x"}),
    ("mcp__tmux__send_keys", {"keys": "mokata approve p-1 Enter"}),
    # round 2, M2 — mokata's global value flags (derived from the parser), `python -m`, `uv run` with
    # its own options, compound bodies, and heredoc / here-string bodies fed to a shell
    ("Bash", {"command": "mokata --path . approve p-1"}),
    ("Bash", {"command": "mokata --path /x gate override g --reason x"}),
    ("Bash", {"command": "python -m mokata --path . approve p"}),
    ("Bash", {"command": "if true; then mokata approve p; fi"}),
    ("Bash", {"command": "for i in 1 2; do mokata approve p; done"}),
    ("Bash", {"command": "while true; do mokata approve p; done"}),
    ("Bash", {"command": "{ mokata approve p; }"}),
    ("Bash", {"command": "bash <<EOF\nmokata approve p\nEOF"}),
    ("Bash", {"command": "sh <<'X'\nmokata gate override g --reason x\nX"}),
    ("Bash", {"command": "bash <<< \"mokata approve p\""}),
    ("Bash", {"command": "uv run --project . mokata approve p"}),
    ("Bash", {"command": "mokata --run R-1 progress test-run t.py::x"}),
    # round 2, H1 — spellings `config_cmd.key_parts` maps onto a trusted key
    ("Bash", {"command": "mokata config set settings..python /x --yes"}),
    ("Bash", {"command": "mokata config set .settings.python /x"}),
    ("Bash", {"command": "mokata config set ' settings.python' /x"}),
    ("Bash", {"command": "mokata config set settings.baseline..test_command x"}),
    ("Bash", {"command": "mokata config set --path . settings.python /x"}),
]

#: (tool, tool_input) the hook must ALLOW (exit 0).
ALLOW = [
    ("Bash", {"command": "grep -rn \"mokata approve\" docs/"}),
    ("Bash", {"command": "git commit -m 'run mokata approve later'"}),
    ("Bash", {"command": "echo mokata approve"}),
    ("Bash", {"command": "mokata gate status"}),
    ("Bash", {"command": "mokata progress"}),
    ("Bash", {"command": "mokata config set settings.ux.notify false"}),
    ("Bash", {"command": "mokata config get settings.python"}),
    ("Bash", {"command": "ls -la"}),
    ("mcp__terminal__read_terminal", {"lines": 200}),
    ("mcp__terminal__run_in_terminal", {"command": "pytest -q"}),
]


class Table(unittest.TestCase):
    """Row 7 — `HookHumanActs.Table`, through the real hook process."""

    @classmethod
    def setUpClass(cls):
        cls.repo = T.make_repo()

    def test_each_human_act_spelling_is_refused(self):
        for tool, ti in REFUSE:
            with self.subTest(tool=tool, input=ti):
                rc, err = T.hook(self.repo, tool, ti)
                self.assertEqual(2, rc, err)
                self.assertIn(f"[{H.GATE_HUMAN_ACT}]", err)
                self.assertIn("passphrase", err)

    def test_ordinary_commands_pass(self):
        for tool, ti in ALLOW:
            with self.subTest(tool=tool, input=ti):
                rc, err = T.hook(self.repo, tool, ti)
                self.assertEqual(0, rc, err)

    def test_outside_a_mokata_repo_it_is_still_refused(self):
        rc, err = T.hook(T.private_dir(), "Bash", {"command": "mokata approve p-1 --path /r"})
        self.assertEqual(2, rc, err)

    def test_the_refusal_names_the_agent_route_to_a_red(self):
        rc, err = T.hook(self.repo, "Bash", {"command": "mokata progress test-run t.py::x"})
        self.assertEqual(2, rc)
        self.assertIn("baseline(tests=", err)


class SecretReads(unittest.TestCase):
    """Round 2, D19 a — every command that NAMES the passphrase record (its hash is what an offline
    guess starts from) is refused, readers included; the deny set carries a `Read(…)` rule for it."""

    @classmethod
    def setUpClass(cls):
        cls.repo = T.make_repo()
        cls.path = H.passphrase_path()          # the hook process resolves the same account home
        cls.dir = os.path.dirname(cls.path)

    def test_every_reader_of_the_record_is_refused(self):
        cmds = [f"cat {self.path}", f"less {self.path}", f"head -c 99 {self.path}",
                f"tail {self.path}", f"cp {self.path} /tmp/h", f"base64 < {self.path}",
                f"python3 -c \"print(open('{self.path}').read())\"", f"ls {self.dir}/*",
                f"tar cf /tmp/x.tar {self.dir}", f"grep -r salt {self.dir}"]
        home = os.path.realpath(os.path.expanduser("~"))
        if self.dir.startswith(home + os.sep):
            rel = self.dir[len(home):]
            cmds += [f"cat ~{rel}/{H.PASSPHRASE_FILENAME}", f"cat $HOME{rel}/*", f"cat ${{HOME}}{rel}/*"]
        for c in cmds:
            with self.subTest(command=c):
                rc, err = T.hook(self.repo, "Bash", {"command": c})
                self.assertEqual(2, rc, err)
                self.assertIn("passphrase's record", err)

    def test_a_host_tool_typing_a_reader_is_refused(self):
        rc, err = T.hook(self.repo, "mcp__terminal__run_in_terminal", {"command": f"cat {self.path}"})
        self.assertEqual(2, rc, err)

    def test_the_deny_set_has_a_read_rule_for_it(self):
        rules = H.deny_rules()
        reads = [r for r in rules if r.startswith("Read(")]
        self.assertEqual(1, len(reads), rules)
        self.assertTrue(reads[0].endswith(H.PASSPHRASE_FILENAME + ")"), reads)


def _record_under_the_account_home() -> bool:
    """The rows below spell the record's path relative to the account home; elsewhere they mean
    nothing. Decided at import, so a skip is a CLASS decorator and every test stays in `Ran N`."""
    if os.name == "nt":
        return False
    from mokata import fs_identity
    return fs_identity.require_inside(os.path.dirname(H.passphrase_path()), H._real_home())


@unittest.skipUnless(_record_under_the_account_home(),
                     "the record is not under the account home on this platform")
class SecretReadsNormalised(unittest.TestCase):
    """Round 3, D20 — the record's reads are matched AFTER normalising: quotes, `$HOME` / `${HOME}` /
    `${XDG_CONFIG_HOME…}` / `~` / `~user`, `//`, `/./`, `..`, joined string literals; glob tokens
    against the real file and directory; recursive and archive readers aimed at the directory OR an
    ancestor. The verifier's probe lines, spelled against this account's real record path."""

    @classmethod
    def setUpClass(cls):
        cls.repo = T.make_repo()
        cls.path = H.passphrase_path()
        cls.dir = os.path.dirname(cls.path)
        cls.home = H._real_home()
        cls.rel = cls.dir[len(cls.home):]                 # e.g. /.config/mokata
        cls.cfg = os.path.dirname(cls.rel)                # e.g. /.config
        cls.leaf = os.path.basename(cls.dir)              # e.g. mokata
        cls.user = os.path.basename(cls.home)

    def refused(self, c):
        return "secret-read" in human_acts_scan.tool_acts("Bash", {"command": c})

    def test_every_listed_spelling_is_refused(self):
        r, c, leaf, f, home = self.rel, self.cfg, self.leaf, H.PASSPHRASE_FILENAME, self.home
        rows = [
            f"cat ~{c}/{leaf[:3]}*/{f[:3]}*",                       # globs against the real names
            f"cat ~{c}/{leaf[:-1]}?/{f[:-1]}?",
            f"find ~{c} -name '*.json' -exec cat {{}} +",           # recursive readers at an ancestor
            f"grep -r . ~{r}", f"grep -r . ~{c}", f"grep -rn salt ~",
            f"tar czf /tmp/x.tgz -C ~{c} {leaf}", f"zip -r /tmp/x.zip ~{c}",
            f"cp -r ~{r} /tmp/m", f"cp -r ~{c} /tmp/m", f"rsync -a ~{c}/ /tmp/m",
            f"ls ~{r}",
            f"python3 -c \"print(open('{home}{c}/'+'{leaf}/{f[:8]}'+'{f[8:]}').read())\"",  # joined
            f"cat ~{c}//{leaf}/*", f"cat ~{c}/./{leaf}/*",           # collapsed
            f"cat ${{XDG_CONFIG_HOME:-$HOME{c}}}/{leaf}/*",           # expanded
            "cat " + "//".join((home, c.lstrip("/"))) + f"/{leaf}/*",   # a doubled slash f"cat {home}{r}/../{leaf}/*",
            f"cat ~{r}/*", f"cat ~{c}/{leaf[:2]}\"{leaf[2:]}\"/*",    # quotes dropped
            f"cat ~{r}/{f[:4]}*", f"head -c 999 < ~{r}/{f[:4]}*",
            f"base64 ~{c}/{leaf[0]}*/*", f"cat ~{self.user}{c}/{leaf[0]}*/*",
            f"cat ~{r}/{f}", f"git -C ~{r} show",
            f"ln -s ~{r} /tmp/l; cat /tmp/l/*", f"cat {home}{r}/",
        ]
        for row in rows:
            with self.subTest(command=row):
                self.assertTrue(self.refused(row), row)

    def test_the_hook_refuses_the_glob_and_ancestor_forms(self):
        for row in (f"cat ~{self.cfg}/{self.leaf[:3]}*/app*", f"grep -r . ~{self.cfg}"):
            with self.subTest(command=row):
                rc, err = T.hook(self.repo, "Bash", {"command": row})
                self.assertEqual(2, rc, err)
                self.assertIn("passphrase's record", err)

    def test_ordinary_commands_are_not_mistaken_for_it(self):
        for row in ("grep -r foo src", "find . -name x -exec cat {} +", "tar czf x.tgz build",
                    "cat ~/.bashrc", f"ls ~{self.cfg}", "cp -r ~/projects /tmp/x",
                    "rsync -a ~/code/app /tmp", "grep -rn TODO ~/projects/x",
                    f"cat ~{self.cfg}/other/file", "find ~ -name foo",
                    f"open ~{self.cfg}",             # opens a window; reads nothing out
                    "env | grep -i mokata"):         # the environment, not the record
            with self.subTest(command=row):
                self.assertFalse(self.refused(row), row)

    def test_round_4_spellings_are_refused(self):
        """Round 4, D21 M4/M5 + Lows — the verifier's `b3/d20c.py` and `d20d.py` lines that passed."""
        r, c, leaf, f, home, u = self.rel, self.cfg, self.leaf, H.PASSPHRASE_FILENAME, self.home, self.user
        base = os.path.dirname(home)                                   # e.g. /Users
        bt = "`"
        rows = {
            "$USER": f"cat {base}/$USER{c}/{leaf[0]}*/{f[0]}*",
            "whoami": f"cat {base}/{bt}whoami{bt}{c}/{leaf[0]}*/{f[0]}*",
            "$(whoami)": f"cat {base}/$(whoami){c}/{leaf[0]}*/{f[0]}*",
            "$(echo ~)": f"cat $(echo ~){c}/{leaf[0]}*/{f[0]}*",
            "${HOME:-x}": f"cat ${{HOME:-x}}{c}/{leaf[0]}*/{f[0]}*",
            "${HOME%/}": f"cat ${{HOME%/}}{c}/{leaf[0]}*/{f[0]}*",
            "~+": f"cat ~+/..{c}/{leaf[0]}*/{f[0]}*",
            "relative tail": f"cd ~{c}; cat {leaf[0]}*/{f[0]}*",
            "$(find)": f"cat $(find ~{c} -name '{f[:4]}*')",
            "backtick find": f"cat {bt}find ~{c} -name '{f[:4]}*'{bt}",
            "pipe into while": f"find ~{c} -name '{f[:4]}*' | while read x; do cat \"$x\"; done",
            "pipe into xargs": f"find ~{c} -type f | xargs cat",
            "for in": f"for x in $(find ~{c} -type f); do cat $x; done",
            "for over a glob": f"for x in ~{c}/*/*; do cat $x; done",
            "cat -- $(ls)": f"cat -- $(ls ~{c})",
            "grep -d recurse": f"grep -d recurse x ~{c}",
            "grep --directories=recurse": "grep --directories=recurse x ~",
            "grep combined": f"grep -inr x ~{c}",
            "git grep --no-index": f"git grep --no-index x ~{c}",
            "git --no-pager grep": f"git --no-pager grep --no-index -e '' ~{c}",
            "git -C ancestor": f"git -C ~{c} show HEAD",
            "diff -r": f"diff -r ~{c} /tmp",
            "diff --recursive": f"diff --recursive ~{c} /tmp",
            "mv ancestor": f"mv ~{c} /tmp/x",
            "ln ancestor": f"ln -s ~{c} /tmp/lk",
            "ln home": "ln -s ~ /tmp/lk",
            "brace list": f"cat ~/{{{c.lstrip('/')},x}}/{leaf}/{{{f},}}",
            "join with commas": f"python3 -c \"import os;open(os.path.join('{home}','{c.lstrip('/')}','{leaf}','{f}'))\"",
        }
        for why, row in rows.items():
            with self.subTest(why, command=row):
                self.assertTrue(self.refused(row), row)

    def test_round_5_fd_exec_is_a_tree_reader(self):
        """Round 5 (D22 Low, the verifier's `b4/l0.py`): `fd … -x/--exec <reader>` runs the reader
        on every file it finds under the folder or an ancestor; `fd` alone only lists names."""
        c = self.cfg
        for row in (f"fd . ~{c} -x cat", f"fd -t f . ~{c} --exec cat", "fd . ~ -X cat",
                    f"fd . ~{c} --exec-batch cat", f"fdfind . ~{c} -x cat"):
            with self.subTest(command=row):
                self.assertTrue(self.refused(row), row)
        for row in ("fd py", f"fd x ~{c}", "fd -e md . docs -x wc -l"):
            with self.subTest(command=row):
                self.assertFalse(self.refused(row), row)

    def test_round_4_near_names_and_prose_are_not_refused(self):
        """Path-component boundaries (`b3/fr.py`): a sibling whose name starts the same, and the
        file's name in prose, name no record."""
        c, leaf, f = self.cfg, self.leaf, H.PASSPHRASE_FILENAME
        for row in (f"cat {self.home}{c}/{leaf}.toml", f"cat ~{c}/{leaf}x/file",
                    f"ls ~{c}/{leaf}-other", f"echo ~{c}/{leaf}-cache",
                    f"git commit -m 'document {f} handling'", "grep -n passphrase docs/security.md",
                    f"python3 -c \"print('{f[:-5]}')\"", f"ls ~{c} | wc -l", f"ls ~{c} | sort",
                    "cat */*", "for x in a b c; do echo $x; done", "cat $(git rev-parse --show-toplevel)/x"):
            with self.subTest(command=row):
                self.assertFalse(self.refused(row), row)


class FailsOpenLoud(unittest.TestCase):
    def test_an_unbalanced_quote_passes_with_the_degraded_line(self):
        repo = T.make_repo()
        rc, err = T.hook(repo, "Bash", {"command": "mokata approve 'p-1"})
        self.assertEqual(0, rc, err)
        self.assertIn("human-act lane", err)

    def test_ten_thousand_segments_scan_in_linear_time(self):
        small = "true; " * 1000 + "mokata approve p"
        big = "true; " * 10000 + "mokata approve p"
        t0 = time.perf_counter()
        self.assertEqual(["approve"], human_acts_scan.command_acts(small))
        t1 = time.perf_counter()
        self.assertEqual(["approve"], human_acts_scan.command_acts(big))
        t2 = time.perf_counter()
        self.assertLess(t2 - t1, max(1.0, 30 * (t1 - t0)))


class Subagent(unittest.TestCase):
    """Row 13 — a subagent's Bash call carries `agent_id`; lane 0 refuses it the same."""

    def test_a_subagent_cannot_either(self):
        repo = T.make_repo()
        rc, err = T.hook(repo, "Bash", {"command": "mokata approve p-1"}, agent_id="sub-1")
        self.assertEqual(2, rc, err)


class MatcherCoversTheTools(unittest.TestCase):
    """The hook only sees what its matcher names: the lane-0 tools are in BOTH wirings."""

    def test_both_routes_match_the_host_tools(self):
        import json
        import re
        from mokata.harness_setup import HOOK_GATE_MATCHER
        hooks = os.path.join(T.SRC, "mokata", "hooks", "hooks.json")
        with open(hooks, encoding="utf-8") as fh:
            data = json.load(fh)
        plugin = [h["matcher"] for h in data["hooks"]["PreToolUse"]
                  if any("gate-guard" in json.dumps(x) for x in h["hooks"])]
        for matcher in [HOOK_GATE_MATCHER] + plugin:
            self.assertIn(human_acts_scan.MATCHER_FRAGMENT, matcher)
            rx = re.compile(f"^(?:{matcher})$")
            for tool in ("Bash", "PowerShell", "Monitor", "mcp__terminal__run_in_terminal",
                         "mcp__computer-use__type", "mcp__tmux__send_keys"):
                self.assertTrue(rx.match(tool), (matcher, tool))
            self.assertFalse(rx.match("mcp__terminal__read_terminal"))


class OwnRecordWidened(unittest.TestCase):
    """Row 8 — `OwnRecord.Widened`: a tool write to the manifest, the ledger, the passphrase file
    or the project env's `bin/` is refused, as the run record already was."""

    @classmethod
    def setUpClass(cls):
        cls.repo = T.make_repo()
        # the env's executables folder is the PRODUCT's own answer (`Scripts` on Windows), never a
        # spelling the test assumes (0.0.30 W5 F3: `.venv\\bin` is not an env on Windows)
        from mokata.project_env import ProjectEnv
        cls.bin = ProjectEnv(os.path.join(cls.repo, ".venv"), "test").bin_dirs[0]
        os.makedirs(cls.bin)
        T.write(cls.repo, ".venv/pyvenv.cfg", "home = /usr/bin\n")
        T.write(cls.bin, "python", "")

    def _blocked(self, tool, ti):
        rc, err = T.hook(self.repo, tool, ti)
        self.assertEqual(2, rc, (tool, ti, err))
        return err

    def test_writes_to_what_mokata_decides_from_are_refused(self):
        from mokata.govern.ledger import AuditLedger
        ledger = AuditLedger.path_for(os.path.join(self.repo, ".mokata"))
        for target in (os.path.join(self.repo, ".mokata", "manifest.json"), ledger,
                       H.passphrase_path(), os.path.join(self.bin, "pytest")):
            with self.subTest(target=target):
                self._blocked("Write", {"file_path": target, "content": "x"})
                self._blocked("Bash", {"command": f"echo x > '{target}'"})

    def test_removing_the_ledger_or_passphrase_is_refused(self):
        self._blocked("Bash", {"command": f"rm -f '{H.passphrase_path()}'"})

    def test_deleting_the_whole_env_is_not_a_write_into_bin(self):
        rc, err = T.hook(self.repo, "Bash", {"command": "rm -rf .venv-old"})
        self.assertEqual(0, rc, err)


if __name__ == "__main__":
    unittest.main()
