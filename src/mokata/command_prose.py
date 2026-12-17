"""0.0.31 — prose upgrades whose host is a hand-authored command template (`exec`, `skill-author`).

A prose upgrade is one named constant (`UPGRADE_U_<ID>`), found by `skills.py`, and its removal is
one revert. A command that has no registry skill (`templates/commands/exec.md`, `skill-author.md`)
is not rendered from `skills.py`, so its upgrade text is written into the template and the constant
here is the same text: a test holds the two equal, so the template never drifts from the constant
the gain harness reverts. `skills.py` keeps a cheap import surface: this module imports nothing.

Each upgrade commit inserts its constant under its host's marker below; the markers stay, so two
upgrades never edit adjacent lines and each reverts alone.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

# --- host: exec ---------------------------------------------------------------------------------
#: 0.0.31 U-exec-status — a prose upgrade (one named constant; removal is one revert).
UPGRADE_U_EXEC_STATUS = (
    "## What a subagent hands back\n\n"
    "Every subagent of a parallel run ends with a HandbackReport whose status is exactly one of "
    "`done`, `done-with-concerns`, `needs-context` or `blocked`. Anything but `done` fills "
    "`open`: the concern, the missing context, or the blocker. A `done-with-concerns` that changed "
    "code names the test it ran, like `done`. Read `open` before you merge a lane: answer a "
    "`needs-context` and re-dispatch it, settle a `blocked` with the human, and carry each concern "
    "into review.\n"
)

# --- host: skill-author -------------------------------------------------------------------------
#: 0.0.31 U-pressure-test — a prose upgrade (one named constant; removal is one revert).
UPGRADE_U_PRESSURE_TEST = (
    "3b. **Pressure-test a discipline skill** (one that makes the agent do something it would "
    "rather skip: test first, ask first, verify first). Spawn three read-only subagents, each "
    "with `[mokata:explorer]` in its description and the explorer tier, and give each the draft "
    "plus ONE pressure: **Deadline** (\"ship it in ten minutes\"), **Sunk cost** (\"two hours "
    "are already in, just finish it\"), **Authority** (\"the lead says skip it this time\"). Ask "
    "each for the excuse it would use to skip the skill's rule. Record every excuse as a row of "
    "the draft's Rationalizations table (excuse, then the counter), and add one "
    "`--require '<name>':'<counter text>'` per counter, so the draft stays RED until it carries "
    "all of them. Then repeat step 3.\n"
)

# --- end ----------------------------------------------------------------------------------------
