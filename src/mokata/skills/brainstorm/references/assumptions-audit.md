---
upgrade: SK-5
host: brainstorm
nearest: brainstorm (the pre-mortem of the chosen approach)
why_not: the pre-mortem asks how the chosen approach fails; this checks the facts the approach assumes about code that already exists
load_when: the approach changes existing code, before you ask the human to approve it
---

# Assumptions audit: what the plan takes for granted about existing code

> **mokata Agent Skill.** A reference of `brainstorm`: read it when the approach changes code that
> already exists. Skip it for a brand-new module with no callers.

Every plan for existing code rests on facts nobody wrote down: "this function is only called from
the API", "the cache key never contains a slash", "the tests cover the empty case". Each one that is
wrong turns into a bug after the spec is approved. Before you ask for approval, list them and check
them. Read only: this step changes nothing.

1. **List** each technical assumption the approach makes about the code: who calls what, what a
   value can be, what the tests already cover, what a config or schema allows.
2. **Check** each one in the code (`mokata query` for callers and callees, then the file itself).
   Write down the `path:line` that shows it.
3. **Grade** it: `high` (you read the line that proves it), `medium` (strong indirect sign, such as a
   test name or a type), `low` (nothing found either way).
4. **Say what breaks** if it is wrong: the failure a user would see.

Show the table to the human with the approach: assumption, evidence, confidence, what breaks. A
`low` that would break something visible is a question to ask now, not a risk to carry into the
spec.

When you emit the spec, record each one in `assumptions[]` as `{id, text, evidence: ["path:line"],
confidence, breaks}`. `mokata spec emit` refuses a `high` assumption with no evidence: a
high-confidence assumption with no evidence is a guess.
