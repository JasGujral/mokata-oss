---
upgrade: SK-2
host: review
nearest: review (the two-pass review of a diff)
why_not: review GIVES findings on a diff; this is the mode for RECEIVING them — review or PR comments that arrived on your own change
load_when: review or pull-request comments have arrived on your change and you are about to act on them
---

# Receiving review feedback

> **mokata Agent Skill.** A reference of `review`: read it when review or PR comments arrive on
> your change, before you edit anything in response.

Feedback is a claim about the code, not an order. Act on it only after you have checked it.

1. **Restate each item** in one line, in your own words, with the file and line it is about. An
   item you cannot restate is unclear.
2. **While any item is unclear, change nothing.** Ask the reviewer the one question that settles
   it. Do not implement the items you understood and guess the rest: a half-applied review is
   harder to check than an unapplied one.
3. **Check every item against the code.** Read the lines it names and run the test that covers
   them. The item is right, wrong, or right for a different reason than the one given.
4. **Push back with evidence** when an item is wrong: quote the line, the test, or the spec
   criterion that contradicts it. "I disagree" with no evidence is not pushback; agreement with no
   check is not acceptance.
5. **Apply the items you verified**, one at a time, each with its test run fresh after the edit.
6. **Answer every item**: done (with the proving command), declined (with the evidence), or asked
   (with the question). Nothing is silently dropped.

Do NOT:
- thank the reviewer and apply everything without reading the code;
- apply an item that breaks a passing test or an acceptance criterion because the reviewer asked;
- widen the change beyond what the items name (new work goes back through `spec`).
