"""0.0.30 W5 F2 (T2): the install checks read setup's ONE wiring verdict, never free text.

`install-e2e.yml` (9 legs) and `scripts/plugin_route_smoke.py` graded `mokata setup` by grepping ALL
of its output for "✗ ". Since lane D setup ends with the tour, whose gate demo prints
"✗ write-secret blocked" - so every leg went red with every wiring row green. The CLASS: a check that
grades a command by a substring of output that other sections also write. The control:

  * setup prints ONE fixed final line, `mokata-setup-wiring: ok|incomplete`, produced from the wiring
    rows (the mode's dependency table) alone - `adoption_modes.render_wiring_verdict`;
  * both checks read only that line (`adoption_modes.parse_wiring_verdict` is the one parser; the
    workflow and the shipped script carry the same prefix, pinned equal here);
  * a sweep: no workflow or install check greps the free text for a glyph.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

import _code_lines as CL
import _support  # noqa: F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from mokata import adoption_modes as AM  # noqa: E402
from mokata.cli_commands import setup as S  # noqa: E402

DEMO = ("mokata · tour — on this repository (read-only; nothing is written)\n\n"
        "3) A gate catch:\n    ✗ write-secret blocked — an AWS key in a write\n")


def _outcome(*, ok=True, notes=(), install_line=""):
    rows = [AM.DepRow(key="embeddings", label="semantic memory model", status=AM.ACTIVE),
            AM.DepRow(key="code-graph", label="code-review-graph (structural)",
                      status=AM.ACTIVE if ok else AM.MISSING,
                      cause="" if ok else "package not installed")]
    return AM.ModeWiringResult(mode="full", rows=rows, notes=list(notes), install_line=install_line)


def _finish(outcome, tour=DEMO):
    d = tempfile.mkdtemp(prefix="mk-w5f2-")
    args = argparse.Namespace(path=d, plugin=False)
    buf = io.StringIO()
    with mock.patch("mokata.tour.build_tour", return_value=tour), \
            mock.patch("mokata.plugin_runtime.on_plugin_route", return_value=False), \
            contextlib.redirect_stdout(buf):
        S._finish_first_run(args, "full", outcome)
    return buf.getvalue()


class TheVerdictLine(unittest.TestCase):
    def test_complete_wiring_says_ok(self):
        self.assertEqual("mokata-setup-wiring: ok", AM.render_wiring_verdict(_outcome()))

    def test_a_row_not_active_says_incomplete(self):
        self.assertEqual("mokata-setup-wiring: incomplete",
                         AM.render_wiring_verdict(_outcome(ok=False)))

    def test_a_note_says_incomplete(self):
        self.assertEqual("mokata-setup-wiring: incomplete",
                         AM.render_wiring_verdict(_outcome(notes=["the model fetch was blocked"])))

    def test_the_parser_reads_the_last_verdict_line_only(self):
        self.assertEqual("ok", AM.parse_wiring_verdict("x\nmokata-setup-wiring: ok\n"))
        self.assertEqual("incomplete", AM.parse_wiring_verdict("mokata-setup-wiring: ok\n"
                                                              "mokata-setup-wiring: incomplete"))
        self.assertIsNone(AM.parse_wiring_verdict("✗ nothing here\n"))
        self.assertIsNone(AM.parse_wiring_verdict("  echo mokata-setup-wiring: ok  (indented, quoted)"))
        self.assertIsNone(AM.parse_wiring_verdict("mokata-setup-wiring: okay-ish"))


class SetupPrintsItLast(unittest.TestCase):
    def test_a_demo_cross_cannot_flip_the_verdict(self):
        out = _finish(_outcome())
        self.assertIn("✗ write-secret blocked", out, "the fixture must carry the tour's demo ✗")
        self.assertEqual("ok", AM.parse_wiring_verdict(out))
        self.assertEqual("mokata-setup-wiring: ok", out.strip().splitlines()[-1])

    def test_a_real_wiring_cross_does_flip_it(self):
        out = _finish(_outcome(ok=False, install_line="uv tool install 'mokata[full]'"))
        self.assertEqual("incomplete", AM.parse_wiring_verdict(out))
        self.assertEqual("mokata-setup-wiring: incomplete", out.strip().splitlines()[-1])

    def test_partially_wired_banner_means_incomplete(self):
        out = _finish(_outcome(ok=False))
        self.assertIn("PARTIALLY wired", out)
        self.assertEqual("incomplete", AM.parse_wiring_verdict(out))

    def test_the_tour_itself_never_writes_the_verdict_prefix(self):
        from mokata.tour import build_tour
        d = tempfile.mkdtemp(prefix="mk-w5f2-tour-")
        self.assertNotIn(AM.WIRING_VERDICT_PREFIX, build_tour(d))


class TheChecksReadIt(unittest.TestCase):
    def setUp(self):
        import plugin_route_smoke as P
        self.P = P

    def test_smoke_passes_on_ok_even_with_the_demo_cross(self):
        self.assertIsNone(self.P.wiring_failure(0, DEMO + "mokata-setup-wiring: ok\n"))

    def test_smoke_fails_on_incomplete(self):
        self.assertIsNotNone(self.P.wiring_failure(0, DEMO + "mokata-setup-wiring: incomplete\n"))

    def test_smoke_fails_when_the_verdict_is_missing(self):
        self.assertIsNotNone(self.P.wiring_failure(0, DEMO))

    def test_smoke_fails_on_a_nonzero_exit_whatever_the_verdict(self):
        self.assertIsNotNone(self.P.wiring_failure(1, "mokata-setup-wiring: ok\n"))

    def test_the_prefix_is_one_string_everywhere(self):
        self.assertEqual(AM.WIRING_VERDICT_PREFIX, self.P.WIRING_VERDICT_PREFIX)
        with open(os.path.join(ROOT, ".github", "workflows", "install-e2e.yml"), encoding="utf-8") as fh:
            wf = fh.read()
        self.assertIn(AM.WIRING_VERDICT_PREFIX + " ok", wf)

    def test_the_workflow_does_not_grep_the_free_text_for_a_glyph(self):
        with open(os.path.join(ROOT, ".github", "workflows", "install-e2e.yml"), encoding="utf-8") as fh:
            wf = fh.read()
        for no, line in CL.code_lines(wf):
            self.assertNotRegex(line, r"grep.*(✗|PARTIALLY wired)", f"install-e2e.yml:{no}")


class SweepNoGlyphGrades(unittest.TestCase):
    """The class: nothing that GRADES a command's output tests it for a glyph or a banner."""

    def test_no_workflow_or_install_check_greps_output_for_a_glyph(self):
        # SHIPS: every workflow, an uncommitted one included
        files = [os.path.join(ROOT, ".github", "workflows", n)
                 for n in _support.listdir(os.path.join(ROOT, ".github", "workflows"), _support.SHIPS)]
        files += [os.path.join(ROOT, "scripts", n) for n in ("plugin_route_smoke.py", "first_run_check.py")]
        bad = []
        for f in files:
            with open(f, encoding="utf-8") as fh:
                for no, line in CL.code_lines(fh.read()):
                    code = line.strip()
                    if re.search(r"""(grep[^|]*|\bin\s+out|\bin\s+text)[^\n]*["'](✗|PARTIALLY wired)""", code) \
                            or re.search(r"""["'](✗ ?|PARTIALLY wired)["']\s+in\s+""", code):
                        bad.append(f"{os.path.relpath(f, ROOT)}:{no}: {code[:100]}")
        self.assertEqual([], bad)


if __name__ == "__main__":
    unittest.main()
