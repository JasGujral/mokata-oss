"""0.0.32 M0 — the cut's preflight runs as LEGS: cheapest first, each resumed only on its own record,
the process tier once, and a CI run cancelled for runner capacity re-run once by itself.

Business rules — what must be true for whoever cuts a release:
  * T5  The process tier runs once per cut, in the `present` leg; a HEAD at which that leg has
        neither run green nor a PROVEN record is never tagged.
  * T6  The public-subset leg runs every shipped module: no tier, no pattern narrows it.
  * T7  A leg is skipped only on a record for exactly its key (sha, leg, tier file, interpreter,
        jsonschema state; the mirror's tags for `public`). Another sha / tier file / environment
        runs it; an unreadable or not-success record runs it and says so. The description fits a
        GitHub status (<=140 characters).
  * T8  The legs run in ascending derived cost; nobody types the order.
  * T9  A CI run red ONLY because jobs never got a runner is re-run ONCE, automatically, and its
        re-run is then judged like any run.
  * T10 A job cancelled by its own timeout, a cancel beside a failure, a second cancellation, or a
        job list that cannot be read whole stops the cut and says which.

`release.sh` EXECUTES a release when sourced, so its functions are extracted (`_release_retry`) and
driven alone, against a fake `gh` where they read GitHub.

SPDX-License-Identifier: Apache-2.0
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import shutil
import subprocess
import tempfile
import unittest

import _support
import _hermetic_git
import _release_retry as RR

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RELEASE_SH = os.path.join(ROOT, "scripts", "release.sh")


def _read(path):
    with io.open(path, encoding="utf-8") as fh:
        return fh.read()


def _modules():
    """The top-level test modules, listed through the door (a `scripts/` helper never walks the repo
    inside a test)."""
    return sorted(n[:-3] for n in _support.listdir(os.path.join(ROOT, "tests"), _support.SHIPS)
                  if n.startswith("test") and n.endswith(".py"))


def _funcs(tmp, names):
    text = _read(RELEASE_SH)
    path = os.path.join(tmp, "funcs.sh")
    with io.open(path, "w", encoding="utf-8") as fh:
        for n in names:
            body = RR.shell_function_source(text, n)
            assert body, "%s is not in release.sh" % n
            fh.write(body + "\n")
    return path


def _bash(funcs, expr, cwd=None, env=None):
    proc = subprocess.run(_support.bash_argv("-c", "source '%s'; %s" % (_support.as_posix(funcs), expr)),
                          cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    return proc


@unittest.skipUnless(os.path.exists(RELEASE_SH), "release.sh is dev-only, excluded from the public mirror")
@unittest.skipUnless(shutil.which("bash") and os.name != "nt", "needs a POSIX bash")
class T7ALegResumesOnlyOnItsOwnKey(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="m0-legs-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.funcs = _funcs(self.tmp, ("leg_description", "leg_record_state", "leg_jsonschema", "leg_key"))
        self.repo = os.path.join(self.tmp, "repo")
        self.mirror = os.path.join(self.tmp, "mirror")
        env = _hermetic_git.git_env()
        for d in (self.repo, self.mirror):
            os.makedirs(os.path.join(d, "tests"))
            subprocess.run(["git", "init", "-q", d], check=True, env=env)
        with io.open(os.path.join(self.repo, "tests", "_suite_tiers.tsv"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("test_a\tproduct\timports:mokata\t\n")
        self._commit(self.repo, "one")
        self._commit(self.mirror, "seed")
        subprocess.run(["git", "-C", self.mirror, "tag", "v0.0.1"], check=True, env=env)
        self.pybin = os.path.join(self.tmp, "py")
        os.makedirs(self.pybin)

    def _commit(self, d, msg):
        env = _hermetic_git.git_env()
        subprocess.run(["git", "-C", d, "add", "-A"], check=True, env=env)
        subprocess.run(["git", "-C", d, "commit", "-q", "--allow-empty", "-m", msg], check=True, env=env)
        return subprocess.run(["git", "-C", d, "rev-parse", "HEAD"], check=True, env=env,
                              capture_output=True, text=True).stdout.strip()

    def _python(self, version):
        path = os.path.join(self.pybin, "python-" + version)
        with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("#!/usr/bin/env bash\necho %s\n" % version)
        os.chmod(path, 0o755)
        return path

    def desc(self, leg, python="3.12.13"):
        env = {**_hermetic_git.git_env(), "PYTHON": self._python(python), "PUB_CHECKOUT": self.mirror}
        sha = subprocess.run(["git", "-C", self.repo, "rev-parse", "HEAD"], capture_output=True, text=True,
                             env=env).stdout.strip()
        proc = _bash(self.funcs, 'leg_description %s "$(leg_key %s %s)" %s' % (leg, leg, sha, sha),
                     cwd=self.repo, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip()

    def state(self, rc, state, have, want):
        return _bash(self.funcs, "leg_record_state '%s' '%s' '%s' '%s'" % (rc, state, have, want)).stdout.strip()

    def test_t7_the_same_key_is_proven(self):
        d = self.desc("present")
        self.assertEqual(self.state(0, "success", d, self.desc("present")), "PROVEN")
        self.assertLessEqual(len(d), 140, d)
        self.assertRegex(d, r"^leg present key [0-9a-f]{16} at [0-9a-f]{40}$")

    def test_t7_another_sha_runs_the_leg(self):
        before = self.desc("absent")
        self._commit(self.repo, "two")
        self.assertEqual(self.state(0, "success", before, self.desc("absent")), "OTHER-KEY")

    def test_t7_another_tier_file_runs_the_leg(self):
        # the sha moves with any commit, so the tier blob is graded by holding the sha's text fixed:
        # two descriptions that differ ONLY in the blob must still differ
        before = self.desc("present")
        with io.open(os.path.join(self.repo, "tests", "_suite_tiers.tsv"), "a", encoding="utf-8", newline="\n") as fh:
            fh.write("test_b\tprocess\tsubject:tests\t\n")
        self._commit(self.repo, "tiers")
        self.assertNotEqual(before.split(" at ")[0], self.desc("present").split(" at ")[0])

    def test_t7_another_environment_runs_the_leg(self):
        d = self.desc("present")
        self.assertEqual(self.state(0, "success", d, self.desc("present", python="3.13.1")), "OTHER-KEY")
        self.assertNotEqual(self.desc("present").split(" key ")[1][:16], self.desc("absent").split(" key ")[1][:16])

    def test_t7_the_mirror_tags_are_in_the_public_key_only(self):
        pub, pre = self.desc("public"), self.desc("present")
        subprocess.run(["git", "-C", self.mirror, "tag", "v0.0.2"], check=True, env=_hermetic_git.git_env())
        self.assertEqual(self.state(0, "success", pub, self.desc("public")), "OTHER-KEY")
        self.assertEqual(self.state(0, "success", pre, self.desc("present")), "PROVEN")

    def test_t7_absent_unreadable_and_not_success_each_run_the_leg_with_their_own_name(self):
        d = self.desc("present")
        self.assertEqual(self.state(0, "", "", d), "ABSENT")
        self.assertEqual(self.state(1, "success", d, d), "UNREADABLE")
        self.assertEqual(self.state(0, "failure", d, d), "NOT-SUCCESS")
        loop = _read(RELEASE_SH)
        for state in ("PROVEN", "ABSENT", "NOT-SUCCESS", "OTHER-KEY", "UNREADABLE"):
            self.assertIn("    %s)" % state, loop, "the leg loop has no arm that says %s" % state)

    def test_t7_a_leg_whose_tree_changed_under_it_is_refused_not_recorded(self):
        text = _read(RELEASE_SH)
        loop = text[text.index('for LEG in $LEGS; do'):text.index("\ndone\n", text.index('for LEG in $LEGS; do'))]
        self.assertLess(loop.index('run_leg "$LEG"'), loop.index('git status --porcelain'))
        self.assertLess(loop.index('git status --porcelain'), loop.index('record_leg'))
        self.assertIn("exit 1", loop[loop.index('git status --porcelain'):loop.index('record_leg')])


@unittest.skipUnless(os.path.exists(RELEASE_SH), "release.sh is dev-only, excluded from the public mirror")
@unittest.skipUnless(shutil.which("bash") and os.name != "nt", "needs a POSIX bash")
class T5T6T8TheLegsAndTheProcessTier(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.text = _read(RELEASE_SH)
        spec = importlib.util.spec_from_file_location("st_m0", os.path.join(ROOT, "scripts", "shard_tests.py"))
        cls.st = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.st)

    def test_t5_the_tag_needs_the_process_tier_green_at_head(self):
        tmp = tempfile.mkdtemp(prefix="m0-pt-")
        self.addCleanup(shutil.rmtree, tmp, True)
        f = _funcs(tmp, ("process_tier_state",))
        for ran, record, want in (("1", "NOT-ASKED", "RAN-GREEN"), ("0", "PROVEN", "PROVEN"),
                                  ("0", "ABSENT", "NOT-RUN:ABSENT"), ("0", "OTHER-KEY", "NOT-RUN:OTHER-KEY"),
                                  ("0", "UNREADABLE", "NOT-RUN:UNREADABLE"), ("0", "NOT-SUCCESS", "NOT-RUN:NOT-SUCCESS")):
            with self.subTest(ran=ran, record=record):
                self.assertEqual(_bash(f, "process_tier_state %s %s" % (ran, record)).stdout.strip(), want)
        arms = RR.case_arms(self.text, "PT_STATE")
        self.assertFalse(arms["RAN-GREEN|PROVEN"])
        self.assertTrue(arms["*"], "a HEAD with no green process tier must not reach the tag")
        self.assertLess(self.text.index('PT_STATE="$(process_tier_state'),
                        self.text.index('ensure_tag "."             "origin" "$TAG"'))

    def test_t5_the_process_tier_runs_in_present_and_only_there(self):
        body = RR.shell_function_source(self.text, "run_test_preflight")
        self.assertIn('present) tier="all"', body)
        self.assertIn('absent)  tier="product"', body)
        self.assertIn('--tier "$tier" -s tests -t tests', body)
        # integration runs whole in both legs, as ci.yml runs it on every trigger
        self.assertIn('-m unittest discover -s tests/integration -t tests/integration', body)

    def test_t6_the_public_leg_runs_every_shipped_module(self):
        body = RR.shell_function_source(self.text, "run_public_subset_preflight")
        runs = [ln for _n, ln in RR.code_lines(body) if "unittest" in ln or "shard_tests" in ln]
        self.assertEqual(len(runs), 1, runs)
        self.assertIn("-m unittest discover -s tests -t tests", runs[0])
        for narrowing in (" -p ", " -k ", "--tier"):
            self.assertNotIn(narrowing, runs[0])

    def test_t8_the_order_is_derived_cheapest_first(self):
        start = os.path.join(ROOT, "tests")
        record = self.st.load_record()
        mods = _modules()
        costs = self.st.leg_costs(start, record, mods)
        order = self.st.leg_order(start, record, mods)
        self.assertEqual(sorted(order), sorted(self.st.LEGS))
        self.assertEqual([round(costs[l], 1) for l in order], sorted(round(costs[l], 1) for l in order))
        self.assertIn('"$PYTHON" scripts/shard_tests.py legs -s tests',
                      RR.shell_function_source(self.text, "leg_order"))
        self.assertIn('LEGS="$(leg_order)"', self.text)

    def test_t8_a_cheaper_record_reorders_the_legs(self):
        start = os.path.join(ROOT, "tests")
        record = self.st.load_record()
        cheap = dict(record, preflight_setup_seconds={"present": -10 ** 7})
        self.assertEqual(self.st.leg_order(start, cheap, _modules())[0], "present")

    def test_t8_the_setup_seconds_are_in_the_records_unit_and_survive_an_absorb(self):
        """The order adds setup seconds to module seconds, so both must be in the record's unit: an
        `absorb` that rebased the modules and left the setup seconds alone would re-order the legs on
        a unit mismatch. (`measure` carries them: `cmd_measure` writes `previous.get(...)`.)"""
        tmp = tempfile.mkdtemp(prefix="m0-setup-")
        self.addCleanup(shutil.rmtree, tmp, True)
        rec = os.path.join(tmp, "durations.json")
        with io.open(rec, "w", encoding="utf-8", newline="\n") as fh:
            fh.write('{"modules": {"test_a": 1.0}, "fixed": {}, "preflight_setup_seconds": {"hostile": 50.0},'
                     ' "ci_scale": {"per_os": {"Linux": 2.0, "Windows": 4.0}, "leg_overhead_seconds": 1}}')
        shard = os.path.join(tmp, "clock", "ci-clock-windows-latest-present-1")
        os.makedirs(shard)
        with io.open(os.path.join(shard, "job.json"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write('{"group": "windows-latest-present", "seconds": 9.0}')
        with io.open(os.path.join(shard, "unit.json"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write('{"shard": 1, "of": 1, "unit_seconds": 1.0, "per_module": {"test_a": 4.0}}')
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = self.st.main(["absorb", os.path.join(tmp, "clock"), "--group", "windows-latest-present",
                                 "--os", "Windows", "--out", rec])
        self.assertEqual(self.st.GREEN, code, out.getvalue())
        self.assertEqual({"hostile": 200.0}, self.st.load_record(rec)["preflight_setup_seconds"])
        source = _read(os.path.join(ROOT, "scripts", "shard_tests.py"))
        self.assertIn('"preflight_setup_seconds": previous.get("preflight_setup_seconds", {})', source)


# ------------------------------------------------------------------- T9 / T10: the CI cancel rule
SHORT = "macos-latest · shard 3/4\tcancelled\t0\t0"           # never got a runner (run 50028797352 a1)
OK = "ubuntu-latest · shard 1/4\tsuccess\t1000011785\t21"
SKIP = "tag gate ceiling\tskipped\tnull\t0"
FAIL = "windows-latest · shard 4/4\tfailure\t1000011785\t21"   # beside a cancel (run 50075518389 a1)
TIMEOUT = "windows-latest · shard 2/4\tcancelled\t1000011700\t14"   # its own timeout-minutes


@unittest.skipUnless(os.path.exists(RELEASE_SH), "release.sh is dev-only, excluded from the public mirror")
@unittest.skipUnless(shutil.which("bash") and os.name != "nt", "needs a POSIX bash")
class T9T10CancelledIsNotFailedOnlyForARunnerNeverAcquired(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="m0-cancel-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.funcs = _funcs(self.tmp, ("ci_jobs_verdict",))

    def verdict(self, rc, total, attempt, jobs):
        return _bash(self.funcs, "ci_jobs_verdict '%s' '%s' '%s' \"$(printf '%%s\\n' %s)\"" % (
            rc, total, attempt, " ".join("'%s'" % j for j in jobs))).stdout.strip()

    def test_t9_only_runner_shortage_at_attempt_1_is_re_run(self):
        self.assertEqual(self.verdict(0, 4, 1, [OK, SHORT, SHORT, SKIP]), "RERUN")

    def test_t10_a_timeout_cancel_stops(self):
        self.assertTrue(self.verdict(0, 3, 1, [OK, SHORT, TIMEOUT]).startswith("STOP:cancelled after it started"))

    def test_t10_cancelled_plus_failed_stops(self):
        self.assertTrue(self.verdict(0, 3, 1, [SHORT, FAIL, SKIP]).startswith("STOP:failure"))

    def test_t10_a_second_cancellation_stops(self):
        self.assertTrue(self.verdict(0, 2, 2, [OK, SHORT]).startswith("STOP:cancelled for runner capacity again"))

    def test_t10_a_list_that_cannot_be_read_whole_stops(self):
        self.assertTrue(self.verdict(0, 31, 1, [OK, SHORT]).startswith("UNREADABLE"))
        self.assertTrue(self.verdict(1, 2, 1, [OK, SHORT]).startswith("UNREADABLE"))
        self.assertTrue(self.verdict(0, "", 1, [OK, SHORT]).startswith("UNREADABLE"))

    # ---- driven end to end through wait_for_ci_green, against a fake gh ----------------------
    FAKE_GH = r'''#!/usr/bin/env bash
S="$M0_GH"; printf '%s\n' "$*" >> "$S/log"
a="$(cat "$S/attempt")"
case "$1 $2" in
  "run list")  echo 4242; exit 0 ;;
  "run watch") [ "$(cat "$S/verdict-$a")" = "success" ]; exit $? ;;
  "run view")  printf 'completed\t%s\n' "$(cat "$S/verdict-$a")"; exit 0 ;;
  "run rerun") echo $((a + 1)) > "$S/attempt"; exit 0 ;;
esac
if [ "$1" = "api" ]; then
  for x in "$@"; do case "$x" in
    *"/attempts/"*"/jobs?per_page=1") wc -l < "$S/jobs-$a" | tr -d ' '; exit 0 ;;
    *"/attempts/"*"/jobs?per_page=100") cat "$S/jobs-$a"; exit 0 ;;
    *"/actions/runs/4242") echo "$a"; exit 0 ;;
  esac; done
fi
echo "fake gh: unhandled $*" >&2; exit 1
'''

    def drive(self, attempts):
        """`attempts`: [(verdict, [job lines])...] by attempt number from 1."""
        state = os.path.join(self.tmp, "gh")
        os.makedirs(state)
        for i, (verdict, jobs) in enumerate(attempts, 1):
            for name, data in (("verdict-%d" % i, verdict), ("jobs-%d" % i, "\n".join(jobs) + "\n")):
                with io.open(os.path.join(state, name), "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(data)
        with io.open(os.path.join(state, "attempt"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("1\n")
        gh = os.path.join(self.tmp, "bin", "gh")
        os.makedirs(os.path.dirname(gh))
        with io.open(gh, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(self.FAKE_GH)
        os.chmod(gh, 0o755)
        f = _funcs(self.tmp, ("say", "ci_run_state", "read_ci_run", "ci_jobs_verdict", "read_ci_jobs_verdict",
                              "rerun_once_and_await", "wait_for_ci_green"))
        env = {**os.environ, "M0_GH": state, "PATH": os.path.dirname(gh) + os.pathsep + os.environ["PATH"]}
        proc = _bash(f, "READ_BACKOFF=(0 0); sleep() { :; }; wait_for_ci_green o/r abc123 here", env=env)
        log = _read(os.path.join(state, "log"))
        return proc, log

    def test_t9_one_automatic_re_run_then_the_normal_verdict(self):
        proc, log = self.drive([("cancelled", [OK, SHORT]), ("success", [OK, OK])])
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(log.count("run rerun 4242"), 1, log)
        self.assertIn("after the one re-run", proc.stdout)

    def test_t9_a_re_run_that_is_red_again_is_judged_not_re_run(self):
        proc, log = self.drive([("cancelled", [OK, SHORT]), ("cancelled", [OK, SHORT])])
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertEqual(log.count("run rerun 4242"), 1, log)
        self.assertIn("again at attempt 2", proc.stderr)

    def test_t10_a_timeout_is_never_re_run(self):
        proc, log = self.drive([("cancelled", [OK, TIMEOUT])])
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertNotIn("run rerun", log)
        self.assertIn("cancelled after it started", proc.stderr)


# ------------------------------------------------------------------- T11: the probe branch's name
LAY_PROBE = os.path.join(ROOT, "docs", "build", "handoff", "kit", "lay_probe.sh")


@unittest.skipUnless(os.path.exists(LAY_PROBE), "the stage kit is dev-only, excluded from the public mirror")
@unittest.skipUnless(shutil.which("bash") and os.name != "nt", "needs a POSIX bash")
class T11AProbeBranchTheTriggerCannotSeeIsRefused(unittest.TestCase):
    """A matrix probe on a branch `ci.yml`'s probe trigger does not match runs NOTHING (0.0.31
    C0-tests pushed `probe/0031-C0-tests`). The name is checked before anything is laid."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="m0-lay-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.dest = os.path.join(self.tmp, "mirror")
        self.src = os.path.join(self.tmp, "dev")
        os.makedirs(os.path.join(self.src, "scripts"))
        env = _hermetic_git.git_env()
        subprocess.run(["git", "init", "-q", self.dest], check=True, env=env)
        subprocess.run(["git", "-C", self.dest, "commit", "-q", "--allow-empty", "-m", "seed"], check=True, env=env)
        with io.open(os.path.join(self.src, "scripts", "sync-public.sh"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("rsync -a --delete --exclude='x' a b\n")   # parses short: the lay stops right after the name

    def lay(self, branch):
        argv = _support.bash_argv(LAY_PROBE, self.src, self.dest, "", "matrix", branch)
        proc = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              env=_hermetic_git.git_env())
        head = subprocess.run(["git", "-C", self.dest, "branch", "--show-current"], capture_output=True,
                              text=True, env=_hermetic_git.git_env()).stdout.strip()
        return proc, head

    def test_t11_a_name_outside_the_trigger_glob_is_refused_before_anything(self):
        for bad in ("probe/0031-C0", "probe/matrix/", "x/probe/matrix/a", "probe/matrixx/a"):
            with self.subTest(branch=bad):
                proc, head = self.lay(bad)
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                self.assertIn("REFUSING", proc.stdout)
                self.assertNotEqual(head, bad)
                self.assertNotIn("parsed only", proc.stdout)

    def test_t11_a_name_inside_the_glob_is_checked_out_for_the_push(self):
        proc, head = self.lay("probe/matrix/0032-M0")
        self.assertEqual(head, "probe/matrix/0032-M0")
        self.assertIn("parsed only", proc.stdout)      # it went on to lay, and the fixture stopped it

    def test_t11_the_glob_checked_is_the_glob_written(self):
        text = _read(LAY_PROBE)
        self.assertEqual(text.count("PROBE_GLOB='probe/matrix/**'"), 1)
        self.assertIn('"$DEST/.github/workflows/ci.yml" "$PROBE_GLOB"', text)
        self.assertIn('"${PROBE_GLOB%%\\*\\*}"?*)', text)


if __name__ == "__main__":
    unittest.main()
