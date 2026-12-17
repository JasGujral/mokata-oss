"""The internal docs have ONE home each, and the tree is graded against the one declaration (0.0.31 C0-internal).

THE RULE. `INDEX.md` (in the internal docs directory) is the one declaration of what that directory holds. The tree
is DERIVED against it, and this file reds on any disagreement. Five controls:

  1. LIVING SET. The top-level `*.md` files are exactly (the rows of INDEX "The nine living docs") plus (the rows
     of INDEX "In force, not living"). Both sets are PARSED from INDEX; this file types no doc name. The living
     table has exactly `LIVING_LIMIT` rows. Each in-force row carries an archive event; an event of the form
     "0.0.N cut" reds once tag `v0.0.N` exists and the file is still at the top level.
  2. RELEASED HANDOFF. The entries of `handoff/` are `STATUS.md`, `kit/` and `NNNN-*` where NNNN is not a released
     minor. Released = the tags matching `^v0\\.0\\.(\\d+)$`, read through the hermetic git door. No tags or a shallow
     clone is `UNGRADABLE` and red, never green, and never a fallback to what doc 02 says.
  3. BATON. `STATUS.md` holds one `## Current` and one `<!-- baton-` marker. Graded on a planted text only: the
     real file is the coordinator's, and the cell that reads it lands in the cut commit (D13).
  4. CITATIONS AND ONE HOME. Every `handoff/...` or `archive/...` path cited in the nine and the in-force docs
     exists (a glob is not a path); doc 84 holds no heading `Filed <date>` and no row the D14 predicate would move
     to the archive; doc 02 holds at most one RELEASED close-out and no IN FLIGHT or BUILT entry of a tagged release.
  5. ANTI-VACUITY. Every grader that found nothing to grade says `UNGRADABLE`, red: living rows parsed, doc 84
     rows with a Status cell, citations extracted, doc 02 close-outs, handoff entries listed, tags read.

THE RED WINDOW IS INTENDED. From tag `v0.0.N` until the close-out commit, control 2 (and control 1 for a row whose
event is that cut) reds the dev tree. The close-out step (`scripts/release.sh` prints it, doc 41 states it) is what
ends it, in the same commit as the doc 02 record.

THE TREE IS READ THROUGH ONE DOOR: `_tracked_paths`, M0's `_support.iter_files` over the index (never a directory walk), so a stray
untracked file cannot make the tree look different on one machine. The coordinator swaps that one helper for M0's door
at the rebase. The graders themselves are pure: they take a `Tree` (paths and a reader), the tags and the floor keys.

THE D14 PREDICATE (doc 84 rows that belong in the archive) is the one in the decision log, stated here in code: a row
moves only when its own Status cell STARTS with a check mark or a closing word, holds no open word, and is not a floor
row that `check-tracker-tables.py` requires in doc 84. A bare green dot (a Low) never starts a closing cell.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import importlib.util
import os
import re
import subprocess
import unittest

import _support  # noqa: F401  (puts src/ on the path)

import _hermetic_git
import _internal_subject as isub


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, "docs", "build")
INDEX = os.path.join(ROOT, "docs", "build", "INDEX.md")
TRACKER_GATE = os.path.join(ROOT, "scripts", "check-tracker-tables.py")

#: The subject, repo-relative POSIX, for the mirror-aware guard (assembled, never typed as one literal).
SUBJECTS = ("/".join(("docs", "build", "INDEX.md")),)

#: The 2026-07-12 ruling: the living table holds exactly nine docs. Raising it is a visible diff here.
LIVING_LIMIT = 9

_LIVING_HEAD = "## The nine living docs"
_INFORCE_HEAD = "## In force, not living"
_TAG = re.compile(r"^v0\.0\.(\d+)$")
_ENTRY_NUM = re.compile(r"^(\d{4})-")
_EVENT_CUT = re.compile(r"0\.0\.(\d+)\s+cut")
_FILED = re.compile(r"^#{1,6}\s.*\bFiled \d{4}-\d{2}-\d{2}")
_CITE = re.compile(r"(?<![\w/.\-])(?:docs/build/)?((?:archive|handoff)/[A-Za-z0-9_.\-/]*)")
_GLOB_NEXT = "*<>{}[?"
_CLOSEOUT = re.compile(r"^## \d{4}-\d{2}-\d{2} · (0\.0\.\d+) · (.*)$")

# D14, verbatim from the ruling.
_SEP = re.compile(r"^\|(?:\s*:?-{1,}:?\s*\|)+$")
_CLOSE = re.compile(r"^(CLOSED|SHIPPED|FIXED|MERGED|DONE|RESOLVED|FOUND AND FIXED|RATIFIED)\b", re.I)
_OPEN_WORDS = re.compile(
    r"\b(owed|not fixed|still|open|partial(?:ly)?|remain\w*|pending|deferred|moved to|lands? with|"
    r"not (?:yet )?(?:built|done|wired)|follow-?up|except|unless)\b", re.I)
_PIPE = re.compile(r"(?<!\\)\|")

# D14 reads the WHOLE row, not the Status cell alone (fix round 1): a row archived while its Target cell still points
# at work (`->`, "awaits") or its Status cell says the work is not done is a lost backlog item unless an open doc 84
# row cites it as parent.
_RESIDUAL_TARGET = re.compile(r"->|\bawaits?\b", re.I)
_RESIDUAL_STATUS = re.compile(r"not fixed|still owed", re.I)
_ROW_ID = re.compile(r"[A-Z][A-Z0-9]*(?:[.\-][A-Z0-9]+){2,}")


# ---- the tree, read through one door ---------------------------------------------------------------

class Tree(object):
    """Repo-relative POSIX paths under the internal docs directory, and a reader. Nothing else."""

    def __init__(self, paths, reader):
        self._paths = tuple(sorted(paths))
        self._reader = reader

    def paths(self):
        return self._paths

    def read(self, rel):
        return self._reader(rel)

    def has(self, rel):
        rel = rel.rstrip("/")
        return rel in self._paths or any(p.startswith(rel + "/") for p in self._paths)


def _tracked_paths(root, build):
    """`build`'s files as the index holds them, through M0's door (`_support.iter_files`). Never a walk."""
    # TRACKED: SHIPS drops `docs/build/`, which is exactly what is graded here; the living set is what
    # is committed, so a stray untracked draft is not a living doc until it is `git add`ed.
    return [rel for rel, _ab in _support.iter_files(build, _support.TRACKED, repo=root)]


def real_tree():
    def reader(rel):
        with open(os.path.join(BUILD, *rel.split("/")), "r", encoding="utf-8") as fh:
            return fh.read()
    return Tree(_tracked_paths(ROOT, BUILD), reader)


def fake_tree(files):
    """A planted tree: `{rel: text}`."""
    return Tree(files.keys(), lambda rel: files[rel])


def real_tags():
    proc = subprocess.run(["git", "-C", ROOT, "tag", "--list"], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=_hermetic_git.git_env(), check=False)
    return proc.stdout.decode("utf-8").split() if proc.returncode == 0 else []


def real_shallow():
    proc = subprocess.run(["git", "-C", ROOT, "rev-parse", "--is-shallow-repository"],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_hermetic_git.git_env(),
                          check=False)
    return proc.stdout.decode("utf-8").strip() != "false"


def real_floor_keys():
    """The doc-84 keys of `FLOOR_ACCOUNTED`, read from the gate that owns them (never typed here)."""
    spec = importlib.util.spec_from_file_location("ctt_c0", TRACKER_GATE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    keys = [k for k in mod.FLOOR_ACCOUNTED if os.path.basename(k).startswith("84-")]
    return frozenset(i for k in keys for i in mod.FLOOR_ACCOUNTED[k])


# ---- the parsers ---------------------------------------------------------------------------------------

def _cells(line):
    return [c.strip() for c in _PIPE.split(line.strip())[1:-1]]


def _table_rows(text, head):
    """The data rows of the first table under the `## ` heading `head`: lists of cells (header and separator
    skipped). `None` if the heading is absent."""
    lines = text.split("\n")
    try:
        start = next(i for i, l in enumerate(lines) if l.strip() == head)
    except StopIteration:
        return None
    rows, seen_sep = [], False
    for l in lines[start + 1:]:
        if l.startswith("## "):
            break
        if not l.strip().startswith("|"):
            if rows or seen_sep:
                break
            continue
        if _SEP.match(l.strip()):
            seen_sep = True
            continue
        if seen_sep:
            rows.append(_cells(l))
    return rows


def _first_name(cell):
    m = re.match(r"^`([^`]+)`", cell)
    return m.group(1) if m else None


def parse_index(text):
    """`(living, inforce)`: `living` a list of names, `inforce` a list of (name, event). Either is `None` when its
    table could not be found."""
    living = _table_rows(text, _LIVING_HEAD)
    inforce = _table_rows(text, _INFORCE_HEAD)
    living_names = None if living is None else [n for n in (_first_name(r[0]) for r in living if r) if n]
    if inforce is None:
        inforce_rows = None
    else:
        inforce_rows = [(n, r[2] if len(r) > 2 else "") for r in inforce if r
                        for n in [_first_name(r[0])] if n]
    return living_names, inforce_rows


def released_minors(tags):
    return frozenset(int(m.group(1)) for m in (_TAG.match(t) for t in tags) if m)


def classify_doc84_rows(text, floor_keys):
    """`(rows_with_status, move, undecided, floor)` by the D14 predicate."""
    lines = text.split("\n")
    want = None
    with_status, move, undecided, floor = 0, [], [], []
    for i, l in enumerate(lines):
        s = l.strip()
        if not s.startswith("|"):
            want = None
            continue
        if _SEP.match(s):
            want = _cells(lines[i - 1])
            continue
        if want is None or "Status" not in want:
            continue
        cells = _cells(s)
        j = want.index("Status")
        st = re.sub(r"\*", "", cells[j] if j < len(cells) else "").strip()
        with_status += 1
        closing = st.startswith("✅") or bool(_CLOSE.match(re.sub(r"^[^\w]+", "", st)))
        if not closing:
            continue
        item = cells[0]
        rec = (i + 1, re.sub(r"\*|`", "", item)[:70])
        if any(k in item for k in floor_keys):
            floor.append(rec)
        elif _OPEN_WORDS.search(re.sub(r"`[^`]*`", "", st)):
            undecided.append(rec)
        else:
            move.append(rec)
    return with_status, move, undecided, floor


def residual_rows(text):
    """`(lineno, id, why)` for every table row whose Target cell holds `->`/"awaits" or whose Status cell says "not fixed"
    or "still owed". Cells are read by their header name; a table with neither header is skipped."""
    lines = text.split("\n")
    want, out = None, []
    for i, l in enumerate(lines):
        s = l.strip()
        if not s.startswith("|"):
            want = None
            continue
        if _SEP.match(s):
            want = _cells(lines[i - 1])
            continue
        if want is None:
            continue
        cells = _cells(s)
        m = _ROW_ID.search(re.sub(r"[*`]", "", cells[0]) if cells else "")
        if m is None:
            continue
        for head, rx in (("Target", _RESIDUAL_TARGET), ("Status", _RESIDUAL_STATUS)):
            if head in want and want.index(head) < len(cells):
                hit = rx.search(re.sub(r"\*", "", cells[want.index(head)]))
                if hit:
                    out.append((i + 1, m.group(0), "%s cell says %r" % (head, hit.group(0))))
    return out


def open_row_text(text):
    """Every table line of doc 84, joined: doc 84 holds only rows still open (the SHIPPED-ROW grader keeps it so)."""
    return "\n".join(l for l in text.split("\n") if l.strip().startswith("|"))


# ---- the graders (pure) ---------------------------------------------------------------------------------

class Report(object):
    def __init__(self):
        self.findings = []
        self.ungradable = []

    def named(self, code, detail):
        self.findings.append("%s: %s" % (code, detail))

    def cannot(self, what):
        self.ungradable.append("UNGRADABLE: %s" % what)

    def codes(self):
        return sorted(set(f.split(":")[0] for f in self.findings + self.ungradable))

    def lines(self):
        return self.findings + self.ungradable


def _index_of(tree):
    return tree.read("INDEX.md") if tree.has("INDEX.md") else ""


def grade_living_set(tree, tags, report):
    living, inforce = parse_index(_index_of(tree))
    if living is None or inforce is None or not living:
        report.cannot("INDEX tables not parsed (living=%r, in force=%r)" % (living, inforce))
        return None
    if len(living) != LIVING_LIMIT:
        report.named("LIVING-LIMIT", "the living table has %d rows, the ruling is %d" % (len(living), LIVING_LIMIT))
    declared = set(living) | set(n for n, _ in inforce)
    top = set(p for p in tree.paths() if "/" not in p and p.endswith(".md"))
    for extra in sorted(top - declared):
        report.named("UNLISTED-DOC", "%s sits at the top level and INDEX lists it in neither table" % extra)
    for gone in sorted(declared - top):
        report.named("MISSING-DOC", "INDEX lists %s and the tree has no such top-level file" % gone)
    released = released_minors(tags)
    for name, event in inforce:
        if not event.strip():
            report.named("NO-EVENT", "%s is in force with no archive event" % name)
            continue
        m = _EVENT_CUT.search(event)
        if m and int(m.group(1)) in released and name in top:
            report.named("EVENT-DUE", "%s archives at the 0.0.%s cut, tag v0.0.%s exists, and it is still at the top "
                         "level" % (name, m.group(1), m.group(1)))
    return sorted(declared)


def grade_handoff(tree, tags, shallow, report):
    if shallow:
        report.cannot("shallow clone: run `git fetch --tags --unshallow` before this test can say which minors are released")
        return
    released = released_minors(tags)
    if not released:
        report.cannot("no v0.0.N tag read: run `git fetch --tags` before this test can say which minors are released")
        return
    entries = sorted(set(p.split("/")[1] for p in tree.paths() if p.startswith("handoff/")))
    if not entries:
        report.cannot("no handoff entries listed")
        return
    for e in entries:
        if e in ("STATUS.md", "kit"):
            continue
        m = _ENTRY_NUM.match(e)
        if m is None:
            report.named("HANDOFF-UNNUMBERED", "handoff/%s is neither STATUS.md, kit/ nor a NNNN- entry" % e)
        elif int(m.group(1)) in released:
            report.named("HANDOFF-RELEASED", "handoff/%s belongs to released minor %d and belongs under archive/handoff/"
                         % (e, int(m.group(1))))


def grade_baton(text, report):
    markers = len(re.findall(r"^<!-- baton-", text, re.M))
    h2 = [l for l in text.split("\n") if l.startswith("## ")]
    if markers != 1:
        report.named("BATON", "%d baton markers, expected exactly 1" % markers)
    if h2 != ["## Current"]:
        report.named("BATON", "headings at level 2 are %r, expected exactly ['## Current']" % h2)


def grade_citations(tree, names, report):
    cited = 0
    for name in names:
        if not tree.has(name):
            continue
        text = tree.read(name)
        for m in _CITE.finditer(text):
            tok = m.group(1)
            if m.end() < len(text) and text[m.end()] in _GLOB_NEXT:
                continue                                         # a glob or placeholder is not a path
            tok = tok.rstrip(".,:;")
            if tok.count("/") < 1 or tok in ("handoff", "archive"):
                continue
            cited += 1
            if not tree.has(tok):
                report.named("CITE-MISSING", "%s cites %s and no such path is tracked" % (name, tok))
    if cited == 0:
        report.cannot("no handoff/ or archive/ citation extracted from the nine and the in-force docs")


def grade_doc84(text, floor_keys, report):
    for i, l in enumerate(text.split("\n"), 1):
        if _FILED.match(l):
            report.named("FILED-HEADING", "doc 84 line %d: a dated `Filed` heading (the block's home is its subject)" % i)
    with_status, move, _undecided, _floor = classify_doc84_rows(text, floor_keys)
    if with_status == 0:
        report.cannot("doc 84: no data row with a Status cell parsed")
    for lineno, item in move:
        report.named("SHIPPED-ROW", "doc 84 line %d (%s): its Status cell says shipped or closed; it belongs in 84a" % (lineno, item))


def grade_archive84(archive_text, open_text, report):
    """D14, whole row: a row in 84a that still names open work must be cited by an open doc 84 row."""
    rows = open_row_text(open_text)
    for lineno, rid, why in residual_rows(archive_text):
        if rid not in rows:
            report.named("ARCHIVED-RESIDUAL", "84a line %d (%s): %s and no open doc 84 row cites it as parent; "
                         "file the residual as a new open row first" % (lineno, rid, why))


def grade_doc02(text, tags, report):
    released = released_minors(tags)
    closeouts, released_n = 0, 0
    for l in text.split("\n"):
        m = _CLOSEOUT.match(l)
        if not m:
            continue
        closeouts += 1
        version, rest = m.group(1), m.group(2)
        n = int(version.split(".")[2])
        if "RELEASED" in rest:
            released_n += 1
        elif ("IN FLIGHT" in rest or "BUILT" in rest) and n in released:
            report.named("DOC02-TAGGED-INFLIGHT", "doc 02 still has an IN FLIGHT/BUILT entry for tagged release %s" % version)
    if closeouts == 0:
        report.cannot("doc 02: no `## <date> · 0.0.N · ...` close-out entry parsed")
    if released_n > 1:
        report.named("DOC02-SECOND-RELEASED", "doc 02 holds %d RELEASED close-outs; the previous one moves to the archive at the cut" % released_n)


def _doc_named(tree, names, prefix):
    for n in names:
        if n.startswith(prefix):
            return n
    return None


def grade_tree(tree, tags, shallow, floor_keys):
    """Everything graded against the tree, except the baton (the coordinator's file; planted text only)."""
    report = Report()
    names = grade_living_set(tree, tags, report)
    grade_handoff(tree, tags, shallow, report)
    if names is None:
        return report
    grade_citations(tree, names, report)
    d84, d02 = _doc_named(tree, names, "84-"), _doc_named(tree, names, "02-")
    if d84 and tree.has(d84):
        grade_doc84(tree.read(d84), floor_keys, report)
        a84 = next((n for n in tree.paths() if n.startswith("archive/84a-")), None)
        if a84 is None:
            report.cannot("no archive/84a-* file: the archived rows cannot be read for a residual")
        else:
            grade_archive84(tree.read(a84), tree.read(d84), report)
    if d02 and tree.has(d02):
        grade_doc02(tree.read(d02), tags, report)
    return report


# ---- planted trees ---------------------------------------------------------------------------------------

LIVING = ["00-w.md", "02-status.md", "04-p.md", "41-r.md", "84-backlog.md", "85-s.md", "86-plan.md",
          "feature-list.md", "INDEX.md"]
TAGS = ["v0.0.29", "v0.0.30", "v0.0.9rc1"]
FLOOR = frozenset({"FLOOR-ROW"})


def _index(living=LIVING, inforce=(("114-req.md", "the 0.0.32 cut"), ("92-brew.md", "the Homebrew tap ships"))):
    out = ["# INDEX", "", _LIVING_HEAD, "", "| Doc | Role |", "|---|---|"]
    out += ["| `%s` | role |" % n for n in living]
    out += ["", _INFORCE_HEAD, "", "| Doc | Role | Archives at |", "|---|---|---|"]
    out += ["| `%s` | role | %s |" % (n, e) for n, e in inforce]
    out += ["", "## Next", "", "text", ""]
    return "\n".join(out)


def _doc84(rows=()):
    out = ["# backlog", "", "## 1 · BUGS", "", "| Item | Detail | Status |", "|---|---|---|",
           "| **OPEN-ROW** | detail | 🔴 open |",
           "| **LOW-ROW** | detail | 🟢 a Low, rule 7 |"]
    out += list(rows)
    out += [""]
    return "\n".join(out)


DOC02 = "# status\n\n## Open decisions\n\n## 2026-12-04 · 0.0.30 · **RELEASED (official close-out).** Tag.\n"
STATUS = "# handoff\n\n## Current\n\n<!-- baton-2026-12-05-x -->\nbaton\n"


ARCHIVE84 = ("# 84a\n\n| Item | Detail | Status | Target |\n|---|---|---|---|\n"
             "| **DONE-ROW-ONE** | d | 🟢 CLOSED | 0.0.17 |\n")


def healthy():
    """A planted tree that grades clean. Each cell changes ONE thing in a copy of it."""
    files = {n: "# %s\n" % n for n in LIVING + ["114-req.md", "92-brew.md"]}
    files["INDEX.md"] = _index()
    files["02-status.md"] = DOC02
    files["84-backlog.md"] = _doc84()
    files["41-r.md"] = "# roadmap\n\nsee `archive/old.md` and `handoff/kit/tool.sh` and `handoff/STATUS.md`.\n"
    files["archive/old.md"] = "# old\n"
    files["archive/84a-backlog-archive.md"] = ARCHIVE84
    files["archive/handoff/0030-x.report.md"] = "# r\n"
    files["handoff/STATUS.md"] = STATUS
    files["handoff/kit/tool.sh"] = "#!/bin/sh\n"
    files["handoff/0031-brief.prompt.md"] = "# b\n"
    return files


def grade_files(files, tags=TAGS, shallow=False, floor=FLOOR):
    return grade_tree(fake_tree(files), tags, shallow, floor)


# ---- the tests -------------------------------------------------------------------------------------------

def _state():
    return isub.subject_state(ROOT, SUBJECTS)


class TheSubjectIsReachableOrTheTreeSaysWhy(unittest.TestCase):
    """The one class that runs in EVERY tree, because it names the tree."""

    def test_the_state_is_never_UNDECIDABLE(self):
        self.assertIn(_state(), (isub.GRADED, isub.ABSENT_BY_DESIGN))

    def test_a_DEV_tree_actually_grades(self):
        if isub.tree_state(ROOT).kind != isub.TREE_DEV:
            self.skipTest("not a dev checkout")
        self.assertEqual(_state(), isub.GRADED)


class ThePlantedTreeIsHealthyAndEachCellNamesItsOwnDefect(unittest.TestCase):
    """The mechanism, graded on trees this file plants (so it runs on the mirror too)."""

    def assertNamed(self, report, code, needle=""):
        self.assertIn(code, report.codes(), "\n".join(report.lines()))
        if needle:
            self.assertTrue(any(needle in l for l in report.lines()), "\n".join(report.lines()))

    def test_the_baseline_grades_clean(self):
        r = grade_files(healthy())
        self.assertEqual([], r.lines())

    # -- control 1
    def test_a_tenth_doc_beside_INDEX_is_named(self):
        f = healthy(); f["99-new.md"] = "# x\n"
        self.assertNamed(grade_files(f), "UNLISTED-DOC", "99-new.md")

    def test_an_INDEX_row_naming_a_missing_file_is_named(self):
        f = healthy(); del f["85-s.md"]
        self.assertNamed(grade_files(f), "MISSING-DOC", "85-s.md")

    def test_an_in_force_row_with_no_event_is_named(self):
        f = healthy(); f["INDEX.md"] = _index(inforce=(("114-req.md", ""), ("92-brew.md", "the Homebrew tap ships")))
        self.assertNamed(grade_files(f), "NO-EVENT", "114-req.md")

    def test_an_event_that_is_a_cut_reds_once_its_tag_exists(self):
        self.assertEqual([], grade_files(healthy()).lines())
        r = grade_files(healthy(), tags=TAGS + ["v0.0.32"])
        self.assertNamed(r, "EVENT-DUE", "114-req.md")
        r = grade_files(healthy(), tags=TAGS + ["v0.0.32"], shallow=False)
        self.assertNotIn("92-brew.md", "\n".join(r.lines()), "a non-release event is only required to be non-empty")

    def test_a_tenth_living_row_is_named(self):
        f = healthy(); f["INDEX.md"] = _index(living=LIVING + ["extra.md"]); f["extra.md"] = "# x\n"
        self.assertNamed(grade_files(f), "LIVING-LIMIT")

    # -- control 2
    def test_a_released_minors_handoff_entry_outside_archive_is_named(self):
        f = healthy(); f["handoff/0030-x.report.md"] = "# r\n"
        self.assertNamed(grade_files(f), "HANDOFF-RELEASED", "0030-x.report.md")

    def test_an_unnumbered_handoff_entry_is_named(self):
        f = healthy(); f["handoff/07-x.md"] = "# x\n"
        self.assertNamed(grade_files(f), "HANDOFF-UNNUMBERED", "07-x.md")

    def test_the_unreleased_minor_kit_and_STATUS_are_clean_and_a_release_candidate_tag_is_ignored(self):
        r = grade_files(healthy(), tags=["v0.0.30", "v0.0.31rc1"])
        self.assertEqual([], r.lines(), "v0.0.31rc1 must not make minor 31 released")

    def test_no_tags_is_UNGRADABLE_and_red_never_clean(self):
        r = grade_files(healthy(), tags=[])
        self.assertNamed(r, "UNGRADABLE")
        self.assertTrue(r.ungradable)

    def test_a_shallow_clone_is_UNGRADABLE_and_names_the_fix(self):
        r = grade_files(healthy(), shallow=True)
        self.assertNamed(r, "UNGRADABLE", "--unshallow")

    # -- control 3
    def test_two_baton_markers_are_named(self):
        r = Report(); grade_baton(STATUS + "<!-- baton-2026-x -->\n", r)
        self.assertNamed(r, "BATON")

    def test_an_extra_level_two_heading_is_named(self):
        r = Report(); grade_baton(STATUS + "\n## Old block\n", r)
        self.assertNamed(r, "BATON")

    def test_one_marker_one_current_is_clean(self):
        r = Report(); grade_baton(STATUS, r)
        self.assertEqual([], r.lines())

    # -- control 4: doc 84
    def test_a_dated_Filed_heading_in_doc_84_is_named(self):
        f = healthy(); f["84-backlog.md"] = _doc84() + "\n### Filed 2026-12-04 — a block\n"
        self.assertNamed(grade_files(f), "FILED-HEADING")

    def test_a_row_the_D14_predicate_would_move_is_named(self):
        f = healthy(); f["84-backlog.md"] = _doc84(["| **DONE-ROW** | detail | 🟢 CLOSED (stage 27) |"])
        self.assertNamed(grade_files(f), "SHIPPED-ROW", "DONE-ROW")

    def test_a_bare_green_dot_a_still_owed_row_and_a_floor_row_are_NOT_named(self):
        rows = ["| **LOW2** | d | 🟢 |",
                "| **OWED** | d | ✅ shipped, wiring still owed |",
                "| **FLOOR-ROW** | d | ✅ RATIFIED 2026-08-03 |",
                "| **PARTIAL** | d | CLOSED partially |"]
        f = healthy(); f["84-backlog.md"] = _doc84(rows)
        self.assertEqual([], grade_files(f).lines())

    # -- control 4: doc 84, the WHOLE row (D14, fix round 1)
    def _with_archive(self, row, open_rows=()):
        f = healthy()
        f["archive/84a-backlog-archive.md"] = ARCHIVE84 + row + "\n"
        f["84-backlog.md"] = _doc84(list(open_rows))
        return f

    def test_an_archived_row_whose_Target_still_points_at_work_is_named(self):
        f = self._with_archive("| **WIN-LATENT-SIBLINGS-ROW** | d | 🟢 CLOSED | the 6 latent siblings -> 0.0.18.1 |")
        self.assertNamed(grade_files(f), "ARCHIVED-RESIDUAL", "WIN-LATENT-SIBLINGS-ROW")

    def test_an_archived_row_whose_Target_awaits_a_ruling_is_named(self):
        f = self._with_archive("| **EDGE-AWAITS-RULING-ROW** | d | 🟢 CLOSED | the edge awaits Jas's ruling |")
        self.assertNamed(grade_files(f), "ARCHIVED-RESIDUAL", "EDGE-AWAITS-RULING-ROW")

    def test_an_archived_row_whose_Status_says_not_fixed_or_still_owed_is_named(self):
        for status in ("🟢 CLOSED, edge NOT FIXED", "✅ shipped, wiring still owed"):
            f = self._with_archive("| **STATUS-RESIDUAL-ROW** | d | %s | 0.0.17 |" % status)
            self.assertNamed(grade_files(f), "ARCHIVED-RESIDUAL", "STATUS-RESIDUAL-ROW")

    def test_the_residual_is_clean_once_an_open_row_cites_the_parent_by_id(self):
        f = self._with_archive("| **WIN-LATENT-SIBLINGS-ROW** | d | 🟢 CLOSED | the 6 latent siblings -> 0.0.18.1 |",
                               ["| **WIN-LATENT-SIBLINGS-NOT-CLOSED** 🟡 | Parent: `WIN-LATENT-SIBLINGS-ROW`. | 🔴 | pool |"])
        self.assertEqual([], grade_files(f).lines())

    def test_a_missing_84a_is_ungradable_not_clean(self):
        f = healthy(); del f["archive/84a-backlog-archive.md"]
        self.assertTrue(any("UNGRADABLE" in l for l in grade_files(f).lines()))

    # -- control 4: doc 02
    def test_a_second_RELEASED_close_out_in_doc_02_is_named(self):
        f = healthy(); f["02-status.md"] = DOC02 + "\n## 2026-11-19 · 0.0.29 · **RELEASED (official close-out).**\n"
        self.assertNamed(grade_files(f), "DOC02-SECOND-RELEASED")

    def test_an_IN_FLIGHT_entry_of_a_tagged_release_is_named(self):
        f = healthy(); f["02-status.md"] = DOC02 + "\n## 2026-11-12 · 0.0.28 · **IN FLIGHT.**\n"
        f["02-status.md"] = f["02-status.md"].replace("0.0.28", "0.0.29")
        self.assertNamed(grade_files(f), "DOC02-TAGGED-INFLIGHT")

    def test_an_IN_FLIGHT_entry_of_an_untagged_release_is_clean(self):
        f = healthy(); f["02-status.md"] = DOC02 + "\n## 2026-12-05 · 0.0.31 · **IN FLIGHT.**\n"
        self.assertEqual([], grade_files(f).lines())

    # -- control 4: citations
    def test_a_citation_to_a_missing_path_is_named(self):
        f = healthy(); f["41-r.md"] += "and `docs/build/handoff/0029-A.report.md`.\n"
        self.assertNamed(grade_files(f), "CITE-MISSING", "0029-A.report.md")

    def test_a_citation_to_a_missing_ARCHIVE_path_is_named(self):
        f = healthy(); f["41-r.md"] += "and `archive/gone.md`.\n"
        self.assertNamed(grade_files(f), "CITE-MISSING", "archive/gone.md")

    def test_a_glob_or_a_placeholder_is_not_a_citation(self):
        f = healthy(); f["41-r.md"] += "see `handoff/NNNN-*` and `archive/02-history-*.md` and `handoff/<x>`.\n"
        self.assertEqual([], grade_files(f).lines())

    # -- control 5: anti-vacuity, one planted case each
    def test_a_renamed_Status_header_in_doc_84_is_UNGRADABLE(self):
        f = healthy(); f["84-backlog.md"] = _doc84().replace("| Status |", "| State |")
        self.assertNamed(grade_files(f), "UNGRADABLE", "Status cell")

    def test_zero_citations_is_UNGRADABLE(self):
        f = healthy(); f["41-r.md"] = "# roadmap\n"
        self.assertNamed(grade_files(f), "UNGRADABLE", "citation")

    def test_no_close_out_in_doc_02_is_UNGRADABLE(self):
        f = healthy(); f["02-status.md"] = "# status\n"
        self.assertNamed(grade_files(f), "UNGRADABLE", "doc 02")

    def test_an_empty_INDEX_table_is_UNGRADABLE(self):
        f = healthy(); f["INDEX.md"] = _index(living=[])
        self.assertNamed(grade_files(f), "UNGRADABLE", "tables not parsed")

    def test_no_handoff_entry_listed_is_UNGRADABLE(self):
        f = {k: v for k, v in healthy().items() if not k.startswith("handoff/")}
        self.assertNamed(grade_files(f), "UNGRADABLE", "handoff")


@unittest.skipUnless(os.path.exists(INDEX) and os.path.exists(TRACKER_GATE),
                     "the internal docs and the tracker gate are dev-only, excluded from the public mirror")
class TheRealTreeHasOneHomePerFact(unittest.TestCase):
    """The live assertion. It grades the REPO; the mechanism is graded by the planted cases above."""

    @classmethod
    def _report(cls):
        return grade_tree(real_tree(), real_tags(), real_shallow(), real_floor_keys())

    def test_every_grader_is_empty_on_the_tree(self):
        r = self._report()
        self.assertEqual([], r.lines(),
                         "docs/build disagrees with INDEX.md. The close-out step in doc 41 (printed by release.sh) "
                         "is what ends a red window after a tag:\n" + "\n".join(r.lines()))

    def test_the_tree_really_was_read(self):
        """Anti-vacuity on the live side: the door returned the living docs and the handoff entries."""
        tree = real_tree()
        self.assertTrue(tree.has("INDEX.md"))
        self.assertTrue(tree.has("handoff/STATUS.md"))
        self.assertGreater(len(real_tags()), 0)


if __name__ == "__main__":
    unittest.main()
