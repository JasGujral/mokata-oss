#!/usr/bin/env bash
# Drives the 0.0.31 X1 mutants (small route, briefing for long-lived repos, router extras) through
# scripts/mutate.sh — the ONLY sanctioned mutator. Never hand-edit a file to see whether a test
# catches it.
#
#   PYTHON=/path/to/venv/bin/python tests/_x1_mutants.sh
#
# Consumes mutate.sh's EXIT CONTRACT: a VERDICT (RED/GREEN) is a completed run; any harness
# failure STOPS THE BATCH DEAD, because on exit 4 the mutator deliberately leaves the target
# mutated. Satisfies tests/_mutant_driver_contract.py.
#
# The twenty-three mutants are the design note's §7 list, one per guard:
#   M1  the file bound +1                          -> A1      test_x1_small_route
#   M2  the literal-path check dropped             -> A1      test_x1_small_route
#   M3  the measure filtered to authorized files   -> A3, A4  test_x1_small_route*
#   M4  ship ignores the route                     -> A3      test_x1_small_route
#   M5  unknown read as held                       -> A8, T1-T6 test_x1_small_route*
#   M6  the registration check removed             -> A7      test_x1_small_route
#   M7  the amend recheck skipped                  -> A2      test_x1_small_route
#   M8  the finish index not read                  -> B2      test_x1_briefing_long_lived
#   M9  the playbook finally removed               -> B1      test_x1_briefing_long_lived
#   M10 the idle selector ignores claims           -> B3      test_x1_briefing_long_lived
#   M11 the structure line's test filter removed   -> B5      test_x1_briefing_long_lived
#   M12 the typed-then-Skill dedupe off            -> R1      test_x1_route_ledger
#   M13 the prompt hook record skipped             -> R3      test_x1_route_ledger
#   M14 never-fired from a constant                -> R4      test_x1_route_ledger
#   M15 the palette ignores the window's root      -> P1      test_x1_palette_router
#   M16 the digest compare removed                 -> A3b     test_x1_small_route
#   M17 run_tree falls back to root on unknown     -> T7      test_x1_small_route_tree
#   M18 test roots by name pattern (is_test_path)  -> A9      test_x1_small_route_tree
#   M19 eligibility clause (b) dropped             -> A10     test_x1_small_route*
#   M20 the base is HEAD                           -> A12     test_x1_small_route_tree
#   M21 the finish index as one shared key         -> B2      test_x1_briefing_long_lived
#   M22 the store door ignores os.rename           -> B6      test_x1_store_door
#   M23 the streak cap off                         -> A13     test_x1_small_route
#   M24 the streak counts by name only             -> fix1 M1 test_x1_small_route
#   M25 the reset is written by name only          -> fix1 M1 test_x1_small_route
#   M26 the fork point bounds only a linked tree   -> fix1 M2 test_x1_small_route
#   M27 a split-out gate source is not followed    -> fix1 M3 test_x1_small_route_tree
#   M28 a relative import resolved against mokata. -> fix1 M3 test_x1_small_route_tree

set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
M="${MUTATE_SH:-scripts/mutate.sh}"
PY="${PYTHON:-python3}"

TOTAL=28
ran=0; red=0; green=0; survivors=""

# No step-0 baseline here, on purpose: mutate.sh runs its OWN baseline of each mutant's pattern
# with the target pristine and exits 7 (BASELINE-NOT-GREEN) when it is red, and this driver stops
# dead on any non-zero exit. A whole-batch baseline over test_x1_* repeated that check and cost
# minutes, which put this driver past test_a9's 120 s sweep timeout on Windows (the sweep stubs
# the mutator, so the baseline was the only real work it ran).
printf 'Grading %s mutants (mutate.sh baselines each pattern itself; exit 7 stops the batch).\n\n' "$TOTAL"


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


SR=src/mokata/small_route.py
PE=src/mokata/progress_events.py
T_SR='test_x1_small_route*.py'
T_B='test_x1_briefing_long_lived.py'
T_R='test_x1_route_ledger.py'

mutant "M1 the file bound +1" "$SR" \
  'MAX_FILES = 3' \
  'MAX_FILES = 4' "$T_SR"

mutant "M2 the literal-path check dropped" "$SR" \
  '        if any(c in _GLOB for c in p) or p.startswith("/") or ".." in p.split("/"):' \
  '        if False:' "$T_SR"

mutant "M3 the measure filtered to the authorized files" "$SR" \
  '        if under(path, roots):
            continue
        counted.append(path)
        refusals += _tracked_rules(' \
  '        if under(path, roots) or path not in auth:
            continue
        counted.append(path)
        refusals += _tracked_rules(' "$T_SR"

mutant "M4 ship ignores the route" "$PE" \
  '    route = small_route.run_route(root, run_id)
    if route is None:
        return None
    unblock =' \
  '    route = None
    if route is None:
        return None
    unblock =' "$T_SR"

mutant "M5 unknown read as held" "$SR" \
  '        if m.held is not True:
            refusals =' \
  '        if m.held is False:
            refusals =' "$T_SR"

mutant "M6 the registration check removed" "$SR" \
  '    if not _registered(root, run_id):' \
  '    if False:' "$T_SR"

mutant "M7 the amend recheck skipped" "$SR" \
  '    refusals = _measured_refusals(tree, str(old.get("base") or ""), spec)' \
  '    refusals = []' "$T_SR"

mutant "M8 the finish index not read" src/mokata/progress.py \
  '    index, _bad = read_finish_index(getattr(store, "root", "") or "")' \
  '    index, _bad = {}, []' "$T_B"

mutant "M9 the playbook finally removed" src/mokata/playbook.py \
  '    finally:
        _finish_own_run(surface)' \
  '    finally:
        pass' "$T_B"

mutant "M10 the idle selector ignores claims" src/mokata/progress.py \
  '        if run_claimants(root, r):
            continue' \
  '        if False:
            continue' "$T_B"

mutant "M11 the structure line's test filter removed" src/mokata/knowledge/layer.py \
  '        count, outside, tops = ast.structure(top_n=top_n, test_roots=roots)' \
  '        count, outside, tops = ast.structure(top_n=top_n, test_roots=())' "$T_B"

mutant "M12 the typed-then-Skill dedupe off" src/mokata/route_ledger.py \
  '        if prev and prev[0] == unit and prev[1] == "typed" and e.get("via") == "skill":' \
  '        if False:' "$T_R"

mutant "M13 the prompt hook record skipped" src/mokata/hook_cli.py \
  '        record_typed(root, prompt)' \
  '        pass' "$T_R"

mutant "M14 never-fired from a constant" src/mokata/route_ledger.py \
  '    never = [u for u in sorted(load()["units"]) if u not in b["units_seen"]]' \
  '    never = [u for u in ("spec", "test") if u not in b["units_seen"]]' "$T_R"

mutant "M15 the palette ignores the window's root" src/mokata/ide/features/palette.py \
  '        return _route(q, context_for(ctx.state.root)).to_dict()' \
  '        return _route(q, context_for(".")).to_dict()' 'test_x1_palette_router.py'

mutant "M16 the digest compare removed" "$PE" \
  '    if stamp.get("base") != m.base or stamp.get("digest") != m.digest:' \
  '    if stamp.get("base") != m.base:' "$T_SR"

mutant "M17 run_tree falls back to root on unknown" "$SR" \
  '        if isinstance(path, Unknown):
            return path
        with _open_git(path) as g:' \
  '        if isinstance(path, Unknown):
            path = root
        with _open_git(path) as g:' "$T_SR"

mutant "M18 test roots by name pattern (is_test_path)" src/mokata/test_roots.py \
  '    return any(path == r or path.startswith(r + "/") for r in roots)' \
  '    from .gate_hook import is_test_path
    return is_test_path(path)' "$T_SR"

mutant "M19 eligibility clause (b) dropped" "$SR" \
  '    if ext != ".md" and (ext not in _SOURCE_EXTS or ext in _INELIGIBLE_EXTS):' \
  '    if False:' "$T_SR"

mutant "M20 the base is HEAD" "$SR" \
  '    base = cands[0]
    for c in cands[1:]:' \
  '    base = tree.head
    for c in []:' "$T_SR"

mutant "M21 the finish index as one shared key" src/mokata/progress_finish.py \
  '    store.write(FINISH_PREFIX + run_id,' \
  '    store.write(FINISH_PREFIX + "all",' "$T_B"

mutant "M22 the store door ignores os.rename" tests/_store_door.py \
  'EVENTS = frozenset({"open", "os.rename", "os.replace", "sqlite3.connect"})' \
  'EVENTS = frozenset({"open", "os.replace", "sqlite3.connect"})' 'test_x1_store_door.py'

mutant "M23 the streak cap off" "$SR" \
  '    if n >= STREAK_CAP:' \
  '    if False:' "$T_SR"
# ---- fix round 1 (M1-M3): each new rule has its own mutant.
mutant "M24 the streak counts by name only" "$SR" \
  '        elif base and r.get("base") == base and at > since_base:' \
  '        elif False:' "$T_SR"

mutant "M25 the reset is written by name only" "$SR" \
  '        if isinstance(base, str):
            store.write(_base_key(base), dict(rec, base=base))' \
  '        if False:
            store.write(_base_key(base), dict(rec, base=base))' "$T_SR"

mutant "M26 the fork point bounds only a linked tree" "$SR" \
  '    if shas:
        cands.append(shas[-1])
    if tree.linked:' \
  '    if shas and tree.linked:
        cands.append(shas[-1])
    if tree.linked:' "$T_SR"

mutant "M27 a split-out gate source is not followed" "$SR" \
  '            out |= _split_out_sources(tree, ep)' \
  '            pass' "$T_SR"

mutant "M28 a relative import resolved against mokata. alone" "$SR" \
  '            up = pkg[:len(pkg) - (node.level - 1)] if node.level else []' \
  '            up = ["mokata"] if node.level else []' "$T_SR"
printf '\n================================================================================\n'
printf 'X1 MUTANT BATCH — %s of %s ran · %s RED · %s GREEN\n' "$ran" "$TOTAL" "$red" "$green"
if [ "$ran" -ne "$TOTAL" ]; then
    printf 'INCOMPLETE — %s mutants never ran.\n' "$((TOTAL - ran))"
    printf '================================================================================\n'
    exit 71
fi
if [ "$green" -ne 0 ]; then
    printf 'SURVIVORS (the pin did NOT catch these):\n%s' "$survivors"
    printf '================================================================================\n'
    exit 72
fi
printf 'Every mutant was caught.\n'
printf '================================================================================\n'
