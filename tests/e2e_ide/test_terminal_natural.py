"""IDE e2e — the natural terminal and its lock (0.0.31 S4 part c; J3 + J13), driven the way a person
meets it: the chord, the passphrase once, a second tab with no passphrase, a reload, links, scroll,
copy and paste, the "Terminal unlocked" control in the top bar, Lock by keyboard, and the re-lock
after 10 minutes without typing.

The server is the real `mokata.ide.server` with the terminal ON (`terminal=True`, the bar `mokata
ide` sets at a TTY), its passphrase in a TEMP config home (never the person's real one), its shell
`/bin/sh`. The 10 minutes are not waited for: the server's `Pairing.clock` reads a skew file this
flow writes, so "10 minutes later" is an event the flow causes, never a sleep.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import json
import os
import queue
import re
import subprocess
import sys
import threading
import unittest

import _harness as H

PASS = "amber lantern quietly folds"
POSIX = os.name != "nt"

_CHILD = r'''
import sys, time
src, repo, port, home, skew = sys.argv[1:6]
sys.path.insert(0, src)
from mokata import human_acts
human_acts._config_home = lambda: home
from mokata.ide import server as S
from mokata.ide import pairing, serving
_init = pairing.Pairing.__init__
def _skewed(self, clock=None):
    def now():
        try:
            with open(skew) as fh:
                return time.time() + float(fh.read().strip() or 0)
        except (OSError, ValueError):
            return time.time()
    _init(self, clock=now)
pairing.Pairing.__init__ = _skewed
sys.exit(serving.serve(repo, int(port), idle_secs=None, terminal=True, say=True))
'''

_SET = r'''
import sys
sys.path.insert(0, sys.argv[1])
from mokata import human_acts
human_acts._config_home = lambda: sys.argv[2]
human_acts.set_passphrase(sys.argv[3])
'''


def _paths(repo):
    base = os.path.dirname(repo)
    return os.path.join(base, "cfgroot", "cfg"), os.path.join(base, "skew")


def build(base):
    repo = H.make_repo("shop", base)
    home, skew = _paths(repo)
    os.makedirs(os.path.dirname(home), mode=0o700)
    with open(skew, "w", encoding="utf-8") as fh:
        fh.write("0")
    subprocess.run([sys.executable, "-c", _SET, H.SRC, home, PASS], check=True, env=H._env(),
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return repo


_IDE_SERVER = H.IdeServer


def _terminal_server(repo):
    """`H.IdeServer`'s shape (base, link, stop, lines) around the terminal-on server child."""
    home, skew = _paths(repo)
    srv = _IDE_SERVER.__new__(_IDE_SERVER)
    srv.repo = repo
    srv.port = H._free_port()
    env = dict(H._env(), SHELL="/bin/sh")
    srv.proc = subprocess.Popen([sys.executable, "-c", _CHILD, H.SRC, repo, str(srv.port), home, skew],
                                cwd=repo, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    srv.lines = []
    srv._q = queue.Queue()
    srv._pumper = threading.Thread(target=srv._pump, daemon=True)
    srv._pumper.start()
    srv.url = srv._await_url()
    return srv


@unittest.skipUnless(POSIX, "the stdlib pty backend; Windows ConPTY runs on the mirror's Windows leg")
class TerminalFeelsNatural(H.IdeFlow):
    FIXTURE = staticmethod(build)
    EXPECTED_HTTP = (403,)          # the door's "locked — type your passphrase" answers

    @classmethod
    def setUpClass(cls):
        H.IdeServer = _terminal_server
        try:
            super().setUpClass()
        finally:
            H.IdeServer = _IDE_SERVER
        if not cls.no_browser:
            cls.skew = _paths(cls.repo)[1]

    # ---- helpers ----
    def screen_has(self, needle, what):
        self.until("document.getElementById('term-screen').textContent.includes(%s)" % json.dumps(needle), what)

    def type_line(self, text):
        self.page.focus("#term-screen")
        self.page.keyboard.type(text)
        self.press("Enter")

    def unlock_with_passphrase(self):
        p = self.page
        p.wait_for_selector("#term-pass:not([hidden]) input[type=password]")
        p.fill("#term-pass input[type=password]", PASS)
        self.press("Enter")
        try:
            p.wait_for_selector("#term-pass", state="hidden")
        except Exception:                                   # noqa: BLE001 — name what the panel said
            self.fail("the unlock did not finish; the panel says: %r" % p.text_content("#term-pass"))

    def tabs(self):
        return self.page.evaluate("document.querySelectorAll('#term-tabs [role=tab]').length")

    # ---- the flow ----
    def test_01_the_chord_opens_it_with_focus_inside_and_again_gives_focus_back(self):
        p = self.page
        self.until("!!(window.MK && MK.termCaps)", "the terminal script")
        caps = p.evaluate("() => MK.api('/api/term/caps')")
        self.assertTrue(caps["available"], caps)
        self.assertIs(False, caps["unlocked"])
        self.assertTrue(p.is_hidden("#term-unlocked"), "the indicator shows before any unlock")
        p.focus("#qo-open")
        self.press("Control+Backquote")
        p.wait_for_selector("#term-drawer:not([hidden])")
        self.until("document.getElementById('term-drawer').contains(document.activeElement)", "focus in the terminal")
        self.press("Control+Backquote")
        p.wait_for_selector("#term-drawer", state="hidden")
        self.assertEqual("qo-open", p.evaluate("document.activeElement.id"), "focus did not come back")

    def test_01b_with_nothing_to_go_back_to_the_key_still_leaves_and_never_to_body(self):
        # H5b (AX-1): the terminal is reached with no element focused before it (the page's <body>); its one
        # leave key, said beside it, still takes focus out — to a control a person can see, never <body>.
        p = self.page
        p.evaluate("() => document.activeElement && document.activeElement.blur()")
        self.press("Control+Backquote")
        p.wait_for_selector("#term-drawer:not([hidden])")
        self.assertTrue(p.is_visible("#term-leave"), "the leave key is not said beside the terminal")
        self.assertEqual("term-leave", p.get_attribute("#term-screen", "aria-describedby"))
        self.until("document.getElementById('term-drawer').contains(document.activeElement)", "focus in the terminal")
        self.press("Control+Backquote")
        p.wait_for_selector("#term-drawer", state="hidden")
        got = p.evaluate("document.activeElement === document.body ? 'body' : document.activeElement.id")
        self.assertIn(got, ("term-toggle", "tab-review", "tab-sessions", "tab-navigate"), got)

    def test_02_the_passphrase_once_unlocks_and_the_top_bar_says_so(self):
        p = self.page
        self.press("Control+Backquote")
        p.click("#term-shell")
        self.unlock_with_passphrase()
        why = p.text_content("#term-pass-why")
        self.assertIn("once per window session", why)
        self.until("!document.getElementById('term-unlocked').hidden", "the unlocked control")
        # H5a (RD-3): the control's NAME is its action in <= 3 words; the "until when" is its tooltip
        self.assertEqual("Lock terminal", p.get_attribute("#term-unlocked", "aria-label"))
        tip = p.get_attribute("#term-unlocked", "title")
        self.assertTrue(re.match(r"^Terminal unlocked until \d\d:\d\d\. Lock it now$", tip), tip)
        self.assertIn("Terminal unlocked", p.text_content("#term-unlocked"))
        self.assertEqual(1, self.tabs())
        self.assertNotIn("mokata_ide_unlock_", p.evaluate("document.cookie"), "the unlock is readable by script")
        # J3: the control shows while the terminal is unlocked — with the drawer CLOSED too (it is
        # the top bar's, not the drawer's): close it, let the page hear the server again, look.
        self.until("document.getElementById('term-drawer').contains(document.activeElement)", "focus in the terminal")
        self.press("Control+Backquote")
        p.wait_for_selector("#term-drawer", state="hidden")
        p.evaluate("() => MK.termCaps()")
        self.assertTrue(p.is_visible("#term-unlocked"), "the unlocked control hid with the drawer")
        self.press("Control+Backquote")
        p.wait_for_selector("#term-drawer:not([hidden])")

    def test_03_the_shell_starts_in_the_repository_root(self):
        self.type_line("pwd")
        self.screen_has(os.path.basename(self.repo), "pwd to name the repository")

    def test_04_more_tabs_need_no_passphrase_and_a_fifth_is_refused_by_name(self):
        p = self.page
        for n in (2, 3, 4):
            p.click("#term-shell")
            self.until("document.querySelectorAll('#term-tabs [role=tab]').length === %d" % n, "tab %d" % n)
            self.assertTrue(p.is_hidden("#term-pass"), "a second open asked for the passphrase")
        p.click("#term-shell")
        self.text_until("#term-state", "4 terminals are open", "the fifth refused by name")
        self.assertEqual(4, self.tabs())
        for n in (4, 3, 2):                                   # back to one, by Close
            p.click("#term-tab-%d" % n)
            p.click("#term-close")
            self.until("document.querySelectorAll('#term-tabs [role=tab]').length === %d" % (n - 1), "tab %d closed" % n)
        p.click("#term-tab-1")

    def test_05_the_tab_strip_moves_by_arrow_keys(self):
        p = self.page
        p.click("#term-shell")
        self.until("document.querySelectorAll('#term-tabs [role=tab]').length === 2", "a second tab")
        p.focus("#term-tab-2")
        self.press("ArrowLeft")
        self.until("document.getElementById('term-tab-1').getAttribute('aria-selected') === 'true'", "tab 1 by arrow")
        p.click("#term-tab-2")
        p.click("#term-close")
        self.until("document.querySelectorAll('#term-tabs [role=tab]').length === 1", "back to one tab")

    def test_06_a_reload_reattaches_without_the_passphrase_and_keeps_the_history(self):
        p = self.page
        self.type_line("echo before-reload-$((6*7))")
        self.screen_has("before-reload-42", "the marker")
        p.reload()
        self.until("!!(window.MK && MK.termCaps)", "the page after the reload")
        self.screen_has("before-reload-42", "the re-attached terminal's history")
        self.assertTrue(p.is_hidden("#term-pass"), "the reload asked for the passphrase")
        self.assertEqual(1, self.tabs())
        self.until("!document.getElementById('term-unlocked').hidden", "the unlocked control after the reload")

    def test_07_reading_back_is_not_pulled_to_the_bottom(self):
        p = self.page
        self.type_line("i=0; while [ $i -lt 300 ]; do echo line-$i; i=$((i+1)); done")
        self.screen_has("line-299", "300 lines")
        p.evaluate("(() => { const b = document.getElementById('term-screen'); b.scrollTop = 0; })()")
        self.type_line("echo after-scroll")
        self.screen_has("after-scroll", "new output")
        self.assertEqual(0, p.evaluate("document.getElementById('term-screen').scrollTop"),
                         "new output pulled the reader to the bottom")
        p.evaluate("(() => { const b = document.getElementById('term-screen'); b.scrollTop = b.scrollHeight; })()")

    def test_08_links_open_safely_and_other_schemes_stay_text(self):
        p = self.page
        self.type_line(r"printf 'LINKS: \033]8;;https://example.org/a\033\\osc-link\033]8;;\033\\ "
                       r"\033]8;;javascript:alert(1)\033\\js-link\033]8;;\033\\ see https://example.org/b\n'")
        self.until("[...document.querySelectorAll('#term-screen .trow')].some((r) => r.textContent.startsWith('LINKS: '))",
                   "the links line")
        got = p.evaluate("""(() => {
          // the OUTPUT line only (the echoed command line carries the same words as plain text)
          const row = [...document.querySelectorAll('#term-screen .trow')].find((r) => r.textContent.startsWith('LINKS: '));
          const as = [...row.querySelectorAll('a')];
          const find = (t) => as.find((a) => a.textContent.includes(t));
          const o = find('osc-link'), b = find('example.org/b'), j = find('js-link');
          return { osc: o && [o.getAttribute('href'), o.target, o.rel],
                   bare: b && [b.getAttribute('href'), b.target, b.rel], js: !!j };
        })()""")
        self.assertEqual(["https://example.org/a", "_blank", "noopener noreferrer"], got["osc"])
        self.assertEqual(["https://example.org/b", "_blank", "noopener noreferrer"], got["bare"])
        self.assertFalse(got["js"], "a javascript: link became an anchor")

    def test_09_ctrl_shift_v_pastes_and_ctrl_shift_c_copies(self):
        p = self.page
        H.grant_clipboard(p, self.server.base)
        p.evaluate("navigator.clipboard.writeText('echo pasted-$((2+3))')")
        p.focus("#term-screen")
        self.press("Control+Shift+V")
        self.press("Enter")
        self.screen_has("pasted-5", "the pasted line ran")
        p.evaluate("""(() => {
          const row = [...document.querySelectorAll('#term-screen .trow')].find((r) => r.textContent.trim() === 'pasted-5');
          const r = document.createRange(); r.selectNodeContents(row);
          const s = window.getSelection(); s.removeAllRanges(); s.addRange(r);
        })()""")
        p.focus("#term-screen")
        self.press("Control+Shift+C")
        self.until("navigator.clipboard.readText().then((t) => t.trim() === 'pasted-5')", "the selection copied")

    def test_10_lock_by_keyboard_hides_the_control_and_typing_asks_again(self):
        p = self.page
        p.focus("#term-unlocked")
        self.press("Enter")
        p.wait_for_selector("#term-unlocked", state="hidden")
        self.text_until("#term-lock-status", "Terminal locked", "the lock said once")
        self.type_line("echo while-locked")
        p.wait_for_selector("#term-pass:not([hidden]) input[type=password]")
        self.assertIn("locked", p.text_content("#term-pass-note"))
        self.unlock_with_passphrase()
        self.until("!document.getElementById('term-unlocked').hidden", "unlocked again")
        self.type_line("echo after-unlock")
        self.screen_has("after-unlock", "the same tab types again")
        self.assertNotIn("while-locked\r\n", p.text_content("#term-screen").replace("echo while-locked", ""))

    def test_11_ten_minutes_without_typing_relock_on_the_server_and_the_page_says_so(self):
        p = self.page
        with open(self.skew, "w", encoding="utf-8") as fh:
            fh.write("601")                                   # the server's clock: 10 min later
        p.evaluate("() => MK.termCaps()")                     # what the page's own timer would do
        p.wait_for_selector("#term-unlocked", state="hidden")
        self.text_until("#term-lock-status", "Terminal locked after 10 minutes without typing",
                        "the re-lock announced")
        self.assertTrue(p.evaluate("() => MK.api('/api/term/caps').then((c) => c.unlocked === false)"))
        with open(self.skew, "w", encoding="utf-8") as fh:
            fh.write("0")

    def test_12_the_unlocked_control_reads_in_every_theme(self):
        """Text >= 4.5:1 and the border >= 3:1 against the top bar, in all four themes."""
        p = self.page
        self.type_line("echo relock-check")                   # locked by step 11: the prompt
        p.wait_for_selector("#term-pass:not([hidden]) input[type=password]")
        self.unlock_with_passphrase()
        self.until("!document.getElementById('term-unlocked').hidden", "unlocked")
        got = p.evaluate("""(() => {
          const lum = (c) => { const m = c.match(/[\\d.]+/g).map(Number).slice(0, 3).map((v) => {
            v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); });
            return 0.2126 * m[0] + 0.7152 * m[1] + 0.0722 * m[2]; };
          const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
          const b = document.getElementById('term-unlocked');
          const top = getComputedStyle(document.querySelector('header.top')).backgroundColor;
          const was = document.documentElement.dataset.theme;
          const out = {};
          const names = [...document.styleSheets].flatMap((s) => { try { return [...s.cssRules]; } catch (_) { return []; } })
            .map((r) => (r.selectorText || '').match(/data-theme="([a-z-]+)"/)).filter(Boolean).map((m) => m[1]);
          for (const t of [...new Set(names)]) {
            document.documentElement.dataset.theme = t;
            const cs = getComputedStyle(b);
            out[t] = [ratio(cs.color, cs.backgroundColor), ratio(cs.borderTopColor, getComputedStyle(document.querySelector('header.top')).backgroundColor), parseFloat(cs.height)];
          }
          document.documentElement.dataset.theme = was;
          return out;
        })()""")
        self.assertGreaterEqual(len(got), 4, got)
        for theme, (text, border, height) in got.items():
            self.assertGreaterEqual(text, 4.5, theme)
            self.assertGreaterEqual(border, 3.0, theme)
            self.assertGreaterEqual(height, 24, theme)

    def test_13_the_splitter_resizes_by_keys(self):
        p = self.page
        p.focus("#term-split")
        h0 = p.evaluate("document.getElementById('term-drawer').getBoundingClientRect().height")
        self.press("ArrowUp")
        self.until("document.getElementById('term-drawer').getBoundingClientRect().height > %f" % h0, "taller")
        self.assertEqual("separator", p.get_attribute("#term-split", "role"))
        self.assertTrue(p.get_attribute("#term-split", "aria-valuenow"))
        self.press("ArrowDown")


if __name__ == "__main__":
    unittest.main()
