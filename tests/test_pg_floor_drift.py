"""No tracked surface may state a PostgreSQL floor other than the one the code declares.

0.0.18 stage 20, closing `PG-FLOOR-RATIFIED-NOWHERE-BUT-THE-ADR` (doc 84 §1) as a CLASS rather
than as ten edits. The instances are fixed in the same commit as this file; without the guard the
next ratification reproduces them, because the failure was never that someone forgot a file — it
was that a decision recorded in one document had no mechanical relationship to the nine sentences
that repeat it.

⚠ **THE TWO WEAK SHAPES THIS FILE IS BUILT TO AVOID**, both of them things that already happened
in this repo:

  * **A sweep that would pass over an empty corpus.** `iter_files` raises `NotACheckout`
    rather than degrading to a disk walk, so "the index could not be read" cannot arrive here
    disguised as "nothing to check". `TestTheDetectorIsNotVacuous` then grades the DETECTOR itself
    against synthetic offenders, because a clean tree makes every other test in this file pass by
    saying nothing (the driver contract (deleted at 0.0.32 M0)'s constraint 1, followed not re-derived).
  * **A sweep that grades only what it can already see.** The corpus is the whole git index minus
    an explicit, reasoned, PATH-keyed deny-list — not a list of directories someone remembered.
    That is `REMOVAL-DRIFT-CORPUS-EXCLUDES-INTERNAL-TREES` (doc 84), whose lesson cost a client
    deck three releases of a false claim, and it is why `docs/talks/` is IN scope here: "internal"
    is a statement about the tree, not about the audience.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _pg_floor as floor                                                    # noqa: E402
from _support import TRACKED, iter_files                                     # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The superseded major, as a bare number with no comparator beside it — so this file states the
# offending SHAPE without becoming an instance of it in its own corpus.
_STALE_MAJOR = 14


def _corpus():
    # The question is "what does this repository PUBLISH a floor claim in",
    # and the answer is a property of what is committed — an untracked scratch file carrying a
    # stale sentence is nobody's problem and would red this guard on one machine only. It also
    # makes a nested checkout structurally invisible rather than pruned by hand
    # (`CORPUS-IS-A-FILESYSTEM-WALK-NOT-THE-INDEX`, doc 84).
    # TRACKED: a floor claim is a property of what is committed (the index, by design, since before M0).
    return {rel: abs_ for rel, abs_ in iter_files(REPO, TRACKED)}


class TestTheDeclarationIsTheSingleSource(unittest.TestCase):
    """The floor is a number the code states, not a sentence a document has to remember."""

    def test_the_declaration_is_readable_and_ordered(self):
        got = floor.declared_floor(REPO)
        self.assertIsNotNone(
            got, "%s no longer declares MIN_PG_MAJOR and TARGET_PG_MAJOR — every assertion below "
                 "grades the corpus against it, so this is the one failure that must not be read "
                 "as a passing sweep" % floor.DECLARATION_RELPATH)
        low, target = got
        self.assertLess(low, target,
                        "the floor must sit below the target; got floor=%d target=%d" % (low, target))

    def test_an_unreadable_declaration_answers_none_rather_than_a_default(self):
        """§7g: "could not read the floor" and "the floor is 15" must never share a value."""
        self.assertIsNone(floor.declared_floor(os.path.join(REPO, "no", "such", "tree")))

    def test_half_a_declaration_is_not_a_declaration(self):
        """Both names are required, and the ONE-MISSING case is the one a whole-tree absence
        never exercises: a file that still parses, still answers, and answers with a target
        nobody declared. Planted in both directions so neither name can quietly become optional."""
        import tempfile
        both = "MIN_PG_MAJOR = 15\nTARGET_PG_MAJOR = 17\n"
        for body, why in ((both, None),
                          ("MIN_PG_MAJOR = 15\n", "the target is missing"),
                          ("TARGET_PG_MAJOR = 17\n", "the floor itself is missing"),
                          ("", "neither name is there")):
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, floor.DECLARATION_RELPATH)
                os.makedirs(os.path.dirname(path))
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(body)
                got = floor.declared_floor(tmp)
                if why is None:
                    self.assertEqual((15, 17), got)
                else:
                    self.assertIsNone(got, "a partial declaration answered %r when %s" % (got, why))

    def test_the_declaration_is_read_as_text_not_imported(self):
        """An audit that imports the subsystem it audits cannot fail honestly — and `teamdb`
        pulls the memory package in with it. `declared_floor` must work with nothing loaded."""
        self.assertNotIn("import", floor.DECLARATION_RELPATH)
        self.assertIsNotNone(floor.declared_floor(REPO))


class TestNoSurfaceStatesAnotherFloor(unittest.TestCase):
    """The class. Every in-scope claim states the declared floor, or this reds naming the site."""

    def test_every_tracked_floor_claim_states_the_declared_floor(self):
        low = floor.declared_floor(REPO)[0]
        drifted, _tags = floor.scan(_corpus())
        wrong = [(rel, n, major, line) for rel, n, major, line in drifted if major != low]
        self.assertEqual(
            [], wrong,
            "these tracked surfaces state a PostgreSQL floor the code does not declare "
            "(declared: %d). Each one is a sentence a user acts on:\n%s"
            % (low, "\n".join("  %s:%d says %d — %s" % (r, n, m, l) for r, n, m, l in wrong)))

    def test_the_sweep_actually_read_something(self):
        """A pass over nothing is not a pass. The tree HAS floor claims; if it stops having any,
        the surfaces have been reworded and this guard has quietly stopped guarding."""
        drifted, _tags = floor.scan(_corpus())
        self.assertTrue(drifted,
                        "no tracked surface states a PostgreSQL floor at all — either the "
                        "detector broke or every claim was deleted; both need a human")

    def test_no_BELOW_BY_DESIGN_marker_has_stopped_excusing_a_violation(self):
        """🔴 THE ROT CHECK, and it is why a marker is safe where a line number is not.

        A below-floor image can be deliberate — stage 08a's arm needs a real PostgreSQL 14, because
        being below the floor is the whole fixture. What must never happen is the marker OUTLIVING
        the violation: somebody bumps the image to a compliant major, the marker stays, and a
        permanent hole sits in the corpus with a written reason attached to nothing. ⛔ It is
        invisible exactly because everything is green."""
        low = floor.declared_floor(REPO)[0]
        unearned = floor.unearned_markers(_corpus(), low)
        self.assertEqual(
            [], unearned,
            "these BELOW-BY-DESIGN markers no longer excuse anything — the image is at or above "
            "the floor of %d, so the marker is a hole with a reason attached to nothing:\n%s"
            % (low, "\n".join("  %s:%d pins %d — %s" % (r, n, m, l) for r, n, m, l in unearned)))

    def test_the_rot_check_can_actually_FIRE(self):
        """§7f — the anti-vacuity control, and it was added because a mutant proved it was needed.

        `unearned_markers` over the real tree returns `[]`, and it returns `[]` for two completely
        different reasons: no marker has rotted, or the function reports nothing at all. A mutant
        that emptied it (its mutant driver (deleted at 0.0.32 M0) M15) **SURVIVED** the real-tree assertion above —
        a clean tree had graded the guard away. So the rot is PLANTED here, on a supplied corpus,
        and the detector has to find it."""
        import tempfile
        low = floor.declared_floor(REPO)[0]
        with tempfile.TemporaryDirectory() as tmp:
            rotted = os.path.join(tmp, "rotted.yml")
            with open(rotted, "w", encoding="utf-8") as fh:
                # A marker sitting on a COMPLIANT image: the violation it once excused is gone,
                # and the hole with a reason attached to nothing is what remains.
                fh.write("        image: postgres:%d  # pg-floor: BELOW BY DESIGN — stale\n" % low)
            found = floor.unearned_markers({"rotted.yml": rotted}, low)
        self.assertEqual([(r, m) for r, _n, m, _l in found], [("rotted.yml", low)],
                         "a marker sitting on a compliant image was not reported as unearned, so "
                         "the rot check reports nothing and its green means nothing")

    def test_a_marker_on_a_REAL_violation_is_not_reported_as_rot(self):
        """The other direction, or the test above is satisfied by a detector that flags every
        marker — which would make the mechanism unusable and the guard would be deleted."""
        import tempfile
        low = floor.declared_floor(REPO)[0]
        with tempfile.TemporaryDirectory() as tmp:
            live = os.path.join(tmp, "live.yml")
            with open(live, "w", encoding="utf-8") as fh:
                fh.write("        image: postgres:%d  # pg-floor: BELOW BY DESIGN — the fixture\n"
                         % (low - 1))
            self.assertEqual([], floor.unearned_markers({"live.yml": live}, low))

    def test_the_marker_excuses_ONE_TAG_and_not_its_file(self):
        """The property the mechanism was chosen for, driven on SUPPLIED text (§7i) so a tree with
        one marked image cannot pass by accident. A file-level deny-list would have stopped
        guarding the compliant image sitting three hundred lines above the marked one."""
        low = floor.declared_floor(REPO)[0]
        text = ("      # pg-floor: BELOW BY DESIGN — the fixture\n"
                "        image: postgres:%d\n"
                "        image: postgres:%d\n" % (low - 1, low - 2))
        graded = floor.instantiations(text)
        excused = floor.below_by_design(text)
        self.assertEqual([m for _n, m, _l in excused], [low - 1],
                         "the marker excused something other than the tag beneath it")
        self.assertEqual([m for _n, m, _l in graded], [low - 2],
                         "the UNMARKED below-floor image in the same file stopped being graded — "
                         "which is the failure a file-level exemption would have had")

    def test_a_marker_two_lines_up_does_NOT_reach(self):
        """⛔ The blast radius of the mechanism, pinned. A marker that reached further than the
        line beneath it could drift onto a DIFFERENT image the day somebody inserts a comment."""
        low = floor.declared_floor(REPO)[0]
        text = ("      # pg-floor: BELOW BY DESIGN — the fixture\n"
                "      # (an innocent comment somebody added later)\n"
                "        image: postgres:%d\n" % (low - 1))
        self.assertEqual([], floor.below_by_design(text))
        self.assertEqual([m for _n, m, _l in floor.instantiations(text)], [low - 1],
                         "the image went ungraded on a marker that no longer sits over it")

    def test_every_postgres_image_tag_satisfies_the_floor(self):
        """The other half, and graded differently ON PURPOSE: a tag is an INSTANTIATION, so any
        major at or above the floor is correct. Grading a pin for equality would red on a
        perfectly good upgrade, and a guard that reds on correct code teaches people to skip it."""
        low = floor.declared_floor(REPO)[0]
        _drifted, tags = floor.scan(_corpus())
        below = [(rel, n, major, line) for rel, n, major, line in tags if major < low]
        self.assertEqual(
            [], below,
            "these PostgreSQL images sit BELOW the declared floor of %d:\n%s"
            % (low, "\n".join("  %s:%d pins %d — %s" % (r, n, m, l) for r, n, m, l in below)))

    def test_the_backend_guidance_renders_the_declared_floor(self):
        """`REACHABILITY-PINS-MISSING` (doc 84): the three strings a user reads out of the PRODUCT
        now interpolate the constant, so they carry no digit for the sweep above to grade. That
        makes them invisible to it — so the rendered output is checked HERE, at the seam, or the
        one surface that made this a user-facing bug would be the one surface nothing covers."""
        from mokata import team, teamdb
        low = teamdb.MIN_PG_MAJOR
        for backend in team.INIT_BACKENDS:
            rendered = team._BACKEND_GUIDANCE[backend] % {"env": "MOKATA_PG_DSN", "floor": low}
            self.assertIn(str(low), rendered,
                          "the %r guidance no longer names the declared floor: %s"
                          % (backend, rendered))
            self.assertNotIn(str(_STALE_MAJOR), rendered,
                             "the %r guidance still names the superseded floor: %s"
                             % (backend, rendered))


    def test_the_floor_notice_renders_the_declared_floor(self):
        """C1's user-facing floor sentences interpolate the constant, so — exactly like the backend
        guidance above, and for the same reason — they carry NO digit for the text sweep to grade
        and are INVISIBLE to it. They are therefore graded HERE, at the seam. These are the only
        sentences in the product that tell a user their database is about to stop being supported;
        the one surface a stage makes user-facing must not be the one surface nothing covers."""
        from mokata import teamdb
        low = teamdb.MIN_PG_MAJOR
        fix = teamdb.floor_fix()
        self.assertTrue(fix.strip(), "the remediation renders empty")
        self.assertIn(str(low), fix, "the remediation no longer names the declared floor: %s" % fix)

        # ⚠ EACH SENTENCE IS GRADED WITH THE REMEDY REMOVED, and this is doc 85 §7f's refinement
        # rather than fussiness — it was MEASURED. Grading the whole rendered string let a mutant
        # that stripped the floor from the WARN sentence SURVIVE, because `floor_fix()` is appended
        # to it and names the floor too. Two defences covering for each other, neither gradable.
        # The remedy is now graded above on its own, and the notice below is graded on what is left
        # once the remedy is taken away, so each half has an offender only it can see.
        for verdict in (teamdb.FLOOR_WARN, teamdb.FLOOR_REFUSE):
            text = teamdb.floor_notice(_STALE_MAJOR, verdict)
            self.assertTrue(text.strip(), "the %s sentence renders empty" % verdict)
            lead = text.replace(fix, "")
            self.assertIn(str(low), lead,
                          "the %s sentence names the declared floor only via the remedy appended "
                          "to it — strip the remedy and it tells the user nothing about which "
                          "version they need: %s" % (verdict, lead))
            self.assertIn(str(_STALE_MAJOR), lead,
                          "the %s sentence does not name the server the user is actually on: %s"
                          % (verdict, lead))
            self.assertIn(teamdb.PG_FLOOR_ENFORCED_FROM.isoformat(), lead,
                          "the %s sentence does not name the date: %s" % (verdict, lead))

    def test_the_floor_notice_is_silent_where_it_must_be(self):
        """§7g at the rendering layer: OK produces NO sentence.

        ⚠ RE-REASONED AT 0.0.20, NOT WEAKENED (doc 105 §9, G12). This test used to require the same
        silence for UNKNOWN, with this reason: *a notice that rendered something for UNKNOWN would
        put a claim about the user's server into every surface on the strength of a version nobody
        managed to read.* **That reason was right and it is still enforced** — by
        `test_the_UNKNOWN_notice_makes_no_claim_about_the_server` below, which is a stronger
        assertion than silence: it requires the sentence to contain no digit and no fragment of the
        connection at all.

        ⭐ What the old form could not distinguish is that *"your server is old"* and *"mokata did
        not check"* are claims about **different subjects**. Requiring silence for both made the
        release's own dated commitment fail silently, which is
        `SERVER-VERSION-SHAPE-CHANGE-LAPSES-THE-FLOOR` arriving at the user as nothing at all."""
        from mokata import teamdb
        self.assertEqual("", teamdb.floor_notice(None, teamdb.FLOOR_OK))
        self.assertEqual("", teamdb.floor_notice(teamdb.TARGET_PG_MAJOR, teamdb.FLOOR_OK))

    def test_the_UNKNOWN_verdict_is_no_longer_INDISTINGUISHABLE_from_a_met_floor(self):
        """🔴 THE DEFECT G12 CLOSES. Two different facts had one representation on every surface —
        the health line every session prints, `mokata doctor`, and the refusal itself."""
        from mokata import teamdb
        met = teamdb.floor_notice(teamdb.TARGET_PG_MAJOR, teamdb.FLOOR_OK)
        unread = teamdb.floor_notice(None, teamdb.FLOOR_UNKNOWN)
        self.assertNotEqual(met, unread,
                            "a met floor and an unread one render identically again — the lapse "
                            "this sentence exists to make audible is silent")
        self.assertTrue(unread.strip(), "UNKNOWN renders nothing at all")

    def test_the_UNKNOWN_notice_makes_no_claim_about_the_server(self):
        """The clause that makes G12 safe, asserted rather than promised.

        ⛔ This sits on a path that holds a DSN. The WARN/REFUSE sentences may carry the major
        because a version is a fact about the software; the UNKNOWN sentence has no version to
        carry, so it may carry NOTHING — no digit, no interpolation, no fragment of a connection.
        A future edit that helpfully added *"(host: %s)"* would be caught here."""
        from mokata import teamdb
        unread = teamdb.floor_notice(None, teamdb.FLOOR_UNKNOWN)
        self.assertEqual([], [c for c in unread if c.isdigit()],
                         "the UNKNOWN sentence carries a number, and there is no number it could "
                         "honestly carry: %r" % unread)
        # And it is the SAME sentence whatever it is handed, because it reads none of it.
        self.assertEqual(unread, teamdb.floor_notice(9, teamdb.FLOOR_UNKNOWN))
        self.assertEqual(unread, teamdb.floor_notice(99, teamdb.FLOOR_UNKNOWN))

    def test_the_enforcement_date_is_declared_once(self):
        """The date changes BEHAVIOUR on its own, which makes a second copy worse than a second
        copy of the floor: nobody has to touch the code for the duplicate to start mattering. The
        shipped tree may state it in prose; it may not DECLARE it twice."""
        import ast
        from mokata import teamdb
        with open(os.path.join(REPO, "src", "mokata", "teamdb.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        stamped = [node for node in ast.walk(tree)
                   if isinstance(node, ast.Call)
                   and isinstance(node.func, ast.Attribute)
                   and node.func.attr == "date"]
        self.assertEqual(1, len(stamped),
                         "teamdb constructs %d date literals — the enforcement date is supposed "
                         "to be the only one" % len(stamped))
        self.assertEqual(2026, teamdb.PG_FLOOR_ENFORCED_FROM.year)


class TestTheAccountingIsNotVacuous(unittest.TestCase):
    """C1 — the INTERNAL ledger's mechanism (`PG-FLOOR-INTERNAL-LEDGER-UNGUARDED`). The register it
    serves describes `docs/build/`, which this file may NOT read (it SHIPS), so what is graded here
    is the PURE FUNCTION against synthetic offenders — §7i's rule, and the only shape that can be
    graded from inside the mirror at all."""

    def test_a_drifting_claim_with_no_entry_is_unaccounted(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "doc.md")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("the floor is vanilla Postgres >= %d\n" % _STALE_MAJOR)
            got = floor.unaccounted_claims({"internal/doc.md": path}, 15, {})
            self.assertEqual((("internal/doc.md", 1, _STALE_MAJOR,
                               "the floor is vanilla Postgres >= %d" % _STALE_MAJOR),), got)

    def test_an_accounted_claim_is_forgiven_and_a_correct_one_never_reported(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "doc.md")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("QUOTED-ROW: the old floor was Postgres >= %d\n" % _STALE_MAJOR)
                fh.write("the floor is vanilla Postgres >= 15\n")
            register = {"internal/doc.md": {"QUOTED-ROW": "a dated quotation"}}
            self.assertEqual((), floor.unaccounted_claims({"internal/doc.md": path}, 15, register))
            self.assertEqual((), floor.stale_accounts({"internal/doc.md": path}, 15, register))

    def test_an_entry_whose_line_was_reworded_goes_stale_rather_than_keeping_its_pass(self):
        """The half that makes the register maintainable: a per-line hole must not outlive the
        line it was written for. A fragment is used rather than a line number for exactly this —
        a rewording that changes what is CLAIMED goes stale LOUDLY."""
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "doc.md")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("REWORDED: the old floor was Postgres >= %d\n" % _STALE_MAJOR)
            register = {"internal/doc.md": {"QUOTED-ROW": "a dated quotation"}}
            self.assertEqual((("internal/doc.md", "QUOTED-ROW", floor.INERT),),
                             floor.stale_accounts({"internal/doc.md": path}, 15, register))

    def test_a_file_that_is_gone_is_ABSENT_and_not_INERT(self):
        """§7g — 'the document went away' and 'the document is here and the quotation is not' are
        different findings with different remedies, and only the caller knows whether it swept the
        whole corpus or three files someone named."""
        register = {"internal/gone.md": {"FRAGMENT": "why"}}
        self.assertEqual((("internal/gone.md", None, floor.ABSENT),),
                         floor.stale_accounts({}, 15, register))
        self.assertNotEqual(floor.ABSENT, floor.INERT)


class TestTheDenyListCannotRotQuietly(unittest.TestCase):
    """An exemption is a permanent hole in the corpus. It has to keep earning its place."""

    def test_every_exemption_carries_a_reason(self):
        for entry, (reason, _ships) in (list(floor.HISTORY_FILES.items())
                                        + list(floor.HISTORY_PREFIXES.items())):
            self.assertTrue(reason and reason.strip(),
                            "%s is exempted with no reason — an unexplained hole is indistinguishable "
                            "from an oversight" % entry)

    def test_no_exemption_has_gone_inert(self):
        """The unconditional half: a path that is HERE and no longer carries a floor claim is an
        open hole wearing a justification, in every checkout."""
        inert = [(e, d) for e, basis, d in floor.stale_exemptions(_corpus()) if basis == floor.INERT]
        self.assertEqual(
            [], inert,
            "these exemptions no longer describe anything:\n%s"
            % "\n".join("  %s — %s" % (e, d) for e, d in inert))

    def test_the_internal_partition_is_declared_exactly(self):
        """Which exemptions the mirror is allowed to lack is DECLARED and graded for exactness in
        both directions, the treatment the driver contract's `DECLARED_NONCONFORMING` (deleted at 0.0.32 M0) gets. The
        two failures are different: an entry wrongly declared internal forgives a real absence
        forever, and one wrongly declared shipping reds the whole guard on the public mirror. The
        set is pinned against `sync-public.sh`'s exclude list — which this file may NOT read,
        because it ships (`SHIPPED-TEST-READS-INTERNAL-FILE`) — and `test_claude_md_ships_list.py`
        is what keeps that list honest. Adding a non-shipping exemption updates this line."""
        self.assertEqual({"docs/build/"}, floor.internal_entries())

    def test_a_missing_exemption_is_judged_against_which_checkout_this_is(self):
        """The conditional half, and the one that caught this guard out. This file SHIPS, and in
        the public mirror `docs/build/` does not exist — so grading every absence as rot reds on
        the mirror and passes in the dev tree, which is a guard that disagrees with itself about
        the same code. The internal partition is therefore required PRESENT WHOLE OR ABSENT WHOLE
        (the driver contract (deleted at 0.0.32 M0)'s idiom, reused not re-derived): a half-present one is
        a real finding in either tree, and a shipping exemption that has vanished always is."""
        absent = {e for e, basis, _d in floor.stale_exemptions(_corpus()) if basis == floor.ABSENT}
        internal = floor.internal_entries()

        self.assertEqual(set(), absent - internal,
                         "these SHIPPING exemptions name paths that are not here at all: %s"
                         % sorted(absent - internal))
        missing = absent & internal
        self.assertIn(missing, (set(), internal),
                      "the internal partition is half here: %s of %s are absent — in the dev tree "
                      "that is a rename nobody swept, and in the mirror it means an internal path "
                      "leaked" % (sorted(missing), sorted(internal)))

    def test_the_expiry_check_reports_both_ways_it_can_rot(self):
        """The test above passes trivially against a `stale_exemptions` that always answers `[]`,
        which is exactly the shape of expiry check this repo has been finding all release. Both
        rot modes are planted here, and they are DIFFERENT findings (§7g): a path that has gone
        AWAY, and a path that is still there and no longer carries what it was exempted for."""
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            empty = os.path.join(tmp, "empty.md")
            with open(empty, "w", encoding="utf-8") as fh:
                fh.write("no floor claim lives here\n")

            # EVERY entry, not merely "something was reported" — a check that reports the
            # prefix half and silently drops the file half looks identical from the outside.
            every = set(floor.HISTORY_FILES) | set(floor.HISTORY_PREFIXES)

            absent = floor.stale_exemptions({})
            self.assertEqual(every, {e for e, _b, _d in absent},
                             "not every exemption was reported against an empty corpus")
            self.assertEqual({floor.ABSENT}, {b for _e, b, _d in absent}, absent)

            corpus = dict.fromkeys(floor.HISTORY_FILES, empty)
            corpus["docs/build/placeholder.md"] = empty
            inert = floor.stale_exemptions(corpus)
            self.assertEqual(every, {e for e, _b, _d in inert},
                             "not every exemption was reported against a claim-free corpus")
            self.assertEqual({floor.INERT}, {b for _e, b, _d in inert}, inert)

            # The two bases must not collapse into one another — that collapse is the defect.
            self.assertNotEqual(floor.ABSENT, floor.INERT)

    def test_the_deny_list_has_exactly_three_readers(self):
        """`in_scope` decides scope, `stale_exemptions` expires entries, `internal_entries` says
        which are absent from the mirror by design; nothing else may read the lists. A fourth,
        partial reader is how half a deny-list gets applied while the sweep still reads as
        complete — `MIRROR-PIN-COVERS-FOUR-OF-SIXTEEN` (doc 84), one file over."""
        import ast
        with open(os.path.join(REPO, "tests", "_pg_floor.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        readers = set()
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            for sub in ast.walk(node):
                if isinstance(sub, ast.Name) and sub.id in ("HISTORY_FILES", "HISTORY_PREFIXES"):
                    readers.add(node.name)
        self.assertEqual({"in_scope", "stale_exemptions", "internal_entries"}, readers,
                         "unexpected reader(s) of the deny-list: %s" % sorted(readers))


class TestTheDetectorIsNotVacuous(unittest.TestCase):
    """The tree is clean, so every assertion above passes by saying nothing unless the DETECTOR
    is graded on its own. Positives and negatives both — the negatives are the two real near-
    misses in this repo, and a looser pattern would have reported them as violations."""

    def test_a_planted_claim_is_convicted(self):
        planted = "the shared schema is plain Postgres >= %d, no extensions" % _STALE_MAJOR
        found = floor.claims(planted)
        self.assertEqual(1, len(found), "the detector missed a planted floor claim: %r" % planted)
        self.assertEqual(_STALE_MAJOR, found[0][1])

    def test_every_spelling_used_in_this_tree_is_convicted(self):
        for text in ("vanilla Postgres >= %d" % _STALE_MAJOR,
                     "vanilla Postgres \u2265%d" % _STALE_MAJOR,
                     "PostgreSQL \u2265 %d, no extensions" % _STALE_MAJOR,
                     "ADR-54's floor is **PG \u2265 %d**" % _STALE_MAJOR,
                     "a minimum of \u2265%d for the team Postgres" % _STALE_MAJOR):
            self.assertTrue(floor.claims(text), "spelling not detected: %r" % text)

    def test_a_length_check_beside_a_dsn_is_not_a_floor_claim(self):
        """`tests/test_db_s0_dsn_inspect.py` — a `>` length comparison next to a `postgres://`
        literal. Convicting it would be a false red inside the suite's own fixtures."""
        self.assertEqual(
            [], floor.claims('self.assertNotIn(value if len(value) > 12 else "postgres://" + _USER, blob)'))

    def test_a_character_count_beside_a_pg_symbol_is_not_a_floor_claim(self):
        """`scripts/mutate.sh` — a symbol-length note beside `_pg.`. No comparator, no claim."""
        self.assertEqual(
            [], floor.claims("# (`_pg.open_unmanaged` -> `_pg.get_connection`, 14 characters -> 14 characters"))

    def test_an_image_tag_is_not_a_floor_claim(self):
        """The distinction the whole design rests on: `postgres:16` asserts no minimum."""
        line = "    image: postgres:%d" % (_STALE_MAJOR + 2)
        self.assertEqual([], floor.claims(line))
        self.assertEqual([(1, _STALE_MAJOR + 2, line.strip())], floor.instantiations(line))

    def test_a_stale_image_tag_is_convicted_as_an_instantiation(self):
        line = "    image: pgvector/pgvector:pg%d" % _STALE_MAJOR
        self.assertEqual([(1, _STALE_MAJOR, line.strip())], floor.instantiations(line))

    def test_scope_is_decided_by_path_and_the_deny_list_bites(self):
        self.assertTrue(floor.in_scope("docs/reference/cli.md"))
        self.assertTrue(floor.in_scope("docs/talks/pycon-2026/90-feature-inventory-raw.md"))
        self.assertFalse(floor.in_scope("CHANGELOG.md"))
        self.assertFalse(floor.in_scope("docs/build/85-mokata-standing-references.md"))
        self.assertFalse(floor.in_scope("docs/build/archive/54-adr-team-database-choice.md"))

    def test_a_planted_claim_reaches_the_sweep_and_a_denied_path_does_not(self):
        """The end-to-end axis, in BOTH directions: `scan` must route a convicted line out of an
        in-scope corpus entry, and must NOT route the identical line out of a denied one.
        Everything above grades one half or the other, and a sweep that convicts nothing and a
        sweep whose deny-list swallows everything look the same from the outside."""
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "planted.md")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("shared tables on vanilla Postgres >= %d, no extensions\n" % _STALE_MAJOR)

            drifted, _tags = floor.scan({"docs/reference/cli.md": path})
            self.assertEqual([("docs/reference/cli.md", 1, _STALE_MAJOR,
                               "shared tables on vanilla Postgres >= %d, no extensions" % _STALE_MAJOR)],
                             drifted)

            denied, _tags = floor.scan({"CHANGELOG.md": path})
            self.assertEqual([], denied, "the deny-list did not hold for an identical planted line")


if __name__ == "__main__":
    unittest.main()
