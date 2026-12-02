---
name: bug
description: mokata · Start from a reproducer and a failing test, then fix.
when_to_use: Engage when the user supplies a concrete reproducer or bug report and wants it fixed, when a known defect needs a regression test then a fix, or when turning a reported failure into a captured, guarded fix. Do NOT engage without a reproducer to start from, or to change unrelated behaviour beyond the reported bug.
---

# mokata · /bug

Start from a reproducer. Write a failing test that captures the bug, then fix to green and leave the test as a regression guard. Root-cause from the REAL code — read the failing path and trace it with the structural queries before fixing; don't guess at code you haven't read. Labels progress reported -> reproduced -> fixing -> verified; the fix waits for a reproducer. Put every test run on record by running it THROUGH mokata: the `baseline` tool with `tests=["tests/test_x.py::TestX::test_y"]` — each test by its FULL id, the node id pytest prints with `-rA` — runs the configured test command and records what the runner reports (RED only when the runner reports that test failing); a person runs `mokata progress test-run <full id>` in their terminal. Nothing is recorded from anyone's say-so, and a bare name never proves.

## Gate (check)
A bug fix requires a reproducer and a failing test before the fix.

## Standalone
This command runs on its own — no upstream pipeline phase is required. It applies only its own gate above, and never silently skips a gate of a phase you did run.

<!-- mokata:grounding -->
