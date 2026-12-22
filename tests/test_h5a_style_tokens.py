"""0.0.32 H5a (RD-1, RD-13, RD-14) — the IDE draws every size from ONE scale, and names only fonts it has.

What must be true for the user:
  * Six text sizes (12, 13, 14, 16, 20, 24 px), none below 12 px; spacing 4/8/12/16/24/32 px; corner
    radius 4/8 px. One token block in `app.css` defines them; no stylesheet or script holds a literal
    for `font-size` (or the size in `font:`), `padding*`, `margin*`, `gap`, `border*-radius`. `0` and
    `1px` stay allowed (hairlines).
  * A script never writes one of those properties itself: it sets a custom property and the stylesheet
    computes the length from tokens. Canvas drawers (the graph) read the size token.
  * Only system font stacks are named; a family the tree does not ship is never named.

The corpus is DERIVED: every `.css` / `.js` / `.html` the IDE's `static/` SHIPS, through the door
(`_support.iter_files`), vendor excluded. The guard is one function, `violations(root)`, run on the
real tree (A1) and on a planted copy (A2).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import _support

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "mokata" / "ide" / "static"

#: the scale the spec fixes (H5-window.md §2) — the token block must hold exactly these
SCALE = {
    "--fs-1": 12, "--fs-2": 13, "--fs-3": 14, "--fs-4": 16, "--fs-5": 20, "--fs-6": 24,
    "--sp-1": 4, "--sp-2": 8, "--sp-3": 12, "--sp-4": 16, "--sp-5": 24, "--sp-6": 32,
    "--r-1": 4, "--r-2": 8,
}
FLOOR_PX = 12
MAX_SIZES = 6
#: the generic and system families a page may name (RD-14: named only if shipped; no font is shipped)
SYSTEM_FAMILIES = {"system-ui", "-apple-system", "segoe ui", "roboto", "sans-serif", "ui-monospace",
                   "sfmono-regular", "menlo", "consolas", "monospace", "inherit", "serif", "ui-sans-serif"}
TOKEN_MARK = "/* H5a tokens */"

SCOPED = re.compile(r"(?<![\w-])(font-size|font|padding(?:-[a-z]+)?|margin(?:-[a-z]+)?|gap|row-gap|column-gap|"
                    r"border(?:-[a-z]+)*-radius)\s*:\s*([^;{}]*)", re.I)
LENGTH = re.compile(r"(?<![\w.-])(-?\d*\.?\d+)(px|rem|em|pt|ch|ex|vw|vh|vmin|vmax|%)?(?![\w%])")
CSSOM = re.compile(r"\.style\.(fontSize|font|padding\w*|margin\w*|gap|rowGap|columnGap|border\w*Radius)\s*=")
SETPROP = re.compile(r"setProperty\(\s*[\"'](font-size|padding[\w-]*|margin[\w-]*|gap|border[\w-]*radius)[\"']")
STYLE_ATTR = re.compile(r"style\s*=\s*\"([^\"]*)\"")
JS_SIZE_KEY = re.compile(r"[\"']font-?[sS]ize[\"']?\s*:\s*([^,}\n]+)|\bfontSize\s*:\s*([^,}\n]+)")
FAMILY = re.compile(r"(?:font-family\s*:\s*([^;}]*)|[\"']font-family[\"']\s*:\s*[\"']([^\"']*)[\"']|"
                    r"fontFamily\s*:\s*[\"']([^\"']*)[\"']|--(?:mono|sans)\s*:\s*([^;}]*))")


def _strip_comments(text, js=False):
    text = re.sub(r"/\*[\s\S]*?\*/", " ", text)
    if js:
        text = re.sub(r"(?m)(^|[^:\"'\\])//[^\n]*", r"\1", text)
    return text


def corpus(root):
    """[(rel, text)] of every shipped static .css/.js/.html under `root` (vendor excluded)."""
    out = []
    for rel, ab in _support.iter_files(str(root), _support.SHIPS):
        if rel.startswith("vendor/") or not rel.endswith((".css", ".js", ".html")):
            continue
        with open(ab, encoding="utf-8") as fh:
            out.append((rel, fh.read()))
    return out


def token_block(text):
    """{name: px} parsed from the block that follows TOKEN_MARK, and the block's span; ({}, None) when
    the file holds no token block."""
    i = text.find(TOKEN_MARK)
    if i < 0:
        return {}, None
    j = text.index("{", i)
    k = text.index("}", j)
    toks = {m.group(1): float(m.group(2)) for m in re.finditer(r"(--(?:fs|sp|r)-\d)\s*:\s*([\d.]+)px", text[j:k])}
    return toks, (i, k + 1)


def _length_bad(value, prop):
    """The literal lengths in one declaration value (every token of a shorthand)."""
    v = value
    if prop.lower() == "font":
        v = re.sub(r"/\s*[^\s]+", " ", v)                  # the line-height after `/` is not a size
        v = re.sub(r"\b[1-9]00\b|\bbold\b|\bnormal\b", " ", v)   # weights are not lengths
    v = re.sub(r"var\([^)]*\)", " ", v)
    bad = []
    for m in LENGTH.finditer(v):
        num, unit = m.group(1), (m.group(2) or "").lower()
        if unit == "%":
            continue                                       # a proportion, not a length
        n = float(num)
        if unit == "":
            if n == 0 or prop.lower() != "font":            # a unitless factor inside calc()
                continue
            continue
        if n == 0 or (unit == "px" and abs(n) == 1 and not prop.lower().startswith("font")):
            continue
        bad.append(m.group(0))
    return bad


def violations(root):
    """Every way the tree is off the scale, as readable lines. [] when it is on it."""
    bad, sizes, files = [], set(), corpus(root)
    toks = {}
    for rel, text in files:
        if rel == "app.css":
            toks, _ = token_block(text)
            if text.count(TOKEN_MARK) != 1 or text.count("--fs-1:") != 1:
                bad.append("app.css: the token block is declared %d times — one home, once"
                           % max(text.count(TOKEN_MARK), text.count("--fs-1:")))
    if not toks:
        bad.append("app.css: no token block (%s) — the scale has no home" % TOKEN_MARK)
    assert min(v for k, v in SCALE.items() if k.startswith("--fs-")) >= FLOOR_PX   # the scale keeps the floor
    for name, px in SCALE.items():
        if toks.get(name) != px:
            bad.append("token %s is %r, the scale says %spx" % (name, toks.get(name), px))
    for name, px in toks.items():
        if name not in SCALE:
            bad.append("token %s is not on the scale" % name)
    for rel, raw in files:
        js = rel.endswith(".js")
        text = _strip_comments(raw, js=js)
        if rel == "app.css":
            _, span = token_block(text)
            if span:
                text = text[:span[0]] + text[span[1]:]
        chunks = [text] if rel.endswith(".css") else [m.group(1) for m in STYLE_ATTR.finditer(text)]
        if rel.endswith(".html"):
            chunks += re.findall(r"<style[^>]*>([\s\S]*?)</style>", text)
        for chunk in chunks:
            for m in SCOPED.finditer(chunk):
                prop, value = m.group(1), m.group(2)
                if prop.lower() == "font" and value.strip() in ("inherit", "initial", "unset"):
                    continue
                for lit in _length_bad(value, prop):
                    bad.append("%s: %s: %s holds the literal %s" % (rel, prop, value.strip(), lit))
                if prop.lower() in ("font-size", "font"):
                    for t in re.findall(r"var\((--fs-\d)\)", value):
                        sizes.add(t)
        if js:
            for m in CSSOM.finditer(text):
                bad.append("%s: a script writes style.%s itself (set a custom property instead)" % (rel, m.group(1)))
            for m in SETPROP.finditer(text):
                bad.append("%s: a script writes %s itself (set a custom property instead)" % (rel, m.group(1)))
            for m in JS_SIZE_KEY.finditer(text):
                val = (m.group(1) or m.group(2)).strip()
                if re.match(r"^-?\d", val) or re.match(r"^[\"']\d", val):
                    bad.append("%s: a drawn text size is the literal %s (read --fs-*)" % (rel, val))
    for rel, raw in files:
        text = _strip_comments(raw, js=rel.endswith(".js"))
        for m in FAMILY.finditer(text):
            val = next(g for g in m.groups() if g is not None)
            for fam in val.split(","):
                f = fam.strip().strip("\"'").strip().lower()
                if not f or f.startswith("var(") or f in SYSTEM_FAMILIES:
                    continue
                bad.append("%s: names the font %r, which the IDE does not ship" % (rel, fam.strip()))
    if len(sizes) > MAX_SIZES:
        bad.append("%d distinct text sizes in use (at most %d): %s" % (len(sizes), MAX_SIZES, sorted(sizes)))
    return bad


def planted_copy(rel, append):
    """A temp copy of the shipped static tree with `append` added to file `rel`: what a plant runs on."""
    dest = tempfile.mkdtemp(prefix="mokata-h5a-tokens-")
    for r, text in corpus(STATIC):
        p = os.path.join(dest, *r.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text + (append if r == rel else ""))
    return dest


class A1TheTreeIsOnTheScale(unittest.TestCase):
    def test_the_corpus_is_the_real_static_tree(self):
        rels = [r for r, _ in corpus(STATIC)]
        self.assertIn("app.css", rels)
        self.assertIn("index.html", rels)
        self.assertGreaterEqual(sum(r.endswith(".css") for r in rels), 15, rels)
        self.assertFalse([r for r in rels if r.startswith("vendor/")])

    def test_no_literal_no_size_below_the_floor_at_most_six_sizes_only_system_fonts(self):
        self.maxDiff = None
        self.assertEqual([], violations(STATIC))


class A2APlantReds(unittest.TestCase):
    def _red(self, rel, plant, needle):
        d = planted_copy(rel, plant)
        self.addCleanup(shutil.rmtree, d, True)
        out = violations(d)
        self.assertTrue([v for v in out if needle in v], (plant, out))

    def test_a_planted_11px_font_size_reds(self):
        self._red("app.css", "\n.planted { font-size: 11px; }\n", "11px")

    def test_a_planted_7px_padding_reds(self):
        self._red("features/proof.css", "\n.planted { padding: 7px; }\n", "7px")

    def test_every_length_of_a_shorthand_is_read(self):
        self._red("app.css", "\n.planted { margin: 0 var(--sp-2) 0 6px; }\n", "6px")

    def test_the_size_inside_a_font_shorthand_reds(self):
        self._red("app.css", "\n.planted { font: 600 10px/1 var(--sans); }\n", "10px")

    def test_a_radius_off_the_scale_reds(self):
        self._red("features/tabs.css", "\n.planted { border-top-left-radius: 999px; }\n", "999px")

    def test_a_script_that_writes_padding_reds(self):
        self._red("nav.js", "\nx.style.paddingLeft = `${6 + d * 14}px`;\n", "paddingLeft")

    def test_a_drawn_text_size_that_is_a_number_reds(self):
        self._red("graph.js", '\nconst s = { "font-size": 11 };\n', "11")

    def test_an_unshipped_font_family_reds(self):
        self._red("features/render.css", '\n.planted { font-family: "JetBrains Mono", monospace; }\n', "JetBrains")

    def test_a_token_below_the_floor_or_a_seventh_size_reds(self):
        d = planted_copy("app.css", "")
        self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, "app.css")
        with open(p, encoding="utf-8") as fh:
            s = fh.read()
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(s.replace("--fs-1: 12px", "--fs-1: 11px", 1)
                     + "\n.planted { font-size: var(--fs-7); }\n")
        out = violations(d)
        self.assertTrue([v for v in out if "--fs-1" in v], out)

    def test_a_seventh_text_size_reds(self):
        plant = "".join("\n.p%d { font-size: var(--fs-%d); }" % (i, i) for i in range(1, 9))   # eight sizes
        self._red("features/tabs.css", plant + "\n", "8 distinct text sizes")

    def test_a_tree_with_no_token_block_reds(self):
        d = planted_copy("app.css", "")
        self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, "app.css")
        with open(p, encoding="utf-8") as fh:
            s = fh.read()
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(s.replace(TOKEN_MARK, "/* gone */"))
        self.assertTrue([v for v in violations(d) if "no token block" in v])

    def test_a_second_token_block_reds(self):
        # 0.0.32 H5a fix round 1: a non-idempotent rewrite once stacked the block 9 deep, all green
        d = planted_copy("app.css", "")
        self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, "app.css")
        with open(p, encoding="utf-8") as fh:
            s = fh.read()
        i = s.index(TOKEN_MARK)
        j = s.index("}", i) + 1
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(s[:j] + "\n" + s[i:j] + s[j:])
        self.assertTrue([v for v in violations(d) if "declared 2 times" in v], violations(d))

    def test_zero_one_px_percent_and_tokens_stay_allowed(self):
        d = planted_copy("app.css", "\n.ok { padding: 0 1px; margin: calc(var(--sp-1) * -1) auto; "
                                    "border-radius: 50%; gap: var(--sp-2); font-size: var(--fs-3); }\n")
        self.addCleanup(shutil.rmtree, d, True)
        self.assertEqual(sorted(violations(STATIC)), sorted(violations(d)))


class A8TheFocusRingAndThePrimaryButtonReadInEveryTheme(unittest.TestCase):
    """The ring is at least 3:1 against every surface it can sit on — the page, the panels and a
    selected row (an inset ring sits on the row's own fill) — and the one filled button's label is
    at least 4.5:1 on its fill. Computed from themes.css, all four themes."""

    def test_ring_on_the_selected_row_and_the_primary_label_on_its_fill(self):
        import test_p6_ide_themes as P6
        toks = P6.tokens()
        self.assertEqual({"dark", "light", "hc-dark", "hc-light"}, set(toks))
        bad = []
        for theme, t in toks.items():
            ring = P6._rgba(t["--focus"])[:3]
            for s in ("bg", "panel", "panel2"):
                sc = P6._rgba(t["--" + s])[:3]
                if P6.ratio(ring, sc) < 3:
                    bad.append("%s: ring on %s %.2f" % (theme, s, P6.ratio(ring, sc)))
            sel = P6.over(t["--sel"], t["--panel"])
            if P6.ratio(ring, sel) < 3:
                bad.append("%s: ring on the selected row %.2f" % (theme, P6.ratio(ring, sel)))
            fill, ink = P6._rgba(t["--accent"])[:3], P6._rgba(t["--on-accent"])[:3]
            if P6.ratio(ink, fill) < 4.5:
                bad.append("%s: primary label on its fill %.2f" % (theme, P6.ratio(ink, fill)))
        self.assertEqual([], bad)

    def test_the_primary_button_is_the_accent_fill(self):
        css = (STATIC / "app.css").read_text(encoding="utf-8")
        m = re.search(r"\.btn\.primary\s*\{([^}]*)\}", css)
        self.assertIsNotNone(m, "the one filled button style")
        self.assertIn("background: var(--accent)", m.group(1))
        self.assertIn("color: var(--on-accent)", m.group(1))
        q = re.search(r"\.btn\s*\{([^}]*)\}", css)
        self.assertIn("background: transparent", q.group(1), "every other .btn is quiet")


if __name__ == "__main__":
    unittest.main()
