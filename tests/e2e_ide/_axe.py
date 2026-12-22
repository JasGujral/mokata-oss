"""The accessibility gate of the IDE e2e suite (0.0.32 H5b, AX-6): axe-core over what a flow has on screen.

axe-core is pinned with its sha512 in `requirements/axe/` (CI-only; never shipped, never a runtime dependency) and
installed by both ide-e2e jobs with `npm ci --ignore-scripts --prefix requirements/axe`. It enters the page through
the devtools protocol (`page.evaluate` of its source), the way the harness's `until` already reads the page: never
as a page <script> and never by switching the page's CSP off, so the page under test is the page users get.

    import _axe
    _axe.gate(self, "Review")        # in an IdeFlow step: red on any violation, naming rule, nodes and where

Missing axe is what a missing browser is (`_harness`): the step skips, and under `MOKATA_REQUIRE_E2E=1` (CI) it is
a failure. A run that checked nothing (no passes, violations or incomplete) is a failure, never a green.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import os

import _harness as H

AXE_JS = os.path.join(H.ROOT, "requirements", "axe", "node_modules", "axe-core", "axe.min.js")
INSTALL = "npm ci --ignore-scripts --no-audit --no-fund --prefix requirements/axe"
#: WCAG 2.2 AA, the standing bar (doc 114 §6.3): every success criterion axe can test at A and AA.
TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]

_RUN = """async (tags) => {
  const r = await axe.run(document, {runOnly: {type: 'tag', values: tags}, resultTypes: ['violations']});
  const nodes = (v) => v.nodes.slice(0, 6).map((n) => n.target.join(' ') + ' : '
    + String(n.failureSummary || '').split('\\n').slice(1).join(' ').trim());
  return {passes: r.passes.length, incomplete: r.incomplete.map((v) => v.id + ' x' + v.nodes.length),
          violations: r.violations.map((v) => ({id: v.id, impact: v.impact, count: v.nodes.length, nodes: nodes(v)}))};
}"""


def source():
    """axe's source, or None when `requirements/axe` has not been installed here."""
    try:
        with open(AXE_JS, encoding="utf-8") as fh:
            return fh.read()
    except FileNotFoundError:
        return None


def run(page):
    """Inject axe (once per document) and run it on the whole page. Returns
    {passes, incomplete: ["rule xN"], violations: [{id, impact, count, nodes}]}; None when axe is not installed."""
    src = source()
    if src is None:
        return None
    if not page.evaluate("typeof window.axe === 'object'"):
        page.evaluate(src + "\n;0")
    return page.evaluate(_RUN, TAGS)


def problems(result, where):
    """The gate's verdict on one `run` result: [] is green. Zero checks is a red, not a pass."""
    if not result["passes"] and not result["violations"] and not result["incomplete"]:
        return ["%s: axe checked nothing" % where]
    return ["%s: %s (%s, %d node(s)): %s" % (where, v["id"], v["impact"], v["count"], " | ".join(v["nodes"]))
            for v in result["violations"]]


def gate(flow, where):
    """Red the flow's step on any WCAG A/AA violation axe finds on the page as it stands."""
    result = run(flow.page)
    if result is None:
        msg = "axe-core is not installed (%s); install it with: %s" % (AXE_JS, INSTALL)
        if H.REQUIRED:
            flow.fail("MOKATA_REQUIRE_E2E=1 but " + msg)
        flow.skipTest(msg)
    bad = problems(result, where)
    flow.assertEqual([], bad, "\n".join(bad) + ("\n(incomplete, for review: %s)" % ", ".join(result["incomplete"])
                                                 if result["incomplete"] else ""))
    return result
