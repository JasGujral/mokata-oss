"""0.0.31 S0 (MR-1..MR-6) — four skill merges, and nothing is lost in them.

  cell 1   every skill, command and domain the pinned v0.0.30 fixture names still answers;
           the catalog's declared aliases / entries are exactly the merge map, all in the fixture;
  cell 2   the fixture equals the tag (skip only on a shallow or non-git checkout; a full clone
           without the tag is RED, never a skip);
  cell 3   the MR-1 ledger: each of the 147 rule units has exactly one row and each row names a
           unit; `kept` / `reworded` text is present in a host file; `dropped` names its class;
  cell 3b  each host's listing text fits the cap; the RT-4 ceiling went DOWN;
  cell 4   `/mokata:bug` and `/mokata:optimize` are entries with their precondition and gate, are
           not model-invocable, and the hosts carry both entries;
  cell 6   every positive an absorbed unit had at the tag still ranks its host (or entry) top-3;
           bug / optimize keep >= 5 positives of their own, none shared with the host.
"""
import json
import os
import subprocess
import sys
import unittest

import _support
import _s0_fixtures as FX
from mokata import catalog
from mokata import domains as dk
from mokata import package_data_root

sys.path.insert(0, os.path.join(_support.REPO, "scripts"))
import skill_evals as SE  # noqa: E402

PKG = str(package_data_root())
SKILLS = os.path.join(PKG, "skills")
#: RT-4's recorded listing ceiling before the merges (H3R1's `route --record`).
CEILING_BEFORE_MERGES = 19500
#: `dropped` rows name one of these classes (and a reason after the colon).
DROP_CLASSES = ("rendered:", "duplicate-of:", "contradiction:")
MIN_KEPT_CHARS = 12


def _git(*args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    return subprocess.run(["git", "-C", _support.REPO, *args], capture_output=True, text=True,
                          env=env, encoding="utf-8")


def _history_state():
    """'ok' | 'shallow' | 'no-git' | 'no-tag'."""
    r = _git("rev-parse", "--is-shallow-repository")
    if r.returncode != 0:
        return "no-git"
    if r.stdout.strip() == "true":
        return "shallow"
    if _git("rev-parse", "-q", "--verify", f"refs/tags/{FX.TAG}").returncode != 0:
        return "no-tag"
    return "ok"


def tag_skip_reason(state):
    """The reason to skip, or None to run; a full clone without the tag RUNS (and reds)."""
    return {"shallow": "shallow checkout: the tag's history is not here",
            "no-git": "not a git checkout"}.get(state)


def _read(rel):
    with open(os.path.join(PKG, *rel.split("/")), encoding="utf-8") as fh:
        return fh.read()


def host_paths(host):
    """The files a host's units may live in: its SKILL.md, its references, the shared layer."""
    out = [f"skills/{host}/SKILL.md"]
    refs = os.path.join(SKILLS, host, "references")
    if os.path.isdir(refs):
        out += [f"skills/{host}/references/{f}" for f in _support.listdir(refs, _support.SHIPS)]
    shared = os.path.join(SKILLS, "_shared")
    if os.path.isdir(shared):
        out += [f"skills/_shared/{f}" for f in _support.listdir(shared, _support.SHIPS)]
    return out


def load_ledger(path=FX.LEDGER_FILE):
    rows = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.rstrip("\n").split("\t")
            parts += [""] * (5 - len(parts))
            rows.append(dict(zip(("unit", "status", "path", "text", "reason"), parts[:5])))
    return rows


def ledger_findings(units, rows, read=_read, paths=host_paths):
    """Every way the ledger fails to account for the units, both directions."""
    out = []
    by_id = {u["id"]: u for u in units}
    count = {}
    for r in rows:
        count[r["unit"]] = count.get(r["unit"], 0) + 1
        u = by_id.get(r["unit"])
        if u is None:
            out.append(f"row names no unit: {r['unit']}")
            continue
        if r["status"] not in ("kept", "reworded", "dropped"):
            out.append(f"{r['unit']}: status {r['status']!r}")
            continue
        if r["status"] == "dropped":
            if not r["reason"].startswith(DROP_CLASSES) or len(r["reason"].split(":", 1)[1].strip()) < 8:
                out.append(f"{r['unit']}: dropped without a class and a reason")
            elif r["reason"].startswith("duplicate-of:") and (
                    r["path"] not in paths(u["host"])
                    or len(FX.norm(r["text"])) < MIN_KEPT_CHARS
                    or FX.norm(r["text"]) not in FX.norm(read(r["path"]))):
                out.append(f"{r['unit']}: duplicate-of names text the host does not carry")
            continue
        if r["path"] not in paths(u["host"]):
            out.append(f"{r['unit']}: {r['path']} is not a {u['host']} file")
            continue
        text = u["text"] if r["status"] == "kept" else FX.norm(r["text"])
        if r["status"] == "reworded" and not r["reason"].strip():
            out.append(f"{r['unit']}: reworded without a reason")
        if len(text) < MIN_KEPT_CHARS:
            out.append(f"{r['unit']}: text too short to prove presence: {text!r}")
        elif text not in FX.norm(read(r["path"])):
            out.append(f"{r['unit']}: not in {r['path']}: {text[:70]!r}")
    for uid in by_id:
        if count.get(uid, 0) != 1:
            out.append(f"{uid}: {count.get(uid, 0)} ledger rows (exactly one)")
    return out


class Cell1_EveryOldNameStillAnswers(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.fx = FX.load_surface()
        cls.cat = catalog.load()

    def test_the_fixture_lists_are_not_empty(self):
        self.assertGreaterEqual(len(self.fx["skills"]), 30)
        self.assertGreaterEqual(len(self.fx["commands"]), 40)
        self.assertGreaterEqual(len(self.fx["domains"]), 14)

    def test_every_old_skill_and_command_resolves(self):
        for name in self.fx["skills"] + self.fx["commands"]:
            with self.subTest(name=name):
                self.assertIsNotNone(catalog.resolve(name, self.cat), name)
                self.assertIsNotNone(catalog.resolve(f"/mokata:{name}", self.cat), name)

    def test_every_old_domain_routes(self):
        dk.require_known(self.fx["domains"])
        for d in self.fx["domains"]:
            with self.subTest(domain=d):
                self.assertTrue(os.path.isfile(os.path.join(SKILLS, dk.DOMAIN_REGISTRY[d].skill,
                                                            "SKILL.md")))

    def test_the_declared_keys_are_the_merge_map(self):
        declared = {}
        for name, u in self.cat["units"].items():
            for a in u["aliases"]:
                declared[a] = (name, "alias")
            if u.get("entry_of"):
                declared[name] = (u["entry_of"], "entry_of")
        self.assertEqual(FX.MERGES, declared)
        old = set(self.fx["skills"]) | set(self.fx["commands"])
        self.assertLessEqual(set(declared), old, "a declared alias/entry the old surface never had")

    def test_an_alias_resolves_to_its_host_and_an_entry_names_its_host(self):
        for name, (host, how) in FX.MERGES.items():
            with self.subTest(name=name):
                if how == "alias":
                    self.assertEqual(host, catalog.resolve(name, self.cat))
                else:
                    self.assertEqual(host, catalog.entry_of(name, self.cat))
                self.assertIn(host, catalog.hits(name, self.cat))

    def test_twenty_five_skills_ship(self):
        shipped = sorted(d for d in _support.listdir(SKILLS, _support.SHIPS)
                         if os.path.isfile(os.path.join(SKILLS, d, "SKILL.md")))
        self.assertEqual(25, len(shipped), shipped)
        for gone in FX.MERGES:
            self.assertNotIn(gone, shipped)


@unittest.skipIf(tag_skip_reason(_history_state()), tag_skip_reason(_history_state()) or "")
class Cell2_TheFixtureIsTheTag(unittest.TestCase):

    def test_the_tag_is_present_in_a_full_clone(self):
        self.assertEqual("ok", _history_state(),
                         f"a full clone without {FX.TAG}: the old surface cannot be checked")

    def test_the_surface_fixture_equals_the_tag(self):
        self.assertEqual(FX.surface(FX.TAG), FX.load_surface())

    def test_the_units_fixture_equals_the_tag(self):
        self.assertEqual(FX.units(FX.TAG), FX.load_units())

    def test_the_tag_is_pinned_not_described(self):
        with open(FX.__file__, encoding="utf-8") as fh:
            self.assertNotIn("describe", fh.read().split('"""', 2)[2])


class Cell2_TheSkipIsNarrow(unittest.TestCase):

    def test_a_missing_tag_in_a_full_clone_is_never_skipped(self):
        self.assertIsNone(tag_skip_reason("no-tag"))
        self.assertIsNone(tag_skip_reason("ok"))
        self.assertTrue(tag_skip_reason("shallow"))
        self.assertTrue(tag_skip_reason("no-git"))


class Cell3_NothingIsLostInAMerge(unittest.TestCase):

    def test_the_unit_counts_are_the_ones_measured(self):
        units = FX.load_units()
        got = {}
        for u in units:
            got[u["skill"]] = got.get(u["skill"], 0) + 1
        self.assertEqual(FX.UNIT_COUNTS, got)
        self.assertEqual(147, len(units))

    def test_the_ledger_accounts_for_every_unit_both_ways(self):
        self.assertEqual([], ledger_findings(FX.load_units(), load_ledger()))

    def test_a_planted_dropped_unit_reds(self):
        units = FX.load_units()
        rows = load_ledger()
        kept = next(r for r in rows if r["status"] == "kept")
        real = _read

        def read(rel):
            text = real(rel)
            u = next(x for x in units if x["id"] == kept["unit"])
            return FX.norm(text).replace(u["text"], "")
        self.assertTrue(ledger_findings(units, rows, read=read))

    def test_a_stale_row_and_a_missing_row_red(self):
        units, rows = FX.load_units(), load_ledger()
        self.assertTrue(ledger_findings(units, rows + [dict(rows[0], unit="bug:para:99")]))
        self.assertTrue(ledger_findings(units, rows[1:]))

    def test_a_dropped_row_without_a_class_reds(self):
        units, rows = FX.load_units(), load_ledger()
        bad = [dict(r, status="dropped", reason="x") if i == 0 else r for i, r in enumerate(rows)]
        self.assertTrue(ledger_findings(units, bad))


class Cell3b_TheListingShrank(unittest.TestCase):

    def test_each_host_listing_fits_the_cap(self):
        units = SE.load_units(_support.corpus_snapshot(_support.SHIPS))
        for host in ("debug", "performance", "security", "ship"):
            with self.subTest(host=host):
                self.assertLessEqual(len(units[host].listing), SE.LISTING_CAP)

    def test_the_rt4_ceiling_went_down(self):
        rec = SE.load_floor(_support.corpus_snapshot(_support.SHIPS))["listing"]
        self.assertLess(rec["chars"], CEILING_BEFORE_MERGES)
        for gone in FX.MERGES:
            self.assertNotIn(gone, rec["units"])


class Cell4_TheEntriesCarryTheirPrecondition(unittest.TestCase):

    def test_bug_is_entry_r_with_its_precondition_and_gate(self):
        md = _read("templates/commands/bug.md")
        fm = md.split("\n---", 1)[0]
        self.assertNotIn("when_to_use:", fm)
        self.assertIn("disable-model-invocation: true", fm)
        self.assertIn("entry_of: debug", fm)
        for s in ("Entry R", "a user-provided reproducer (hard input)", "reproducer-required",
                  "STOP", "Entry F"):
            self.assertIn(s, md)

    def test_optimize_is_entry_l_with_its_precondition_and_gate(self):
        md = _read("templates/commands/optimize.md")
        fm = md.split("\n---", 1)[0]
        self.assertNotIn("when_to_use:", fm)
        self.assertIn("disable-model-invocation: true", fm)
        self.assertIn("entry_of: performance", fm)
        for s in ("Entry L", "a way to measure before and after, and a green suite",
                  "measure-first", "STOP"):
            self.assertIn(s, md)

    def test_the_entries_are_not_model_invocable(self):
        units = catalog.load()["units"]
        for name in ("bug", "optimize"):
            self.assertFalse(units[name]["model_invocable"], name)

    def test_the_hosts_carry_both_entries(self):
        debug = _read("skills/debug/SKILL.md")
        perf = _read("skills/performance/SKILL.md")
        for s in ("Entry R", "Entry F", "/mokata:bug"):
            self.assertIn(s, debug)
        for s in ("Entry L", "Entry D", "/mokata:optimize"):
            self.assertIn(s, perf)

    def test_no_host_contradicts_itself(self):
        debug = _read("skills/debug/SKILL.md")
        self.assertNotIn("Do NOT engage without a reproducer", debug)
        perf = _read("skills/performance/SKILL.md")
        self.assertNotIn("whose cost you have not first measured", perf)
        self.assertIn("Do NOT keep a change whose cost was not measured before and after", perf)


@unittest.skipIf(tag_skip_reason(_history_state()) or _history_state() == "no-tag",
                 "needs the tag's corpus")
class Cell6_OldPositivesStillLand(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        snap = _support.corpus_snapshot(_support.SHIPS)
        cls.units = SE.load_units(snap)
        cls.model = SE.Model(cls.units)
        cls.corpus = SE.load_corpus(snap)

    def test_every_tag_positive_ranks_its_host_or_entry(self):
        misses = []
        for name, (host, _how) in FX.MERGES.items():
            old = json.loads(_git("show", f"{FX.TAG}:evals/skill_triggers/corpus/{name}.json").stdout)
            for p in old["positive"]:
                ranked = [n for n, _s in self.model.ranking(p)[:3]]
                if host not in ranked and name not in ranked:
                    misses.append(f"{name}->{host}: {p!r} top3={ranked}")
        self.assertEqual([], misses)

    def test_the_entries_keep_their_own_positives(self):
        for name, host in (("bug", "debug"), ("optimize", "performance")):
            own = self.corpus[name]["positive"]
            self.assertGreaterEqual(len(own), 5)
            self.assertFalse(set(own) & set(self.corpus[host]["positive"]))


if __name__ == "__main__":
    unittest.main()
