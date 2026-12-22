"""0.0.32 H5a (RD-3, RD-4, RD-5) — the IDE's words: one name per concept, plain words, short names.

What must be true for the user:
  * One concept has one name. `src/mokata/ide/static/glossary.json` (ships) fixes each name and the
    synonyms that may not appear on screen ("Impact", never blast radius / reaches / what breaks /
    ripple; "Follow", never join / leave), and the implementation words that never reach a user
    (python-floor, rapidfuzz, http hooks, graph backend names).
  * No internal code: a row ID (U7, SX-4, RD-1, IDE-10, P13) is never shown.
  * A control is named with one to three words; explanation goes in its tooltip.

What is copy is DERIVED from the files, never typed: every `.js` / `.html` the IDE's `static/` ships
(door: `_support.iter_files`, vendor excluded) is walked —
  * HTML (the page and every HTML fragment inside a JS string): text, `aria-label`, `title`,
    `placeholder`, `alt`; the NAME of each `button`, `a[href]` and `[role=button|tab|radio|menuitem]`;
  * JS sinks: the strings on the right of `.textContent =`, `.title =`, `.placeholder =`, `.ariaLabel =`,
    `setAttribute("aria-label"|"title"|"placeholder", …)`, the text argument of `el(tag, cls, text)`,
    `toast(…)`, `createTextNode(…)`, and object-literal `title:` / `label:` / `name:` strings;
  * any other JS string that reads as prose (two letters either side of a space) and is not handed to a
    selector, class-list, URL, event or regex call.
A JS `button` (`el("button", …)` or `createElement("button")`) whose text or `aria-label` is set later
in the same file is a NAME too. Template literals contribute their static parts; each `${…}` counts as
one word.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

import _support

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "mokata" / "ide" / "static"

STR = re.compile(r'"((?:[^"\\\n]|\\.)*)"|\'((?:[^\'\\\n]|\\.)*)\'|`((?:[^`\\]|\\.)*)`', re.S)
NOT_COPY_CALL = re.compile(r"(?:querySelector(?:All)?|closest|matches|\$|getElementById|api|fetch|addEventListener|"
                           r"removeEventListener|classList\.\w+|toggleAttribute|getAttribute|hasAttribute|"
                           r"removeAttribute|RegExp|console\.\w+|dataset|startsWith|endsWith|includes|indexOf|"
                           r"split|replace|test|match|load|save|getItem|setItem|removeItem|fail|Error|"
                           r"postMessage|createElement|el|setProperty|getPropertyValue|css)\(\s*$")
SINK_ASSIGN = re.compile(r"\.(textContent|title|placeholder|ariaLabel|innerText)\s*=(?!=)\s*")
SINK_CALL = re.compile(r"(?:setAttribute\(\s*[\"'](aria-label|title|placeholder)[\"']\s*,|\btoast\(|createTextNode\()\s*")
SINK_KEY = re.compile(r"(?<![\w.$-])(title|label|name)\s*:\s*$")
EL_CALL = re.compile(r"\bel\(\s*")
BUTTON_VAR = re.compile(r"(?:const|let|var)\s+(\w+)\s*=\s*(?:el\(\s*[\"']button[\"']|document\.createElement\(\s*[\"']button[\"'])")
NAME_ROLES = {"button", "tab", "radio", "menuitem"}
PROSE = re.compile(r"[A-Za-z][.,:;!?)\]…]?\s+[(\[]?[A-Za-z]")
CODE = re.compile(r"(?<![\w./-])(?:[A-Z]{1,4}-\d{1,3}[a-z]?|[A-Z]{1,2}\d{1,3}[a-z]?)(?![\w-])")


def glossary(root=STATIC):
    with open(os.path.join(str(root), "glossary.json"), encoding="utf-8") as fh:
        return json.load(fh)


def corpus(root):
    out = []
    for rel, ab in _support.iter_files(str(root), _support.SHIPS):
        if rel.startswith("vendor/") or not rel.endswith((".js", ".html")):
            continue
        with open(ab, encoding="utf-8") as fh:
            out.append((rel, fh.read()))
    return out


def _js_strip_comments(src):
    """Comments out, strings and regex-free code kept, offsets preserved (blanked, not removed)."""
    out, i, n = list(src), 0, len(src)
    while i < n:
        c = src[i]
        if c in "\"'`":
            j = i + 1
            while j < n and src[j] != c:
                j += 2 if src[j] == "\\" else 1
            i = j + 1
        elif c == "/" and not src.startswith("//", i) and not src.startswith("/*", i) and _regex_may_start(src, i):
            j, in_class = i + 1, False                       # a regex literal: blanked, never read as strings
            while j < n and src[j] != "\n":
                if src[j] == "\\":
                    j += 2
                    continue
                if src[j] == "[":
                    in_class = True
                elif src[j] == "]":
                    in_class = False
                elif src[j] == "/" and not in_class:
                    break
                j += 1
            for k in range(i, min(j + 1, n)):
                out[k] = " "
            i = j + 1
        elif src.startswith("//", i) and (i == 0 or src[i - 1] not in ":\\"):
            j = src.find("\n", i)
            j = n if j < 0 else j
            for k in range(i, j):
                out[k] = " "
            i = j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            for k in range(i, j):
                if out[k] != "\n":
                    out[k] = " "
            i = j
        else:
            i += 1
    return "".join(out)


def _regex_may_start(src, i):
    """A `/` at i starts a regex literal when the code before it cannot end an operand."""
    k = i - 1
    while k >= 0 and src[k] in " \t":
        k -= 1
    if k < 0:
        return True
    if src[k] in "(,=:[!&|?{};+-*%<>~^\n":
        return True
    return bool(re.search(r"\b(?:return|typeof|case|in|of)$", src[:k + 1]))


HOLE = re.compile(r"\$\{((?:[^{}]|\{[^{}]*\})*)\}")


def _static_text(lit):
    return re.sub(r"\$\{[^}]*\}", "\u2063", lit)       # one placeholder word per ${…}


def words(s):
    s = re.sub(r"&[a-z]+;|[·…:()\[\]—–/|,]", " ", s)
    return [w for w in s.split() if re.search(r"[A-Za-z0-9\u2063]", w)]


class _Html(HTMLParser):
    """Text, attributes and control NAMES of one HTML document or fragment."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.sites, self.stack = [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        for k in ("aria-label", "title", "placeholder", "alt"):
            if a.get(k):
                self.sites.append(("name" if k == "aria-label" else "copy", a[k]))
        is_ctrl = tag == "button" or (tag == "a" and "href" in a) or a.get("role") in NAME_ROLES
        if tag in ("input", "br", "img", "meta", "link", "col", "path", "hr"):
            return
        self.stack.append({"ctrl": is_ctrl, "label": a.get("aria-label"), "text": []})

    def handle_endtag(self, tag):
        if not self.stack:
            return
        top = self.stack.pop()
        if top["ctrl"] and not top["label"]:
            t = " ".join(" ".join(top["text"]).split())
            if t:
                self.sites.append(("name", t))
        if self.stack:
            self.stack[-1]["text"].extend(top["text"])

    def handle_data(self, data):
        t = data.strip()
        if t:
            self.sites.append(("copy", t))
            if self.stack:
                self.stack[-1]["text"].append(t)


def _html_sites(text):
    p = _Html()
    p.feed(text)
    p.close()
    return p.sites


def _args(src, start):
    """The top-level argument spans of the call whose `(` ends just before `start`."""
    depth, i, spans, a0 = 0, start, [], start
    while i < len(src):
        c = src[i]
        if c in "\"'`":
            m = STR.match(src, i)
            i = m.end() if m else i + 1
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            if depth == 0:
                spans.append((a0, i))
                return spans
            depth -= 1
        elif c == "," and depth == 0:
            spans.append((a0, i))
            a0 = i + 1
        i += 1
    return spans


def _expr_end(src, i):
    """Where the expression starting at `i` ends: `;`, `,` or a newline at depth 0, or a closer."""
    depth = 0
    while i < len(src):
        c = src[i]
        if c in "\"'`":
            m = STR.match(src, i)
            i = m.end() if m else i + 1
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            if depth == 0:
                return i
            depth -= 1
        elif c in ";\n," and depth == 0:
            return i
        i += 1
    return i


def _lits(src, a, b):
    """The string literals between a and b that are not one side of a comparison."""
    out = []
    for m in STR.finditer(src, a, b):
        before, after = src[max(0, m.start() - 4):m.start()], src[m.end():m.end() + 4]
        if re.search(r"[=!]==?\s*$", before) or re.match(r"\s*[=!]==?", after) or re.match(r"\s*in\b", after):
            continue
        out.append((m.start(), _static_text(next(g for g in m.groups() if g is not None))))
    return out


def js_sites(src):
    code = _js_strip_comments(src)
    sites, taken = [], set()

    def add(kind, pos, s):
        taken.add(pos)
        if "<" in s and re.search(r"<[a-z]", s):
            sites.extend(_html_sites(s))
        else:
            sites.append((kind, s))

    for m in SINK_ASSIGN.finditer(code):
        for pos, s in _lits(code, m.end(), _expr_end(code, m.end())):
            add("copy", pos, s)
    for m in SINK_CALL.finditer(code):
        kind = "name" if m.group(1) == "aria-label" else "copy"
        for pos, s in _lits(code, m.end(), _expr_end(code, m.end())):
            add(kind, pos, s)
    for m in EL_CALL.finditer(code):
        spans = _args(code, m.end())
        if len(spans) >= 3:
            tag = code[spans[0][0]:spans[0][1]].strip().strip("\"'")
            for pos, s in _lits(code, *spans[2]):
                add("name" if tag in ("button", "a") else "copy", pos, s)
    for var in set(BUTTON_VAR.findall(code)):
        for m in re.finditer(r"\b%s\.(?:textContent\s*=(?!=)|setAttribute\(\s*[\"']aria-label[\"']\s*,)\s*" % re.escape(var), code):
            for pos, s in _lits(code, m.end(), _expr_end(code, m.end())):
                sites.append(("name", s))
                taken.add(pos)
    for m in STR.finditer(code):
        if m.group(3) is not None:                     # a template: the code in its holes is code too
            for h in HOLE.finditer(m.group(3)):
                sites.extend(js_sites(h.group(1)))
        if m.start() in taken:
            continue
        s = _static_text(next(g for g in m.groups() if g is not None))
        head = code[max(0, m.start() - 40):m.start()]
        if SINK_KEY.search(head):
            add("copy", m.start(), s)
            continue
        if NOT_COPY_CALL.search(head) or re.search(r"[=!]==?\s*$", head) or re.match(r"\s*[=!]==?", code[m.end():m.end() + 4]):
            continue
        if "<" in s and re.search(r"<[a-z]", s):
            add("copy", m.start(), s)
        elif PROSE.search(s) and not re.match(r"^[\s#.\[\]\w-]*[#.\[][\w-]", s):
            sites.append(("copy", s))
    return sites


def sites(root):
    """[(rel, kind, text)] — every user-visible string of the shipped static tree."""
    out = []
    for rel, text in corpus(root):
        found = _html_sites(text) if rel.endswith(".html") else js_sites(text)
        out.extend((rel, k, s) for k, s in found)
    return out


def _term_re(term):
    return re.compile(r"(?<![\w-])%s(?![\w-])" % re.escape(term).replace(r"\ ", r"\s+"), re.I)


def violations(root):
    g = glossary(root)
    bad_terms = [(t, c["name"]) for c in g["concepts"] for t in c["forbidden"]]
    bad_terms += [(t, None) for t in g["implementation_words"]]
    terms = [(_term_re(t), t, name) for t, name in bad_terms]
    allowed = set(g["allowed_codes"])
    cap = g["max_name_words"]
    out = []
    for rel, kind, s in sites(root):
        for rx, t, name in terms:
            if rx.search(s):
                out.append("%s: %r says %r — %s" % (rel, s[:80], t, ("say %r" % name) if name else "an implementation word"))
        for m in CODE.finditer(s):
            if m.group(0) not in allowed:
                out.append("%s: %r shows the internal code %r" % (rel, s[:80], m.group(0)))
        if kind == "name" and len(words(s)) > cap:
            out.append("%s: the control name %r has %d words (at most %d)" % (rel, s[:80], len(words(s)), cap))
    return out


def planted_copy(rel, append):
    dest = tempfile.mkdtemp(prefix="mokata-h5a-copy-")
    for r, ab in _support.iter_files(str(STATIC), _support.SHIPS):
        if r.startswith("vendor/") or not r.endswith((".js", ".html", ".json")):
            continue
        p = os.path.join(dest, *r.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(ab, encoding="utf-8") as fh:
            text = fh.read()
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text + (append if r == rel else ""))
    return dest


class TheWalkIsDerived(unittest.TestCase):
    def test_the_walk_finds_the_copy_of_every_file_kind(self):
        found = sites(STATIC)
        self.assertGreater(len(found), 500, "the walk found too little to be the real copy")
        by = {k for _r, k, _s in found}
        self.assertEqual({"copy", "name"}, by)
        rels = {r for r, _k, _s in found}
        self.assertIn("index.html", rels)
        self.assertTrue(any(r.startswith("features/") for r in rels))
        texts = {s for _r, _k, s in found}
        self.assertIn("Review", texts)                 # an HTML button name
        self.assertIn("Explain changes", texts)

    def test_the_glossary_ships_and_names_the_two_concepts(self):
        g = glossary()
        names = {c["name"] for c in g["concepts"]}
        self.assertTrue({"Impact", "Follow"} <= names)
        self.assertEqual(3, g["max_name_words"])
        rels = [r for r, _ab in _support.iter_files(str(STATIC), _support.SHIPS)]
        self.assertIn("glossary.json", rels)


class A3A4TheCopyKeepsTheGlossary(unittest.TestCase):
    def test_every_user_visible_string_keeps_the_glossary(self):
        self.maxDiff = None
        self.assertEqual([], violations(STATIC))


class A3A4APlantReds(unittest.TestCase):
    def _red(self, rel, plant, needle):
        d = planted_copy(rel, plant)
        self.addCleanup(shutil.rmtree, d, True)
        out = violations(d)
        self.assertTrue([v for v in out if needle in v], (plant, out))

    def test_a_planted_blast_radius_reds(self):
        self._red("app.js", '\nhint.textContent = "the blast radius of this change";\n', "blast radius")

    def test_a_synonym_in_an_object_title_reds(self):
        self._red("features/proof.js", '\nconst x = { title: "Ripple" };\n', "'ripple'")

    def test_a_four_word_button_name_reds(self):
        self._red("index.html", '\n<button type="button" class="btn">Show me every change</button>\n', "4 words")

    def test_a_four_word_js_button_reds(self):
        self._red("features/tabs.js", '\nconst b = el("button", "btn", "Open the whole file");\n', "4 words")

    def test_a_long_aria_label_reds(self):
        self._red("app.js", '\nhostPane.setAttribute("aria-label", "close this panel now");\n', "4 words")

    def test_an_internal_code_in_a_label_reds(self):
        self._red("index.html", '\n<span title="U7 gate hooks">x</span>\n', "'U7'")

    def test_an_internal_code_in_prose_reds(self):
        self._red("health.js", '\nconst msg = "see SX-4 for the reason";\n', "'SX-4'")

    def test_an_implementation_word_reds(self):
        self._red("search.js", '\nnote.textContent = "matcher: rapidfuzz";\n', "rapidfuzz")

    def test_a_template_counts_each_hole_as_a_word(self):
        self._red("app.js", '\nhostPane.setAttribute("aria-label", `Open ${a} in ${b}`);\n', "4 words")

    def test_copy_inside_a_template_hole_is_read(self):
        self._red("app.js", '\nconst z = `a ${y ? "the blast radius" : ""}`;\n', "blast radius")

    def test_code_and_selectors_are_not_copy(self):
        d = planted_copy("app.js", '\nif (v === "ripple") document.querySelector("#join-list li"); x.classList.add("leave");'
                                   ' api("/api/join leave");\n')
        self.addCleanup(shutil.rmtree, d, True)
        self.assertEqual(sorted(violations(STATIC)), sorted(violations(d)))


if __name__ == "__main__":
    unittest.main()
