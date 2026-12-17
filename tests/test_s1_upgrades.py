"""0.0.31 S1 — every skills upgrade is one footprint, listed from its own header, triggered by its
own corpus, graded by its own gain tasks, and removable by one revert.

Cell 9: every upgrade reference carries `upgrade`/`host`/`nearest`/`why_not`/`load_when`, its host's
rendered SKILL.md lists it, and review pass files name disjoint finding classes. Cell 10: the
upgrade corpora pass the trigger gate. Cell 11 (dev tree only — it needs history): each upgrade
commit reverts cleanly (+ regenerate) and its id is then nowhere in a shipped file.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import _support  # noqa: F401
import _internal_subject as isub

ROOT = _support.REPO
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import skill_evals as SE                     # noqa: E402
from bench.ab import harness as H            # noqa: E402
from bench.g2 import conditions as C         # noqa: E402
from mokata import package_data_root         # noqa: E402
from mokata import skills as SK              # noqa: E402
from mokata.skill_upgrades import UPGRADE_KEYS, for_host, hosts_of, upgrade_files  # noqa: E402

SKILLS = str(package_data_root() / "skills")
#: The shipped surface an upgrade id must vanish from once reverted.
SHIPPED_ROOTS = ("src", "evals", "bench/ab/gain")


def prose_upgrades():
    """{id: text} for every prose upgrade: a `skills.py` constant named UPGRADE_<ID>."""
    return {"U-" + n[len("UPGRADE_U_"):].lower().replace("_", "-"): getattr(SK, n)
            for n in dir(SK) if n.startswith("UPGRADE_U_") and isinstance(getattr(SK, n), str)}


def all_upgrade_ids():
    return sorted({m["upgrade"] for _r, m in upgrade_files(SKILLS)} | set(prose_upgrades()))


class Cell9_EachUpgradeIsListedFromItsHeader(unittest.TestCase):

    def test_every_reference_header_is_complete_and_its_host_lists_it(self):
        for rel, meta in upgrade_files(SKILLS):
            with self.subTest(rel=rel):
                self.assertEqual(sorted(UPGRADE_KEYS), sorted(k for k in meta if k in UPGRADE_KEYS))
                for k in UPGRADE_KEYS:
                    self.assertTrue(meta[k], f"{rel}: empty `{k}`")
                for host in hosts_of(meta):
                    with open(os.path.join(SKILLS, host, "SKILL.md"), encoding="utf-8") as fh:
                        body = fh.read()
                    mine = [r for r, m in for_host(host, SKILLS) if m["upgrade"] == meta["upgrade"]]
                    self.assertTrue(mine and all(f"`{r}`" in body for r in mine),
                                    f"{host}/SKILL.md does not list {rel}")

    def test_the_renderer_itself_lists_each_upgrade_from_its_header(self):
        """The committed SKILL.md could list an upgrade the renderer no longer emits (a stale
        regenerate); render it now and read the listing line out of the renderer's own output."""
        from mokata.skill_anatomy import render_anatomy_md
        for rel, meta in upgrade_files(SKILLS):
            for host in hosts_of(meta):
                with self.subTest(rel=rel, host=host):
                    mine = [r for r, m in for_host(host, SKILLS) if m["upgrade"] == meta["upgrade"]]
                    out = render_anatomy_md(host)
                    for r in mine:
                        self.assertIn(f"- `{r}` — load when {meta['load_when'].rstrip('.')}.", out)
                    self.assertNotIn(meta["upgrade"], out, "the listing never shows the internal id")

    def test_review_pass_files_name_disjoint_finding_classes(self):
        seen = {}
        for rel, meta in for_host("review", SKILLS):
            for cls in (c.strip() for c in meta.get("finds", "").split(",") if c.strip()):
                self.assertNotIn(cls, seen, f"{rel} and {seen.get(cls)} both find {cls!r}")
                seen[cls] = rel

    def test_every_upgrade_has_a_corpus_and_gain_tasks_and_nothing_else_does(self):
        ids = all_upgrade_ids()
        _tasks, gain = H.load_gain()
        self.assertEqual(ids, sorted(SE.load_upgrades(_support.corpus_snapshot(_support.SHIPS))))
        self.assertEqual(ids, sorted(u for u in gain if u != "SX-5"))
        for uid in ids:
            kind = gain[uid]["kind"]
            self.assertEqual(1 if kind == "prose" else 3, len(gain[uid]["tasks"]), uid)


class Cell10_UpgradeCorporaTrigger(unittest.TestCase):

    def test_the_trigger_gate_is_green_for_every_upgrade(self):
        rep = SE.gate(_support.corpus_snapshot(_support.SHIPS))
        self.assertEqual([], [f.line() for f in rep.findings])

    def test_the_gate_reds_on_a_positive_the_host_does_not_rank(self):
        units = SE.load_units(_support.corpus_snapshot(_support.SHIPS))
        model = SE.Model(units)
        rep = SE.Report()
        d = tempfile.mkdtemp(prefix="s1-up-")
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        os.makedirs(os.path.join(d, SE.UPGRADES_DIR))
        import json
        with open(os.path.join(d, SE.UPGRADES_DIR, "X-1.json"), "w", encoding="utf-8") as fh:
            json.dump({"upgrade": "X-1", "host": "review",
                       "positive": ["Bake a sourdough loaf with a rye starter"] * 10,
                       "near_miss": ["Review my diff before I merge it now please"] * 10}, fh)
        SE.check_upgrades(units, {}, model, rep, d)
        codes = {f.check for f in rep.findings}
        self.assertIn("U3-upgrade-positive", codes)
        self.assertIn("U4-upgrade-near-miss", codes)


class Cell11_EachUpgradeRevertsAlone(unittest.TestCase):

    def test_each_upgrade_commit_reverts_cleanly_and_leaves_no_trace(self):
        if isub.tree_state(ROOT).kind != isub.TREE_DEV:
            self.skipTest("not a dev checkout")
        shallow = subprocess.run(["git", "-C", ROOT, "rev-parse", "--is-shallow-repository"],
                                 capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if shallow.stdout.strip() != "false":
            self.skipTest("a shallow or non-git checkout has no upgrade history")
        base = tempfile.mkdtemp(prefix="s1-revert-")
        self.addCleanup(shutil.rmtree, base, ignore_errors=True)
        for uid in all_upgrade_ids():
            with self.subTest(upgrade=uid):
                tree = os.path.join(base, uid)
                subprocess.run(["git", "-C", ROOT, "worktree", "add", "--detach", tree, "HEAD"],
                               capture_output=True, check=True, stdin=subprocess.DEVNULL)
                self.addCleanup(subprocess.run, ["git", "-C", ROOT, "worktree", "remove",
                                                 "--force", tree], capture_output=True)
                self.assertEqual([], C.revert_and_regenerate(tree, C.upgrade_commit(uid, ROOT)))
                files = subprocess.run(["git", "-C", tree, "ls-files", "--", *SHIPPED_ROOTS],
                                       capture_output=True, text=True).stdout.split()
                word = re.compile(r"(?<![\w-])" + re.escape(uid) + r"(?![\w-])")
                left = []
                for rel in files:
                    p = os.path.join(tree, rel)
                    if not os.path.isfile(p):
                        continue
                    with open(p, encoding="utf-8", errors="replace") as fh:
                        if word.search(fh.read()):
                            left.append(rel)
                self.assertEqual([], left, f"{uid} survives its own revert")


if __name__ == "__main__":
    unittest.main()
