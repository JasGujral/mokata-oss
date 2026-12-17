"""0.0.30 W5 round 2 (M-1): the Windows passphrase-record matcher, as CLASSES.

Round 1 gave the matcher one canonical spelling; the independent verifier then found spellings of
the same classes it did not fold. The classes, each with its rows below:

  * command HEADS: a directory and a `.exe/.com/.cmd/.bat` suffix are not part of the command
    (`C:\\Windows\\System32\\robocopy.exe`, `tar.exe`, `rg.exe`);
  * PowerShell aliases (`cat`, `type`, `gc`, `cpi`, `copy`) and `-Switch:$value` / abbreviations;
  * UNC / device forms, for ANY host, in ANY case;
  * a leading `\\` with no drive is the profile's drive; `%SystemDrive%` expands;
  * cmd `for /r <dir>` is a tree reader;
  * and the false refusal on the same parsing: a SWITCH (`xcopy src dst /c`) is not a drive root.

Everything is a pure function of simulated account folders, so every row runs on every OS (no
`os.path.splitdrive`, which drops drive forms on POSIX).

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


class _Rows(unittest.TestCase):
    def rows(self, rows, want):
        for row in rows:
            with self.subTest(command=row):
                self.assertEqual(refused(row), want, row)


class CommandHeads(_Rows):
    def test_a_suffix_and_a_directory_are_not_part_of_the_command(self):
        self.rows([
            r"robocopy.exe %APPDATA% C:\tmp /E",
            r"C:\Windows\System32\robocopy.exe %APPDATA% C:\tmp /E",
            r"ROBOCOPY.EXE %APPDATA% C:\tmp /E",
            r"xcopy.exe /s %APPDATA% C:\tmp", r"tar.exe -cf x.tar %APPDATA%",
            r"rg.exe salt %APPDATA%", r"C:\tools\rg.exe salt C:\Users\jas",
            r"7z.exe a x.7z %APPDATA%", r"\\?\C:\Windows\System32\tar.exe -cf x %USERPROFILE%",
            r"gci -r $env:APPDATA | C:\Python\python.exe",
            r"gci -r $env:APPDATA | cat.exe",
        ], True)

    def test_a_suffix_does_not_make_an_ordinary_command_a_reader(self):
        self.rows([r"robocopy.exe C:\src C:\dst /E", r"rg.exe TODO C:\Users\jas\projects\app",
                   r"tar.exe -cf x.tar C:\Users\jas\projects", r"notarobocopy.exe %APPDATA%"], False)


class PowerShellForms(_Rows):
    def test_aliases_of_get_content_consume_a_listing(self):
        self.rows([r"gci -r $env:APPDATA | cat", r"gci -r $env:APPDATA | type",
                   r"gci -r $env:APPDATA | gc", r"ls -r $env:APPDATA | Get-Content",
                   r"dir -Recurse $env:APPDATA | foreach { gc $_ }",
                   r"gci $env:APPDATA | % { cat $_ }"], True)

    def test_aliases_of_copy_item_recurse(self):
        self.rows([r"cpi -Recurse $env:APPDATA .", r"copy -Recurse $env:APPDATA .",
                   r"cp -r $env:APPDATA .", r"Copy-Item -r $env:APPDATA C:\x",
                   r"move-item $env:APPDATA C:\x", r"mi $env:APPDATA C:\x",
                   r"move %APPDATA% C:\x"], True)

    def test_the_switch_colon_value_form_and_abbreviations(self):
        self.rows([r"cpi -Recurse:$true $env:APPDATA .", r"cpi -r:$true $env:APPDATA .",
                   r"Copy-Item -Recurse:1 $env:APPDATA .", r"cpi -rec $env:APPDATA .",
                   r"Copy-Item -Recu $env:APPDATA ."], True)

    def test_an_explicit_false_and_a_copy_that_does_not_recurse_are_not_a_tree_read(self):
        self.rows([r"cpi -Recurse:$false $env:APPDATA .", r"cpi $env:APPDATA ."], False)

    def test_ordinary_powershell_is_left_alone(self):
        self.rows([r"gci -r C:\Users\jas\projects | cat", r"cpi -Recurse C:\src C:\dst",
                   r"cat C:\Users\jas\Documents\a.txt", r"type %APPDATA%\Code\settings.json"], False)


class UncAndDeviceForms(_Rows):
    def test_any_host_in_any_case(self):
        tail = r"\Users\jas\AppData\Roaming\mokata\*"
        self.rows([r"type \\LOCALHOST\C$" + tail, r"type \\localhost\C$" + tail,
                   r"type \\?\UNC\localhost\c$" + tail, r"type \\?\UNC\LocalHost\C$" + tail,
                   r"type \\?\UNC\RUNNER-PC\c$" + tail, r"type \\RUNNER-PC\C$" + tail,
                   r"type \\10.0.0.5\c$" + tail, r"type \\.\C:" + tail, r"type \\?\c:" + tail,
                   r"type \\?\UNC\HOST\c$\Users\jas\AppData\Roaming\mokata\\" + F], True)

    def test_a_share_of_another_account_is_not_this_ones(self):
        self.rows([r"type \\HOST\c$\Users\other\AppData\Roaming\mokata\*",
                   r"type \\HOST\share\notes.txt"], False)


class DriveRootedWithoutALetter(_Rows):
    def test_a_leading_backslash_is_the_profiles_drive(self):
        self.rows([r"type \Users\jas\AppData\Roaming\mokata\*",
                   r"type \Users\jas\AppData\Roaming\mokata\\" + F,
                   "type /Users/jas/AppData/Roaming/mokata/*", r"robocopy \Users\jas C:\tmp /E",
                   r"xcopy /s \ C:\tmp"], True)

    def test_system_drive_expands(self):
        self.rows([r"type %SystemDrive%\Users\jas\AppData\Roaming\mokata\*",
                   r"type $env:SystemDrive\Users\jas\AppData\Roaming\mokata\*",
                   r"type %HOMEDRIVE%%HOMEPATH%\AppData\Roaming\mokata\*",
                   r"type %HOMEPATH%\AppData\Roaming\mokata\*"], True)

    def test_other_paths_on_the_drive_are_not_mistaken(self):
        self.rows([r"type \Users\jas\notes.txt", r"type %SystemDrive%\Windows\win.ini",
                   r"type \Users\other\AppData\Roaming\mokata\x"], False)

    def test_splitdrive_does_not_depend_on_the_host_os(self):
        self.assertEqual(human_acts_scan._win_splitdrive(r"C:\Users\jas"), ("C:", r"\Users\jas"))
        self.assertEqual(human_acts_scan._win_splitdrive("d:/x"), ("d:", "/x"))
        self.assertEqual(human_acts_scan._win_splitdrive(r"\Users"), ("", r"\Users"))


class ForSlashR(_Rows):
    def test_cmd_for_r_is_a_tree_reader(self):
        self.rows([r"for /r %APPDATA% %f in (*) do type %f",
                   r"for /R %APPDATA% %%f in (*) do type %%f",
                   r"for /r C:\Users\jas %f in (*.json) do type %f",
                   r"for /r %USERPROFILE%\AppData %f in (*) do copy %f C:\x"], True)

    def test_for_r_over_another_tree_is_not(self):
        self.rows([r"for /r C:\proj %f in (*.py) do type %f", r"for %f in (a b) do echo %f"], False)


class ASwitchIsNotADriveRoot(_Rows):
    def test_xcopy_with_the_profile_drives_letter_as_a_switch(self):
        self.rows([r"xcopy src dst /c", r"xcopy src dst /c /s", r"xcopy src dst /s /c",
                   r"xcopy.exe C:\src C:\dst /C /Y", r"robocopy C:\src C:\dst /e /c",
                   r"dir C:\Users\jas\projects /c"], False)

    def test_a_real_drive_root_is_still_a_drive_root(self):
        self.rows([r"xcopy C:\ D:\x /s", r"robocopy C:\ D:\x /E", r"xcopy /s C:\ D:\x",
                   r"rg salt /c", "rg salt /c/Users", r"grep -r salt /c"], True)

    def test_a_switch_that_carries_a_path_keeps_its_path(self):
        """W5 round-2 check H-1: stripping `/x:<anything>` deleted findstr's `/D:` `/F:` `/G:` paths,
        so `findstr /d:%APPDATA%\\mokata /r . *` printed the whole record unrefused."""
        rec = r"%APPDATA%\mokata\\" + F
        self.rows([r"findstr /d:%APPDATA%\mokata /r . *", r"findstr /D:%APPDATA%\mokata /R . *",
                   r"findstr /f:" + rec + " x", r"findstr /g:" + rec + " x",
                   r"FINDSTR.EXE /g:" + rec + " x",
                   r"findstr /d:C:\Users\jas\AppData\Roaming\mokata /r . *"], True)
        # Not covered, and not covered at 28a2199 either (doc 84 CLAIMS/W5 residue, D30): a `/d:` value
        # naming an ANCESTOR of the record with `/s` (`findstr /s /d:%APPDATA% salt *`).

    def test_a_switch_with_an_ordinary_value_is_still_not_a_path(self):
        self.rows([r"dir /a:h C:\Users\jas\projects", r"robocopy C:\src C:\dst /R:1 /W:1",
                   r"findstr /d:C:\proj TODO *.py"], False)


if __name__ == "__main__":
    unittest.main()
