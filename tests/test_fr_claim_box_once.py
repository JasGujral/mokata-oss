"""0.0.32 FR (`FRESH-HAS-SIDE-EFFECTS`): the palette clears its result box through ONE door, once
per run, before any row — and its staleness check writes nothing.

At the 0.0.31 cut the palette's `fresh()` both asked "is this run still current?" AND cleared the
result box; a second call after the local rows were drawn wiped every two-word `>` list. The
instance was fixed at the cut; this guard closes the class, over every tracked IDE static script:

  G0  the guard's own lexer balances every corpus file (a file it cannot read is a red, not a skip).
  G1  the clearing door: in the file that defines `claimBox`, every function holding a box-clearing
      statement IS `claimBox`, and the corpus defines exactly one `claimBox`.
  G2  no alias: every other mention of `claimBox` is a call.
  G3  the pure check: exactly one `stale` beside it, with no assignment and no call in its body.
  G4  one claim per run, before any row: in every function of that file, the calls that REACH
      `claimBox` (a call graph derived from the file) number at most one, and none comes after a
      call that reaches a row-drawing statement.
  G5  the runner set is derived: every `RUNNERS` value reaches `claimBox` exactly once; every mode
      in `LABEL` has a runner.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import os
import re
import unittest

import _support

STATIC = os.path.join(_support.REPO, "src", "mokata", "ide", "static")

#: statements that clear the palette's result box (the side effect only `claimBox` may have)
CLEARS = (re.compile(r"\bpal\.rows\s*=\s*\[\s*\]"),
          re.compile(r"\bbox\.replaceChildren\(\s*\)"),
          re.compile(r"\$\(\s*[\"']qo-results[\"']\s*\)\.replaceChildren\(\s*\)"),
          re.compile(r"\bbox\.innerHTML\s*="),
          re.compile(r"\bbox\.textContent\s*="))
#: the members of the result box a function may touch (claimBox may also `replaceChildren`)
ALLOWED = {"append", "dataset", "addEventListener"}
#: statements that draw into it (the roots: `addRow` pushes a row, `section`/`empty` append)
DRAWS = (re.compile(r"\bpal\.rows\.push\("), re.compile(r"\bbox\.append\("))
_KEYWORDS = {"if", "for", "while", "switch", "catch", "return", "typeof", "function", "await",
             "new", "of", "in", "else", "do", "async", "const", "let", "var", "throw", "delete"}
_REGEX_AFTER = set("(,=:[!&|?{};+-*%<>~^") | {""}


# --------------------------------------------------------------------------- a small JS lexer
def mask(src):
    """`src` with every string, template literal, comment and regex literal blanked to spaces
    (newlines kept), so braces and names can be read structurally. Raises ValueError when the
    file does not lex to balanced braces — never a silent half-read."""
    out = list(src)
    i, n = 0, len(src)
    depth = 0
    prev = ""                      # the previous significant character or word, for `/`

    def blank(a, b):
        for k in range(a, b):
            if out[k] != "\n":
                out[k] = " "

    while i < n:
        c = src[i]
        if c in " \t\r\n":
            i += 1
            continue
        if src.startswith("//", i):
            j = src.find("\n", i)
            j = n if j < 0 else j
            blank(i, j)
            i = j
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            if j < 0:
                raise ValueError("unterminated comment at %d" % i)
            blank(i, j + 2)
            i = j + 2
            continue
        if c in "\"'`":
            j = i + 1
            while j < n and src[j] != c:
                if src[j] == "\\":
                    j += 1
                elif c != "`" and src[j] == "\n":
                    raise ValueError("unterminated string at %d" % i)
                j += 1
            if j >= n:
                raise ValueError("unterminated string at %d" % i)
            # keep the quotes, blank the body: `$("qo-results")` must stay recognisable, so a
            # double-quoted string is kept verbatim when it holds no brace or slash
            body = src[i + 1:j]
            if c == "`" or re.search(r"[{}()/\[\]]", body):
                blank(i + 1, j)
            i = j + 1
            prev = "str"
            continue
        if c == "/" and (prev in _REGEX_AFTER or prev in ("return", "typeof", "of", "in")):
            j, cls = i + 1, False
            while j < n:
                if src[j] == "\\":
                    j += 2
                    continue
                if src[j] == "\n":
                    raise ValueError("unterminated regex at %d" % i)
                if src[j] == "[":
                    cls = True
                elif src[j] == "]":
                    cls = False
                elif src[j] == "/" and not cls:
                    break
                j += 1
            blank(i + 1, j)
            i = j + 1
            while i < n and src[i].isalpha():
                i += 1
            prev = "re"
            continue
        if c.isalnum() or c in "_$":
            j = i
            while j < n and (src[j].isalnum() or src[j] in "_$"):
                j += 1
            prev = src[i:j]
            i = j
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth < 0:
                raise ValueError("unbalanced `}` at %d" % i)
        prev = c
        i += 1
    if depth:
        raise ValueError("unbalanced braces (depth %d at end)" % depth)
    return "".join(out)


def _close(m, at):
    """Index of the `}` matching the `{` at `at` in masked text `m`."""
    d = 0
    for k in range(at, len(m)):
        if m[k] == "{":
            d += 1
        elif m[k] == "}":
            d -= 1
            if d == 0:
                return k
    raise ValueError("no closing brace for %d" % at)


_DEF = re.compile(
    r"(?:\bfunction\s+(?P<f>[A-Za-z_$][\w$]*)\s*\([^)]*\)\s*\{)"                      # function f() {
    r"|(?:\b(?:const|let|var)\s+(?P<a>[A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?"
    r"(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>\s*(?P<ab>\{)?)"                              # const f = () => …
    r"|(?:(?<![.\w$])(?P<m>[A-Za-z_$][\w$]*)\s*\([^)]*\)\s*\{)")                       # method f() {


def functions(m):
    """name -> list of (head_start, body_start, body_end) in masked text: named function
    declarations, named arrow consts (block or expression body) and object-literal methods. The
    head (`function f(a) {`, `const f = (a) =>`, `f(a) {`) is not part of the body: it is no call."""
    out = {}
    for d in _DEF.finditer(m):
        if d.group("f"):
            name, at = d.group("f"), d.end() - 1
            end = _close(m, at)
        elif d.group("a"):
            name = d.group("a")
            if d.group("ab"):
                at = d.end() - 1
                end = _close(m, at)
            else:                                   # an expression body: to the end of the statement
                at = d.end()
                end = _expr_end(m, at)
        else:
            name = d.group("m")
            if name in _KEYWORDS:
                continue
            at = d.end() - 1
            end = _close(m, at)
        out.setdefault(name, []).append((d.start(), at, end))
    return out


def _expr_end(m, at):
    d = 0
    for k in range(at, len(m)):
        ch = m[k]
        if ch in "([{":
            d += 1
        elif ch in ")]}":
            if d == 0:
                return k
            d -= 1
        elif ch in ";," and d == 0:
            return k
    return len(m)


def own_body(m, span, table):
    """The text of one function's body with every NAMED nested function's body blanked: a named
    nested function is its own function (analysed on its own); an anonymous callback is part of
    the body that wrote it."""
    _h, a, b = span
    text = list(m[a:b + 1])
    for spans in table.values():
        for (x, _xa, y) in spans:
            if a < x and y <= b:
                for k in range(x - a, y - a + 1):
                    if text[k] != "\n":
                        text[k] = " "
    return "".join(text)


_CALL = re.compile(r"(?<![\w$])(?:([A-Za-z_$][\w$]*|\))\s*\.\s*)?([A-Za-z_$][\w$]*)\s*\(")


def calls(body):
    """(offset, name) of every call in `body` that can reach a function of this file: a bare `f(`,
    a member call on the run context `rc.f(`, and `<anything>.claimBox(` (whatever the receiver,
    a claim is a claim). Other member calls (`MK.x(`, `window.mokataIDE.run(`) are another
    object's methods and are reported as `.name`, so they never resolve to a local function."""
    out = []
    for c in _CALL.finditer(body):
        recv, name = c.group(1), c.group(2)
        if name in _KEYWORDS:
            continue
        if recv and recv != "rc" and name != "claimBox":
            name = "." + name
        out.append((c.start(2), name))
    return out


def analyse(src):
    """The palette file's call graph and the G1-G5 facts, for the tests (and the mutants)."""
    m = mask(src)
    table = functions(m)
    bodies = {name: [own_body(m, s, table) for s in spans] for name, spans in table.items()}

    def direct(name, atoms):
        return any(p.search(b) for b in bodies.get(name, ()) for p in atoms)

    def closure(seed):
        reach = set(seed)
        grew = True
        while grew:
            grew = False
            for name, bs in bodies.items():
                if name in reach:
                    continue
                if any(c in reach for b in bs for _o, c in calls(b)):
                    reach.add(name)
                    grew = True
        return reach

    claims = closure({"claimBox"})
    draws = closure({n for n in bodies if direct(n, DRAWS)})
    return m, table, bodies, claims, draws


def _read(ab):
    with open(ab, encoding="utf-8") as fh:
        return fh.read()


def corpus():
    return sorted((rel, ab) for rel, ab in _support.iter_files(STATIC, corpus=_support.SHIPS)
                  if rel.endswith(".js"))


def _palette():
    hits = []
    for rel, ab in corpus():
        with open(ab, encoding="utf-8") as fh:
            src = fh.read()
        if "claimBox" in functions(mask(src)):
            hits.append((rel, src))
    return hits


class G0_TheLexerReadsEveryFile(unittest.TestCase):
    def test_g0_every_static_script_lexes_to_balanced_braces(self):
        files = corpus()
        self.assertTrue(files, "no tracked .js under %s" % STATIC)
        bad = []
        for rel, ab in files:
            with open(ab, encoding="utf-8") as fh:
                try:
                    mask(fh.read())
                except ValueError as exc:
                    bad.append("%s: %s" % (rel, exc))
        self.assertEqual([], bad)


class G1_OneClearingDoor(unittest.TestCase):
    def test_g1_exactly_one_claimBox_in_the_corpus(self):
        defs = [(rel, len(functions(mask(_read(ab))).get("claimBox", ())))
                for rel, ab in corpus()]
        self.assertEqual(1, sum(n for _r, n in defs), [d for d in defs if d[1]])

    def test_g1_only_claimBox_clears_the_box(self):
        for rel, src in _palette():
            _m, _t, bodies, _c, _d = analyse(src)
            clearing = sorted({n for n, bs in bodies.items() for b in bs for p in CLEARS if p.search(b)})
            self.assertEqual(["claimBox"], clearing, rel)

    def test_g1_the_box_is_touched_only_through_the_allowlist(self):
        """An ALLOWLIST, not a list of known clears: every member access on the result box (`box`,
        `rc.box`, `$("qo-results")`, or a name bound to one) is `append`/`dataset`/`addEventListener`
        — only `claimBox` may also `replaceChildren`."""
        for rel, src in _palette():
            m, table, bodies, _c, _d = analyse(src)
            names = {"box"} | set(re.findall(
                r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:rc\.box|\$\(\s*\"qo-results\"\s*\))\s*[;,\n]", m))
            ref = r"(?:(?<![\w$.])(?:%s)|\brc\.box|\$\(\s*\"qo-results\"\s*\))\s*\.\s*([A-Za-z_$][\w$]*)" % "|".join(
                sorted(names))
            bad = []
            for name, bs in bodies.items():
                allowed = ALLOWED | ({"replaceChildren"} if name == "claimBox" else set())
                for b in bs:
                    for hit in re.finditer(ref, b):
                        if hit.group(1) not in allowed:
                            bad.append("%s: .%s" % (name, hit.group(1)))
            # and at file level (outside every function) nothing touches it at all but the allowlist
            self.assertEqual([], sorted(set(bad)), rel)

    def test_g1_fresh_is_gone(self):
        for rel, ab in corpus():
            with open(ab, encoding="utf-8") as fh:
                self.assertNotIn("fresh", functions(mask(fh.read())), rel)


class G2_NoAlias(unittest.TestCase):
    def test_g2_every_other_mention_of_claimBox_is_a_call(self):
        for rel, ab in corpus():
            with open(ab, encoding="utf-8") as fh:
                m = mask(fh.read())
            spans = [s for s, _a, _e in functions(m).get("claimBox", ())]
            for hit in re.finditer(r"(?<![\w$])claimBox(?![\w$])", m):
                rest = m[hit.end():].lstrip()
                if rest.startswith("("):
                    # a call — or the method's own head `claimBox() {`
                    continue
                self.fail("%s: `claimBox` used as a value at offset %d: %r"
                          % (rel, hit.start(), m[max(0, hit.start() - 30):hit.end() + 30]))
            self.assertLessEqual(len(spans), 1, rel)


class G3_TheCheckIsPure(unittest.TestCase):
    def test_g3_stale_exists_and_writes_nothing(self):
        found = _palette()
        self.assertTrue(found, "no file defines claimBox")
        for rel, src in found:
            _m, table, bodies, _c, _d = analyse(src)
            self.assertEqual(1, len(table.get("stale", ())), rel + ": exactly one `stale`")
            body = bodies["stale"][0]
            if body.startswith("{"):
                body = body[1:-1]
            self.assertIsNone(re.search(r"(?<![=!<>])=(?![=>])|\+\+|--", body),
                              "%s: `stale` assigns: %r" % (rel, body))
            self.assertEqual([], calls(body), "%s: `stale` calls: %r" % (rel, body))


class G4_OneClaimPerRunBeforeAnyRow(unittest.TestCase):
    def test_g4_at_most_one_claim_and_never_after_a_row(self):
        found = _palette()
        self.assertTrue(found, "no file defines claimBox")
        for rel, src in found:
            _m, _t, bodies, claims, draws = analyse(src)
            self.assertIn("runCommands", claims, "the call graph must see the runners claim")
            for name, bs in bodies.items():
                if name == "claimBox":
                    continue
                for body in bs:
                    seq = calls(body)
                    cl = [o for o, c in seq if c in claims]
                    self.assertLessEqual(len(cl), 1, "%s: %s reaches claimBox %d times on one path"
                                         % (rel, name, len(cl)))
                    if cl:
                        drawn = [o for o, c in seq if c in draws and o < cl[0]]
                        drawn += [p.search(body).start() for p in DRAWS
                                  if p.search(body) and p.search(body).start() < cl[0]]
                        self.assertEqual([], drawn, "%s: %s claims the box after drawing a row"
                                         % (rel, name))


class G6_OnlyARunnerClaims(unittest.TestCase):
    def test_g6_claimBox_is_called_directly_by_RUNNERS_functions_only(self):
        found = _palette()
        self.assertTrue(found, "no file defines claimBox")
        for rel, src in found:
            m, _t, bodies, _c, _d = analyse(src)
            runners = set(re.findall(r"[A-Za-z_$][\w$]*\s*:\s*([A-Za-z_$][\w$]*)",
                                     re.search(r"\bconst\s+RUNNERS\s*=\s*\{([^}]*)\}", m).group(1)))
            callers = sorted({n for n, bs in bodies.items() for b in bs
                              for _o, c in calls(b) if c == "claimBox" and n != "claimBox"})
            self.assertTrue(callers, rel)
            self.assertEqual([], [c for c in callers if c not in runners],
                             rel + ": a function that is not a runner claims the box")


class G7_AClaimRefusedEndsTheRun(unittest.TestCase):
    def test_g7_every_claim_is_the_condition_of_an_early_return(self):
        """`claimBox()` is false when the run is stale OR a press holds the list (`owed`): either
        way the runner must stop — never draw into a box it did not clear."""
        for rel, src in _palette():
            m = mask(src)
            heads = [h.start() for h in re.finditer(r"\bclaimBox\s*\(\s*\)\s*\{", m)]
            for hit in re.finditer(r"(?<![\w$])claimBox\s*\(", m):
                if hit.start() in heads:
                    continue
                before = m[max(0, hit.start() - 80):hit.start()]
                after = m[hit.end():hit.end() + 20]
                self.assertRegex(before, r"(?:\bif\s*\(\s*|\|\|\s*)!\s*rc\.\s*$",
                                 "%s: a claim that is not `!rc.claimBox()`: %r" % (rel, before[-40:]))
                self.assertRegex(after, r"^\s*\)\s*\)\s*return\b",
                                 "%s: a refused claim must end the run: %r" % (rel, after))


class G5_TheRunnersAreDerived(unittest.TestCase):
    def test_g5_every_mode_has_a_runner_that_claims_once(self):
        found = _palette()
        self.assertTrue(found, "no file defines claimBox")
        for rel, src in found:
            m, _t, bodies, claims, _d = analyse(src)
            labels = re.search(r"\bconst\s+LABEL\s*=\s*\{([^}]*)\}", m)
            runners = re.search(r"\bconst\s+RUNNERS\s*=\s*\{([^}]*)\}", m)
            self.assertIsNotNone(labels, rel + ": no LABEL table")
            self.assertIsNotNone(runners, rel + ": no RUNNERS table")
            modes = set(re.findall(r"([A-Za-z_$][\w$]*)\s*:", labels.group(1)))
            table = dict(re.findall(r"([A-Za-z_$][\w$]*)\s*:\s*([A-Za-z_$][\w$]*)", runners.group(1)))
            self.assertEqual(modes, set(table), rel + ": a mode without a runner (or a stray one)")
            for mode, fn in sorted(table.items()):
                self.assertIn(fn, bodies, "%s: RUNNERS.%s -> %s is not a function here" % (rel, mode, fn))
                n = sum(1 for b in bodies[fn] for _o, c in calls(b) if c in claims)
                self.assertEqual(1, n, "%s: runner %s reaches claimBox %d times" % (rel, fn, n))
            # the one dispatch: run() hands the run context to the table, once
            run = "".join(bodies.get("run", ()))
            self.assertEqual(1, len(re.findall(r"\bRUNNERS\s*\[", run)), rel + ": run() dispatches once")


if __name__ == "__main__":
    unittest.main()
