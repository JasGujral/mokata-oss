"""0.0.30 lane E (`CODEQL-ALERT-TRIAGE`, matrix row 8): the two read-only CodeQL checks in release.sh.

`verify_codeql_baseline` (preflight): no open critical/high CodeQL alert on the mirror's default
branch. `verify_codeql_pr` (step 4): the check run NAMED `CodeQL` on the PR head concludes success.
Both are three-state: a read that fails is a refusal that says so, never a pass.

The functions are extracted from `scripts/release.sh` and run in bash against a FAKE `gh` (a shell
script that serves JSON fixtures through the real `jq`). `release.sh` is internal-only, so this
module skips on the public mirror. FIRING CONTROLS (mutants): make `codeql_decision` return PASS on
`unreadable`; read `Analyze (python)` instead of `CodeQL`; join the severities into one call.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

import _support  # noqa: F401

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RELEASE_SH = os.path.join(ROOT, "scripts", "release.sh")
BASH = shutil.which("bash")
JQ = shutil.which("jq")

FAKE_GH = r"""#!/bin/sh
d="$FAKE_DIR"
printf '%s\n' "$*" >> "$d/argv.log"
if [ -f "$d/rc" ]; then exit "$(cat "$d/rc")"; fi
path=""; jq=""; prev=""
for a in "$@"; do
  if [ "$prev" = "--jq" ]; then jq="$a"; fi
  case "$a" in repos/*) path="$a" ;; esac
  prev="$a"
done
case "$path" in
  *code-scanning/alerts*) sev=$(printf '%s' "$path" | sed -n 's/.*severity=\([a-z,]*\).*/\1/p'); kind="alerts_$sev" ;;
  *check-runs*) kind=checkruns ;;
  *) kind=repo ;;
esac
found=0
for f in "$d/$kind".*.json; do
  [ -f "$f" ] || continue
  found=1
  jq -r "$jq" < "$f" || exit 1
done
[ "$found" = 1 ] || exit 1
"""


def _fn(text, name):
    return re.search(r"^%s\(\) \{.*?^\}$" % re.escape(name), text, re.M | re.S).group(0)


def _functions() -> str:
    with open(RELEASE_SH, encoding="utf-8") as fh:
        text = fh.read()
    say = re.search(r"^say\(\) \{.*?\}$", text, re.M | re.S).group(0)
    names = ("codeql_decision", "codeql_check_decision", "read_codeql_open_count",
             "read_codeql_open_list", "verify_codeql_baseline", "read_codeql_check_state",
             "verify_codeql_pr")
    stub = 'sleep() { printf "%s\\n" "$1" >> "$FAKE_DIR/sleeps"; }\nPUB_REPO=o/mirror\n'
    arm = re.search(r"^CODEQL_BASELINE_ARMED=\d$", text, re.M).group(0)
    return "\n".join([say, stub, arm] + [_fn(text, n) for n in names])


def _run_bash(fake_dir, call, path=None):
    """`call` run in bash after release.sh's CodeQL functions, against the fake `gh` in `fake_dir`.
    READS `release.sh`: only a class that carries the mirror guard may call it (0.0.30 W1 — it was a
    method of the undecorated `_Gate`, which is SHIPPED-TEST-READS-INTERNAL-FILE; decorating `_Gate`
    instead puts a test-less class in the mirror's skip census, which unittest never reports)."""
    script = _functions() + "\n" + call + "\n"
    env = dict(os.environ, FAKE_DIR=fake_dir,
               PATH=path if path is not None else os.path.join(fake_dir, "bin") + os.pathsep + os.environ["PATH"])
    return subprocess.run([BASH, "-c", script], env=env, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL)


class _Gate(unittest.TestCase):
    """The fixtures every gate class shares (the fake `gh` and its pages). It reads nothing internal;
    the guarded subclasses do, through `_run_bash`."""

    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="e-codeql-")
        self.addCleanup(shutil.rmtree, self.d, True)
        os.makedirs(os.path.join(self.d, "bin"))
        gh = os.path.join(self.d, "bin", "gh")
        with open(gh, "w", encoding="utf-8") as fh:
            fh.write(FAKE_GH)
        os.chmod(gh, 0o755)
        self.page("repo", 1, {"default_branch": "main"})

    def _write(self, name, text):
        with open(os.path.join(self.d, name), "w", encoding="utf-8") as fh:
            fh.write(text)

    def page(self, kind, n, data, raw=None):
        with open(os.path.join(self.d, f"{kind}.{n:03d}.json"), "w", encoding="utf-8") as fh:
            fh.write(raw if raw is not None else json.dumps(data))

    def alerts(self, sev, count):
        pages = max(1, -(-count // 100))
        for i in range(pages):
            n = min(100, count - i * 100) if count else 0
            self.page(f"alerts_{sev}", i + 1, [
                {"number": i * 100 + j, "rule": {"id": "py/x"},
                 "most_recent_instance": {"location": {"path": "src/a.py", "start_line": j}}}
                for j in range(n)])

    def argv(self):
        p = os.path.join(self.d, "argv.log")
        if not os.path.exists(p):
            return []
        with open(p, encoding="utf-8") as fh:
            return fh.read().splitlines()


@unittest.skipUnless(os.path.exists(RELEASE_SH), "release.sh is internal-only; absent on the mirror")
@unittest.skipUnless(BASH and JQ and os.name != "nt", "needs POSIX bash and jq")
class CodeqlGate(_Gate):
    def run_bash(self, call, path=None):
        return _run_bash(self.d, call, path)

    def test_zero_open_critical_and_high_passes_with_one_call_per_severity(self):
        self.alerts("critical", 0)
        self.alerts("high", 0)
        r = self.run_bash("CODEQL_BASELINE_ARMED=1; verify_codeql_baseline")
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = [a for a in self.argv() if "code-scanning/alerts" in a]
        self.assertEqual(len(calls), 2)
        self.assertTrue(any("severity=critical" in a for a in calls))
        self.assertTrue(any("severity=high" in a for a in calls))
        self.assertFalse(any("," in a.split("severity=")[1].split("&")[0] for a in calls))

    def test_an_open_alert_refuses_and_lists_it(self):
        self.alerts("critical", 0)
        self.alerts("high", 3)
        r = self.run_bash("CODEQL_BASELINE_ARMED=1; verify_codeql_baseline")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("3 open high alert", r.stderr)
        self.assertIn("py/x src/a.py", r.stderr)

    def test_every_unreadable_answer_refuses_and_says_not_zero(self):
        cases = {
            "http error (gh exits non-zero)": lambda: self._write("rc", "1"),
            "message object, exit 0": lambda: self.page("alerts_critical", 1, None,
                                                        raw='{"message":"Resource not accessible"}'),
            "empty answer": lambda: self.page("alerts_critical", 1, None, raw=""),
            "not json": lambda: self.page("alerts_critical", 1, None, raw="<html>"),
        }
        for label, arrange in cases.items():
            with self.subTest(label):
                shutil.rmtree(self.d)
                self.setUp()
                self.alerts("critical", 0)
                self.alerts("high", 0)
                arrange()
                r = self.run_bash("CODEQL_BASELINE_ARMED=1; verify_codeql_baseline")
                self.assertNotEqual(r.returncode, 0, label)
                self.assertIn("NOT", r.stderr, label)

    def test_missing_gh_is_a_refusal_not_a_pass(self):
        if shutil.which("gh", path="/usr/bin:/bin"):
            self.skipTest("gh lives in /usr/bin here")
        r = self.run_bash("CODEQL_BASELINE_ARMED=1; verify_codeql_baseline", path="/usr/bin:/bin")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("could not read", r.stderr)
        r2 = self.run_bash("verify_codeql_baseline", path="/usr/bin:/bin")   # unarmed: reports, rc 0
        self.assertEqual(r2.returncode, 0)
        self.assertIn("NOT READ", r2.stderr)

    def test_unreadable_default_branch_refuses(self):
        os.remove(os.path.join(self.d, "repo.001.json"))
        r = self.run_bash("CODEQL_BASELINE_ARMED=1; verify_codeql_baseline")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("default branch", r.stderr)

    def test_unarmed_the_baseline_reports_and_does_not_refuse(self):
        # D17: until a zero baseline has been observed the gate reports; the PR gate still refuses.
        self.alerts("critical", 0)
        self.alerts("high", 3)
        r = self.run_bash("verify_codeql_baseline")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("REPORT ONLY", r.stdout)
        self.assertIn("3 open high alert", r.stderr)
        self.assertIn("py/x src/a.py", r.stderr)
        self.assertIn("not armed", r.stderr)

    def test_unarmed_an_unreadable_baseline_is_reported_as_not_read_and_returns_zero(self):
        self._write("rc", "1")
        r = self.run_bash("verify_codeql_baseline")
        self.assertEqual(r.returncode, 0)
        self.assertIn("NOT READ", r.stderr)
        self.assertIn("NOT a clean baseline", r.stderr)

    def test_unarmed_unreadable_alert_lists_are_reported_as_not_read(self):
        self.alerts("critical", 0)
        self.page("alerts_high", 1, None, raw="<html>")
        r = self.run_bash("verify_codeql_baseline")
        self.assertEqual(r.returncode, 0)
        self.assertIn("NOT zero alerts", r.stderr)

    def test_there_is_no_environment_override_and_the_shipped_arm_is_zero(self):
        self.alerts("critical", 0)
        self.alerts("high", 2)
        script = _functions() + "\nverify_codeql_baseline\n"
        env = dict(os.environ, FAKE_DIR=self.d, CODEQL_BASELINE_ARMED="1",
                   PATH=os.path.join(self.d, "bin") + os.pathsep + os.environ["PATH"])
        r = subprocess.run([BASH, "-c", script], env=env, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, "an exported variable must not arm the gate")
        with open(RELEASE_SH, encoding="utf-8") as fh:
            self.assertRegex(fh.read(), r"(?m)^CODEQL_BASELINE_ARMED=0$")

    def test_the_pr_gate_refuses_regardless_of_the_baseline_arm(self):
        self.page("checkruns", 1, {"check_runs": [
            {"name": "CodeQL", "status": "completed", "conclusion": "failure"}]})
        r = self.run_bash("verify_codeql_pr o/mirror abc123def456")
        self.assertNotEqual(r.returncode, 0)

    def test_the_pr_gate_reads_the_check_named_codeql_not_the_analyze_job(self):
        runs = {"check_runs": [
            {"name": "Analyze (python)", "status": "completed", "conclusion": "success"},
            {"name": "CodeQL", "status": "completed", "conclusion": "failure"}]}
        self.page("checkruns", 1, runs)
        r = self.run_bash("verify_codeql_pr o/mirror abc123def456")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("'failure'", r.stderr)
        runs["check_runs"][1]["conclusion"] = "success"
        self.page("checkruns", 1, runs)
        r = self.run_bash("verify_codeql_pr o/mirror abc123def456")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_only_the_analyze_job_present_is_absent_and_refuses_after_the_window(self):
        self.page("checkruns", 1, {"check_runs": [
            {"name": "Analyze (python)", "status": "completed", "conclusion": "success"}]})
        r = self.run_bash("verify_codeql_pr o/mirror abc123def456 30")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("'absent'", r.stderr)
        with open(os.path.join(self.d, "sleeps"), encoding="utf-8") as fh:
            self.assertEqual(len(fh.read().split()), 2)     # waited 15 s twice on the fake clock

    def test_a_pending_check_is_waited_on_then_a_failure_refuses(self):
        self.page("checkruns", 1, {"check_runs": [
            {"name": "CodeQL", "status": "in_progress", "conclusion": None}]})
        r = self.run_bash("verify_codeql_pr o/mirror abc123def456 15")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("'pending'", r.stderr)

    def test_unreadable_check_runs_refuse(self):
        with open(os.path.join(self.d, "rc"), "w", encoding="utf-8") as fh:
            fh.write("1")
        r = self.run_bash("verify_codeql_pr o/mirror abc123def456")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("NOT a green CodeQL", r.stderr)

    def test_decisions_are_pure(self):
        out = self.run_bash('for x in 0 7 unreadable ""; do codeql_decision "$x"; done; '
                            'codeql_check_decision success 0 9; codeql_check_decision pending 0 9; '
                            'codeql_check_decision pending 9 9; codeql_check_decision unreadable 0 9; '
                            'codeql_check_decision failure 0 9; codeql_check_decision absent 0 9').stdout.split()
        self.assertEqual(out, ["PASS", "REFUSE", "UNREADABLE", "UNREADABLE",
                               "PASS", "WAIT", "REFUSE", "UNREADABLE", "REFUSE", "WAIT"])


@unittest.skipUnless(os.path.exists(RELEASE_SH), "release.sh is internal-only; absent on the mirror")
@unittest.skipUnless(BASH and JQ and os.name != "nt", "needs POSIX bash and jq")
class Paged(_Gate):
    def run_bash(self, call, path=None):
        return _run_bash(self.d, call, path)

    def test_three_thousand_alerts_are_counted_page_by_page(self):
        self.alerts("high", 3728)
        r = self.run_bash("read_codeql_open_count o/mirror refs/heads/main high")
        self.assertEqual(r.stdout.strip(), "3728")
        self.assertEqual(len([f for f in os.listdir(self.d) if f.startswith("alerts_high")]), 38)

    def test_the_count_function_streams_lengths_and_never_holds_the_list(self):
        with open(RELEASE_SH, encoding="utf-8") as fh:
            body = _fn(fh.read(), "read_codeql_open_count")
        self.assertIn("--jq 'if type == \"array\" then length", body)
        self.assertNotIn("--jq '.[]", body)


@unittest.skipUnless(os.path.exists(RELEASE_SH), "release.sh is internal-only; absent on the mirror")
class WiredIntoTheCut(unittest.TestCase):
    def test_both_gates_are_called_where_the_note_puts_them(self):
        with open(RELEASE_SH, encoding="utf-8") as fh:
            text = fh.read()
        self.assertRegex(text, r'gate "CodeQL[^\n]*\\\n\s+verify_codeql_baseline "\$PUB_REPO"')
        self.assertIn('verify_codeql_pr "$PUB_REPO" "$CI_SHA" || exit 1', text)
        self.assertLess(text.index('wait_for_ci_green "$PUB_REPO" "$CI_SHA"'),
                        text.index('verify_codeql_pr "$PUB_REPO" "$CI_SHA"'))


if __name__ == "__main__":
    unittest.main()
