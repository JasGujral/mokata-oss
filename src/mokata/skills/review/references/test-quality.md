---
upgrade: SK-4
host: review
nearest: test (writes the failing tests)
why_not: test WRITES the tests; this pass READS them afterwards and asks whether they would catch a broken implementation
load_when: tests were written or changed and the change is about to be reviewed
finds: assertion-free-test, mocked-subject, vacuous-pass
---

# Test-quality review (a review pass)

> **mokata Agent Skill.** A reference of `review`: run it after `test`, before the quality verdict,
> on every test the change adds or edits. Skip it when the change has no tests yet.

A test is worth its run time only if it would FAIL on a broken implementation. For each test the
change adds or edits, ask: if I deleted the body of the function under test, would this test go
red? Then report what does not.

**Finding classes (report each with `path:line`):**
- **assertion-free-test** — the test calls the code and asserts nothing, or only asserts that no
  exception was raised, or asserts on a value the test itself built. High.
- **mocked-subject** — the thing under test is itself patched or stubbed, so the test exercises
  the mock. High. (Mocking a collaborator at a boundary — a network call, a clock — is fine.)
- **vacuous-pass** — the test passes on a broken implementation: the assertion is always true
  (`assertTrue(result is not None)` on a function that never returns None), the loop it asserts in
  runs zero times, it is skipped unconditionally, or it catches the failure it should report. High
  when it is the only test of a criterion, Med otherwise.

**How to check, cheaply:** break the implementation on purpose (return a constant, delete a
branch) and run the test. A test that stays green is a finding; cite the break you tried. Restore
the code afterwards. If you cannot run it, say the finding is unverified and grade it one step
lower.
