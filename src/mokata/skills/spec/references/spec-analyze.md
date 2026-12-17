---
upgrade: SK-7
host: spec
nearest: review/references/converge.md (the feature against the whole spec)
why_not: converge compares finished code to the spec; this compares the spec, the plan and the tasks to each other before any code exists, and reads no code
load_when: the spec and its task plan are approved, before develop starts the first task
finds: duplicate-requirement, ambiguous-requirement
---

# Spec analyze: duplicate and ambiguous requirements, before develop

> **mokata Agent Skill.** A reference of `spec`: run it once the spec and its task plan are approved
> and before develop starts. Read only: it edits nothing.

Two kinds of requirement problem survive every emit check and surface only as rework:

- **duplicate-requirement** — two criteria (or a criterion and a task) state the same behaviour in
  different words. Built twice, they drift apart; the second copy often carries a different number.
- **ambiguous-requirement** — a criterion leans on a word the spec never defines ("recent",
  "large", "fast", "valid") or that two readers would build differently.

Do not grade anything else here. A task naming no criterion and a criterion in no task are already
refused when the spec is emitted. Gaps between code and spec are `converge`'s job, after develop.

1. Read the approved spec with the `spec_show` tool (or `mokata spec show`): every criterion and
   every entry of `tasks[]`, plus any plan file, in full. Run the `spec_check` tool on the files the
   plan touches to see which saved specs the same surface already binds. That output is the
   evidence; do not read the implementation.
2. For each finding, name the class, the criterion or task ids involved, and grade it:
   **High** (two readers would build different behaviour), **Med** (the same behaviour, built
   twice), **Low** (wording only).
3. Look for the answer in the repository before asking: a glossary, a constant, a decision record
   or an existing test often defines the word. Cite the `path:line` you found.
4. Show the findings to the human. A High needs their answer before develop; the fix goes through
   `spec_amend`, never an edit of the spec file.

No finding is a valid result: say "no duplicate or ambiguous requirement" and move on.
