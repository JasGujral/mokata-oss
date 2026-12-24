"""0.0.32 H5b: the accessible window (doc 114 §6.3, AX-1 to AX-6). The unit half; the browser half is
`tests/e2e_ide/test_h5b_accessible.py`.

  R1  AX-1  the terminal keeps ONE key from the pty, the same on every OS: `Screen.keys.LEAVE` (Ctrl + the
            physical Backquote key). Driven under node with each OS's and layout's key events: the key is the
            leave key and is never sent; every key the pty got before, it still gets. The drawer's hint, the
            screen's `aria-describedby` and the Keys dialog row all say `LEAVE.label`.
  R2  AX-2  the modal set the trap serves is derived from the page (`[role=dialog][aria-modal=true]`), so every
            modal must be DECLARED in index.html: no static script makes one; each sits in a <body> child that
            starts hidden.
  R4  AX-4  every CSS rule whose selector names a state (selected, pressed, checked, expanded, current, `.active`
            and kin) draws its border, outline or box-shadow in a colour that reaches 3:1 against the page, the
            panels and the selected-row fill, in all four themes, computed from themes.css. A plant reds.
  R6  AX-6  axe-core is pinned and hash-checked outside the package (`requirements/axe`), installed by both IDE
            e2e jobs before the suite runs, kept off the mirror by BOTH controls, and injected through the
            devtools protocol (never a page <script>, never a CSP bypass).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import json
import os
import re
import shutil
import subprocess
import unittest

import _support
import _workflow_pins
import test_p6_ide_themes as P6

ROOT = _support.REPO
STATIC = os.path.join(ROOT, "src", "mokata", "ide", "static")
NODE = shutil.which("node")


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


# ------------------------------------------------------------------------------------------------ R1

#: (name, event) — what a browser reports for Ctrl+` on each OS and layout. `code` is the physical key.
LEAVE_EVENTS = [
    ("macOS US", {"key": "`", "code": "Backquote", "ctrlKey": True}),
    ("macOS ISO (UK)", {"key": "`", "code": "Backquote", "ctrlKey": True}),
    ("Linux US", {"key": "`", "code": "Backquote", "ctrlKey": True}),
    ("Linux French (the key types ²)", {"key": "²", "code": "Backquote", "ctrlKey": True}),
    ("Windows US", {"key": "`", "code": "Backquote", "ctrlKey": True}),
    ("Windows German (a dead ^)", {"key": "Dead", "code": "Backquote", "ctrlKey": True}),
    ("Windows German (^ typed)", {"key": "^", "code": "Backquote", "ctrlKey": True}),
    ("Linux, Shift held", {"key": "~", "code": "Backquote", "ctrlKey": True, "shiftKey": True}),
    ("a synthetic event with no code", {"key": "`", "code": "", "ctrlKey": True}),
]
#: Not the leave key: AltGr (Ctrl+Alt on Windows) types a character; ⌘ stays the browser's; a bare ` is text.
NOT_LEAVE = [
    ("Windows AltGr on Backquote", {"key": "`", "code": "Backquote", "ctrlKey": True, "altKey": True}),
    ("macOS ⌘`", {"key": "`", "code": "Backquote", "metaKey": True}),
    ("a plain `", {"key": "`", "code": "Backquote"}),
]
#: What the program in the pty must still receive (WCAG 2.1.2 asks for a way OUT, not for keys taken away).
SENT = [
    ("Tab", {"key": "Tab", "code": "Tab"}, "\t"),
    ("Shift+Tab", {"key": "Tab", "code": "Tab", "shiftKey": True}, "\x1b[Z"),
    ("Escape", {"key": "Escape", "code": "Escape"}, "\x1b"),
    ("Ctrl+[", {"key": "[", "code": "BracketLeft", "ctrlKey": True}, "\x1b"),
    ("Ctrl+^ on its own key", {"key": "^", "code": "Digit6", "ctrlKey": True, "shiftKey": True}, "\x1e"),
    ("a plain `", {"key": "`", "code": "Backquote"}, "`"),
] + [("Ctrl+%s" % c, {"key": c.lower(), "code": "Key" + c, "ctrlKey": True}, chr(ord(c) - 64))
     for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"]


def _drive(js):
    src = _read("src", "mokata", "ide", "static", "terminal.js")
    prelude = ("const window = {MK: {$: () => null, el: () => null}};"
               "const location = {href: 'http://127.0.0.1:9/', origin: 'http://127.0.0.1:9'};\n")
    p = subprocess.run(_support.node_argv(prelude + src + "\nconst K = window.MK.TermScreen.keys;\n" + js),
                       capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL, encoding="utf-8")
    if p.returncode:
        raise AssertionError(p.stderr)
    return json.loads(p.stdout)


@unittest.skipUnless(NODE, "node is not on PATH; the e2e flow presses the key in a real browser instead")
class R1_OneKeyLeavesTheTerminalOnEveryOS(unittest.TestCase):
    def grade(self, cases):
        js = ("const cases = %s;\n"
              "console.log(JSON.stringify(cases.map(([n, e]) => [n, K.isLeave(e), K.keyData(e)])));"
              % json.dumps([[n, e] for n, e, *_ in cases]))
        return _drive(js)

    def test_r1_the_leave_key_on_every_os_and_layout_is_kept_from_the_pty(self):
        got = self.grade(LEAVE_EVENTS)
        self.assertEqual([[n, True, None] for n, _ in LEAVE_EVENTS], got)

    def test_r1_altgr_and_command_are_not_the_leave_key(self):
        got = self.grade(NOT_LEAVE)
        self.assertEqual([n for n, _ in NOT_LEAVE], [n for n, leave, _ in got if not leave])

    def test_r1_every_key_the_pty_got_before_it_still_gets(self):
        got = self.grade(SENT)
        self.assertEqual([[n, False, want] for n, _, want in SENT], got)

    def test_r1_the_table_is_one_frozen_record_with_its_label(self):
        got = _drive("console.log(JSON.stringify([Object.isFrozen(K.LEAVE), K.LEAVE.label, K.LEAVE.code]));")
        self.assertEqual([True, "Ctrl+`", "Backquote"], got)


class R1_TheLeaveKeyIsSaidWhereItIsUsed(unittest.TestCase):
    LABEL = "Ctrl+`"

    def test_r1_the_table_names_the_label_the_page_shows(self):
        self.assertIn('label: "%s"' % self.LABEL, _read("src", "mokata", "ide", "static", "terminal.js"))

    def test_r1_the_terminal_screen_is_described_by_a_visible_hint(self):
        html = _read("src", "mokata", "ide", "static", "index.html")
        screen = re.search(r'<div id="term-screen"[^>]*>', html).group(0)
        self.assertIn('aria-describedby="term-leave"', screen)
        hint = re.search(r'<span id="term-leave"([^>]*)>([^<]*)</span>', html)
        self.assertIsNotNone(hint, "the hint the screen points at")
        self.assertNotIn("hidden", hint.group(1))
        self.assertTrue(hint.group(2).startswith(self.LABEL), hint.group(2))

    def test_r1_the_keys_dialog_lists_it(self):
        self.assertRegex(_read("src", "mokata", "ide", "static", "app.js"),
                         r'\["%s", "[^"]*back to the page[^"]*"\]' % re.escape(self.LABEL))


# ------------------------------------------------------------------------------------------------ R2

MODAL = re.compile(r'<(\w+)[^>]*\brole="dialog"[^>]*\baria-modal="true"[^>]*>|'
                   r'<(\w+)[^>]*\baria-modal="true"[^>]*\brole="dialog"[^>]*>')
MAKES_MODAL = re.compile(r"""setAttribute\(\s*["']aria-modal["']|\.ariaModal\s*=|<\w[^<>]*\baria-modal=""")


def modal_makers(entries):
    """[(rel, text)] -> the scripts that make a modal at run time (the trap derives its set at wire time)."""
    return sorted(rel for rel, text in entries if rel.endswith(".js") and MAKES_MODAL.search(text))


def overlays(html):
    """The <body> child that holds each modal dialog: [(overlay id, starts hidden)]. Uses the markup's nesting."""
    body = re.sub(r"<!--[\s\S]*?-->", "", html[html.index("<body>") + len("<body>"):])
    out, depth, top = [], 0, None
    for m in re.finditer(r"<(/?)(\w+)([^>]*?)(/?)>", body):
        close, tag, attrs, selfclose = m.groups()
        if tag.lower() in ("br", "img", "input", "meta", "link", "hr", "path", "circle") or selfclose:
            continue
        if close:
            depth -= 1
            continue
        if depth == 0:
            ident = re.search(r'\bid="([^"]+)"', attrs)
            top = (ident.group(1) if ident else tag, bool(re.search(r"\bhidden\b", attrs)))
        if 'role="dialog"' in attrs and 'aria-modal="true"' in attrs:
            out.append(top)
        depth += 1
    return out


class R2_EveryModalIsDeclaredSoTheTrapSeesIt(unittest.TestCase):
    def test_r2_the_page_declares_the_three_modals_each_in_a_hidden_body_child(self):
        got = overlays(_read("src", "mokata", "ide", "static", "index.html"))
        self.assertEqual([("keys-help", True), ("hp", True), ("qo", True)], got)

    def test_r2_no_script_makes_a_modal_at_run_time(self):
        entries = [(rel, open(ab, encoding="utf-8").read())
                   for rel, ab in _support.iter_files(STATIC, corpus=_support.SHIPS)
                   if rel.endswith(".js") and not rel.startswith("vendor/")]
        self.assertTrue(entries)
        self.assertEqual([], modal_makers(entries))

    def test_r2_a_planted_run_time_modal_reds(self):
        plants = [("features/x.js", 'd.setAttribute("aria-modal", "true");'),
                  ("features/y.js", "d.ariaModal = 'true';"),
                  ("z.js", 'host.innerHTML = \'<div role="dialog" aria-modal="true">\';'),
                  ("ok.js", 'const s = "no modal here";')]
        self.assertEqual(["features/x.js", "features/y.js", "z.js"], modal_makers(plants))

    def test_r2_no_dialog_keeps_its_own_opener(self):
        for name in ("health.js", os.path.join("features", "palette.js")):
            with self.subTest(name):
                self.assertIsNone(re.search(r"\bopener\b", _read("src", "mokata", "ide", "static", name)),
                                  "the ONE trap in app.js owns the hand-back")


# ------------------------------------------------------------------------------------------------ R4

STATE = re.compile(r'\[aria-(?:selected|pressed|checked|expanded)="?true"?\]|\[aria-current[^\]]*\]|'
                   r'\.(?:active|cur|on|current|best|sel|selected|open)(?![\w-])')
EDGE = re.compile(r'(?:^|;)\s*(border(?:-(?:top|bottom|left|right))?(?:-color)?|outline(?:-color)?|box-shadow)'
                  r'\s*:\s*([^;]+)')
HEX = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(")
SURFACES = ("--bg", "--panel", "--panel2")


def state_rules(entries):
    """[(rel, css)] -> [(rel, selector, property, value)] of every border/outline/box-shadow a state rule sets."""
    out = []
    for rel, css in entries:
        text = re.sub(r"/\*[\s\S]*?\*/", " ", css)
        for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", text):
            sel, body = " ".join(m.group(1).split()), m.group(2)
            if not STATE.search(sel):
                continue
            for p in EDGE.finditer(body):
                out.append((rel, sel, p.group(1), p.group(2).strip()))
    return out


def weak_indicators(rules, toks):
    bad = []
    for rel, sel, prop, value in rules:
        if HEX.search(value):
            bad.append("%s %s %s: a literal colour cannot be graded in every theme" % (rel, sel, prop))
        for name in re.findall(r"var\((--[\w-]+)\)", value):
            for theme, t in sorted(toks.items()):
                if name not in t:
                    bad.append("%s %s %s: %s is not a %s token" % (rel, sel, prop, name, theme))
                    continue
                c = P6._rgba(t[name])[:3]
                under = [(s, P6._rgba(t[s])[:3]) for s in SURFACES] + [("--sel", P6.over(t["--sel"], t["--panel"]))]
                for s, rgb in under:
                    r = P6.ratio(c, rgb)
                    if r < 3:
                        bad.append("%s %s %s: %s on %s in %s is %.2f:1" % (rel, sel, prop, name, s, theme, r))
    return bad


def css_corpus():
    return [(rel, open(ab, encoding="utf-8").read()) for rel, ab in _support.iter_files(STATIC, corpus=_support.SHIPS)
            if rel.endswith(".css") and not rel.startswith("vendor/")]


class R4_StateIndicatorsReachThreeToOne(unittest.TestCase):
    def test_r4_every_state_rule_in_the_tree_reaches_3_to_1_in_all_four_themes(self):
        rules = state_rules(css_corpus())
        self.assertGreater(len(rules), 10, "the derivation found almost nothing: it graded nothing")
        self.assertEqual([], weak_indicators(rules, P6.tokens()))

    def test_r4_a_plant_reds(self):
        toks = P6.tokens()
        for css in ('.tab-top[aria-selected="true"] { border-bottom-color: var(--accent); }',
                    ".x.active { box-shadow: inset 2px 0 0 var(--line); }",
                    '.y[aria-pressed="true"] { outline: 1px solid #22c55e; }',
                    ".z.on { border: 1px solid var(--no-such-token); }"):
            with self.subTest(css):
                self.assertTrue(weak_indicators(state_rules([("p.css", css)]), toks))

    def test_r4_a_rule_with_no_state_and_a_strong_state_are_green(self):
        css = ('.plain { border-color: var(--accent); }\n'
               '.tab[aria-selected="true"] { border-bottom-color: var(--accent-ink); }')
        self.assertEqual([], weak_indicators(state_rules([("p.css", css)]), P6.tokens()))


# ------------------------------------------------------------------------------------------------ R6

AXE_DIR = os.path.join(ROOT, "requirements", "axe")


class R6_TheAxeGateIsPinnedInstalledAndKeptOffTheMirror(unittest.TestCase):
    def test_r6_one_exact_axe_core_with_its_sha512(self):
        pkg = json.loads(_read("requirements", "axe", "package.json"))
        want = pkg["devDependencies"]["axe-core"]
        self.assertRegex(want, r"^\d+\.\d+\.\d+$", "an exact version, never a range")
        self.assertEqual(["axe-core"], list(pkg["devDependencies"]))
        self.assertNotIn("dependencies", pkg)
        lock = json.loads(_read("requirements", "axe", "package-lock.json"))
        pkgs = {k: v for k, v in lock["packages"].items() if k}
        self.assertEqual(["node_modules/axe-core"], list(pkgs), "one package: no transitive tree")
        axe = pkgs["node_modules/axe-core"]
        self.assertEqual(want, axe["version"])
        self.assertTrue(axe["integrity"].startswith("sha512-"))
        self.assertTrue(axe["resolved"].startswith("https://registry.npmjs.org/axe-core/-/axe-core-%s.tgz" % want))

    def test_r6_both_ide_e2e_jobs_install_it_before_the_suite(self):
        wf = _workflow_pins.safe_load(_read(".github", "workflows", "ci.yml"), "H5b axe gate")
        for job in ("ide-e2e", "ide-e2e-firefox"):
            with self.subTest(job):
                runs = [s.get("run", "") for s in wf["jobs"][job]["steps"]]
                inst = [i for i, r in enumerate(runs)
                        if "npm ci --ignore-scripts" in r and "--prefix requirements/axe" in r]
                suite = [i for i, r in enumerate(runs) if "tests/e2e_ide/run_e2e.py" in r]
                self.assertTrue(inst, "%s does not install the pinned axe-core" % job)
                self.assertTrue(suite)
                self.assertLess(inst[0], suite[0])

    def test_r6_axe_enters_the_page_through_the_devtools_protocol_only(self):
        src = _read("tests", "e2e_ide", "_axe.py")
        for door in ("add_script_tag", "addScriptTag", "bypass_csp", "bypassCSP", "add_init_script"):
            self.assertNotIn(door, src, "%s would put axe in the page as a script or switch the CSP off" % door)
        self.assertIn("page.evaluate", src)


if __name__ == "__main__":
    unittest.main()
