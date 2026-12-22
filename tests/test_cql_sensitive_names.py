"""0.0.32 CQL — no shipped identifier reads as private data to CodeQL, and the key notice names, never values
(CodeQL `py/clear-text-logging-sensitive-data`, alert #3693).

#3693's source was a NAME: CodeQL's `maybePrivate()` heuristic (SensitiveDataHeuristics.qll, financial data) matches
`billing`, so the call `billing_overrides()` (now `login_overrides()`) was a source and the variable NAMES it returns were "private data" once
printed. THE CLASS: every identifier in shipped `src/` (definition, argument, name, attribute, import alias) is checked
against that regex, minus CodeQL's own `notSensitiveRegexp`; any hit reds. The secret/password/id families are not
linted here (mokata handles secrets on purpose); the armed CodeQL gate is their control.
"""
import ast
import io
import os
import re
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import _support

from mokata import billing_env as B
from mokata.cli_commands import explain as CE

SRC = os.path.join(_support.REPO, "src")
SENTINEL = "sk-ant-SENTINEL-cql-must-never-surface-9876543210"

# CodeQL shared/concepts/.../SensitiveDataHeuristics.qll, maybePrivate() and notSensitiveRegexp(), transcribed.
MAYBE_PRIVATE = re.compile(
    r"(?is).*("
    r"social.?security|employer.?identification|national.?insurance|resident.?id|"
    r"passport.?(num|no)|([_-]|\b)ssn([_-]|\b)|"
    r"post.?code|zip.?code|home.?addr|"
    r"(mob(ile)?|home).?(num|no|tel|phone)|(tel|fax|phone).?(num|no)|telephone|"
    r"emergency.?contact|"
    r"latitude|longitude|nationality|"
    r"(credit|debit|bank|visa).?(card|num|no|acc(ou)?nt)|(card|acc(ou)?nt).?(no|num|credit)|routing.?num|"
    r"salary|billing|beneficiary|credit.?(rating|score)|([_-]|\b)(ccn|cvv|iban)([_-]|\b)|"
    r"security.?code|"
    r"birth.?da(te|y)|da(te|y).?(of.?)?birth|gender|([_-]|\b)sex([_-]|\b)|"
    r"medical|(health|care).?plan|healthkit|appointment|prescription|patient.?(id|record)|"
    r"blood.?(type|alcohol|glucose|pressure)|heart.?(rate|rhythm)|body.?(mass|fat)|"
    r"menstrua|pregnan|insulin|inhaler|"
    r"employ(er|ee)|spouse|maiden.?name|"
    r"mac.?addr"
    r").*")
NOT_SENSITIVE = re.compile(
    r"(?is).*([^\w$.-]|redact|censor|obfuscate|hash|md5|sha|random|(?<!unen)crypt|(?<!un)encode|"
    r"certain|concert|secretar|wildcard|coauthor|account(ant|ab|ing|ed)|(?<!pro)file|path|([_-]|\b)url).*")


def _identifiers(tree):
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield n.lineno, n.name
        elif isinstance(n, ast.Name):
            yield n.lineno, n.id
        elif isinstance(n, ast.Attribute):
            yield n.lineno, n.attr
        elif isinstance(n, ast.arg):
            yield n.lineno, n.arg
        elif isinstance(n, ast.keyword) and n.arg:
            yield getattr(n, "lineno", 0), n.arg
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                yield n.lineno, (a.asname or a.name).split(".")[-1]


def private_names(source, rel="<src>"):
    return sorted({(rel, line, name) for line, name in _identifiers(ast.parse(source))
                   if MAYBE_PRIVATE.fullmatch(name) and not NOT_SENSITIVE.fullmatch(name)})


class NoShippedNameReadsAsPrivateData(unittest.TestCase):

    def test_no_identifier_in_shipped_code_matches_codeqls_private_heuristic(self):
        seen, bad = 0, []
        for rel, path in _support.iter_files(SRC, _support.SHIPS):
            if not rel.endswith(".py"):
                continue
            with open(path, encoding="utf-8") as fh:
                bad += private_names(fh.read(), rel)
            seen += 1
        self.assertGreater(seen, 400, "the corpus door handed over too few modules to mean anything")
        self.assertEqual([], bad)

    def test_the_detector_sees_each_identifier_shape(self):
        for src in ("def billing_overrides():\n    pass\n", "BILLING = 1\n", "x.salary\n",
                    "def f(home_addr):\n    pass\n", "from m import billing_x\n", "f(card_no=1)\n"):
            with self.subTest(src=src):
                self.assertEqual(1, len(private_names(src)))
        for src in ("def login_overrides():\n    pass\n", "profile_path = 1\n", "billing_hash = 1\n"):
            with self.subTest(src=src):
                self.assertEqual([], private_names(src))


class TheNoticeNamesNeverValues(unittest.TestCase):

    def test_the_overrides_are_named_in_precedence_order_blank_is_nothing(self):
        env = {"ANTHROPIC_API_KEY": SENTINEL, "ANTHROPIC_AUTH_TOKEN": SENTINEL}
        self.assertEqual(["ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"], B.login_overrides(env))
        self.assertEqual([], B.login_overrides({"ANTHROPIC_API_KEY": "  "}))
        self.assertEqual(("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"), B.LOGIN_OVERRIDE_ENV)

    def test_explain_prints_the_name_and_never_the_value(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), \
                mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": SENTINEL}):
            rc = CE.cmd_explain(mock.Mock(path=_support.REPO, target=["live"]))
        self.assertEqual(0, rc)
        self.assertIn("ANTHROPIC_API_KEY", err.getvalue())
        self.assertNotIn(SENTINEL, out.getvalue() + err.getvalue())

    def test_explain_says_nothing_when_no_override_is_set(self):
        clean = {k: v for k, v in os.environ.items() if k not in B.LOGIN_OVERRIDE_ENV}
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err), mock.patch.dict(os.environ, clean, clear=True):
            rc = CE.cmd_explain(mock.Mock(path=_support.REPO, target=["live"]))
        self.assertEqual(0, rc)
        self.assertNotIn("ANTHROPIC_", err.getvalue())


if __name__ == "__main__":
    unittest.main()
