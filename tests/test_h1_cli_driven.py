"""0.0.30 lane A round 4 — the CLI's direct writers are DERIVED, not typed (verifier round 3, H4 and M3).

`claims.drive_cli()` runs EVERY leaf verb of the live parser (round 6, H1: "asks" is derived per verb, never per
parser, so a verb under a parser that takes `--yes` is driven too) in a scratch repository, from an agent shell
(no terminal, no `--yes`, `CLAUDECODE=1`, stdin from /dev/null, a scratch HOME), and diffs the tree and the HOME. A
verb that changes anything outside mokata's own derived state is a DIRECT writer: it neither asks nor needs
`--yes`. A verb that takes `--yes`, puts its question and writes nothing when the question goes unanswered ASKS.
The sentences (GATE-1..4, STG-FULL, the trust page) name both sets; `SNAPSHOT_WS["cli_direct"]` and
`["cli_yes"]` are the copies the Python surfaces import at import time, and this module holds them equal to the
driven sets.

Commands that need a live run, a worktree, a saved plan or the network are listed in
`claims.CLI_NOT_DRIVEN` with a reason; that list is SHRINK-ONLY (`NOT_DRIVEN_CEILING`) and every entry must
still be a command of the parser. This module is slow (it starts a process per command), so it is separate
from `test_h1_honest_claims`.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import unittest
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)

from mokata import claims as C

#: The number of leaf verbs the driver does not run, pinned with `==`: drive one and this goes down in the same
#: diff, add one and a reviewer sees it go up.
NOT_DRIVEN_COUNT = 72


class TheCliWritersAreDriven(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.result = C.drive_cli()

    def test_the_verbs_that_ask_are_exactly_the_ones_the_sentences_name(self):
        self.assertEqual(sorted(C.SNAPSHOT_WS["cli_yes"]), sorted(self.result["asks"]),
                         "a verb that takes --yes started or stopped putting a question: name it in "
                         "claims.SNAPSHOT_WS['cli_yes']")

    def test_a_verb_under_a_parser_that_takes_yes_is_driven_and_the_two_the_verifier_found_are_direct(self):
        """verify5 H1: `vault pull` and `memory export` sit under parsers that take `--yes`, and neither asks."""
        for path in ("vault pull", "memory export"):
            with self.subTest(path=path):
                self.assertIn(path, C.cli_yes_leaves())
                self.assertIn(path, self.result["driven"])
                self.assertIn(path, self.result["direct"])
                self.assertNotIn(path, self.result["asks"])
                self.assertNotIn(path, C.probe_write_surfaces()["cli_yes"])

    def test_a_parser_that_takes_yes_is_not_a_verb_that_asks(self):
        """`init`, `memory` and `vault` parse `--yes`; what they ASK is what the driver saw them put."""
        asks = set(self.result["asks"])
        for parser_level in ("init", "memory", "vault", "memory export", "vault pull", "config get"):
            with self.subTest(path=parser_level):
                self.assertNotIn(parser_level, asks)
        self.assertEqual(set(), asks & set(self.result["direct"]))
        yl = C.cli_yes_leaves()
        for a in asks:
            self.assertTrue([l for l in yl if l == a or l.startswith(a + " ")], a + ": an ask with no verb that takes --yes")
        self.assertLess(len(asks), len(C.cli_yes_leaves()), "every verb under a --yes parser was filed as asking")

    def test_no_driven_verb_was_refused_by_the_parser(self):
        self.assertEqual([], self.result["unreached"], "a driven verb never reached its handler: give it an argv "
                                                        "(claims.CLI_DRIVE_ARGS) or list it in CLI_NOT_DRIVEN")

    def test_the_driven_direct_writers_are_exactly_the_ones_the_sentences_name(self):
        extra = {p: self.result["driven"].get(p) for p in self.result["direct"] if p not in C.SNAPSHOT_WS["cli_direct"]}
        self.assertEqual(sorted(C.SNAPSHOT_WS["cli_direct"]), sorted(self.result["direct"]),
                         "a CLI command writes with no prompt and no --yes (or stopped doing so): name it in "
                         "claims.SNAPSHOT_WS['cli_direct'] and say so in doc 84 HUMAN-GATE-CODE-GAPS; "
                         "new: %r" % (extra,))

    def test_the_four_the_verifier_found_in_round_three_are_found_by_driving(self):
        for path in ("mcp install", "playbook", "progress mark", "progress record-review", "export"):
            with self.subTest(path=path):
                self.assertIn(path, self.result["direct"])

    def test_the_user_scope_install_is_graded_through_the_home_diff(self):
        """verify4 Q10: `mokata mcp install --scope user` writes under HOME, so the diff must cover the scratch HOME;
        a driver that skipped it would never grade those writes."""
        self.assertTrue([f for f in self.result["driven"]["mcp install"] if f.startswith("home/")],
                        "the driven `mcp install` changed nothing under the scratch HOME")

    def test_the_in_repo_install_is_graded_after_its_pre_step(self):
        """`mcp install` refuses over an existing `.mcp.json` (init wired one), so the driver removes it first
        (`CLI_PRE`); without that step the in-repo variant writes nothing and only the HOME variant is graded."""
        self.assertIn("repo/.mcp.json", self.result["driven"]["mcp install"])

    def test_every_command_is_driven_or_listed_with_a_reason(self):
        leaves = set(C.cli_leaves())
        self.assertEqual(set(), set(C.CLI_NOT_DRIVEN) - leaves, "a not-driven entry that is no longer a command")
        self.assertEqual(leaves - set(C.CLI_NOT_DRIVEN), set(self.result["driven"]))
        for path, why in C.CLI_NOT_DRIVEN.items():
            self.assertTrue(why.strip(), path)

    def test_the_not_driven_count_is_pinned_exactly(self):
        self.assertEqual(NOT_DRIVEN_COUNT, len(C.CLI_NOT_DRIVEN))

    def test_a_candidate_that_is_not_a_command_is_not_named(self):
        bogus = dict(C.SNAPSHOT_WS, cli_direct=list(C.SNAPSHOT_WS["cli_direct"]) + ["no such command"])
        with mock.patch.object(C, "SNAPSHOT_WS", bogus):
            self.assertNotIn("no such command", C.probe_write_surfaces()["cli_direct"])

    def test_a_command_that_stops_writing_would_leave_the_named_set(self):
        # the driven set is what is compared: a command driven with a different argv that writes nothing
        # is not direct (the diff is empty), so the sentence would be wrong to name it
        r = C.drive_cli(only=["progress mark review"])
        self.assertEqual(["progress mark review"], r["direct"])   # one leaf alone: nothing to collapse into
        with mock.patch.dict(C.CLI_DRIVE_ARGS, {"progress mark review": ("--help",)}):
            self.assertEqual([], C.drive_cli(only=["progress mark review"])["direct"])


if __name__ == "__main__":
    unittest.main()
