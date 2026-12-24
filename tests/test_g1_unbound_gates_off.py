"""0.0.32 G1 (`GATES-OFF-UNBOUND-AMBIGUOUS`): an unbound session's gates-off has ONE meaning.

Business rules:
  * A session that never asked for a pipeline (claim NONE, a known session id, no explicit or pinned
    run) is policed by the ONE run no other session owns. Runs another session's registration claims
    never police it and never make its resolution ambiguous.
  * When there is not exactly one such run, its gates are OFF and the allow carries ONE notice: the
    same sentence for no run, only other sessions' runs, and two or more unowned runs.
  * A pin (MOKATA_SESSION_ID) and a hook call with no session id are unchanged.
  * A SHIPPED run (its `run_finished` is on the progress log) is never a candidate for an unbound
    window, exactly as the resolver retires it: a finished, unowned run beside another session's live
    run leaves the window OFF, as it was before G1 (round 1, verifier M3).

Each cell below is a repo shape; the table is the meaning.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

import os
import shutil
import tempfile
import unittest
from unittest import mock

import _support  # noqa: F401
from mokata import gate_hook as G
from mokata import run_intent as RI
from mokata.config import Surface
from mokata.govern.resume import PipelineCheckpoint
from mokata.init import init_repo
from mokata.progress_events import RUN_FINISHED, ProgressLog

IMPL = "src/app.py"
ME = "S-me"
MEANING = ("mokata: run-state gates are OFF for this window — it is not bound to a mokata run, "
           "and no single run that another session does not own is here to police it")


def _repo(owned=(), unowned=(), shipped=()):
    d = tempfile.mkdtemp(prefix="mokata-g1-ub-")
    init_repo(root=d, profile="standard", assume_yes=True, out=lambda *_a: None)
    surface = Surface.load(d)
    for i, rid in enumerate(owned):
        PipelineCheckpoint(surface.state, rid).ensure_registered()
        sid = f"S-other-{i}"
        RI.record_intent(d, sid, "prompt:brainstorm")
        assert RI.bind_registered(d, sid, rid)
    for rid in tuple(unowned) + tuple(shipped):
        PipelineCheckpoint(surface.state, rid).ensure_registered()
    log = ProgressLog.from_state_dir(surface.state.root)
    for rid in shipped:                     # finished and unowned: the run a repo keeps after ship
        log.append_event(RUN_FINISHED, "ship", run_id=rid)
    return d


class _Env(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("MOKATA_SESSION_ID", None)

    def cell(self, owned=(), unowned=(), shipped=()):
        d = _repo(owned, unowned, shipped)
        self.addCleanup(shutil.rmtree, d, True)
        return d, G.check_write(d, IMPL, session_id=ME)


class _Verdicts(_Env):
    def assertOff(self, out, *facts):
        self.assertTrue(out.allowed, f"policed: {out.gate} {out.reason}")
        self.assertTrue(out.notice.startswith(MEANING), out.notice)
        for f in facts:
            self.assertIn(f, out.notice)
        self.assertIn("/mokata:brainstorm", out.notice)
        self.assertIn("MOKATA_SESSION_ID", out.notice)

    def assertPoliced(self, out, run):
        self.assertFalse(out.allowed, f"not policed: {out.reason}")
        self.assertEqual(out.run_id, run)


class TheMeaning(_Verdicts):
    def test_no_run_here(self):
        _d, out = self.cell()
        self.assertOff(out, "no run has state here")

    def test_one_run_another_session_owns(self):
        _d, out = self.cell(owned=["rA"])
        self.assertOff(out, "1 owned by another session")

    def test_two_runs_other_sessions_own(self):
        _d, out = self.cell(owned=["rA", "rB"])
        self.assertOff(out, "2 owned by other sessions: rA, rB")

    def test_two_unowned_runs(self):
        _d, out = self.cell(unowned=["rC", "rD"])
        self.assertOff(out, "2 unowned, none pinned")

    def test_one_unowned_run_polices(self):
        _d, out = self.cell(unowned=["rC"])
        self.assertPoliced(out, "rC")

    def test_another_sessions_run_never_makes_it_ambiguous(self):
        """Was AMBIGUOUS (gates OFF, 'pin one'): the other session's run is not a candidate."""
        _d, out = self.cell(owned=["rA"], unowned=["rC"])
        self.assertPoliced(out, "rC")

    def test_a_pin_polices_whatever_the_claims(self):
        d = _repo(owned=["rA"], unowned=["rC"])
        self.addCleanup(shutil.rmtree, d, True)
        with mock.patch.dict(os.environ, {"MOKATA_SESSION_ID": "rA"}):
            out = G.check_write(d, IMPL, session_id=ME)
        self.assertPoliced(out, "rA")

    def test_a_call_with_no_session_id_is_unchanged(self):
        d = _repo(owned=["rA"], unowned=["rC"])
        self.addCleanup(shutil.rmtree, d, True)
        out = G.check_write(d, IMPL)
        self.assertTrue(out.allowed)
        self.assertIn("refusing to guess", out.reason)


class AShippedRunNeverPolices(_Verdicts):
    """Round 1 (verifier M3): the unbound window's candidates are the resolver's — shipped runs
    retired — so a finished run nobody owns cannot block a hand edit against a dead run."""

    def test_another_sessions_live_run_and_an_old_shipped_unowned_run_is_off(self):
        """The verifier's probe. Before G1 this was OFF; G1 round 0 policed it by rOld."""
        _d, out = self.cell(owned=["rLive"], shipped=["rOld"])
        self.assertOff(out, "1 owned by another session: rLive", "1 shipped")
        self.assertNotIn("rOld", out.notice.split("(")[1].split(";")[0])

    def test_one_live_unowned_run_beside_a_shipped_one_polices(self):
        _d, out = self.cell(unowned=["rC"], shipped=["rOld"])
        self.assertPoliced(out, "rC")

    def test_one_live_unowned_run_beside_another_sessions_run_and_a_shipped_one_polices(self):
        _d, out = self.cell(owned=["rLive"], unowned=["rC"], shipped=["rOld"])
        self.assertPoliced(out, "rC")

    def test_two_live_unowned_runs_beside_a_shipped_one_is_the_one_meaning(self):
        _d, out = self.cell(unowned=["rC", "rD"], shipped=["rOld"])
        self.assertOff(out, "2 unowned, none pinned", "1 shipped")

    def test_only_shipped_runs_is_the_one_meaning(self):
        _d, out = self.cell(shipped=["rOld", "rOlder"])
        self.assertOff(out, "2 shipped")
        self.assertNotIn("no run has state here", out.notice)


if __name__ == "__main__":
    unittest.main()
