"""0.0.32 M0 `SUITE-TRIM` — every test module has ONE tier, in ONE generated file, and the tiers select.

Business rules — what must be true for whoever opens a PR or cuts a release:
  * Every test module is `product` or `process`, in `tests/_suite_tiers.tsv` and nowhere else; the
    file is what `tests/_suite_tiers.py --write` produces, so it cannot be edited by hand (T1, T3).
  * A test that should go is DELETED, never skipped in place: a whole module or class skipped with no
    condition is red (T2).
  * A pull request runs exactly the product tier, all shards together; every other trigger runs both
    tiers (T4). An unclassified module is refused, never silently left out of the product tier.
  * The public-subset leg runs every shipped module, whatever its tier (T6).
  * A tier file checked out with CRLF line endings selects exactly what LF selects (T14).

The rules are graded on PLANTED trees through `_suite_tiers.check`, then once on the real tree.

SPDX-License-Identifier: Apache-2.0
"""

from __future__ import annotations

import ast
import importlib.util
import io
import os
import re
import shutil
import tempfile
import unittest

import _support
import _suite_tiers as T

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHARD_TESTS = os.path.join(ROOT, "scripts", "shard_tests.py")
CI_YML = os.path.join(ROOT, ".github", "workflows", "ci.yml")

PRODUCT_SRC = "import unittest\nimport _support\nfrom mokata import config\n\nclass A(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(config)\n"
PROCESS_SRC = "import unittest\nimport _support\n\nclass B(unittest.TestCase):\n    def test_b(self):\n        self.assertTrue(open('.github/workflows/ci.yml'))\n"


def _shard_tests():
    spec = importlib.util.spec_from_file_location("shard_tests_under_test", SHARD_TESTS)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _planted(**extra):
    files = {"tests/_support.py": "import mokata\n", "tests/test_p.py": PRODUCT_SRC, "tests/test_q.py": PROCESS_SRC}
    files.update(extra)
    return files


class TheTierFileIsGeneratedAndTrue(unittest.TestCase):
    """T1 — a module with no class, a class for a missing module, a hand edit: each a NAMED red."""

    def _check(self, files, text):
        return T.check(ROOT, committed_text=text, files=files)

    def test_t1_a_generated_file_on_its_own_tree_is_true(self):
        files = _planted()
        self.assertEqual(self._check(files, T.generate(ROOT, {}, files)), [])

    def test_t1_the_evidence_decides_the_tier(self):
        rows = T.evidence_rows(_planted())
        self.assertEqual(rows["test_p"][0], T.PRODUCT)
        self.assertEqual(rows["test_q"][0], T.PROCESS)

    def test_t1_a_module_reached_only_through_a_helper_or_another_test_is_product(self):
        files = _planted(**{"tests/_fixture.py": "from mokata import init\n",
                            "tests/test_h.py": "import _fixture\n",
                            "tests/test_t.py": "from test_p import A\n",
                            "tests/test_d.py": "import importlib\nm = importlib.import_module(name)\n"})
        rows = T.evidence_rows(files)
        for key in ("test_h", "test_t", "test_d"):
            with self.subTest(key=key):
                self.assertEqual(rows[key][0], T.PRODUCT, rows[key])

    def test_t1_a_module_with_no_row_is_named(self):
        files = _planted()
        text = T.generate(ROOT, {}, files)
        files["tests/test_new.py"] = PRODUCT_SRC
        self.assertIn("NO-ROW test_new", " ".join(self._check(files, text)))

    def test_t1_a_row_for_a_missing_module_is_named(self):
        files = _planted()
        text = T.generate(ROOT, {}, files)
        del files["tests/test_q.py"]
        self.assertIn("NO-MODULE test_q", " ".join(self._check(files, text)))

    def test_t1_a_hand_edit_the_generator_disagrees_with_is_named(self):
        files = _planted()
        text = T.generate(ROOT, {}, files).replace("test_p\tproduct", "test_p\tprocess")
        self.assertIn("HAND-EDIT test_p", " ".join(self._check(files, text)))

    def test_t1_rows_true_but_out_of_order_or_headerless_is_stale(self):
        """Every row right, the FILE wrong: reordered rows or a missing header is STALE, and only
        STALE — the one check that compares the file to what `--write` writes, byte for byte."""
        files = _planted()
        text = T.generate(ROOT, {}, files)
        head, rows = text.split("\n", 1)
        swapped = head + "\n" + "".join(reversed(rows.splitlines(True)))
        self.assertNotEqual(swapped, text)
        for planted in (swapped, rows):
            with self.subTest(planted=planted[:30]):
                found = self._check(files, planted)
                self.assertEqual([f.split(" ")[0] for f in found], ["STALE"], found)

    def test_t1_an_override_may_only_promote(self):
        files = _planted()
        text = T.generate(ROOT, {}, files)
        promoted = text.replace("test_q\tprocess\tsubject:.github\t", "test_q\tproduct\tsubject:.github\tguards a gate")
        self.assertEqual(self._check(files, promoted), [])
        demoted = text.replace("test_p\tproduct\timports:mokata\t", "test_p\tprocess\timports:mokata\tslow")
        self.assertIn("DEMOTION test_p", " ".join(self._check(files, demoted)))
        noop = text.replace("test_p\tproduct\timports:mokata\t", "test_p\tproduct\timports:mokata\twhy")
        self.assertIn("NO-OP test_p", " ".join(self._check(files, noop)))

    def test_t1_the_real_tier_file_is_true(self):
        self.assertEqual(T.check(), [])

    def test_t1_regenerating_an_unchanged_tree_is_a_no_op(self):
        with open(T.TIER_FILE, "rb") as fh:
            committed = fh.read().decode("utf-8").replace("\r\n", "\n")
        self.assertEqual(T.generate(ROOT, T.parse_tiers(committed)), committed)


class NothingIsSkippedInsteadOfDeleted(unittest.TestCase):
    """T2 — the skip-instead-of-delete dodge is red; a conditional skip (absent platform) is not."""

    DODGES = {
        "class decorator": "import unittest\n@unittest.skip('kept for reference')\nclass A(unittest.TestCase):\n    def test_a(self): pass\n",
        "module raise": "import unittest\nraise unittest.SkipTest('gone')\n",
        "setUpModule": "import unittest\ndef setUpModule():\n    raise unittest.SkipTest('gone')\n",
        "setUpClass": "import unittest\nfrom unittest import SkipTest\nclass A(unittest.TestCase):\n    @classmethod\n    def setUpClass(cls):\n        raise SkipTest('gone')\n",
    }

    def test_t2_each_dodge_is_named(self):
        for name, src in self.DODGES.items():
            with self.subTest(dodge=name):
                files = _planted(**{"tests/test_z.py": src})
                text = T.generate(ROOT, {}, files)
                self.assertIn("DODGE test_z", " ".join(T.check(ROOT, committed_text=text, files=files)))

    def test_t2_a_conditional_skip_is_not_a_dodge(self):
        src = ("import os, unittest\n@unittest.skipUnless(os.name == 'nt', 'Windows only')\n"
               "class A(unittest.TestCase):\n    @classmethod\n    def setUpClass(cls):\n"
               "        if os.name != 'nt':\n            raise unittest.SkipTest('needs Windows')\n")
        self.assertEqual(T.unconditional_skips(ast.parse(src)), [])


class OneHome(unittest.TestCase):
    """T3 — no second tier list beside the tier file (the deleted `tests/_fast.py RELEASE_AUDIT`)."""

    @staticmethod
    def typed_tier_lists(files, modules):
        """Every collection literal of 3+ strings, ALL of them test-module names, outside the one
        home: a tier list typed by hand somewhere else."""
        out = []
        for rel, src in files.items():
            if not rel.endswith(".py") or rel.endswith("/_suite_tiers.py"):
                continue
            for node in ast.walk(ast.parse(src)):
                if isinstance(node, (ast.Set, ast.List, ast.Tuple)):
                    vals = [e.value for e in node.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
                    if len(vals) >= 3 and len(vals) == len(node.elts) and all(v in modules for v in vals):
                        out.append("%s:%d" % (rel, node.lineno))
        return out

    def test_t3_a_planted_second_tier_list_is_red(self):
        files = _planted(**{"tests/_fast.py": "RELEASE_AUDIT = frozenset({'test_p', 'test_q', 'test_r'})\n",
                            "tests/test_r.py": PROCESS_SRC})
        mods = {k for k in T.evidence_rows(files)}
        self.assertEqual(self.typed_tier_lists(files, mods), ["tests/_fast.py:1"])

    def test_t3_the_real_tree_has_one_home(self):
        files = T._source_files(ROOT)
        mods = set(T.evidence_rows(files))
        self.assertEqual(self.typed_tier_lists(files, mods), [])
        self.assertFalse(os.path.exists(os.path.join(ROOT, "tests", "_fast.py")))


class TheTierSelects(unittest.TestCase):
    """T4 / T6 / T14 — the shards of a tier are exactly that tier; a PR runs the product tier; the
    public-subset leg runs everything shipped; CRLF selects what LF selects."""

    @classmethod
    def setUpClass(cls):
        cls.st = _shard_tests()
        cls.start = os.path.join(ROOT, "tests")
        cls.record = cls.st.load_record()
        cls.mods = sorted(n[:-3] for n in _support.listdir(cls.start, _support.SHIPS)
                          if n.startswith("test") and n.endswith(".py"))

    def test_t4_the_four_product_shards_are_exactly_the_product_tier(self):
        mods = self.mods
        product = self.st.select(mods, self.start, "product")
        shards, _p = self.st.plan(product, self.record, 4)
        self.assertEqual(sorted(m for s in shards for m in s), sorted(T.modules_of("product")))
        self.assertEqual(sum(len(s) for s in shards), len(set(m for s in shards for m in s)))
        process = self.st.select(mods, self.start, "process")
        self.assertEqual(sorted(product + process), sorted(mods))
        self.assertFalse(set(product) & set(process))

    def test_t4_an_unclassified_module_is_refused_never_dropped(self):
        with self.assertRaises(self.st.Unclassified) as cm:
            self.st.select(["test_not_classified_anywhere"], self.start, "product")
        self.assertIn("test_not_classified_anywhere", str(cm.exception))
        self.assertEqual(self.st.select(["test_not_classified_anywhere"], self.start, "all"),
                         ["test_not_classified_anywhere"])

    def test_t4_ci_picks_the_tier_by_trigger_alone(self):
        with io.open(CI_YML, encoding="utf-8") as fh:
            text = fh.read()
        expr = re.search(r"MOKATA_SUITE_TIER: \$\{\{ (.+) \}\}", text)
        self.assertIsNotNone(expr, "ci.yml no longer chooses the tier")
        self.assertEqual(expr.group(1), "(github.event_name == 'pull_request' && "
                         "!startsWith(github.head_ref, 'release/')) && 'product' || 'all'")
        self.assertRegex(text, r'shard_tests\.py run --shard \$\{\{ matrix\.shard \}\} --of 4 '
                               r'--tier "\$MOKATA_SUITE_TIER" -s tests -t tests')

    def test_t4_a_tier_is_a_selection_the_preflight_and_ci_must_share(self):
        """`--tier` decides WHICH TESTS RUN, so the invocation-parity check compares it: a preflight
        tier no CI trigger runs is RED; a variable is read as every tier its own text assigns."""
        import _invocation_parity as ip
        ci = ("    env:\n      T: ${{ (github.event_name == 'pull_request') && 'product' || 'all' }}\n"
              '    run: python scripts/shard_tests.py run --shard 1 --of 4 --tier "$T" -s tests -t tests\n')
        legs = ('  case "$leg" in\n    present) tier="all" ;;\n    absent)  tier="product" ;;\n  esac\n'
                '  "$py" scripts/shard_tests.py run --shard 1 --of 1 --tier "$tier" -s tests -t tests\n')
        self.assertEqual(sorted(i.tier for i in ip.invocations(legs, "release.sh")), ["all", "product"])
        self.assertEqual(sorted(i.tier for i in ip.invocations(ci, "ci.yml")), ["all", "product"])
        self.assertEqual(ip.resolve(legs, ci).verdict, ip.GREEN, ip.resolve(legs, ci).render())
        process = legs.replace('tier="product"', 'tier="process"')
        self.assertEqual(ip.resolve(process, ci).verdict, ip.RED)
        untiered_ci = "    run: python -m unittest discover -s tests -t tests\n"
        self.assertEqual(ip.resolve(legs, untiered_ci).verdict, ip.RED)
        unreadable = legs.replace('    present) tier="all" ;;\n    absent)  tier="product" ;;\n', "")
        self.assertEqual(ip.resolve(unreadable, ci).verdict, ip.RED)

    def test_t6_the_public_leg_selects_every_shipped_module(self):
        mods = self.mods
        costs = self.st.leg_costs(self.start, self.record, mods)
        median_free = {m: self.record["modules"].get(m, 0.0) for m in mods}
        self.assertGreaterEqual(costs["public"], sum(median_free.values()))
        self.assertEqual(self.st.select(mods, self.start, "all"), sorted(mods))

    def test_t14_crlf_selects_what_lf_selects(self):
        tmp = tempfile.mkdtemp(prefix="m0-crlf-")
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(T.TIER_FILE, "rb") as fh:
            raw = fh.read()
        crlf = os.path.join(tmp, "_suite_tiers.tsv")
        with open(crlf, "wb") as fh:
            fh.write(raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        for tier in ("product", "process", "all"):
            with self.subTest(tier=tier):
                self.assertEqual(T.modules_of(tier, crlf), T.modules_of(tier))
        self.assertEqual(T.check(committed_text=raw.replace(b"\n", b"\r\n").decode("utf-8")), [])


if __name__ == "__main__":
    unittest.main()
