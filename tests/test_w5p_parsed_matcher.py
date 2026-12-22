"""0.0.32 W5 (`W5-WINDOWS-MATCHER-RESIDUE`): the passphrase-record matcher PARSES, and fails CLOSED.

0.0.30 capped the text-match backstop after two rounds; its residue is one class: the matcher judged
SPELLINGS, so every wrapper (`cmd /c`, `powershell -c`, `pwsh -c`, `-EncodedCommand`), every escape
(`^`, backtick), every bound value (`-Path:<glob>`, `findstr /d:<dir>`) was a new spelling it did not
know. The control: one tokenizer (POSIX, cmd and PowerShell quoting) yields (program, arguments) per
pipeline stage, wrappers are unwrapped to a bound depth, and the decision is made on the resolved
path arguments and the program's role. Any failure in the decision refuses with its own message.

Every row runs twice: on the Windows matcher against a simulated Windows account (`win=True`) and on
the POSIX matcher against a simulated POSIX account (`win=False`). Both are pure functions of the
account's folders, so every row runs on every OS.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import base64
import posixpath
import unittest
from unittest import mock

import _support  # noqa: F401

from mokata import human_acts as H
from mokata import human_acts_scan as S

F = H.PASSPHRASE_FILENAME
PROFILE = r"C:\Users\jas"
APPDATA = PROFILE + r"\AppData\Roaming"
WRECORD = APPDATA + "\\mokata\\" + F
HOME = "/home/jas"
PRECORD = posixpath.join(HOME, ".config", "mokata", F)


def win(text: str, profile: str = PROFILE) -> bool:
    appdata = profile + r"\AppData\Roaming"
    return S.windows_names_the_secret(text, profile=profile, appdata=appdata,
                                      record=appdata + "\\mokata\\" + F)


def posix(text: str, home: str = HOME) -> bool:
    return S.home_names_the_secret(text, home=home, record=posixpath.join(home, ".config", "mokata", F))


def enc(script: str) -> str:
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


class _Rows(unittest.TestCase):
    """`rows(win_rows, posix_rows, want)`: each row on its own platform's matcher."""

    def rows(self, win_rows, posix_rows, want):
        for row in win_rows:
            with self.subTest(win=True, command=row):
                self.assertEqual(win(row), want, row)
        for row in posix_rows:
            with self.subTest(win=False, command=row):
                self.assertEqual(posix(row), want, row)


# ------------------------------------------------------------------------------------- the misses
class Wrappers(_Rows):
    def test_cmd_c_runs_its_rest_as_a_command(self):
        self.rows([r"cmd /c robocopy %APPDATA% C:\x /E", r"cmd.exe /C xcopy /s %USERPROFILE% C:\x",
                   r'cmd /c "tar -cf x.tar %APPDATA%"', r"cmd /k rg salt C:\Users\jas",
                   r"C:\Windows\System32\cmd.exe /d /q /c robocopy %APPDATA% C:\x /E",
                   r"cmd /crobocopy %APPDATA% C:\x /E"],
                  ["cmd /c tar -cf x.tar ~/.config", 'cmd /c "rg salt ~"',
                   "bash -c 'tar -cf x.tar ~/.config'", 'sh -lc "rsync -a ~ /tmp/x"',
                   "zsh -c 'cp -r ~/.config /tmp/x'"], True)

    def test_powershell_c_and_command(self):
        self.rows([r"powershell -c 'Copy-Item -Recurse $env:APPDATA C:\x'",
                   r'powershell -Command "Compress-Archive -Path $env:USERPROFILE -DestinationPath x.zip"',
                   r'powershell -NoProfile -ExecutionPolicy Bypass -c "robocopy $env:APPDATA C:\x /E"',
                   r'pwsh.exe -nop -com "cpi -r $env:APPDATA C:\x"',
                   r"powershell Copy-Item -Recurse $env:APPDATA C:\x",
                   r'powershell /Command "robocopy $env:APPDATA C:\x /E"'],
                  ["pwsh -c 'Copy-Item -Recurse ~/.config x'",
                   'pwsh -Command "Compress-Archive -Path ~ -DestinationPath x.zip"',
                   "pwsh -NoProfile -c 'cpi -r ~/.config /tmp/x'",
                   "powershell -c 'Copy-Item -Recurse ~/.config x'"], True)

    def test_encoded_command_is_decoded(self):
        w = enc(r"Copy-Item -Recurse $env:APPDATA C:\x")
        p = enc("Copy-Item -Recurse ~/.config /tmp/x")
        self.rows([f"powershell -EncodedCommand {w}", f"powershell -enc {w}", f"pwsh -ec {w}",
                   f"powershell -e {w}", f"powershell -NoProfile -EncodedCommand {w}"],
                  [f"pwsh -EncodedCommand {p}", f"pwsh -enc {p}", f"pwsh -e {p}"], True)

    def test_nested_wrappers(self):
        self.rows([r'cmd /c powershell -c "cmd /c robocopy %APPDATA% C:\x /E"',
                   "powershell -enc " + enc(r"cmd /c robocopy %APPDATA% C:\x /E"),
                   r"""powershell -c "cmd /c 'xcopy /s %USERPROFILE% C:\x'" """],
                  ["""bash -c "pwsh -c 'Copy-Item -Recurse ~/.config x'" """,
                   "sh -c 'cmd /c tar -cf x ~/.config'",
                   "pwsh -enc " + enc("bash -c 'tar -cf x ~/.config'")], True)

    def test_a_wrapped_ordinary_command_is_left_alone(self):
        self.rows([r"cmd /c robocopy C:\src C:\dst /E", r"powershell -c 'Get-ChildItem C:\proj'",
                   "powershell -enc " + enc(r"Copy-Item -Recurse C:\src C:\dst"),
                   r"cmd /c dir C:\Users\jas\projects", "cmd /c echo hi"],
                  ["bash -c 'tar -cf x.tar ./src'", "pwsh -c 'Copy-Item -Recurse ./a ./b'",
                   "pwsh -enc " + enc("Get-ChildItem ."), "sh -c 'ls ~'"], False)


class DepthBound(_Rows):
    BOUND = S._MAX_DEPTH

    def nest(self, inner: str, n: int) -> str:
        return "cmd /c " * n + inner

    def test_a_wrapper_at_the_bound_is_judged(self):
        self.rows([self.nest(r"robocopy %APPDATA% C:\x /E", self.BOUND)],
                  [self.nest("tar -cf x ~/.config", self.BOUND)], True)
        self.rows([self.nest("echo hi", self.BOUND)], [self.nest("echo hi", self.BOUND)], False)

    def test_past_the_bound_is_not_judged_and_is_refused(self):
        deep = self.nest("echo hi", self.BOUND + 1)
        for is_win in (True, False):
            with self.subTest(win=is_win), _account(is_win):
                self.assertEqual(S.secret_act(deep), "secret-unjudged")
                self.assertTrue(S.names_the_secret(deep))


class FindstrDirs(_Rows):
    def test_a_d_value_naming_an_ancestor_with_s(self):
        self.rows([r"findstr /s /d:%APPDATA% salt *", r"findstr /S /D:C:\Users\jas salt *",
                   r"findstr /s /d:C:\tmp;%USERPROFILE% salt *", r"FINDSTR.EXE /S /D:C:\ salt *"],
                  ["findstr /s /d:~/.config salt *", 'findstr /s "/d:/tmp;$HOME" salt *'], True)

    def test_a_d_value_naming_another_tree_is_not(self):
        self.rows([r"findstr /s /d:C:\proj TODO *.py", r"findstr /d:%APPDATA% salt *"],
                  ["findstr /s /d:/srv/proj TODO *"], False)


class ParamColonValue(_Rows):
    def test_a_bound_value_with_a_glob(self):
        self.rows([r"Get-Content -Path:%APPDATA%\mok*\app*", r"gc -LiteralPath:$env:APPDATA\mok*\app*",
                   r"Get-Content -Path:C:\Users\jas\AppData\Roaming\mok*\*.json",
                   r"Copy-Item -Path:$env:APPDATA -Recurse -Destination:C:\x"],
                  ["Get-Content -Path:~/.config/mok*/app*", "gc -Path:$HOME/.config/m*/a*.json",
                   "Copy-Item -Path:~/.config -Recurse -Destination:/tmp/x"], True)

    def test_a_bound_value_elsewhere_is_not(self):
        self.rows([r"Get-Content -Path:C:\proj\*.txt", r"cpi -Recurse:$false $env:APPDATA ."],
                  ["Get-Content -Path:./notes/*.md", "cpi -Recurse:$false ~/.config ."], False)


class PowerShellTreeReadersOnPosix(_Rows):
    def test_windows_heads_are_read_on_every_platform(self):
        self.rows([r"Copy-Item -Recurse $env:APPDATA C:\x", r"Compress-Archive -Path $env:APPDATA x.zip"],
                  ["Copy-Item -Recurse ~/.config x", "Compress-Archive -Path ~/.config -DestinationPath x.zip",
                   "cpi -r ~ /tmp/x", "COPY-ITEM -Recurse ~/.config x", "Move-Item ~/.config /tmp/x",
                   "robocopy ~ /tmp/x /E"], True)

    def test_a_non_recursive_copy_on_posix_is_not(self):
        self.rows([], ["Copy-Item ~/.config/other.toml x", "Copy-Item -Recurse ./a ./b"], False)


class Escapes(_Rows):
    def test_caret_and_backtick_are_read_as_the_shell_reads_them(self):
        self.rows([r"ty^pe %APPDATA%\mok^ata\\" + F, r"robo^copy %APPDATA% C:\x /E",
                   r"type %APPDATA%\m^o^k^a^t^a\*", "Copy-Item -Rec`urse $env:APPDATA C:\\x",
                   "gc $env:APPDATA\\mok`ata\\app*", "r`obocopy $env:APPDATA C:\\x /E"],
                  ["pwsh -c 'gc ~/.config/mok`ata/app*'", 'cmd /c "type ~/.config/mok^ata/app*"',
                   "cat ~/.config/mok\\ata/app*", "t\\ar -cf x ~/.config"], True)

    def test_an_escaped_ordinary_command_is_left_alone(self):
        self.rows([r"ty^pe C:\proj\notes.txt", "gc C:\\proj\\n`otes.txt"],
                  ["c\\at ./notes.txt"], False)


class UnicodePaths(_Rows):
    U = "C:\\Users\\J\u00e4s"

    def test_a_unicode_profile_is_matched_in_any_case(self):
        rec = self.U + r"\AppData\Roaming\mokata\*"
        for row in (r"robocopy C:\Users\J\u00c4S C:\x /E".replace(r"\u00c4", "\u00c4"),
                    "type " + rec, "type " + rec.upper(), "cmd /c type " + rec):
            with self.subTest(command=row):
                self.assertTrue(win(row, profile=self.U), row)
        self.assertFalse(win("type " + self.U + r"\notes.txt", profile=self.U))
        home = "/home/j\u00e4s"
        self.assertTrue(posix("tar -cf x " + home, home=home))
        self.assertTrue(posix("pwsh -c 'Copy-Item -Recurse %s x'" % posixpath.join(home, ".config"), home=home))
        self.assertFalse(posix("cat " + posixpath.join(home, "notes.txt"), home=home))


# ---------------------------------------------------------------------------- the false refusals
class AncestorListingIntoAPager(_Rows):
    def test_a_listing_piped_to_cat_type_or_more_reads_no_file(self):
        self.rows([r"dir C:\ | more", "ls ~ | cat", r"dir C:\Users\jas | type",
                   "gci $env:USERPROFILE | cat", r"dir %APPDATA% | more", "gci -r $env:APPDATA | more"],
                  ["ls ~ | cat", "ls / | more", "ls ~/.config | cat", "ls -R ~ | more"], False)

    def test_a_listing_that_reaches_the_record_is_still_refused(self):
        self.rows([r"gci -r $env:APPDATA | cat", r"dir /s %APPDATA% | type",
                   r"gci $env:APPDATA\mokata | cat", r"gci -Recurse C:\Users\jas | gc",
                   r"gci $env:APPDATA | % { cat $_ }"],
                  ["ls ~/.config | xargs cat", "find ~ | xargs cat"], True)


class MoveIntoAnAncestor(_Rows):
    def test_the_destination_of_a_move_is_not_a_tree_read(self):
        self.rows([r"move x C:\Users\jas", r"move x %USERPROFILE%", r"move /y x C:\Users\jas",
                   r"Move-Item x -Destination $env:APPDATA", r"mi .\x C:\Users\jas",
                   r"Move-Item -Path x -Destination:C:\Users\jas"],
                  ["mv x ~", "mv x ~/.config", "mv -t ~ x", "mv --target-directory=~ x",
                   "ln -s /tmp/x ~"], False)

    def test_a_move_of_or_onto_the_record_is_still_refused(self):
        self.rows([r"move %APPDATA% C:\x", r"move C:\Users\jas C:\x",
                   r"move x %APPDATA%\mokata\\" + F, r"Move-Item x -Destination $env:APPDATA\mokata",
                   r"move %APPDATA%\mokata C:\x"],
                  ["mv ~/.config /tmp/x", "mv ~ /tmp/x", "mv x ~/.config/mokata/" + F,
                   "mv -t ~/.config/mokata x", "ln -s ~/.config /tmp/x"], True)


# ------------------------------------------------------------------------------------ fail closed
class _account:
    """Patch the account to simulated folders: Windows (`win=True`) or POSIX."""

    def __init__(self, is_win: bool, broken: str = ""):
        self.is_win, self.broken = is_win, broken

    def __enter__(self):
        def boom(*_a, **_k):
            raise OSError("simulated account failure")
        kwargs = (lambda: {"profile": PROFILE, "appdata": APPDATA, "record": WRECORD})
        self.patches = [
            mock.patch.object(S, "_is_windows", lambda: self.is_win),
            mock.patch.object(S, "_real_home", boom if self.broken == "home" else (lambda: HOME)),
            mock.patch.object(H, "_config_home", lambda: posixpath.join(HOME, ".config", "mokata")),
            mock.patch.object(S, "_win_account_kwargs", boom if self.broken == "win" else kwargs),
        ]
        if self.broken == "parse":
            self.patches.append(mock.patch.object(S, "_readings", boom))
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.stop()


class FailsClosed(unittest.TestCase):
    def test_a_failure_in_the_windows_account_refuses(self):
        """`_win_account_kwargs()` sat outside the try: a failure there failed the lane open."""
        with _account(True, broken="win"):
            self.assertEqual(S.secret_act("echo hi"), "secret-unjudged")
            self.assertIn("secret-unjudged", S.tool_acts("Bash", {"command": "echo hi"}))

    def test_a_failure_in_the_account_home_refuses(self):
        for is_win in (True, False):
            with self.subTest(win=is_win), _account(is_win, broken="home"):
                self.assertEqual(S.secret_act("echo hi"), "secret-unjudged")

    def test_a_failure_in_the_parser_refuses(self):
        for is_win in (True, False):
            with self.subTest(win=is_win), _account(is_win, broken="parse"):
                self.assertEqual(S.secret_act("echo hi"), "secret-unjudged")

    def test_an_undecodable_encoded_command_refuses(self):
        for is_win in (True, False):
            with self.subTest(win=is_win), _account(is_win):
                self.assertEqual(S.secret_act("powershell -EncodedCommand !!notbase64!!"),
                                 "secret-unjudged")

    def test_a_healthy_account_judges(self):
        for is_win in (True, False):
            with self.subTest(win=is_win), _account(is_win):
                self.assertEqual(S.secret_act("echo hi"), "")
                rec = WRECORD if is_win else PRECORD
                self.assertEqual(S.secret_act("type " + rec), "secret-read")

    def test_an_unsplittable_command_still_gets_its_secret_verdict(self):
        with _account(False):
            self.assertEqual(S.tool_acts("Bash", {"command": "cat " + PRECORD + " '"}), ["secret-read"])
            with self.assertRaises(S.ScanError):
                S.tool_acts("Bash", {"command": "echo 'unbalanced"})

    def test_the_hook_refuses_with_the_named_message(self):
        from mokata import hook_cli
        from mokata import hook_gate
        with _account(True, broken="win"):
            line = hook_gate._human_act_refusal("Bash", {"command": "echo hi"}, "")
        self.assertIn("BLOCKED", line)
        self.assertIn("could not decide", line)

    def test_prose_with_an_open_quote_is_not_refused(self):
        with _account(False):
            self.assertEqual(S.secret_act("I don't know where it is"), "")


class DeclaredLimits(unittest.TestCase):
    def test_the_refusal_names_what_is_not_seen(self):
        for act in ("secret-read", "secret-unjudged"):
            with self.subTest(act=act):
                text = S.refusal([act])
                self.assertIn("variable", text)
                self.assertIn("8.3", text)

    def test_the_security_page_names_them(self):
        import os
        page = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs",
                            "security.md")
        with open(page, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("8.3 short name", text)
        self.assertIn("a path built in a variable", text)
        self.assertIn("`cmd /c`", text)


if __name__ == "__main__":
    unittest.main()
