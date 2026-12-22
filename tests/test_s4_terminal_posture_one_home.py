"""0.0.31 S4 (c, §3d) — the terminal's posture has ONE home: `claims.TERM_1` (H2).

Business rules — what must be true for the person:
  * Every published place that tells the person how the embedded terminal is unlocked says the SAME
    sentence, word for word, and it is the sentence the code's numbers make: the passphrase once per
    window session, a re-lock after `TERMINAL_UNLOCK_IDLE_MIN` minutes without typing, terminals
    ended 45 seconds after the window stops polling, and the residual risk J13 words.
  * The page does not keep a second copy: `terminal.js` reads the sentence from `#term-pass-why`.
  * No shipped file still says the passphrase is asked "each time a terminal is opened" or "again
    after a reload" (the old, now false, posture).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import os
import re
import unittest

import _support  # noqa: F401  (puts src/ on the path)

from mokata import claims as C
from mokata.ide import server as S
from mokata.ide import pairing
from mokata.ide import terminal as TM

ROOT = _support.REPO


def _text(rel):
    with open(os.path.join(ROOT, *rel.split("/")), encoding="utf-8") as fh:
        return fh.read().replace("\r\n", "\n")


class OneHome(unittest.TestCase):

    def test_D1_every_home_carries_term_1_verbatim(self):
        homes = C.STATIC_HOMES["TERM-1"]
        self.assertEqual({"src/mokata/ide/static/index.html", "docs/security.md",
                          "docs/reference/cli.md", "docs/how-to/review-agent-work.md"}, set(homes))
        for rel in homes:
            self.assertIn(C.TERM_1, _text(rel), rel)
        self.assertEqual([], [p for p in C.check(ROOT) if p.block == "TERM-1"])

    def test_D1_the_sentence_is_made_from_the_code_numbers(self):
        self.assertIn(f"after {C.TERMINAL_UNLOCK_IDLE_MIN} minutes without typing", C.TERM_1)
        self.assertEqual(C.TERMINAL_UNLOCK_IDLE_MIN * 60, pairing.UNLOCK_IDLE_S)
        self.assertEqual(float(C.TERMINAL_REAP_S), TM.IDLE_SECS)
        self.assertIn(f"after {C.TERMINAL_REAP_S} seconds", C.TERM_1)
        for residual in ("an agent driving your browser", "another process running as you",
                         "a shell the gates do not see"):
            self.assertIn(residual, C.TERM_1)

    def test_D1_the_window_about_text_says_the_same_lock(self):
        run = C.IDE_CATEGORIES["run"]
        self.assertIn(f"locks after {C.TERMINAL_UNLOCK_IDLE_MIN} minutes without typing", run)
        self.assertIn(re.sub(r"`([^`]*)`", r"<code>\1</code>", run),
                      _text("src/mokata/ide/static/index.html"))

    def test_the_page_holds_no_second_copy(self):
        html = _text("src/mokata/ide/static/index.html")
        m = re.search(r'<p id="term-pass-why"[^>]*>(.*?)</p>', html, re.S)
        self.assertIsNotNone(m)
        self.assertEqual(C.TERM_1, m.group(1).strip())
        js = _text("src/mokata/ide/static/terminal.js")
        self.assertIn('"term-pass-why"', js)
        for frag in ("once per window session", "a shell the gates do not see",
                     "each time a terminal", "after a reload"):
            self.assertFalse(frag in js, frag)

    def test_no_shipped_file_says_the_old_posture(self):
        bad = re.compile(r"each time a terminal is opened|again after a reload|reload asks again|"
                         r"only the approval passphrase opens a terminal", re.I)
        hits = []
        for rel, ab in _support.iter_files(ROOT, _support.SHIPS):
            if not rel.endswith((".md", ".py", ".js", ".html", ".json", ".txt", ".tsv")):
                continue
            if rel in ("tests/test_s4_terminal_posture_one_home.py", "CHANGELOG.md",
                       "RELEASE_NOTES.md"):
                continue                                # this test, and dated history
            try:
                with open(ab, encoding="utf-8") as fh:
                    if bad.search(fh.read()):
                        hits.append(rel)
            except (OSError, UnicodeDecodeError):
                pass
        self.assertEqual([], hits)


if __name__ == "__main__":
    unittest.main()
