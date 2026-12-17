"""SX-4 (0.0.31 H3) — the user-read string corpus, derived from WHAT SHIPS, and its grading.

Surfaces (each graded string is attributed to the shipped file it lives in):
  py      every non-docstring `str` constant in `src/mokata/**/*.py` (f-string literal parts too)
  md      every shipped `src/mokata/skills/**/*.md` and `src/mokata/templates/**/*.md`
  mcp     every MCP tool docstring (docstrings are not py constants, so graded here)
  html    `src/mokata/ide/static/**/*.html` text and attribute values
  js      every assignment to an IDE text sink in `src/mokata/ide/static/**/*.js` outside `vendor/`
          (`textContent`, `.title`, `placeholder`, `innerHTML`, `createTextNode(`, and
          `setAttribute("aria-label"|"title"|"placeholder", …)`); a sink whose right side is not a
          literal is NOT graded and must be listed in `_sx4_allowed.tsv` as `non-literal`, so every
          sink is either graded or named.

The walk goes through M0's door (`_support.iter_files`, corpus SHIPS). The detector is
`mokata.jargon.internal_identifiers(text, strict=True)`, graded on `jargon.SX4_KINDS`.
"""
from __future__ import annotations

import ast
import os
import re
from html.parser import HTMLParser
from typing import Dict, Iterable, List, Tuple

import _support

ALLOW_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_sx4_allowed.tsv")
NON_LITERAL = "non-literal"

_SINK = re.compile(
    r"(?:\.(?:textContent|title|placeholder|innerHTML)\s*(?:\+?=)(?!=)\s*(?P<a>[^;\n]+))"
    r"|(?:createTextNode\(\s*(?P<b>[^;\n]+?)\)\s*[;),]?)"
    r"|(?:setAttribute\(\s*[\"'](?:aria-label|title|placeholder)[\"']\s*,\s*(?P<c>[^;\n]+?)\)\s*[;,]?)")
_LITERAL = re.compile(r"""^\s*(?:"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`)\s*[),;]*\s*$""")


def _py_strings(text: str) -> Iterable[str]:
    tree = ast.parse(text)
    docs = set()
    for nd in ast.walk(tree):
        if isinstance(nd, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and nd.body \
                and isinstance(nd.body[0], ast.Expr) and isinstance(nd.body[0].value, ast.Constant):
            docs.add(id(nd.body[0].value))
    for nd in ast.walk(tree):
        if isinstance(nd, ast.Constant) and isinstance(nd.value, str) and id(nd) not in docs:
            yield nd.value


class _HtmlText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: List[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        self.out.extend(v for _k, v in attrs if v)

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.out.append(data)


def js_sinks(text: str) -> Tuple[List[str], List[str]]:
    """(literal sink texts, non-literal sink sites) of one JS file."""
    lit, non = [], []
    for m in _SINK.finditer(text):
        rhs = (m.group("a") or m.group("b") or m.group("c") or "").strip()
        if _LITERAL.match(rhs):
            body = rhs.strip().rstrip("),; ")
            lit.append(re.sub(r"\$\{[^}]*\}", " ", body[1:-1]))
        else:
            non.append(" ".join(m.group(0).split()))
    return lit, non


def corpus(root: str = _support.REPO) -> Tuple[Dict[str, List[Tuple[str, str]]], Dict[str, List[str]]]:
    """({surface: [(file, text)]}, {file: [non-literal js sink site]})."""
    out: Dict[str, List[Tuple[str, str]]] = {"py": [], "md": [], "mcp": [], "html": [], "js": []}
    non: Dict[str, List[str]] = {}
    pkg = root.rstrip("/\\") + "/src/mokata"
    for rel, ab in _support.iter_files(os.path.join(root, "src", "mokata"), corpus=_support.SHIPS):
        f = "src/mokata/" + rel
        if rel.endswith(".py"):
            with open(ab, encoding="utf-8") as fh:
                out["py"].extend((f, s) for s in _py_strings(fh.read()))
        elif rel.endswith(".md") and (rel.startswith("skills/") or rel.startswith("templates/")):
            with open(ab, encoding="utf-8") as fh:
                out["md"].append((f, fh.read()))
        elif rel.startswith("ide/static/") and "/vendor/" not in "/" + rel and rel.endswith(".html"):
            p = _HtmlText()
            with open(ab, encoding="utf-8") as fh:
                p.feed(fh.read())
            out["html"].extend((f, t) for t in p.out)
        elif rel.startswith("ide/static/") and "/vendor/" not in "/" + rel and rel.endswith(".js"):
            with open(ab, encoding="utf-8") as fh:
                lit, nl = js_sinks(fh.read())
            out["js"].extend((f, t) for t in lit)
            if nl:
                non[f] = nl
    del pkg
    from mokata.mcp import tiers, tools_read, tools_write  # noqa: F401
    from mokata.mcp.registry import TOOLS
    for t in TOOLS:
        f = t.fn.__module__.replace(".", "/") + ".py"
        out["mcp"].append(("src/" + f, t.fn.__doc__ or ""))
    return out, non


def hits(surfaces: Dict[str, List[Tuple[str, str]]]) -> List[Tuple[str, str, str]]:
    """Every graded hit as (token, file, kind)."""
    from mokata.jargon import SX4_KINDS, internal_identifiers
    found = []
    for items in surfaces.values():
        for f, text in items:
            for kind, tok, _col in internal_identifiers(text, strict=True):
                if kind in SX4_KINDS:
                    found.append((tok, f, kind))
    return found


def grade(surfaces, non, allowed) -> Dict[str, list]:
    """Every way the corpus and the allow file disagree, by failure kind (empty lists = clean).

    unallowed     a graded hit whose (token, file) has no allow row
    stale         an allow row whose token no longer occurs in its file
    unlisted_sink a non-literal sink site with no `non-literal` row (count-checked: a multiset)
    stale_sink    a `non-literal` row naming a site that no longer exists
    not_a_surface an allow row whose surface is not a corpus file"""
    import collections
    files = {f for items in surfaces.values() for f, _t in items} | set(non)
    found = {(t, f) for t, f, _k in hits(surfaces)}
    rows = {(t, f) for t, f, _r in allowed if t != NON_LITERAL}
    want = collections.Counter((f, s) for f, sites in non.items() for s in sites)
    have = collections.Counter((f, r) for t, f, r in allowed if t == NON_LITERAL)
    return {
        "unallowed": sorted(found - rows),
        "stale": sorted(rows - found),
        "unlisted_sink": sorted((want - have).elements()),
        "stale_sink": sorted((have - want).elements()),
        "not_a_surface": sorted({f for _t, f, _r in allowed} - files),
    }


def load_allowed(path: str = ALLOW_FILE) -> List[Tuple[str, str, str]]:
    rows = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if not line or line.startswith("#"):
                continue
            tok, surface, reason = line.split("\t")
            rows.append((tok, surface, reason))
    return rows
