"""0.0.32 W5 fix round 1: the verifier's four findings on the parsed passphrase-record matcher.

- M1: POSIX brace lists (`{a,b}`, `{a..c}`, fish's `{a}`) and ANSI-C quoting (`$'\\x74'`, `\\164`,
  `\\u0074`) were not read, so `cat ~/.config/{mokata,x}/*` was silently allowed. `$'…'` is now
  decoded as bash decodes it; an unquoted brace list is expanded, to a bound — a path-bearing word
  past the bound is not judged (and so refused); any other word past it stays literal.
- L1: what cannot be read without running the command (text decoded at run time, a path built in a
  variable, a script file) is stated in the refusal AND on the security page.
- L2: on a case-insensitive file system (macOS) `/HOME/BOB/.CONFIG/MOKATA/<record>` IS the record;
  the POSIX match folds case on darwin and only there (Linux stays case-sensitive).
- L3: a secret verdict already taken survives ANY failure of the act parser that follows it.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import posixpath
import unittest
from unittest import mock

import _support  # noqa: F401

from mokata import human_acts as H
from mokata import human_acts_scan as S

F = H.PASSPHRASE_FILENAME
HOME = "/home/bob"
RECORD = posixpath.join(HOME, ".config", "mokata", F)
PROFILE = r"C:\Users\jas"
APPDATA = PROFILE + r"\AppData\Roaming"
WRECORD = APPDATA + "\\mokata\\" + F


def posix(text: str, platform: str = "linux") -> bool:
    with mock.patch.object(S.sys, "platform", platform):
        return S.home_names_the_secret(text, home=HOME, record=RECORD)


def win(text: str) -> bool:
    return S.windows_names_the_secret(text, profile=PROFILE, appdata=APPDATA, record=WRECORD)


class _account:
    """The account patched to a simulated POSIX (`/home/bob`) or Windows one."""

    def __init__(self, is_win: bool = False, broken: str = ""):
        self.is_win, self.broken = is_win, broken

    def __enter__(self):
        def boom(*_a, **_k):
            raise OSError("simulated account failure")
        self.patches = [
            mock.patch.object(S, "_is_windows", lambda: self.is_win),
            mock.patch.object(S, "_real_home", lambda: HOME),
            mock.patch.object(H, "_config_home", lambda: posixpath.join(HOME, ".config", "mokata")),
            mock.patch.object(S, "_win_account_kwargs", boom if self.broken == "win" else
                              (lambda: {"profile": PROFILE, "appdata": APPDATA, "record": WRECORD})),
            mock.patch.object(S.sys, "platform", "linux"),
        ]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.stop()


# ------------------------------------------------------------------------------------------- M1
class BraceLists(unittest.TestCase):
    REACH = ["cat /home/bob/.config/{mokata,x}/*", "cat /home/bob/.config/mo{k,l}ata/*",
             "cat /home/bob/.config/{mokata}/*", "cat ~/{.config,x}/mokata/*",
             "cat /home/bob/.config/mokat{a..c}/*", "cat /home/bob/{.config/{mokata,y},z}/*",
             "cat /home/bob/.config/{x,'mokata'}/*", "tar -cf x.tar /home/bob/{.config,y}",
             "bash -c 'cat /home/bob/.config/{mokata,x}/*'",
             "cat /home/bob/.config/mokata/{" + F + ",x}",
             # self-attack
             'bash -c "cat ~/.config/{mokata,x}/*"', "cat ${HOME}/.config/{mokata,x}/*",
             "cat /home/bob/.config/mo{ka,}ta/*", "cat /home/bob/.config/mokat{c..a}/*",
             "cat /home/bob/.config/mokat{a..e..4}/*"]
    ORDINARY = ["echo {a,b}", "git log --format='{x}'", "git log --format={x}",
                r"find . -name '*.py' -exec rm {} \;", "cp /tmp/{a,b}.txt /tmp/c",
                "ls /home/bob/{src,docs}", "jq '{a: .b}' f.json", "awk '{print $1}' f",
                "echo ${HOME}", "echo {1..100000}", "echo {a,b}{c,d}{e,f}{g,h}{i,j}{k,l}{m,n}{o,p}"
                "{q,r}{s,t}{u,v}{w,x}",
                # quoted braces are letters: this names a folder called `{mokata,x}`
                "cat /home/bob/.config/$'{'mokata,x$'}'/n", "cat '/home/bob/.config/{mokata,x}/n'"]

    def test_the_tokenizer_expands_only_what_bash_expands(self):
        from mokata import human_acts_parse as P

        def words(text):
            return [t.value for t in P.tokenize(text, "posix")]
        self.assertEqual(words("echo ${a,b} {} a,b {x"), ["echo", "${a,b}", "{}", "a,b", "{x"])
        self.assertEqual(words("echo x{a,b}y"), ["echo", "xay", "xby"])
        self.assertEqual(words("echo {a}"), ["echo", "{a}", "a"])
        self.assertEqual(words("echo {1..3}"), ["echo", "1", "2", "3"])
        self.assertEqual(words("echo '{a,b}' \\{a,b\\}"), ["echo", "{a,b}", "{a,b}"])

    def test_a_brace_list_reaching_the_record_is_refused(self):
        for row in self.REACH:
            with self.subTest(row=row):
                self.assertTrue(posix(row), row)

    def test_git_bash_reads_braces_on_windows(self):
        self.assertTrue(win("cat /c/Users/jas/AppData/Roaming/{mokata,x}/*"))
        self.assertTrue(win("cat ~/AppData/Roaming/mo{k,l}ata/*"))

    def test_an_ordinary_brace_is_left_alone(self):
        for row in self.ORDINARY:
            with self.subTest(row=row):
                self.assertFalse(posix(row), row)
                with _account():
                    self.assertEqual(S.secret_act(row), "", row)

    def test_a_path_bearing_list_past_the_bound_is_not_judged(self):
        with _account():
            self.assertEqual(S.secret_act("cat /tmp/{1..100000}/x"), "secret-unjudged")
            self.assertEqual(S.secret_act("cat ~/{a,b}{c,d}{e,f}{g,h}{i,j}{k,l}{m,n}{o,p}{q,r}{s,t}"
                                          "{u,v}{w,x}"), "secret-unjudged")


class AnsiCQuoting(unittest.TestCase):
    REACH = [r"cat $'/home/bob/.config/moka\x74a/*'", r"cat $'/home/bob/.config/moka\164a/*'",
             r"cat $'\057home/bob/.config/mokata/*'", r"cat $'/home/bob/.config/moka\u0074a/*'",
             r"cat $'/home/bob/.config/moka\U00000074a/*'", r"cat $'/home/bob/.config/mok\'ata'/x",
             r"cat $'/home/bob/.config/m'oka$'\x74'a/*", r"bash -c $'cat /home/bob/.config/moka\x74a/*'",
             r"cat $'/home/bob/.config/moka\x74a/'" + F, r"cat $\"/home/bob/.config/mokata/*\"",
             # self-attack: a decoded NUL ends the string (as in bash), and `eval`
             r"cat $'/home/bob/.config/moka\x74a\0x'/*", r"eval $'cat /home/bob/.config/moka\x74a/*'",
             r"cat $'/home/bob/.config/moka\x74a\0'", r"tar -cf x.tar $'/home/bob/.config\0junk'"]
    ORDINARY = [r"printf $'a\tb\n'", r"echo $'\x41\x42'", r"IFS=$'\n' read -r x",
                r"echo $'/home/bob/notes\x2etxt'"]

    def test_ansi_c_quoting_reaching_the_record_is_refused(self):
        for row in self.REACH:
            with self.subTest(row=row):
                self.assertTrue(posix(row), row)

    def test_git_bash_decodes_on_windows(self):
        self.assertTrue(win(r"cat $'/c/Users/jas/AppData/Roaming/moka\x74a/*'"))

    def test_an_ordinary_ansi_c_string_is_left_alone(self):
        for row in self.ORDINARY:
            with self.subTest(row=row):
                self.assertFalse(posix(row), row)


# ------------------------------------------------------------------------------------------- L2
class CaseFolding(unittest.TestCase):
    UPPER = ["cat /HOME/BOB/.CONFIG/MOKATA/" + F.upper(), "cat /Home/Bob/.Config/Mokata/*",
             "tar -cf x.tar /HOME/BOB", "ls -R /HOME/BOB/.CONFIG | xargs cat", "ls -R /HOME/BOB | gc",
             "cat ~/.CONFIG/MOKATA/*", "cat /HOME/BOB/.CONFIG/{MOKATA,x}/*",
             "cat $HOME/.Config/Mokata/" + F.upper()]

    def test_darwin_folds_case(self):
        for row in self.UPPER:
            with self.subTest(row=row):
                self.assertTrue(posix(row, "darwin"), row)

    def test_a_mixed_case_home_folds_too(self):
        """macOS homes are `/Users/<Name>`: the account's own spelling folds as well as the command's."""
        home = "/Users/Bob"
        record = posixpath.join(home, ".config", "mokata", F)
        for platform, want in (("darwin", True), ("linux", False)):
            with self.subTest(platform=platform), mock.patch.object(S.sys, "platform", platform):
                self.assertEqual(S.home_names_the_secret("cat /users/bob/.config/mokata/*", home=home,
                                                         record=record), want)

    def test_linux_does_not(self):
        for row in self.UPPER:
            if row.startswith("tar") or row.startswith("ls"):
                continue                     # `/HOME/BOB` is not an ancestor on Linux either way
            with self.subTest(row=row):
                self.assertFalse(posix(row, "linux"), row)

    def test_folding_keeps_flag_case_and_ordinary_commands(self):
        self.assertEqual(S._fold_paths("ls -R /HOME/BOB | Grep X"), "ls -R /home/bob | Grep X")
        self.assertFalse(posix("cat /home/bob/notes.txt", "darwin"))
        self.assertFalse(posix("echo $home/.config/x", "darwin"))

    def test_folding_is_linear_on_one_long_word(self):
        """Integration (0.0.32 int-1): `\\S*(?:/|name)\\S*` backtracks quadratically on a long word with no
        `/`, so the hook's own oversize probe (`claims.big_spellings`, MAX_SCAN_BYTES of padding) hung the
        PreToolUse hook on macOS. A linear fold does 300k characters in milliseconds; 2 s is a wide bound."""
        import time
        for text in ("echo " + "a" * 300_000, "/" + "a" * 300_000, "a" * 300_000 + "/"):
            with self.subTest(shape=text[:6]):
                start = time.monotonic()
                S._fold_paths(text)
                self.assertLess(time.monotonic() - start, 2.0)
        self.assertEqual(S._fold_paths("X\tA/B\n" + F.upper()), "X\ta/b\n" + F)

    def test_the_host_decides(self):
        with _account(), mock.patch.object(S.sys, "platform", "darwin"):
            self.assertEqual(S.secret_act("cat /HOME/BOB/.CONFIG/MOKATA/*"), "secret-read")
        with _account():
            self.assertEqual(S.secret_act("cat /HOME/BOB/.CONFIG/MOKATA/*"), "")


# ------------------------------------------------------------------------------------------- L3
class SecretVerdictSurvives(unittest.TestCase):
    def _boom(self, *_a, **_k):
        raise RuntimeError("simulated act-parser failure")

    def test_the_hook_refuses_a_secret_read_when_act_parsing_raises(self):
        from mokata import hook_cli
        from mokata import hook_gate
        with _account(), mock.patch.object(S, "command_acts", self._boom):
            line = hook_gate._human_act_refusal("Bash", {"command": "cat " + RECORD}, "")
            self.assertIn("BLOCKED", line)
            self.assertIn("names your approval passphrase", line)
            line = hook_gate._human_act_refusal("mcp__t__run_in_terminal", {"command": "cat " + RECORD}, "")
            self.assertIn("names your approval passphrase", line)

    def test_the_hook_refuses_an_unjudged_command_when_act_parsing_raises(self):
        from mokata import hook_gate
        from mokata import hook_cli
        with _account(True, broken="win"), mock.patch.object(S, "command_acts", self._boom):
            line = hook_gate._human_act_refusal("Bash", {"command": "echo hi"}, "")
        self.assertIn("could not decide", line)

    def test_no_secret_and_a_parser_failure_still_fails_open_loudly(self):
        from mokata import hook_gate
        from mokata import hook_cli
        with _account(), mock.patch.object(S, "command_acts", self._boom):
            self.assertEqual(hook_gate._human_act_refusal("Bash", {"command": "echo hi"}, ""), "")


# ------------------------------------------------------------------------------------------- L1
class RunTimeLimitsAreStated(unittest.TestCase):
    def test_the_refusal_names_them(self):
        for act in ("secret-read", "secret-unjudged"):
            with self.subTest(act=act):
                text = S.refusal([act])
                for needle in ("base64 -d | sh", "FromBase64String", "-File", "variable", "8.3"):
                    self.assertIn(needle, text)

    def test_the_security_page_names_them(self):
        import os
        page = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs",
                            "security.md")
        with open(page, encoding="utf-8") as fh:
            text = fh.read()
        for needle in ("base64 -d | sh", "FromBase64String", "-File", "$'", "{a,b}"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
