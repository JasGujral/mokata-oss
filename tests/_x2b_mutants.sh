#!/bin/bash
# Drives 0.0.31 X2b's mutants (design 6, M17-M21 plus the limit edges) through scripts/mutate.sh, the ONLY sanctioned mutator.
#
#   PYTHON=/path/to/venv/bin/python tests/_x2b_mutants.sh
#
# WHAT THIS BATCH GRADES: that the derived size test (tests/test_x2_size_limits.py) really reds on a planted offender,
# on a ledger row that grew or went stale, and on a miscounted line. Every mutant weakens one rule of the test's own
# logic; each must go RED.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
M="${MUTATE_SH:-scripts/mutate.sh}"
PY="${PYTHON:-python3}"

F=tests/test_x2_size_limits.py
T='test_x2_size_limits.py'

TOTAL=10
ran=0; red=0; green=0; survivors=""

printf '================================================================================\n'
printf 'STEP 0 — GREEN BASELINE (no mutation applied). Nothing is graded until this passes.\n'
printf '================================================================================\n'
if ! PYTHONDONTWRITEBYTECODE=1 "$PY" -m unittest discover -s tests -t tests -p "$T" >/dev/null 2>&1
then
    printf '\nBATCH REFUSED — %s is not green before mutant 1.\n' "$T"
    printf 'Every RED this batch could print would be unattributable. Fix the tree first.\n'
    exit 75
fi
printf 'Baseline GREEN. Grading %s mutants.\n\n' "$TOTAL"

mutant() {
    local label="$1" rc=0 out
    ran=$((ran + 1))
    out="$("$M" "$@")" || rc=$?
    if [ -n "$out" ]; then printf '%s\n' "$out"; fi
    if [ "$rc" -ne 0 ]; then
        printf '\nBATCH ABORTED — mutate.sh exited %s on mutant %s of %s\n' "$rc" "$ran" "$TOTAL"
        printf '  mutant: %s\n' "$label"
        printf '  %s of %s mutants NEVER RAN. THIS BATCH DID NOT PASS.\n' "$((TOTAL - ran))" "$TOTAL"
        exit "$rc"
    fi
    case "$out" in
        RED*)   red=$((red + 1)) ;;
        GREEN*) green=$((green + 1)); survivors="$survivors  - $label"$'\n' ;;
        *)      printf '\nBATCH ABORTED — exit 0 with no verdict on mutant %s of %s (%s): %s\n' \
                    "$ran" "$TOTAL" "$label" "${out:-<nothing>}"; exit 70 ;;
    esac
}

# ==== the limits and the ceilings ==============================================================

mutant "M17 a function is measured end_lineno - lineno (the def line dropped) — 101 lines reads as 100" "$F" \
  '                length = child.end_lineno - child.lineno + 1' \
  '                length = child.end_lineno - child.lineno' "$T"

mutant "M18 a hot file may EXCEED its ceiling by one (>= for >) — the ceiling is a suggestion" "$F" \
  '        elif n > file_rows[rel]:' \
  '        elif n > file_rows[rel] + 1:' "$T"

mutant "M19 the stale func-row check is off — a function cut to 100 keeps its row forever" "$F" \
  '        elif n <= LIMIT_FUNC:' \
  '        elif False:' "$T"

mutant "M20 nested functions are not walked — a 150-line helper inside a function is invisible" "$F" \
  '                walk(child, name + ".")' \
  '                pass' "$T"

mutant "M21 lines are counted with splitlines() — a form feed or lone CR becomes a line" "$F" \
  '    return data.count(b"\n") + (0 if data.endswith(b"\n") else 1)' \
  '    return len(data.decode("utf-8", "replace").splitlines())' "$T"

mutant "M22 the file limit is 1,501 (<= LIMIT + 1) — one line over is legal" "$F" \
  '        if n <= LIMIT_FILE:' \
  '        if n <= LIMIT_FILE + 1:' "$T"

mutant "M23 the stale file-row check is off — a split file keeps its ledger row" "$F" \
  '        elif files[rel] <= LIMIT_FILE:' \
  '        elif False:' "$T"

mutant "M24 the header total is not enforced — the func ledger can grow silently" "$F" \
  '    if len(func_rows) > total:' \
  '    if False:' "$T"

mutant "M25 vendor JS is measured — a third-party bundle reds the rule" "$F" \
  '        return rel.startswith(JS_PREFIX) and JS_VENDOR not in parts' \
  '        return rel.startswith(JS_PREFIX)' "$T"

mutant "M26 an unlisted oversized function is let through — the ledger is a licence for every function in a file" "$F" \
  '        if n > LIMIT_FUNC and (rel, name) not in func_rows:' \
  '        if n > LIMIT_FUNC and rel not in {r for r, _ in func_rows}:' "$T"

printf '\n================================================================================\n'
printf 'X2B SIZE-TEST MUTANTS: %s ran of %s — %s RED / %s GREEN\n' \
    "$ran" "$TOTAL" "$red" "$green"
if [ "$ran" -ne "$TOTAL" ]; then
    printf 'BATCH INCOMPLETE — %s of %s never ran. Not a score.\n' "$((TOTAL - ran))" "$TOTAL"
    printf '================================================================================\n'
    exit 71
fi
if [ -n "$survivors" ]; then
    printf 'SURVIVORS (each is a pin that does not grade):\n%s' "$survivors"
    printf '================================================================================\n'
    exit 1
fi
printf 'Every mutant was caught.\n'
printf '================================================================================\n'
