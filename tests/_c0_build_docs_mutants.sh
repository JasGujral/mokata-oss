#!/usr/bin/env bash
# Drives the 0.0.31 C0-internal mutant list through scripts/mutate.sh, the ONLY sanctioned mutator
# (doc 85 §7b). Never hand-edit a file to see whether a test catches it.
#
#   PYTHON=/path/to/venv/bin/python tests/_c0_build_docs_mutants.sh
#
# Consumes mutate.sh's EXIT CONTRACT: a VERDICT (RED/GREEN) is a completed run; any harness failure
# STOPS THE BATCH DEAD, because on exit 4 the mutator deliberately leaves the target mutated.
#
# The subject is `tests/test_c0_build_docs_one_home.py`: one declaration (INDEX), the tree derived against it.
# The real tree grades clean on purpose, so every claim about catching a defect rests on the PLANTED cells,
# and these mutants are what grade them. Never run a test suite while this batch runs in the same tree.
# (Not a mutant, on purpose: dropping the tracker-gate probe from the class guard. Nothing grades that the guard
# covers EVERY path the class reads: `_shipped_reads` asks only that a guard exists. Disclosed in the report.)
#
#   M1-M4   the living set and the INDEX tables      M5-M7   the D14 shipped-row predicate
#   M8-M10  the released-handoff control             M11-M13 the baton, doc 02 and the citations
#   M14-M19 the anti-vacuity floors                  M20     the mirror-boundary guard
#   M21-M25 the whole-row residual grader (D14, fix round 1): archived rows that still name open work
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
M="${MUTATE_SH:-scripts/mutate.sh}"

D=tests/test_c0_build_docs_one_home.py
T='test_c0_build_docs_one_home.py'

TOTAL=25
ran=0; red=0; green=0; survivors=""

mutant() {
    local label="$1" rc=0 out
    ran=$((ran + 1))
    out="$("$M" "$@")" || rc=$?
    if [ -n "$out" ]; then printf '%s\n' "$out"; fi
    if [ "$rc" -ne 0 ]; then
        printf '\n================================================================================\n'
        printf 'BATCH ABORTED — mutate.sh exited %s on mutant %s of %s\n' "$rc" "$ran" "$TOTAL"
        printf '  mutant: %s\n' "$label"
        printf '  %s of %s mutants NEVER RAN. THIS BATCH DID NOT PASS — it stopped here.\n' \
            "$((TOTAL - ran))" "$TOTAL"
        printf '================================================================================\n'
        exit "$rc"
    fi
    case "$out" in
        RED*)   red=$((red + 1)) ;;
        GREEN*) green=$((green + 1)); survivors="$survivors  - $label"$'\n' ;;
        *)      printf '\nBATCH ABORTED — exit 0 with no verdict on mutant %s of %s (%s): %s\n' \
                    "$ran" "$TOTAL" "$label" "${out:-<nothing>}"; exit 70 ;;
    esac
}

# ==== the living set and the INDEX tables =======================================================

mutant "M1 the living limit is raised, so a tenth living row is accepted" "$D" \
  'LIVING_LIMIT = 9' \
  'LIVING_LIMIT = 10' "$T"

mutant "M2 the living-set comparison is one-directional: an INDEX row naming a missing file passes" "$D" \
  '    for gone in sorted(declared - top):' \
  '    for gone in sorted(declared - declared):' "$T"

mutant "M3 the other direction: an unlisted top-level doc passes" "$D" \
  '    for extra in sorted(top - declared):' \
  '    for extra in sorted(top - top):' "$T"

mutant "M4 the in-force release-event check is removed: a doc past its archive cut stays green" "$D" \
  '        if m and int(m.group(1)) in released and name in top:' \
  '        if False:' "$T"

# ==== the D14 predicate =========================================================================

mutant "M5 the predicate drops the closing-word branch: a row that says CLOSED is never moved" "$D" \
  '        closing = st.startswith("✅") or bool(_CLOSE.match(re.sub(r"^[^\w]+", "", st)))' \
  '        closing = st.startswith("✅")' "$T"

mutant "M6 a bare green dot (a Low) is treated as shipped" "$D" \
  '        closing = st.startswith("✅") or bool(_CLOSE.match(re.sub(r"^[^\w]+", "", st)))' \
  '        closing = st.startswith("✅") or st.startswith("🟢") or bool(_CLOSE.match(re.sub(r"^[^\w]+", "", st)))' "$T"

mutant "M7 the open-word guard is dropped: a row that is shipped but still owed is moved" "$D" \
  '        elif _OPEN_WORDS.search(re.sub(r"`[^`]*`", "", st)):' \
  '        elif False:' "$T"

# ==== the released-handoff control ==============================================================

mutant "M8 the released-minor derivation returns the empty set" "$D" \
  '    return frozenset(int(m.group(1)) for m in (_TAG.match(t) for t in tags) if m)' \
  '    return frozenset()' "$T"

mutant "M9 the handoff allowlist accepts any NNNN- entry, released or not" "$D" \
  '        elif int(m.group(1)) in released:' \
  '        elif False:' "$T"

mutant "M10 an unnumbered handoff entry is accepted" "$D" \
  '        if m is None:
            report.named("HANDOFF-UNNUMBERED"' \
  '        if False:
            report.named("HANDOFF-UNNUMBERED"' "$T"

# ==== the baton, doc 02, doc 84 headings and the citations ======================================

mutant "M11 the baton check counts the headings only: two markers pass" "$D" \
  '    if markers != 1:' \
  '    if False:' "$T"

mutant "M12 a second RELEASED close-out in doc 02 is accepted" "$D" \
  '    if released_n > 1:' \
  '    if released_n > 5:' "$T"

mutant "M13 an IN FLIGHT entry of a tagged release is accepted" "$D" \
  '        elif ("IN FLIGHT" in rest or "BUILT" in rest) and n in released:' \
  '        elif ("IN FLIGHT" in rest or "BUILT" in rest) and False:' "$T"

# ==== the anti-vacuity floors (each one planted case) ===========================================

mutant "M14 a citation resolver that skips archive/ paths: a missing archive file is not named" "$D" \
  '            if not tree.has(tok):' \
  '            if not tree.has(tok) and not tok.startswith("archive/"):' "$T"

mutant "M15 the zero-citations floor is removed" "$D" \
  '    if cited == 0:' \
  '    if False:' "$T"

mutant "M16 the doc 84 Status-cell floor is removed" "$D" \
  '    if with_status == 0:' \
  '    if False:' "$T"

mutant "M17 the no-tags floor is removed: an empty tag list reads clean" "$D" \
  '    if not released:' \
  '    if False:' "$T"

mutant "M18 the shallow-clone floor is removed" "$D" \
  '    if shallow:' \
  '    if False:' "$T"

mutant "M19 the empty-INDEX-table floor is removed" "$D" \
  '    if living is None or inforce is None or not living:' \
  '    if False:' "$T"

# ==== the mirror-boundary guard =================================================================

mutant "M20 the class guard is removed from the real-tree class: SHIPPED-TEST-READS-INTERNAL-FILE reds" "$D" \
  '@unittest.skipUnless(os.path.exists(INDEX) and os.path.exists(TRACKER_GATE),' \
  '@unittest.skipUnless(True,' 'test_s28_shipped_reads_guarded.py'

# ==== the whole-row residual grader (D14: the Status cell alone is not the test) =================

mutant "M21 the Target-cell check is removed: an archived row whose Target says -> or awaits passes" "$D" \
  '_RESIDUAL_TARGET = re.compile(r"->|\bawaits?\b", re.I)' \
  '_RESIDUAL_TARGET = re.compile(r"(?!)")' "$T"

mutant "M22 the Status-cell check is removed: an archived row that says not fixed / still owed passes" "$D" \
  '_RESIDUAL_STATUS = re.compile(r"not fixed|still owed", re.I)' \
  '_RESIDUAL_STATUS = re.compile(r"(?!)")' "$T"

mutant "M23 the parent-citation test is dropped: every residual is named even when an open row cites it" "$D" \
  '        if rid not in rows:' \
  '        if True:' "$T"

mutant "M24 the parent-citation test is inverted: a residual no open row cites passes" "$D" \
  '        if rid not in rows:' \
  '        if rid in rows:' "$T"

mutant "M25 the missing-84a floor is removed: no archive file reads clean" "$D" \
  '        if a84 is None:' \
  '        if False:' "$T"

# ==== verdict ===================================================================================

printf '\n================================================================================\n'
printf 'C0 BUILD-DOCS MUTANTS: %s ran of %s — %s RED, %s GREEN\n' "$ran" "$TOTAL" "$red" "$green"
if [ "$green" -ne 0 ]; then
    printf 'SURVIVORS (each is a pin that does not grade):\n%s' "$survivors"
    printf '================================================================================\n'
    exit 1
fi
printf 'Every mutant was caught.\n'
printf '================================================================================\n'
