"""Stage 54b — always-visible pipeline-stage indicator (mode-badge UX).

A persistent "mode badge" — the feel of Claude Code's own "plan mode on" indicator — that
always shows which user-facing stage the run is in (brainstorm -> spec -> develop -> review
-> ship, active one highlighted), surfaced INSIDE Claude Code via mokata's own statusLine.

These tests assert:
  * `progress.build_stage_badge(surface)` highlights the stage derived from run-state and
    degrades to a minimal `mokata` with no run; it is deterministic + read-only;
  * the `mokata-hook statusline` subcommand prints the badge (honoring the stdin cwd +
    session_name), prints NOTHING when settings.ux.statusline=false, composes a pre-existing
    user statusline via `--wrap`, and ALWAYS exits 0 (even on garbage / EOF stdin);
  * `setup` wires mokata's statusLine default-on and merge-safe (a user's statusLine is
    preserved/composed, not clobbered); the toggle + `unsetup` remove/restore it.

Any test exercising the statusline command feeds an EOF/closed stdin so it never blocks (the
53b lesson).
"""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import _support  # noqa: F401  (puts src/ on the path)

from mokata import MOKATA_DIR, hook_cli, progress
from mokata import hook_statusline
from mokata import harness_setup
from mokata import harness_merge
from mokata.config import Surface
from mokata.govern import PipelineCheckpoint
from mokata.brainstorm import Approach, BrainstormSession, save_brainstorm_progress

PHASES = ("brainstorm", "analysis", "strawman", "pre_mortem", "probes",
          "completeness_gate", "emit")


def _repo(d, profile="standard"):
    from mokata.init import init_repo
    init_repo(root=d, profile=profile, assume_yes=True, out=lambda _: None)
    return Surface.load(d)


def _in_progress_brainstorm():
    s = BrainstormSession("slugify")
    s.ask("unicode or ascii-only?")
    s.answer("ascii-only")
    s.propose_approaches([
        Approach("regex", "strip via regex", pros=["tiny"], cons=["edge cases"]),
        Approach("library", "use a slug lib", pros=["robust"], cons=["a dependency"]),
    ])
    return s  # deliberately NOT approved — mid-stream


def _set_manifest_statusline(root, value):
    """Flip settings.ux.statusline directly in the committed manifest."""
    mpath = Path(root) / MOKATA_DIR / "manifest.json"
    data = json.loads(mpath.read_text(encoding="utf-8"))
    data.setdefault("settings", {}).setdefault("ux", {})["statusline"] = value
    mpath.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


# ====================================================================== build_stage_badge
class TestBuildStageBadge(unittest.TestCase):
    def test_no_run_degrades_to_minimal(self):
        with tempfile.TemporaryDirectory() as d:
            surface = _repo(d)
            self.assertEqual(progress.build_stage_badge(surface), "mokata")

    def test_brainstorm_in_progress_highlighted(self):
        with tempfile.TemporaryDirectory() as d:
            surface = _repo(d)
            save_brainstorm_progress(_in_progress_brainstorm(), surface.state)
            badge = progress.build_stage_badge(surface)
            self.assertIn("›brainstorm‹", badge)       # ›brainstorm‹
            self.assertNotIn("›spec‹", badge)
            self.assertTrue(badge.startswith("mokata"))

    def test_spec_stage_highlighted_with_counter(self):
        with tempfile.TemporaryDirectory() as d:
            surface = _repo(d)
            PipelineCheckpoint(surface.state, "run-a").mark_passed("brainstorm")
            badge = progress.build_stage_badge(surface)
            self.assertIn("›spec‹", badge)             # ›spec‹
            self.assertIn("1/7", badge)                          # phase counter

    def test_develop_highlighted_when_pipeline_complete(self):
        with tempfile.TemporaryDirectory() as d:
            surface = _repo(d)
            cp = PipelineCheckpoint(surface.state, "run-a")
            for p in PHASES:
                cp.mark_passed(p)
            badge = progress.build_stage_badge(surface)
            self.assertIn("›develop‹", badge)          # ›develop‹

    def test_session_name_hook(self):
        with tempfile.TemporaryDirectory() as d:
            surface = _repo(d)
            PipelineCheckpoint(surface.state, "run-a").mark_passed("brainstorm")
            badge = progress.build_stage_badge(surface, session_name="auth-refactor")
            self.assertIn("auth-refactor", badge)

    def test_ascii_mode(self):
        with tempfile.TemporaryDirectory() as d:
            surface = _repo(d)
            PipelineCheckpoint(surface.state, "run-a").mark_passed("brainstorm")
            badge = progress.build_stage_badge(surface, ascii_only=True)
            self.assertIn(">spec<", badge)
            self.assertNotIn("›", badge)

    def test_past_cells_show_done_glyph(self):
        # Stage 6a: once the pipeline has moved on, earlier cells must render DONE (✓),
        # not stay flat-and-indistinguishable from cells not yet reached.
        with tempfile.TemporaryDirectory() as d:
            surface = _repo(d)
            cp = PipelineCheckpoint(surface.state, "run-a")
            for p in PHASES:
                cp.mark_passed(p)                     # spec emitted -> active is develop
            badge = progress.build_stage_badge(surface)
            done = progress._GLYPHS[progress.DONE]
            cur = progress._GLYPHS[progress.CURRENT]
            pend = progress._GLYPHS[progress.PENDING]
            self.assertIn(f"{done}brainstorm", badge)     # past  -> done ✓
            self.assertIn(f"{done}spec", badge)           # past  -> done ✓
            self.assertIn(f"{cur}›develop‹", badge)       # active -> glyph AND emphasis
            self.assertIn(f"{pend}review", badge)         # future -> pending ○
            self.assertIn(f"{pend}ship", badge)           # future -> pending ○

    def test_fresh_run_shows_no_done_only_current_and_pending(self):
        # Stage 6a: a run still in brainstorm has nothing completed — no ✓ anywhere,
        # brainstorm current, every later cell pending.
        with tempfile.TemporaryDirectory() as d:
            surface = _repo(d)
            save_brainstorm_progress(_in_progress_brainstorm(), surface.state)
            badge = progress.build_stage_badge(surface)
            done = progress._GLYPHS[progress.DONE]
            cur = progress._GLYPHS[progress.CURRENT]
            pend = progress._GLYPHS[progress.PENDING]
            self.assertNotIn(done, badge)                 # nothing completed yet
            self.assertIn(f"{cur}›brainstorm‹", badge)    # active -> glyph AND emphasis
            self.assertIn(f"{pend}spec", badge)
            self.assertIn(f"{pend}develop", badge)
            self.assertIn(f"{pend}review", badge)
            self.assertIn(f"{pend}ship", badge)

    def test_past_and_future_glyphs_in_ascii_mode(self):
        with tempfile.TemporaryDirectory() as d:
            surface = _repo(d)
            cp = PipelineCheckpoint(surface.state, "run-a")
            for p in PHASES:
                cp.mark_passed(p)                     # active is develop
            badge = progress.build_stage_badge(surface, ascii_only=True)
            done = progress._ASCII_GLYPHS[progress.DONE]      # [x]
            cur = progress._ASCII_GLYPHS[progress.CURRENT]    # [>]
            pend = progress._ASCII_GLYPHS[progress.PENDING]   # [ ]
            self.assertIn(f"{done}brainstorm", badge)
            self.assertIn(f"{done}spec", badge)
            self.assertIn(f"{cur}>develop<", badge)           # glyph + ascii emphasis
            self.assertIn(f"{pend}review", badge)
            self.assertIn(f"{pend}ship", badge)
            self.assertNotIn("✓", badge)                      # no unicode leaked in
            self.assertNotIn("○", badge)

    def test_deterministic_and_read_only(self):
        with tempfile.TemporaryDirectory() as d:
            surface = _repo(d)
            PipelineCheckpoint(surface.state, "run-a").mark_passed("brainstorm")
            state_root = surface.state.root
            before = sorted(os.listdir(_support.fixture_root(state_root)))
            first = progress.build_stage_badge(surface)
            second = progress.build_stage_badge(surface)
            after = sorted(os.listdir(_support.fixture_root(state_root)))
            self.assertEqual(first, second)        # deterministic
            self.assertEqual(before, after)        # read-only — no new state written

    def test_broken_surface_never_raises(self):
        """⚠ PIN REVERSED, 0.0.18 lane F (doc 85 §7h — a pin can encode a false premise, and then
        it protects the defect).

        This asserted `== "mokata"`, which is what an UNREADABLE surface produced AND what a
        healthy session with no run produced. It was green, it was exercised, and what it graded
        was wrong: it made the §7g conflation the contract, so any future reader fixing the badge
        would have found a test telling them the merge was deliberate.

        The behaviour under test — never raise — was always right and still is. What changes is
        that "I could not read this surface" and "there is no run here" now answer differently,
        and this pin asserts the DIFFERENCE rather than the string that hid it."""
        class Boom:
            @property
            def state(self):
                raise RuntimeError("no state")

            @property
            def manifest(self):
                raise RuntimeError("no manifest")
        badge = progress.build_stage_badge(Boom())          # must degrade, never raise
        self.assertEqual(badge, progress.BADGE_UNRESOLVED)
        self.assertNotEqual(badge, progress.BADGE_NO_RUN,
                            "an absent answer must not wear the healthy one's representation")


# ===================================================================== statusline command
@contextlib.contextmanager
def _stdin(text):
    old = sys.stdin
    sys.stdin = io.StringIO(text)
    try:
        yield
    finally:
        sys.stdin = old


def _run_statusline(stdin_text, argv=None):
    out = io.StringIO()
    with _stdin(stdin_text), contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(io.StringIO()):
        rc = hook_statusline.statusline_main(argv or [])
    return rc, out.getvalue()


class TestStatuslineCommand(unittest.TestCase):
    def test_prints_badge_for_active_run(self):
        with tempfile.TemporaryDirectory() as d:
            surface = _repo(d)
            PipelineCheckpoint(surface.state, "run-a").mark_passed("brainstorm")
            payload = json.dumps({"workspace": {"current_dir": d}})
            rc, out = _run_statusline(payload)
            self.assertEqual(rc, 0)
            self.assertIn("mokata", out)
            self.assertIn("›spec‹", out)

    def test_honors_session_name_from_payload(self):
        with tempfile.TemporaryDirectory() as d:
            surface = _repo(d)
            PipelineCheckpoint(surface.state, "run-a").mark_passed("brainstorm")
            payload = json.dumps({"cwd": d, "session_name": "auth-refactor"})
            rc, out = _run_statusline(payload)
            self.assertEqual(rc, 0)
            self.assertIn("auth-refactor", out)

    def test_prints_nothing_when_disabled(self):
        with tempfile.TemporaryDirectory() as d:
            surface = _repo(d)
            PipelineCheckpoint(surface.state, "run-a").mark_passed("brainstorm")
            _set_manifest_statusline(d, False)
            rc, out = _run_statusline(json.dumps({"cwd": d}))
            self.assertEqual(rc, 0)
            self.assertEqual(out, "")

    def test_uninitialized_cwd_prints_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            rc, out = _run_statusline(json.dumps({"cwd": d}))
            self.assertEqual(rc, 0)
            self.assertEqual(out, "")

    def test_garbage_stdin_exits_zero(self):
        rc, _ = _run_statusline("this is not json at all")
        self.assertEqual(rc, 0)

    def test_eof_stdin_never_blocks(self):
        rc, _ = _run_statusline("")
        self.assertEqual(rc, 0)

    def test_composes_wrapped_user_statusline(self):
        with tempfile.TemporaryDirectory() as d:
            surface = _repo(d)
            PipelineCheckpoint(surface.state, "run-a").mark_passed("brainstorm")
            payload = json.dumps({"cwd": d})
            rc, out = _run_statusline(payload, ["--wrap", "printf 'USERLINE'"])
            self.assertEqual(rc, 0)
            self.assertIn("USERLINE", out)        # their statusline ran
            self.assertIn("mokata", out)          # and mokata's badge was appended

    def test_wrapped_user_line_survives_mokata_disabled(self):
        # turning mokata's badge OFF must NOT break the user's own statusline
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            _set_manifest_statusline(d, False)
            rc, out = _run_statusline(json.dumps({"cwd": d}), ["--wrap", "printf 'USERLINE'"])
            self.assertEqual(rc, 0)
            self.assertIn("USERLINE", out)
            self.assertNotIn("›", out)       # no mokata badge segment

    def test_dispatch_via_main(self):
        with _stdin(""), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(hook_cli.main(["statusline"]), 0)


class TestStatuslineNoPayloadDefault(unittest.TestCase):
    """0.0.29 D5 `W5-STATUSLINE-NO-PAYLOAD-DEFAULT-UNGRADED`: with no usable payload the badge is
    for the PROCESS cwd (`hook_statusline._cwd_and_session_name`). Every row above names its cwd in the
    payload, so the default — and the empty / `{}` / garbage payloads — were graded for the badge by
    nothing. FIRING CONTROL: the default replaced by a fixed path (no badge in these rows)."""

    def _cwd(self, d):
        """chdir into `d` for this test. The chdir-back cleanup is registered AFTER the tempdir's
        removal, so it RUNS FIRST (cleanups are LIFO): Windows cannot delete the process cwd."""
        old = os.getcwd()
        os.chdir(d)
        self.addCleanup(os.chdir, old)

    def _tmp(self):
        d = tempfile.mkdtemp(prefix="mk-54b-cwd-")
        self.addCleanup(shutil.rmtree, d, True)
        return os.path.realpath(d)

    def _active_repo(self):
        d = self._tmp()
        surface = _repo(d)
        PipelineCheckpoint(surface.state, "run-a").mark_passed("brainstorm")
        return d

    def test_no_usable_payload_shows_the_badge_for_the_process_cwd(self):
        self._cwd(self._active_repo())
        for label, stdin in (("empty stdin", ""), ("{}", "{}"), ("non-JSON", "this is not json")):
            with self.subTest(label):
                rc, out = _run_statusline(stdin)
                self.assertEqual(rc, 0)
                self.assertIn("mokata", out)
                self.assertIn("›spec‹", out)

    def test_an_uninitialised_process_cwd_prints_nothing(self):
        self._cwd(self._tmp())
        rc, out = _run_statusline("")
        self.assertEqual((rc, out), (0, ""))

    def test_a_payload_cwd_wins_over_the_process_cwd(self):
        self._cwd(self._active_repo())                 # the process sits in an active repo ...
        elsewhere = self._tmp()                        # ... the payload names an uninitialised one
        rc, out = _run_statusline(json.dumps({"cwd": elsewhere}))
        self.assertEqual((rc, out), (0, ""), "the process cwd was used although the payload named one")


# ======================================================================== setup wiring
def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


class TestSetupWiring(unittest.TestCase):
    def test_merge_statusline_default_on(self):
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "settings.json"
            harness_merge._merge_statusline(sp)
            data = _read_json(sp)
            cmd = data["statusLine"]["command"]
            self.assertIn("mokata-hook", cmd)
            self.assertIn("statusline", cmd)
            self.assertEqual(data["statusLine"]["type"], "command")

    def test_merge_safe_preserves_user_statusline(self):
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "settings.json"
            sp.write_text(json.dumps(
                {"statusLine": {"type": "command", "command": "my-custom-line"}}),
                encoding="utf-8")
            harness_merge._merge_statusline(sp)
            data = _read_json(sp)
            cmd = data["statusLine"]["command"]
            self.assertIn("mokata-hook", cmd)
            self.assertIn("--wrap", cmd)
            self.assertIn("my-custom-line", cmd)            # composes the user's command
            # original preserved verbatim for a clean restore
            self.assertEqual(
                data["statusLine"][harness_setup._WRAPPED_KEY]["command"], "my-custom-line")

    def test_idempotent_resetup_keeps_single_wrap(self):
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "settings.json"
            sp.write_text(json.dumps(
                {"statusLine": {"type": "command", "command": "my-custom-line"}}),
                encoding="utf-8")
            harness_merge._merge_statusline(sp)
            harness_merge._merge_statusline(sp)          # run twice
            data = _read_json(sp)
            wrapped = data["statusLine"][harness_setup._WRAPPED_KEY]
            self.assertEqual(wrapped["command"], "my-custom-line")   # not double-wrapped
            self.assertNotIn(harness_setup._WRAPPED_KEY, json.dumps(wrapped))

    def test_apply_setup_wires_statusline(self):
        with tempfile.TemporaryDirectory() as d:
            from mokata.harness_apply import setup_harness
            setup_harness("claude", root=d, scope="project",
                          assume_yes=True, out=lambda _: None)
            data = _read_json(Path(d) / ".claude" / "settings.json")
            self.assertIn("statusLine", data)
            self.assertIn("mokata-hook", data["statusLine"]["command"])

    def test_unsetup_restores_user_statusline(self):
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / ".claude" / "settings.json"
            sp.parent.mkdir(parents=True)
            sp.write_text(json.dumps(
                {"statusLine": {"type": "command", "command": "my-custom-line"}}),
                encoding="utf-8")
            from mokata.harness_apply import setup_harness, unsetup_harness
            setup_harness("claude", root=d, scope="project",
                          assume_yes=True, out=lambda _: None)
            self.assertIn("mokata-hook", _read_json(sp)["statusLine"]["command"])
            unsetup_harness("claude", root=d, scope="project",
                            assume_yes=True, out=lambda _: None)
            restored = _read_json(sp)["statusLine"]
            self.assertEqual(restored, {"type": "command", "command": "my-custom-line"})

    def test_unsetup_removes_pure_mokata_statusline(self):
        with tempfile.TemporaryDirectory() as d:
            from mokata.harness_apply import setup_harness, unsetup_harness
            setup_harness("claude", root=d, scope="project",
                          assume_yes=True, out=lambda _: None)
            sp = Path(d) / ".claude" / "settings.json"
            self.assertIn("statusLine", _read_json(sp))
            unsetup_harness("claude", root=d, scope="project",
                            assume_yes=True, out=lambda _: None)
            # Byte-clean reversal (bug 5b): the file held nothing but mokata's entries, so
            # unsetup deletes it rather than leaving an empty `{}` husk — mokata's statusLine
            # is gone a fortiori.
            self.assertFalse(sp.exists())

    def test_setup_respects_disabled_setting(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d)                              # pre-init so setup won't re-init
            _set_manifest_statusline(d, False)
            from mokata.harness_apply import setup_harness
            setup_harness("claude", root=d, scope="project",
                          assume_yes=True, out=lambda _: None)
            data = _read_json(Path(d) / ".claude" / "settings.json")
            self.assertNotIn("statusLine", data)   # opt-out honored


if __name__ == "__main__":
    unittest.main()
