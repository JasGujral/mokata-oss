---
upgrade: SK-1
host: develop, debug, ship
nearest: ship (the end-of-run verify gate)
why_not: ship verifies once, at the end of a run; this fires on every done, fixed or passing claim mid-run
load_when: you are about to claim done, fixed or passing, commit, or open a pull request
---

# Verify before you claim done

> **mokata Agent Skill.** A shared layer: every mokata skill that points here reads it once per session.

Before you write "done", "fixed", "passing" or "works" — and before you commit or open a pull request — prove the claim now, in four steps:

1. **Name the proving command**: the test id, the suite, the build, or the reproducer script that would fail if the claim were false.
2. **Run it fresh**, in this turn, after your last edit. An earlier run proves an earlier tree.
3. **Read the whole output**: the exit code, the counts, every failure, error and skip — not the last line.
4. **Cite it**: the command, its exit code, and the line that shows the result.

Hedging words block the claim. "Should work", "probably passes", "seems fixed" and "I believe" mean the command was not run: run it, or say plainly that the claim is NOT verified and why. A claim with no fresh run behind it is reported as not verified, never as done. This fires on every claim mid-run; `/mokata:ship` is the separate end-of-run gate.
