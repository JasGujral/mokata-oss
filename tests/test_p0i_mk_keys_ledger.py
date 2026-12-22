"""0.0.32 P0I r1 (doc 115 §5, "do not add new globals to window.MK"): the set of `MK.<key>` names the IDE front-end
assigns only shrinks.

THE PREDICATE, derived and never typed: in every first-party script under `src/mokata/ide/static/` (`vendor/`
excluded), a KEY is the name `k` in a code-token run `MK . k <assignment-operator>` (`=`, `||=`, `+=` …, never `==`/`===`;
`window.MK.k = …` and `(MK.k = MK.k || …)` are the same run). Two escapes are keys of their own so they cannot hide a
write: `MK[…] = …` is `<computed>` and `Object.assign(MK, …)` is `<assign>`. The corpus is what ships
(`_support.iter_files`, SHIPS: an uncommitted new file counts).

THE LEDGER, `tests/_mk_keys_ledger.tsv`: one `key` row per assigned key, and `total<TAB>N`.
  K1  an assigned key with no row is red: hand the component what it needs through `ctx` (`ctx.core`), doc 115 §4.3.
  K2  a row whose key is no longer assigned is STALE and red: the key leaves in the commit that removes it.
  K3  rows == total == BASE_TOTAL. Removing a key lowers BASE_TOTAL in the same commit (the red says so); growing it
      means raising a constant in this file, which is a visible edit.
  K4  every rule is also fed a planted corpus, so it keeps grading once the tree is clean.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import os
import unittest

import _js_lex
import _support

STATIC = os.path.join(_support.REPO, "src", "mokata", "ide", "static")
LEDGER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_mk_keys_ledger.tsv")

#: the keys assigned at 0.0.32 P0I r1, measured by `assigned_keys()` below. ONLY EVER LOWERED.
BASE_TOTAL = 173           # 174 at P0I r1; -1 0.0.32 H5c (MK.splitter deleted: the ES-module splitter replaces it)

_ASSIGN_OPS = {"=", "+=", "-=", "*=", "/=", "%=", "**=", "<<=", ">>=", ">>>=", "&=", "|=", "^=", "&&=", "||=", "??="}


def assigned_keys(entries):
    """`entries` = iterable of (rel under static/, text). Returns (set of keys, unreadable files)."""
    keys, bad = set(), []
    for rel, text in entries:
        if rel.startswith("vendor/") or not rel.endswith(".js"):
            continue
        try:
            toks = _js_lex.tokens(text)
        except ValueError as exc:
            bad.append("%s: %s" % (rel, exc))
            continue
        _scan(toks, keys)
    return keys, bad


def _is(t, kind, value):
    return t is not None and t.kind == kind and t.value == value


def _scan(toks, keys):
    n = len(toks)
    at = lambda k: toks[k] if 0 <= k < n else None
    for i, t in enumerate(toks):
        if t.kind != "name" or t.value != "MK":
            continue
        a, b, c = at(i + 1), at(i + 2), at(i + 3)
        if _is(a, "punc", ".") and b is not None and b.kind == "name" and c is not None \
                and c.kind == "punc" and c.value in _ASSIGN_OPS:
            keys.add(b.value)
        elif _is(a, "punc", "["):
            close = _matching_bracket(toks, i + 1)
            after = at(close + 1) if close is not None else None
            if after is not None and after.kind == "punc" and after.value in _ASSIGN_OPS:
                keys.add("<computed>")
        elif _is(at(i - 1), "punc", "(") and _is(at(i - 2), "name", "assign") and _is(at(i - 3), "punc", ".") \
                and _is(at(i - 4), "name", "Object") and _is(a, "punc", ","):
            keys.add("<assign>")


def _matching_bracket(toks, open_at):
    depth = 0
    for k in range(open_at, len(toks)):
        t = toks[k]
        if t.kind == "punc" and t.value == "[":
            depth += 1
        elif t.kind == "punc" and t.value == "]":
            depth -= 1
            if depth == 0:
                return k
    return None


def parse(text):
    """The ledger's (rows, total). A malformed line raises ValueError."""
    rows, total = [], None
    for ln in text.splitlines():
        if not ln.strip() or ln.startswith("#"):
            continue
        parts = ln.split("\t")
        if parts[0] == "total" and len(parts) == 2:
            total = int(parts[1])
        elif len(parts) == 1:
            rows.append(parts[0])
        else:
            raise ValueError("malformed ledger line: %r" % ln)
    if total is None:
        raise ValueError("the ledger has no total line")
    return rows, total


def problems(rows, total, found, base_total):
    out = []
    dup = sorted({r for r in rows if rows.count(r) > 1})
    if dup:
        out.append("K2 duplicate rows: %s" % dup)
    for k in sorted(found - set(rows)):
        out.append("K1 MK.%s is assigned and has no ledger row — give the component what it needs through ctx "
                   "(ctx.core / mokataIDE.provide), never a new window.MK key (doc 115 §5)" % k)
    for r in sorted(set(rows) - found):
        out.append("K2 stale row %s: no script assigns it any more — delete its row and lower BASE_TOTAL" % r)
    if len(rows) != total:
        out.append("K3 the ledger lists %d rows but says total %d" % (len(rows), total))
    if total > base_total:
        out.append("K3 total %d exceeds BASE_TOTAL %d: the set of window.MK keys only shrinks" % (total, base_total))
    elif total < base_total:
        out.append("K3 the ledger shrank to %d: lower BASE_TOTAL to %d in this commit (the ratchet)" % (total, total))
    return out


def _tree():
    entries = []
    for rel, ab in _support.iter_files(STATIC, corpus=_support.SHIPS):
        if rel.endswith(".js"):
            with open(ab, encoding="utf-8") as fh:
                entries.append((rel, fh.read()))
    return entries


class K_TheRealTree(unittest.TestCase):
    def test_k0_every_front_end_file_tokenizes(self):
        _, bad = assigned_keys(_tree())
        self.assertEqual([], bad, "a file the guard cannot read is a red, never a skip")

    def test_k1_k2_k3_the_ledger_is_the_derived_set_and_holds_the_ratchet(self):
        with open(LEDGER, encoding="utf-8") as fh:
            rows, total = parse(fh.read())
        found, _ = assigned_keys(_tree())
        self.assertTrue(found, "the derivation found nothing: it graded nothing")
        self.assertEqual([], problems(rows, total, found, BASE_TOTAL))

    def test_k1_a_key_planted_in_a_panels_mount_reds_against_the_real_ledger(self):
        with open(LEDGER, encoding="utf-8") as fh:
            rows, total = parse(fh.read())
        entries = _tree() + [("features/worktrees.js", "window.mokataIDE.register({panels:[{mount(v,c){"
                              "window.MK.newThing = 1; return {dispose(){}};}}]});")]
        found, _ = assigned_keys(entries)
        out = problems(rows, total, found, BASE_TOTAL)
        self.assertTrue(any(p.startswith("K1 MK.newThing") for p in out), out)


class K4_PlantedCorpora(unittest.TestCase):
    def grade(self, srcs, rows, total, base):
        found, bad = assigned_keys([("f%d.js" % i, s) for i, s in enumerate(srcs)])
        self.assertEqual([], bad)
        return problems(rows, total, found, base)

    def test_k4_a_clean_ledger_is_green(self):
        self.assertEqual([], self.grade(["MK.a = 1; window.MK.b ||= 2;", "(MK.c = MK.c || []).push(1);"],
                                        ["a", "b", "c"], 3, 3))

    def test_k1_a_new_key_reds(self):
        out = self.grade(["MK.a = 1; MK.fresh = 2;"], ["a"], 1, 1)
        self.assertTrue(any(p.startswith("K1 MK.fresh") for p in out), out)

    def test_k1_reads_and_comparisons_are_not_assignments(self):
        self.assertEqual([], self.grade(["if (MK.a == 1 || MK.b === 2) MK.run(); const x = MK.ui.sel = 3;"], [], 0, 0))

    def test_k1_a_computed_write_and_object_assign_are_keys_of_their_own(self):
        out = self.grade(['MK["x" + y] = 1; Object.assign(MK, {z: 1});'], [], 0, 0)
        self.assertTrue(any("<computed>" in p for p in out) and any("<assign>" in p for p in out), out)

    def test_k1_words_in_strings_and_comments_are_not_keys(self):
        self.assertEqual([], self.grade(['// MK.a = 1\nconst s = "MK.b = 2"; const t = `MK.c = ${1}`;'], [], 0, 0))

    def test_k2_a_row_nobody_assigns_is_stale(self):
        out = self.grade(["MK.a = 1;"], ["a", "gone"], 2, 2)
        self.assertTrue(any(p.startswith("K2 stale row gone") for p in out), out)

    def test_k3_growth_reds_even_with_a_matching_total(self):
        out = self.grade(["MK.a = 1; MK.b = 2;"], ["a", "b"], 2, 1)
        self.assertTrue(any("exceeds BASE_TOTAL" in p for p in out), out)

    def test_k3_a_shrink_demands_the_constant_drop_with_it(self):
        out = self.grade(["MK.a = 1;"], ["a"], 1, 2)
        self.assertEqual(["K3 the ledger shrank to 1: lower BASE_TOTAL to 1 in this commit (the ratchet)"], out)

    def test_k3_total_must_count_the_rows(self):
        out = self.grade(["MK.a = 1;"], ["a"], 2, 2)
        self.assertTrue(any("says total 2" in p for p in out), out)

    def test_k0_an_unreadable_file_is_reported_not_skipped(self):
        found, bad = assigned_keys([("broken.js", "function f() { ")])
        self.assertEqual(set(), found)
        self.assertEqual(1, len(bad))


if __name__ == "__main__":
    unittest.main()
