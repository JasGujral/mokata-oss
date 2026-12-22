"""0.0.32 P0I (doc 115 §4.2, §7 item 1): the `tsc --checkJs` CI job — pinned, hash-checked, outside the package tree,
and proved to red on every run.

  T1  `ci.yml` job `tsc`: `npm ci --ignore-scripts` on `requirements/tsc`, then `scripts/tsc_check.py`, then
      `scripts/tsc_check.py --prove-red`, with a timeout.
  T2  `requirements/tsc/package.json` pins `typescript` to one exact version; the lock pins the same version with a
      `sha512` integrity, and holds nothing else (one package: no platform binaries, no transitive tree).
  T3  no `package.json` and no `node_modules` anywhere under `src/` (SHIPS: an untracked one reds too).
  T4  the checked set is derived (`tsc_check.checked_set`): first-line `// @ts-check` + `types/**/*.d.ts`, vendor
      never; and every ES module (a non-classic file, `_js_lex.is_classic`) carries the header, so none is unchecked.
  T6  the mirror boundary of the install: `test_ide_installs_stay_off_the_mirror.py`.
  T7  no suppression comment (`@ts-ignore`, `@ts-expect-error`, `@ts-nocheck`) in the checked set.
The red proof itself runs in CI on every run (`--prove-red`); this module needs no Node.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import json
import os
import re
import sys
import tempfile
import unittest

import _js_lex
import _support
import _workflow_pins

ROOT = _support.REPO
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import tsc_check  # noqa: E402

TSC_DIR = os.path.join(ROOT, "requirements", "tsc")
STATIC = os.path.join(ROOT, "src", "mokata", "ide", "static")


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def _shipped():
    """What `tsc_check.shipped` reads from git, read here through the corpus door (SHIPS)."""
    return sorted("src/mokata/ide/static/" + rel for rel, _ in _support.iter_files(STATIC, corpus=_support.SHIPS))


class T1_TheJob(unittest.TestCase):
    def test_t1_ci_runs_the_install_the_check_and_the_red_proof_in_order(self):
        wf = _workflow_pins.safe_load(_read(".github", "workflows", "ci.yml"), "P0I tsc job")
        job = wf["jobs"]["tsc"]
        self.assertIsInstance(job.get("timeout-minutes"), int)
        runs = [s.get("run", "") for s in job["steps"]]
        want = ["npm ci --ignore-scripts", "python scripts/tsc_check.py", "python scripts/tsc_check.py --prove-red"]
        at = []
        for w in want:
            hits = [i for i, r in enumerate(runs) if w in r and (w != "python scripts/tsc_check.py"
                                                                    or "--prove-red" not in r)]
            self.assertTrue(hits, "the tsc job lost its step: %s" % w)
            at.append(hits[0])
        self.assertEqual(sorted(at), at, "install, then check, then prove")
        self.assertIn("--prefix requirements/tsc", runs[at[0]])

    def test_t1_the_options_are_the_contract(self):
        # The one source of compiler options. `checkJs` is pinned here because at run time it is redundant with the
        # `// @ts-check` header that selects the set (the pragma turns checking on per file): a live run alone cannot
        # see it switched off, so the contract the brief names (`tsc --noEmit --checkJs`, strict) is asserted directly.
        for key in ("allowJs", "checkJs", "noEmit", "strict"):
            self.assertIs(True, tsc_check.OPTIONS.get(key), "tsc option %s must be on" % key)
        self.assertEqual([], tsc_check.OPTIONS.get("types"))


class T2_PinnedAndHashChecked(unittest.TestCase):
    def test_t2_one_exact_version_with_its_sha512(self):
        man = json.loads(_read("requirements", "tsc", "package.json"))
        lock = json.loads(_read("requirements", "tsc", "package-lock.json"))
        self.assertTrue(man.get("private"))
        deps = {**man.get("dependencies", {}), **man.get("devDependencies", {})}
        self.assertEqual(["typescript"], list(deps))
        self.assertRegex(deps["typescript"], r"^\d+\.\d+\.\d+$", "an exact version, never a range")
        pkgs = {k: v for k, v in lock["packages"].items() if k}
        self.assertEqual(["node_modules/typescript"], list(pkgs), "one package: nothing transitive to audit")
        ts = pkgs["node_modules/typescript"]
        self.assertEqual(deps["typescript"], ts["version"])
        self.assertRegex(ts.get("integrity", ""), r"^sha512-[A-Za-z0-9+/=]{80,}$")
        self.assertTrue(ts["resolved"].startswith("https://registry.npmjs.org/typescript/-/typescript-"))


class T3_OutsideThePackageTree(unittest.TestCase):
    @staticmethod
    def offenders(rels):
        return sorted(r for r in rels if r.rsplit("/", 1)[-1] == "package.json" or "/node_modules/" in "/" + r)

    def test_t3_no_npm_manifest_or_install_under_src(self):
        rels = [rel for rel, _ in _support.iter_files(os.path.join(ROOT, "src"), corpus=_support.SHIPS)]
        self.assertTrue(rels)
        self.assertEqual([], self.offenders(rels))

    def test_t3_planted(self):
        self.assertEqual(["mokata/ide/static/node_modules/x/i.js", "mokata/ide/static/package.json"],
                         self.offenders(["mokata/ide/static/package.json", "mokata/ide/static/node_modules/x/i.js",
                                         "mokata/ide/static/app.js"]))


class T4_TheDerivedSet(unittest.TestCase):
    def test_t4_the_real_set_holds_the_registry_and_its_types(self):
        files = tsc_check.checked_set(ROOT, _shipped())
        self.assertIn("src/mokata/ide/static/registry.js", files)
        self.assertIn("src/mokata/ide/static/types/registry.d.ts", files)
        self.assertFalse([f for f in files if f.startswith(tsc_check.VENDOR)])

    def test_t4_planted_set(self):
        with tempfile.TemporaryDirectory() as root:
            plant = {
                "src/mokata/ide/static/a.js": "// @ts-check\nconst a = 1;\n",
                "src/mokata/ide/static/b.js": "const b = 1;\n// @ts-check\n",
                "src/mokata/ide/static/vendor/v.js": "// @ts-check\n",
                "src/mokata/ide/static/types/t.d.ts": "interface T {}\n",
                "src/mokata/ide/static/types/n.js": "const n = 1;\n",
            }
            for rel, text in plant.items():
                os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
                with open(os.path.join(root, rel), "w", encoding="utf-8") as fh:
                    fh.write(text)
            self.assertEqual(["src/mokata/ide/static/a.js", "src/mokata/ide/static/types/t.d.ts"],
                             tsc_check.checked_set(root, sorted(plant)))

    @staticmethod
    def unchecked_modules(entries):
        return sorted(rel for rel, text in entries if not _js_lex.is_classic(_js_lex.tokens(text))
                      and text.split("\n", 1)[0].strip() != tsc_check.HEADER)

    def test_t4_every_es_module_is_checked(self):
        entries = []
        for rel, ab in _support.iter_files(STATIC, corpus=_support.SHIPS):
            if rel.endswith(".js") and not rel.startswith("vendor/"):
                with open(ab, encoding="utf-8") as fh:
                    entries.append((rel, fh.read()))
        self.assertEqual([], self.unchecked_modules(entries))

    def test_t4_planted_module_without_the_header(self):
        self.assertEqual(["m.js"], self.unchecked_modules([("m.js", "export const x = 1;\n"),
                                                           ("ok.js", "// @ts-check\nexport const y = 1;\n"),
                                                           ("c.js", "window.z = 1;\n")]))


_TSC = tsc_check.tsc_argv(ROOT)


@unittest.skipUnless(_TSC, "the pinned TypeScript is not installed here (CI's `tsc` job runs this on every push)")
class T5_TheLiveCheck(unittest.TestCase):
    """Where `npm ci --prefix requirements/tsc` has run: the tree is clean, tsc reads exactly the derived set, and a
    planted error reds in every checked file. (Node spawned directly — no child walks the tree.)"""

    def test_t5_clean_exact_and_proved_red(self):
        files = tsc_check.checked_set(ROOT, _shipped())
        self.assertEqual([], tsc_check.strays(_TSC, ROOT, files))
        rc, out = tsc_check.run_tsc(_TSC, ROOT, files)
        self.assertEqual(0, rc, out)
        self.assertEqual([], tsc_check.prove_red(_TSC, ROOT, files))


class T7_NoSuppression(unittest.TestCase):
    SUPPRESS = re.compile(r"@ts-(?:ignore|expect-error|nocheck)\b")

    def test_t7_the_checked_set_suppresses_nothing(self):
        bad = []
        for rel in tsc_check.checked_set(ROOT, _shipped()):
            if self.SUPPRESS.search(_read(*rel.split("/"))):
                bad.append(rel)
        self.assertEqual([], bad)

    def test_t7_planted(self):
        self.assertTrue(self.SUPPRESS.search("// @ts-ignore\nconst a = 1;"))
        self.assertTrue(self.SUPPRESS.search("/* @ts-nocheck */"))


if __name__ == "__main__":
    unittest.main()
