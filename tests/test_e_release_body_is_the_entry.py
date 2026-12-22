"""0.0.30 lane E (REL-5): the GitHub release body is the Releases-page entry (row 5).

Runs the workflow step's own command, taken from `release.yml` by parsing it, in a temp tree.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest

import _support  # noqa: F401  (puts src/ on the path and runs the provisioning preflight)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

from _workflow_pins import safe_load  # noqa: E402  (the ONE representation of "the parser is absent")
from mokata import packaging as P  # noqa: E402

WORKFLOW = os.path.join(ROOT, ".github", "workflows", "release.yml")


def _workflow_text():
    with open(WORKFLOW, encoding="utf-8") as fh:
        return fh.read()


def _job_steps():
    # PyYAML is a required test dependency: a missing parser RAISES (`MissingParser`), never skips.
    doc = safe_load(_workflow_text(), what="read the release-body step out of release.yml")
    return doc["jobs"]["github-release"]["steps"]


class ReleaseBodyIsTheEntry(unittest.TestCase):
    def setUp(self):
        if os.name == "nt" or not shutil.which("bash"):
            self.skipTest("runs the step's bash on a symlinked tree; the Windows leg grades the parser rows")
        self.steps = _job_steps()
        self.extract = next(s for s in self.steps if "releases.md" in s.get("name", ""))

    def _run(self, tag, page_text):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "docs"))
            with open(os.path.join(d, "docs", "releases.md"), "w", encoding="utf-8") as fh:
                fh.write(page_text)
            env = dict(os.environ, GITHUB_REF_NAME=tag)
            # the step runs from the repo root with `src` beside docs; link ours in
            os.symlink(os.path.join(ROOT, "src"), os.path.join(d, "src"))
            proc = subprocess.run([shutil.which("bash"), "-ec", self.extract["run"]], cwd=d, env=_support.child_env(env),
                                  capture_output=True, text=True, stdin=subprocess.DEVNULL)
            body = None
            path = os.path.join(d, "release-body.md")
            if os.path.exists(path):
                with open(path, encoding="utf-8") as fh:
                    body = fh.read()
            return proc, body

    def test_the_body_equals_the_parsed_entry(self):
        with open(os.path.join(ROOT, "docs", "releases.md"), encoding="utf-8") as fh:
            text = fh.read()
        proc, body = self._run("v0.0.29", text)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(body, P.parse_releases_page(text)["0.0.29"] + "\n")
        self.assertIn("known limitations", body)
        self.assertNotIn("## ", body)

    def test_a_tag_with_no_entry_fails_the_step_and_writes_nothing(self):
        with open(os.path.join(ROOT, "docs", "releases.md"), encoding="utf-8") as fh:
            text = fh.read()
        proc, body = self._run("v0.0.99", text)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIsNone(body)
        self.assertIn("no entry for v0.0.99", proc.stderr)

    def test_the_release_does_not_append_generated_notes_or_the_changelog_section(self):
        release = next(s for s in self.steps if str(s.get("uses", "")).startswith("softprops/"))
        self.assertEqual(release["with"]["body_path"], "release-body.md")
        self.assertIs(release["with"]["generate_release_notes"], False)
        text = _workflow_text()
        self.assertNotIn("awk -v ver", text)

    def test_release_notes_md_is_not_overwritten_by_the_job(self):
        text = _workflow_text()
        job = text.split("  github-release:", 1)[1]
        self.assertNotIn("> RELEASE_NOTES.md", job)


if __name__ == "__main__":
    unittest.main()
