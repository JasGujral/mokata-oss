"""Stage 27 — run-progress threaded through a real run, surfaced via the MCP `progress`
read tool (registry-level; the SDK isn't required to exercise the tool function).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import os
import tempfile
import unittest

from _support import sample_manifest_data  # noqa: F401  (path-shim side effect)

from mokata.mcp import tools_read
from mokata.mcp import registry as mcp_registry
from mokata.brainstorm import PIPELINE_PHASES
from mokata.config import Surface
from mokata.execmode import SEQUENTIAL, ExecutionChoice
from mokata.govern.resume import PipelineCheckpoint
from mokata.init import init_repo
from mokata.playbook import run_playbook
from mokata.session import current_run_id


def _silent(_):
    pass


class TestProgressMcpTool(unittest.TestCase):
    def test_progress_tool_registered_and_read_only(self):
        self.assertIn("progress", mcp_registry.read_tool_names())
        self.assertNotIn("progress", mcp_registry.write_tool_names())

    def test_progress_tool_no_run(self):
        with tempfile.TemporaryDirectory() as d:
            init_repo(root=d, profile="standard", assume_yes=True, out=_silent)
            res = tools_read.progress(path=d, response_format="detailed")   # MCP-R.D1b: block is opt-in
            self.assertFalse(res["active"])
            self.assertIn("no run in progress", res["block"])

    def test_progress_threads_through_a_run(self):
        with tempfile.TemporaryDirectory() as d:
            surface = init_repo(root=d, profile="standard", assume_yes=True,
                                out=_silent) and Surface.load(d)
            # a real engine run proves the pipeline works…
            r = run_playbook(surface, ExecutionChoice(SEQUENTIAL))
            self.assertTrue(r.ok)
            # …and an actual pipeline checkpoint is the run-state the tracker reads.
            #
            # RUN-ID-DRIFT — the checkpoint goes on the run the playbook ACTUALLY ran, not on a
            # bolted-on `story-1`. Resolution is no longer a scan that happens to find the only
            # `pipeline_run__*` file: it names the run holding this repo's pipeline evidence, which
            # is the playbook's own. A synthetic id beside that run was only ever findable because
            # the scan counted a narrower set of files than the resolver (and the gate) do.
            run_id = current_run_id()
            # 0.0.31 X1 (SX-7 B1): the playbook finishes the run it created ("discarded"), so a
            # self-test leaves no idle run behind. Work that resumes on it enters a stage, as the
            # pipeline does, and a stage entered after the finish makes the run active again.
            from mokata.progress_events import STAGE_ENTER, ProgressLog
            ProgressLog.from_surface(surface).append_event(STAGE_ENTER, "spec", run_id=run_id)
            cp = PipelineCheckpoint(surface.state, run_id)
            for phase in PIPELINE_PHASES[:4]:
                cp.mark_passed(phase)

            res = tools_read.progress(path=d, response_format="detailed")   # active run + block (MCP-R.D1b)
            self.assertTrue(res["active"])
            self.assertEqual(res["run_id"], run_id)
            self.assertEqual(res["done"], 4)
            self.assertEqual(res["total"], len(PIPELINE_PHASES))
            self.assertEqual(res["current"], PIPELINE_PHASES[4])
            self.assertIn("[4/7 done]", res["block"])

            # a fresh session (reloaded Surface) reads the same run-state from disk
            res2 = tools_read.progress(path=d, run=run_id)
            self.assertEqual(res2["done"], 4)


if __name__ == "__main__":
    unittest.main()
