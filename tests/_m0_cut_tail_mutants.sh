#!/usr/bin/env bash
# 0.0.31 M0, rows 2 and 3 of the cut-tail must-fixes, through scripts/mutate.sh (doc 85 §7b).
#
#   PYTHON=/path/to/venv/bin/python bash tests/_m0_cut_tail_mutants.sh
#
# Row 2 `SECRET-GUARD-64MIB-WINDOWS-AT-BUDGET`: the pure grader `grade_64mib` and the product mutant
# that makes the guard ask at once (the real 64 MiB run must red everywhere under it).
# Row 3 `E2E-LSP-CALLER-ORDER-FIREFOX`: the e2e flows need Playwright and a browser; they are graded
# in CI (both browsers), not here — see M0's report for where they ran.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
M="${MUTATE_SH:-$ROOT/scripts/mutate.sh}"
export PYTHON="${PYTHON:-python3}"

G=tests/test_c_secret_guard_never_fails_open.py
T='test_c_secret_guard_never_fails_open.py'

TOTAL=5
ran=0; red=0; green=0; survivors=""

mutant() {
    local label="$1" rc=0 out
    ran=$((ran + 1))
    out="$("$M" "$@")" || rc=$?
    if [ -n "$out" ]; then printf '%s\n' "$out"; fi
    if [ "$rc" -ne 0 ]; then
        printf 'BATCH ABORTED — mutate.sh exited %s on mutant %s of %s (%s)\n' "$rc" "$ran" "$TOTAL" "$label"
        exit "$rc"
    fi
    case "$out" in
        RED*)   red=$((red + 1)) ;;
        GREEN*) green=$((green + 1)); survivors="$survivors  - $label"$'\n' ;;
        *)      printf 'BATCH ABORTED — no verdict on mutant %s (%s)\n' "$ran" "$label"; exit 70 ;;
    esac
}

mutant "G1 ★ the grader drops lo: an ask that never spent the budget passes" "$G" \
  '    if took < lo:' \
  '    if False:' "$T"

mutant "G2 the grader drops hi: a late ask passes" "$G" \
  '    if took >= hi:' \
  '    if False:' "$T"

mutant "G3 any exit code is accepted as a block" "$G" \
  '    if rc == 2:' \
  '    if rc in (1, 2):' "$T"

mutant "G4 ★ rc 0 without an ask payload is accepted (fail-open)" "$G" \
  '        return "rc 0 without an ask payload: FAIL-OPEN (stdout %r)" % out[:200]' \
  '        return None' "$T"

mutant "P1 ★★ product: the guard asks at once (budget <= 0 always) — the real 64 MiB run reds" \
  src/mokata/hook_cli.py \
  '    if budget <= 0:' \
  '    if True:' "$T"

printf '\nM0 cut-tail mutants: %s ran of %s — %s RED, %s GREEN\n' "$ran" "$TOTAL" "$red" "$green"
[ "$ran" -eq "$TOTAL" ] || exit 71
if [ "$green" -ne 0 ]; then printf 'SURVIVORS:\n%s' "$survivors"; exit 1; fi
printf 'All %s RED.\n' "$TOTAL"
