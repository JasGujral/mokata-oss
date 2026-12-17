"""0.0.31 X2b (SX-9, J15, D26): no new file over 1,500 lines, no new function over 100, anywhere in `src/`,
`scripts/`, `tests/` Python, and no authored IDE JS file over 1,500 lines.

THE RULE, derived and never typed. The corpus is what git tracks (`_support.iter_files`, M0's door), read as
bytes. A file's length is the count of `\\n` (+1 when the last line lacks one): `splitlines()` would count a form
feed or a lone `\\r` as a line and so disagree with the editor, with `wc -l` and with `ast` (S5). A function's
length is `end_lineno - lineno + 1`, decorators excluded, nested functions measured on their own (so are
methods). 1,500 and 100 are legal; 1,501 and 101 are red. JS is measured by file length only (D26): its
functions are not measured.

THE LEDGER, `tests/_size_ledger.tsv`, is shrink-only and holds the offenders that exist today:

  file<TAB>path<TAB>ceiling   the file may not exceed its ceiling. The 4 hot files carry base + 250 (J15, the whole
                              release's allowance for every feature lane together); the oversized files nobody
                              edits carry their size. A row whose file is at or under 1,500, or gone, is STALE and
                              red: a split deletes its row in the same commit.
  func<TAB>path<TAB>qualname  a function over 100 that exists today. No length rule (D26): it may grow. A row whose
                              function is at or under 100, or gone, is STALE and red; an unlisted offender is red;
                              the row count may not exceed the header `total`.
  total<TAB>N                 the func-row count at X2b's base. Raising it is a visible edit, never an accident.

A planted offender must red, so every rule below is also fed a synthetic corpus (doc 85 §7i): once the real tree
is clean the sweep would otherwise grade nothing.
"""

import ast
import os
import unittest

import _support

LIMIT_FILE = 1500
LIMIT_FUNC = 100

#: The measured roots. `.py` under the first three; authored `.js` (file length only) under the IDE's static dir.
PY_ROOTS = ("src", "scripts", "tests")
JS_ROOT = "src/mokata/ide/static"
JS_PREFIX = "/".join((JS_ROOT, ""))
JS_VENDOR = "vendor"

LEDGER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_size_ledger.tsv")


# ---------------------------------------------------------------------------------------------
# measuring (pure functions over supplied bytes, so a test hands them a planted offender)
# ---------------------------------------------------------------------------------------------

def line_count(data):
    """`\\n` count, +1 when the final line has no terminator. `data` is bytes."""
    if not data:
        return 0
    return data.count(b"\n") + (0 if data.endswith(b"\n") else 1)


def function_lengths(data):
    """`{qualname: length}` for every function in the Python source `data`, nested ones included.

    The qualname is the dotted chain of enclosing `def`/`class` names. Two functions with one qualname in one file
    (an `if`/`else` pair of definitions) keep the LONGER; the ledger keys on the name."""
    out = {}

    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = prefix + child.name
                length = child.end_lineno - child.lineno + 1
                out[name] = max(length, out.get(name, 0))
                walk(child, name + ".")
            elif isinstance(child, ast.ClassDef):
                walk(child, prefix + child.name + ".")
            else:
                walk(child, prefix)

    walk(ast.parse(data), "")
    return out


def measure(entries):
    """`entries` = iterable of `(rel_posix, bytes)`. Returns `(files, funcs)`: `{rel: lines}` for every measured
    file, `{(rel, qualname): length}` for every function of every `.py` file. `.js` files under vendor are not
    in the corpus; a `.js` file contributes its length only."""
    files, funcs = {}, {}
    for rel, data in entries:
        files[rel] = line_count(data)
        if rel.endswith(".py"):
            for name, length in function_lengths(data).items():
                funcs[(rel, name)] = length
    return files, funcs


def in_scope(rel):
    parts = rel.split("/")
    if rel.endswith(".py"):
        return parts[0] in PY_ROOTS
    if rel.endswith(".js"):
        return rel.startswith(JS_PREFIX) and JS_VENDOR not in parts
    return False


def corpus_entries():
    """The live corpus: every tracked in-scope file, as `(rel, bytes)`. Through M0's door, never a walk."""
    # TRACKED: the size rule binds the repo itself, internal scripts included; SHIPS would drop them.
    for rel, ab in _support.iter_files(_support.REPO, _support.TRACKED):
        if in_scope(rel):
            with open(ab, "rb") as fh:
                yield rel, fh.read()


# ---------------------------------------------------------------------------------------------
# the ledger
# ---------------------------------------------------------------------------------------------

def parse_ledger(text):
    """`(total, file_rows, func_rows)`: `{path: ceiling}`, `{(path, qualname)}`. Comments (`#`) and blanks skipped.
    A malformed row raises, so a typo cannot silently remove a row."""
    total, file_rows, func_rows = None, {}, set()
    for n, raw in enumerate(text.splitlines(), 1):
        if not raw.strip() or raw.lstrip()[:1] == "#":
            continue
        cols = raw.split("\t")
        kind = cols[0]
        if kind == "total" and len(cols) == 2 and total is None:
            total = int(cols[1])
        elif kind == "file" and len(cols) == 3 and cols[1] not in file_rows:
            file_rows[cols[1]] = int(cols[2])
        elif kind == "func" and len(cols) == 3 and (cols[1], cols[2]) not in func_rows:
            func_rows.add((cols[1], cols[2]))
        else:
            raise ValueError("%s:%d: malformed or duplicate ledger row: %r" % (LEDGER, n, raw))
    if total is None:
        raise ValueError("ledger has no `total` row")
    return total, file_rows, func_rows


def violations(files, funcs, ledger):
    """Every way the measured corpus breaks the rule or the ledger, as readable strings. Empty = green."""
    total, file_rows, func_rows = ledger
    bad = []
    for rel, n in sorted(files.items()):
        if n <= LIMIT_FILE:
            continue
        if rel not in file_rows:
            bad.append("%s is %d lines (limit %d) and is not on the ledger: split it (a pure move) rather than "
                       "ledger it" % (rel, n, LIMIT_FILE))
        elif n > file_rows[rel]:
            bad.append("%s is %d lines, over its ledger ceiling %d: move code out of it (a pure move with X2b's "
                       "proof) or cite a ruling" % (rel, n, file_rows[rel]))
    for rel, ceiling in sorted(file_rows.items()):
        if rel not in files:
            bad.append("STALE file row: %s is gone from the corpus; delete its row" % rel)
        elif files[rel] <= LIMIT_FILE:
            bad.append("STALE file row: %s is %d lines (<= %d); delete its row" % (rel, files[rel], LIMIT_FILE))
    for (rel, name), n in sorted(funcs.items()):
        if n > LIMIT_FUNC and (rel, name) not in func_rows:
            bad.append("%s:%s is %d lines (limit %d) and is not on the ledger: extract a helper" % (
                rel, name, n, LIMIT_FUNC))
    for rel, name in sorted(func_rows):
        n = funcs.get((rel, name))
        if n is None:
            bad.append("STALE func row: %s:%s is gone; delete its row (rows change key only in a pure-move commit)"
                       % (rel, name))
        elif n <= LIMIT_FUNC:
            bad.append("STALE func row: %s:%s is %d lines (<= %d); delete its row" % (rel, name, n, LIMIT_FUNC))
    if len(func_rows) > total:
        bad.append("the ledger holds %d func rows but its header total is %d: it is shrink-only" % (
            len(func_rows), total))
    return bad


def _src(*, lines=0, funcs=()):
    """A synthetic Python module: `lines` filler comment lines, then each `(name, body_lines)` function whose whole
    definition (def line included) is exactly `body_lines` long."""
    out = ["# filler\n"] * lines
    for name, n in funcs:
        out.append("def %s():\n" % name)
        out.extend(["    pass\n"] * (n - 1))
    return "".join(out).encode()


LEDGER_EMPTY = (0, {}, set())


# ---------------------------------------------------------------------------------------------
# S1 — the limits, both edges, and the planted offender
# ---------------------------------------------------------------------------------------------

class TheLimits(unittest.TestCase):
    def grade(self, entries, ledger=LEDGER_EMPTY):
        files, funcs = measure(entries)
        return violations(files, funcs, ledger)

    def test_1500_lines_is_legal_and_1501_is_red(self):
        self.assertEqual(self.grade([("src/m.py", _src(lines=1500))]), [])
        bad = self.grade([("src/m.py", _src(lines=1501))])
        self.assertEqual(len(bad), 1)
        self.assertIn("src/m.py is 1501 lines", bad[0])

    def test_100_lines_is_legal_and_101_is_red(self):
        self.assertEqual(self.grade([("src/m.py", _src(funcs=[("f", 100)]))]), [])
        bad = self.grade([("src/m.py", _src(funcs=[("f", 101)]))])
        self.assertEqual(len(bad), 1)
        self.assertIn("src/m.py:f is 101 lines", bad[0])

    def test_a_js_file_over_1500_is_red_and_1500_is_legal(self):
        self.assertEqual(self.grade([("/".join((JS_ROOT, "a.js")), b"x\n" * 1500)]), [])
        self.assertEqual(len(self.grade([("/".join((JS_ROOT, "a.js")), b"x\n" * 1501)])), 1)

    def test_js_functions_are_not_measured(self):
        body = b"function f() {\n" + b"  x();\n" * 400 + b"}\n"
        self.assertEqual(self.grade([("/".join((JS_ROOT, "a.js")), body)]), [])

    def test_a_planted_offender_in_each_python_root_reds(self):
        for root in PY_ROOTS:
            with self.subTest(root=root):
                self.assertTrue(self.grade([("/".join((root, "big.py")), _src(lines=1501))]))
                self.assertTrue(self.grade([("/".join((root, "fat.py")), _src(funcs=[("f", 101)]))]))

    def test_a_method_and_a_nested_function_are_measured_on_their_own(self):
        method = b"class C:\n    def m(self):\n" + b"        pass\n" * 100
        self.assertEqual(function_lengths(method), {"C.m": 101})
        nested = b"def outer():\n    def inner():\n" + b"        pass\n" * 100 + b"    return inner\n"
        got = function_lengths(nested)
        self.assertEqual(got["outer.inner"], 101)
        self.assertEqual(got["outer"], 103)

    def test_a_decorator_is_not_part_of_the_function(self):
        src = b"@dec\n@dec\ndef f():\n" + b"    pass\n" * 99
        self.assertEqual(function_lengths(src), {"f": 100})

    def test_an_async_function_is_measured(self):
        self.assertEqual(function_lengths(b"async def f():\n" + b"    pass\n" * 100), {"f": 101})


# ---------------------------------------------------------------------------------------------
# S2 — ceilings; a ledgered function may grow
# ---------------------------------------------------------------------------------------------

class TheCeilings(unittest.TestCase):
    def grade(self, entries, ledger):
        files, funcs = measure(entries)
        return violations(files, funcs, ledger)

    def test_a_ledgered_file_may_reach_its_ceiling_and_not_pass_it(self):
        ledger = (0, {"src/hot.py": 1750}, set())
        self.assertEqual(self.grade([("src/hot.py", _src(lines=1750))], ledger), [])
        bad = self.grade([("src/hot.py", _src(lines=1751))], ledger)
        self.assertEqual(len(bad), 1)
        self.assertIn("over its ledger ceiling 1750", bad[0])

    def test_a_ledgered_function_may_grow_with_no_length_rule(self):
        ledger = (1, {}, {("src/m.py", "f")})
        for n in (101, 150, 500):
            self.assertEqual(self.grade([("src/m.py", _src(funcs=[("f", n)]))], ledger), [], n)

    def test_a_row_of_one_path_does_not_license_another(self):
        ledger = (1, {}, {("src/m.py", "f")})
        self.assertTrue(self.grade([("src/other.py", _src(funcs=[("f", 150)]))], ledger))
        self.assertTrue(self.grade([("src/m.py", _src(funcs=[("g", 150)]))], ledger))
        both = self.grade([("src/m.py", _src(funcs=[("f", 150), ("g", 150)]))], ledger)
        self.assertEqual(len(both), 1)
        self.assertIn("g", both[0])


# ---------------------------------------------------------------------------------------------
# S3 — ledger hygiene
# ---------------------------------------------------------------------------------------------

class TheLedgerHygiene(unittest.TestCase):
    def grade(self, entries, ledger):
        files, funcs = measure(entries)
        return violations(files, funcs, ledger)

    def test_a_func_row_whose_function_was_cut_to_100_is_stale(self):
        ledger = (1, {}, {("src/m.py", "f")})
        bad = self.grade([("src/m.py", _src(funcs=[("f", 100)]))], ledger)
        self.assertEqual(len(bad), 1)
        self.assertIn("STALE func row", bad[0])

    def test_a_func_row_whose_function_is_gone_is_stale(self):
        ledger = (1, {}, {("src/m.py", "f")})
        self.assertIn("STALE func row", self.grade([("src/m.py", _src(funcs=[("g", 5)]))], ledger)[0])
        self.assertIn("STALE func row", self.grade([], ledger)[0])

    def test_a_file_row_for_a_file_now_under_the_limit_or_gone_is_stale(self):
        ledger = (0, {"src/m.py": 2000}, set())
        self.assertIn("STALE file row", self.grade([("src/m.py", _src(lines=1500))], ledger)[0])
        self.assertIn("STALE file row", self.grade([], ledger)[0])

    def test_more_func_rows_than_the_header_total_is_red(self):
        ledger = (1, {}, {("src/m.py", "f"), ("src/m.py", "g")})
        bad = self.grade([("src/m.py", _src(funcs=[("f", 150), ("g", 150)]))], ledger)
        self.assertEqual(len(bad), 1)
        self.assertIn("shrink-only", bad[0])

    def test_a_malformed_or_duplicate_row_raises_rather_than_dropping_a_row(self):
        for text in ("total\t1\nfile\tsrc/m.py\n", "total\t1\nfunc\tsrc/m.py\n",
                     "total\t1\nfunc\ta\tb\nfunc\ta\tb\n", "func\ta\tb\n", "total\t1\ntotal\t2\n",
                     "total\t1\nfile\ta\tx\n", "total\t1\nrow\ta\tb\n"):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    parse_ledger(text)

    def test_comments_and_blank_lines_are_skipped(self):
        got = parse_ledger("# c\n\ntotal\t1\n# d\nfile\ta.py\t1600\nfunc\ta.py\tf\n")
        self.assertEqual(got, (1, {"a.py": 1600}, {("a.py", "f")}))


# ---------------------------------------------------------------------------------------------
# S4 / S5 — the walker is not vacuous; the count is newline-based
# ---------------------------------------------------------------------------------------------

class TheCorpusIsReallyMeasured(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entries = list(corpus_entries())
        cls.files, cls.funcs = measure(cls.entries)

    def test_every_root_is_non_empty(self):
        for root in PY_ROOTS:
            self.assertTrue([r for r in self.files if r.startswith("/".join((root, ""))) and r.endswith(".py")], root)
        self.assertTrue([r for r in self.files if r.endswith(".js")])

    def test_tests_and_scripts_are_walked_not_only_src(self):
        self.assertIn("tests/test_x2_size_limits.py", self.files)
        self.assertTrue(any(r.startswith("scripts/") for r in self.files))

    def test_vendor_js_is_excluded_and_authored_js_is_in(self):
        self.assertFalse([r for r in self.files if "/vendor/" in r])
        self.assertGreaterEqual(len([r for r in self.files if r.endswith(".js")]), 30)
        self.assertIn("/".join((JS_ROOT, "app.js")), self.files)

    def test_nested_functions_of_the_real_tree_are_reached(self):
        self.assertTrue([k for k in self.funcs if k[1].count(".") >= 2])

    def test_a_file_outside_the_scope_is_not_measured(self):
        for rel in ("docs/x.py", "bench/ab/harness.py", "src/mokata/ide/static/vendor/a.js", "src/a.txt"):
            self.assertFalse(in_scope(rel), rel)
        for rel in ("src/a.py", "scripts/a.py", "tests/a.py", "src/mokata/ide/static/features/a.js"):
            self.assertTrue(in_scope(rel), rel)

    def test_line_count_is_newline_based_not_splitlines(self):
        self.assertEqual(line_count(b""), 0)
        self.assertEqual(line_count(b"a\n"), 1)
        self.assertEqual(line_count(b"a\nb"), 2)
        self.assertEqual(line_count(b"a\r\nb\r\nc\r\n"), 3)                 # CRLF: one line each
        self.assertEqual(line_count(b"a\x0cb\x0c\nc\n"), 2)                 # form feed is not a line break
        self.assertEqual(line_count(b"a\rb\n"), 1)                          # nor is a lone CR

    def test_the_form_feed_fixture_would_have_fooled_splitlines(self):
        data = (b"x\x0c\n") * 1500
        self.assertEqual(line_count(data), 1500)
        self.assertGreater(len(data.decode().splitlines()), 0)
        self.assertEqual(violations(*measure([("src/m.py", data)]), LEDGER_EMPTY), [])


# ---------------------------------------------------------------------------------------------
# the real tree
# ---------------------------------------------------------------------------------------------

class TheTreeHonoursTheRule(unittest.TestCase):
    def test_no_new_oversized_file_or_function_and_the_ledger_is_exact(self):
        with open(LEDGER, encoding="utf-8") as fh:
            ledger = parse_ledger(fh.read())
        files, funcs = measure(corpus_entries())
        bad = violations(files, funcs, ledger)
        self.assertEqual(bad, [], "\n" + "\n".join(bad))

if __name__ == "__main__":
    unittest.main()
