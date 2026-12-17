"""0.0.30 W5 F3.1 (T3): the passphrase record is protected in EVERY spelling of its Windows location.

The wave-5 mirror run showed `cat $HOME\\AppData\\Roaming\\mokata/*` and `cat ${HOME}\\AppData\\...`
allowed (rc 0) on Windows. It was a PRODUCT gap, not a test bug: the reader classification was a
POSIX machine (`$HOME` was the APPDATA folder - the account's config home - so the expansion landed
in `...\\Roaming\\AppData\\Roaming\\mokata`; a path had to start with `/`; `C:/...`, `/c/...`,
`%APPDATA%`, `$env:APPDATA`, `\\\\?\\`, case and `/mnt/c` were not seen at all).

The CLASS: one canonical spelling. `human_acts.windows_names_the_secret` expands every environment
and home form to the account's real folders, folds `\\` and drive prefixes (`C:`, `/c`, `/cygdrive/c`,
`/mnt/c`, `\\\\?\\C:`, `\\\\localhost\\c$`) into one POSIX-shaped path, lower-cases it (the disk is
case-insensitive), and runs the SAME matcher the POSIX side uses. It is a pure function of the
account's folders, so these rows run on every OS against a simulated Windows account; on a Windows
runner `names_the_secret` calls it with the real ones (test_tr1_hook_refuses_human_acts.SecretReads).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import unittest

import _support  # noqa: F401

from mokata import human_acts as H
from mokata import human_acts_scan

PROFILE = r"C:\Users\jas"
APPDATA = r"C:\Users\jas\AppData\Roaming"
RECORD = APPDATA + "\\mokata\\" + H.PASSPHRASE_FILENAME
F = H.PASSPHRASE_FILENAME


def refused(text: str) -> bool:
    return human_acts_scan.windows_names_the_secret(text, profile=PROFILE, appdata=APPDATA, record=RECORD)


class EverySpellingOfTheRecord(unittest.TestCase):
    def test_every_spelling_is_refused(self):
        rows = [
            # the two the Windows runner let through
            r"cat $HOME\AppData\Roaming\mokata/*", r"cat ${HOME}\AppData\Roaming\mokata/*",
            # home forms
            "cat ~/AppData/Roaming/mokata/*", r"cat ~\AppData\Roaming\mokata\*",
            r"cat ${HOME:-x}\AppData\Roaming\mokata\*",
            # environment forms, cmd / PowerShell / bash
            r"type %APPDATA%\mokata\*", r"Get-Content $env:APPDATA\mokata\*",
            r"gc ${env:APPDATA}\mokata\\" + F, r"cat $env:USERPROFILE\AppData\Roaming\mokata\\" + F,
            r"type %USERPROFILE%\AppData\Roaming\mokata\*", r"type %appdata%\MOKATA\\" + F,
            r"cat $env:HOMEDRIVE$env:HOMEPATH\AppData\Roaming\mokata\*",
            # the absolute spelling in each shell's dialect
            r"cat C:\Users\jas\AppData\Roaming\mokata\\" + F, "cat C:/Users/jas/AppData/Roaming/mokata/" + F,
            "cat /c/Users/jas/AppData/Roaming/mokata/" + F,
            "cat /cygdrive/c/Users/jas/AppData/Roaming/mokata/" + F,
            "cat /mnt/c/Users/jas/AppData/Roaming/mokata/" + F,
            r"type \\?\C:\Users\jas\AppData\Roaming\mokata\\" + F,
            r"type \\localhost\c$\Users\jas\AppData\Roaming\mokata\\" + F,
            r"type \\?\C:\Users\jas\AppData\Roaming\mokata\*",          # the folder, not the file's name
            r"type \\localhost\c$\Users\jas\AppData\Roaming\mokata\*",
            # case folds (NTFS)
            r"type c:\USERS\JAS\appdata\roaming\Mokata\\" + F.upper(),
            # collapsed
            r"cat C:\Users\jas\AppData\Roaming\.\mokata\*", r"cat C:\Users\jas\AppData\Roaming\x\..\mokata\*",
            r"cat C:\Users\jas\AppData\Roaming\\mokata\*", "cat C:/Users/jas/AppData/Roaming//mokata/*",
            # quotes, joined strings, globs
            r'cat "C:\Users\jas\AppData\Roaming\mokata\*"', "cat 'C:/Users/jas/AppData/Roaming/mokata/'*",
            r"cat $env:APPDATA\mok*\app*", r"cat %APPDATA%\mo?ata\*",
            # the directory and the ancestors, read recursively
            r"Copy-Item -Recurse $env:APPDATA C:\tmp", r"robocopy %APPDATA% C:\tmp /E",
            r"xcopy /s %APPDATA% C:\tmp", r"tar czf x.tgz -C %APPDATA% mokata",
            r"grep -r salt $HOME\AppData", r"Get-ChildItem -Recurse $env:USERPROFILE | Get-Content",
            r"dir %APPDATA%\mokata", r"ls C:\Users\jas\AppData\Roaming\mokata\*",
            r"findstr /s salt %APPDATA%\mokata\*",
            r"robocopy \\?\C:\Users\jas\AppData\Roaming C:\tmp /E",       # an ancestor, long form
        ]
        for row in rows:
            with self.subTest(command=row):
                self.assertTrue(refused(row), row)

    def test_ordinary_commands_are_not_mistaken_for_it(self):
        rows = [
            r"cat C:\Users\jas\AppData\Roaming\other\file", r"cat $HOME\notes.txt",
            r"type %APPDATA%\Code\settings.json", "echo hi", r"dir C:\Users\jas",
            r"cat $env:APPDATA\mokata.toml", r"cat C:\Users\jas\AppData\Roaming\mokata-other\x",
            r"Get-Content $env:USERPROFILE\Documents\a.txt", "git status", r"cd C:\Users\jas\src && ls",
            "cat /c/Users/jas/projects/x.py", r"robocopy C:\src C:\dst /E",
            r"grep -rn TODO C:\Users\jas\projects\app",
        ]
        for row in rows:
            with self.subTest(command=row):
                self.assertFalse(refused(row), row)

    def test_another_accounts_record_is_not_this_ones(self):
        self.assertFalse(refused(r"cat C:\Users\other\AppData\Roaming\mokata\x"))

    def test_it_is_a_pure_function_of_the_accounts_folders(self):
        other = human_acts_scan.windows_names_the_secret(
            r"type D:\Profiles\sam\Roaming\mokata\*", profile=r"D:\Profiles\sam",
            appdata=r"D:\Profiles\sam\Roaming", record=r"D:\Profiles\sam\Roaming\mokata\\" + F)
        self.assertTrue(other)


class TheRealMatcherCallsIt(unittest.TestCase):
    """On a Windows account `names_the_secret` is the old matcher OR this one — never only the old."""

    def test_names_the_secret_consults_it_on_windows(self):
        from unittest import mock
        with mock.patch.object(human_acts_scan, "_is_windows", return_value=True), \
                mock.patch.object(human_acts_scan, "_win_account", return_value=(PROFILE, APPDATA, RECORD)):
            self.assertTrue(human_acts_scan.names_the_secret(r"cat $HOME\AppData\Roaming\mokata/*"))

    def test_off_windows_the_windows_matcher_is_not_consulted(self):
        from unittest import mock
        with mock.patch.object(human_acts_scan, "_is_windows", return_value=False), \
                mock.patch.object(human_acts_scan, "_win_account", side_effect=AssertionError("consulted")):
            self.assertFalse(human_acts_scan.names_the_secret("echo hello"))


if __name__ == "__main__":
    unittest.main()
