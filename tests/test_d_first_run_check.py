"""0.0.30 lane D (§3f; matrix rows 19 and 22) — the five-minute exit criterion's grader, and the
measured costs.

`scripts/first_run_check.py` runs the README's install block on a clean runner and records what
happened; `grade()` decides. The grader is a pure function over that record, so every way the check
can lie is planted here without a network, a Claude Code or a clock:

  * an UNNAMED substitution — a step that ran something other than the README line, without one of
    the two named substitutions (marketplace source → checkout path; the checkout's wheel through
    find-links) accounting for the difference — reds; so does any substitution in `published` mode;
  * 301 s to the tour, the measured download excluded, reds on Linux and Windows; macOS records;
  * a tour whose caller line, re-read from disk, holds no call reds, and so does a tour that names a
    symbol the fixture does not define;
  * one registry-error retry is allowed and RECORDED; a second, or an unexplained one, reds;
  * a closing block that says BUILT (not BUILDING) reds: the PR fixture is sized so the background
    build is still running when setup ends.

`CostsMeasured` keeps `fixes.COSTS` (what every message says) equal to
`tests/data/first_run_measured.json` (what was measured).
"""

import _support  # noqa: F401  (puts src/ on the path)
from mokata.repo_paths import name_of  # noqa: E402

import copy
import json
import os
import re
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import first_run_check as FRC  # noqa: E402
from mokata import fixes  # noqa: E402
import _workflow_pins as wp  # noqa: E402

SETUP_MD = os.path.join(ROOT, "src", "mokata", "templates", "commands", "setup.md")
MEASURED = os.path.join(ROOT, "tests", "data", "first_run_measured.json")

PLUGIN_ROOT = "/runner/plugins/mokata"
LAUNCHER = "/runner/plugins/mokata/src/mokata/hooks/mokata-launch"   # PLUGIN_ROOT's, POSIX-spelled
CHECKOUT = "/runner/work/mokata"
DIST = "/runner/tmp/dist"
DIGEST = "0123456789ab"
TOUR = ("mokata · tour — on this repository (read-only; nothing is written)\n\n"
        "1) Callers — `apply_discount` (src/pricing.py:1), changed recently, is called 3 time(s) "
        "from 3 other file(s):\n"
        "    src/orders_001.py:4      return apply_discount(sum(items), 0.1)\n"
        "    src/orders_002.py:4      return apply_discount(sum(items), 0.1)\n"
        "    [lexical floor — setup starts the code graph's build in the background]\n")
CLOSING = ("  code graph: building in the background (about 18 s, ~90 MB on disk); `mokata doctor` "
           "and the IDE show progress, and the lexical floor answers meanwhile")
DISK = {("src/orders_001.py", 4): "    return apply_discount(sum(items), 0.1)",
        ("src/orders_002.py", 4): "    return apply_discount(sum(items), 0.1)"}


def _setup_md():
    with open(SETUP_MD, encoding="utf-8") as fh:
        return fh.read()


def _read_line(path, line):
    return DISK.get((path, line))


def _plugin_record(**over):
    """A record of a passing PR-gate run on Linux, built the way `run_plugin_route` builds one."""
    lines = FRC.expected_install_block(listed=False)
    subs = [FRC.substitution("marketplace-source", "JasGujral/mokata-oss", CHECKOUT),
            FRC.substitution("find-links", None, DIST, env="UV_FIND_LINKS")]
    steps = []
    for line in lines[:-1]:
        argv, env = FRC.apply_substitutions(FRC.translate(line), subs)
        steps.append({"readme": line, "argv": argv, "env": env})
    preview, apply_ = FRC.expand_setup(_setup_md(), FRC.ROUTE_PLUGIN, "full", root=PLUGIN_ROOT,
                                       digest=DIGEST)
    _a, sub_env = FRC.apply_substitutions([], subs)
    for step in (preview, apply_):
        step["env"] = dict(step["env"], **sub_env)
    rec = {"route": FRC.ROUTE_PLUGIN, "mode": "pr", "os": "linux", "readme_lines": lines,
           "substitutions": subs, "steps": steps,
           "setup_steps": [dict(preview, readme=FRC.SETUP_LINE), dict(apply_, readme=FRC.SETUP_LINE)],
           "plugin_root": PLUGIN_ROOT, "digest": DIGEST,
           "seconds_download": 40.0, "bytes_download": 400_000_000, "seconds_setup": 30.0,
           "seconds_to_tour": 120.0, "retries": 0, "retry_reasons": [],
           "tour": TOUR, "closing": CLOSING,
           "fixture_symbols": ["apply_discount", "formatInvoice", "ValidateOrder"]}
    rec.update(over)
    return rec


def _grade(rec, expected=None):
    return FRC.grade(rec, expected_lines=expected or FRC.expected_install_block(listed=False),
                     setup_md=_setup_md(), read_line=_read_line)


class Grader(unittest.TestCase):
    """Row 19."""

    def test_a_faithful_pr_run_passes(self):
        v = _grade(_plugin_record())
        self.assertEqual([], v.failures)
        self.assertTrue(v.ok)

    def test_an_unnamed_substitution_reds(self):
        rec = _plugin_record()
        rec["steps"][0]["argv"] = ["claude", "plugin", "marketplace", "add", "/somewhere/else"]
        v = _grade(rec)
        self.assertFalse(v.ok)
        self.assertTrue(any("unnamed substitution" in f for f in v.failures), v.failures)

    def test_a_substitution_with_a_name_outside_the_two_reds(self):
        rec = _plugin_record()
        rec["substitutions"] = rec["substitutions"] + [
            FRC.substitution("pin-override", "mokata@mostack", "mokata@elsewhere")]
        self.assertFalse(_grade(rec).ok)

    def test_an_extra_env_var_on_a_step_is_an_unnamed_substitution(self):
        rec = _plugin_record()
        rec["steps"][1]["env"] = dict(rec["steps"][1]["env"], UV_INDEX_URL="https://mirror")
        v = _grade(rec)
        self.assertTrue(any("unnamed substitution" in f for f in v.failures), v.failures)

    def test_published_mode_allows_no_substitution(self):
        self.assertFalse(_grade(_plugin_record(mode="published")).ok)

    def test_a_readme_block_other_than_the_listing_render_reds(self):
        rec = _plugin_record()
        rec["readme_lines"] = rec["readme_lines"][:-1]
        self.assertFalse(_grade(rec).ok)

    def test_the_readme_block_is_compared_on_its_own(self):
        """r2 M5 (V19) — a faithful run of a README block that is NOT the one the listing renders
        reds on the README comparison itself: every step is self-consistent, so nothing else can
        see it."""
        rec = _plugin_record()
        expected = list(FRC.expected_install_block(listed=False)) + ["claude plugin list"]
        v = _grade(rec, expected=expected)
        self.assertFalse(v.ok)
        self.assertEqual(1, len(v.failures), v.failures)
        self.assertIn("is not the expected", v.failures[0])

    def test_the_setup_step_is_read_from_setup_md(self):
        rec = _plugin_record()
        rec["setup_steps"][1]["argv"] = [a for a in rec["setup_steps"][1]["argv"] if a != "--plan"]
        self.assertFalse(_grade(rec).ok)

    def test_301_seconds_excluding_the_download_reds_on_linux_and_windows(self):
        for os_name in ("linux", "windows"):
            with self.subTest(os=os_name):
                v = _grade(_plugin_record(os=os_name, seconds_download=99.0, seconds_to_tour=400.0))
                self.assertFalse(v.ok)
                self.assertTrue(any("301" in f for f in v.failures), v.failures)
                self.assertTrue(_grade(_plugin_record(os=os_name, seconds_download=100.0,
                                                      seconds_to_tour=400.0)).ok)

    def test_the_download_is_excluded_not_ignored(self):
        self.assertTrue(_grade(_plugin_record(seconds_download=250.0, seconds_to_tour=540.0)).ok)
        self.assertFalse(_grade(_plugin_record(seconds_download=0.0, seconds_to_tour=540.0)).ok)

    def test_macos_records_and_does_not_gate(self):
        v = _grade(_plugin_record(os="macos", seconds_download=0.0, seconds_to_tour=900.0))
        self.assertTrue(v.ok)
        self.assertTrue(any("record only" in n for n in v.notes), v.notes)

    def test_a_missing_clock_reds(self):
        rec = _plugin_record()
        del rec["seconds_to_tour"]
        self.assertFalse(_grade(rec).ok)

    def test_a_caller_line_with_no_call_on_disk_reds(self):
        rec = _plugin_record()
        disk = {k: "    # apply_discount is mentioned, not called" for k in DISK}
        v = FRC.grade(rec, expected_lines=FRC.expected_install_block(listed=False),
                      setup_md=_setup_md(), read_line=lambda p, n: disk.get((p, n)))
        self.assertFalse(v.ok)
        self.assertTrue(any("no real caller" in f for f in v.failures), v.failures)

    def test_a_tour_naming_a_symbol_the_fixture_lacks_reds(self):
        self.assertFalse(_grade(_plugin_record(fixture_symbols=["something_else"])).ok)

    def test_a_tour_with_no_callers_reds(self):
        tour = TOUR.split("1) Callers")[0] + "1) Callers — no function changed recently is called\n"
        self.assertFalse(_grade(_plugin_record(tour=tour)).ok)

    def test_one_registry_retry_is_allowed_and_recorded(self):
        v = _grade(_plugin_record(retries=1, retry_reasons=["error: Failed to fetch: 503 "
                                                            "Service Unavailable"]))
        self.assertTrue(v.ok, v.failures)
        self.assertTrue(any("retr" in n for n in v.notes), v.notes)

    def test_two_retries_or_an_unexplained_one_red(self):
        self.assertFalse(_grade(_plugin_record(retries=2, retry_reasons=[
            "Failed to fetch: 503", "Failed to fetch: 503"])).ok)
        self.assertFalse(_grade(_plugin_record(retries=1, retry_reasons=[])).ok)
        self.assertFalse(_grade(_plugin_record(retries=1, retry_reasons=[
            "error: No solution found when resolving dependencies"])).ok)

    def test_a_closing_block_that_says_built_reds(self):
        self.assertFalse(_grade(_plugin_record(
            closing="  code graph: built — structural answers come from it now")).ok)

    def test_the_grade_is_pure(self):
        rec = _plugin_record()
        before = copy.deepcopy(rec)
        _grade(rec)
        self.assertEqual(before, rec)


class SetupExpansion(unittest.TestCase):
    """§3f.2 / refute L2: `/mokata:setup full` expands to setup.md's own preview → --yes pair."""

    def test_the_plugin_pair_is_the_templates_text(self):
        preview, apply_ = FRC.expand_setup(_setup_md(), FRC.ROUTE_PLUGIN, "full", root=PLUGIN_ROOT,
                                           digest=DIGEST)
        self.assertEqual({"MOKATA_VIA_PLUGIN": "1"}, preview["env"])
        self.assertEqual(["sh", LAUNCHER, "setup", "claude",
                          "--mode", "full", "--plugin", "--preview", "--path", "."],
                         preview["argv"])
        self.assertEqual(preview["argv"][:7] + ["--yes", "--plan", DIGEST, "--path", "."],
                         apply_["argv"])

    def test_the_cli_pair_is_the_templates_text(self):
        preview, apply_ = FRC.expand_setup(_setup_md(), FRC.ROUTE_CLI, "full")
        self.assertEqual(["mokata", "setup", "claude", "--mode", "full", "--preview", "--path",
                          "."], preview["argv"])
        self.assertEqual(["mokata", "setup", "claude", "--mode", "full", "--yes", "--path", "."],
                         apply_["argv"])

    def test_a_changed_template_changes_the_expansion(self):
        text = _setup_md().replace("--plugin --preview --path .", "--plugin --preview --path ./x")
        preview, _ = FRC.expand_setup(text, FRC.ROUTE_PLUGIN, "full", root=PLUGIN_ROOT,
                                      digest=DIGEST)
        self.assertEqual("./x", preview["argv"][-1])

    def test_a_template_without_the_pair_is_refused(self):
        with self.assertRaises(FRC.ReadmeShapeError):
            FRC.expand_setup("# setup\n\nnothing to run\n", FRC.ROUTE_PLUGIN, "full",
                             root=PLUGIN_ROOT, digest=DIGEST)

    def test_the_digest_is_read_from_the_preview(self):
        out = "plan text\n\nplan 89abcdef0123 — nothing was written. Apply exactly this plan " \
              "with --yes --plan 89abcdef0123\n"
        self.assertEqual("89abcdef0123", FRC.digest_of(out))
        self.assertIsNone(FRC.digest_of("no plan line"))


class Pieces(unittest.TestCase):
    def test_translate_runs_an_in_app_plugin_command_headless_and_parses_with_shlex(self):
        self.assertEqual(["claude", "plugin", "install", "mokata@mostack"],
                         FRC.translate("/plugin install mokata@mostack"))
        self.assertEqual(["uv", "tool", "install", "mokata[full]"],
                         FRC.translate('uv tool install "mokata[full]"'))
        self.assertEqual(["echo", "a;", "rm", "-rf", "x"], FRC.translate("echo 'a;' rm -rf x"))

    def test_registry_errors_are_told_from_resolution_errors(self):
        for text in ("error: Failed to fetch: `https://pypi.org/simple/x/`", "HTTP status server "
                     "error (503 Service Unavailable)", "Connection reset by peer",
                     "error sending request for url"):
            self.assertTrue(FRC.is_registry_error(text), text)
        for text in ("No solution found when resolving dependencies", "Permission denied", ""):
            self.assertFalse(FRC.is_registry_error(text), text)

    def test_the_tour_is_parsed_into_a_name_and_its_caller_rows(self):
        name, rows = FRC.parse_tour(TOUR)
        self.assertEqual("apply_discount", name)
        self.assertEqual([("src/orders_001.py", 4), ("src/orders_002.py", 4)], rows)
        self.assertEqual((None, []), FRC.parse_tour("nothing"))

    def test_transfer_phrase_at_25_mbps(self):
        self.assertEqual("≈2 min at 25 Mbps", FRC.transfer_phrase(400_000_000))
        self.assertEqual("≈10 s at 25 Mbps", FRC.transfer_phrase(30_000_000))

    def test_pylock_bytes_take_one_wheel_per_package_for_this_platform(self):
        toml = ('lock-version = "1.0"\n\n'
                '[[packages]]\nname = "a"\nversion = "1"\n'
                'wheels = [\n'
                '  { name = "a-1-cp312-cp312-manylinux_2_17_x86_64.whl", size = 100 },\n'
                '  { name = "a-1-cp312-cp312-macosx_11_0_arm64.whl", size = 90 },\n'
                '  { name = "a-1-cp312-cp312-win_amd64.whl", size = 80 },\n]\n\n'
                '[[packages]]\nname = "b"\nversion = "2"\n'
                'wheels = [{ name = "b-2-py3-none-any.whl", size = 7 }]\n\n'
                '[[packages]]\nname = "c"\nversion = "3"\nsdist = { name = "c-3.tar.gz", '
                'size = 5 }\n')
        self.assertEqual((107, ["c"]), FRC.pylock_bytes(toml, "linux"))
        self.assertEqual((97, ["c"]), FRC.pylock_bytes(toml, "macos"))
        self.assertEqual((87, ["c"]), FRC.pylock_bytes(toml, "windows"))


@unittest.skipUnless(shutil.which("git"), "the fixture is a git repository; no git on PATH")
class Fixture(unittest.TestCase):
    """§3f.8: a generated ~600-file Python + TS + Go repo with real call edges."""

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="mk-d-frc-fixture-")
        cls.addClassCleanup(shutil.rmtree, cls.work, True)
        cls.repo = os.path.join(cls.work, "repo")
        cls.symbols = FRC.make_fixture(cls.repo, files=FRC.PR_FIXTURE_FILES)

    def test_it_is_about_six_hundred_files_in_three_languages(self):
        found = []
        for d, _dirs, names in os.walk(self.repo):
            found += [os.path.splitext(n)[1] for n in names]
        self.assertEqual(FRC.PR_FIXTURE_FILES, len(found))
        self.assertEqual({".py", ".ts", ".go"}, set(found))

    def test_every_named_symbol_is_defined_once_and_called_from_other_files(self):
        for sym in self.symbols:
            defs, callers = 0, set()
            for d, _dirs, names in os.walk(self.repo):
                for n in names:
                    p = os.path.join(d, n)
                    with open(p, encoding="utf-8") as fh:
                        text = fh.read()
                    if re.search(r"(def|function|func) %s\(" % sym, text):
                        defs += 1
                    elif re.search(r"\b%s\(" % sym, text):
                        callers.add(p)
            with self.subTest(symbol=sym):
                self.assertEqual(1, defs)
                self.assertGreater(len(callers), 100)

    def test_the_generator_is_deterministic(self):
        other = os.path.join(self.work, "again")
        self.assertEqual(self.symbols, FRC.make_fixture(other, files=FRC.PR_FIXTURE_FILES))
        a = sorted(str(name_of(os.path.join(d, n), self.repo))
                   for d, _x, ns in os.walk(self.repo) for n in ns)
        b = sorted(str(name_of(os.path.join(d, n), other)) for d, _x, ns in os.walk(other)
                   for n in ns)
        self.assertEqual(a, b)


class Workflows(unittest.TestCase):
    """§3f.2-3: the first-run step on the plugin route (Linux, Windows, macOS) and on install-e2e's
    uv-tool legs; the release-time `published` dispatch input."""

    def _wf(self, name):
        with open(os.path.join(ROOT, ".github", "workflows", name), encoding="utf-8") as fh:
            return wp.safe_load(fh.read(), "read the first-run workflow steps")

    def _runs(self, job):
        return [s.get("run", "") for s in job["steps"]]

    def test_the_plugin_route_runs_the_check_on_three_oses_with_a_published_input(self):
        doc = self._wf("plugin-route.yml")
        on = doc.get("on", doc.get(True))
        self.assertIn("published", on["workflow_dispatch"]["inputs"])
        job = doc["jobs"]["plugin"]
        self.assertEqual({"ubuntu-latest", "windows-latest", "macos-latest"},
                         set(job["strategy"]["matrix"]["os"]))
        runs = [r for r in self._runs(job) if "scripts/first_run_check.py" in r]
        self.assertEqual(1, len(runs), "one first-run step")
        self.assertIn("--route plugin", runs[0])
        self.assertIn("inputs.published", json.dumps(job))

    def test_install_e2e_runs_the_cli_route_check_on_uv_tool(self):
        job = self._wf("install-e2e.yml")["jobs"]["install"]
        steps = [s for s in job["steps"] if "scripts/first_run_check.py" in s.get("run", "")]
        self.assertEqual(1, len(steps))
        self.assertIn("uv-tool", steps[0].get("if", ""))
        self.assertIn("--route cli", steps[0]["run"])

    def test_the_paths_filter_triggers_on_the_readme_and_the_check(self):
        doc = self._wf("plugin-route.yml")
        on = doc.get("on", doc.get(True))
        paths = on["pull_request"]["paths"]
        for p in ("README.md", "scripts/first_run_check.py", "scripts/directory_listing.py"):
            self.assertIn(p, paths)


class CostsMeasured(unittest.TestCase):
    """Row 22: what every message says (`fixes.COSTS`) equals what was measured."""

    @classmethod
    def setUpClass(cls):
        with open(MEASURED, encoding="utf-8") as fh:
            cls.m = json.load(fh)

    def _mb(self, text):
        return int(re.search(r"~(\d+) MB", text).group(1))

    def test_the_file_says_who_may_change_it(self):
        self.assertIn("release bookend", self.m["status"])
        self.assertIn("provisional", self.m["status"])

    def test_the_sizes_agree(self):
        for key, size in (("full_install", fixes.FULL_INSTALL_SIZE),
                          ("plugin_env", fixes.PLUGIN_ENV_SIZE), ("model", fixes.MODEL_SIZE)):
            with self.subTest(key=key):
                mb = round(self.m[key]["bytes"] / 1_000_000)
                self.assertEqual("~%d MB" % mb, size)
        self.assertEqual(self._mb(fixes.COSTS["full-install"]), self._mb(fixes.FULL_INSTALL_SIZE))
        self.assertEqual(self._mb(fixes.COSTS["plugin-env"]), self._mb(fixes.PLUGIN_ENV_SIZE))
        self.assertEqual(self._mb(fixes.COSTS["model"]), self._mb(fixes.MODEL_SIZE))
        self.assertIn(fixes.PLUGIN_ENV_SIZE, fixes.FIRST_RUN_COST)

    def test_the_package_count_agrees(self):
        n = self.m["plugin_env"]["packages"]
        self.assertIn("about %d packages" % n, fixes.COSTS["plugin-env"])
        self.assertIn("about %d packages" % n, fixes.FIRST_RUN_COST)

    def test_the_build_rates_agree(self):
        from mokata.ide import firstrun
        for key, cost, s_rate, b_rate in (
                ("graph_build", "graph-build", firstrun.GRAPH_S_PER_FILE, firstrun.GRAPH_B_PER_FILE),
                ("meaning_build", "meaning-build", firstrun.MEANING_S_PER_FILE,
                 firstrun.MEANING_B_PER_FILE)):
            with self.subTest(key=key):
                row = self.m[key]
                self.assertIn("about %g s and %d KB" % (row["seconds_per_file"],
                                                       round(row["bytes_per_file"] / 1000)),
                              fixes.COSTS[cost])
                self.assertEqual(s_rate, row["seconds_per_file"])
                self.assertEqual(b_rate, row["bytes_per_file"])


if __name__ == "__main__":
    unittest.main()
