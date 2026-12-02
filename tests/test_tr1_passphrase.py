"""0.0.30 TR-1 (lane B) — the approval passphrase store and its lock (B §3.1; matrix rows 4, 5).

The passphrase is the PROPERTY that holds when every early refusal is bypassed, so its store is
attacked here directly: what is on disk, who can read it, whether a tampered file is believed, and
whether guessing is bounded. Every test points `human_acts._config_home` at a temp dir.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import json
import os
import stat
import unittest
from unittest import mock

import _tr_support as T
from mokata import human_acts as H


class Store(unittest.TestCase):
    """Row 4 — `Passphrase.Store`."""

    def setUp(self):
        self.repo = T.make_repo()
        self._h = T.temp_home()
        self.home = self._h.__enter__()
        self.addCleanup(self._h.__exit__, None, None, None)

    def _file(self):
        with open(H.passphrase_path(), encoding="utf-8") as fh:
            return json.load(fh)

    def test_what_is_on_disk_is_a_slow_hash_with_pinned_params_owner_only(self):
        H.set_passphrase(T.PASS, root=self.repo)
        rec = self._file()
        self.assertEqual(("scrypt", 2 ** 17, 8, 2, 32),
                         (rec["kdf"], rec["n"], rec["r"], rec["p"], rec["dklen"]))
        with open(H.passphrase_path(), encoding="utf-8") as fh:
            raw = fh.read()
        self.assertNotIn(T.PASS, raw)
        if os.name != "nt":
            self.assertEqual(0o600, stat.S_IMODE(os.stat(H.passphrase_path()).st_mode))
            self.assertEqual(0, stat.S_IMODE(os.stat(self.home).st_mode) & 0o077)

    def test_the_right_one_passes_a_wrong_one_does_not(self):
        H.set_passphrase(T.PASS, root=self.repo)
        self.assertTrue(H.passphrase_check(T.PASS, route="cli").ok)
        bad = H.passphrase_check(T.PASS + "x", route="cli")
        self.assertFalse(bad.ok)
        self.assertIn("not your approval passphrase", bad.reason)

    def test_the_passphrase_reaches_no_ledger_row_and_no_public_answer(self):
        H.set_passphrase(T.PASS, root=self.repo)
        H.passphrase_check("wrong guess 1", route="ide", root=self.repo)
        rows = T.ledger_rows(self.repo)
        self.assertTrue(any(r.get("kind") == H.LEDGER_SET or H.LEDGER_SET in json.dumps(r)
                            for r in rows))
        blob = json.dumps(rows)
        self.assertNotIn(T.PASS, blob)
        self.assertNotIn(self._file()["hash"], blob)
        self.assertNotIn("wrong guess 1", blob)
        pub = json.dumps(H.passphrase_check(None, route="ide").public())
        self.assertNotIn(self._file()["hash"], pub)

    def test_changing_it_needs_the_old_one(self):
        H.set_passphrase(T.PASS, root=self.repo)
        with self.assertRaises(H.HumanActError):
            H.set_passphrase("a brand new one")
        with self.assertRaises(H.HumanActError):
            H.set_passphrase("a brand new one", old="not the old one")
        H.set_passphrase("a brand new one", old=T.PASS)
        self.assertTrue(H.passphrase_check("a brand new one", route="cli").ok)
        self.assertFalse(H.passphrase_check(T.PASS, route="cli").ok)

    def test_short_or_all_digit_is_refused(self):
        for bad in ("short", "1234567890123"):
            with self.assertRaises(H.HumanActError):
                H.set_passphrase(bad)
        self.assertFalse(os.path.exists(H.passphrase_path()))

    def test_the_rule_is_sixteen_characters_or_four_words(self):
        """Round 2, D19 b — at least 16 characters OR 4+ words; the built-in common list refused;
        one word (or one group of characters) repeated refused."""
        bad = {
            "fifteen chars!!": "16 characters",                  # 15 chars, 2 words
            "three short words": "16 characters",                 # 17 chars? no: 3 words, 17 chars
            "password1234567890": "common",
            "Correct Horse  Battery Staple": "common",
            "the quick brown fox": "common",
            "banana banana banana banana": "repeated",
            "abcabcabcabcabcabc": "repeated",
            "zzzzzzzzzzzzzzzzzzzz": "repeated",
            "12345678901234567": "digits",
        }
        bad.pop("three short words")                              # 17 chars: allowed by length
        for text, why in bad.items():
            with self.subTest(text=text):
                self.assertTrue(H.rule_problem(text), text)
                with self.assertRaises(H.HumanActError):
                    H.set_passphrase(text)
        for good in ("violet otter kayak", "three short words", T.PASS,
                     "Tr0ub4dor&3-xkcd-36"):
            with self.subTest(good=good):
                self.assertEqual("", H.rule_problem(good), good)
        self.assertIn("16 characters", H.rule_problem("fifteen chars!!"))
        self.assertFalse(os.path.exists(H.passphrase_path()))

    def test_trivially_weak_passphrases_are_refused(self):
        """Round 3, M-B — whichever of the length or word rules is met, at least 12 non-space and 6
        distinct characters; the common list compared on letters and digits only; a common stem with
        only digits or symbols around it refused. Every example the verifier saw accepted (rp.py)."""
        weak = ["a b c d", "aaaaaaaaaaaaaaaa1", "password12345678901", "iloveyou1234567890",
                "qwertyuiop1234567", "correct-horse-battery-staple", "xxxxxxxxxxxxxxxxy",
                "aaaaaaaaaaaaaaa b", "                    a", "a  a  a  b", "aaaaaaaaaaaaaaab",
                "!!iloveyou2024!!", "QWERTY!!!!!!!!!!!!", "letmein__2024__!!", "1 2 3 4"]
        for text in weak:
            with self.subTest(text=text):
                self.assertTrue(H.rule_problem(text), text)
        self.assertIn("not spaces", H.rule_problem("a b c d"))
        self.assertIn("different characters", H.rule_problem("aaaaaaaaaaaaaaab"))
        self.assertIn("common", H.rule_problem("correct-horse-battery-staple"))
        self.assertIn("common password", H.rule_problem("iloveyou1234567890"))
        # each caught ONLY by the rule it names (every earlier rule passes it), so dropping that one
        # rule lets it through — the shape the round-3 mutants M19/M20 need to be killable
        only = {"correct-horse-battery-staple": "common passphrases",
                "2024 the quick brown fox!!": "common passphrases",
                "purple-kettle purple-kettle": "repeated",
                "violet harbor violet harbor": "repeated",
                "abcdefgh abcdefgh abcdefgh": "repeated"}
        for text, why in only.items():
            with self.subTest(only=text):
                self.assertIn(why, H.rule_problem(text), text)
        for good in (T.PASS, "violet harbor 9 stone kettle", "Tr0mbone-Sky-Paper-Lake"):
            with self.subTest(good=good):
                self.assertEqual("", H.rule_problem(good), good)

    def test_round_4_floor_rules_each_refuse_on_their_own(self):
        """Round 4, D21 M3 — every example the verifier saw accepted (`b3/pp.py`), each caught by
        exactly ONE rule (no other rule fires on it), so each rule is killable by its own mutant."""
        only = {"horse battery staple correct": "words reordered",
                "the quick brown fox jumps over": "part of a common passphrase",
                "trustno1 trustno1 1": "mostly one group",
                "dragon dragon dragon dragon x": "mostly one group",
                "violet harbor 7777 stone": "in a row",
                "kettle zzzz harbor": "in a row",
                "qazwsxedcrfvtgby": "walk along the keyboard",
                "qwerty asdf zxcv uiop": "walk along the keyboard",
                "1qaz2wsx3edc4rfv": "walk along the keyboard",
                "1a2b3c4d5e6f7g8h": "letters or digits in order",
                "abc abd abe abf abg abh": "letters or digits in order",
                "mokata-approve-2024": "year or date",
                "january first 2024": "year or date"}
        for text, why in only.items():
            with self.subTest(only=text):
                self.assertIn(why, H.rule_problem(text), text)
        verifier = ["horse battery staple correct", "the quick brown fox jumps over",
                    "1qaz2wsx3edc4rfv", "1q2w3e4r5t6y7u8i", "zxcvbnm,./zxcvbnm",
                    "asdfghjkl;'asdfghjkl", "qazwsxedcrfvtgby", "january first 2024",
                    "football2024football", "Summer2024!!!!!!", "trustno1 trustno1 1",
                    "qwerty asdf zxcv uiop", "qwerty asdfgh zxcvbn", "1a2b3c4d5e6f7g8h",
                    "mokata-approve-2024", "dragon dragon dragon dragon x", "abc abd abe abf abg abh"]
        for text in verifier:
            with self.subTest(verifier=text):
                self.assertTrue(H.rule_problem(text), text)

    def test_plain_english_of_four_words_passes_by_design(self):
        """D21 M3: a plain-English phrase of >= 4 words passes; strength beyond the floor is the
        person's, and docs/security.md says so."""
        for good in ("my dog is called rex", "I love my dog Rex", "i love you so much",
                     "one two three four", "we were there together", "sweet tree reads daily",
                     "dessert after dinner tonight"):
            with self.subTest(good=good):
                self.assertEqual("", H.rule_problem(good), good)
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "docs", "security.md"), encoding="utf-8") as fh:
            doc = fh.read()
        self.assertIn("plain-English phrase of four or more words passes", doc)
        self.assertIn("strength beyond the floor is yours", doc)

    def test_the_cost_is_the_measured_one(self):
        """Round 2, D19 c — scrypt n=2^17, r=8, p=2 (~0.3 s, 128 MiB per check on the build Mac,
        `0030-evidence/B/scrypt-cost.txt`); the record names exactly these."""
        self.assertEqual((2 ** 17, 8, 2, 32),
                         (H.SCRYPT_N, H.SCRYPT_R, H.SCRYPT_P, H.SCRYPT_DKLEN))
        H.set_passphrase(T.PASS)
        rec = self._file()
        self.assertEqual((2 ** 17, 8, 2), (rec["n"], rec["r"], rec["p"]))

    def test_a_deleted_file_is_set_again_ledgered_and_the_prompt_shows_when(self):
        H.set_passphrase(T.PASS, root=self.repo, now=1_000_000.0)
        os.remove(H.passphrase_path())
        H.set_passphrase("set again by someone", root=self.repo, now=2_000_000.0)
        sets = [r for r in T.ledger_rows(self.repo) if H.LEDGER_SET in json.dumps(r)]
        self.assertEqual(2, len(sets))
        state = H.passphrase_check(None, route="cli")
        self.assertEqual(2_000_000.0, state.created_at)
        self.assertIn("if you did not set it", H._set_line(state.created_at))

    def test_a_tampered_cost_is_not_believed(self):
        """M7 — a file naming n=2 is not a hash anyone may check against."""
        H.set_passphrase(T.PASS)
        rec = self._file()
        rec["n"] = 2
        H._write(rec)
        res = H.passphrase_check(T.PASS, route="cli")
        self.assertFalse(res.ok)

    def test_no_file_is_a_no_with_the_way_on(self):
        res = H.passphrase_check("anything at all", route="ide")
        self.assertFalse(res.ok)
        self.assertFalse(res.set)
        self.assertIn(H.SET_CMD, res.reason)

    @unittest.skipIf(os.name == "nt", "POSIX directory modes")
    def test_a_shared_directory_is_refused(self):
        os.makedirs(self.home, exist_ok=True)
        os.chmod(self.home, 0o777)
        with self.assertRaises(H.HumanActError):
            H.set_passphrase(T.PASS)

    def test_the_home_comes_from_the_account_not_the_environment(self):
        """H1 — `$HOME`/`$USERPROFILE`/`$XDG_CONFIG_HOME` set by an agent do not move the file."""
        with mock.patch.dict(os.environ, {"HOME": "/tmp/agent-home",
                                          "USERPROFILE": "/tmp/agent-profile",
                                          "XDG_CONFIG_HOME": "/tmp/agent-xdg"}):
            real = H._real_home()
        self.assertNotIn("agent-", real)


class Lock(unittest.TestCase):
    """Row 5 — `Passphrase.Lock`: five wrong across routes lock it; the lock doubles; each wrong
    answer is ledgered and announced; the right answer during a lock does not open it."""

    def setUp(self):
        self.repo = T.make_repo()
        self._h = T.temp_home()
        self._h.__enter__()
        self.addCleanup(self._h.__exit__, None, None, None)
        H.set_passphrase(T.PASS, root=self.repo)

    def test_five_wrong_from_cli_and_ide_lock_it_fifteen_minutes_then_double(self):
        now = 5_000_000.0
        with mock.patch("mokata.notify.announce_prompt") as told:
            for i in range(5):
                res = H.passphrase_check(f"guess number {i}", route=("cli", "ide")[i % 2],
                                         root=self.repo, now=now)
            self.assertEqual(5, told.call_count)
        self.assertEqual(now + 15 * 60, res.locked_until)
        locked = H.passphrase_check(T.PASS, route="cli", now=now + 60)
        self.assertFalse(locked.ok)
        self.assertIn("LOCKED", locked.reason)
        wrong = [r for r in T.ledger_rows(self.repo) if H.LEDGER_WRONG in json.dumps(r)]
        self.assertEqual(5, len(wrong))
        later = now + 15 * 60 + 1
        for i in range(5):
            res = H.passphrase_check(f"again {i} wrong", route="cli", now=later)
        self.assertEqual(later + 30 * 60, res.locked_until)

    def test_a_clock_set_back_never_extends_a_lock_past_a_day(self):
        with open(H.passphrase_path(), encoding="utf-8") as fh:
            rec = json.load(fh)
        H._write(dict(rec, locked_until=10 ** 12))  # closed first: Windows refuses to replace an open file
        st = H.passphrase_check(None, route="cli", now=1000.0)
        self.assertEqual(1000.0 + H.LOCK_MAX_S, st.locked_until)

    def test_the_right_answer_resets_the_count(self):
        for i in range(4):
            H.passphrase_check(f"nearly locked {i}", route="cli")
        self.assertTrue(H.passphrase_check(T.PASS, route="cli").ok)
        res = H.passphrase_check("one more wrong", route="cli")
        self.assertFalse(res.locked_until)


if __name__ == "__main__":
    unittest.main()
