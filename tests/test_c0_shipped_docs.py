"""0.0.31 C0-docs — the SHIPPED documentation keeps itself: one derived test, four properties.

THE RULE (`0031-design/C0-docs.md` §3). The shipped page set is DERIVED, never typed: the tracked
Markdown under `docs/` minus `mkdocs.yml`'s own `exclude_docs` block, read from `mkdocs.yml`. Over
that set this module grades:

  (a) NAV = CORPUS. Every page is in the nav exactly once; every nav target is a page.
  (b) NO DEAD REFERENCE. Relative Markdown links in pages, README.md and llms.txt; relative
      `href`s in `overrides/*.html`; every `mokata.ai/<slug>` URL in the shipped tracked set;
      every `docs/<p>.md` literal in shipped Python (`src/`, `scripts/`); every
      `product_docs.TOPICS` slug. A reference resolves to a live page, a shipped file or a
      redirect stub. Fragments (`#anchor`) are stripped, NOT graded.
  (c) NO TWO PAGES SHARE A NAME. A page's singularized filename stem equals, or is a hyphen-word
      suffix of, another's. Every such pair must be in `NAME_ALLOW` with a reason, and an entry
      whose pair no longer collides is itself red. This is a NAME test, not a topic test: two
      pages on one topic with different names are a judged decision, not something it can prove.
  (d) EVERY URL EVER PUBLISHED STILL RESOLVES, from a committed map — no git history, so it runs
      on every shallow CI leg. `tests/_site_urls.txt` is the ledger; a redirect is a committed
      static file `docs/<old-slug>/index.html` whose bytes equal `redirect_html(target, title)`,
      `title` being the name the site published the removed page under.
  (e) NOTHING SHIPPED STILL NAMES A REMOVED PAGE (0.0.31 C0-docs fix round 1). The removed set is
      DERIVED from (d)'s redirect stubs — the one redirect map — never typed: each stub's slug is
      the old URL and its `<title>` the old name. Over every shipped tracked text file (pages,
      README, llms.txt, overrides, `src/` strings, skill and command templates; minus tests/,
      minus `exclude_docs`, minus the stubs themselves, minus the dated `HISTORY` records) a hit is
        - the old PATH: a `.md` token, a link or an href that resolves to the removed page, or the
          removed page's directory-qualified slug (`how-to/use-memory`);
        - the old URL: `mokata.ai/<removed-slug>` — the stub keeps old bookmarks alive, but
          shipped text points at the page that absorbed it;
        - the old NAME: link text naming a removed page's title, unless the link lands on
          something that still carries that name (a heading of the target page — the fragment's
          own heading when there is one — or the target file's name). That is how a link that was
          re-pointed but kept its words ("[the complete guide](index.md)") is caught.
      Unlinked prose is not graded by name: the removed pages' titles are also live feature
      names ("Changelog", "Quickstart", "Portable sessions", "Token governance"), so a prose
      match cannot tell naming the page from naming the feature. A link is the act of pointing
      at a page, and that is what (e) grades.

ANTI-VACUITY. A tree that is not a git checkout (an sdist) skips the live classes by class
decorator with the reason. A checkout whose corpus, nav or ledger is empty is RED. Every cell
asserts that the count it graded is > 0.

THE BOUNDARY (b). Sources = shipped tracked files minus `tests/` minus `exclude_docs`. On the dev
checkout a decorated class also subtracts `sync-public.sh`'s `--exclude` entries (the internal
trees never ship, so they are never graded); on the public mirror the tracked set already IS the
shipped set; an incoherent tree is red. No path literal in this module names an internal tree.

ONE TREE READ (D19). `_tracked` is the only place this module asks which files exist: the repo's
own tree through M0's door (`_support.iter_files`), a fixture repo through `iter_tracked_files`.

Pure/offline apart from `git ls-files`; deterministic.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import fnmatch
import html
import os
import posixpath
import re
import shutil
import tempfile
import unicodedata
import unittest

import _support
from _support import NotACheckout, iter_tracked_files  # noqa: F401  (path-fix side-effect)
import _internal_subject as isub
import _mirror_bookkeeping as mb

from mokata import product_docs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SYNC_SH = os.path.join(ROOT, "scripts", "sync-public.sh")
LEDGER = "tests/_site_urls.txt"


# ---- the one tree read ---------------------------------------------------------------------------

def _tracked(root):
    """Every tracked file under `root`, repo-relative POSIX. Raises `NotACheckout` off a checkout.

    The repo's own tree goes through M0's door (`_support.iter_files`); a fixture repo a test built
    goes through `iter_tracked_files`, which refuses a directory git does not track."""
    if os.path.realpath(root) == os.path.realpath(ROOT):
        # TRACKED: the shipped set is derived here by subtracting `sync-public.sh`'s excludes from
        # the index (see the module docstring); reading SHIPS would pre-apply the rule under test.
        return sorted(rel for rel, _ in _support.iter_files(root, _support.TRACKED))
    return sorted(rel for rel, _ in iter_tracked_files(root))


def _read(root, rel):
    with open(os.path.join(root, *rel.split("/")), "rb") as fh:
        return fh.read()


def _text(root, rel):
    try:
        return _read(root, rel).decode("utf-8")
    except (UnicodeDecodeError, OSError):
        return None


try:
    _LIVE_TRACKED = _tracked(ROOT)
    _NOT_A_CHECKOUT = None
except NotACheckout as exc:
    _LIVE_TRACKED = None
    _NOT_A_CHECKOUT = "not a git checkout (an sdist or unpacked tree), nothing to derive: %s" % exc


# ---- mkdocs.yml readers (no PyYAML: the two blocks are read as text) ------------------------------

def site_url(mkdocs_text):
    m = re.search(r"^site_url:\s*(\S+)\s*$", mkdocs_text, re.M)
    url = m.group(1) if m else ""
    return url if url.endswith("/") else url + "/"


def exclude_docs(mkdocs_text):
    """The `exclude_docs: |` block's patterns (gitignore syntax, relative to docs/)."""
    m = re.search(r"^exclude_docs:\s*\|\s*\n((?:[ \t]+.*\n|[ \t]*\n)*)", mkdocs_text, re.M)
    if not m:
        return ()
    out = []
    for line in m.group(1).splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return tuple(out)


def _gitignore_match(rel, pattern):
    """gitignore-style: `p/` matches a directory; a pattern with an inner `/` is anchored."""
    is_dir = pattern.endswith("/")
    p = pattern.strip("/")
    parts = rel.split("/")
    if "/" in p or pattern.startswith("/"):
        depth = p.count("/") + 1
        for i in range(depth, len(parts) + 1):
            if i == depth and fnmatch.fnmatchcase("/".join(parts[:i]), p):
                return i < len(parts) or not is_dir
        return False
    candidates = parts[:-1] if is_dir else parts
    return any(fnmatch.fnmatchcase(c, p) for c in candidates)


def is_excluded(rel_in_docs, patterns):
    return any(_gitignore_match(rel_in_docs, p) for p in patterns)


def nav_targets(mkdocs_text):
    """Every `*.md` target in the `nav:` block, in order, with repeats (docs-relative)."""
    parts = re.split(r"^nav:\s*$", mkdocs_text, flags=re.M)
    if len(parts) < 2:
        return []
    block = re.split(r"^\S", parts[1], maxsplit=1, flags=re.M)[0]
    out = []
    for line in block.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        m = re.search(r"([A-Za-z0-9_./-]+\.md)\s*$", s)
        if m:
            out.append(m.group(1))
    return out


# ---- the site model ------------------------------------------------------------------------------

def slug_of(page):
    """`docs/a/b.md` -> `a/b/`; `docs/a/index.md` -> `a/`; `docs/index.md` -> `/`."""
    s = page[len("docs/"):-len(".md")]
    if s == "index":
        return "/"
    if s.endswith("/index"):
        s = s[:-len("/index")]
    return s + "/"


def _norm_slug(s):
    s = s.strip("/")
    return s + "/" if s else "/"


STUB_TAIL = "/index.html"


class Site(object):
    """What one tree ships as a site: pages, nav, stubs, and the files that resolve a reference."""

    def __init__(self, root, tracked, internal_excludes=()):
        self.root = root
        self.tracked = frozenset(tracked)
        self.mkdocs = _text(root, "mkdocs.yml") if "mkdocs.yml" in self.tracked else ""
        self.exclude = exclude_docs(self.mkdocs)
        self.internal_excludes = tuple(internal_excludes)
        self.shipped = frozenset(t for t in self.tracked if not self._internal(t))
        self.corpus = sorted(
            t for t in self.shipped
            if t.startswith("docs/") and t.endswith(".md")
            and not is_excluded(t[len("docs/"):], self.exclude))
        self.nav = nav_targets(self.mkdocs)
        self.live = {slug_of(p): p for p in self.corpus}
        self.stubs = {
            _norm_slug(t[len("docs/"):-len(STUB_TAIL)]): t for t in self.shipped
            if t.startswith("docs/") and t.endswith(STUB_TAIL) and t.count("/") >= 2}
        self.base = site_url(self.mkdocs)

    def _internal(self, rel):
        return any(_rsync_match(rel, e) for e in self.internal_excludes)

    def sources(self):
        """Shipped tracked files whose references are graded: minus tests/, minus exclude_docs."""
        return sorted(
            t for t in self.shipped
            if not t.startswith("tests/")
            and not (t.startswith("docs/") and is_excluded(t[len("docs/"):], self.exclude)))


def _rsync_match(rel, entry):
    """One `--exclude` entry against a repo-relative path (rsync: a leading `/` anchors, an inner
    `/` anchors, otherwise any path component matches)."""
    anchored = entry.startswith("/") or "/" in entry.strip("/")
    e = entry.strip("/")
    parts = rel.split("/")
    if anchored:
        n = e.count("/") + 1
        return len(parts) >= n and fnmatch.fnmatchcase("/".join(parts[:n]), e)
    return any(fnmatch.fnmatchcase(c, e) for c in parts)


# ---- (a) nav = corpus ----------------------------------------------------------------------------

def nav_problems(site):
    """(orphans, dangling, repeated) — every corpus page is in the nav once; every target exists."""
    in_nav = ["docs/" + n for n in site.nav]
    orphans = [p for p in site.corpus if p not in in_nav]
    dangling = [n for n in in_nav if n not in site.corpus]
    repeated = sorted(set(n for n in in_nav if in_nav.count(n) > 1))
    return orphans, dangling, repeated


# ---- (b) no dead reference -----------------------------------------------------------------------

_FENCE = re.compile(r"^(```|~~~).*?^\1[ \t]*$", re.M | re.S)
#: Inline code may wrap onto the next line (CommonMark), but never across a blank line.
_INLINE = re.compile(r"`(?:[^`\n]|\n(?![ \t]*\n))*`")
_MD_LINK = re.compile(r"\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_REF_DEF = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*<?(\S+?)>?\s*$", re.M)
_HREF = re.compile(r"""\b(?:href|src)\s*=\s*["']([^"']+)["']""")
_URL = re.compile(r"(?<![\w.@/-])(?:https?://)?(?:www\.)?mokata\.ai/([A-Za-z0-9_./#%-]*)")
_DOC_LITERAL = re.compile(r"(?<![A-Za-z0-9_./-])(docs/[A-Za-z0-9_./-]+\.md)")

#: The kinds (b) grades. Every kind must grade > 0 references on the live tree (anti-vacuity).
KINDS = ("link", "href", "url", "doc-literal", "topic")


def _strip_code(md):
    return _INLINE.sub("", _FENCE.sub("", md))


def _external(t):
    return bool(re.match(r"^[a-z][a-z0-9+.-]*:", t, re.I)) or t.startswith("//")


def resolves_site_path(site, path):
    """A site-relative URL path (`how-to/x/`, `assets/a.png`, `` for the root)."""
    path = path.split("#")[0].split("?")[0].rstrip(".,;:)")
    path = path.lstrip("/")
    last = path.rstrip("/").rsplit("/", 1)[-1]
    if "." in last and not path.endswith("/"):
        return ("docs/" + path) in site.shipped
    slug = _norm_slug(path)
    return slug in site.live or slug in site.stubs


def resolves_file(site, rel):
    """A repo-relative file or directory reference."""
    if rel.startswith("../") or rel == "..":
        return False
    rel = rel.rstrip("/")
    if rel in site.shipped:
        return True
    if rel.startswith("docs/"):
        if (rel + "/index.md") in site.corpus or _norm_slug(rel[len("docs/"):]) in site.stubs:
            return True
    return any(t.startswith(rel + "/") for t in site.shipped)


def reference_problems(site, topics):
    """[(source, kind, target)] dead references, and {kind: graded count}."""
    dead, counts = [], dict((k, 0) for k in KINDS)

    def grade(src, kind, target, ok):
        counts[kind] += 1
        if not ok:
            dead.append((src, kind, target))

    md_sources = set(site.corpus) | {"README.md", "llms.txt"}
    for src in site.sources():
        text = _text(site.root, src)
        if text is None:
            continue
        if src in md_sources:
            body = _strip_code(text)
            base = posixpath.dirname(src)
            for t in [m.group(1) for m in _MD_LINK.finditer(body)] + \
                     [m.group(1) for m in _REF_DEF.finditer(body)]:
                if _external(t) or t.startswith("#"):
                    continue
                path = t.split("#")[0].split("?")[0]
                if not path:
                    continue
                target = posixpath.normpath(posixpath.join(base, path))
                # A site page's relative link must stay inside docs/: mkdocs publishes nothing else,
                # so a link to a tracked file outside it is dead on the site.
                inside = not src.startswith("docs/") or target.startswith("docs/")
                grade(src, "link", t,
                      inside and resolves_file(site, target + ("/" if path.endswith("/") else "")))
        if src.startswith("overrides/") and src.endswith(".html"):
            for t in (m.group(1) for m in _HREF.finditer(text)):
                if _external(t) or t.startswith("#") or "{{" in t or "{%" in t:
                    continue
                grade(src, "href", t, resolves_site_path(site, t))
        for m in _URL.finditer(text):
            grade(src, "url", m.group(0), resolves_site_path(site, m.group(1)))
        if src.endswith(".py") and src.startswith(("src/", "scripts/")):
            for m in _DOC_LITERAL.finditer(text):
                grade(src, "doc-literal", m.group(1), m.group(1) in site.corpus)
    for slug in topics:
        s = "" if slug == "index" else slug
        if s.endswith("/index"):
            s = s[:-len("/index")]
        grade("product_docs.TOPICS", "topic", slug, _norm_slug(s) in site.live)
    return dead, counts


def boundary_excludes(kind, script_text):
    """What a tree subtracts from the tracked set before grading (b)."""
    if kind == isub.TREE_DEV:
        if script_text is None:
            raise AssertionError("dev tree with no readable sync script: the boundary is unknown")
        return mb.exclude_entries(script_text)
    if kind == isub.TREE_MIRROR:
        return frozenset()
    raise AssertionError("incoherent tree: neither the dev checkout nor the mirror")


# ---- (c) no two pages share a name ---------------------------------------------------------------

#: Pairs whose names collide on purpose. Each has a reason; an entry whose pair no longer collides
#: is red (a stale exemption hides the next real collision).
NAME_ALLOW = {
    frozenset(("docs/how-it-works/domain-skills.md", "docs/reference/skills.md")):
        "the architecture of the domain-skills layer, not the skills catalog",
    frozenset(("docs/how-to/write-a-skill.md", "docs/reference/skills.md")):
        "authoring a skill test-first, not the skills catalog",
}


def _sing(w):
    return w[:-1] if w.endswith("s") and not w.endswith("ss") else w


def name_collisions(corpus):
    stems = {}
    for p in corpus:
        if p.startswith("docs/assets/"):
            continue
        words = [_sing(w) for w in posixpath.basename(p)[:-len(".md")].split("-")]
        if words != ["index"]:
            stems[p] = words
    out = set()
    pages = sorted(stems)
    for i, a in enumerate(pages):
        for b in pages[i + 1:]:
            x, y = stems[a], stems[b]
            short, long_ = (x, y) if len(x) <= len(y) else (y, x)
            if long_[-len(short):] == short:
                out.add(frozenset((a, b)))
    return out


def name_problems(corpus, allow):
    found = name_collisions(corpus)
    unallowed = sorted(tuple(sorted(p)) for p in found if p not in allow)
    stale = sorted(tuple(sorted(p)) for p in allow if p not in found)
    return unallowed, stale


# ---- (d) every published URL still resolves ------------------------------------------------------

def redirect_html(base, target, title):
    """THE one renderer of a redirect stub. `target` is a live page's slug (`how-to/x/` or `/`);
    `title` is the name the site published the removed page under — (e) reads it back."""
    url = base + target.lstrip("/")
    name = html.escape(title, quote=False)
    return (
        "<!doctype html>\n"
        "<html lang=\"en\">\n"
        "<head>\n"
        "<meta charset=\"utf-8\">\n"
        "<title>%s has moved</title>\n"
        "<link rel=\"canonical\" href=\"%s\">\n"
        "<meta http-equiv=\"refresh\" content=\"0; url=%s\">\n"
        "<meta name=\"robots\" content=\"noindex\">\n"
        "</head>\n"
        "<body>\n"
        "<p>%s moved to <a href=\"%s\">%s</a>.</p>\n"
        "</body>\n"
        "</html>\n" % (name, url, url, name, url, url)).encode("utf-8")


_STUB_TITLE = re.compile(rb"<title>(.+?) has moved</title>")


def stub_title(body):
    """The removed page's published name, read back from its stub; None when it names none."""
    m = _STUB_TITLE.search(body)
    title = html.unescape(m.group(1).decode("utf-8")).strip() if m else ""
    return title or None


def parse_ledger(text):
    return [_norm_slug(l.strip()) for l in text.splitlines()
            if l.strip() and not l.strip().startswith("#")]


_CANON = re.compile(rb'<link rel="canonical" href="([^"]+)">')


def ledger_problems(site, ledger):
    """Every published slug still resolves; stubs are exact, in the ledger, and never shadow a page."""
    probs = []
    led = set(ledger)
    for slug in sorted(site.live):
        if slug not in led:
            probs.append("new page %s is not in %s — append the line: %s"
                         % (site.live[slug], LEDGER, slug))
    for slug in sorted(led):
        if slug not in site.live and slug not in site.stubs:
            probs.append("published URL %s has no page and no redirect — commit docs/%sindex.html "
                         "with the bytes of redirect_html(<the page that absorbed it>, <its published title>)"
                         % (slug, "" if slug == "/" else slug))
    for slug, rel in sorted(site.stubs.items()):
        if slug not in led:
            probs.append("stub %s is not in %s — append the line: %s" % (rel, LEDGER, slug))
        if slug in site.live:
            probs.append("stub %s shadows the live page %s" % (rel, site.live[slug]))
        body = _read(site.root, rel)
        m = _CANON.search(body)
        target = None
        if m and m.group(1).decode("utf-8").startswith(site.base):
            target = _norm_slug(m.group(1).decode("utf-8")[len(site.base):])
        if target is None or target not in site.live:
            probs.append("stub %s redirects to %r, which is not a live page"
                         % (rel, m.group(1) if m else None))
            continue
        title = stub_title(body)
        if title is None:
            probs.append("stub %s names no title: its <title> must be '<the published name> has "
                         "moved', which is how (e) knows what no shipped text may still call it"
                         % rel)
            continue
        want = redirect_html(site.base, target, title)
        if body != want:
            probs.append("stub %s is not the renderer's output; its bytes must be exactly:\n%s"
                         % (rel, want.decode("utf-8")))
    return probs


# ---- (e) nothing shipped still names a removed page ----------------------------------------------

#: Dated records of what changed. They name removed pages BY DESIGN (that is what a changelog is),
#: so (e) does not grade them. An entry that is no longer a tracked file is red (a stale exemption).
HISTORY = ("CHANGELOG.md", "RELEASE_NOTES.md")

#: The kinds (e) grades. Each must grade > 0 on the live tree (anti-vacuity).
REMOVED_KINDS = ("path", "url", "name")

_MD_TOKEN = re.compile(r"(?<![\w./-])([\w./-]*[\w-]\.md)(?![\w])")
_A_TAG = re.compile(r"""<a\b[^>]*?\bhref\s*=\s*["']([^"']+)["'][^>]*>(.*?)</a>""", re.S | re.I)
_LINK_WITH_TEXT = re.compile(r"\[((?:[^\[\]]|\[[^\]]*\])+)\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_HEADING = re.compile(r"^#{1,6}[ \t]+(.+?)[ \t#]*$", re.M)
_ATTR_ID = re.compile(r"\{[^}]*#([\w-]+)[^}]*\}\s*$")


def _blank_code_blocks(md):
    """Code blanked, length and line numbers kept, so a link written inside code is not a link.
    Inline code becomes `x`s, not spaces: a label may itself be code (`[`x`](y)`), and its words
    are read back from the original text by span."""
    md = _FENCE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), md)
    return _INLINE.sub(lambda m: re.sub(r"[^\n]", "x", m.group(0)), md)


def removed_pages(site):
    """{slug: published title} — derived from the redirect stubs, never typed."""
    return dict((slug, stub_title(_read(site.root, rel))) for slug, rel in site.stubs.items())


def _words(s):
    return " ".join(re.findall(r"[a-z0-9]+", s.lower()))


def _carries(text, title):
    """Does `text` carry the name `title` (a whole-word sequence, case and punctuation ignored)?"""
    t = _words(title)
    return bool(t) and (" %s " % t) in (" %s " % _words(text))


def heading_slug(text):
    """Python-Markdown's default toc slugify (what mkdocs' `toc` extension uses for anchors)."""
    v = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    v = re.sub(r"[^\w\s-]", "", v).strip().lower()
    return re.sub(r"[-\s]+", "-", v)


def headings(md):
    """[(anchor, text)] for every ATX heading outside fenced code; `{#id}` overrides the anchor."""
    out = []
    for m in _HEADING.finditer(_FENCE.sub("", md)):
        raw = m.group(1)
        attr = _ATTR_ID.search(raw)
        text = _ATTR_ID.sub("", raw).replace("`", "").strip()
        out.append((attr.group(1) if attr else heading_slug(text), text))
    return out


def _removed_slug(rel, removed):
    """The removed slug a repo-relative path names, else None (`docs/x.md`, `docs/x/`, ...)."""
    if not rel.startswith("docs/"):
        return None
    p = rel[len("docs/"):].rstrip("/")
    for tail in ("/index.html", "/index.md", ".md"):
        if p.endswith(tail):
            p = p[:-len(tail)]
            break
    slug = _norm_slug(p)
    return slug if slug in removed else None


def _link_destination(site, src, target):
    """Where a link lands: (page or file path, name-bearing basename, fragment) — page is None when
    it is not a live corpus page."""
    frag = target.split("#", 1)[1] if "#" in target else ""
    path = target.split("#")[0].split("?")[0]
    m = _URL.match(path)
    if m or src.startswith("overrides/"):
        sp = _norm_slug(m.group(1) if m else path)
        return site.live.get(sp), posixpath.basename(sp.rstrip("/")), frag
    if _external(path):
        return None, posixpath.basename(path.rstrip("/")), frag
    rel = posixpath.normpath(posixpath.join(posixpath.dirname(src), path)) if path else src
    page = rel if rel in site.corpus else site.live.get(_norm_slug(rel[len("docs/"):])) \
        if rel.startswith("docs/") else None
    return page, posixpath.basename(rel.rstrip("/")), frag


def removed_page_references(site):
    """[(source, line, kind, removed slug, evidence)] and {kind: graded count}."""
    removed = removed_pages(site)
    hits, counts = [], dict((k, 0) for k in REMOVED_KINDS)
    bare = [(s, re.compile(r"(?<![\w-])%s(?![\w-])" % re.escape(s.strip("/"))))
            for s in removed if "/" in s.strip("/")]
    head_cache = {}

    def heads(page):
        if page not in head_cache:
            head_cache[page] = headings(_text(site.root, page) or "")
        return head_cache[page]

    def hit(src, text, pos, kind, slug, evidence):
        hits.append((src, text.count("\n", 0, pos) + 1, kind, slug, evidence))

    stubs = set(site.stubs.values())
    for src in site.sources():
        if src in stubs or src in HISTORY:
            continue
        text = _text(site.root, src)
        if text is None:
            continue
        base = posixpath.dirname(src)
        # the old PATH: a .md token, then a directory-qualified slug
        for m in _MD_TOKEN.finditer(text):
            counts["path"] += 1
            tok = m.group(1)
            for rel in (posixpath.normpath(posixpath.join(base, tok)), posixpath.normpath(tok)):
                slug = _removed_slug(rel, removed)
                if slug:
                    hit(src, text, m.start(), "path", slug, tok)
                    break
        for slug, rx in bare:
            for m in rx.finditer(text):
                hit(src, text, m.start(), "path", slug, m.group(0))
        # the old URL
        for m in _URL.finditer(text):
            counts["url"] += 1
            slug = _norm_slug(m.group(1).split("#")[0].split("?")[0].rstrip(".,;:)"))
            if slug in removed:
                hit(src, text, m.start(), "url", slug, m.group(0))
        # links: where they land (old path) and what they call it (old name)
        if src.endswith(".md") or src == "llms.txt":
            # Fenced code is blanked (length kept, so the spans index `text`); a label's own inline
            # code is read back from `text`, so "[`x`](y)" still has the label x.
            links = [(m.start(), text[m.start(1):m.end(1)], m.group(2))
                     for m in _LINK_WITH_TEXT.finditer(_blank_code_blocks(text))]
        elif src.endswith(".html"):
            links = [(m.start(), re.sub(r"<[^>]+>", "", m.group(2)), m.group(1))
                     for m in _A_TAG.finditer(text)]
        else:
            links = []
        for pos, label, target in links:
            if src.endswith(".html") and not _external(target) and not target.startswith("#"):
                slug = _norm_slug(target.split("#")[0].split("?")[0])
                if slug in removed:
                    hit(src, text, pos, "path", slug, target)
            elif not _external(target) and not target.startswith("#"):
                rel = posixpath.normpath(posixpath.join(base, target.split("#")[0].split("?")[0]))
                slug = _removed_slug(rel, removed)
                if slug and not _MD_TOKEN.search(target):
                    hit(src, text, pos, "path", slug, target)
            counts["name"] += 1
            for slug, title in sorted(removed.items()):
                if not title or not _carries(label, title):
                    continue
                page, basename, frag = _link_destination(site, src, target)
                named = _carries(basename.rsplit(".", 1)[0].replace("-", " "), title)
                if page and not named:
                    hs = heads(page)
                    if frag:
                        hs = [h for h in hs if h[0] == frag]
                    named = any(_carries(h[1], title) for h in hs)
                if not named:
                    hit(src, text, pos, "name", slug, "[%s](%s)" % (label.strip(), target))
    return sorted(set(hits)), counts


def history_problems(site):
    return [h for h in HISTORY if h not in site.tracked]


# =================================================================================================
# LIVE: the real tree
# =================================================================================================

def _live_site(internal=()):
    return Site(ROOT, _LIVE_TRACKED, internal)


@unittest.skipIf(_NOT_A_CHECKOUT, _NOT_A_CHECKOUT or "")
class TheShippedPagesAreOneSet(unittest.TestCase):
    """(a), (c), (d) on the real tree — none of them reads an internal file."""

    def test_T1_every_page_is_in_the_nav_once_and_every_nav_entry_is_a_page(self):
        site = _live_site()
        self.assertGreater(len(site.corpus), 0, "empty corpus on a checkout grades nothing")
        self.assertGreater(len(site.nav), 0, "empty nav on a checkout grades nothing")
        orphans, dangling, repeated = nav_problems(site)
        self.assertEqual(orphans, [], "pages missing from mkdocs.yml nav: %s" % orphans)
        self.assertEqual(dangling, [], "nav entries naming no page: %s" % dangling)
        self.assertEqual(repeated, [], "pages in the nav more than once: %s" % repeated)

    def test_T7_no_two_pages_share_a_name_outside_the_allowlist(self):
        site = _live_site()
        self.assertGreater(len(site.corpus), 1)
        unallowed, stale = name_problems(site.corpus, NAME_ALLOW)
        self.assertEqual(unallowed, [], "pages whose NAMES collide (merge one, or allowlist the "
                                        "pair in NAME_ALLOW with a reason): %s" % unallowed)
        self.assertEqual(stale, [], "NAME_ALLOW entries whose pair no longer collides: %s" % stale)

    def test_T9_every_published_url_still_resolves(self):
        site = _live_site()
        text = _text(ROOT, LEDGER)
        self.assertIsNotNone(text, "%s is missing: the ledger is the only record of what was "
                                   "published" % LEDGER)
        ledger = parse_ledger(text)
        self.assertGreater(len(ledger), 0, "an empty ledger grades nothing")
        self.assertGreater(len(site.live), 0)
        self.assertEqual(ledger_problems(site, ledger), [])


def _assert_no_dead_references(case, site):
    dead, counts = reference_problems(site, [t.slug for t in product_docs.TOPICS])
    for kind in KINDS:
        case.assertGreater(counts[kind], 0, "reference kind %r graded nothing" % kind)
    case.assertEqual(dead, [], "dead references (source, kind, target):\n%s"
                     % "\n".join("  %s\t%s\t%s" % d for d in dead))


def _assert_no_removed_page_named(case, site):
    removed = removed_pages(site)
    case.assertGreater(len(removed), 0, "no redirect stub: (e) has no removed page to grade")
    case.assertEqual([s for s, t in sorted(removed.items()) if not t], [],
                     "stubs naming no title: (e) cannot grade their old name")
    case.assertEqual(history_problems(site), [], "HISTORY entries that are no longer tracked files")
    hits, counts = removed_page_references(site)
    for kind in REMOVED_KINDS:
        case.assertGreater(counts[kind], 0, "removed-page kind %r graded nothing" % kind)
    case.assertEqual(hits, [], "shipped text still names a removed page — point it at the page "
                               "that absorbed it (the stub's target) and call it by that page's "
                               "name (source, line, kind, removed slug, evidence):\n%s"
                     % "\n".join("  %s:%d\t%s\t%s\t%s" % h for h in hits))


@unittest.skipIf(_NOT_A_CHECKOUT, _NOT_A_CHECKOUT or "")
class NoDeadReferenceOnTheMirror(unittest.TestCase):
    """(b) and (e) on the public mirror, where the tracked set already is the shipped set."""

    def _mirror_site(self):
        tree = isub.tree_state(ROOT)
        self.assertTrue(tree.coherent, tree.render())
        if tree.kind == isub.TREE_DEV:
            # The dev checkout is graded by the decorated class below, which subtracts what the
            # sync never ships; it must exist here, or (b)/(e) are graded nowhere.
            self.assertTrue(os.path.exists(SYNC_SH), tree.render())
            return None
        return _live_site(boundary_excludes(tree.kind, None))

    def test_T5_mirror_no_dead_reference(self):
        site = self._mirror_site()
        if site is not None:
            _assert_no_dead_references(self, site)

    def test_T13_mirror_nothing_shipped_names_a_removed_page(self):
        site = self._mirror_site()
        if site is not None:
            _assert_no_removed_page_named(self, site)


@unittest.skipIf(_NOT_A_CHECKOUT, _NOT_A_CHECKOUT or "")
@unittest.skipUnless(os.path.exists(SYNC_SH),
                     "scripts/sync-public.sh is dev-only, excluded from the public mirror")
class NoDeadReferenceOnTheDevTree(unittest.TestCase):
    """(b) and (e) on the dev checkout: the internal trees never ship, so they are subtracted,
    not graded."""

    def _dev_site(self):
        with open(SYNC_SH, encoding="utf-8") as fh:
            script = fh.read()
        excludes = boundary_excludes(isub.tree_state(ROOT).kind, script)
        self.assertGreater(len(excludes), 0)
        return _live_site(excludes)

    def test_T5_dev_no_dead_reference(self):
        _assert_no_dead_references(self, self._dev_site())

    def test_T13_dev_nothing_shipped_names_a_removed_page(self):
        _assert_no_removed_page_named(self, self._dev_site())


# =================================================================================================
# PLANTED: each mechanism reds on the defect it exists for
# =================================================================================================

MKDOCS = (
    "site_name: t\n"
    "site_url: https://mokata.ai/\n"
    "exclude_docs: |\n"
    "  secret/\n"
    "  # a comment line is not a pattern\n"
    "  assets/brand/BRAND.md\n"
    "\n"
    "nav:\n"
    "  - Home: index.md\n"
    "  - Guide: guide.md\n"
    "  - How-to:\n"
    "      - \"Fix: a thing\": how-to/fix.md\n")

BASE_FILES = {
    "mkdocs.yml": MKDOCS,
    "README.md": "# r\n[guide](docs/guide.md)\nhttps://mokata.ai/guide/\n",
    "llms.txt": "see [home](docs/index.md)\n",
    "docs/index.md": "# home\n[fix](how-to/fix.md) ![img](assets/a.png)\n```\n[not a link](nope.md)\n```\n",
    "docs/guide.md": "# guide\n[home](index.md#top)\n",
    "docs/how-to/fix.md": "# fix\n[guide](../guide.md)\n",
    "docs/assets/a.png": "png",
    "docs/assets/brand/BRAND.md": "# brand, excluded\n",
    "docs/secret/notes.md": "# excluded by exclude_docs\n",
    "overrides/home.html": '<a href="guide/">g</a><a href="{{ config.repo_url }}">r</a>'
                           '<a href="how-to/fix/#x">f</a>',
    "src/pkg/m.py": 'DOC = "docs/guide.md"\n',
}
TOPICS = ["index", "guide", "how-to/fix"]


class _Fixture(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="c0docs-")
        self.addCleanup(shutil.rmtree, self.root, True)

    def site(self, files=None, drop=(), internal=()):
        merged = dict(BASE_FILES)
        merged.update(files or {})
        for k in drop:
            merged.pop(k, None)
        for rel, body in merged.items():
            path = os.path.join(self.root, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(body if isinstance(body, bytes) else body.encode("utf-8"))
        return Site(self.root, sorted(merged), internal)


class TheNavIsTheCorpus(_Fixture):
    def test_the_fixture_is_clean(self):
        site = self.site()
        self.assertEqual(len(site.corpus), 3)
        self.assertEqual(nav_problems(site), ([], [], []))

    def test_T2_an_orphan_page_is_named(self):
        site = self.site({"docs/lost.md": "# lost\n"})
        self.assertEqual(nav_problems(site)[0], ["docs/lost.md"])

    def test_T3_a_dangling_nav_entry_is_named(self):
        site = self.site(drop=["docs/how-to/fix.md"])
        self.assertEqual(nav_problems(site)[1], ["docs/how-to/fix.md"])

    def test_a_repeated_nav_entry_is_named(self):
        site = self.site({"mkdocs.yml": MKDOCS + "  - Again: guide.md\n"})
        self.assertEqual(nav_problems(site)[2], ["docs/guide.md"])

    def test_T4_exclude_docs_is_honoured_and_the_comment_is_not_a_pattern(self):
        self.assertEqual(exclude_docs(MKDOCS), ("secret/", "assets/brand/BRAND.md"))
        site = self.site()
        self.assertNotIn("docs/assets/brand/BRAND.md", site.corpus)
        self.assertNotIn("docs/secret/notes.md", site.corpus)

    def test_T4_an_anchored_pattern_excludes_only_its_own_path(self):
        site = self.site({"docs/other/assets/brand/BRAND.md": "# not excluded\n"})
        self.assertIn("docs/other/assets/brand/BRAND.md", site.corpus)


class NoDeadReference(_Fixture):
    def _dead(self, site, topics=TOPICS):
        return reference_problems(site, topics)

    def test_the_fixture_grades_every_kind_and_finds_nothing(self):
        dead, counts = self._dead(self.site())
        self.assertEqual(dead, [])
        for kind in KINDS:
            self.assertGreater(counts[kind], 0, kind)

    def test_T6_a_dead_relative_link_reds(self):
        dead, _ = self._dead(self.site({"docs/guide.md": "[x](gone.md)\n"}))
        self.assertIn(("docs/guide.md", "link", "gone.md"), dead)

    def test_T6_a_dead_reference_style_link_reds(self):
        dead, _ = self._dead(self.site({"docs/guide.md": "[x][r]\n\n[r]: ../gone.md\n"}))
        self.assertIn(("docs/guide.md", "link", "../gone.md"), dead)

    def test_T6_a_site_page_linking_out_of_docs_reds_though_the_file_is_tracked(self):
        dead, _ = self._dead(self.site({"docs/guide.md": "[r](../README.md)\n"}))
        self.assertIn(("docs/guide.md", "link", "../README.md"), dead)

    def test_T6_a_link_out_of_the_repo_reds(self):
        dead, _ = self._dead(self.site({"README.md": "[x](../outside.md)\n"}))
        self.assertIn(("README.md", "link", "../outside.md"), dead)

    def test_T6_a_dead_href_in_an_override_reds(self):
        dead, _ = self._dead(self.site({"overrides/home.html": '<a href="quickstart/">q</a>'}))
        self.assertIn(("overrides/home.html", "href", "quickstart/"), dead)

    def test_T6_a_dead_site_url_reds_with_or_without_scheme_or_slash(self):
        for url in ("https://mokata.ai/gone/", "https://mokata.ai/gone", "mokata.ai/gone/#a",
                    "https://mokata.ai/assets/gone.pdf"):
            with self.subTest(url=url):
                dead, _ = self._dead(self.site({"src/pkg/u.py": "U = '%s'\n" % url}))
                self.assertEqual([d[1] for d in dead], ["url"], dead)

    def test_a_live_url_with_an_anchor_or_trailing_period_passes(self):
        dead, _ = self._dead(self.site({"llms.txt": "https://mokata.ai/guide/#a.\nhttps://mokata.ai/\n"}))
        self.assertEqual(dead, [])

    def test_T6_a_stale_docs_literal_in_shipped_python_reds(self):
        dead, _ = self._dead(self.site({"src/pkg/m.py": 'DOC = "docs/gone.md"\n'}))
        self.assertIn(("src/pkg/m.py", "doc-literal", "docs/gone.md"), dead)

    def test_T6_a_bad_topic_reds(self):
        dead, _ = self._dead(self.site(), TOPICS + ["changelog"])
        self.assertIn(("product_docs.TOPICS", "topic", "changelog"), dead)

    def test_a_topic_at_a_stub_is_still_red(self):
        stub = {"docs/changelog/index.html": redirect_html("https://mokata.ai/", "guide/", "Old Page")}
        dead, _ = self._dead(self.site(stub), TOPICS + ["changelog"])
        self.assertIn(("product_docs.TOPICS", "topic", "changelog"), dead)

    def test_a_url_to_a_redirect_stub_resolves(self):
        stub = {"docs/old/index.html": redirect_html("https://mokata.ai/", "guide/", "Old Page"),
                "CHANGELOG.md": "https://mokata.ai/old/\n"}
        dead, _ = self._dead(self.site(stub))
        self.assertEqual(dead, [])

    def test_tests_are_not_sources(self):
        dead, _ = self._dead(self.site({"tests/t.py": "U = 'https://mokata.ai/gone/'\n"}))
        self.assertEqual(dead, [])


class TheBoundary(_Fixture):
    """T11: the dev tree never grades what the sync never ships; the mirror grades the rest."""

    SCRIPT = "rsync -a --exclude='internal/' --exclude='NOTES.md' src/ dst/\n"
    INTERNAL = {"internal/plan.md": "https://mokata.ai/gone/\n",
                "NOTES.md": "https://mokata.ai/also-gone/\n"}

    def test_T11_dev_tree_subtracts_the_sync_excludes(self):
        excludes = boundary_excludes(isub.TREE_DEV, self.SCRIPT)
        self.assertEqual(excludes, frozenset(["internal", "NOTES.md"]))
        dead, _ = reference_problems(self.site(self.INTERNAL, internal=excludes), TOPICS)
        self.assertEqual(dead, [])

    def test_T11_without_the_subtraction_the_internal_file_is_graded(self):
        dead, _ = reference_problems(self.site(self.INTERNAL), TOPICS)
        self.assertEqual(sorted(d[0] for d in dead), ["NOTES.md", "internal/plan.md"])

    def test_T11_a_shipped_page_linking_into_an_internal_file_reds_on_dev(self):
        excludes = boundary_excludes(isub.TREE_DEV, self.SCRIPT)
        files = dict(self.INTERNAL, **{"docs/guide.md": "[p](../internal/plan.md)\n"})
        dead, _ = reference_problems(self.site(files, internal=excludes), TOPICS)
        self.assertIn(("docs/guide.md", "link", "../internal/plan.md"), dead)

    def test_T11_mirror_shape_grades_the_rest(self):
        self.assertEqual(boundary_excludes(isub.TREE_MIRROR, None), frozenset())
        dead, _ = reference_problems(self.site({"README.md": "https://mokata.ai/gone/\n"}), TOPICS)
        self.assertEqual([d[0] for d in dead], ["README.md"])

    def test_T11_incoherent_is_red(self):
        with self.assertRaises(AssertionError):
            boundary_excludes(isub.TREE_INCOHERENT, self.SCRIPT)

    def test_T11_a_dev_tree_with_no_script_is_red(self):
        with self.assertRaises(AssertionError):
            boundary_excludes(isub.TREE_DEV, None)


class NoSharedName(unittest.TestCase):
    def test_T8_profiles_and_configure_a_profile_collide(self):
        unallowed, _ = name_problems(["docs/profiles.md", "docs/how-to/configure-a-profile.md"], {})
        self.assertEqual(unallowed, [("docs/how-to/configure-a-profile.md", "docs/profiles.md")])

    def test_T8_an_allowlisted_pair_passes(self):
        pages = ["docs/how-to/write-a-skill.md", "docs/reference/skills.md"]
        allow = {frozenset(pages): "reason"}
        self.assertEqual(name_problems(pages, allow), ([], []))

    def test_T8_a_stale_allowlist_entry_reds(self):
        allow = {frozenset(("docs/a.md", "docs/b.md")): "reason"}
        self.assertEqual(name_problems(["docs/a.md", "docs/b.md"], allow)[1],
                         [("docs/a.md", "docs/b.md")])

    def test_index_pages_never_collide(self):
        self.assertEqual(name_collisions(["docs/index.md", "docs/how-it-works/index.md"]), set())

    def test_unrelated_names_do_not_collide(self):
        self.assertEqual(name_collisions(["docs/how-to/team-setup.md", "docs/how-to/team-audit.md"]),
                         set())


class TheLedgerAndTheStubs(_Fixture):
    LEDGER_TEXT = "# published\n/\nguide/\nhow-to/fix/\nold/\n"
    STUB = {"docs/old/index.html": redirect_html("https://mokata.ai/", "guide/", "Old Page")}

    def _probs(self, files=None, drop=(), ledger=LEDGER_TEXT):
        merged = dict(self.STUB)
        merged.update(files or {})
        return ledger_problems(self.site(merged, drop), parse_ledger(ledger))

    def test_the_fixture_is_clean(self):
        self.assertEqual(self._probs(), [])

    def test_T9_a_page_deleted_with_no_stub_reds(self):
        probs = self._probs(drop=["docs/old/index.html"])
        self.assertTrue(any("old/ has no page and no redirect" in p for p in probs), probs)

    def test_T9_a_new_page_not_in_the_ledger_reds_with_the_line_to_append(self):
        probs = self._probs({"docs/new.md": "# new\n"})
        self.assertTrue(any("append the line: new/" in p for p in probs), probs)

    def test_T9_a_stub_at_a_live_slug_reds(self):
        probs = self._probs(
            {"docs/guide/index.html": redirect_html("https://mokata.ai/", "/", "Old Page")})
        self.assertTrue(any("shadows the live page" in p for p in probs), probs)

    def test_T9_stub_bytes_wrong_reds_and_prints_the_bytes(self):
        bad = redirect_html("https://mokata.ai/", "guide/", "Old Page").replace(b"noindex", b"index")
        probs = self._probs({"docs/old/index.html": bad})
        self.assertTrue(any("bytes must be exactly" in p and "moved to" in p for p in probs), probs)

    def test_T9_a_stub_targeting_a_dead_page_reds(self):
        probs = self._probs(
            {"docs/old/index.html": redirect_html("https://mokata.ai/", "gone/", "Old Page")})
        self.assertTrue(any("not a live page" in p for p in probs), probs)

    def test_T9_a_stub_not_in_the_ledger_reds(self):
        probs = self._probs(
            {"docs/older/index.html": redirect_html("https://mokata.ai/", "/", "Old Page")})
        self.assertTrue(any("docs/older/index.html is not in" in p for p in probs), probs)

    def test_the_renderer_is_deterministic_and_names_its_target(self):
        a = redirect_html("https://mokata.ai/", "how-to/x/", "X & Y")
        self.assertEqual(a, redirect_html("https://mokata.ai/", "how-to/x/", "X & Y"))
        self.assertIn(b'href="https://mokata.ai/how-to/x/"', a)
        self.assertIn(b'url=https://mokata.ai/how-to/x/"', a)
        self.assertIn(b"<title>X &amp; Y has moved</title>", a)
        self.assertEqual(stub_title(a), "X & Y")

    def test_T9_a_stub_naming_no_title_reds(self):
        bare = redirect_html("https://mokata.ai/", "guide/", "Old Page").replace(
            b"<title>Old Page has moved</title>", b"<title>Redirecting...</title>")
        probs = self._probs({"docs/old/index.html": bare})
        self.assertTrue(any("names no title" in p for p in probs), probs)


class NothingNamesARemovedPage(_Fixture):
    """T13 (e): the removed set comes from the stubs; each kind of hit reds; what is not graded
    is not graded."""

    OLD = {"docs/old/index.html": redirect_html("https://mokata.ai/", "guide/", "The Old Guide")}

    def _hits(self, files=None):
        merged = dict(self.OLD)
        merged.update(files or {})
        return removed_page_references(self.site(merged))

    def _kinds(self, files):
        return [(h[0], h[2], h[3]) for h in self._hits(files)[0]]

    def test_the_removed_set_is_derived_from_the_stubs(self):
        self.assertEqual(removed_pages(self.site(self.OLD)), {"old/": "The Old Guide"})
        self.assertEqual(removed_pages(self.site()), {})

    def test_the_fixture_grades_every_kind_and_finds_nothing(self):
        hits, counts = self._hits()
        self.assertEqual(hits, [])
        for kind in REMOVED_KINDS:
            self.assertGreater(counts[kind], 0, kind)

    def test_T13_a_relinked_label_that_still_names_the_removed_page_reds(self):
        # The M1 shape: the link was re-pointed at a live page and kept the old page's name.
        hits, _ = self._hits({"docs/guide.md": "# guide\n\n- Go deeper: [the old guide](index.md)"
                                               " is a feature-by-feature tour.\n"})
        self.assertEqual([(h[0], h[1], h[2], h[3]) for h in hits],
                         [("docs/guide.md", 3, "name", "old/")])

    def test_T13_a_label_landing_on_a_heading_of_that_name_passes(self):
        files = {"docs/guide.md": "# guide\n\n## The old guide\n",
                 "docs/index.md": "# home\n[the old guide](guide.md#the-old-guide)\n"
                                  "[again](guide.md)\n[The Old Guide](guide.md)\n"}
        self.assertEqual(self._kinds(files), [])

    def test_T13_a_label_whose_fragment_lands_on_another_heading_reds(self):
        files = {"docs/guide.md": "# guide\n\n## The old guide\n\n## Other\n",
                 "docs/index.md": "# home\n[The Old Guide](guide.md#other)\n"}
        self.assertEqual(self._kinds(files), [("docs/index.md", "name", "old/")])

    def test_T13_a_label_landing_on_a_file_of_that_name_passes(self):
        stub = {"docs/changelog/index.html":
                redirect_html("https://mokata.ai/", "guide/", "Changelog")}
        files = dict(stub, **{"CHANGELOG.md": "# Changelog\n",
                              "README.md": "[`CHANGELOG.md`](CHANGELOG.md) and [changelog]"
                                           "(https://github.com/o/r/blob/main/CHANGELOG.md#x)\n"})
        self.assertEqual(self._kinds(files), [])
        files["README.md"] = "[changelog](docs/guide.md)\n"
        self.assertEqual(self._kinds(files), [("README.md", "name", "changelog/")])

    def test_T13_a_label_in_an_override_reds(self):
        hits = self._kinds({"overrides/home.html": '<a href="guide/">The <b>Old</b> Guide</a>'})
        self.assertEqual(hits, [("overrides/home.html", "name", "old/")])

    def test_T13_the_old_url_reds_though_its_stub_resolves_it(self):
        files = {"src/pkg/u.py": "U = 'https://mokata.ai/old/'\n"}
        self.assertEqual(reference_problems(self.site(dict(self.OLD, **files)), TOPICS)[0], [])
        self.assertEqual(self._kinds(files), [("src/pkg/u.py", "url", "old/")])

    def test_T13_the_old_path_reds_in_a_template_a_link_and_an_href(self):
        cases = [
            ("src/pkg/skills/x/SKILL.md", "see docs/old.md for more\n"),
            ("docs/how-to/fix.md", "# fix\n[old](../old/)\n"),
            ("docs/how-to/fix.md", "# fix\n[old](../old.md)\n"),
            ("overrides/home.html", '<a href="old/">o</a>'),
        ]
        for rel, body in cases:
            with self.subTest(rel=rel, body=body):
                self.assertEqual([(h[0], h[2]) for h in self._hits({rel: body})[0]],
                                 [(rel, "path")])

    def test_T13_a_directory_qualified_slug_reds_without_a_suffix(self):
        stub = {"docs/how-to/older/index.html":
                redirect_html("https://mokata.ai/", "guide/", "Older")}
        files = dict(stub, **{"src/pkg/t.py": "TOPIC = 'how-to/older'\n",
                              "src/pkg/u.py": "OK = 'how-to/older-but-live'\n"})
        self.assertEqual(self._kinds(files), [("src/pkg/t.py", "path", "how-to/older/")])

    def test_T13_history_records_are_not_graded_and_a_stale_entry_reds(self):
        files = {h: "https://mokata.ai/old/ and [The Old Guide](docs/old.md)\n" for h in HISTORY}
        self.assertEqual(self._kinds(files), [])
        site = self.site(dict(self.OLD, **files))
        self.assertEqual(history_problems(site), [])
        self.assertEqual(history_problems(self.site(dict(self.OLD))), list(HISTORY))

    def test_unlinked_prose_and_code_blocks_are_not_graded_by_name(self):
        files = {"docs/guide.md": "# guide\nThe old guide was long.\n"
                                  "```\n[The Old Guide](index.md)\n```\n"
                                  "A last line `[The Old\nGuide](…)` is the format.\n"}
        self.assertEqual(self._kinds(files), [])


class AntiVacuity(_Fixture):
    """T10: an empty corpus or nav on a checkout is red; a non-checkout skips with its reason."""

    def test_T10_empty_corpus_reds(self):
        site = self.site(drop=["docs/index.md", "docs/guide.md", "docs/how-to/fix.md"])
        self.assertEqual(site.corpus, [])
        orphans, dangling, _ = nav_problems(site)
        self.assertEqual(len(dangling), 3, "an empty corpus must not read as a clean nav")

    def test_T10_empty_nav_reds_every_page_as_an_orphan(self):
        site = self.site({"mkdocs.yml": MKDOCS.split("nav:")[0]})
        self.assertEqual(site.nav, [])
        self.assertEqual(len(nav_problems(site)[0]), 3)

    def test_T10_the_live_cells_refuse_an_empty_corpus(self):
        from unittest import mock
        for name in ("test_T1_every_page_is_in_the_nav_once_and_every_nav_entry_is_a_page",
                     "test_T7_no_two_pages_share_a_name_outside_the_allowlist",
                     "test_T9_every_published_url_still_resolves"):
            with self.subTest(cell=name), mock.patch(__name__ + "._LIVE_TRACKED", []):
                result = unittest.TestResult()
                TheShippedPagesAreOneSet(name).run(result)
                self.assertEqual(len(result.failures) + len(result.errors), 1,
                                 "an empty corpus must RED, never pass")

    def test_T10_not_a_checkout_raises_and_says_why(self):
        with self.assertRaises(NotACheckout) as ctx:
            _tracked(self.root)
        self.assertIn(self.root, str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
