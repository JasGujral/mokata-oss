"""IDE e2e — the workspace (0.0.32 H5c; doc 114 IDE-13–16, RD-8, RD-9, REL-6), driven the way a person meets it:
a split dragged AND moved by keyboard, its size still there after a reload (kept per workspace on the server), the
layouts (Claude below, beside, alone, closed) by Alt+L, focus to the other group by Alt+O, a change read as the whole
file with its changes inline and Next/Previous change, a plain `.md` opening rendered, "what's new" shown once and
gone for good when dismissed, and git-ignored paths hidden from the file tree until "ignored" is ticked.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import unittest

import _harness as H

BUILD = "[...document.querySelectorAll('#tree .tree-row.dir')].some((b) => b.title === 'build')"
LONG = "".join("line %d of the long file\n" % n for n in range(1, 81))


def build(base):
    repo = H.make_repo("shop", base)
    H._write(repo, "shop/long.py", LONG)
    H._write(repo, "docs/notes.md", "# Notes\n\nA plain note, not a spec.\n\n- one\n- two\n")
    H._write(repo, ".gitignore", "build/\n", mode="a")
    H._git(repo, "add", "shop/long.py", "docs/notes.md", ".gitignore")
    H._git(repo, "commit", "-q", "-m", "long file")
    # two changes far apart: the whole file between them is context the Full file view reads
    H._write(repo, "shop/long.py", LONG.replace("line 10 of", "LINE TEN of").replace("line 70 of", "LINE SEVENTY of"))
    H._write(repo, "build/out.txt", "a build product\n")
    return repo


class Workspace(H.IdeFlow):
    FIXTURE = staticmethod(build)

    # ------------------------------------------------------------------ helpers
    def ready(self):
        self.until("document.readyState === 'complete' && document.body.dataset.wsReady === '1'"
                   " && !!document.getElementById('ws-split-left')", "the workspace to load its layout")

    def width(self, sel):
        return self.page.evaluate("Math.round(document.querySelector(%r).getBoundingClientRect().width)" % sel)

    def post_open(self, path, line):
        """What `ide_open` does: POST /api/open with the server's control token (never the page)."""
        import json
        import urllib.request
        req = urllib.request.Request(self.server.base + "/api/open", method="POST",
                                     data=json.dumps({"path": path, "line": line}).encode("utf-8"),
                                     headers={"Content-Type": "application/json",
                                              "X-Mokata-Token": self.server.control})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))

    def saved(self):
        return self.page.evaluate("MK.api('/api/layout')")

    # ------------------------------------------------------------------ steps
    def test_01_every_split_is_a_named_separator(self):
        p = self.page
        self.ready()
        got = p.evaluate("""[...document.querySelectorAll('[role=separator]')].map((h) =>
            [h.id, h.getAttribute('aria-label'), h.tabIndex, h.hasAttribute('aria-valuenow')])""")
        ids = {g[0]: g for g in got}
        for hid in ("ws-split-left", "ws-split-insp", "ws-split-claude", "term-split"):
            self.assertIn(hid, ids, got)
            self.assertTrue(ids[hid][1], hid)
            self.assertEqual(0, ids[hid][2], hid)

    def test_02_the_side_panel_resizes_by_keyboard(self):
        p = self.page
        self.ready()
        before = self.width("#left")
        p.focus("#ws-split-left")
        for _ in range(3):
            self.press("ArrowRight")
        self.until("Math.round(document.getElementById('left').getBoundingClientRect().width) >= %d" % (before + 60),
                   "the side panel to grow by three steps")
        now = int(p.get_attribute("#ws-split-left", "aria-valuenow"))
        self.assertEqual(now, self.width("#left"))
        self.until("(async () => ((await MK.api('/api/layout')).sizes || {}).left === %d)()" % now,
                   "the size to be kept for this workspace")

    def test_03_the_inspector_resizes_by_drag(self):
        p = self.page
        self.ready()
        before = self.width("#inspector")
        box = p.locator("#ws-split-insp").bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        p.mouse.move(x, y)
        p.mouse.down()
        p.mouse.move(x - 40, y, steps=4)
        p.mouse.move(x - 80, y, steps=4)
        p.mouse.up()
        self.until("Math.abs(Math.round(document.getElementById('inspector').getBoundingClientRect().width) - %d) <= 4"
                   % (before + 80), "the inspector to be 80px wider")
        self.until("(async () => typeof ((await MK.api('/api/layout')).sizes || {}).insp === 'number')()",
                   "the dragged size to be kept")

    def test_04_sizes_survive_a_reload(self):
        p = self.page
        sizes = self.saved()["sizes"]
        p.reload()
        self.ready()
        self.until("Math.abs(Math.round(document.getElementById('left').getBoundingClientRect().width) - %d) <= 2"
                   % sizes["left"], "the side panel's kept width after the reload")
        self.until("Math.abs(Math.round(document.getElementById('inspector').getBoundingClientRect().width) - %d) <= 2"
                   % sizes["insp"], "the inspector's kept width after the reload")

    def test_05_enter_resets_a_split(self):
        p = self.page
        self.ready()
        p.focus("#ws-split-left")
        self.press("Enter")
        self.until("document.getElementById('ws-split-left').getAttribute('aria-valuenow') === '300'",
                   "Enter to put the side panel back to its first size")

    def test_06_alt_l_walks_the_layouts(self):
        p = self.page
        self.ready()
        seen = []
        p.focus("#tab-review")
        for _ in range(4):
            self.press("Alt+L")
            p.wait_for_timeout(150)
            seen.append(p.evaluate("[document.getElementById('term-drawer').hidden, document.body.dataset.wsLayout]"))
        hidden = [h for h, _l in seen]
        self.assertIn(True, hidden, seen)
        self.assertIn(False, hidden, seen)
        self.assertIn("side", [l for h, l in seen if not h], seen)

    def test_07_claude_beside_sits_right_of_the_files(self):
        p = self.page
        self.ready()
        p.evaluate("MK.runCommand ? MK.runCommand('workspace.side') : null")
        if p.evaluate("document.getElementById('term-drawer').hidden"):
            p.focus("#tab-review")
            for _ in range(4):
                if p.evaluate("!document.getElementById('term-drawer').hidden"
                              " && document.body.dataset.wsLayout === 'side'"):
                    break
                self.press("Alt+L")
                p.wait_for_timeout(150)
        self.until("!document.getElementById('term-drawer').hidden && document.body.dataset.wsLayout === 'side'",
                   "the Claude group beside the files")
        got = p.evaluate("""(() => { const d = document.getElementById('term-drawer').getBoundingClientRect(),
            s = document.getElementById('shell').getBoundingClientRect();
            return [Math.round(d.left), Math.round(s.right), Math.round(d.height), Math.round(innerHeight)]; })()""")
        self.assertGreaterEqual(got[0] + 2, got[1] - 8, got)        # beside, not over the file group
        self.assertGreater(got[2], got[3] // 2, got)                # full height, not a strip

    def test_08_alt_o_moves_focus_to_the_other_group_and_back(self):
        p = self.page
        self.ready()
        p.focus("#tab-review")
        self.press("Alt+O")
        self.until("document.getElementById('term-drawer').contains(document.activeElement)",
                   "focus in the Claude group")
        # `ide_open` (the agent pointing at code) opens the file and leaves the keyboard in the conversation
        self.post_open("shop/long.py", 40)
        self.until("!!(window.MK && MK.nav && MK.nav.path === 'shop/long.py')", "ide_open to open long.py")
        p.wait_for_timeout(300)
        self.assertTrue(p.evaluate("document.getElementById('term-drawer').contains(document.activeElement)"),
                        "focus stayed in the Claude group")
        self.press("Alt+O")
        self.until("!document.getElementById('term-drawer').contains(document.activeElement)"
                   " && document.getElementById('shell').contains(document.activeElement)",
                   "focus back in the file group")
        # close the Claude group for the steps that read the file group's width
        for _ in range(4):
            if p.evaluate("document.getElementById('term-drawer').hidden"):
                break
            self.press("Alt+L")
            p.wait_for_timeout(150)

    def test_09_a_change_reads_as_the_whole_file_with_next_and_previous(self):
        p = self.page
        self.go("review")
        p.wait_for_selector("#nav-list li", state="attached")
        p.locator("#nav-list li", has_text="long.py").first.click()
        self.go("fullfile")
        self.until("document.querySelectorAll('#view-fullfile .ff-line').length >= 80",
                   "the whole of long.py, its context included")
        rows = p.evaluate("[...document.querySelectorAll('#view-fullfile .ff-line')].length")
        self.assertEqual(82, rows, "80 lines + the two removed ones, every line once")
        self.assertEqual(2, p.evaluate("document.querySelectorAll('#view-fullfile .ff-change').length"))
        self.assertEqual("line 40 of the long file", p.evaluate(
            "[...document.querySelectorAll('#view-fullfile .ff-line')].find((l) =>"
            " l.querySelector('.ff-new').textContent === '40').querySelector('.ff-text').textContent"))
        p.click("#view-fullfile .ff-next")
        self.text_until("#view-fullfile .ff-where", "Change 1 of 2", "the first change")
        self.assertIn("LINE TEN", p.evaluate("document.activeElement.nextElementSibling.textContent"
                                             " + document.activeElement.textContent"))
        p.click("#view-fullfile .ff-next")
        self.text_until("#view-fullfile .ff-where", "Change 2 of 2", "the second change")
        p.click("#view-fullfile .ff-prev")
        self.text_until("#view-fullfile .ff-where", "Change 1 of 2", "back to the first change")

    def test_10_old_and_new_show_one_side(self):
        p = self.page
        p.click("#view-fullfile .ff-pick[data-show=new]")
        self.until("document.querySelector('#view-fullfile .ff-body').dataset.show === 'new'", "New only")
        self.assertEqual(0, p.evaluate("[...document.querySelectorAll('#view-fullfile .ff-del')]"
                                       ".filter((l) => l.offsetParent !== null).length"))
        p.click("#view-fullfile .ff-pick[data-show=old]")
        self.assertEqual(0, p.evaluate("[...document.querySelectorAll('#view-fullfile .ff-add')]"
                                       ".filter((l) => l.offsetParent !== null).length"))
        p.click("#view-fullfile .ff-pick[data-show=both]")

    def test_11_a_plain_markdown_file_renders(self):
        p = self.page
        self.open_file("docs/notes.md")
        self.until("(() => { const v = document.getElementById('rv-md-preview');"
                   " return !!v && !v.hidden && v.dataset.path === 'docs/notes.md' && !!v.querySelector('h1'); })()",
                   "notes.md rendered")
        self.assertEqual("Notes", p.text_content("#rv-md-preview h1"))
        self.assertEqual(2, p.evaluate("document.querySelectorAll('#rv-md-preview li').length"))

    def test_12_ignored_paths_are_hidden_until_asked_for(self):
        p = self.page
        self.go("navigate")
        p.click("#ltab-files") if p.is_visible("#ltab-files") else None
        p.wait_for_selector("#tree .tree-row.dir", state="attached")
        self.assertFalse(p.evaluate(BUILD), "build/ is git-ignored: hidden")
        self.text_until("#tree-note", "git ignores are hidden", "the note naming what is hidden")
        p.check("#tree-ignored")
        self.until(BUILD,
                   "build/ listed once ignored paths are asked for")
        p.uncheck("#tree-ignored")
        self.until("!" + BUILD,
                   "build/ hidden again")

    def test_13_whats_new_shows_once_and_dismiss_is_for_good(self):
        p = self.page
        p.reload()
        self.ready()
        p.wait_for_selector("#ws-whatsnew")
        self.assertIn("What's new in", p.text_content("#ws-whatsnew"))
        self.assertNotEqual("ws-whatsnew", p.evaluate("document.activeElement && document.activeElement.id"),
                            "a quiet line never takes focus")
        p.locator("#ws-whatsnew button", has_text="Read").click()
        self.until("!!document.querySelector('#ws-whatsnew .ws-new-body .mk-block, #ws-whatsnew .ws-new-body p')",
                   "the entry rendered")
        p.locator("#ws-whatsnew button", has_text="Dismiss").click()
        self.until("!document.getElementById('ws-whatsnew')", "the line gone")
        self.until("(async () => (await MK.api('/api/whats-new')).state === 'seen')()",
                   "the dismissal kept")
        p.reload()
        self.ready()
        p.wait_for_timeout(600)
        self.assertFalse(p.evaluate("!!document.getElementById('ws-whatsnew')"), "shown once, not again")

    # r1 (the Firefox ring-probe red): a re-draw that lands while the keyboard is on a control keeps it there
    def test_14_an_answer_arriving_keeps_the_keyboard_on_its_tab(self):
        p = self.page
        self.open_file("shop/text.py")
        self.until("!!MK.nav.sym && !!document.getElementById('rtab-refs-group')", "a symbol's tabs")
        p.evaluate("MK.nav.answers = {}")                   # Impact's answer is asked for, not read from a cache
        p.focus("#rtab-refs-group")
        self.press("ArrowRight")
        self.assertEqual("rtab-impact-group", p.evaluate("document.activeElement.id"))
        self.until("!!MK.nav.answers.blast_radius", "Impact's answer")
        self.assertEqual("rtab-impact-group", p.evaluate("document.activeElement && document.activeElement.id"),
                         "the answer re-drew the tabs; the keyboard stays on the one it was on")

    def test_15_a_redrawn_change_list_keeps_the_keyboard_on_its_row(self):
        p = self.page
        self.go("review")
        p.wait_for_selector("#nav-list button.nav-row")
        p.focus("#nav-list button.nav-row")
        row = "(() => { const a = document.activeElement; const n = a && a.closest('#nav-list') && a.querySelector('.nm');" \
              " return n ? n.title : null; })()"
        path = p.evaluate(row)
        self.assertTrue(path)
        p.evaluate("MK.renderNavigator()")                  # what an impact answer arriving does
        self.assertEqual(path, p.evaluate(row), "the row the keyboard was on has focus again")


if __name__ == "__main__":
    unittest.main()
