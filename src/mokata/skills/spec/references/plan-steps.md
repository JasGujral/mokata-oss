---
upgrade: SK-6
host: spec
nearest: decompose (splits the approved spec into subtasks)
why_not: decompose orders independent subtasks; this writes, per task, the files, the interfaces and one checkable step at a time before any code
load_when: the spec is approved and the change spans more than one file, before develop or decompose
---

# Plan steps: files, interfaces, one checkable step at a time

> **mokata Agent Skill.** A reference of `spec`: read it when the approved change spans more than
> one file. Skip it for a single-file edit.

The task plan (`tasks[]`) says WHAT each task covers. The steps say HOW, so develop never guesses.
For every task, before any code:

1. **Files** — list every file the task creates or edits in `files` (inside its `scope`).
2. **Interfaces** — `consumes`: the functions, types or endpoints it calls that already exist (or
   that an earlier task `produces`); `produces`: the signature it adds, exactly as callers will
   use it.
3. **Steps** — `steps: [{action, expect}]`, in order. One action per step that a person could check:
   "add `parse_duration(text) -> int` to `duration.py`", "run `python -m unittest test_duration`".
   Each `expect` is the observable result: "test_ac2 fails with ValueError", "3 tests OK".

"TBD", "TODO", "later" or an empty field is an error: `mokata spec emit` refuses the plan and names
the task and step. If you cannot write the step, you do not understand the task yet — ask, or
explore, then write it.

Keep steps small: a step that needs more than one test run to check is two steps. The first step of
a task that adds behaviour writes its failing test; its `expect` names the failure.
