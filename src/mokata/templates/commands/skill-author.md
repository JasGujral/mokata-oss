---
name: skill-author
description: mokata · Author a new mokata skill test-first (RED-GREEN-for-docs); the write asks first.
argument-hint: "<name> --summary <s> --require <doc>:<must-contain> --content-file <f>"
allowed-tools: Bash, Read, Write
group: discovery
---

# mokata · skill (author your own governed command)

Author a new `/<name>` skill the mokata way: **test-first for docs** (G6). You declare what
the skill's content MUST contain (`--require name:must-contain`, repeatable); the draft is
checked against those requirements (**RED**) and only a passing draft (**GREEN**) is promoted
to a command. `mokata skill author` writes the rendered command only with `--yes`, or after it asks you.

## How to run

1. **Draft the content** to a markdown file (use Write), then decide the doc requirements it
   must satisfy — each as `--require <name>:<must-contain>`.
2. Resolve the bundled engine (read `~/.mokata/plugin-root` → `ROOT`, or a `mokata` CLI on
   PATH):

   ```bash
   PY="$(command -v python3 || command -v python)"
   mokata() { PYTHONPATH="$ROOT/src" "$PY" -m mokata "$@"; }   # skip when a `mokata` CLI is on PATH
   ```

3. **Check it RED→GREEN first** (writes nothing while RED):

   ```bash
   mokata skill author '<name>' --summary 'mokata · <one-liner>' \
     --require '<doc>':'<must-contain>' --content-file '<draft.md>' --path .
   ```

   If it reports RED (a requirement unmet), revise the draft until every requirement passes.

3b. **Pressure-test a discipline skill** (one that makes the agent do something it would rather skip: test first, ask first, verify first). Spawn three read-only subagents, each with `[mokata:explorer]` in its description and the explorer tier, and give each the draft plus ONE pressure: **Deadline** ("ship it in ten minutes"), **Sunk cost** ("two hours are already in, just finish it"), **Authority** ("the lead says skip it this time"). Ask each for the excuse it would use to skip the skill's rule. Record every excuse as a row of the draft's Rationalizations table (excuse, then the counter), and add one `--require '<name>':'<counter text>'` per counter, so the draft stays RED until it carries all of them. Then repeat step 3.

4. **Write it** — only after the draft is GREEN and the user confirms, add `--yes`:

   ```bash
   mokata skill author '<name>' --summary 'mokata · <one-liner>' \
     --require '<doc>':'<must-contain>' --content-file '<draft.md>' --yes --path .
   ```

   The write goes through the write gate (a secret in the content blocks it even with
   `--yes`). Report where the new skill was written.
