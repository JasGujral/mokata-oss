"""0.0.31 SK-6 (cell 14) — a plan step is one checkable action and its expected output.

`tasks_from_payload` refuses a step whose action or expect is empty or a placeholder ("TBD"),
naming the task and the step; real steps round-trip; a plan with no steps keeps its sealed hash.
"""
import unittest

import _support  # noqa: F401

from mokata.plan_tasks import seal, tasks_from_payload, tasks_from_state


def _task(steps):
    return [{"id": "T1", "title": "t", "ac_ids": ["AC-1"], "scope": ["*"], "steps": steps}]


class Cell14_PlanStepsAreCheckable(unittest.TestCase):

    def test_a_tbd_or_empty_step_is_refused_naming_task_and_step(self):
        for steps in ([{"action": "TBD", "expect": "3 tests OK"}],
                      [{"action": "add parse()", "expect": "tbd."}],
                      [{"action": "add parse()", "expect": ""}],
                      [{"action": "add parse()"}],
                      ["add parse()"]):
            with self.subTest(steps=steps):
                with self.assertRaisesRegex(ValueError, r"task T1: step 1 .*never TBD"):
                    tasks_from_payload(_task(steps), ["AC-1"])

    def test_real_steps_round_trip(self):
        steps = [{"action": "add parse_duration to duration.py", "expect": "test_ac1 fails"},
                 {"action": "run python -m unittest test_duration", "expect": "3 tests OK"}]
        (task,) = tasks_from_payload(_task(steps), ["AC-1"])
        self.assertEqual(steps, task.to_dict()["steps"])
        (back,) = tasks_from_state([task.to_dict()])
        self.assertEqual(task, back)

    def test_a_plan_without_steps_keeps_its_hash(self):
        bare = {"id": "T1", "title": "t", "ac_ids": ["AC-1"], "scope": ["*"]}
        (task,) = tasks_from_payload([bare], ["AC-1"])
        pre_sk6 = dict(bare, files=[], depends_on=[], consumes="", produces="", parallel=False)
        self.assertEqual(pre_sk6, task.to_dict(), "no `steps` key when the plan has none")
        self.assertEqual(seal({"tasks": [pre_sk6]}), seal({"tasks": [task.to_dict()]}))


if __name__ == "__main__":
    unittest.main()
