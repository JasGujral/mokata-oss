---
upgrade: SK-8
host: review
nearest: review (pass one, against the spec)
why_not: review reads the diff; converge reads the whole feature against the whole spec, ignoring ticked boxes
load_when: develop says the feature is finished and a spec exists, before the review verdict
finds: missing-requirement, partial-requirement, contradicted-requirement, unrequested-behaviour
---

# Converge: the feature against the whole spec (a review pass)

> **mokata Agent Skill.** A reference of `review`: run it when develop says the feature is finished
> and a spec exists. Skip it when there is no spec.

Ticked boxes are claims. Ignore them. Read the persisted spec (`spec_show` or `mokata spec show`)
and, for EVERY acceptance criterion, find the code and the test that make it true — in the whole
feature, not only in the last diff.

**Class each gap (report each with the criterion id and `path:line`):**
- **missing-requirement** — no code implements the criterion. High.
- **partial-requirement** — some cases are handled and some are not (an edge, an error case, a
  second input form the criterion names). High when the criterion names the case, Med otherwise.
- **contradicted-requirement** — the code does something the criterion rules out. High.
- **unrequested-behaviour** — code no criterion asks for, or that a non-goal excludes. Med.

**Append tasks only.** Each gap becomes a new task at the end of the plan; never rewrite, reorder
or untick an existing one, and never edit the spec from here (a spec change goes through
`mokata spec amend`). Then hand back to develop, and run converge again when it says finished.
A feature converges when a full pass finds no gap.
