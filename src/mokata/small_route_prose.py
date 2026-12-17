"""0.0.31 X1 (SX-6, D23/D32/D36) — the small route, as the spec skill says it.

Moved out of `skills.py` by a pure move (0.0.31 X1 final merge: the size limit). `skills.py` keeps a
cheap import surface, so this module imports nothing.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

SPEC_SMALL_ROUTE = (
    "\n\n## The small route\n"
    "A change that edits at most 3 EXISTING files outside the test roots, by at most 40 lines, "
    "with at most 3 criteria and exactly 1 task, may skip brainstorm: send `route: \"small\"` to "
    "`spec_emit` (`mokata spec emit --small`). Nothing else is skipped. mokata measures the run's "
    "own tree against its base and REFUSES the route (`gate: small-route`) unless the whole change "
    "provably fits: new, binary, renamed or symlinked files, build and CI files, and the modules "
    "that enforce mokata's gates are not small; a run that is not registered, or a tree mokata "
    "cannot be sure of, is refused as unknown. At most 3 small specs per branch since its last "
    "standard spec. Review re-measures the change, and ship refuses one that grew or changed "
    "after review. To widen a small spec, amend it with `route: \"standard\"` — it leaves the "
    "small route."
)
