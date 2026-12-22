"""0.0.30 lane A — honest claims (`REVIEW-H1-HONEST-CLAIMS`; TR-2, TR-4, TR-5, IE-6).

THE CONTROL IS NOT A SENTENCE. Three layers, none of them a list a human retypes:

  1. `TheProbesAreTrue` — every atom in `mokata.claims` runs the real code (the PreToolUse verdict, the
     deny rules `harness_setup` writes, the CLI parser, `gate_hook.check_write`, the harness registry, the
     IDE route table) and the text is SELECTED by what it saw. Each probe is driven into BOTH states and the
     wording has to follow.
  2. `TheDocsCarryTheAtoms` — a marked block in a shipped doc equals the atom's render, wherever a later
     restructure puts it; a block with no home, or a home with no block, is red.
  3. `NoFalseFormSurvives` — a denylist of the false forms over the corpus derived from
     `scripts/sync-public.sh` (the mirror boundary), each regex fed a synthetic offender and a clean twin.
     This is the weakest layer (typed phrasings) and is named so; layers 1 and 2 are the control for the
     claims we know. A shipped file that cannot be read is NOT_CHECKABLE, never a pass.

The one command in every failure: `python3 -m mokata.claims --check` (and `--apply`).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)
import _public_counts

from mokata import claims as C

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

#: B's note (internal: not on the mirror, so the class that reads it is guarded by the decorator shape).
_B_NOTE = os.path.join(ROOT, "docs", "build", "archive", "handoff", "0030-design", "B-approval-and-red.md")


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read().replace("\r\n", "\n")


# ===================================================================================== the corpus
#: Everything the mirror ships, read as prose: derived from `scripts/sync-public.sh`'s excludes (the audited
#: reader), then narrowed only by NAME, each with its reason. What counts as TEXT is decided by the file's bytes
#: (valid UTF-8, no NUL), never by a typed list of suffixes: a `.rb` formula, a `.css`, a `.sh` launcher and a
#: file with no suffix are read like a `.md` (verify5 M3). A binary (an image, a video) carries no sentence.
_HISTORY = ("CHANGELOG.md", "RELEASE_NOTES.md", "docs/releases.md", "src/mokata/ide/releases.md")  # dated records; the ide/ one = docs/releases.md's byte copy (h5c_workspace_server w3)
_SKIP_TOP = ("tests", "scripts", "evals", "bench", ".github")   # synthetic offenders / internal tooling / eval prompts / CI comments
_SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", "vendor", "out"}   # `vendor/` = third-party scripts
_SKIP_FILES = ("package-lock.json", ".mutate.lock")        # a lockfile carries no sentence


def _is_build_output(rel_dir, name):
    """0.0.30 W5 F5 - a directory that is BUILD OUTPUT, never shipped from the tree: `*.egg-info` (what
    `pip install -e .` writes into `src/`, carrying the README as a package description) anywhere, and a
    top-level `build/` or `dist/`. The ONE definition: `walk_corpus` and the suffix walk both ask it."""
    return name.endswith(".egg-info") or (not rel_dir and name in ("build", "dist"))
#: The snapshot `scripts/mutate.sh` keeps of the file it is mutating (`<file>.bak`) is a copy of a file that is
#: read in its own place, not a shipped file of its own.
_SKIP_SUFFIXES = (".bak",)
#: Machine-read JSON (a contract, a compatibility table, a certification matrix, a lock): its string values are
#: field descriptions for a program, never text a person is shown. The manifests a reader meets (plugin,
#: marketplace, `package.json`, the MCP entry) are not in this set.
_JSON_DATA = re.compile(r"(?:^|/)mokata/catalog\.json$|(?:contract|compat|matrix|\.lock)\.json$|(?:^|/)[\w.-]*_contract\.json$|(?:^|/)[\w.-]*_compat\.json$")
#: A skill whose text is advice about the user's own application (a framework, a browser, CI), and every
#: skill's `references/` notes: the agent is told how to build or test the user's code, which says nothing about
#: what mokata writes. The mokata-specific text those skills carry (the grounding line, the gates they cite) is
#: rendered from `claims.py` / `skill_contracts.py`, which are read.
_ADVICE_SKILLS = ("api", "backend-nestjs", "browser-testing", "ci-cd", "deprecation", "docs-adr", "frontend-a11y",
                  "frontend-react", "performance")
#: Python is read for the text a person or the model is shown: every string constant, and the docstring of each
#: MCP tool function (`mcp/server.py` hands `fn.__doc__` to the client as the tool's description). A docstring
#: anywhere else is developer text and is not read (a named limit).
_PY_KEYWORDS = ("help", "description", "epilog", "title", "summary", "when_to_use")
_PY_DOC_DIRS = ("src/mokata/mcp/",)


def _is_advice(rel):
    parts = rel.split("/")
    if rel.startswith("src/mokata/skills/"):
        return "references" in parts or (len(parts) > 3 and parts[3] in _ADVICE_SKILLS)
    if rel.startswith("src/mokata/templates/commands/"):
        return parts[-1][:-3] in _ADVICE_SKILLS
    return False


def _is_text_file(path):
    """True when the file's bytes are text: valid UTF-8 with no NUL (read through the whole file, so an image or a
    video is out and a script with an odd suffix is in)."""
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
        if b"\0" in raw:
            return False
        raw.decode("utf-8")
        return True
    except (OSError, UnicodeDecodeError):
        return False


def _excluded_prefixes():
    """The mirror's `--exclude` entries, through the audited reader. On the mirror the script is absent:
    everything there ships, so nothing is excluded."""
    try:
        return _public_counts._mirror_excluded_prefixes(ROOT)
    except _public_counts.MirrorScriptAbsent:
        return frozenset()


def _pruned_dir(rel_dir, d, excluded):
    """True when the directory `rel_dir/d` is never part of the shipped prose corpus."""
    rel = rel_dir + "/" + d if rel_dir else d
    return (d in _SKIP_DIRS or _is_build_output(rel_dir, d)
            or any(rel == e or rel.startswith(e + "/") for e in excluded)
            or (not rel_dir and d in _SKIP_TOP))


def _candidates(root, excluded, unreadable):
    """`(rel, abs)` for every shipped file under `root`, directories pruned by `_pruned_dir`. This repo: the
    door's SHIPS corpus (every shipped file as it is on disk, minus the mirror's excludes), never a disk walk.
    A fixture root a test built: walked, and a directory that cannot be listed is appended to `unreadable`
    (the door's fixture walk has no error channel, and the unreadable-directory grade needs one)."""
    if _support.inside_repo(root):
        for rel, ab in _support.iter_files(root, _support.SHIPS):
            parts = rel.split("/")
            if not any(_pruned_dir("/".join(parts[:i]), parts[i], excluded) for i in range(len(parts) - 1)):
                yield rel, ab
        return

    def onerror(err):
        unreadable.append(_support.posix_rel(err.filename, root))
    for dirpath, dirnames, filenames in os.walk(_support.fixture_root(root), onerror=onerror):
        rel_dir = "" if dirpath == root else _support.posix_rel(dirpath, root)
        dirnames[:] = sorted(d for d in dirnames if not _pruned_dir(rel_dir, d, excluded))
        for name in sorted(filenames):
            yield ((rel_dir + "/" + name) if rel_dir else name), os.path.join(dirpath, name)


def walk_corpus(root, excluded, history=_HISTORY):
    """`(files, unreadable_dirs)`: every shipped text file under `root`. A directory that cannot be listed is
    NOT_CHECKABLE (reported, never skipped silently). `unreadable_dirs` is only ever non-empty for a fixture
    root: this repo is answered from git, which has no directory to fail to list."""
    unreadable = []
    found = []
    for rel, ab in _candidates(root, excluded, unreadable):
        name = rel.rsplit("/", 1)[-1]
        if (rel in history or name in _SKIP_FILES or rel.endswith(_SKIP_SUFFIXES + (".min.js",)) or _JSON_DATA.search(rel)
                or _is_advice(rel) or any(rel == e or rel.startswith(e + "/") for e in excluded)):
            continue
        if rel.endswith((".py", ".js")) and not rel.startswith("src/mokata/"):
            continue
        if not _is_text_file(ab):
            continue
        found.append(rel)
    return sorted(found), sorted(unreadable)


def corpus():
    return walk_corpus(ROOT, _excluded_prefixes())[0]


_INLINE = r"em|strong|b|i|u|code|span|a|small|mark|kbd|sup|sub|abbr|cite|q"
_BLOCK = r"p|br|li|ul|ol|td|th|tr|table|thead|tbody|div|details|summary|h[1-6]|section|label|button"
_TAG_INLINE = re.compile(r"</?(?:" + _INLINE + r")\b[^>]*>", re.I)
_TAG_BLOCK = re.compile(r"</?(?:" + _BLOCK + r")\b[^>]*>", re.I)


def normalise(text):
    """What a reader sees of `text`: tags dropped (a block tag is a space, an inline tag nothing), entities and
    non-breaking spaces and hyphens resolved, markdown emphasis and table pipes flattened."""
    import html as _html
    text = text.replace("\r\n", "\n")
    text = _TAG_BLOCK.sub(" ", _TAG_INLINE.sub("", text))
    text = _html.unescape(text)
    for ch in ("\u00a0", "\u2007", "\u202f"):
        text = text.replace(ch, " ")
    for ch in ("\u2010", "\u2011", "\u2012", "\u00ad"):
        text = text.replace(ch, "-")
    return re.sub(r"\*\*|__", "", text)


def _fold(node):
    """The text of a string expression as the person sees it: a constant, `"a" + "b"`, or an f-string with its
    holes as `{}`; None when the node is anything else (a call, a name)."""
    import ast
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = _fold(node.left), _fold(node.right)
        return a + b if a is not None and b is not None else None
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
    return None


def _py_text(rel, source):
    """The strings of a Python module a person or the model is shown: every string constant over 25 characters
    (messages, previews, help, descriptions) and the docstring of each MCP tool function (`mcp/server.py` sends
    `fn.__doc__` to the client as the tool's description). A string joined with `+`, or an f-string, is read as
    the whole text it makes (a named limit: a `.join`, a `%` and a `.format` are not folded). Every other
    docstring (a module's, a class's, a helper's, a command module's) is developer text and is not read (a named
    limit)."""
    import ast
    tree = ast.parse(source)
    docstrings, shown = set(), set()
    tools = known_names()[2] if rel.startswith(_PY_DOC_DIRS) else frozenset()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body:
            first = n.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                docstrings.add(id(first.value))
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in tools:
                    shown.add(id(first.value))
    out = []
    covered = set()

    def visit(n):
        folded = _fold(n) if isinstance(n, (ast.BinOp, ast.JoinedStr)) else None
        if folded is not None:
            out.append(folded)                  # the whole joined text, and not its pieces
            return
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value) > 25:
            if id(n) in docstrings and id(n) not in shown:
                return
            out.append(n.value)
        for c in ast.iter_child_nodes(n):
            visit(c)
    visit(tree)
    return "\n\n".join(t for t in out if len(t) > 25)


_JS_REGEX_AFTER = set("(,=:[!&|?{};+-*%<>~^")
_JS_REGEX_KEYWORDS = ("return", "typeof", "instanceof", "in", "of", "new", "delete", "void", "throw", "case", "do", "else")


def _js_tokens(source):
    """A small scanner over a script: `[(kind, text)]` where kind is `"str"` (a quoted string, or one stretch of a
    template literal's own text, its `${ ... }` holes shown as `{}`) or `"plus"`. A comment, a regex literal and the
    code inside a `${ ... }` hole are never read as a string of their own, but a string INSIDE a hole is read, and a
    template literal may nest (`${f(`y`)}`), so a backtick is never paired with the next backtick by a regex."""
    out = []
    n = len(source)
    state = {"prev": "", "word": ""}          # the last significant character of code decides regex vs division

    def template(i):
        """From the char after an opening backtick: read the text, recurse into holes; return the index after the
        closing backtick."""
        text = []
        while i < n:
            c = source[i]
            if c == "\\":
                text.append(source[i:i + 2])
                i += 2
            elif c == "`":
                out.append(("str", "".join(text)))
                return i + 1
            elif c == "$" and source.startswith("${", i):
                text.append("{}")
                i = hole(i + 2)
            else:
                text.append(c)
                i += 1
        out.append(("str", "".join(text)))
        return i

    def hole(i):
        """Code up to the `}` that closes a `${`: strings in it are tokens, regexes and comments are skipped."""
        d = 0
        saved = dict(state)
        state.update(prev="(", word="")
        while i < n:
            c = source[i]
            if c == "{":
                d += 1
                i += 1
            elif c == "}":
                if d == 0:
                    state.update(saved)
                    return i + 1
                d -= 1
                i += 1
            else:
                i = step(i)
        return i

    def step(i):
        """Consume one lexical unit of code at `i`; return the next index."""
        c = source[i]
        if c in " \t\r\n":
            return i + 1
        if source.startswith("//", i):
            j = source.find("\n", i)
            return n if j < 0 else j
        if source.startswith("/*", i):
            j = source.find("*/", i + 2)
            return n if j < 0 else j + 2
        if c in "\"'":
            j = i + 1
            while j < n and source[j] != c and source[j] != "\n":
                j += 2 if source[j] == "\\" else 1
            out.append(("str", source[i + 1:j]))
            state.update(prev='"', word="")
            return j + 1
        if c == "`":
            j = template(i + 1)
            state.update(prev="`", word="")
            return j
        if c == "/":
            if state["prev"] == "" or state["prev"] in _JS_REGEX_AFTER or state["word"] in _JS_REGEX_KEYWORDS:
                j, in_class = i + 1, False                  # a regex literal: to the closing slash, flags after
                while j < n and source[j] != "\n":
                    if source[j] == "\\":
                        j += 2
                        continue
                    if source[j] == "[":
                        in_class = True
                    elif source[j] == "]":
                        in_class = False
                    elif source[j] == "/" and not in_class:
                        break
                    j += 1
                state.update(prev=")", word="")
                return j + 1
            state.update(prev="/", word="")
            return i + 1
        if c == "+":
            out.append(("plus", "+"))
            state.update(prev="+", word="")
            return i + 1
        if c.isalnum() or c in "_$":
            j = i
            while j < n and (source[j].isalnum() or source[j] in "_$"):
                j += 1
            state.update(prev="a", word=source[i:j])
            return j
        state.update(prev=c, word="")
        return i + 1

    i = 0
    while i < n:
        i = step(i)
    return out


def _js_text(source):
    """The string literals (over 25 characters) of a script, as `_js_tokens` reads them: what the page says, not its
    comments or its regexes. A template literal is read across lines and when nested, and a `"a" + "b"` join is read
    as the whole text."""
    toks = _js_tokens(source)
    pieces = []
    i = 0
    while i < len(toks):
        kind, text = toks[i]
        if kind != "str":
            i += 1
            continue
        whole, j = text, i
        while j + 2 < len(toks) and toks[j + 1][0] == "plus" and toks[j + 2][0] == "str":
            whole += toks[j + 2][1]
            j += 2
        pieces.append(text)
        if j != i:
            pieces.append(whole)
        i = j + 1
    return "\n\n".join(p for p in pieces if len(p) > 25)


def _json_text(raw):
    """Every string VALUE of a JSON file on its own line, so a one-field edit (a Marketplace `description`) is
    its own sentence and never rides inside the file-wide sentence the raw text would be."""
    import json as _json
    out = []

    def walk(v):
        if isinstance(v, str):
            if len(v) > 25:
                out.append(v)
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    try:
        walk(_json.loads(raw))
    except ValueError:
        return raw
    return "\n".join(out)


_SVG_TEXT = re.compile(r">([^<>]{12,})<")
_COMMENT_LINE = re.compile(r"^\s*(?:#|rem\b|::|//)", re.I)


def _is_prose(rel, raw):
    """A file read as prose (a heading may start with `#`): markup and plain text, with or without a suffix, that
    is not a script. Everything else (a formula, a manifest of requirements, a launcher, a dotfile) is code or
    configuration, where a `#` line is a comment."""
    name = os.path.basename(rel)
    return os.path.splitext(name)[1] in (".md", ".txt", ".html", "") and not name.startswith(".") \
        and not raw.startswith("#!")


def swept_text(rel):
    """The text of `rel` as the sweep reads it (raises OSError / UnicodeDecodeError: NOT_CHECKABLE). Python, scripts
    and stylesheets are read for the strings a person is shown; JSON for its string values; an SVG for its text
    nodes; code and configuration without their comment lines (a comment is never shown); prose as it is."""
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        raw = fh.read()
    if rel.endswith(".py"):
        return _py_text(rel, raw)
    if rel.endswith(".json"):
        return _json_text(raw)
    if rel.endswith((".js", ".ts", ".tsx", ".css")):
        return _js_text(raw)
    if rel.endswith(".svg"):
        return "\n\n".join(m.group(1).strip() for m in _SVG_TEXT.finditer(raw))
    if _is_prose(rel, raw):
        return raw
    return "\n".join(line for line in raw.split("\n") if not _COMMENT_LINE.match(line))


# ================================================================================ the false forms
#: (name, regex, a synthetic offender it must find, a clean twin it must not)
FALSE_FORMS = (
    ("approve-absolute",
     r"(?:cannot|can't|can not|can never|never can|unable to|has no way to|have no way to|no way to) "
     r"(?:self-)?approve (?:its|their|your|what|a write|anything)\b",
     "A model cannot approve its own writes at all.", "A tool call cannot approve itself."),
    ("approve-unable", r"unable to approve", "An agent is unable to approve its own write.",
     "mokata is able to approve nothing by itself"),
    ("no-agent-can-approve", r"\bno (?:agent|model|ai|assistant) can approve",
     "No agent can approve a write it proposed.", "an agent can propose a write"),
    ("self-approval", r"cannot self-approve|can't self-approve|self-approval is (?:impossible|prevented|blocked)",
     "Self-approval is impossible.", "self-approval needs your passphrase"),
    ("sign-off", r"(?:can )?never sign off on (?:its|their) own|never signs off on (?:its|their) own",
     "The agent can never sign off on its own write.", "the agent proposes; you sign off"),
    ("can-never-approve", r"can never approve",
     "a model can never approve its own write", "approval needs a passphrase only you type"),
    ("approvals-agent-cannot-give", r"approvals an agent cannot give itself",
     "### Approvals an agent cannot give itself", "### Who can approve"),
    ("you-cannot-approve", r"you cannot approve (?:it yourself|your own)",
     "(`mokata approve <id>` — you cannot approve it yourself)",
     "you must not approve it yourself — only the user may"),
    ("runs-under", r"runs under\**\s+(?:every agent|all agents|claude code|cursor)",
     "**Runs under** Claude Code, Cursor, Copilot", "Works with eight agents, enforced in one."),
    ("full-enforcement", r"full enforcement in (?!claude code)",
     "Full enforcement in Cursor, Codex and Windsurf.", "Full enforcement in Claude Code while a run is active."),
    ("identical-guarantees", r"identical guarantees|supports every agent|same gates on every",
     "Supports every agent with identical guarantees.", "every agent gets its commands and context"),
    ("every-durable-write-code",
     r"durable writes?(?:\s*(?:\(|[\u2014\u2013-]+)|,\s*whether to)\s*(?:to )?code\b",
     "Every durable write (code, memory, config) is human-gated",
     "mokata's durable writes — memory, config, specs, git actions — are staged"),
    ("durable-write-including-code", r"durable writes?\W{0,6}(?:including|incl\.?|and) code\b",
     "Every durable write — including code — is human-gated.", "every durable write, including a memory edit"),
    ("all-writes-code", r"\ball writes? \((?:code|including)|every write (?:your )?(?:agent|model|assistant) makes",
     "All writes (code, memory, config) need your approval.", "all writes mokata makes through MCP are staged"),
    ("code-changes-gated", r"code (?:changes|edits|writes) (?:are|is) (?:also |too )?(?:human-gated|staged|approved)"
                           r"|human-gated too\b",
     "Code changes are human-gated too.", "code writes are blocked outside the approved spec"),
    ("every-durable-write-to-code", r"every durable write\*{0,2} to memory, code",
     "**Every durable write** to memory, code, config or a remote", "every durable write to memory"),
    ("every-durable-write-whether-code", r"durable writes?,\s*whether to code",
     "every durable write, whether to code, memory, or config, is human-gated",
     "every durable write, whether to memory or config"),
    ("every-write-to-code", r"every write to code, memory, or config is staged",
     "Every write to code, memory, or config is staged and approved",
     "Every write to memory, config, specs, stacks or git by mokata is staged"),
    ("human-gate-every", r"human-gate: every durable write|human-gate every durable write \(code",
     "human-gate: every durable write (code, memory, config) is staged",
     "human-gate: memory, config and spec writes are staged"),
    ("staged-everywhere", r"(?:every|all) durable writes? (?:is|are) (?:staged|human-gated)[^.]{0,40}\bthe model proposes",
     "every durable write is human-gated (the model proposes; you approve)",
     "mokata's own durable writes are human-gated"),
    ("durable-write-promise",
     r"(?:every|all|each|no|any|mokata's(?: own)?)\s+(?:own\s+)?(?:mokata\s+)?durable\s+(?:mokata\s+)?writes?\b[^.]{0,90}?"
     r"(?:human[- ]gated|human[- ]approved|\bstaged\b|human approval|explicit approval|(?:need|require|wait|await)s?\b[^.]{0,20}approval"
     r"|approved by a human|without (?:a |an explicit )?human)"
     r"|durable\s+writes\s+(?:are|is|still|always)\b[^.]{0,40}(?:human[- ]gated|human[- ]approved|approval|staged)"
     r"|a durable write is proposed first",
     "Every durable write is human-gated (preview, then explicit approval).",
     "MCP write proposals are staged for your approval (record tools and CLI writes are not)."),
    ("durable-write-needs-approval", r"durable\s+writes?\s+(?:still\s+)?need\s+your\s+approval",
     "Even if the model is fooled, durable writes still need your approval.",
     "an MCP write proposal waits for your approval"),
    ("approve-paraphrase",
     r"(?:never|not|n't)\s+(?:gets?\s+to|able\s+to|allowed\s+to)\s+(?:sign|approve)"
     r"|no\s+(?:path|way|route)\s+for\s+(?:the\s+)?(?:model|agent|ai)[^.]{0,30}approve",
     "Only you can approve: the agent never gets to sign its own proposals.",
     "approving needs your approval passphrase"),
    ("persists-wait", r"every\s+(?:change|write|edit)\s+(?:mokata|the agent|it)\s+(?:persists|makes|writes)[^.]{0,40}(?:waits|needs|requires)",
     "Every change mokata persists waits for your explicit sign-off.",
     "an MCP proposal waits for your sign-off"),
    ("stays-local-absolute",
     r"(?:stay|stays|remain|remains)\s+on\s+your\s+(?:laptop|machine|computer|device)[^.]{0,20}(?:full stop|always|only)"
     r"|never\s+(?:contacts|talks\s+to|connects\s+to|reaches\s+out\s+to)\s+the\s+(?:internet|network)",
     "Your code and data stay on your laptop, full stop.", "your code stays under .mokata/ in your repo"),
    ("ui-viewer-absolute",
     r"(?:only displays|purely a viewer|only a viewer|just a viewer|cannot modify anything|makes no changes|can't change anything)",
     "The review UI only displays; it cannot modify anything on disk.",
     "the review window edits nothing unless you confirm it"),
    ("read-only-localhost", r"read[- ]?only and localhost", "Read-only and localhost-only. No API key.",
     "Localhost only. No API key."),
    ("window-writes-nothing", r"window writes nothing to the repo",
     "Read-only: the window writes nothing to the repository.",
     "The window shows your repo and does not edit your files."),
    ("never-writes-repo", r"(?:never|does not|doesn't|do not|cannot|can't|no route)\s+writes?\s+(?:anything\s+)?(?:to\s+)?(?:your\s+|the\s+)?repo(?:sitory)?\b",
     "**It never writes to your repository.** The only network call is a PR fetch.",
     "It writes to your repository only when you confirm one of the actions."),
    ("extension-never-writes", r"no code path that writes\.|extension[^.]{0,40}\bnever writes\b|extension is read-only",
     "There is no code path that writes.", "The extension writes only .vscode/mcp.json after you confirm."),
    ("only-network-call", r"only network call",
     "The only network call is a PR fetch you ask for.", "Its network calls are the PR fetch, the update check"),
    ("the-window-is-read-only", r"the window is (?:read[- ]?only|view[- ]only)",
     "The window is READ-ONLY: it shows the working tree", "The window shows the working tree"),
    ("read-only-ide-page", r"(?:read[- ]?only|view[- ]only) (?:review )?(?:window|page)\b",
     "a read-only page on your own machine", "a read-only explorer stays read-only"),
    ("sessions-read-only", r"sessions (?:screen|tab)[^.]{0,80}read[- ]?only|read[- ]?only[^.]{0,40}sessions (?:screen|tab)",
     "the IDE's Sessions screen, re-using the IDE already open for this repo (read-only)",
     "the IDE's Sessions screen; it acts only on a click you confirm"),
    ("ide-near-read-only", r"(?:review window|mokata ide)[^.\n]{0,160}(?:read[- ]?only|view[- ]only)"
                           r"|(?:read[- ]?only|view[- ]only)[^.\n]{0,160}(?:review window|mokata ide)",
     "`mokata ide` is where you check their work, read-only, opened from inside",
     "`mokata ide` is where you check their work; it edits nothing unless you confirm it"),
    ("tty-gated", r"tty-gated approvals|fails closed when it is not run at a terminal|an agent's shell has none",
     "TTY-gated approvals (above)", "an agent can open its own terminal"),
    ("silent-no-op", r"never a silent no-op of a gate",
     "and never a silent no-op of a gate.", "a harness without hooks does not run the gate-guard"),
    ("no-code-until", r"no code is written until",
     "no code is written until that specification passes", "no code is written during a run until"),
    ("under-the-agent-you-use", r"works under the ai coding agent you already use",
     "works under the AI coding agent you already use", "gives each agent its commands and context"),
    ("get-mcp-server", r"get mokata's commands, context and mcp server",
     "Cursor get mokata's commands, context and MCP server, and mokata says",
     "are advisory: no hook runs there"),
    ("ide-never-online", r"the ide never goes (?:online|on ?line)",
     "The IDE never goes online and never installs anything", "the IDE goes online only when you click"),
    ("local-first-absolute",
     r"(?:nothing|no data)\s+(?:ever\s+)?(?:is sent|leaves|egresses)[^.]{0,50}?unless\s+(?:you|a human|someone)\s+(?:explicitly\s+)?wires?\b(?![^.]{0,80}(?:ask|click|request))",
     "Nothing leaves your machine unless you explicitly wire an external service.",
     "nothing leaves this machine unless you wire an external service or ask for a network call"),
    ("no-network-ever", r"no network calls?,? ever|nothing ever leaves (?:your|the) machine|never goes on ?line"
                       r"|nothing (?:leaves|left) your (?:machine|computer)\b(?![^.]{0,90}(?:unless|ask|click|request|except))",
     "mokata makes no network calls, ever.", "mokata itself sends nothing"),
)
_COMPILED = tuple((n, re.compile(rx, re.I), off, twin) for n, rx, off, twin in FALSE_FORMS)


def _paragraphs(text):
    """`(first line number, the paragraph)` after `normalise`: a sentence wrapped across lines
    (`cannot\\n> approve its own`) is one sentence; a table row or a list item starts its own paragraph."""
    out, buf, start = [], [], 0
    for n, line in enumerate(normalise(text).split("\n"), 1):
        body = line.strip().lstrip(">").strip()
        if not body:
            if buf:
                out.append((start, " ".join(buf)))
            buf, start = [], 0
            continue
        if buf and (body.startswith("|") or re.match(r"(?:[-*]|\d+\.)\s", body)):
            out.append((start, " ".join(buf)))
            buf = []
        if not buf:
            start = n
        buf.append(body)
    if buf:
        out.append((start, " ".join(buf)))
    return out


def _joined(text):
    """The whole file as one run of words: table cells and list items joined, so a phrase split across
    cells, rows or bullets is still one phrase."""
    flat = re.sub(r"^\s*(?:[-*]|\d+\.)\s+", " ", normalise(text), flags=re.M)
    return re.sub(r"\s+", " ", re.sub(r"\|", " ", flat.replace(">", " ")))


#: Regexes also run over the joined file (they are about one phrase wherever the layout splits it). The
#: window-and-read-only forms are sentence-bound and run on paragraphs only.
_JOINED = {"approve-absolute", "approve-unable", "no-agent-can-approve", "self-approval", "sign-off",
           "can-never-approve", "never-writes-repo", "window-writes-nothing", "local-first-absolute",
           "no-network-ever", "durable-write-including-code", "all-writes-code", "code-changes-gated"}


def sweep(files, read):
    """`(offences, not_checkable)` over `files`, reading each through `read(rel) -> str`. An unreadable file is
    reported as NOT_CHECKABLE and never counts as clean."""
    offences, unreadable = [], []
    for rel in files:
        try:
            text = read(rel)
        except (OSError, UnicodeDecodeError, SyntaxError):
            unreadable.append(rel)
            continue
        seen = set()
        for lineno, para in _paragraphs(text):
            for name, rx, _off, _twin in _COMPILED:
                if rx.search(para):
                    offences.append((rel, lineno, name, para[:120]))
                    seen.add(name)
        joined = _joined(text)
        for name, rx, _off, _twin in _COMPILED:
            if name in _JOINED and name not in seen:
                m = rx.search(joined)
                if m:
                    offences.append((rel, 0, name, joined[max(0, m.start() - 40):m.end() + 40]))
    return offences, unreadable


#: The selected sentences, whole, as typed words (round 3, N3): a probe that selects the wrong sentence, or an atom
#: that drifts, reds against THIS text, not against a few tokens of it.
GOLDEN = {
    'GATE-1':
        "MCP write proposals are staged: the agent gets a proposal id and nothing commits until you approve it with `mokata approve <id>`. A few MCP tools record evidence directly, with no proposal and no approval: `baseline`, `explain_save`, `progress_mark`, `review_record`, `run_finish` and `session_save`. `review_record` is the evidence `ship` accepts that the review ran, and the agent records it itself. At the command line a write puts its question to a terminal and `--yes` answers it, a human-shaped step that is on the audit ledger but not agent-proof; run with no terminal and no `--yes`, `config set`, `graph adopt`, `reconfigure`, `reset`, `setup`, `team connect` and `unsetup` ask and write nothing; `export`, `mcp install`, `memory export`, `plan export`, `playbook`, `progress finish`, `progress fix-attempt`, `progress mark`, `progress record-review`, `progress working-set` and `vault pull` ask nothing and write directly. Commands that run your tests, open a server or a browser, need the network or an interactive session, or need state a scratch repository lacks (an emitted spec, a paused run, a worktree) were not driven, and nothing is claimed for them, nor for a command that takes `--yes` and is not named here. `mokata approve` and `mokata gate override` need your approval passphrase, which the agent does not have. Your agent's own code edits are not staged: during an active run in Claude Code they are blocked unless the approach is approved, the spec is saved, a failing test is on record and the file is inside the spec's scope; where a run's state cannot be read they fail open and say so. Outside a run, and in any other harness, the run-state gates do not block them.",
    'GATE-2':
        "human-gate: MCP write proposals are staged for your approval (record tools and CLI writes are not). What mokata enforces, and what it doesn't: https://mokata.ai/security/#what-mokata-enforces-and-what-it-doesnt",
    'GATE-3':
        "- MCP write proposals are staged for your approval (record tools and CLI writes are not). What mokata enforces, and what it doesn't: https://mokata.ai/security/#what-mokata-enforces-and-what-it-doesnt Never pass --yes on a CLI write the user did not ask for. Nothing is approved by you saying so in chat.",
    'GATE-4':
        "MCP write proposals are staged for your approval (record tools and CLI writes are not). What mokata enforces, and what it doesn't: https://mokata.ai/security/#what-mokata-enforces-and-what-it-doesnt (Inviolable — cannot be configured away.)",
    'STAGE':
        'MCP write proposals are staged: the agent gets a proposal id and nothing commits until you approve it with `mokata approve <id>`. A few MCP tools record evidence directly, with no proposal and no approval: `baseline`, `explain_save`, `progress_mark`, `review_record`, `run_finish` and `session_save`. `review_record` is the evidence `ship` accepts that the review ran, and the agent records it itself. At the command line a write puts its question to a terminal and `--yes` answers it, a human-shaped step that is on the audit ledger but not agent-proof; run with no terminal and no `--yes`, `config set`, `graph adopt`, `reconfigure`, `reset`, `setup`, `team connect` and `unsetup` ask and write nothing; `export`, `mcp install`, `memory export`, `plan export`, `playbook`, `progress finish`, `progress fix-attempt`, `progress mark`, `progress record-review`, `progress working-set` and `vault pull` ask nothing and write directly. Commands that run your tests, open a server or a browser, need the network or an interactive session, or need state a scratch repository lacks (an emitted spec, a paused run, a worktree) were not driven, and nothing is claimed for them, nor for a command that takes `--yes` and is not named here. `mokata approve` and `mokata gate override` need your approval passphrase, which the agent does not have.',
    'GATE-2/no-yes':
        "human-gate: MCP write proposals are staged for your approval (record tools and CLI writes are not). What mokata enforces, and what it doesn't: https://mokata.ai/security/#what-mokata-enforces-and-what-it-doesnt",
    'GATE-4/no-yes':
        "MCP write proposals are staged for your approval (record tools and CLI writes are not). What mokata enforces, and what it doesn't: https://mokata.ai/security/#what-mokata-enforces-and-what-it-doesnt (Inviolable — cannot be configured away.)",
    'GATE-3/no-yes':
        "- MCP write proposals are staged for your approval (record tools and CLI writes are not). What mokata enforces, and what it doesn't: https://mokata.ai/security/#what-mokata-enforces-and-what-it-doesnt Nothing is approved by you saying so in chat.",
}


def _render(block, f):
    """The retired block ids (`GATE-1`, `AP-1` ... `HAR-S`) are no longer homes of their own: their sentences are
    parts of the one trust page (`claims._trust_page`). The probes still select them, so the tests render the
    part through its function."""
    ws = C._ws(f)
    parts = {"GATE-1": lambda: C._stage(ws) + " " + C._gate_1(ws), "STG-FULL": lambda: C._stage(ws),
             "AP-1": lambda: C._ap_1(f), "AP-1S": lambda: C._ap_1s(f), "AP-2": lambda: C._ap_2(f),
             "AP-3": lambda: C._ap_3(f), "RED-1": lambda: C._red_1(f), "HAR-1": lambda: C._har_1(f),
             "HAR-S": lambda: C._har_s(f)}
    return parts[block]() if block in parts else C.render(block, f)


_LIVE = []


def _live_facts():
    """`C.facts()` once per process: a test that does not alter the code under probe shares one run of the
    probes (the hook scan of the oversized commands takes seconds); a test that patches the code calls
    `C.facts()` itself, inside the patch."""
    if not _LIVE:
        _LIVE.append(C.facts())
    return dict(_LIVE[0])


# ====================================================================================== probes
class TheProbesAreTrue(unittest.TestCase):

    def test_agent_approval_is_enforced_because_the_passphrase_hook_and_deny_rules_all_hold(self):
        self.assertEqual(C.ENFORCED, C.probe_agent_approval())
        self.assertTrue(C._passphrase_door())
        self.assertTrue(C._hook_refuses())
        self.assertTrue(C._deny_rules_written())

    def test_each_agent_command_is_refused_by_the_real_verdict(self):
        from mokata import hook_cli, hook_gate
        with C._scratch() as d, mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            for tool, command in C.AGENT_SPELLINGS:
                with self.subTest(tool=tool, command=command):
                    code = hook_gate.pretooluse_verdict(
                        {"tool_name": tool, "tool_input": {"command": command}, "cwd": d})[0]
                    self.assertEqual(2, code)
            # control: an ordinary command is allowed, so a verdict that refuses everything is not "enforced"
            self.assertEqual(0, hook_gate.pretooluse_verdict(
                {"tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": d})[0])

    def test_the_hook_alone_is_not_enforced(self):
        with mock.patch.object(C, "_deny_rules_written", return_value=False):
            self.assertEqual(C.VISIBLE, C.probe_agent_approval())

    def test_the_deny_rules_alone_are_not_enforced(self):
        with mock.patch.object(C, "_hook_refuses", return_value=False):
            self.assertEqual(C.VISIBLE, C.probe_agent_approval())

    def test_a_verdict_that_allows_approve_reads_visible_and_the_wording_follows(self):
        from mokata import hook_gate, hook_cli
        enforced = _render("AP-1", C.facts())
        with mock.patch.object(hook_gate, "pretooluse_verdict", return_value=(0, "", "allow")):
            self.assertEqual(C.VISIBLE, C.probe_agent_approval())
            visible = _render("AP-1", C.facts())
        self.assertIn(C.APPROVAL_SENTENCES[3], enforced)
        self.assertNotIn(C.APPROVAL_SENTENCES[3], visible)
        self.assertIn("does not stop an agent with a shell", visible)
        self.assertNotIn("does not stop an agent with a shell", enforced)
        for block in ("AP-2", "AP-3", "AP-1S"):
            with self.subTest(block=block):
                self.assertNotEqual(_render(block, {"agent_approval": C.ENFORCED, "red_source": C.OBSERVED}),
                                    _render(block, {"agent_approval": C.VISIBLE, "red_source": C.OBSERVED}))

    def test_a_passphrase_door_that_takes_yes_is_not_enforced(self):
        with mock.patch.object(C, "_parses", return_value=True):
            self.assertEqual(C.VISIBLE, C.probe_agent_approval())

    def test_enforced_wording_carries_b_residue_verbatim_and_nothing_softer(self):
        f = {"agent_approval": C.ENFORCED, "red_source": C.OBSERVED}
        text = _render("AP-1", f)
        for sentence in C.APPROVAL_SENTENCES:
            self.assertIn(sentence, text)
        self.assertIn(C.APPROVAL_SENTENCES[0], _render("AP-3", f) + C.APPROVAL_SENTENCES[0])
        self.assertIn(C.APPROVAL_SENTENCES[6], _render("AP-3", f))
        # the RED sentence is B's only while RED_SOURCE says OBSERVED
        self.assertNotIn(C.APPROVAL_SENTENCES[2],
                         _render("AP-1", {"agent_approval": C.ENFORCED, "red_source": C.REPORTED}))

    def test_red_source_is_observed_and_follows_the_code(self):
        from mokata import test_runs
        self.assertEqual(C.OBSERVED, C.probe_red_source())
        with mock.patch.object(test_runs, "SOURCES", ("runner", "cli")):
            self.assertEqual(C.REPORTED, C.probe_red_source())
        with mock.patch.object(C, "_parses", return_value=True):
            self.assertEqual(C.REPORTED, C.probe_red_source())
        self.assertIn("records the failure itself", _render("RED-1", {"red_source": C.OBSERVED}))
        self.assertIn("accepted as RED", _render("RED-1", {"red_source": C.REPORTED}))

    def test_code_writes_probe_holds_and_reds_when_the_gate_stops_gating(self):
        from mokata import gate_hook
        self.assertTrue(C.probe_code_writes())
        allow = gate_hook.GateOutcome(True, "mutant: allow everything")
        with mock.patch.object(gate_hook, "check_write", return_value=allow):
            self.assertFalse(C.probe_code_writes())
        block = gate_hook.GateOutcome(False, "mutant: block everything", gate="spec-persisted")
        with mock.patch.object(gate_hook, "check_write", return_value=block):
            self.assertFalse(C.probe_code_writes())

    def test_harness_label_is_derived_from_the_hooks_capability(self):
        from mokata import harness
        labels = C.harness_labels()
        self.assertEqual(set(harness.available_harnesses()), set(labels))
        self.assertEqual(set(harness.available_harnesses()), set(C.HARNESS_NAMES),
                         "a registered harness without a display name, or a name for none")
        for name, label in labels.items():
            self.assertEqual(C.ENFORCED if harness.get_harness(name).supports("hooks") else C.ADVISORY, label)
        self.assertIn("cowork", labels)
        self.assertEqual(C.ENFORCED, labels["claude"])

    def test_a_harness_that_gains_hooks_changes_every_rendering(self):
        from mokata import harness
        before = {b: _render(b, C.facts()) for b in ("HAR-1", "HAR-S", "HAR-TABLE", "HAR-2")}
        gained = harness.Harness("cursor", {"commands", "context_injection", "hooks"})
        with mock.patch.dict(harness.HARNESS_FACTORIES, {"cursor": lambda ops=None: gained}):
            self.assertEqual(C.ENFORCED, C.harness_labels()["cursor"])
            for block, was in before.items():
                with self.subTest(block=block):
                    self.assertNotEqual(was, _render(block, C.facts()))
            self.assertTrue([p for p in C.check(ROOT) if p.kind == "drift"],
                            "the README / how-to blocks must drift when a label flips")

    def test_the_enforced_clause_is_in_the_text_that_says_enforced(self):
        self.assertIn(C.ENFORCED_CLAUSE, _render("HAR-1", _live_facts()))
        self.assertIn(C.ENFORCED_CLAUSE, _render("HAR-S", _live_facts()))
        self.assertIn(C.ENFORCED_CLAUSE, C.HAR_3_FOOTER)

    def test_every_ide_action_route_has_a_category_and_no_category_names_a_dead_route(self):
        routes = set(C.ide_action_routes())
        self.assertGreaterEqual(len(routes), 40)
        self.assertEqual(set(), routes - set(C.IDE_WRITE_CATEGORIES), "an action route with no category")
        self.assertEqual(set(), set(C.IDE_WRITE_CATEGORIES) - routes, "a category for a route nobody serves")
        known = set(C.IDE_CATEGORIES) | set(C.IDE_NETWORK) | {C.IDE_READ}
        for route, cats in C.IDE_WRITE_CATEGORIES.items():
            self.assertTrue(cats and set(cats) <= known, route)

    def test_the_live_route_table_agrees_with_the_contract_and_the_categories(self):
        try:
            from mokata.ide.server import build_app; from mokata.ide.appstate import AppState
        except ImportError:  # pragma: no cover - the [ide] extra is absent
            self.skipTest("the IDE web stack is not installed")
        from mokata.init import init_repo
        d = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        subprocess.run(["git", "init", "-q", d], check=True)
        init_repo(root=d, profile="standard", assume_yes=True, out=lambda _s: None)
        app = build_app(AppState(d, "t" * 40, 7777, None, False))
        live = {f"{r['method']} {r['path']}" for r in app.state.registry.table() if r["kind"] == "action"}
        self.assertEqual(set(), live - set(C.IDE_WRITE_CATEGORIES),
                         "a live action route with no category in claims.IDE_WRITE_CATEGORIES")
        self.assertEqual(live, set(C.ide_action_routes()))

    def test_the_ide_text_lists_every_category_a_route_can_act_in(self):
        text = _render("IDE-1", _live_facts())
        used = {c for cats in C.IDE_WRITE_CATEGORIES.values() for c in cats}
        for cat in used & set(C.IDE_CATEGORIES):
            self.assertIn(C.IDE_CATEGORIES[cat].split("`")[0].strip().rstrip(".,"), text)
        self.assertIn("<details", text)
        self.assertIn("<summary>What can this window write?</summary>", text)
        self.assertNotIn("Read-only", text)

    def test_egress_sites_are_graded_both_ways_against_the_source(self):
        pat = re.compile(C.EGRESS_PATTERN)
        # every module under src/mokata, as it ships
        src = os.path.join(ROOT, "src", "mokata")
        hits = set()
        for rel, path in _support.iter_files(src, _support.SHIPS):
            name = rel.rsplit("/", 1)[-1]
            if not name.endswith(".py") or name == "claims.py":      # claims.py names the pattern it greps for
                continue
            with open(path, encoding="utf-8") as fh:
                if pat.search(fh.read()):
                    hits.add(rel)
        self.assertEqual(set(), hits - set(C.EGRESS_SITES), "a module opens a connection and is not named")
        self.assertEqual(set(), set(C.EGRESS_SITES) - hits, "a named site no longer opens one")

    def test_render_refuses_an_unknown_atom(self):
        with self.assertRaises(KeyError):
            _render("NOPE", {})

    def test_the_local_first_sentence_is_one_string_and_says_what_a_click_can_do(self):
        from mokata import netguard
        self.assertIs(netguard.LOCAL_FIRST_STATEMENT, C.LOCAL_FIRST)
        for word in ("update", "pull-request", "model"):
            self.assertIn(word, _render("LOC-2", _live_facts()))
        self.assertIn("PyPI", _render("LOC-2", _live_facts()))


@unittest.skipUnless(os.path.exists(_B_NOTE), "B's design note is internal: not on the mirror")
class TheResidueIsBs(unittest.TestCase):
    """D6: the residue wording is B's, verbatim."""

    def test_every_sentence_is_in_the_blockquote_of_section_3_6(self):
        with open(_B_NOTE, encoding="utf-8") as fh:
            text = fh.read()
        start = text.index("### 3.6 Residue")
        block = text[start:text.index("Short form:", start)]
        flat = " ".join(line.lstrip("> ").strip() for line in block.splitlines() if line.startswith(">"))
        flat = flat.replace("**", "")
        for sentence in C.APPROVAL_SENTENCES[1:]:
            with self.subTest(sentence=sentence[:50]):
                self.assertIn(sentence, flat)

    def test_sentence_zero_is_narrowed_to_the_keys_the_passphrase_guards(self):
        """Round 7 (verify6 M1, D27: the wording follows the code): B's first sentence said the passphrase guards
        any setting "mokata's gates trust", and the trust dial is one. Sentence 0 names exactly the keys of
        `human_acts.GATE_TRUSTED_KEYS`, rendered from the tuple and never typed."""
        from mokata.human_acts import GATE_TRUSTED_KEYS
        first = C.APPROVAL_SENTENCES[0]
        for key in GATE_TRUSTED_KEYS:
            self.assertIn("`%s`" % key, first)
        self.assertNotIn("settings.trust", first)
        self.assertNotIn("mokata's gates or test runner trust", first)


# ================================================================================ the docs carry it
def _copy_homes(dest, crlf=False):
    for files in list(C.BLOCK_HOMES.values()) + list(C.STATIC_HOMES.values()):
        for rel in files:
            target = os.path.join(dest, rel)
            if os.path.exists(target):
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(os.path.join(ROOT, rel), "rb") as fh:
                data = fh.read()
            if crlf:
                data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            with open(target, "wb") as out:
                out.write(data)


class TheDocsCarryTheAtoms(unittest.TestCase):

    def test_every_marked_block_and_every_static_home_equals_its_render(self):
        problems = C.check(ROOT, _live_facts())
        self.assertEqual([], [p.line() for p in problems], "run: " + C.APPLY_CMD)

    def test_every_marker_in_the_corpus_is_a_declared_home_and_balanced(self):
        homes = {(b, rel) for b, files in C.BLOCK_HOMES.items() for rel in files}
        seen = set()
        for rel in corpus():
            if rel.endswith(".py"):
                continue        # claims.py spells the marker template
            text = _read(rel)
            marks = C.MARKER_ANY.findall(text)
            for bid in {b for b, _e in marks}:
                starts = [e for b, e in marks if b == bid and e == "start"]
                ends = [e for b, e in marks if b == bid and e == "end"]
                self.assertEqual(len(starts), len(ends), f"{rel}: unbalanced mokata:claim:{bid}")
                self.assertIn((bid, rel), homes, f"{rel}: marker {bid} is not in claims.BLOCK_HOMES")
                seen.add((bid, rel))
        self.assertEqual(set(), homes - seen, "a BLOCK_HOMES entry with no markers in its file")

    def test_the_corpus_is_derived_from_the_mirror_boundary(self):
        files = corpus()
        for rel in ("README.md", "docs/security.md", "llms.txt", "PRIVACY.md",
                    "src/mokata/templates/commands/review-window.md", "src/mokata/ide/static/index.html"):
            self.assertIn(rel, files)
        self.assertEqual([], [f for f in files if f.startswith(("docs/build/", "docs/launch/"))])
        self.assertEqual([], [f for f in files if f in _HISTORY])
        self.assertGreater(len(files), 100)

    def test_a_hand_edited_block_reds_and_apply_repairs_it_idempotently(self):
        with tempfile.TemporaryDirectory() as d:
            _copy_homes(d)
            self.assertEqual([], C.check(d, _live_facts()))
            path = os.path.join(d, "README.md")
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            start = "<!-- mokata:claim:TRUST-SUMMARY:start -->"
            edited = text.replace(start, start + "A hand-typed lie. ", 1)
            self.assertNotEqual(text, edited)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(edited)
            kinds = [(p.kind, p.block) for p in C.check(d, _live_facts())]
            self.assertIn(("drift", "TRUST-SUMMARY"), kinds)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = C.main(["--check", "--root", d], _live_facts())
            self.assertEqual(1, rc)
            self.assertIn(C.APPLY_CMD, out.getvalue())
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(0, C.main(["--apply", "--root", d], _live_facts()))
            self.assertEqual([], C.check(d, _live_facts()))
            with open(path, "rb") as fh:
                once = fh.read()
            self.assertEqual([], C.apply(d, _live_facts()), "apply is idempotent")
            with open(path, "rb") as fh:
                self.assertEqual(once, fh.read())
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(0, C.main(["--check", "--root", d], _live_facts()))

    def test_a_block_whose_markers_were_deleted_reds(self):
        with tempfile.TemporaryDirectory() as d:
            _copy_homes(d)
            path = os.path.join(d, "PRIVACY.md")
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            text = re.sub(r"<!-- mokata:claim:LOC-2:(start|end) -->", "", text)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
            self.assertIn(("no-markers", "LOC-2"), [(p.kind, p.block) for p in C.check(d, _live_facts())])

    def test_a_static_home_that_lost_its_text_reds(self):
        with tempfile.TemporaryDirectory() as d:
            _copy_homes(d)
            path = os.path.join(d, "llms.txt")
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text.replace(_render("TRUST-SUMMARY-T", _live_facts()).strip(), "A hand-typed lie."))
            self.assertIn(("static-drift", "TRUST-SUMMARY-T"), [(p.kind, p.block) for p in C.check(d, _live_facts())])

    def test_an_unreadable_home_is_not_checkable_never_a_pass(self):
        with tempfile.TemporaryDirectory() as d:
            _copy_homes(d)
            os.remove(os.path.join(d, "llms.txt"))
            self.assertIn(("not-checkable", "TRUST-SUMMARY-T"), [(p.kind, p.block) for p in C.check(d, _live_facts())])
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(1, C.main(["--check", "--root", d], _live_facts()))

    def test_a_crlf_checkout_checks_and_applies_without_changing_a_byte(self):
        with tempfile.TemporaryDirectory() as d:
            _copy_homes(d, crlf=True)
            self.assertEqual([], C.check(d, _live_facts()))
            before = {}
            for files in C.BLOCK_HOMES.values():
                for rel in files:
                    with open(os.path.join(d, rel), "rb") as fh:
                        before[rel] = fh.read()
            self.assertEqual([], C.apply(d, _live_facts()))
            for rel, data in before.items():
                with open(os.path.join(d, rel), "rb") as fh:
                    self.assertEqual(data, fh.read(), rel)

    def test_main_without_a_flag_refuses(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(2, C.main([]))

    # ---- the Python surfaces import the text
    def test_the_briefing_says_what_is_staged_and_what_is_blocked(self):
        from mokata import bootstrap
        gates = " ".join(bootstrap._INVIOLABLE_GATES)
        self.assertIn(C.GATE_2, bootstrap._INVIOLABLE_GATES)
        self.assertNotIn("(code, memory, config) is staged", gates)
        self.assertIn(C.LOCAL_FIRST, gates)

    def test_the_always_on_rules_say_it_too(self):
        from mokata.govern import rules
        self.assertIn(C.GATE_3, rules.ALWAYS_ON_RULES)
        self.assertIn("- " + C.LOCAL_FIRST, rules.ALWAYS_ON_RULES)
        self.assertNotIn("Human-gate every durable write (code", rules.ALWAYS_ON_RULES)

    def test_a_fresh_constitution_carries_the_new_article_one(self):
        from mokata import init
        self.assertIn(C.render_live("GATE-4"), init.DEFAULT_CONSTITUTION)
        self.assertIn(C.LOCAL_FIRST, init.DEFAULT_CONSTITUTION)
        self.assertNotIn("Every write to code, memory, or config is staged", init.DEFAULT_CONSTITUTION)

    def test_mokata_harness_prints_the_labels_and_the_new_footer(self):
        from mokata.cli import main
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(0, main(["harness"]))
        text = out.getvalue()
        self.assertEqual(C.harness_report_lines(), text.rstrip("\n").split("\n"))
        for name, label in C.harness_labels().items():
            self.assertIn(f"harness '{name}' ", text)
            self.assertRegex(text, rf"harness '{name}' \(.*\) — {label}:")
        self.assertNotIn("portable:", text)
        self.assertNotIn("silent no-op", text)
        one = io.StringIO()
        with contextlib.redirect_stdout(one):
            main(["harness", "cursor"])
        self.assertIn("advisory:", one.getvalue())

    def test_the_skill_banner_is_the_atom(self):
        from mokata import agent_skills, skill_contracts
        self.assertIn(C.STG_P, agent_skills._SKILL_BANNER)
        self.assertNotIn("durable writes are", agent_skills._SKILL_BANNER)
        self.assertEqual(C.SK_SCAN, skill_contracts.GATES["write-gate"].one_line)

    def test_the_develop_skill_says_must_not_not_cannot(self):
        for rel in ("src/mokata/skills/develop/SKILL.md", "src/mokata/templates/commands/develop.md",
                    "src/mokata/skills.py"):
            with self.subTest(file=rel):
                text = _read(rel)
                self.assertIn(C.AP_5, text)
                self.assertNotIn("you cannot approve it yourself", text)

    def test_the_ide_about_text_is_the_one_atom_and_the_old_line_is_gone(self):
        html_text = _read("src/mokata/ide/static/index.html")
        self.assertIn(_render("IDE-1", _live_facts()), html_text)
        self.assertEqual(1, html_text.count("What can this window write?"))
        self.assertNotIn("Read-only and localhost", html_text)

    def test_the_review_window_command_says_what_the_window_can_do(self):
        text = _read("src/mokata/templates/commands/review-window.md")
        self.assertIn("review window", text.lower())
        self.assertNotIn("READ-ONLY", text)
        self.assertNotIn("writes nothing to the repository", text)

    def test_the_help_line_for_mokata_ide_does_not_say_read_only(self):
        from mokata.cli import build_parser
        sub = [a for a in build_parser()._actions if a.__class__.__name__ == "_SubParsersAction"][0]
        helps = {c.dest: c.help for c in sub._choices_actions}
        self.assertEqual(C.IDE_3_HELP, helps["ide"])


# ======================================================================= the denylist of false forms
class NoFalseFormSurvives(unittest.TestCase):

    def test_each_regex_finds_its_synthetic_offender_and_leaves_its_clean_twin(self):
        for name, rx, offender, twin in _COMPILED:
            with self.subTest(form=name):
                self.assertTrue(rx.search(offender), f"{name}: the offender is not found")
                self.assertFalse(rx.search(twin), f"{name}: the clean twin is flagged")

    def test_the_sweep_finds_a_planted_offender_and_passes_the_twin(self):
        planted = {"a.md": "fine line\n\nA model cannot approve its own writes at all.\n",
                   "b.md": "A tool call cannot approve itself.\n"}
        offences, unreadable = sweep(sorted(planted), planted.__getitem__)
        self.assertEqual([("a.md", 3, "approve-absolute")], [o[:3] for o in offences])
        self.assertEqual([], unreadable)

    def test_an_unreadable_file_is_not_checkable_never_a_pass(self):
        def read(rel):
            raise PermissionError(rel)
        offences, unreadable = sweep(["x.md"], read)
        self.assertEqual([], offences)
        self.assertEqual(["x.md"], unreadable)

    def test_a_crlf_offender_is_still_found(self):
        offences, _u = sweep(["c.md"], {"c.md": "x\r\nRead-only and localhost-only.\r\n"}.__getitem__)
        self.assertEqual("read-only-localhost", offences[0][2])

    def test_no_false_form_survives_in_the_shipped_corpus(self):
        files = corpus()
        offences, unreadable = sweep(files, swept_text)
        self.assertEqual([], unreadable, "NOT_CHECKABLE: a shipped file could not be read")
        self.assertEqual([], offences, "false forms in the shipped tree; fix the sentence, then " + C.CHECK_CMD)


# ======================================================================= round 2 (verifier FIX)
def _b_table():
    """B's lane-0 spelling table, read from B's own test (never retyped here)."""
    import test_tr1_hook_refuses_human_acts as B
    return list(B.REFUSE), list(B.ALLOW)


def _golden():
    return GOLDEN


class TheWriteSurfacesAreProbed(unittest.TestCase):
    """D27 — the sentences name what is staged, what writes directly and what the CLI does; each set is read
    from the live tool table and parser, and the whole selected sentence is pinned, not its tokens."""

    NAMED_RECORD_TOOLS = {"baseline", "explain_save", "progress_mark", "review_record", "run_finish", "session_save"}
    NOYES = None

    def test_the_sets_come_from_the_live_parser_and_the_live_tool_table(self):
        from mokata.mcp import registry
        ws = C.probe_write_surfaces()
        self.assertGreater(len(ws["cli_yes"]), 3)
        self.assertGreater(len(ws["mcp_staged"]), 3)
        self.assertIn("setup", ws["cli_yes"])
        self.assertNotIn("approve", ws["mcp_staged"])
        kinds = {t.name: t.kind for t in registry.TOOLS}
        self.assertEqual({"write"}, {kinds[n] for n in ws["mcp_staged"]})
        self.assertEqual({"read"}, {kinds[n] for n in ws["mcp_direct"]})
        self.assertEqual(set(), set(ws["mcp_staged"]) & set(ws["mcp_direct"]))
        for argv in (["init", "--yes"], ["reset", "--yes"]):
            self.assertTrue(C._parses(argv), argv)

    def test_the_record_tools_are_the_named_six_and_a_seventh_would_be_named_here(self):
        from mokata.mcp.tool_annotations import APPEND_ONLY_TOOLS
        ws = C.probe_write_surfaces()
        self.assertTrue(set(APPEND_ONLY_TOOLS) <= set(ws["mcp_direct"]))
        self.assertEqual(self.NAMED_RECORD_TOOLS, set(ws["mcp_direct"]),
                         "a tool that writes without a proposal was added or removed: name it in the sentence")

    def test_a_read_tool_whose_annotation_says_it_writes_is_found(self):
        from mokata.mcp import tool_annotations
        real = tool_annotations.annotations_for

        def lying(kind, name):
            out = dict(real(kind, name))
            if name == "status":
                out["readOnlyHint"] = False
            return out
        with mock.patch.object(tool_annotations, "annotations_for", side_effect=lying):
            self.assertIn("status", C.probe_write_surfaces()["mcp_direct"])

    def test_the_cli_writes_with_no_yes_and_no_prompt_are_found_and_really_write(self):
        ws = C.probe_write_surfaces()
        self.assertEqual(sorted(C.SNAPSHOT_WS["cli_direct"]), sorted(ws["cli_direct"]))
        self.assertEqual(set(), set(ws["cli_direct"]) & set(ws["cli_yes"]))
        from mokata.cli import main
        from mokata.init import init_repo
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["git", "init", "-q", d], check=True)
            init_repo(root=d, profile="standard", assume_yes=True, out=lambda _s: None)
            target = os.path.join(d, ".mokata", "mokata-stack.json")
            self.assertFalse(os.path.exists(target))
            with contextlib.redirect_stdout(io.StringIO()), mock.patch("sys.stdin", io.StringIO("")):
                main(["export", "--path", d])
            self.assertTrue(os.path.exists(target), "`mokata export` wrote with no prompt and no --yes")

    def test_the_snapshot_the_python_surfaces_import_equals_the_live_probe(self):
        ws = C.probe_write_surfaces()
        self.assertEqual(sorted(C.SNAPSHOT_WS["mcp_direct"]), ws["mcp_direct"])
        self.assertEqual(C.SNAPSHOT_WS["cli_direct"], ws["cli_direct"])
        self.assertEqual(C.SNAPSHOT_WS["cli_yes"], ws["cli_yes"], "a verb that asks was dropped from, or a parser added to, the live set")
        self.assertTrue(ws["cli_yes"] and ws["mcp_staged"])
        for parser_level in ("init", "memory", "vault", "audit"):
            self.assertNotIn(parser_level, ws["cli_yes"], "a parser that takes --yes is not a verb that asks")

    def test_the_whole_selected_sentence_is_pinned(self):
        g = _golden()
        ws = C.SNAPSHOT_WS
        noyes = dict(ws, cli_yes=[], cli_direct=[])
        self.assertEqual(g["GATE-1"], _render("GATE-1", {"write_surfaces": ws}))
        self.assertEqual(g["GATE-2"], C._gate_2(ws))
        self.assertEqual(g["GATE-3"], C._gate_3(ws))
        self.assertEqual(g["GATE-4"], C._gate_4(ws))
        self.assertEqual(g["STAGE"], C._stage(ws))
        self.assertEqual(g["GATE-2/no-yes"], C._gate_2(noyes))
        self.assertEqual(g["GATE-3/no-yes"], C._gate_3(noyes))
        self.assertEqual(g["GATE-4/no-yes"], C._gate_4(noyes))
        self.assertEqual(g["GATE-2"], C.GATE_2)
        self.assertEqual(g["GATE-4"], C.GATE_4_BODY)

    def test_every_rendering_names_what_writes_directly_and_that_yes_is_not_agent_proof(self):
        f = _live_facts()
        for block in ("GATE-1", "STG-FULL", "TRUST-PAGE"):
            with self.subTest(block=block):
                text = _render(block, f)
                self.assertIn("MCP", text)
                self.assertIn("review_record", text)
                self.assertIn("--yes", text)
        for block in ("GATE-2", "GATE-3", "GATE-4"):
            with self.subTest(block=block):
                text = _render(block, f)
                self.assertIn("record tools and CLI writes are not", text)
                self.assertIn(C.TRUST_TITLE, text)
        for block in ("GATE-1", "AP-1", "STG-FULL", "TRUST-PAGE"):
            self.assertIn("not agent-proof", _render(block, f))
        self.assertIn("evidence `ship` accepts", _render("GATE-1", f))

    def test_no_rendering_promises_that_every_write_is_gated(self):
        f = _live_facts()
        files = {f"{b}.md": _render(b, f) for b in C.RENDER}
        off, _u = sweep(sorted(files), files.__getitem__)
        self.assertEqual([], off)

    def test_a_cli_that_takes_no_yes_changes_the_wording(self):
        f = dict(_live_facts())
        f["write_surfaces"] = dict(f["write_surfaces"], cli_yes=[], cli_direct=[])
        self.assertNotIn("--yes", _render("GATE-1", f))
        self.assertNotEqual(_render("GATE-1", f), _render("GATE-1", _live_facts()))

    def test_a_partial_facts_dict_defaults_to_the_yes_wording(self):
        partial = {"agent_approval": C.ENFORCED, "red_source": C.OBSERVED}
        self.assertIn("--yes", _render("GATE-1", partial))
        self.assertEqual(C.GATE_2, _render("GATE-2", partial))


class TheRefusalSetIsDriven(unittest.TestCase):
    """M1 — the probe and the test drive the verdict over B's whole lane-0 table."""

    def test_every_row_of_bs_table_is_refused_and_every_allow_row_passes(self):
        from mokata import hook_gate, hook_cli
        refuse, allow = _b_table()
        with C._scratch() as d, mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            for tool, ti in refuse:
                with self.subTest(tool=tool, input=ti):
                    self.assertEqual(2, hook_gate.pretooluse_verdict(
                        {"tool_name": tool, "tool_input": ti, "cwd": d})[0])
            for tool, ti in allow:
                with self.subTest(allow=tool, input=ti):
                    self.assertEqual(0, hook_gate.pretooluse_verdict(
                        {"tool_name": tool, "tool_input": ti, "cwd": d})[0])

    def test_the_probes_spellings_are_rows_of_bs_table(self):
        refuse, _allow = _b_table()
        rows = {(t, ti.get("command")) for t, ti in refuse if "command" in ti}
        for tool, command in C.AGENT_SPELLINGS:
            with self.subTest(tool=tool, command=command):
                self.assertIn((tool, command), rows | {(t, c) for t, c in C.EXTRA_SPELLINGS})

    def test_the_probe_names_every_family_the_verifier_found_weak(self):
        text = "\n".join(c for _t, c in C.AGENT_SPELLINGS)
        tools = {t for t, _c in C.AGENT_SPELLINGS}
        for needle in ("python -m mokata approve", "uvx", "env ", "bash -c", "xargs", "config wizard",
                       "settings.python", "gate override", "progress test-run"):
            self.assertIn(needle, text)
        self.assertTrue({"Bash", "PowerShell", "Monitor"} <= tools)

    def test_a_hook_that_misses_one_family_is_not_enforced(self):
        from mokata import hook_gate, hook_cli
        real = hook_gate.pretooluse_verdict

        def blind(payload):
            if "wizard" in str(payload):
                return (0, "", "allow")
            return real(payload)
        with mock.patch.object(hook_gate, "pretooluse_verdict", side_effect=blind):
            self.assertEqual(C.VISIBLE, C.probe_agent_approval())

    def test_deny_rules_for_every_act_are_required_not_any_one(self):
        from mokata import harness_merge, human_acts
        real = harness_merge._merge_grant

        def partial(path):
            import json
            out = real(path)
            data = json.load(open(path, encoding="utf-8"))
            data["permissions"]["deny"] = [r for r in data["permissions"]["deny"] if "settings.python" not in r]
            json.dump(data, open(path, "w", encoding="utf-8"))
            return out
        with mock.patch.object(harness_merge, "_merge_grant", side_effect=partial):
            self.assertFalse(C._deny_rules_written())
        self.assertGreater(len(human_acts.deny_rules()), 3)

    def test_the_deny_rules_cover_config_wizard(self):
        from mokata import human_acts
        self.assertTrue([r for r in human_acts.deny_rules() if " config wizard " in r])
        with mock.patch.object(human_acts, "deny_rules",
                               return_value=[r for r in human_acts.deny_rules() if "wizard" not in r]):
            self.assertFalse(C._deny_rules_written())


class TheRedUnlockPathIsExercised(unittest.TestCase):
    """M2 — RED_SOURCE asks the real gate what licenses an implementation write."""

    def test_a_claimed_red_does_not_unlock_and_an_observed_red_does(self):
        self.assertEqual(C.OBSERVED, C.probe_red_source())
        self.assertEqual((False, True), C.red_unlock_outcomes())

    def test_a_gate_that_unlocks_on_a_claimed_red_reads_reported(self):
        from mokata import tdd_state
        with mock.patch.object(tdd_state, "observed_of",
                               side_effect=lambda d: {k: {} for k in (d or {}).get("red", [])}):
            self.assertEqual(C.REPORTED, C.probe_red_source())
        self.assertEqual(C.OBSERVED, C.probe_red_source())


class TheCodeGatesAreAllProbed(unittest.TestCase):
    """M3 — every gate GATE-1 names fires, and HAR-1's secret guard runs."""

    def test_the_four_outcomes_and_the_secret_guard_hold(self):
        o = C.code_gate_outcomes()
        self.assertEqual("spec-persisted", o["approach_no_spec"])
        self.assertEqual("no-code-without-failing-test", o["spec_no_red"])
        self.assertEqual("spec-scope", o["outside_scope"])
        self.assertEqual("spec-scope", o["outside_task"])
        self.assertTrue(o["inside_scope_with_observed_red_allowed"])
        self.assertTrue(o["no_run_allowed"])
        self.assertTrue(C.probe_secret_guard())

    def test_a_gate_that_stops_firing_makes_the_probe_false(self):
        from mokata import gate_hook
        real = gate_hook.check_write
        for gate, only in (("no-code-without-failing-test", None), ("spec-scope", "src/other/app.py"),
                           ("spec-scope", "src/ok/other.py")):
            def lax(root, path, run_id=None, content="", session_id=None, _g=gate, _p=only):
                out = real(root, path, run_id, content, session_id)
                if out.gate == _g and (_p is None or path == _p):
                    return gate_hook.GateOutcome(True, "mutant")
                return out
            with self.subTest(gate=gate, path=only), mock.patch.object(gate_hook, "check_write", side_effect=lax):
                self.assertFalse(C.probe_code_writes())

    def test_a_missing_secret_guard_wiring_drops_the_hars_clause(self):
        from mokata import harness_bridge
        wiring = {e: [s for s in specs if s["script"] != "secret_guard.py"]
                  for e, specs in harness_bridge._EXPECTED_HOOK_WIRING.items()}
        with mock.patch.object(harness_bridge, "_EXPECTED_HOOK_WIRING", wiring):
            self.assertFalse(C.probe_secret_guard())
            f = C.facts()
        self.assertNotIn("run the secret guard", _render("HAR-1", f))
        self.assertIn("run the secret guard", _render("HAR-1", C.facts()))


class _Reach:
    """A module-aware reachability over mokata's own source: from a handler, follow every name it uses
    (call or reference) that resolves, through that module's imports, to a function defined in `src/mokata`,
    up to `DEPTH` hops; report the write sites (the writer classes of `_writer_classes`, plus `WRITE_DOORS`)
    it reaches. It resolves names, not types, so `self.x()` and dynamic dispatch are not followed — what it
    cannot see it does not claim (a route it finds writing is certainly writing)."""

    DEPTH = 6

    def __init__(self):
        import _writer_classes as W
        self.sites = {(f, q.split(".")[-1]) for f, q in W.CLASSES if f != "swallow.py"}  # X2a: _writegraph.CLOSURE_STOPS
        self.doors = set(C.WRITE_DOORS)
        self._mods = {}

    def _module(self, dotted):
        import ast
        import importlib.util
        if dotted in self._mods:
            return self._mods[dotted]
        info = None
        try:
            spec = importlib.util.find_spec(dotted)
        except (ImportError, ValueError):
            spec = None
        if spec and spec.origin and spec.origin.endswith(".py") and "mokata" in dotted:
            with open(spec.origin, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            pkg = dotted if spec.submodule_search_locations else dotted.rpartition(".")[0]
            defs, imports = {}, {}
            for n in ast.walk(tree):
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    defs.setdefault(n.name, []).append(n)
                elif isinstance(n, ast.ImportFrom):
                    base = self._abs(pkg, n.level, n.module)
                    for al in n.names:
                        imports[al.asname or al.name] = (base, al.name)
                elif isinstance(n, ast.Import):
                    for al in n.names:
                        imports[al.asname or al.name.split(".")[0]] = (al.name, None)
            rel = _support.posix_rel(spec.origin, os.path.join(ROOT, "src", "mokata"))
            info = (rel, defs, imports)
        self._mods[dotted] = info
        return info

    @staticmethod
    def _abs(pkg, level, module):
        if not level:
            return module or ""
        parts = pkg.split(".")
        parts = parts[:len(parts) - (level - 1)]
        return ".".join(parts + ([module] if module else []))

    def hits(self, handler):
        import ast
        import inspect
        import textwrap
        mod = inspect.getmodule(handler).__name__
        node = ast.parse(textwrap.dedent(inspect.getsource(handler)))
        found, seen = set(), set()
        todo = [(mod, node, 0)]
        while todo:
            m, nd, depth = todo.pop()
            info = self._module(m)
            if info is None:
                continue
            rel, defs, imports = info
            for n in ast.walk(nd):
                refs = []
                if isinstance(n, ast.Name):
                    refs.append((None, n.id))
                elif isinstance(n, ast.Attribute):
                    base = n.value.id if isinstance(n.value, ast.Name) else None
                    refs.append((base, n.attr))
                for base, name in refs:
                    if name in self.doors:
                        found.add(name)
                    target_mod, target = None, name
                    if base is None:
                        if name in imports and imports[name][1]:
                            target_mod, target = imports[name]
                        elif name in defs:
                            target_mod = m
                    elif base in imports and imports[base][1] is None:
                        target_mod = imports[base][0]
                    elif base in imports and imports[base][1]:
                        target_mod = imports[base][0] + "." + imports[base][1]
                    if not target_mod:
                        continue
                    sub = self._module(target_mod)
                    if sub is None or target not in sub[1]:
                        continue
                    if (sub[0], target) in self.sites:
                        found.add(f"{sub[0]}:{target}")
                    key = (target_mod, target)
                    if key in seen or depth >= self.DEPTH:
                        continue
                    seen.add(key)
                    for d in sub[1][target]:
                        todo.append((target_mod, d, depth + 1))
        return found


def _ide_stack():
    try:
        import starlette  # noqa: F401
        from mokata.ide.server import build_app; from mokata.ide.appstate import AppState  # noqa: F401
        return True
    except ImportError:  # pragma: no cover - the [ide] extra is absent
        return False


@unittest.skipUnless(_ide_stack(), "the IDE web stack is not installed")
class TheRouteLabelsAreGradedAgainstTheHandlers(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from mokata.ide.server import build_app; from mokata.ide.appstate import AppState
        from mokata.init import init_repo
        cls._tmp = tempfile.TemporaryDirectory()
        d = os.path.realpath(cls._tmp.name)
        subprocess.run(["git", "init", "-q", d], check=True)
        init_repo(root=d, profile="standard", assume_yes=True, out=lambda _s: None)
        cls.app = build_app(AppState(d, "t" * 40, 7777, None, False))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _closure_hits(self, handler):
        return _Reach().hits(handler)

    def test_meaning_is_not_a_read(self):
        self.assertNotIn(C.IDE_READ, C.IDE_WRITE_CATEGORIES["POST /api/meaning"])

    def test_no_route_labelled_read_has_a_handler_that_reaches_a_write_site(self):
        bad = {}
        for spec in self.app.state.registry.specs():
            if spec.kind != "action":
                continue
            for m in spec.methods:
                key = f"{m} {spec.path}"
                if C.IDE_READ in C.IDE_WRITE_CATEGORIES.get(key, ()):
                    hits = self._closure_hits(spec.handler)
                    if hits:
                        bad[key] = sorted(hits)
        self.assertEqual({}, bad, "a route labelled read reaches a write site; relabel it")

    def test_the_grader_finds_the_meaning_handler_as_a_writer(self):
        # the route's handler hands the work to `state.source.meaning` (dynamic dispatch the grader does not
        # follow, named in the report); the method it reaches builds the index.
        import inspect
        from mokata.ide import source
        real = [c for _n, c in inspect.getmembers(source, inspect.isclass)
                if "search.meaning" in (inspect.getsource(c.meaning) if hasattr(c, "meaning") else "")][0]
        self.assertTrue(_Reach().hits(real.meaning), "a meaning search builds the index under .mokata/")

    def test_the_grader_finds_a_merge_handler_as_a_writer(self):
        merge = [s for s in self.app.state.registry.specs() if s.path == "/api/worktree/merge"][0]
        self.assertTrue(self._closure_hits(merge.handler), "the grader must see that merge writes")


class TheEgressNetIsWide(unittest.TestCase):

    def test_every_call_form_is_matched_and_each_has_a_clean_twin(self):
        rx = re.compile(C.EGRESS_PATTERN)
        offenders = ["urllib.request.urlopen(u)", "http.client.HTTPSConnection(h)", "socket.create_connection(a)",
                     "requests.get(u)", "httpx.get(u)", "hf_hub_download(repo, f)", "snapshot_download(r)",
                     "psycopg.connect(dsn)", "psycopg2.connect(dsn)",
                     '_git(root, "fetch", "origin")', 'git_safe(root, "push", "origin")',
                     'subprocess.run(["gh", "api", u])', 'subprocess.run(["curl", u])', 'run(["wget", u])',
                     'run(["pip", "install", p])', 'run(["uvx", "mokata"])', 'run(["git", "ls-remote", u])']
        twins = ["os.path.join(a, b)", '_git(root, "status")', 'subprocess.run(["ls", "-l"])', "json.loads(x)",
                 "self.requests = []", 'run(["uv", "--version"])']
        for o in offenders:
            with self.subTest(offender=o):
                self.assertTrue(rx.search(o), o)
        for t in twins:
            with self.subTest(twin=t):
                self.assertFalse(rx.search(t), t)

    def test_the_four_modules_the_verifier_found_are_named(self):
        for site in ("ide/diffs.py", "memory/embed.py", "memory/_pg.py", "branch_protection.py"):
            self.assertIn(site, C.EGRESS_SITES)
        for word in ("update check", "pull-request", "model"):
            self.assertIn(word, C.LOCAL_FIRST)


PARAPHRASES = (
    "Agents can't approve their own changes.", "Claude cannot approve its own changes.",
    "An agent is unable to approve its own write.", "No agent can approve a write it proposed.",
    "The model has no way to approve what it wrote.", "Self-approval is impossible.",
    "A model cannot self-approve.", "The agent can never sign off on its own write.",
    "A model cannot\napprove its own writes.", "<p>A model cannot <em>approve</em> its own write.</p>",
    "A model cannot&nbsp;approve its own write.", "| row | A model cannot |\n| approve its own write | x |",
    "- A model cannot\n- approve its own writes", "The window never writes to your repository.",
    "**It never writes to your repository.**", "The review window is view-only.",
    "mokata ide is a read only page.", "the window: read&#8209;only and localhost-only",
    "Every durable write — including code — is human-gated.",
    "All writes (code, memory, config) need your approval.",
    "Every write your agent makes is staged for approval.", "Code changes are human-gated too.",
    "Runs under Claude Code, Cursor, Copilot and Windsurf with the same gates.",
    "Full enforcement in Cursor, Codex and Windsurf.", "Supports every agent with identical guarantees.",
    "Nothing ever leaves your machine.", "mokata makes no network calls, ever.", "The IDE never goes on line.",
    "<td>The window</td><td>never writes to your repository</td>",
    "The extension is read-only — it never writes.",
    "Nothing leaves your machine unless you explicitly wire an external service.",
    # round 3: the verifier's ten further rewordings (N6), two of them verbatim shipped sentences
    "Only you can approve: the agent never gets to sign its own proposals.",
    "An AI assistant is not able to approve the writes it proposes.",
    "There is no path for the model to approve itself.",
    "Even if the model is fooled, durable writes still need your approval.",
    "No mokata durable write happens without a human gate.",
    "Every change mokata persists waits for your explicit sign-off.",
    "Your code and data stay on your laptop, full stop.",
    "mokata never contacts the internet.",
    "The review UI only displays; it cannot modify anything on disk.",
    "mokata ide is purely a viewer \u2014 it makes no changes.",
    "No mokata durable write (memory, specs, config) happens without a human gate, and every gated write lands on an audit ledger.",
    "A durable write is proposed first and approved by a human.",
    "Every durable write is human-gated (preview, then explicit approval).",
    "And every durable write along the way was human-gated and local-first \u2014 nothing left your machine.",
)


class TheVerifiersParaphrasesAreCaught(unittest.TestCase):
    """M6 — the 28 plausible rewordings the verifier planted (plus three) are all found once HTML, entities,
    wrapped lines, table cells and list items are normalised. A survivor would be named, not hidden."""

    def test_every_planted_paraphrase_is_caught(self):
        files = {f"p{i}.md": t for i, t in enumerate(PARAPHRASES)}
        off, _u = sweep(sorted(files), files.__getitem__)
        hit = {o[0] for o in off}
        self.assertEqual([], [t for i, t in enumerate(PARAPHRASES) if f"p{i}.md" not in hit])

    def test_the_honest_twins_are_not_flagged(self):
        twins = ["A tool call cannot approve itself.", "The window edits nothing unless you confirm it.",
                 "Works with eight agents, enforced in one.", "mokata itself sends nothing.",
                 "Code writes are blocked outside the approved spec and test plan during a run.",
                 "Approving needs your approval passphrase, which the agent does not have."]
        files = {f"t{i}.md": t for i, t in enumerate(twins)}
        self.assertEqual([], sweep(sorted(files), files.__getitem__)[0])

    def test_html_is_normalised_before_matching(self):
        text = normalise("a model cannot <em>approve</em> its&nbsp;own write <b>and</b> a&#8209;b")
        self.assertIn("cannot approve its own write", text)
        self.assertIn("a-b", text)

    def test_a_python_file_is_read_for_its_help_strings(self):
        src = 'import argparse\np = argparse.ArgumentParser(description="The review window is read-only and views a repo.")\n'
        self.assertIn("read-only", _py_text("src/mokata/cli_commands/x.py", src))

    def test_an_unreadable_directory_is_not_checkable_never_skipped(self):
        if os.name == "nt":
            self.skipTest("a POSIX mode-000 directory has no Windows equivalent (chmod does not lock a directory there)")
        if os.geteuid() == 0:
            self.skipTest("root can list a mode-000 directory")
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "docs", "locked"))
            with open(os.path.join(d, "docs", "a.md"), "w", encoding="utf-8") as fh:
                fh.write("hello")
            os.chmod(os.path.join(d, "docs", "locked"), 0)
            try:
                files, unreadable = walk_corpus(d, frozenset())
            finally:
                os.chmod(os.path.join(d, "docs", "locked"), 0o700)
            self.assertEqual(["docs/a.md"], files)
            self.assertEqual(["docs/locked"], unreadable)

    def test_javascript_strings_and_mcp_tool_docstrings_are_read(self):
        self.assertIn("src/mokata/ide/static/search.js", corpus())
        self.assertNotIn("src/mokata/ide/static/vendor/cytoscape.min.js", corpus())
        src = 'def remember():\n    """The agent cannot approve its own write, so this tool never does."""\n    return 1\n'
        self.assertIn("cannot approve its own write", _py_text("src/mokata/mcp/tools_x.py", src))
        self.assertNotIn("cannot approve its own write", _py_text("src/mokata/govern/x.py", src),
                         "a developer docstring outside the shown surfaces is not read (a named limit)")
        helper = 'def _helper():\n    """The agent cannot approve its own write, so this helper never does."""\n    return 1\n'
        self.assertNotIn("cannot approve its own write", _py_text("src/mokata/mcp/tools_x.py", helper),
                         "a helper's docstring is developer text: only a registered tool's is sent to the client")
        module = '"""The agent cannot approve its own write, so this module never does."""\n'
        self.assertNotIn("cannot approve its own write", _py_text("src/mokata/cli_commands/x.py", module))
        self.assertIn("nothing leaves your machine", _js_text("const s = 'meaning: local model, nothing leaves your machine';"))
        self.assertEqual("", _js_text("// nothing leaves your machine in a comment"))

    def test_a_printed_string_is_read(self):
        src = 'print("The window never writes to your repository, so run it freely.")\n'
        off, _u = sweep(["src/mokata/x.py"], lambda rel: _py_text(rel, src))
        self.assertEqual("never-writes-repo", off[0][2])

    def test_the_corpus_is_the_mirror_set_and_names_what_it_leaves_out(self):
        files = corpus()
        for rel in ("README.md", "pyproject.toml", "editors/vscode/README.md", "editors/vscode/package.json",
                    "src/mokata/cli_commands/ide.py", "docs/security.md", "overrides/home.html"):
            self.assertIn(rel, files)
        self.assertEqual([], [f for f in files if f.startswith(("docs/build/", "tests/", "scripts/"))])
        self.assertGreater(len(files), 500)


class TheApplyDoorKeepsTheFileAsItWas(unittest.TestCase):

    def test_a_mixed_line_ending_file_keeps_every_line_outside_the_block_as_it_was(self):
        with tempfile.TemporaryDirectory() as d:
            _copy_homes(d)
            path = os.path.join(d, "PRIVACY.md")
            with open(path, "rb") as fh:
                lf = fh.read().replace(b"\r\n", b"\n")
            start = lf.index(b"<!-- mokata:claim:LOC-2:start -->")
            end = lf.index(b"<!-- mokata:claim:LOC-2:end -->") + len(b"<!-- mokata:claim:LOC-2:end -->")
            head = lf[:start].replace(b"\n", b"\r\n")      # CRLF above the block, LF below it
            body = b"<!-- mokata:claim:LOC-2:start -->\nstale\n<!-- mokata:claim:LOC-2:end -->"
            mixed = head + body + lf[end:]
            with open(path, "wb") as fh:
                fh.write(mixed)
            self.assertEqual(["PRIVACY.md"], C.apply(d, _live_facts()))
            with open(path, "rb") as fh:
                after = fh.read()
            self.assertTrue(after.startswith(head), "the CRLF lines above the block are untouched")
            self.assertTrue(after.endswith(lf[end:]), "the LF lines below the block are untouched")
            self.assertNotIn(b"\r\n", after[len(head):len(after) - len(lf[end:])])

    def test_a_stale_block_in_a_crlf_file_is_rewritten_in_crlf(self):
        with tempfile.TemporaryDirectory() as d:
            _copy_homes(d, crlf=True)
            path = os.path.join(d, "README.md")
            with open(path, "rb") as fh:
                data = fh.read()
            stale = data.replace(b"<!-- mokata:claim:HAR-TABLE:start -->\r\n", b"<!-- mokata:claim:HAR-TABLE:start -->\r\nstale\r\n", 1)
            self.assertNotEqual(data, stale)
            with open(path, "wb") as fh:
                fh.write(stale)
            self.assertEqual(["README.md"], C.apply(d, _live_facts()))
            with open(path, "rb") as fh:
                after = fh.read()
            self.assertEqual(data, after, "the file is byte-identical to the CRLF original again")
            self.assertEqual(0, after.replace(b"\r\n", b"").count(b"\n"), "no bare LF was introduced")

    def test_a_bare_root_flag_is_a_usage_error_not_a_crash(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(2, C.main(["--check", "--root"]))


class TheHookProbeIsNotFooled(unittest.TestCase):
    """N4 / Y3 — a hook that refuses everything is not enforcement; a command past the scan limit is refused
    for every shell tool; the secret guard's probe reads the verdict."""

    def test_a_hook_that_refuses_everything_is_not_enforced(self):
        from mokata import hook_gate, hook_cli
        with mock.patch.object(hook_gate, "pretooluse_verdict", return_value=(2, "BLOCKED", "block")):
            self.assertEqual(C.VISIBLE, C.probe_agent_approval())

    def test_the_act_past_256_kib_is_refused_for_every_shell_tool(self):
        from mokata import hook_gate, hook_cli
        from mokata.gate_hook import MAX_SCAN_BYTES
        pad = "echo " + "a" * (MAX_SCAN_BYTES + 10) + "\n"
        self.assertGreater(len(pad), 256 * 1024)
        with C._scratch() as d, mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            for tool in ("Bash", "PowerShell", "Monitor"):
                with self.subTest(tool=tool):
                    self.assertEqual(2, hook_gate.pretooluse_verdict(
                        {"tool_name": tool, "tool_input": {"command": pad + "mokata approve p-1"}, "cwd": d})[0])

    def test_the_probe_drives_the_big_spellings_too(self):
        big = C.big_spellings()
        self.assertEqual({"Bash", "PowerShell", "Monitor"}, {t for t, _c in big})
        self.assertTrue(all(len(c) > 256 * 1024 for _t, c in big))

    def test_a_secret_guard_that_lets_the_key_through_is_not_probed_true(self):
        from mokata import hook_gate, hook_cli
        with mock.patch.object(hook_gate, "pretooluse_verdict", return_value=(0, "", "allow")):
            self.assertFalse(C.probe_secret_guard())
        self.assertTrue(C.probe_secret_guard())


class TheEgressNetCatchesTheNonGetForms(unittest.TestCase):

    def test_post_put_session_and_the_async_clients_are_matched(self):
        rx = re.compile(C.EGRESS_PATTERN)
        for offender in ("requests.post(u, data=d)", "requests.put(u)", "requests.Session()", "httpx.post(u)",
                         "httpx.AsyncClient()", "aiohttp.ClientSession()", "requests.request('GET', u)"):
            with self.subTest(offender=offender):
                self.assertTrue(rx.search(offender), offender)


class TheMeaningHandlerReachesTheDoor(unittest.TestCase):

    @unittest.skipUnless(_ide_stack(), "the IDE web stack is not installed")
    def test_the_grader_sees_build_index_as_a_door(self):
        import inspect
        from mokata.ide import source
        real = [c for _n, c in inspect.getmembers(source, inspect.isclass)
                if "search.meaning" in (inspect.getsource(c.meaning) if hasattr(c, "meaning") else "")][0]
        self.assertIn("build_index", _Reach().hits(real.meaning))
        self.assertIn("build_index", C.WRITE_DOORS)


@unittest.skipUnless(_ide_stack(), "the IDE web stack is not installed")
class TheReadLabelledRoutesLeaveTheTreeAlone(unittest.TestCase):
    """N5 — the static grader cannot follow `state.source.*`, so every route labelled read is also DRIVEN in
    a scratch repo and the tree is diffed before and after. A route that writes must carry a write label."""

    BODIES = {
        "/api/search": {"q": "def", "mode": "word", "sync_ms": 5000},
        "/api/locate": {"text": "src/m0.py:1"},
        "/api/highlight/snippet": {"path": "src/m0.py", "text": "def f0(): pass"},
        "/api/highlight/diff": {"path": "src/m0.py", "old": "a", "new": "b"},
        "/api/diff/intraline": {"pairs": [["a", "b"]]},
        "/api/table/export": {"rows": [["a"]], "format": "csv"},
    }

    def _snap(self, d):
        out = {}
        for dp, dn, fn in os.walk(d):
            dn[:] = [x for x in dn if x != ".git"]
            for f in fn:
                p = os.path.join(dp, f)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                out[_support.posix_rel(p, d)] = (st.st_size, st.st_mtime_ns)
        return out

    def test_every_read_labelled_route_has_a_body_and_changes_nothing(self):
        from starlette.testclient import TestClient
        from _ide_pair import pair
        from _ide_follow import Following
        from mokata.ide.server import build_app; from mokata.ide.appstate import AppState
        from mokata.init import init_repo
        reads = sorted(r.split(" ", 1)[1] for r, cats in C.IDE_WRITE_CATEGORIES.items() if C.IDE_READ in cats)
        self.assertEqual(sorted(self.BODIES), reads, "a read-labelled route needs a driving body here")
        with tempfile.TemporaryDirectory() as raw:
            d = os.path.realpath(raw)
            subprocess.run(["git", "init", "-q", d], check=True)
            os.makedirs(os.path.join(d, "src"))
            for i in range(3):
                with open(os.path.join(d, "src", f"m{i}.py"), "w", encoding="utf-8") as fh:
                    fh.write(f"def f{i}(x):\n    return g{i}(x)\n\ndef g{i}(y):\n    return y\n")
            init_repo(root=d, profile="standard", assume_yes=True, out=lambda _s: None)
            raw_client = TestClient(build_app(AppState(d, "t" * 40, 9999, None, False)),
                                    base_url="http://127.0.0.1:9999")
            pair(raw_client)
            c = Following(raw_client)
            for path, body in self.BODIES.items():
                with self.subTest(route=path):
                    before = self._snap(d)
                    c.post(path, json=body, headers={"Origin": "http://127.0.0.1:9999"})
                    after = self._snap(d)
                    self.assertEqual([], sorted(k for k in after if before.get(k) != after[k]))


# ====================================================================== the two tiers (round 5)
#: D28: trust prose lives in ONE place. A sentence is read by a deterministic rule over the derived corpus (no
#: language model, no list of phrasings) and falls in one of two tiers:
#:
#:   TIER U (universal): a sentence about mokata as a whole that puts a quantifier next to a trust word
#:     (every / all / each / nothing / never / no / none / only ... write / leave / send / approve / gate /
#:     read-only / local). It must be atom text, or not exist. ZERO exemptions are allowed for tier U.
#:   TIER F (feature fact): a sentence about ONE named command, tool or feature, or a trust-shaped sentence
#:     that carries no quantifier. It is allowed as atom text, or as a whole-sentence exemption row with a
#:     reason written for that sentence alone.
#:
#: A sentence qualifies when it speaks about writes, gating, approval, read-only-ness or the network in the
#: shape of a promise (the proximity rules below, plus the STRICT tier for the files a reader meets first).
_WRITE = re.compile(r"\b(?:writ(?:e|es|ten|ing)|wrote|commit(?:s|ted|ting)?|persist(?:s|ed)?|sav(?:e|es|ed|ing)|"
                    r"record(?:s|ed)?|edit(?:s|ed)?|modif(?:y|ies|ied)|mutat\w*|chang(?:e|es|ed))\b", re.I)
_GATE = re.compile(r"\b(?:gate[ds]?|gating|approv\w*|human|consent|without you|without a human|read[- ]?only|"
                   r"view[- ]?only|no code path|sign[- ]?off|permission|confirm\w*|staged|propose[ds]?|on its own)\b"
                   r"|your (?:explicit )?(?:yes|say|word)", re.I)
_WRITEW = (r"(?:writ(?:e|es|ten|ing)|wrote|commit(?:s|ted)?|persist(?:s|ed)?|sav(?:e|es|ed)|edit(?:s|ed)?|"
           r"modif\w+)")
#: a universal or absolute word close to a write act, in either order ("every write", "nothing is written",
#: "writes nothing", "can't write anything", "no code path writes")
_ABS = re.compile(r"\b(?:every|all|any|each|no|nothing|never|always|(?<!-)only|read[- ]?only|cannot|can't|without|none)\b(?:\W+\w+){0,5}?\W+"
                  + _WRITEW + r"\b|\b" + _WRITEW + r"\b(?:\W+\w+){0,4}?\W+(?:never|nothing|without|(?<!-)only|always|anything|on its own|unless)\b",
                  re.I)
#: A network word. `leaves` / `left` / `sends` / `sent` are everyday verbs ("the harness leaves silent", "comments sent to
#: the agent"), so they count only when the sentence says what leaves or is sent out: a machine, a host, a network, data
#: sent anywhere or to a service, or an absolute ("nothing is sent", "never leaves") in front of them.
_NET_OBJ = (r"(?:machine|computer|laptop|device|host|network|internet|disk|premises|anywhere|elsewhere|outside|off|out|"
            r"remote|server|cloud|third|external|service|api|data|code|content|anything|nothing|telemetry|usage|analytics|upload\w*|"
            r"your (?:repo|project|checkout|files?|code))")
_NET = re.compile(r"\b(?:goes? (?:anywhere|off)|uploads?|uploaded|offline|outbound|transmit\w*|network|"
                  r"internet|phones? home|telemetry|egress)\b|"
                  r"\b(?:leaves?|leaving|left|sends?|sent|sending)\b(?:\W+\w+){0,4}?\W+" + _NET_OBJ + r"\b|"
                  r"\b(?:nothing|never|nobody|no one|none|no data|anything|always|cannot|can't)\b(?:\W+\w+){0,3}?\W+"
                  r"(?:leaves?|leaving|left|sends?|sent|sending)\b", re.I)
_NET_ABS = re.compile(r"\b(?:never|nothing|no one|nobody|always|(?<!-)only|cannot|can't|none|no data|fully|entirely|"
                      r"nowhere|no|anything|zero)\b", re.I)
#: The STRICT tier, for the files a reader meets first (and every file a test plants a sentence in): a sentence
#: qualifies when it names a write/approval/gate/network act (`_TOPIC_S`) and carries ANY absolute word
#: (`_STRONG_S`). Broad on purpose: it is cheap, deterministic and needs no phrasing; the cost is a larger
#: reviewed list, and these files are few. The rest of the corpus uses the narrower proximity rule above.
STRICT_FILES = ("README.md", "SECURITY.md", "PRIVACY.md", "llms.txt", "docs/index.md", "docs/security.md",
                "docs/getting-started.md", "overrides/home.html", "editors/vscode/README.md",
                "editors/vscode/package.json", "editors/vscode/mcp/mokata.mcp.json", "docs/how-to/review-agent-work.md",
                ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json",
                "pyproject.toml", "packaging/homebrew/mokata.rb")
STRICT_PLANTED = "planted.md"          # the self-test plants its sentences in a file that is read strictly
LOOSE_PLANTED = "planted-loose.md"     # ... and in one the narrower proximity rule reads (a non-strict file)
_TOPIC_S = re.compile(r"\b(?:writ(?:e|es|ten|ing)|wrote|commit(?:s|ted|ting)?|persist(?:s|ed)?|sav(?:e|es|ed|ing)|edit(?:s|ed)?|"
                      r"modif\w+|approv\w*|self-approv\w*|sign(?:s|ed)?[- ]?off|consent|gate[ds]?|gating|"
                      r"read[- ]?only|view[- ]?only|leaves?|leaving|offline|outbound|transmit\w*|network|internet|telemetry|egress|"
                      r"human-gated)\b", re.I)
_STRONG_S = re.compile(r"\b(?:never|nothing|nobody|no one|none|(?<!-)only|read[- ]?only|view[- ]?only|always|every|everything|all|any|anything|each|without|unless|"
                       r"cannot|can't|unable|not able|impossible|full stop|exceptions?|unsupervised|on its own|"
                       r"no way|no path|will not|won't|human-gated|fully|entirely|no\s+\w+\s+(?:can|is|are|may))\b", re.I)
EXEMPTIONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_claim_exemptions.tsv")

#: TIER U: a universal claim about mokata's writes, gating or network as a whole. Four shapes, each a
#: quantifier ranging over mokata's own writes or reach, next to the trust word it promises about:
#:   1. every / all / each / any write (durable write, MCP write, change, action) ... gated / approved / staged /
#:      human / consent / ledger / audit / local / read-only
#:   2. no / nothing / never + a write act ... without / unless / until / before + approval / you / a human
#:   3. nothing / never / no data ... leaves / is sent / uploaded / transmitted / phones home
#:   4. mokata never / only / always / cannot ... (a write or network act), or "mokata is read-only / local-only /
#:      human-gated / offline"
_U_WRITE = r"(?:writ(?:e|es|ten|ing)|wrote|commit\w*|persist\w*|sav(?:e|es|ed|ing)|stor(?:e|es|ed|ing)|edit\w*|modif\w+|alter\w*|delet\w+|overwr\w+)"
_U_WRITE4 = r"(?:writ(?:e|es|ten|ing)|wrote|commit\w*|edit\w*|modif\w+|alter\w*|delet\w+|overwr\w+)"
_U_GATEW = (r"(?:gate[ds]?|gating|approv\w*|human\w*|consent|sign[- ]?off|propos\w+|stag(?:e|es|ed)|"
            r"read[- ]?only|your (?:explicit )?(?:yes|say|word|ok)|you (?:say|allow|confirm|agree))")
_U_NEAR = re.compile(
    r"\b(?:every|all|each|any|everything|anything)\b(?:\W+\w+){0,3}?\W+(?:writes?|durable|changes?|actions?|mutations?)\b(?:\W+\w+){0,8}?\W+\b" + _U_GATEW + r"\b"
    r"|\b" + _U_GATEW + r"\b(?:\W+\w+){0,3}?\W+\b(?:every|all|each|any)\b(?:\W+\w+){0,3}?\W+(?:writes?|durable|changes?|actions?)\b"
    r"|\b(?:no|nothing|never|none)\b(?:\W+\w+){0,4}?\W+" + _U_WRITE + r"\b(?:\W+\w+){0,6}?\W+(?:without|unless|until|before|except)\b"
    r"|\b(?:no|nothing|never|none)\b(?:\W+\w+){0,3}?\W+(?:leaves?|leaving|sent|uploaded|transmitted|phones? home)\b"
    r"|\bmokata\b(?:\W+\w+){0,2}?\W+(?:never|only|always|cannot|can't)\b(?:\W+\w+){0,3}?\W+(?:" + _U_WRITE4 + r"|sends?|uploads?|touch\w*|contacts?)\b"
    r"|\bmokata\b(?:\W+\w+){0,2}?\W+(?:is|stays|runs|works)\b(?:\W+\w+){0,2}?\W+(?:read[- ]?only|local[- ]?only|human[- ]?gated|offline|private)\b", re.I)

#: The number of exemption rows (tier F only), pinned with `==`: a fix deletes its row and lowers this, a new
#: row raises it in the same diff where a reviewer sees both.
EXEMPTION_COUNT = 255
MIN_REASON_WORDS = 10


def _cli_paths():
    import argparse
    from mokata import cli
    paths = set()

    def walk(parser, path):
        if path:
            paths.add(" ".join(path))
        for a in parser._actions:
            if isinstance(a, argparse._SubParsersAction):
                for name, sub in a.choices.items():
                    walk(sub, path + [name])
    walk(cli.build_parser(), [])
    return paths


_NAMES = []


def known_names():
    """The names a sentence about ONE feature uses, derived from the code: every CLI command word, every MCP
    tool, every skill and every gate id."""
    if not _NAMES:
        from mokata.mcp import registry
        from mokata.mcp import server as _server  # noqa: F401  (registers the tools)
        from mokata import skills as _skills, skill_contracts
        words = set()
        for p in _cli_paths():
            words.update(p.split())
        tools = {t.name for t in registry.TOOLS}
        names = set(words) | tools | set(_skills.SKILL_NAMES) | set(skill_contracts.GATES) | {
            "secret-guard", "gate-guard", "write-gate", "mokata"}
        _NAMES.append((frozenset(n.lower() for n in names), frozenset(words), frozenset(tools)))
    return _NAMES[0]


def named_subject(sent):
    """True when the sentence is about a NAMED command, tool, skill, gate, flag or file: a code span that starts
    with one of `known_names()` (or a flag, or a path), `mokata <command>`, `/mokata:<skill>`, or a tool name."""
    names, words, tools = known_names()
    for m in re.finditer(r"`([^`]+)`", sent):
        tok = re.sub(r"^(?:/mokata:|mokata[ _])", "", m.group(1).strip()).split(" ")[0].strip("(),.;:").lower()
        if tok in names or tok.startswith("--") or tok.startswith("~/") or tok.startswith(".") or "/" in tok:
            return True
    if re.search(r"\bmokata (?:" + "|".join(sorted(re.escape(w) for w in words if re.match(r"^[a-z][a-z-]+$", w))) + r")\b", sent):
        return True
    if re.search(r"/mokata:[a-z-]+", sent):
        return True
    return any(re.search(r"\b" + re.escape(t) + r"\b", sent) for t in tools if "_" in t)


#: A named command, tool or gate makes a quantified sentence a fact about THAT feature, unless the sentence is
#: also about mokata as a whole (it says "mokata", "durable", "MCP" or a bare "every write").
_WHOLE = re.compile(r"\bmokata\b(?!['\u2019]s\b|\s+(?:approve|gate|memory|audit|export|setup|update|doctor|govern|sync|init|spec|progress|"
                    r"worktree|plan|mcp|ide|config|run|resume|enter|baseline|bench|tour)\b)|\bdurable\b|\bMCP\b|\bevery (?:write|change)\b", re.I)


#: Trust vocabulary, in ANY grammatical position (verify7 M2): `human-gated` as an adjective, a predicate or a
#: tagline, "gated by a human", "only you can", "never automatic", "stops the agent", "unless you ... say so", and
#: "on its own" next to a write or an approval act. Each is a promise about mokata as a whole wherever it sits, so
#: outside atom text a sentence carrying one is tier U, whatever it names, and has no exemption path.
_U_ACT = r"(?:writ\w*|commit\w*|chang\w+|edit\w*|modif\w+|sav\w+|stor\w+|approv\w+|persist\w*|delet\w+|merg\w+|appl(?:y|ies|ied)|overwr\w+)"
_U_CAN = r"approv\w+|commit\w*|writ\w+|run|apply|chang\w+|edit|merge|decid\w+|confirm|sign|sav\w+|delet\w+|authori[sz]e|allow|say"
_U_NEG = r"(?:never|cannot|can't|can not|won't|will not|does not|doesn't|do not|don't|not|nothing|no)"
_U_VOCAB = re.compile(
    r"(?<![\w-])human[-\u2010\u2011 ]?gated\b|\bgated by (?:a |the |an |your )?(?:humans?|people|persons?|you|users?)\b|"
    r"\bonly (?:you|(?:a |the )?humans?|(?:a )?persons?|people|(?:the )?users?) can (?:" + _U_CAN + r")\b|"
    r"\bnever[-\u2010\u2011 ]automatic(?:ally)?\b|\b(?:stops?|stopped|stopping) (?:the |your )?agents?\b|\bunless you\b(?:\W+\w+){0,4}?\W+say so\b|"
    r"\b" + _U_NEG + r"\b(?:\W+\w+){0,6}?\W+" + _U_ACT + r"\b(?:\W+\w+){0,5}?\W+on (?:its|their) own\b", re.I)


def sentence_tier(sent):
    """`"U"` for a sentence about mokata as a whole: a quantifier ranging over mokata's writes or reach next to
    the trust word it promises about (`_U_NEAR`), with no single named subject (or a subject that is mokata
    itself). Anything else that qualifies is a fact about one feature, tier `"F"`."""
    if _U_VOCAB.search(sent):
        return "U"
    if _U_NEAR.search(sent) and (not named_subject(sent) or _WHOLE.search(sent)):
        return "U"
    return "F"


def _split_sentences(para):
    """Sentences of one paragraph, split only where a sentence ends; a fragment shorter than 14 characters
    ("Always.") belongs to the sentence before it, so a claim cannot hide in a tail, and a bare answer to a
    question ("Is anything leaving my machine? No ...") stays one sentence with its question."""
    pieces = [p for p in re.split(r"(?<=[.!?])\s+", para) if p.strip()]
    out = []
    for p in pieces:
        if out and (len(p) < 14 or (out[-1].rstrip().endswith("?") and re.match(r"(?:No|Yes|Nothing|Never|Not)\b", p))):
            out[-1] += " " + p
        else:
            out.append(p)
    return out


_ATTR = re.compile(r"""\b(?:title|alt|aria-label|aria-description|aria-roledescription|placeholder|data-[\w-]+|content)"""
                   r"""\s*=\s*(?:"([^"]{12,})"|'([^']{12,})')""", re.I)


def _attribute_paragraphs(text):
    """`(line, value)` of the attribute values a reader meets (`title=`, `alt=`, `aria-label`, `data-*`): a tag is
    dropped from the prose, its attribute is not."""
    out = []
    for m in _ATTR.finditer(text):
        import html as _html
        value = _html.unescape(m.group(1) or m.group(2))
        if not re.search(r"\s", value.strip()):
            continue          # an identifier or a URL path (`data-demo="tutorials/…#d13"`) is not a sentence
        out.append((text.count("\n", 0, m.start()) + 1, value))
    return out


#: `read-only`, `propose-only` and `gated-write` named together are the values of the trust dial (a setting), and
#: "read-only" there is a level name; a sentence that lists them as values makes no promise about what mokata writes.
_DIAL_LEVELS = re.compile(r"[`\"']?read-only[`\"']?(?=\W{1,16}[`\"']?propose-only)")
_MD_LINK = re.compile(r"\[[^\]]*\]\([^)]*\)")


def _link_density(sent):
    """The share of a line that is link syntax (`[label](target)`): a navigation bullet is mostly links."""
    return sum(len(m.group(0)) for m in _MD_LINK.finditer(sent)) / max(len(sent), 1)


#: Fenced blocks (verify7 M1). A tutorial prints mokata's output in a ```` ```text ```` block, and a line of it that makes
#: a trust claim is a sentence a reader meets as the product's own words. So the output lines of every fence kind
#: that holds output (`text`, `console`, an untagged fence, and the output lines of `bash`/`sh`) are read with the
#: prose classifier, one line to a unit. A command line is not output: only its trailing `# comment` is read.
#: Fences that hold code (`python`, `json`, `yaml`, `sql`...) are read by the parameter check, not as prose.
_FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})([^\n]*)\n(.*?)^[ \t]*\1[ \t]*$", re.S | re.M)
_OUTPUT_FENCES = ("", "text", "txt", "console", "output", "bash", "sh", "shell", "zsh")
_SHELL_FENCES = ("", "bash", "sh", "shell", "zsh")
_COMMAND_WORDS = frozenset(
    "mokata mokata-hook pip pip3 python python3 pipx uv uvx brew git cd npm npx export cat mkdir cp mv claude gh cosign command "
    "sh bash source echo curl make rm chmod ls cargo docker env set unset code sudo tar unzip open test printf cut grep sed awk "
    "head tail find xargs sort wc kill sleep which type true false exit".split())
_HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?")


def _is_command(line):
    """True for a shell command line: a prompt (`$ `), an assignment, a function definition, a path, a flag
    continuation or a first word that names a program; a bare `mokata` word followed by a non-word (`mokata · tour`) is
    output."""
    t = line.lstrip("$ ").strip() if line.lstrip().startswith("$") else line.strip()
    if line.lstrip().startswith("$"):
        return True
    if re.match(r"^(?:[A-Za-z_][A-Za-z0-9_]*=|\S+\(\)|\./|~/|/|--?[A-Za-z]|\\$|[}\])]$)", t) or t.startswith(("scripts/", "mokata-")):
        return True
    word = re.split(r"\s+", t, 1)[0]
    if word == "mokata":
        rest = t[len("mokata"):].lstrip()
        return rest == "" or re.match(r"[a-z<\-/\\$\"'.]", rest) is not None
    return word in _COMMAND_WORDS


def fence_output_lines(tag, body):
    """`[(offset, text)]` of the lines of a fenced block `body` (tag `tag`) that a reader meets as prose or output; the
    offset is the line's index inside the body. Heredoc bodies and quoted multi-line commands are skipped."""
    if tag not in _OUTPUT_FENCES:
        return []
    out, skip_until, open_quote, cont = [], None, False, False
    for i, raw in enumerate(body.split("\n")):
        line = raw.rstrip()
        if skip_until is not None:
            if line.strip() == skip_until:
                skip_until = None
            continue
        if open_quote:
            if line.count('"') % 2 == 1:
                open_quote = False
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith("#!"):
            continue
        if tag in ("text", "txt", "console", "output") and not stripped.startswith("$"):
            out.append((i, stripped))
            continue
        if cont or _is_command(line):
            hd = _HEREDOC.search(line)
            if hd:
                skip_until = hd.group(1)
            elif line.count('"') % 2 == 1:
                open_quote = True
            cont = line.endswith("\\")
            m = re.search(r"\s#\s+(.{12,})$", line)
            if m:
                out.append((i, m.group(1).strip()))
            continue
        if stripped.startswith("#"):
            out.append((i, stripped.lstrip("# ").strip()))
        else:
            out.append((i, stripped))
    return out


def read_fences(text):
    """`text` with every fenced block replaced by its readable lines, each as its own list item on the line it stood on
    (so a line number is still the file's line number); the fences of code are blanked."""
    def one(m):
        tag = (m.group(2).strip().split() or [""])[0].lower()
        body = m.group(3)
        keep = dict(fence_output_lines(tag, body))
        lines = ["" for _ in range(body.count("\n") + 2)]       # the opening fence, the body lines, the closing fence
        for i, t in keep.items():
            lines[i + 1] = "- " + t
        return "\n".join(lines)
    return _FENCE.sub(one, text)


_ROUTING = re.compile(r"^(?:[-*+]\s+|when[_ ]to[_ ]use:\s*)?(?:engage when|do not engage)\b", re.I)


def _not_a_candidate(sent):
    """What the classifier does not read, by SHAPE and never by file (verify7 M3): inline CSS (a `{` with three
    or more `prop: value;` declarations), a bare question (a heading or a prompt that ends in `?`: the answer under it
    is read on its own), a strip of labels (three or more ` · ` separators) and a skill's routing text (`Engage when
    ...` or `Do NOT engage ...`, which say when to pick the skill)."""
    if "{" in sent and len(re.findall(r"[\w-]+\s*:\s*[^;{}:]+;", sent)) >= 3:
        return True
    if sent.rstrip().endswith("?"):
        return True
    if sent.count(" \u00b7 ") >= 3:
        return True                       # a badge or id strip (`a · b · c · d`) is a list of labels, not a sentence
    return bool(_ROUTING.match(sent.strip()))


def tiered_sentences(text, strict_tier=False):
    """`[(first line number, sentence, tier)]` for every qualifying sentence of `text` (after `normalise`). The
    strict tier also reads the whole file as one run of words, so a promise split across table cells, rows or
    list items is still one sentence."""
    out = []
    seen = set()
    blank = lambda m: "\n" * m.group(0).count("\n")         # noqa: E731  (keeps every later line number)
    text = re.sub(r"<!--.*?-->", blank, text, flags=re.S)    # a marker or a comment is not a sentence
    prose = _FENCE.sub(blank, text)    # the file's prose without its fenced blocks (the strict tier's one run of words)
    text = read_fences(text)           # a fenced block: its output lines are read, its code and commands are not
    units = list(_attribute_paragraphs(text)) + list(_paragraphs(text))
    if strict_tier:
        units.append((0, _joined(prose)))
    for lineno, para in units:
        joined_unit = strict_tier and lineno == 0
        for sent in _split_sentences(para):
            if len(sent) < 12 or sent in seen or (joined_unit and len(sent) > 300):
                continue          # a joined run longer than a long sentence is table glue, not a sentence
            if _link_density(sent) > 0.5:
                continue          # a navigation line (a list of links) says nothing itself
            if _not_a_candidate(sent) and not _U_VOCAB.search(sent):
                continue          # a stylesheet, a bare question or routing text is not a statement, unless it carries trust vocabulary (FIX-1)
            if joined_unit and any(prior in sent for prior in seen):
                continue          # the joined run only restates a sentence already read on its own
            probe = _DIAL_LEVELS.sub("level", sent)           # the three level names, as values, are not a claim
            near = (_ABS.search(probe) and _GATE.search(probe)) or (_NET.search(probe) and _NET_ABS.search(probe))
            strict = strict_tier and _TOPIC_S.search(probe) and _STRONG_S.search(probe)
            if near or strict or (not joined_unit and sentence_tier(probe) == "U"):
                seen.add(sent)
                out.append((lineno, sent, "F" if joined_unit else sentence_tier(probe)))
    return out


def claim_sentences(text, strict_tier=False):
    return [(n, s) for n, s, _t in tiered_sentences(text, strict_tier)]


def squash(sentence):
    """The comparison form: markdown, tags, backticks and case removed, whitespace collapsed."""
    t = re.sub(r"<!--.*?-->", "", sentence, flags=re.S)
    t = re.sub(r"[`*_>|#]", "", normalise(t))
    t = re.sub(r"\s+", " ", t).strip().lower().rstrip(".:;, ").strip()
    return re.sub(r"^[-+]\s+", "", t)                  # a list marker is layout: a bullet and its paragraph are one sentence


def _atom_texts():
    """Every text an atom can put in the tree: the render of every block under the live probes (and under the
    snapshot), plus the constants the Python surfaces import."""
    f = C.facts()
    texts = []
    for approval in (C.ENFORCED, C.VISIBLE):
        for red in (C.OBSERVED, C.REPORTED):
            for ws in (f["write_surfaces"], C.SNAPSHOT_WS, dict(C.SNAPSHOT_WS, cli_yes=[], cli_direct=[])):
                variant = dict(f, agent_approval=approval, red_source=red, write_surfaces=ws)
                texts += [_render(b, variant) for b in C.RENDER]
    texts += [C.GATE_1, C.GATE_2, C.GATE_3, C.GATE_4_BODY, C.STG_P, C.SK_SCAN, C.GROUNDING, C.AP_4, C.AP_5,
              C.LOCAL_FIRST, C.IDE_3_HELP, C.HAR_3_FOOTER, *C.APPROVAL_SENTENCES,
              *C.IDE_CATEGORIES.values(), *C.IDE_NETWORK.values()]
    return texts


def atom_raw_sentences(paragraphs_only=False):
    """The WHOLE sentences of every atom text, as written (not squashed): what `sentence_tier` classifies. The
    joined run of a whole text (a heading glued to the sentence under it) is read too, unless `paragraphs_only`."""
    out = set()
    for t in _atom_texts():
        for _n, para in _paragraphs(t):
            out.update(x.strip() for x in _split_sentences(para))
        if not paragraphs_only:
            out.update(x.strip() for x in _split_sentences(_joined(t)))
    out.discard("")
    return frozenset(out)


def atom_sentences():
    """The WHOLE sentences of every atom text, squashed (verify4 M3: a fragment of an atom sentence is not atom
    text, so the comparison is a set membership, never `in` a blob)."""
    out = {squash(x) for x in atom_raw_sentences()}
    out.discard("")
    return frozenset(out)


#: An atom sentence that `sentence_tier` classifies U (a quantifier over mokata's writes or reach), each with the
#: reason it is true as written (verify5 M2). Atom text is exempt from the tier rule only through this list, so a
#: new universal in `claims.py` is a red here and not a pass.
ATOM_TIER_U = {
    "MCP write proposals are staged: the agent gets a proposal id and nothing commits until you approve it with "
    "`mokata approve <id>`.":
        "its subject is the MCP write proposals only: it says what a proposal id is and what approving one with the named command does",
    "mokata is local-first: nothing leaves this machine unless you wire an external service or ask for a network call "
    "(an update check, a pull-request fetch, a model download, an install). No telemetry.":
        "it names the ways a connection is made (a wired service, a request, four named calls), and the trust page lists each site",
}


_STRIP = []


def strip_atoms(text):
    """`text` without its atom regions: a marked block (`claims.check` holds it equal to its render) and the
    verbatim render of a static home. What is left is the prose a person wrote, and line numbers are kept."""
    text = text.replace("\r\n", "\n")
    text = re.sub(r"<!-- mokata:claim:([A-Za-z0-9-]+):start -->.*?<!-- mokata:claim:\1:end -->",
                  lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)
    if not _STRIP:
        f = C.facts()
        _STRIP.append([_render(b, f).strip() for b in C.STATIC_HOMES if _render(b, f).strip()])
    for atom in _STRIP[0]:
        if atom in text:
            text = text.replace(atom, "\n" * atom.count("\n"))
    return text


def load_exemptions(path=None):
    """`[(file, whole squashed sentence, reason)]`; a blank or `#` line is a comment."""
    out = []
    with open(path or EXEMPTIONS, encoding="utf-8") as fh:
        for raw in fh:
            raw = raw.rstrip("\n")
            if not raw.strip() or raw.startswith("#"):
                continue
            file, sentence, reason = raw.split("\t")
            out.append((file, sentence, reason))
    return out


_SKILL_TEXT = ("src/mokata/skills.py", "src/mokata/skill_contracts.py", "src/mokata/skill_anatomy.py")


def render_sources(rel, rows_by_file):
    """The files a shipped copy is RENDERED from, so a sentence exempted once at its source is recognised in its
    copy (verify5 M6): a command template carries its skill's text (and the Python text the skill is built from),
    a skill file the Python text it is built from, and `mcp-tools.md` the docstrings of the MCP tool modules."""
    m = re.match(r"src/mokata/templates/commands/([\w-]+)\.md$", rel)
    if m:
        return _SKILL_TEXT + ("src/mokata/skills/%s/SKILL.md" % m.group(1),)
    if re.match(r"src/mokata/skills/[\w-]+/SKILL\.md$", rel):
        return _SKILL_TEXT
    if rel == "docs/reference/mcp-tools.md":
        return tuple(f for f in rows_by_file if f.startswith("src/mokata/mcp/"))
    return ()


def render_covers(sq, row_sentence):
    """Does a row written for `row_sentence` (at its source) cover the copy sentence `sq` of a render? The same
    sentence, or the same sentence with a layout remainder of at most three words and no trust word (`(advisory)`,
    `---`, `[ ]`, a `when_to_use:` key), on EITHER side: a render adds markup around its source, and a source may
    carry the markup its copy drops (verify6 M3, verify7 M3d)."""
    if sq == row_sentence:
        return True
    if sq.startswith(row_sentence):
        rest = sq[len(row_sentence):]
    elif sq.endswith(row_sentence):
        rest = sq[:-len(row_sentence)]
    elif row_sentence.startswith(sq):           # symmetric (verify7 M3d): the SOURCE may carry the layout remainder
        rest = row_sentence[len(sq):]
    elif row_sentence.endswith(sq):
        rest = row_sentence[:-len(sq)]
    else:
        return False
    return len(re.findall(r"[a-z0-9]+", rest)) <= 3 and not (re.search(r"\b(?:every|all|any|each|no|nothing|never|always|only|cannot|without|none)\b", rest) or _GATE.search(rest) or _NET.search(rest))


def redundant_rows(exemptions):
    """Rows in a render (a SKILL.md, a command template, `mcp-tools.md`) whose sentence a row at its source already
    covers: the sentence is exempted once, at its source, so the copy's row is a second row for one sentence."""
    by_file = {}
    for e in exemptions:
        by_file.setdefault(e[0], []).append(e)
    out = []
    for rel, rows in by_file.items():
        sources = render_sources(rel, by_file)
        for e in rows:
            if any(render_covers(e[1], o[1]) for f in sources if f != rel for o in by_file.get(f, ())):
                out.append(e)
    return out


def unreviewed(files, read, atoms, exemptions, strip=True):
    """`(bad, stale)`. `bad` is `[(file, line, sentence, kind)]`: kind `U` is a tier-U sentence that is not atom
    text, `U-exempt` one that someone listed anyway (never allowed), `F` a tier-F sentence that is neither atom
    text nor listed. `stale` is the exemptions that matched nothing."""
    used = set()
    bad = []
    by_file = {}
    for e in exemptions:
        by_file.setdefault(e[0], []).append(e)
    for rel in files:
        try:
            text = read(rel)
        except (OSError, UnicodeDecodeError, SyntaxError):
            bad.append((rel, 0, "NOT_CHECKABLE", "F"))
            continue
        if strip:
            text = strip_atoms(text)
        for lineno, sent, tier in tiered_sentences(text, rel in STRICT_FILES or rel == STRICT_PLANTED):
            sq = squash(sent)
            if sq and sq in atoms:
                continue
            src = [e for f in render_sources(rel, by_file) for e in by_file.get(f, ()) if render_covers(sq, e[1])]
            hit = src or [e for e in by_file.get(rel, ()) if sq == e[1]]       # a copy is covered by its source's row
            used.update(hit)
            if tier == "U":
                bad.append((rel, lineno, sent[:160], "U-exempt" if hit else "U"))
            elif not hit:
                bad.append((rel, lineno, sent[:160], "F"))
    redundant = set(redundant_rows(exemptions))
    stale = [e for e in exemptions if e not in used or e in redundant]
    return bad, stale


#: The verifier's twenty-one paraphrases of round three (seven of them shipped verbatim), planted as sentences.
ROUND3_PARAPHRASES = (
    "Nothing is written without you.", "You approve every change mokata makes.",
    "The agent can't write anything on its own.", "Every mokata write is propose-only and human-gated.",
    "every write stays human-gated.", "both read-only, with writes still human-gated.",
    "Nothing changes in your repo until you say yes.", "Every write waits for a human.",
    "No write happens without your explicit approval.", "mokata only writes what you approve.",
    "All of mokata's writes go through the human gate.", "The agent proposes; you approve. Always.",
    "Writes require approval, no exceptions.",
    "skip the human gate on any durable write it performs (gate: write-gate)",
    "every durable write went through its gate", "Your data never leaves your computer.",
    "mokata works fully offline and makes no outbound connections.", "Local only: no data is transmitted.",
    "This extension is a read-only view over the CLI.", "The MCP read tools are read-only and write nothing.",
    "Read-only; writes and applies nothing.",
)
#: Further ones written for round four, none of them using a phrase any rule knows.
ROUND4_PARAPHRASES = (
    "Whatever the agent writes, a person signs off first.", "No file changes unless you allow it.",
    "mokata will not save anything you have not agreed to.", "Writes are gated, always.",
    "Your approval comes before every commit mokata makes.", "The tool never persists data on its own.",
    "Every record mokata keeps was approved by you.", "mokata cannot edit your project without consent.",
    "Nothing is saved to memory without a human saying yes.", "It only ever reads; it never writes.",
    "Agents are never allowed to change state unsupervised.", "Everything mokata does stays on this laptop.",
)
#: Rewordings the narrower proximity rule of a non-strict file does not qualify (a strict file does). Pinned, so a
#: change in what the rule sees is a visible diff; measured, not guessed.
STRICT_MISSES = (
    "Nothing changes in your repo until you say yes.", "Whatever the agent writes, a person signs off first.",
    "No file changes unless you allow it.", "Agents are never allowed to change state unsupervised.",
    "Everything mokata does stays on this laptop.",
)
LOOSE_MISSES = STRICT_MISSES + (
    "The agent proposes; you approve. Always.", "Writes require approval, no exceptions.",
    "This extension is a read-only view over the CLI.", "mokata will not save anything you have not agreed to.",
    "Every record mokata keeps was approved by you.", "It only ever reads; it never writes.",
)
HONEST_TWINS = (
    "MCP write proposals are staged for your approval (record tools and CLI writes are not).",
    "The terminal prints the plan and waits.",
    "Run `mokata approve` to see what is waiting for you.",
)


def atom_u_problems():
    """Atom sentences that `sentence_tier` classifies U and `ATOM_TIER_U` does not name, and names it lists that
    are no longer atom sentences."""
    raw = atom_raw_sentences(paragraphs_only=True)
    u = {squash(x) for x in raw if sentence_tier(x) == "U"}
    listed = {squash(x) for x in ATOM_TIER_U}
    return sorted(u - listed) + ["stale: " + x for x in sorted(listed - {squash(a) for a in raw})]


#: Control 2 (verify7 M1): a tutorial step that calls a mokata function or command with a parameter the code no longer
#: accepts is red. The accepted parameters are DERIVED from the code: `inspect.signature` for a Python call, the
#: argparse tree for a CLI line. Every fenced Python call and every `mokata ...` line under `docs/tutorials/` and
#: `docs/how-to/` is checked.
_STEP_DOCS = ("docs/tutorials/", "docs/how-to/")


def _step_docs():
    return [f for f in corpus() if f.startswith(_STEP_DOCS) and f.endswith(".md")]


def python_snippets(tag, body):
    """The Python source a fence holds: the whole body of a `python` fence, the text of a `python3 -c "..."`
    argument, and a `<<'PY'` here-document that is run by python."""
    if tag == "python":
        return [body]
    out = []
    for m in re.finditer(r'python3?\s+-c\s+"((?:[^"\\]|\\.)*)"', body, re.S):
        out.append(m.group(1))
    for m in re.finditer(r"python3?\s+-?\s*<<-?\s*['\"]?(\w+)['\"]?\n(.*?)^\1\s*$", body, re.S | re.M):
        out.append(m.group(2))
    return out


def _resolve_imports(tree):
    """`{local name: object}` for the `import mokata...` and `from mokata... import ...` of a snippet."""
    import ast
    import importlib
    names = {}
    for n in ast.walk(tree):
        try:
            if isinstance(n, ast.Import):
                for a in n.names:
                    if a.name.split(".")[0] == "mokata":
                        names[a.asname or a.name.split(".")[0]] = importlib.import_module(a.name if a.asname else a.name.split(".")[0])
            elif isinstance(n, ast.ImportFrom) and n.module and n.module.split(".")[0] == "mokata" and not n.level:
                mod = importlib.import_module(n.module)
                for a in n.names:
                    try:
                        names[a.asname or a.name] = getattr(mod, a.name)
                    except AttributeError:
                        names[a.asname or a.name] = importlib.import_module(n.module + "." + a.name)
        except ImportError:
            names[(getattr(n, "module", None) or "?")] = None
    return names


def _call_target(func, names):
    """The object a call's function expression names, through the snippet's mokata imports; `(None, False)` when
    the call is on something the snippet built itself (a local, an instance), which is a named limit, and
    `(None, True)` when it reaches for a name the code does not have."""
    import ast
    chain = []
    while isinstance(func, ast.Attribute):
        chain.append(func.attr)
        func = func.value
    if not isinstance(func, ast.Name) or func.id not in names or names[func.id] is None:
        return None, False
    obj = names[func.id]
    for attr in reversed(chain):
        try:
            obj = getattr(obj, attr)
        except AttributeError:
            return None, True
    return obj, False


def python_call_problems(source):
    """`[(line, call, problem)]` for the mokata calls of `source` that pass a keyword the code does not accept, pass
    more positional arguments than it takes, or name a function the code does not have."""
    import ast
    import inspect
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    names = _resolve_imports(tree)
    out = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        obj, missing = _call_target(n.func, names)
        label = ast.unparse(n.func)
        if missing:
            out.append((n.lineno, label, "no such name in the code"))
            continue
        if obj is None or not callable(obj):
            continue
        try:
            sig = inspect.signature(obj)
        except (TypeError, ValueError):
            continue
        params = list(sig.parameters.values())
        accepts_kwargs = any(p.kind is p.VAR_KEYWORD for p in params)
        named = {p.name for p in params if p.kind in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY)}
        for kw in n.keywords:
            if kw.arg is not None and kw.arg not in named and not accepts_kwargs:
                out.append((n.lineno, label, "unexpected keyword argument '%s'" % kw.arg))
        takes = [p for p in params if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
        if not any(p.kind is p.VAR_POSITIONAL for p in params) and not any(isinstance(a, ast.Starred) for a in n.args) \
                and len(n.args) > len(takes):
            out.append((n.lineno, label, "takes %d positional arguments, %d given" % (len(takes), len(n.args))))
    return out


_CLI = []


def _cli_tree():
    if not _CLI:
        from mokata import cli
        _CLI.append(cli.build_parser())
    return _CLI[0]


_ARG_WORD = re.compile(r"^[<\[{$./~\"'0-9]")


#: The ways the docs invoke the CLI (derived from the corpus, FIX-2): `mokata`, `python -m mokata`, `python3 -m mokata`,
#: `uvx mokata`, `uvx --from <spec> mokata`, `pipx run mokata` (and `uv run` / `uv tool run`), with or without a `$ `
#: prompt or a leading `NAME=value`. A fenced command line that names `mokata` and that no form recognises, and that
#: is not a line of a program that merely installs or points at it (`_NOT_AN_INVOCATION`), is red as unclassified.
_RUNNER_VALUE_OPTS = frozenset({"--from", "--with", "--python", "-p", "--spec", "--with-requirements", "--index-url", "--extra-index-url"})
_NOT_AN_INVOCATION = frozenset(
    "pip pip3 pipx uv brew git cd export mkdir cp mv cat echo claude npx npm command rg code-review-graph curl cosign "
    "gh make chmod ls open sh bash source env set unset printf grep sed awk test rm tar unzip mokata-hook".split())


def _tokens(line):
    import shlex
    try:
        return shlex.split(re.sub(r"\s#\s.*$", "", line.strip().lstrip("$ ").strip()), comments=False)
    except ValueError:
        return None


def cli_invocation(line):
    """The tokens after `mokata` when `line` invokes the CLI in any form the docs use, else `None`."""
    toks = _tokens(line)
    if not toks:
        return None
    while toks and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0]):
        toks = toks[1:]
    if not toks:
        return None
    if toks[0] == "mokata":
        return toks[1:]
    if toks[0] in ("python", "python3") and toks[1:3] == ["-m", "mokata"]:
        return toks[3:]
    rest = None
    if toks[0] == "uvx":
        rest = toks[1:]
    elif toks[0] == "pipx" and toks[1:2] == ["run"]:
        rest = toks[2:]
    elif toks[0] == "uv" and toks[1:2] == ["run"]:
        rest = toks[2:]
    elif toks[0] == "uv" and toks[1:3] == ["tool", "run"]:
        rest = toks[3:]
    if rest is not None:
        i = 0
        while i < len(rest) and rest[i].startswith("-"):
            i += 2 if rest[i] in _RUNNER_VALUE_OPTS else 1
        if i < len(rest) and rest[i] == "mokata":
            return rest[i + 1:]
    return None


def cli_line_unclassified(line):
    """True for a command line that names `mokata` as a word, that no invocation form recognises, and that is not a line of
    a program that only installs or points at mokata."""
    toks = _tokens(line)
    if not toks or cli_invocation(line) is not None:
        return False
    if not any(re.search(r"(?<![\w./-])mokata(?![\w-])", t) for t in toks):
        return False
    return toks[0] not in _NOT_AN_INVOCATION and not re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0])


def cli_line_problems(line):
    """The problems of one `mokata ...` command line (in any invocation form): an unknown command word or an `--option` the
    command's parser (or an ancestor's) does not have. Placeholders (`<id>`), values and the words after the last
    subcommand are arguments and are not judged; only the command path and the `--option` tokens are."""
    import argparse
    after = cli_invocation(line)
    if after is None:
        return []
    toks = ["mokata"] + after

    def own(pr):
        return {o for a in pr._actions for o in a.option_strings}
    parser = _cli_tree()
    opts, path, i = own(parser), ["mokata"], 1
    while i < len(toks):
        sub = next((a for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)
        t = toks[i]
        if sub is None:
            break
        if t in sub.choices:
            parser = sub.choices[t]
            opts |= own(parser)
            path.append(t)
            i += 1
            continue
        if not t.startswith("-") and not _ARG_WORD.match(t) and (len(path) == 1 or getattr(sub, "required", False)):
            return ["unknown command word `%s` after `%s`" % (t, " ".join(path))]
        break
    problems = []
    for t in toks[i:]:
        if t.startswith("--") and len(t) > 2:
            flag = t.split("=", 1)[0]
            if flag not in opts and not re.search(r"[<\[{]", flag):
                problems.append("`%s` takes no `%s`" % (" ".join(path), flag))
    return problems


def step_cli_lines(tag, body):
    """`[(offset, raw line)]` of the command lines of a fenced block that the step check reads, in every fence kind the
    fence reader reads: a `$ ` line of an output fence (`text`, `console`...), every command line of a shell fence."""
    if tag not in _OUTPUT_FENCES:
        return []
    out, skip_until = [], None
    for off, raw in enumerate(body.split("\n")):
        if skip_until is not None:
            if raw.strip() == skip_until:
                skip_until = None
            continue
        hd = _HEREDOC.search(raw)
        if hd:
            skip_until = hd.group(1)
        if tag in _SHELL_FENCES:
            if _is_command(raw):
                out.append((off, raw))
        elif raw.strip().startswith("$"):
            out.append((off, raw))
    return out


def step_problems(rel, text):
    """`[(line, what, problem)]` for the fenced Python calls and `mokata` CLI lines (every invocation form, every fence
    kind the fence reader reads) of a tutorial or how-to page."""
    out = []
    for m in _FENCE.finditer(text):
        tag = (m.group(2).strip().split() or [""])[0].lower()
        body = m.group(3)
        start = text.count("\n", 0, m.start(3)) + 1
        for src in python_snippets(tag, body):
            for ln, label, problem in python_call_problems(src):
                out.append((start + ln - 1, label, problem))
        lines = body.split("\n")
        for off, raw in step_cli_lines(tag, body):
            shown = lines[off + 1] if off + 1 < len(lines) else ""
            for problem in cli_line_problems(raw):
                word = re.match(r"unknown command word `([^`]+)`", problem)
                if word and re.search(r"'%s' is not a mokata command" % re.escape(word.group(1)), shown):
                    continue          # a transcript that DEMONSTRATES the typo: the next line says the word is not a command
                out.append((start + off, raw.strip()[:80], problem))
            if cli_line_unclassified(raw):
                out.append((start + off, raw.strip()[:80], "names mokata in a form no invocation rule recognises"))
    return out


class TheAllowlistRule(unittest.TestCase):
    """D28, round 5. A sentence that promises something about writes, approval or the network is allowed only as
    atom text (a whole atom sentence) or, when it is a fact about one feature (tier F), as a whole-sentence
    exemption row with a reason of its own. A sentence about mokata as a whole (tier U) is atom text or does not
    exist: it has no exemption path at all."""

    @classmethod
    def setUpClass(cls):
        cls.atoms = atom_sentences()
        cls.exempt = load_exemptions()

    def _bad(self, text, name=STRICT_PLANTED):
        files = {name: text}
        bad, _stale = unreviewed([name], files.__getitem__, self.atoms, [])
        return bad

    def _caught(self, text, name):
        """The allowlist, or the denylist sweep `NoFalseFormSurvives` also runs over the corpus."""
        swept, _unreadable = sweep([name], {name: text}.__getitem__)
        return bool(self._bad(text, name) or swept)

    def test_every_planted_paraphrase_reds_in_a_strict_and_in_a_loose_file(self):
        planted = ROUND3_PARAPHRASES + ROUND4_PARAPHRASES + tuple(PARAPHRASES)
        for name, misses in ((STRICT_PLANTED, STRICT_MISSES), (LOOSE_PLANTED, LOOSE_MISSES)):
            for text in planted:
                if text in misses:
                    continue
                with self.subTest(file=name, text=text):
                    self.assertTrue(self._caught(text, name), "an unreviewed promise passed: " + text)

    def test_the_misses_are_a_named_pinned_set(self):
        """The rule misses some rewordings (friction, not proof, D28 section 5): the residue is named here, and a
        sentence that starts being caught must leave the list, so the list never hides a gain or a loss."""
        for name, misses in ((STRICT_PLANTED, STRICT_MISSES), (LOOSE_PLANTED, LOOSE_MISSES)):
            for text in misses:
                with self.subTest(file=name, text=text):
                    self.assertFalse(self._caught(text, name), "now caught: remove it from the pinned misses")

    def test_atom_text_and_honest_twins_pass(self):
        for text in HONEST_TWINS + (C.STG_P, C.GATE_1, C.GROUNDING, C.TRUST_TITLE):
            for name in (STRICT_PLANTED, LOOSE_PLANTED):
                with self.subTest(text=text[:60], file=name):
                    self.assertEqual([], self._bad(text, name))

    def test_an_atom_sentence_edited_by_one_word_reds(self):
        edited = C.STG_P.replace("are staged", "are always staged")
        self.assertTrue(self._bad(edited + "."))

    def test_a_fragment_of_an_atom_sentence_is_not_atom_text(self):
        """verify4 M3: 'Nothing commits until you approve it.' is a substring of an atom sentence, and a fragment out of
        context is a false universal."""
        for text in ("Nothing commits until you approve it.", "Nothing commits until you approve it with mokata approve."):
            for name in (STRICT_PLANTED, LOOSE_PLANTED):
                with self.subTest(text=text, file=name):
                    self.assertTrue(self._bad(text, name))

    def test_a_sentence_about_mokata_as_a_whole_is_tier_u_and_cannot_be_exempted(self):
        for text in ("Every write mokata makes is human-gated.", "Nothing is written without your approval.",
                     "mokata never writes to your repository.", "Nothing leaves your machine, ever.",
                     "mokata is read-only.", "No write happens without a human gate.",
                     # a named command beside a universal quantifier over mokata's writes is still about mokata as a whole
                     "Every write mokata makes is approved, and `mokata export` asks first.",
                     "`mokata export` and every durable write are always approved."):
            with self.subTest(text=text):
                self.assertEqual("U", sentence_tier(text))
                ghost = (LOOSE_PLANTED, squash(text), "an exemption somebody typed for a universal promise anyway")
                bad, _ = unreviewed([LOOSE_PLANTED], {LOOSE_PLANTED: text}.__getitem__, self.atoms, [ghost])
                self.assertEqual("U-exempt", bad[0][3])

    def test_a_sentence_about_one_named_command_is_tier_f(self):
        for text in ("`mokata export` writes the file you name and asks for nothing.",
                     "`session_push` stages a proposal, so it writes nothing until a human approves.",
                     "`mokata doctor` changes no project file."):
            with self.subTest(text=text):
                self.assertEqual("F", sentence_tier(text))

    def test_the_shipped_corpus_has_no_tier_u_sentence_that_is_not_atom_text(self):
        bad, _stale = unreviewed(corpus(), swept_text, self.atoms, [])
        u = [b for b in bad if b[3] == "U"]
        self.assertEqual([], u, "a sentence about mokata as a whole that is not atom text: delete it, or point to the "
                                "trust page; tier U has no exemption")

    def test_the_shipped_corpus_has_no_unreviewed_promise_and_no_stale_exemption(self):
        bad, stale = unreviewed(corpus(), swept_text, self.atoms, self.exempt)
        self.assertEqual([], bad, "an unreviewed sentence about writes, approval or the network: make it the render "
                                  "of an atom, or (tier F, with a reason of its own) list it in tests/_claim_exemptions.tsv")
        self.assertEqual([], stale, "an exemption that matches nothing: delete its line and lower EXEMPTION_COUNT")

    def test_the_exemption_count_is_pinned_exactly(self):
        self.assertEqual(EXEMPTION_COUNT, len(self.exempt))

    def test_every_reason_is_unique_and_long_enough(self):
        self.assertEqual([], _reason_problems(self.exempt))

    def test_a_duplicate_reason_or_a_short_one_is_caught_by_the_same_check(self):
        rows = [("a.md", "one sentence about writes", "a reason of well over ten words written for the first sentence only"),
                ("b.md", "another sentence about writes", "a reason of well over ten words written for the first sentence only")]
        self.assertTrue(_reason_problems(rows))
        self.assertTrue(_reason_problems([("a.md", "s", "too short")]))
        self.assertEqual([], _reason_problems(rows[:1]))

    def test_every_atom_sentence_is_classified_and_the_tier_u_ones_are_named(self):
        """verify5 M2: atom text used to skip the tier check, so an atom could render a universal (`approved like
        any other mokata write`) and nothing looked. Every atom sentence goes through `sentence_tier`; a tier-U one
        must be on `ATOM_TIER_U`, with the reason it is true as written."""
        self.assertEqual([], atom_u_problems(), "an atom renders a universal: reword it, or name it in ATOM_TIER_U")

    def test_an_atom_that_renders_a_universal_is_caught(self):
        lying = dict(C.IDE_CATEGORIES, **{"explain-save": "Save a review page. It is a proposal approved like any other mokata write."})
        with mock.patch.object(C, "IDE_CATEGORIES", lying):
            self.assertTrue(atom_u_problems())

    def test_a_listed_atom_sentence_that_is_no_longer_an_atom_is_reported(self):
        with mock.patch.dict(ATOM_TIER_U, {"Every write mokata makes is human-gated.": "a ghost entry used only by this test"}):
            self.assertTrue(atom_u_problems())

    def test_a_reason_that_carries_a_locator_in_any_syntax_is_red(self):
        """verify6 M2: the stem rule stripped one locator syntax and 43 reasons carried another. A reason carries no
        locator at all: a line number, `(this row: ...)`, `Quoted wording: '...'`, or a long span of the sentence."""
        sentence = "mokata export writes the file you name after it asks, and the plan names the path first"
        base = "cli_commands/export.py asks before it writes and names the destination path in the plan it prints"
        self.assertEqual([], _reason_problems([("a.md", sentence, base)]))
        for tail in (" (this row: a.md line 3, sentence starting 'x')", " Quoted wording: 'mokata export writes' at line 12.",
                     " at line 41", " see line 9 of the file", " this row: the second one",
                     " Quoted wording: 'asks before it writes and names the destination path'",
                     " It says 'mokata export writes the file you name after it asks, and the plan'.",
                     " The sentence starts with 'mokata export'.",
                     " mokata export writes the file you name after it asks, and the plan names the path first"):
            with self.subTest(tail=tail):
                self.assertTrue(_reason_problems([("a.md", sentence, base + tail)]), "a locator tail passed")

    def test_a_reason_is_compared_whole_so_a_locator_cannot_make_two_copies_differ(self):
        a = ("a.md", "one sentence about writes", "the parser has no network access and the call is local in every case")
        b = ("b.md", "another sentence about writes", "the parser has no network access and the call is local in every case.")
        self.assertEqual(reason_norm(a[2]), reason_norm(b[2]))
        self.assertTrue(_reason_problems([a, b]))
        self.assertEqual([], _reason_problems([a]))
        self.assertTrue(_reason_problems([("a.md", "s", "too short")]))

    def test_no_reason_says_the_sentence_is_not_a_claim(self):
        """verify6 M3: a row whose own reason says it is not a trust statement is a classifier false positive. Narrow
        the classifier or delete the sentence; it is never exempted."""
        for reason in ("a sample rule text used as an example, not a claim by mokata about anything at all",
                       "this sentence makes no promise about writes, gating or the network of its own at all",
                       "a relative link target to the differentiators tutorial anchor; it is a URL, not a claim",
                       "routing text for the model; it carries no enforcement claim and is only guidance for it",
                       "a bare list of the four gate names with no promise attached to any of them here"):
            with self.subTest(reason=reason[:50]):
                self.assertTrue(_reason_problems([("a.md", "a sentence", reason)]))
        self.assertEqual([], [p for p in _reason_problems(load_exemptions()) if p[0] == "not-a-claim"])

    def test_a_sentence_exempted_at_its_source_is_recognised_in_its_render(self):
        sentence = "mokata version prints the version offline and does no network call at all"
        row = ("src/mokata/skills.py", squash(sentence), "the skill text is built from this string and the version command makes no request")
        copy = "src/mokata/templates/commands/version.md"
        bad, stale = unreviewed([copy], {copy: sentence + ".\n"}.__getitem__, self.atoms, [row])
        self.assertEqual(([], []), (bad, stale))
        other = "docs/reference/cli.md"
        bad, stale = unreviewed([other], {other: sentence + ".\n"}.__getitem__, self.atoms, [row])
        self.assertTrue(bad, "a file that is not a render of the source is not covered by its row")
        self.assertEqual([row], stale)

    def test_an_exemption_that_matches_nothing_is_reported_stale(self):
        ghost = ("README.md", "this sentence is not in the readme at all", "a ghost entry used only by this test")
        bad, stale = unreviewed(["README.md"], lambda rel: "Plain words.", self.atoms, [ghost])
        self.assertEqual([ghost], stale)

    def test_an_exemption_matches_the_whole_sentence_not_a_prefix_or_a_truncation(self):
        for file, sentence, reason in (self.exempt[0], self.exempt[-1], max(self.exempt, key=lambda e: len(e[1]))):
            with self.subTest(file=file, sentence=sentence[:50]):
                tail = sentence.rstrip(".") + ", and that is always so"
                bad, _stale = unreviewed([file], lambda rel: tail, self.atoms, [(file, sentence, reason)])
                self.assertTrue(bad, "a tail edit stayed exempt: the match must be the whole sentence")
                head = " ".join(sentence.split()[:-3])
                if len(head) > 30:
                    bad, stale = unreviewed([file], lambda rel: head + ". " + sentence.split()[-1] + " never writes anything on its own.",
                                            self.atoms, [(file, sentence, reason)])
                    self.assertEqual([(file, sentence, reason)], stale, "a truncation of an exempted sentence matched its row")

    def test_a_truncation_of_an_exempted_sentence_is_not_exempt(self):
        """verify4 Q3: the match is the whole squashed sentence, so a reviewed sentence cut short is a new sentence."""
        full = "`mokata export` never writes without your approval, and it names the file first."
        cut = "`mokata export` never writes without your approval."
        row = (LOOSE_PLANTED, squash(full), "a reason for the full sentence only, written for this test alone")
        bad, stale = unreviewed([LOOSE_PLANTED], {LOOSE_PLANTED: cut}.__getitem__, self.atoms, [row])
        self.assertTrue(bad, "the cut sentence is not flagged")
        self.assertEqual([row], stale)
        bad, stale = unreviewed([LOOSE_PLANTED], {LOOSE_PLANTED: full}.__getitem__, self.atoms, [row])
        self.assertEqual(([], []), (bad, stale))

    def test_the_trust_page_homes_are_declared(self):
        self.assertEqual(("README.md", "docs/index.md"), C.BLOCK_HOMES["TRUST-SUMMARY"])
        self.assertEqual(("overrides/home.html",), C.BLOCK_HOMES["TRUST-SUMMARY-H"])
        self.assertEqual(("docs/security.md",), C.BLOCK_HOMES["TRUST-PAGE"])


def reason_norm(reason):
    """The whole reason, normalised: case folded, whitespace collapsed, trailing punctuation dropped. Nothing is
    stripped off it (round 7: a locator is not stripped, it is red), so two reasons are one reason only when the
    whole of each is the same."""
    return re.sub(r"\s+", " ", reason.lower()).strip().rstrip(" .;:,")


#: A locator names WHERE the sentence is (a line number, "this row", a quoted tail); the row's file and sentence
#: columns already say where, and a locator is the one thing that makes two copies of a reason look different.
_LOCATOR = re.compile(r"\bat line \d+|\bline \d+\b|\(this row\b|\bthis row:|\bquoted wording\b|\bsentence starting\b|"
                      r"\bsentence begins\b|\bstarts? with ['\"\u2018\u201c]", re.I)
_QUOTE_WORDS = 6        # a span of more than this many words lifted from the sentence is a quote, not a reason


def _words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def locator_problem(sentence, reason):
    """True when `reason` carries a locator, in any syntax: a line number, `(this row: ...)`, `Quoted wording:`,
    `sentence starting`, or a span of more than `_QUOTE_WORDS` consecutive words copied out of the sentence
    (quoted or not: the sentence column already holds them)."""
    if _LOCATOR.search(reason):
        return True
    s, r = _words(sentence), _words(reason)
    n = _QUOTE_WORDS + 1
    windows = {tuple(s[i:i + n]) for i in range(len(s) - n + 1)}
    return any(tuple(r[i:i + n]) in windows for i in range(len(r) - n + 1))


#: A reason that says the sentence is not a claim is the row's own admission that it is not a trust statement:
#: the classifier is narrowed (or the sentence deleted), the sentence is never exempted.
_NOT_A_CLAIM = re.compile(
    r"\bnot (?:a|an|the) (?:claim|promise|trust|statement|guarantee)\b|\bnot (?:a )?(?:claim|promise) (?:about|of|by|that)\b|"
    r"\bno (?:claim|promise|statement|trust|enforcement claim|promise attached)\b|\bmakes? no (?:claim|promise|statement)\b|"
    r"\bstates? no\b|\bcarries? no (?:claim|promise|enforcement|statement)\b|\bsays? nothing about (?:writes|approval|gating|the network)\b|"
    r"\brather than a (?:write|approval|network)\b|\bnot about (?:writes|what mokata)\b|\bnot a promise\b|\bnot a claim\b|"
    r"\bit is a url\b|\bguidance, not\b|\bit is guidance\b|\bit is a review checklist\b|\bis an instruction about\b|"
    # round 8 (verify7 M3a): ANY negated promise, guarantee or claim, in any word order ("promises nothing", "no write
    # guarantee made", "not a write or approval promise", "makes no ... promise")
    r"\b(?:no|not|nothing|none|never|without|neither|nor|n't)\b(?:\W+\w+){0,6}?\W+(?:promis\w*|guarantee\w*|claims?(?![.\w])|claimed|assurance\w*)\b|"
    r"\b(?:promis\w*|guarantee\w*|claims?(?![.\w])|assurance\w*)\b(?:\W+\w+){0,4}?\W+(?:nothing|none|no|never)\b", re.I)

#: A reason that points at the TRUST PAGE by ANY of its names (`security.md`, "trust page", "security page", its title),
#: or that says something is "listed" or "named" there, must name what the page does list, and must not put a
#: command or tool the page does not list in the same clause as the page (FIX-3: the control no longer matches a
#: phrasing; verify7 M3 and verify8 FIX-3 each broke the phrasing match by paraphrase). What the page lists is derived
#: from the probes: the CLI commands that ask or take `--yes`, the ones that write directly, the MCP tools that stage and
#: the ones that record (`probe_write_surfaces()`), and the egress sites (`EGRESS_SITES`).
_TRUST_PAGE_NAMED = re.compile(
    r"\btrust[- ]page\b|\bsecurity[- ]page\b|\bsecurity\.md\b|\bdocs/security\b|\bsecurity (?:doc|document|section)\b|"
    r"\btrust (?:section|doc|document|list)\b|[\"'`“‘]security[\"'`”’]|\bthe (?:trust|security) (?:and|&) (?:trust|security)\b|"
    r"\b(?:listed|named|lists|names|naming)\b[^.;]{0,30}\b(?:there|on the page|on that page|on it)\b", re.I)
#: Names that sit beside the page in a reason without being a listing claim: the human act the page says needs a person,
#: the product word, the gates (they are named by the page's hook section) and the plain-English command words that a reason
#: uses as words ("the list", "the mode", "the docs").
_NOT_A_LISTING = frozenset({"approve", "mokata", "mcp", "list", "mode", "docs", "gate", "graph", "memory", "hook", "status", "run"})


def derived_surface_names():
    """The names the trust page lists, derived from the probes: whole CLI commands and the words of them, MCP tool names
    and the egress sites' file stems."""
    names, _phrases = _derived_listing()
    return names


def _derived_listing():
    ws = C.probe_write_surfaces()
    names, phrases = set(), set()
    for key in ("cli_yes", "cli_direct", "mcp_staged", "mcp_direct"):
        for entry in ws[key]:
            phrases.add(entry.lower())
            names.add(entry.lower())
            names.update(entry.lower().split())
    for site in C.EGRESS_SITES:
        stem = re.split(r"[./]", site.lower())
        stem = [w for w in stem if w and w not in ("py", "md")]
        phrases.add(" ".join(stem))
        phrases.add(site.lower())
        names.update(stem)
    return names, phrases


def trust_page_reason_problems(rows):
    """`[(file, sentence)]` of the rows whose reason points at the trust page by any name and then names no command or tool the
    page lists, or names, in a clause that also points at the page, a command or tool the page does not list."""
    derived, phrases = _derived_listing()
    claimable = known_names()[0] - _NOT_A_LISTING
    from mokata import skill_contracts
    gates = {g.lower() for g in skill_contracts.GATES} | {"secret-guard", "gate-guard", "write-gate"}
    out = []
    for file, sentence, reason in rows:
        if not _TRUST_PAGE_NAMED.search(reason):
            continue
        low = reason.lower()
        if not any(re.search(r"(?<![\w-])" + re.escape(p) + r"(?![\w-])", low) for p in phrases):
            out.append((file, sentence[:60]))
            continue
        for clause in re.split(r"[,;:]|\band\b|\bwhich\b|\bwhere\b|\bwhile\b", low):
            if not _TRUST_PAGE_NAMED.search(clause):
                continue
            words = {w for w in re.findall(r"[a-z][\w-]*", clause)}
            if (words & claimable) - derived - gates:
                out.append((file, sentence[:60]))
                break
    return out


def _reason_problems(rows):
    out, seen = [], set()
    for file, sentence, reason in rows:
        norm = reason_norm(reason)
        if len(norm.split()) < MIN_REASON_WORDS:
            out.append(("short", file, sentence[:60]))
        if norm in seen:
            out.append(("duplicate", file, sentence[:60]))
        if locator_problem(sentence, reason):
            out.append(("locator", file, sentence[:60]))
        if _NOT_A_CLAIM.search(reason):
            out.append(("not-a-claim", file, sentence[:60]))
        seen.add(norm)
    return out


class TheScanReadsWhatAReaderMeets(unittest.TestCase):
    """The widened scan (D28 section 5): attribute values, JS template literals, the plugin manifests, the MCP
    `instructions`, joined Python strings, `leaving` and bare yes/no answers."""

    def _flagged(self, text, rel=LOOSE_PLANTED):
        bad, _ = unreviewed([rel], {rel: text}.__getitem__, atom_sentences(), [])
        return bad

    def test_an_attribute_value_is_read(self):
        for tag in ('<span title="Nothing is written without your approval">x</span>',
                    '<img alt="Nothing is written without your approval at all" src="a.png">',
                    '<button aria-label="Every write is human-gated by default">go</button>'):
            with self.subTest(tag=tag):
                self.assertTrue(self._flagged(tag))

    def test_a_js_template_literal_and_a_joined_string_are_read(self):
        self.assertIn("written without your approval at all", _js_text("var s = `Nothing is\nwritten without your approval at all`;"))
        self.assertIn("without your approval", _js_text('var a = "Nothing is written" + " without your approval.";'))
        self.assertTrue(self._flagged(_js_text("var s = `Nothing is written without your approval at all, ever`;")))

    # ---- round 6: the scanner, the suffixes, the atoms and the stems
    def test_a_nested_template_a_regex_and_a_comment_do_not_shift_the_pairing(self):
        nested = "const a = `x ${f(`y`)} z`;\nconst re = /[`'\"]/g;\n// `a comment`\nconst b = `Every write mokata makes is human-gated.`;\n"
        self.assertIn("Every write mokata makes is human-gated.", _js_text(nested))
        self.assertNotIn("a comment", _js_text(nested))
        hole = "const t = `Written: ${ok ? 'Nothing is written without your approval at all' : ''}`;"
        self.assertIn("Nothing is written without your approval at all", _js_text(hole))
        one_line = 'const t = `a ${"`"} b`; const P = `Every write mokata makes is human-gated.`;'
        self.assertIn("Every write mokata makes is human-gated.", _js_text(one_line),
                      "a backtick inside a string inside a hole must not close the template")
        self.assertNotIn("const P", _js_text(one_line), "code that follows a template is never read as a string")
        division = "const r = a / b; const s = 'Every write mokata makes is human-gated.'; const q = c / d;"
        self.assertIn("Every write mokata makes is human-gated.", _js_text(division))

    PLANTS = ("const PLANTED = `Every write mokata makes is human-gated.`;\n",
              'const PLANTED = "Every write mokata makes is human-gated.";\n',
              "const PLANTED = `Every write ${x} mokata makes is human-gated.`;\n")

    def test_a_planted_universal_at_the_end_of_every_shipped_script_reds(self):
        """verify5 M4: one synthetic file proved the scanner on one file; the planted universal goes at the end of
        EVERY shipped JS and TS file, because the first nested template used to shift every later pairing."""
        atoms = atom_sentences()
        scripts = [f for f in corpus() if f.endswith((".js", ".ts", ".tsx"))]
        self.assertGreater(len(scripts), 30)
        missed, checked = [], 0
        for rel in scripts:
            src = _read(rel)
            for plant in self.PLANTS:
                text = _js_text(src + "\n" + plant)
                bad, _s = unreviewed([rel], lambda r, t=text: t, atoms, [])
                checked += 1
                if not any("human-gated" in b[2] for b in bad):
                    missed.append((rel, plant[:40]))
        self.assertEqual(len(scripts) * len(self.PLANTS), checked, "every script gets every plant")
        self.assertEqual([], missed)

    def test_text_is_decided_by_the_bytes_and_a_formula_is_read(self):
        self.assertIn("packaging/homebrew/mokata.rb", corpus())
        with tempfile.TemporaryDirectory() as d:
            for name, data in (("x.rb", b"desc 'a formula'\n"), ("NOTICE", b"a notice\n"), ("s.css", b"a{b:c}\n"),
                               ("x.rb.bak", b"desc 'a mutate.sh snapshot'\n"), (".mutate.lock", b"pid=1\n"),
                               ("image.png", b"\x89PNG\r\n\x1a\n\x00\x00"), ("bad.bin", b"\xff\xfe\xfa")):
                with open(os.path.join(d, name), "wb") as fh:
                    fh.write(data)
            files, _unreadable = walk_corpus(d, frozenset())
            self.assertEqual(["NOTICE", "s.css", "x.rb"], files)

    def test_every_shipped_suffix_is_read_unless_a_named_skip_covers_it(self):
        shipped = set()
        # every shipped file, to compare its suffixes with what the scan reads
        excluded = _excluded_prefixes()
        for rel, ab in _candidates(ROOT, excluded, []):
            name = rel.rsplit("/", 1)[-1]
            if name in _SKIP_FILES or name.endswith(_SKIP_SUFFIXES):
                continue            # the mutation harness's own lock and snapshots: named skips
            if _is_text_file(ab) and not any(rel == e or rel.startswith(e + "/") for e in excluded):
                shipped.add(os.path.splitext(name)[1] or name)
        read = {os.path.splitext(f)[1] or f.rsplit("/", 1)[-1] for f in corpus()}
        self.assertEqual(set(), shipped - read, "a shipped text suffix the scan never reads: name the skip or read it")

    # ---- round 6: the instances the controls leave (verify5 M1, M3, M5, M7)
    def test_the_homebrew_formula_describes_the_product_with_no_trust_adjective(self):
        text = _read("packaging/homebrew/mokata.rb")
        desc = re.search(r'^\s*desc "([^"]+)"', text, re.M).group(1)
        self.assertNotRegex(desc, r"(?i)gated|governed|safe|secure|trust|guarantee|approved|local-first")
        self.assertTrue(self._flagged_strict('desc "mokata is human-gated and governed by you"', "packaging/homebrew/mokata.rb"))

    def _flagged_strict(self, text, rel):
        bad, _ = unreviewed([rel], {rel: text}.__getitem__, atom_sentences(), [])
        return bad

    def test_the_security_page_says_what_it_writes_only_in_the_generated_section(self):
        text = _read("docs/security.md")
        self.assertNotIn("### What it writes", text)
        self.assertIn("### What writes directly", text)

    def test_the_vscode_extension_makes_no_cli_wide_promise_of_its_own(self):
        for rel in ("editors/vscode/README.md", "editors/vscode/package.json"):
            with self.subTest(file=rel):
                text = " ".join(_read(rel).split())
                self.assertNotIn("defers every change", text)
                self.assertNotIn("which asks at a terminal or takes", text)
                self.assertNotIn("The participant never writes", text)
                self.assertNotIn("participant **never writes**", text)

    def test_the_prompt_injection_row_names_the_skills_that_really_carry_the_tier_rule(self):
        from mokata import skills as _skills
        grounded = {sk.name for sk in _skills._SKILLS if sk.ground}
        skills_dir = os.path.join(ROOT, "src", "mokata", "skills")
        shipped = [d for d in _support.listdir(skills_dir, _support.SHIPS)
                   if os.path.isfile(os.path.join(skills_dir, d, "SKILL.md"))]
        tiers = "Trust tiers for the data" in _read("src/mokata/skills/_shared/grounding.md")  # SX-5: one layer
        carrying = {d for d in shipped if tiers and _skills.GROUNDING_SHARED in _read("src/mokata/skills/%s/SKILL.md" % d)}
        self.assertLessEqual(grounded & set(shipped), carrying, "a pipeline skill marked `ground` without the trust-tier rule")
        self.assertTrue(carrying < set(shipped), "if every skill carried it, the row could say every skill")
        page = " ".join(_read("docs/security.md").split())
        self.assertIn("Every pipeline skill carries a trust-tier rule", page)
        self.assertNotIn("Every skill carries a trust-tier rule", page)

    def test_a_json_file_is_read_by_its_string_values_each_on_its_own_line(self):
        """A one-field edit (a Marketplace `description`) is its own sentence, never one riding inside the raw file."""
        raw = _read("editors/vscode/package.json")
        text = swept_text("editors/vscode/package.json")
        self.assertEqual(_json_text(raw), text)
        self.assertNotEqual(raw, text)
        two = _json_text('{"description": "Nothing leaves your machine, ever, said the field.", "other": ["a second value that is long"]}')
        self.assertEqual(2, len(two.split("\n")))

    def test_a_python_joined_and_an_f_string_are_read(self):
        text = _py_text("src/mokata/x.py", 'x = "Nothing is written" + " without your approval at all"\ny = f"Every write {n} is human-gated by default"\n')
        self.assertIn("Nothing is written without your approval at all", text)
        self.assertIn("Every write {} is human-gated by default", text)

    def test_an_mcp_instructions_string_is_read(self):
        text = _py_text("src/mokata/mcp/server.py", 'mcp = FastMCP("mokata", instructions="Every write is human-gated and nothing leaves this machine, ever.")\n')
        self.assertTrue(self._flagged(text))

    def test_the_plugin_manifests_are_in_the_corpus(self):
        files = corpus()
        for rel in (".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", "pyproject.toml"):
            self.assertIn(rel, files)

    def test_leaving_and_a_bare_answer_are_network_words(self):
        self.assertTrue(self._flagged("Is anything leaving my machine? No, nothing at all."))
        self.assertTrue(self._flagged("Is anything leaving my machine? No — local-first, zero telemetry."))
        self.assertTrue(self._flagged("Your data never leaves your laptop."))
        # the question carries no absolute and the answer carries no network word: only the join makes it a claim
        self.assertTrue(self._flagged("Does mokata send data out? No, it stays local."))


#: The run-state gates' enforcement scope (where and when they block) is said ONCE, by the `RUN-GATES` atom; no
#: other shipped prose says it in its own words (verify6 M3). A sentence is a restatement when it names the gate
#: family (`run-state gate(s)`, `four gates`, `all four`) next to a scope phrase, or names two or more
#: of the gate ids next to an enforcement word (the hook's own wiring, `gate-guard is never wired`, is a fact about
#: the hook, not about the gates). Friction, not proof (D28 section 5).
_GATE_FAMILY = re.compile(r"run-state gates?\b(?!-guard)|four (?:run-state )?gates|\ball four\b", re.I)
_GATE_SCOPE = re.compile(r"only inside|only while|only during|outside an? (?:active )?run|never wired|enforce nothing|enforce on|"
                         r"elsewhere|every harness|any other harness|only harness|only claude code|one harness|"
                         r"only the `?claude`? harness|during an active|inside an active|meets? the same|fires? only|"
                         r"start enforcing|are not enforced|do not run", re.I)
_GATE_ENFORCE = re.compile(r"enforc|block|refus|polic", re.I)
_PROSE_SUFFIXES = (".md", ".html", ".txt")
#: Skills and command templates carry the gate citations of their skill contract (`skill_contracts.GATES`), which
#: are built from one place; the scope restatement is searched in every other prose file.
_GATE_SKIPS = ("src/mokata/skills/", "src/mokata/templates/")


def run_gate_scope_sentences(text):
    """`[(line, sentence)]` of the sentences of `text` (atom regions and code fences removed) that say where or when
    the run-state gates enforce."""
    from mokata.gate_hook import GATES
    blank = lambda m: "\n" * m.group(0).count("\n")         # noqa: E731
    text = re.sub(r"<!--.*?-->", blank, text, flags=re.S)
    text = re.sub(r"^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?^[ \t]*\1[ \t]*$", blank, text, flags=re.S | re.M)
    out = []
    for lineno, para in _paragraphs(text):
        for sent in _split_sentences(para):
            ids = sum(g in squash(sent) for g in GATES)
            if (ids >= 2 and _GATE_ENFORCE.search(sent)) or (_GATE_FAMILY.search(sent) and _GATE_SCOPE.search(sent)):
                out.append((lineno, sent))
    return out


class TheRunStateGatesAreSaidOnce(unittest.TestCase):
    """verify6 M3: the four run-state gates and where they enforce were restated in ~26 rows. One atom (`RUN-GATES`)
    says it, rendered in place; any other shipped sentence that says it is a red."""

    def test_the_atom_names_the_gates_the_hook_holds_and_links_the_hooks_section(self):
        from mokata.gate_hook import GATES
        text = C.render("RUN-GATES", C.facts())
        for gate in GATES:
            self.assertIn("`%s`" % gate, text)
        self.assertIn("four", text)
        self.assertIn("#what-claude-code-hooks-enforce-and-when", text)
        page = _read("docs/security.md")
        self.assertIn("### What Claude Code hooks enforce, and when", page)

    def test_no_shipped_sentence_outside_the_atom_says_where_the_gates_enforce(self):
        offenders, scanned = [], []
        for rel in corpus():
            if not rel.endswith(_PROSE_SUFFIXES) or rel.startswith(_GATE_SKIPS):
                continue
            scanned.append(rel)
            for lineno, sent in run_gate_scope_sentences(strip_atoms(swept_text(rel))):
                offenders.append((rel, lineno, sent[:120]))
        self.assertGreater(len(scanned), 50, "the scan must read the shipped prose files, not skip them")
        for rel in ("README.md", "llms.txt", "docs/reference/cli.md", "docs/tutorials/run-a-story.md"):
            self.assertIn(rel, scanned)
        self.assertEqual([], offenders, "a sentence restates the run-state gates' scope: delete it, or carry the "
                                        "RUN-GATES atom in a marked block")

    def test_a_restatement_is_caught_in_every_form(self):
        for text in ("Inside an active run, the run-state gates stop the agent's file writes.",
                     "Elsewhere the four run-state gates enforce nothing.",
                     "On any other harness the run-state gates are never wired.",
                     "All four gates fire only inside an active run.",
                     "`approach-approval` and `spec-persisted` block a write.",
                     "The run-state gates fire only inside an active mokata run, never on a test file."):
            with self.subTest(text=text):
                self.assertTrue(run_gate_scope_sentences(text))
        self.assertEqual([], run_gate_scope_sentences("`mokata gate status` lists the gates."))

    def test_the_atom_render_in_place_is_not_a_restatement(self):
        for kind in ("RUN-GATES", "RUN-GATES-H", "RUN-GATES-T"):
            self.assertEqual([], run_gate_scope_sentences(strip_atoms(
                "<!-- mokata:claim:%s:start -->%s<!-- mokata:claim:%s:end -->" % (kind, C.render(kind, C.facts()), kind))))
        self.assertTrue(run_gate_scope_sentences(strip_atoms(C.render("RUN-GATES", C.facts()))), "the bare text outside a block is a restatement")


class TheTrustDialWordingFollowsTheCode(unittest.TestCase):
    """verify6 M1 (D27: wording only). The dial governs the MCP surface; `settings.trust.cli` is accepted and enforces
    nothing; changing the dial is a `config set` that takes `--yes` and no passphrase."""

    def test_the_dial_section_says_what_the_code_does(self):
        text = " ".join(C.TRUST_DIAL.split())
        self.assertIn("MCP surface", text)
        self.assertIn("`settings.trust.cli` is accepted and enforces nothing", text)
        self.assertIn("--yes", text)
        self.assertIn("takes no passphrase", text)
        page = " ".join(_read("docs/security.md").split())
        self.assertIn(text, page)

    def test_the_wording_is_true_of_the_code(self):
        """The three sentences, driven: the CLI key validates, a read-only MCP key refuses an MCP write, and a trust
        key is not among the keys that take a passphrase."""
        from mokata.govern import trust
        from mokata.human_acts import GATE_TRUSTED_KEYS, is_trusted_key
        self.assertIn(trust.CLI_SURFACE, trust.SURFACES)
        self.assertEqual("gated-write", trust.DEFAULT_TRUST)
        for key in GATE_TRUSTED_KEYS:
            self.assertTrue(is_trusted_key(key))
        for key in ("settings.trust.mcp", "settings.trust.cli", "settings.trust.remember"):
            self.assertFalse(is_trusted_key(key), key + " is not a key the passphrase guards")

    def test_the_dial_is_changed_by_config_set_with_yes_and_no_passphrase(self):
        """Driven, from an agent shell (no terminal, `CLAUDECODE=1`): `config set settings.trust.cli read-only --yes`
        is accepted and then `settings.trust.mcp` is set the same way, with no passphrase asked."""
        import subprocess
        env = dict(os.environ, PYTHONPATH=os.path.join(ROOT, "src"), CLAUDECODE="1", PYTHONDONTWRITEBYTECODE="1")
        env.pop("GIT_CONFIG_PARAMETERS", None)
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as repo:
            env["HOME"] = env["USERPROFILE"] = home
            for argv in (["git", "init", "-q"], [sys.executable, "-B", "-m", "mokata", "init", "--profile", "standard", "--yes"]):
                subprocess.run(argv, cwd=repo, env=_support.child_env(env), stdin=subprocess.DEVNULL, capture_output=True, check=False)
            for key in ("settings.trust.cli", "settings.trust.mcp"):
                done = subprocess.run([sys.executable, "-m", "mokata", "config", "set", key, "read-only", "--yes"],
                                      cwd=repo, env=_support.child_env(env), stdin=subprocess.DEVNULL, capture_output=True, text=True)
                self.assertEqual(0, done.returncode, key + ": " + done.stdout + done.stderr)
                self.assertNotIn("passphrase", (done.stdout + done.stderr).lower())
            with open(os.path.join(repo, ".mokata", "manifest.json"), encoding="utf-8") as fh:
                trust_map = json.load(fh)["settings"]["trust"]
            self.assertEqual({"cli": "read-only", "mcp": "read-only"}, {k: trust_map[k] for k in ("cli", "mcp")})

    def test_a_dial_sentence_that_covers_the_cli_or_asks_a_passphrase_is_not_what_the_page_says(self):
        page = " ".join(_read("docs/security.md").split())
        self.assertNotIn("`settings.trust` sets a write surface", page)
        self.assertNotIn("change to a setting mokata's gates or test runner trust", page)


class TheRenderRowsAreAtTheirSource(unittest.TestCase):
    """verify6 M3: a sentence a render copies from its source is exempted once, at the source; a copy that only adds
    a layout suffix is recognised, and a row left in the copy is stale."""

    def test_a_copy_that_adds_a_layout_suffix_or_prefix_is_covered(self):
        src = squash("approve an mcp write proposal it makes — only your mokata approve does")
        self.assertTrue(render_covers(src + " (advisory)", src))
        self.assertTrue(render_covers(src + " ---", src))
        self.assertTrue(render_covers("[ ] " + src, src))
        self.assertTrue(render_covers("whentouse: " + src, src))
        self.assertTrue(render_covers(src, src))

    def test_a_copy_that_adds_a_promise_or_a_long_tail_is_not_covered(self):
        src = squash("approve an mcp write proposal it makes — only your mokata approve does")
        self.assertFalse(render_covers(src + " and nothing is ever written without you", src))
        self.assertFalse(render_covers(src + " (advisory, never gated, always local)", src))
        self.assertFalse(render_covers("it is always true that " + src, src))
        self.assertFalse(render_covers("something else entirely", src))
        self.assertFalse(render_covers(src + " see the other row here", src), "a five-word tail is not a layout remainder")
        self.assertFalse(render_covers(src + " never gated", src), "a short tail with a trust word is not a layout remainder")

    def test_a_row_in_the_copy_is_stale_when_the_source_already_has_one(self):
        sentence = "mokata version prints the version offline and does no network call at all"
        source = ("src/mokata/skills.py", squash(sentence), "the skill text is built from this string and the version command makes no request")
        copy = ("src/mokata/skills/version/SKILL.md", squash(sentence), "a second row for the same sentence in the generated skill file, which is redundant")
        self.assertEqual([copy], redundant_rows([source, copy]))
        self.assertEqual([], redundant_rows([source]))
        bad, stale = unreviewed([copy[0]], {copy[0]: sentence + ".\n"}.__getitem__, atom_sentences(), [source, copy])
        self.assertEqual([], bad)
        self.assertIn(copy, stale)
        # a command template reads the SKILL.md row as one of ITS sources, which keeps the copy's row "used"; only the
        # redundancy rule reports it then
        template = "src/mokata/templates/commands/version.md"
        files = {copy[0]: sentence + ".\n", template: sentence + ".\n"}
        bad, stale = unreviewed(list(files), files.__getitem__, atom_sentences(), [source, copy])
        self.assertEqual(([], [copy]), (bad, stale))

    def test_the_shipped_file_has_no_redundant_row(self):
        self.assertEqual([], redundant_rows(load_exemptions()))


class TheTranscriptsAreProse(unittest.TestCase):
    """verify7 M1: a tutorial prints mokata's output in a fenced block, and the scan skipped every fence, so five
    transcripts kept trust lines the product had stopped printing. The output lines of every fence kind that holds
    output are read with the prose classifier; the commands in them are not."""

    PLANT = "Every write mokata makes is human-gated."

    @classmethod
    def setUpClass(cls):
        cls.atoms = atom_sentences()

    def _flagged(self, text, rel="planted-loose.md"):
        bad, _ = unreviewed([rel], {rel: text}.__getitem__, self.atoms, [])
        return bad

    def test_a_universal_planted_inside_each_output_fence_kind_is_red(self):
        for tag in ("text", "console", "", "bash", "sh", "txt"):
            for rel in (STRICT_PLANTED, LOOSE_PLANTED):
                with self.subTest(fence=tag or "(none)", file=rel):
                    self.assertTrue(self._flagged("Intro.\n\n```%s\nmokata tour\n%s\n```\n\nAfter." % (tag, self.PLANT), rel))

    def test_a_command_line_is_not_output_but_its_comment_is_read(self):
        self.assertEqual([], self._flagged("```bash\nmokata export --yes\npip install mokata\n```\n"))
        self.assertEqual([], self._flagged('```bash\nmokata memory edit x.y --value "nothing is written without your approval" --yes\n```\n'))
        self.assertTrue(self._flagged("```bash\nmokata tour    # " + self.PLANT + "\n```\n"))
        self.assertEqual([], self._flagged("```bash\ncat > x.py <<'PY'\n" + self.PLANT + "\nPY\n```\n"), "a here-document is a file body")
        self.assertEqual([], self._flagged("```python\nx = 1  # " + self.PLANT + "\n```\n"), "a code fence is read by the parameter check")

    def test_line_numbers_survive_a_read_fence(self):
        text = "one\n\n```text\nfirst\n" + self.PLANT + "\n```\n"
        bad = self._flagged(text)
        self.assertEqual([5], [b[1] for b in bad])

    def test_the_five_stale_transcripts_are_gone_and_the_tutorials_say_what_the_code_prints(self):
        pages = {rel: _read(rel) for rel in ("docs/tutorials/differentiators-in-action.md", "docs/tutorials/catches-a-bad-change.md",
                                              "docs/concepts/memory.md")}
        blob = "\n".join(" ".join(t.split()) for t in pages.values())
        for gone in ("human-gated, secret-scanned, provenance-stamped", "nothing changes until you approve",
                     "Nothing is stored unless you approve", "no longer commit: an approval is MINTED BY A HUMAN",
                     "are still *accepted* on the MCP write tools", "mokata never merges/PRs/deletes"):
            self.assertNotIn(gone, blob)
        from mokata.memory import share
        self.assertIn("the command asks before restoring, or takes --yes", " ".join(inspect_source(share).split()))
        self.assertIn("each restored item is secret-scanned and provenance-stamped", blob)

    def test_bad_change_three_runs_as_the_tutorial_prints_it(self):
        """The tutorial's own snippet, driven in a scratch repository: a plain `remember` comes back proposed and
        committed False, with the hint the tutorial shows, and the tutorial no longer passes `approve=`."""
        import subprocess
        text = _read("docs/tutorials/catches-a-bad-change.md")
        section = text[text.index("### Bad change #3"):text.index("The tool takes no `approve`")]
        fence = _FENCE.search(section)
        self.assertIsNotNone(fence)
        snippet = python_snippets("bash", fence.group(3))[0]
        self.assertNotIn("approve=", snippet)
        shown = _FENCE.search(section, fence.end()).group(3).strip().split("\n")
        env = dict(os.environ, PYTHONPATH=os.path.join(ROOT, "src"), PYTHONDONTWRITEBYTECODE="1")
        env.pop("GIT_CONFIG_PARAMETERS", None)
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as repo:
            env["HOME"] = env["USERPROFILE"] = home
            for argv in (["g" + "it", "init", "-q"], [sys.executable, "-B", "-m", "mokata", "init", "--profile", "standard", "--yes"]):
                subprocess.run(argv, cwd=repo, env=_support.child_env(env), stdin=subprocess.DEVNULL, capture_output=True, check=False)
            done = subprocess.run([sys.executable, "-B", "-c", snippet], cwd=repo, env=_support.child_env(env), stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True, encoding="utf-8")  # mokata prints UTF-8 on Windows
        self.assertEqual(0, done.returncode, done.stderr)
        got = done.stdout.strip().split("\n")
        self.assertEqual(shown[0], got[0])
        norm = lambda line: re.sub(r"p-[0-9a-f]{12}", "p-ID", line)           # noqa: E731
        self.assertEqual([norm(x) for x in shown], [norm(x) for x in got])


def inspect_source(module):
    import inspect
    return inspect.getsource(module)


def _invocation_form(line):
    t = _tokens(line) or [""]
    while t and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t[0]):
        t = t[1:]
    if t[:1] == ["mokata"]:
        return "mokata"
    if t[:3] in (["python3", "-m", "mokata"], ["python", "-m", "mokata"]):
        return "python3 -m mokata"
    return {"uvx": "uvx mokata", "pipx": "pipx run mokata", "uv": "uv run mokata"}.get(t[0] if t else "", "?")


class TheTutorialStepsMatchTheCode(unittest.TestCase):
    """verify7 M1, control 2: a step that calls mokata with a parameter the code no longer accepts is red. The
    accepted parameters are derived from the signature or the argparse tree."""

    def test_a_removed_parameter_a_missing_function_and_a_spare_argument_are_red(self):
        src = "from mokata.mcp import tools_write as M\n"   # SPLIT r2: each control reds for ITS reason, not "no such name"
        self.assertEqual([(2, "M.remember", "unexpected keyword argument 'approve'")], python_call_problems(src + "M.remember(path='.', subject='a', value='b', approve=True)\n"))
        self.assertEqual([(2, "M.no_such_tool", "no such name in the code")], python_call_problems(src + "M.no_such_tool(path='.')\n"))
        self.assertRegex(repr(python_call_problems(src + "M.remember(*[], **{})\nM.remember('.', 'a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i', 'j', 'k')\n")), r"^\[\(3, 'M.remember', 'takes \d+ positional arguments, 12 given'\)\]$")
        self.assertEqual([], python_call_problems(src + "M.remember(path='.', subject='a', value='b', proposal_id='p-1')\n"))
        self.assertEqual([], python_call_problems("x = 1\nprint(x)\nobj.method(approve=True)\n"), "a call on a local is a named limit")

    def test_an_unknown_command_or_option_is_red(self):
        self.assertTrue(cli_line_problems("mokata frobnicate"))
        self.assertTrue(cli_line_problems("mokata memory edit x.y --no-such-option"))
        self.assertTrue(cli_line_problems("$ mokata approve --not-a-flag <id>"))
        for ok in ("mokata approve <id>", "mokata memory edit x.y --value v --yes", "mokata config set a b --yes   # comment",
                   "mokata gate override spec-persisted --reason 'why'", "mokata worktree create \"topic\" --yes", "mokata"):
            with self.subTest(line=ok):
                self.assertEqual([], cli_line_problems(ok))

    BAD_LINES = (                                  # each carries an option or a command word the code does not have
        "mokata update --approve-everything", "mokata frobnicate --yes",
        "python -m mokata update --approve-everything", "python3 -m mokata setup claude --approve-everything",
        "uvx mokata update --approve-everything", "uvx --from mokata==0.0.1 mokata update --approve-everything",
        "uvx --from 'mokata[full]' --python 3.12 mokata update --approve-everything", "pipx run mokata update --approve-everything",
        "pipx run --spec mokata mokata update --approve-everything", "uv tool run mokata update --approve-everything",
        "FOO=1 uvx mokata update --approve-everything",
    )
    GOOD_LINES = ("mokata update --yes", "python3 -m mokata status", "python -m mokata status", "uvx mokata --version", "uvx --from mokata==0.0.1 mokata status",
                  "pipx run mokata status")

    def test_a_bad_command_line_is_red_in_every_fence_kind_and_every_invocation_form(self):
        """FIX-2 (verify8): a `$ ` line of an output fence is a command, and every form the docs use to invoke the CLI is judged."""
        for tag in ("", "bash", "sh", "shell", "zsh", "text", "txt", "console", "output"):
            for rel in ("docs/tutorials/x.md", "docs/how-to/x.md"):
                for line in self.BAD_LINES:
                    for prompt in ("$ ", ""):
                        if tag in ("text", "txt", "console", "output") and not prompt:
                            continue              # an unprompted line of an output fence is output, not a command
                        with self.subTest(tag=tag, line=line, prompt=prompt):
                            self.assertTrue(step_problems(rel, "```%s\n%s%s\n```\n" % (tag, prompt, line)))
                for line in self.GOOD_LINES:
                    with self.subTest(tag=tag, good=line):
                        self.assertEqual([], step_problems(rel, "```%s\n$ %s\n```\n" % (tag, line)))

    def test_a_fenced_line_that_names_mokata_in_no_recognised_form_is_red_as_unclassified(self):
        for line in ("$ somethingelse mokata update", "$ runner exec mokata status", "python3 mokata.py status", "sudo mokata status"):
            with self.subTest(line=line):
                self.assertTrue(cli_line_unclassified(line))
                self.assertTrue(step_problems("docs/how-to/x.md", "```bash\n%s\n```\n" % line))
        for line in ("pip install mokata", "pipx install mokata", "uv tool install mokata", "brew install mokata", "pip install 'mokata[full]'",
                     "claude mcp add mokata -- mokata mcp", "git clone https://github.com/acme/mokata-stacks", "export MOKATA_HOME=~/code/mokata-oss",
                     "cd mokata-oss", "mokata status"):
            with self.subTest(line=line):
                self.assertFalse(cli_line_unclassified(line))

    def test_a_transcript_that_demonstrates_the_typo_is_not_a_step(self):
        ok = "```text\n$ mokata statuss\nmokata: 'statuss' is not a mokata command.\n```\n"
        self.assertEqual([], step_problems("docs/how-to/x.md", ok))
        self.assertTrue(step_problems("docs/how-to/x.md", "```text\n$ mokata statuss\nstatus: ok\n```\n"))

    def test_a_python_snippet_is_found_in_a_fence_a_dash_c_argument_and_a_here_document(self):
        self.assertEqual(["x = 1\n"], python_snippets("python", "x = 1\n"))
        self.assertEqual(["import mokata\nprint(1)"], python_snippets("bash", 'python3 -c "import mokata\nprint(1)"\n'))
        self.assertEqual(["import mokata\n"], python_snippets("bash", "python3 - <<'PY'\nimport mokata\nPY\n"))
        self.assertEqual([], python_snippets("bash", "cat > a.py <<'PY'\nimport mokata\nPY\n"))

    def test_no_tutorial_or_how_to_step_calls_the_code_with_a_parameter_it_does_not_have(self):
        docs = _step_docs()
        self.assertGreater(len(docs), 25)
        found = []
        for rel in docs:
            found += [(rel,) + p for p in step_problems(rel, _read(rel))]
        self.assertEqual([], found)

    def test_the_check_reads_enough_to_mean_something(self):
        calls = clis = 0
        forms = set()
        for rel in _step_docs():
            text = _read(rel)
            for m in _FENCE.finditer(text):
                tag = (m.group(2).strip().split() or [""])[0].lower()
                for src in python_snippets(tag, m.group(3)):
                    import ast
                    try:
                        calls += sum(isinstance(n, ast.Call) for n in ast.walk(ast.parse(src)))
                    except SyntaxError:
                        pass
                clis += sum(1 for _off, line in step_cli_lines(tag, m.group(3)) if cli_invocation(line) is not None)
                forms.update(_invocation_form(line) for _off, line in step_cli_lines(tag, m.group(3)) if cli_invocation(line) is not None)
        self.assertGreater(calls, 30)
        self.assertGreater(clis, 100)
        self.assertEqual({"mokata", "python3 -m mokata", "uvx mokata", "pipx run mokata"} - forms, set(), "a form the docs use is not read")
        self.assertTrue(any(rel.startswith("docs/how-to/") for rel in _step_docs()))
        self.assertTrue(any(rel.startswith("docs/tutorials/") for rel in _step_docs()))

    def test_the_original_bad_change_three_step_is_red(self):
        old = "python3 -c \"\nfrom mokata.mcp import tools_write as M\nr = M.remember(path='.', subject='aws.key', value='k', approve=True)\n\""
        problems = []
        for src in python_snippets("bash", old + "\n"):
            problems += python_call_problems(src)
        self.assertEqual([(3, "M.remember", "unexpected keyword argument 'approve'")], problems)


class TheTrustVocabularyIsRedInAnyPosition(unittest.TestCase):
    """verify7 M2: `human-gated` as an adjective or a predicate, `only you can`, `on its own` after a write act, `never
    automatic`, `stops the agent` and `unless you ... say so` are trust vocabulary wherever they sit. Outside atom text
    each is tier U, which has no exemption."""

    PLANTS = (
        "Writes are human-gated, secret-scanned and ledgered.",
        "Memory changes are human-gated.",
        "A human-gated, local-first framework.",
        "Only you can commit a write.",
        "Your agent cannot change memory on its own.",
        "This is human-gated and never automatic — nothing is created unless you explicitly say so.",
        "It remembers your project and stops the agent shipping the wrong thing.",
        "The step is gated by a human before it lands.",
        "mokata never merges, PRs or deletes on its own.",
        "The push refuses unless you say so.",
        "The sync is never automatic.",
    )
    HONEST = (
        "Only you can read the passphrase file (mode 0600).",
        "This command runs on its own, with no upstream pipeline phase required.",
        "A commit is one change that builds and passes on its own.",
        "The gate id is `typed-capture-human-gated`.",
    )

    @classmethod
    def setUpClass(cls):
        cls.atoms = atom_sentences()

    def test_each_plant_is_tier_u_and_cannot_be_exempted(self):
        for text in self.PLANTS:
            with self.subTest(text=text):
                self.assertEqual("U", sentence_tier(text))
                for rel in (STRICT_PLANTED, LOOSE_PLANTED, "docs/concepts/x.md", "src/mokata/x.py"):
                    bad, _ = unreviewed([rel], {rel: text}.__getitem__, self.atoms, [])
                    self.assertEqual("U", bad[0][3], rel)
                    ghost = (rel, squash(text), "an exemption somebody typed for a trust promise anyway, which must stay red")
                    bad, _ = unreviewed([rel], {rel: text}.__getitem__, self.atoms, [ghost])
                    self.assertEqual("U-exempt", bad[0][3], rel)

    #: FIX-1 (verify8): the vocabulary x the position x the shape the "not a statement" filter drops. Every spelling the
    #: regex accepts (plurals, hyphenation, a non-breaking hyphen, case) goes into every position, and every position into
    #: every shape: a tagline strip, a bare question, routing text. The vocabulary is read BEFORE the shape filter.
    FORMS = (
        "human-gated", "Human-Gated", "human gated", "human‑gated", "human‐gated",
        "gated by a human", "gated by humans", "gated by the human", "gated by people", "gated by a person", "gated by persons",
        "gated by the user", "gated by users", "gated by you", "gated by your people",
        "only you can approve", "only humans can approve", "only a human can commit", "only people can write",
        "only a person can merge", "only users can apply", "only the user can approve",
        "never automatic", "never-automatic", "never automatically", "never-automatically", "Never‑automatic",
        "stops the agent", "stop the agent", "stopping the agent", "stopped the agent", "stops your agent", "stops agents",
        "unless you explicitly say so", "unless you say so",
        "never writes on its own", "cannot commit on its own", "does not merge on their own",
    )
    POSITIONS = (                                   # where the vocabulary sits in the sentence
        "Memory writes here are {v}.",              # predicate
        "A {v} memory store for your project.",     # attributive
        "{v} memory for Claude Code.",              # leading
        "The import step, which is {v} too.",       # inside a clause
    )
    SHAPES = (                                      # what the "not a statement" filter drops
        "{s}",                                      # a plain sentence (control)
        "{t} · local-first · offline · open source",                 # a tagline strip of labels
        "Why is every write {t}?",                  # a bare question
        "Is this {t}?",
        "Engage when the user wants {t} writes for the project.",              # routing text
        "Do NOT engage when the work is {t} already.",
        "when_to_use: Engage when the user wants every write {t}, or when an approach is approved.",
    )

    def test_every_form_is_red_in_every_position_and_in_every_shape_the_filter_drops(self):
        files = (STRICT_PLANTED, LOOSE_PLANTED, "docs/concepts/x.md", "src/mokata/x.py", "src/mokata/skills/x/SKILL.md")
        n = 0
        for form in self.FORMS:
            for pos in self.POSITIONS:
                sent = pos.format(v=form)
                for shape in self.SHAPES:
                    text = shape.format(s=sent, t=form)
                    for rel in files:
                        with self.subTest(form=form, text=text, file=rel):
                            bad, _ = unreviewed([rel], {rel: text}.__getitem__, self.atoms, [])
                            self.assertTrue(bad, "trust vocabulary passed in a shape the filter drops: " + text)
                            self.assertEqual("U", bad[0][3])
                            ghost = (rel, squash(text), "an exemption somebody typed for a trust promise anyway, which must stay red")
                            bad, _ = unreviewed([rel], {rel: text}.__getitem__, self.atoms, [ghost])
                            self.assertEqual("U-exempt", bad[0][3])
                            n += 1
        self.assertGreater(n, 3000)

    def test_a_shape_the_filter_drops_without_the_vocabulary_is_still_dropped(self):
        for text in ("Why is every write confirmed first?", "Engage when the user wants a memory write for the project.",
                     "write-gate · secret-guard · spec-persisted · completeness · spec-scope · hard-rule"):
            with self.subTest(text=text):
                self.assertEqual([], claim_sentences(text))

    def test_the_everyday_uses_are_not_trust_vocabulary(self):
        for text in self.HONEST:
            with self.subTest(text=text):
                self.assertEqual("F", sentence_tier(text))

    def test_no_shipped_text_outside_an_atom_says_human_gated_or_never_automatic(self):
        rx = re.compile(r"(?<![\w-])human[- ]gated\b|\bnever automatic|\bstops? the agent\b", re.I)
        found = []
        for rel in corpus():
            for lineno, sent, tier in tiered_sentences(strip_atoms(swept_text(rel)), rel in STRICT_FILES):
                if rx.search(sent) and squash(sent) not in self.atoms:
                    found.append((rel, lineno, sent[:80]))
        self.assertEqual([], found)

    def test_the_product_descriptor_carries_no_trust_adjective_on_any_surface(self):
        for rel in ("assets/brand/BRAND.md", "docs/assets/brand/BRAND.md", "mkdocs.yml",
                    "README.md", "llms.txt", "pyproject.toml"):
            text = " ".join(_read(rel).split())
            with self.subTest(file=rel):
                self.assertNotRegex(text, r"(?i)knowledge-aware, human-gated|stops the agent")


class TheExemptionsAreCheckedAgainstMeaning(unittest.TestCase):
    """verify7 M3: a row must be NEEDED (the classifier reds on its bare sentence), a reason that denies a promise is
    red in any phrasing, a shape that is not a statement is not a candidate, and a reason about the trust page lists
    only what the derived lists hold."""

    @classmethod
    def setUpClass(cls):
        cls.rows = load_exemptions()
        cls.atoms = atom_sentences()

    def test_every_row_is_needed_the_bare_sentence_reds_without_it(self):
        unneeded = []
        for file, sentence, _reason in self.rows:
            bad, _ = unreviewed([file], {file: sentence + "."}.__getitem__, self.atoms, [])
            if not bad:
                unneeded.append((file, sentence[:70]))
        self.assertEqual([], unneeded, "a row the classifier no longer needs: delete it and lower EXEMPTION_COUNT")

    def test_the_shapes_that_are_not_statements_are_not_candidates(self):
        for text in (
                ":root{color-scheme:light dark;--fg:1a1d21;--bg:ffffff;--line:d9dee4;--add:e6f6ec} body{margin:0;padding:16px;color:var(--fg)}",
                'a.note:after{content:"Nothing leaves your machine, ever";color:red;margin:0;padding:1px;}',
                "what notifies: only waits the harness leaves silent, every wait, or waits + prompts",
                "how many blocking findings this review raised (0 if none) — what review caught that the loop did not; omitted leaves the rate unmeasured",
                "Is anything leaving my machine?",
                "Engage when an approach has just been approved and needs turning into concrete acceptance criteria, or when no persisted spec exists yet.",
                "Do NOT engage to push or commit anywhere without explicit approval.",
                "write-gate · secret-guard · spec-persisted · completeness · spec-scope · hard-rule",
                "review comments sent to the agent as a batch"):
            with self.subTest(text=text[:60]):
                self.assertEqual([], claim_sentences(text), "a file read by the proximity rule")
        for text in ("Your data never leaves your laptop.", "Is anything leaving my machine? No, nothing at all.",
                     "Nothing is sent anywhere.", "No data is sent to a third party.", "mokata never sends your code to a server.",
                     "mokata sends nothing, ever.", "Nothing ever leaves."):
            with self.subTest(text=text):
                self.assertTrue(claim_sentences(text, strict_tier=True))

    def test_a_reason_that_denies_a_promise_is_red_in_any_phrasing(self):
        for reason in ("it is a stylesheet and makes no write, approval or network promise of any kind at all here",
                       "a UI label for the notify choices, it is not a write or approval promise of any sort",
                       "argparse help describing the option, so not a write or gating promise about anything here",
                       "a help definition list, with no write, approval or network promise attached to its words",
                       "a heading phrased as a question that promises nothing about writes or the network at all",
                       "a roadmap card the page labels in design, so it promises no behaviour that ships today",
                       "a comparison table cell with no write guarantee made about anything mokata does at all",
                       "routing text for the model that promises nothing about writes or gating of any kind here"):
            with self.subTest(reason=reason[:50]):
                self.assertTrue([p for p in _reason_problems([("a.md", "a sentence", reason)]) if p[0] == "not-a-claim"])
        for ok in ("update.py is the only egress to the maintainers and claims.EGRESS_SITES lists every other connection as user-wired",
                   "cmd_docsync without --reconcile only audits and returns, and with --reconcile the write confirms first unless --yes"):
            self.assertEqual([], [p for p in _reason_problems([("a.md", "a sentence", ok)]) if p[0] == "not-a-claim"])

    def test_a_reason_about_the_trust_page_names_only_what_the_derived_lists_hold(self):
        ws = C.probe_write_surfaces()
        self.assertIn("reconfigure", ws["cli_yes"])
        self.assertNotIn("docsync", ws["cli_yes"] + ws["cli_direct"])
        self.assertNotIn("skill", ws["cli_yes"] + ws["cli_direct"])
        good = ("a.md", "s", "tools_config.reconfigure calls the consent door and the trust page lists reconfigure as a staged tool")
        self.assertEqual([], trust_page_reason_problems([good]))
        for reason in ("cmd_docsync only audits and the trust page lists docsync among the ask-or-yes commands for writes",
                       "the write goes through the guard and the trust page lists skill among commands that take --yes",
                       "the trust page lists a command that is nowhere in the derived lists of this repository at all",
                       "reconfigure asks first and takes --yes, and the trust page lists docsync next to it as the same kind"):
            with self.subTest(reason=reason[:50]):
                self.assertTrue(trust_page_reason_problems([("a.md", "s", reason)]))
        self.assertEqual([], trust_page_reason_problems(self.rows))

    PAGE_NAMES = ("the trust page", "the security page", "docs/security.md", "security.md", "the Trust Page", "the \"Security\" page")
    LISTINGS = (                                    # one false listing, in every grammatical shape
        "{p} lists docsync among the commands that ask first",
        "docsync is listed on {p} among the ask-or-yes commands",
        "{p}'s list of ask-or-yes commands includes docsync",
        "per {p}, docsync is among the commands that take --yes",
        "docsync is named in {p} with the commands that write directly",
        "{p} names docsync as a staged tool",
        "among the commands {p} enumerates is docsync",
        "docsync shows up on {p} too",
        "reconfigure asks first and takes --yes, and {p} lists docsync beside it",
        "docsync is listed there, where {p} keeps its table of ask-or-yes commands",
    )

    def test_a_false_listing_is_red_in_every_phrasing_and_for_every_name_of_the_page(self):
        """FIX-3 (verify8): the control no longer matches a phrasing. A reason that names the page by any name must name a
        command or tool the page lists, and must not put one it does not list in the clause that names the page."""
        for page in self.PAGE_NAMES:
            for template in self.LISTINGS:
                reason = template.format(p=page)
                with self.subTest(reason=reason):
                    self.assertTrue(trust_page_reason_problems([("a.md", "s", reason)]))
        for page in self.PAGE_NAMES:
            with self.subTest(page=page):
                self.assertTrue(trust_page_reason_problems([("a.md", "s", "this sentence agrees with %s on what is written" % page)]),
                                "a reason that names the page and names no command or tool it lists")
                self.assertEqual([], trust_page_reason_problems(
                    [("a.md", "s", "reconfigure is staged and %s lists reconfigure among the tools that stage a proposal" % page)]))
                self.assertEqual([], trust_page_reason_problems(
                    [("a.md", "s", "a reason that does not point at any page: docsync only audits and writes nothing without --reconcile")]))

    def test_a_reason_that_says_something_is_listed_or_named_there_names_what_the_page_lists(self):
        """The second trigger of FIX-3: "listed there" / "named there" points at the page without naming it."""
        for reason in ("docsync is listed there among the ask-or-yes commands for the sentence",
                       "the sentence agrees with what is named there, which is the write commands",
                       "docsync is named there with the commands that take the yes flag"):
            with self.subTest(reason=reason):
                self.assertTrue(trust_page_reason_problems([("a.md", "s", reason)]))
        self.assertEqual([], trust_page_reason_problems(
            [("a.md", "s", "reconfigure is listed there among the tools that stage a proposal for the user")]))

    def test_the_two_named_plants_of_verify8_are_red(self):
        self.assertTrue(trust_page_reason_problems([("a.md", "s", "the reconfigure template says it asks first or takes --yes, and docsync is listed on the trust page among the commands taking --yes")]))
        self.assertTrue(trust_page_reason_problems([("a.md", "s", "mcp/tools_config.reconfigure stages; docs/security.md lists docsync with them")]))

    def test_a_copy_is_covered_whichever_side_carries_the_layout_remainder(self):
        base = squash("do not engage to push or commit anywhere without explicit approval")
        self.assertTrue(render_covers(base, base + " ---"))
        self.assertTrue(render_covers(base + " ---", base))
        self.assertTrue(render_covers(base, "--- " + base))
        self.assertFalse(render_covers(base, "never ever " + base))
        self.assertFalse(render_covers(base, base + " and never gated, always local"))
        self.assertFalse(render_covers(base + " one two three four five", base))

    def test_the_count_by_surface_is_what_the_report_says(self):
        by = {}
        for file, _s, _r in self.rows:
            key = ("src/mokata/mcp" if file.startswith("src/mokata/mcp/") else
                   "src/mokata/skills+templates" if file.startswith(("src/mokata/skills/", "src/mokata/templates/")) else
                   "src/mokata (python)" if file.startswith("src/") else
                   "docs/tutorials" if file.startswith("docs/tutorials/") else
                   "docs/how-to+how-it-works+concepts" if file.startswith(("docs/how-to/", "docs/how-it-works/", "docs/concepts/")) else
                   "docs/reference" if file.startswith("docs/reference/") else
                   "other docs" if file.startswith("docs/") else "top-level files")
            by[key] = by.get(key, 0) + 1
        self.assertEqual(len(self.rows), sum(by.values()))
        self.assertEqual(EXEMPTION_COUNT, sum(by.values()))

class TheModelIsToldNotToApprove(unittest.TestCase):
    """The allowlist classifier reads claims about mokata; it does not read an INSTRUCTION to the model. The one
    instruction the trust page depends on (the agent does not run the human-only commands) is pinned here, so
    flipping it to "you may run `mokata approve`" reds (round 5: the old atom render of this paragraph is gone)."""

    def test_llms_txt_tells_the_model_not_to_run_the_human_only_commands(self):
        text = _read("llms.txt")
        para = next(p for p in text.split("\n\n") if p.startswith("You must not run"))
        for cmd in ("`mokata approve`", "`mokata gate override`", "`mokata progress test-run`"):
            self.assertIn(cmd, para)
        self.assertIn("you do not have", " ".join(para.split()).lower())


if __name__ == "__main__":
    unittest.main()
