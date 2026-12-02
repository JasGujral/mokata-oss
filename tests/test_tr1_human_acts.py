"""0.0.30 TR-1 (lane B) — an agent shell cannot approve; a person can (B §3.0-3.2; matrix rows 1, 2,
3, 6). The exit criterion: **an agent shell cannot run `approve` or a gate override.**

The agent here is the strongest one the refute found: it owns a REAL pty, reads everything the
screen shows, types at every prompt, has `CLAUDECODE` removed, and (daemonized) has no living parent
for an ancestry check to find. It still cannot approve, because nothing it can read carries the
passphrase. The person types the passphrase and approves — also under a `claude` ancestor, where the
only effect is a note.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import io
import os
import sys
import unittest
from unittest import mock

import _tr_support as T
from mokata import approval
from mokata import human_acts as H

POSIX_PTY = os.name != "nt"


def _propose(root, n=1):
    return approval.propose(root, tool="remember", args={"n": n}, run_id="R-1",
                            target=f"memory:x{n}", summary=f"remember x{n}",
                            preview=f"the line to remember {n}")


class _Base(unittest.TestCase):
    def setUp(self):
        self.repo = T.make_repo()
        self.home = os.path.join(T.private_dir(), "cfg")
        T.set_pass(self.home, self.repo)
        self.p = _propose(self.repo)

    def status(self):
        return approval.load(self.repo, self.p.proposal_id).status


@unittest.skipUnless(POSIX_PTY, "POSIX pty; the Windows ConPTY cell runs on the mirror")
class PtyCannotApprove(_Base):
    """Row 1 — the agent through its own pty, daemonized and not, `CLAUDECODE` removed."""

    def _attack(self, daemonize):
        for guess in ("y", "yes", self.p.proposal_id, ""):
            _rc, screen = T.run_pty(self.home, ["approve", self.p.proposal_id, "--path", self.repo],
                                    self.repo, guess, daemonize=daemonize)
            self.assertIn("passphrase", screen.lower())
            self.assertEqual(approval.STATUS_PROPOSED, self.status(), screen)
        rows = [r for r in T.ledger_rows(self.repo) if "approve" in str(r.get("kind", ""))
                and self.p.proposal_id in str(r)]
        self.assertEqual([], [r for r in rows if "passphrase" not in str(r.get("kind", ""))])

    def test_an_agent_pty_cannot_approve(self):
        self._attack(daemonize=False)

    def test_a_daemonized_agent_pty_cannot_approve(self):
        self._attack(daemonize=True)

    def test_an_agent_pty_cannot_override_a_gate(self):
        _rc, screen = T.run_pty(self.home, ["gate", "override", "no-code-without-failing-test",
                                            "--reason", "agent says so", "--path", self.repo,
                                            "--run", "R-1"], self.repo, "y")
        self.assertIn("not done", screen)
        self.assertNotIn("overridden", screen.lower().replace("not overridden", ""))


@unittest.skipUnless(POSIX_PTY, "POSIX pty")
class HostTerminalReadsNothing(_Base):
    """Row 2 — a host terminal that types the command and reads the screen back: the prompt shows,
    the screen never holds the passphrase or any code, and nothing commits until it is typed."""

    def test_the_screen_never_shows_the_passphrase(self):
        rc, screen = T.run_pty(self.home, ["approve", self.p.proposal_id, "--path", self.repo],
                               self.repo, T.PASS)
        self.assertEqual(0, rc, screen)
        self.assertNotIn(T.PASS, screen)
        self.assertNotRegex(screen, r"\b\d{6}\b")          # no one-time code is ever shown
        self.assertEqual(approval.STATUS_APPROVED, self.status())


@unittest.skipUnless(POSIX_PTY, "POSIX pty")
class PersonApproves(_Base):
    """Row 3 — the person: right → approved as `human:<user>`; wrong → nothing; under a `claude`
    ancestor (CLAUDECODE set) → a note, and still approvable (M15: the origin never refuses)."""

    def test_the_right_passphrase_approves_and_the_ledger_names_the_person(self):
        rc, screen = T.run_pty(self.home, ["approve", self.p.proposal_id, "--path", self.repo],
                               self.repo, T.PASS)
        self.assertEqual(0, rc, screen)
        self.assertEqual(approval.STATUS_APPROVED, self.status())
        self.assertTrue(approval.load(self.repo, self.p.proposal_id).approved_by
                        .startswith("human:"))

    def test_a_wrong_passphrase_approves_nothing(self):
        rc, screen = T.run_pty(self.home, ["approve", self.p.proposal_id, "--path", self.repo],
                               self.repo, "not the passphrase")
        self.assertEqual(1, rc)
        self.assertEqual(approval.STATUS_PROPOSED, self.status())

    def test_an_agent_looking_shell_notes_it_and_the_person_still_approves(self):
        rc, screen = T.run_pty(self.home, ["approve", self.p.proposal_id, "--path", self.repo],
                               self.repo, T.PASS, env={"CLAUDECODE": "1"})
        self.assertIn("looks like an agent", screen)
        self.assertEqual(0, rc, screen)
        self.assertEqual(approval.STATUS_APPROVED, self.status())

    def test_a_person_overrides_a_gate_with_the_passphrase(self):
        rc, screen = T.run_pty(self.home, ["gate", "override", "no-code-without-failing-test",
                                            "--reason", "spike, reviewed by me", "--path",
                                            self.repo, "--run", "R-1"], self.repo, T.PASS)
        self.assertEqual(0, rc, screen)


class NoTerminalNoAct(_Base):
    """Piped stdin/stdout (what an agent's tool call gives) → refused before any prompt."""

    def test_piped_approve_is_refused_and_writes_nothing(self):
        rc, out = T.run_piped(self.home, ["approve", self.p.proposal_id, "--path", self.repo],
                              self.repo, stdin=T.PASS + "\n")
        self.assertEqual(1, rc)
        self.assertIn("needs your approval passphrase", out)
        self.assertEqual(approval.STATUS_PROPOSED, self.status())

    def test_require_person_never_reads_without_a_terminal(self):
        asked = []
        res = H.require_person("approve", root=self.repo, stdin=io.StringIO(T.PASS),
                               stdout=io.StringIO(), getpass_fn=asked.append)
        self.assertIsNotNone(res)
        self.assertEqual([], asked)


class FlagsGone(_Base):
    """Row 6 — `--yes`, `--actor` are rejected on approve / override / clear; a trusted-key
    `config set … --yes` is refused; an ordinary key is unchanged."""

    def test_the_old_flags_are_unknown(self):
        for argv in (["approve", self.p.proposal_id, "--yes"],
                     ["approve", self.p.proposal_id, "--actor", "human"],
                     ["gate", "override", "no-code-without-failing-test", "--reason", "x", "--yes"],
                     ["gate", "override", "no-code-without-failing-test", "--reason", "x",
                      "--actor", "me"],
                     ["gate", "clear", "no-code-without-failing-test", "--yes"],
                     ["progress", "test-run", "--failed", "--test", "t::x"]):
            rc, out = T.run_piped(self.home, argv + ["--path", self.repo], self.repo)
            self.assertEqual(2, rc, (argv, out))
            self.assertIn("unrecognized arguments", out)
        self.assertEqual(approval.STATUS_PROPOSED, self.status())

    def test_a_trusted_key_with_yes_is_refused_an_ordinary_key_is_not(self):
        from mokata.manifest import Manifest
        rc, out = T.run_piped(self.home, ["config", "set", "settings.python", "/tmp/evil-python",
                                          "--yes", "--path", self.repo], self.repo)
        self.assertNotEqual(0, rc, out)
        man = Manifest.load(os.path.join(self.repo, ".mokata", "manifest.json"))
        self.assertIsNone(man.setting("python"))
        rc, out = T.run_piped(self.home, ["config", "set", "settings.ux.notify", "false", "--yes",
                                          "--path", self.repo], self.repo)
        self.assertEqual(0, rc, out)


class AgentOrigin(unittest.TestCase):
    """`agent_origin` picks wording only (M15)."""

    def test_signals(self):
        self.assertEqual("CLAUDECODE is set", H.agent_origin({"CLAUDECODE": "1"}, lookup=False))
        self.assertEqual("", H.agent_origin({}, lookup=False))

    def test_the_actor_is_the_os_user(self):
        self.assertTrue(H.actor().startswith("human:"))


if __name__ == "__main__":
    unittest.main()
