#!/usr/bin/env bash
# Drives the 0.0.31 H3R1 mutants (findable surface + router) through scripts/mutate.sh — the ONLY
# sanctioned mutator. Never hand-edit a file to see whether a test catches it.
#
#   PYTHON=/path/to/venv/bin/python tests/_h3r1_mutants.sh
#
# Consumes mutate.sh's EXIT CONTRACT: a VERDICT (RED/GREEN) is a completed run; any harness
# failure STOPS THE BATCH DEAD, because on exit 4 the mutator deliberately leaves the target
# mutated. Satisfies tests/_mutant_driver_contract.py.
#
# The eighteen mutants are the design note's §6 list, one per guard:
#   M1  catalog generator skips the MCP units            -> T1  test_h3_catalog_generated
#   M2  add_command drops the group                      -> T2  test_h3_catalog_generated
#   M3  render_skill_md ignores the routing keys         -> T3b test_h3_routing_keys_at_source
#   M4  --help prints start-here out of J2's order       -> T4  test_h3_grouped_help
#   M5  README's count typed, not derived                -> T5  test_h3_grouped_help
#   M6  the SX-2 overlap check returns nothing           -> T6  test_h3_grouped_help
#   M7  strict mode blanks code spans                    -> T7  test_h3_sx4_internal_ids
#   M8  the JS walker drops non-literal sinks            -> T7  test_h3_sx4_internal_ids
#   M9  the router loses its tie-break                   -> T8  test_r1_router
#   M10 the margin (and tie) check removed               -> T9  test_r1_router
#   M11 context boosts zeroed                            -> T10 test_r1_router
#   M12 the held-out floor compare inverted              -> T11h test_r1_router_heldout
#   M13 a re-record re-reads the live listing            -> T12 test_r1_listing_ceiling
#   M14 core typed (nothing derived from the bodies)     -> T13 test_r1_mcp_tiers
#   M15 C3 compares the first listing to the registry    -> T13 test_r1_mcp_tiers
#   M16 the stat recorder records nothing                -> T14 test_r1_hints_probed
#   M17 the hint's stage-change check always passes      -> T15 test_r1_hint
#   M18 the hint default flipped against the measurement -> T15b test_r1_hint

set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
M="${MUTATE_SH:-scripts/mutate.sh}"
PY="${PYTHON:-python3}"

TOTAL=18
ran=0; red=0; green=0; survivors=""

# ---- step 0: the green baseline ---------------------------------------------------------------
printf '================================================================================\n'
printf 'STEP 0 — GREEN BASELINE (no mutation applied). Nothing is graded until this passes.\n'
printf '================================================================================\n'
BASE_LOG="$(mktemp "${TMPDIR:-/tmp}/h3r1-baseline.XXXXXX" 2>/dev/null)" || BASE_LOG=""
if [ -z "$BASE_LOG" ] || [ ! -f "$BASE_LOG" ]; then
    printf '\nHARNESS FAILURE — this driver could not create its own baseline log.\n'
    printf '  NOTHING IS WRONG WITH THE TREE and nothing was graded. The fault is in this script.\n'
    printf '  Exit 76 means the DRIVER broke; exit 75 means the SUBJECT was red. They are not the same.\n'
    exit 76
fi
PYTHONDONTWRITEBYTECODE=1 "$PY" -m unittest discover -s tests -t tests \
    -p 'test_h3_*.py' > "$BASE_LOG" 2>&1
BASE_RC=$?
if [ "$BASE_RC" -eq 0 ]; then
    PYTHONDONTWRITEBYTECODE=1 "$PY" -m unittest discover -s tests -t tests \
        -p 'test_r1_*.py' >> "$BASE_LOG" 2>&1
    BASE_RC=$?
fi
tail -5 "$BASE_LOG"
if [ "$BASE_RC" -ne 0 ]; then
    printf '\nBATCH REFUSED — the graded suite is not green before mutant 1 (exit %s).\n' "$BASE_RC"
    printf 'Every RED this batch could print would be unattributable. Fix the tree first.\n'
    rm -f "$BASE_LOG"
    exit 75
fi
rm -f "$BASE_LOG"
printf 'Baseline GREEN (exit %s). Grading %s mutants.\n\n' "$BASE_RC" "$TOTAL"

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

CAT=src/mokata/catalog.py
ROUTER=src/mokata/skill_router.py

mutant "M1 the catalog generator skips the MCP units" "$CAT" \
  '    tools = _mcp_tools() if tools is None else tools' \
  '    tools = [] if tools is None else tools' 'test_h3_catalog_generated.py'

mutant "M2 add_command drops the group" src/mokata/cli_commands/_common.py \
  '        "group": group, "help": help,' \
  '        "group": None, "help": help,' 'test_h3_catalog_generated.py'

mutant "M3 render_skill_md ignores the routing keys" src/mokata/agent_skills.py \
  '    routing = "".join(f"{k}: {v}\n" for k, v in src.routing)' \
  '    routing = ""' 'test_h3_routing_keys_at_source.py'

mutant "M4 --help prints start-here out of J2 order" "$CAT" \
  '    for n in cat["start_here"]:' \
  '    for n in sorted(cat["start_here"]):' 'test_h3_grouped_help.py'

mutant "M5 README count typed, not derived" "$CAT" \
  '             f"The CLI has {len(clis)} commands in nine groups' \
  '             f"The CLI has 69 commands in nine groups' 'test_h3_grouped_help.py'

mutant "M6 the SX-2 overlap check returns nothing" "$CAT" \
  '    return [(ov, a, b) for ov, a, b in Model(us).overlaps() if ov > OVERLAP_MAX]' \
  '    return []' 'test_h3_grouped_help.py'

mutant "M7 strict mode blanks code spans" src/mokata/jargon.py \
  '    raw = text.translate(_HYPHEN_LOOKALIKES) if strict else folded' \
  '    raw = folded' 'test_h3_sx4_internal_ids.py'

mutant "M8 the JS walker drops non-literal sinks" tests/_sx4_corpus.py \
  '            non.append(" ".join(m.group(0).split()))' \
  '            pass' 'test_h3_sx4_internal_ids.py'

mutant "M9 the router loses its tie-break" "$ROUTER" \
  '    for name in sorted(model.pos):
        s = model._score(seq, ts, bi, name)
        add, why = _boost(units[name], ctx)
        matched = [raw for t, raw in words.items() if t in model.pos[name]]
        if matched:
            why = ["matched: " + " ".join(matched)] + why
        scored.append((name, round(s + add, 4), why))
    scored.sort(key=lambda x: (-x[1], x[0]))' \
  '    for name in model.pos:
        s = model._score(seq, ts, bi, name)
        add, why = _boost(units[name], ctx)
        matched = [raw for t, raw in words.items() if t in model.pos[name]]
        if matched:
            why = ["matched: " + " ".join(matched)] + why
        scored.append((name, round(s + add, 4), why))
    scored.sort(key=lambda x: -x[1])' 'test_r1_router.py'

mutant "M10 the margin and tie check removed" "$ROUTER" \
  '    if first >= floor and first > second and first - second >= margin:' \
  '    if first >= floor:' 'test_r1_router.py'

mutant "M11 context boosts zeroed" "$ROUTER" \
  'STATE_BOOST = 3.0
FILE_BOOST = 3.0' \
  'STATE_BOOST = 0.0
FILE_BOOST = 0.0' 'test_r1_router.py'

mutant "M12 the held-out floor compare inverted" tests/test_r1_router_heldout.py \
  '           for k in ("top1", "top3", "confusion") if measured[k] < rec["floors"][k]]' \
  '           for k in ("top1", "top3", "confusion") if measured[k] > rec["floors"][k]]' \
  'test_r1_router_heldout.py'

mutant "M13 a re-record re-reads the live listing" scripts/skill_evals.py \
  '        "listing": (old or {}).get("listing") or listing_now(root),' \
  '        "listing": listing_now(root),' 'test_r1_listing_ceiling.py'

mutant "M14 core typed: nothing derived from the bodies" src/mokata/mcp/tiers.py \
  '    core = set(named_in_bodies(pkg, tools, groups))' \
  '    core = set()' 'test_r1_mcp_tiers.py'

mutant "M15 C3 compares the first listing to the whole registry" src/mokata/harness_cert.py \
  '        if set(got) != set(core):' \
  '        if set(got) != set(expected):' 'test_r1_mcp_tiers.py'

# (Wrapping only `os.path.exists` off is an EQUIVALENT mutant on POSIX — genericpath's exists calls
# the wrapped `os.stat` — so the batch removes the record itself, which no platform can mask.)
mutant "M16 the stat recorder records nothing" src/mokata/hints.py \
  '        box.setdefault(os.path.abspath(os.fsdecode(path)), bool(found))' \
  '        pass' 'test_r1_hints_probed.py'

mutant "M17 the hint stage-change check always passes" src/mokata/route_hint.py \
  '        if stamp is not None and stamp.get("stage", "") == ctx.stage:' \
  '        if False:' 'test_r1_hint.py'

mutant "M18 the hint default flipped against the measurement" src/mokata/route_hint.py \
  'DEFAULT = "on"' \
  'DEFAULT = "off"' 'test_r1_hint.py'

printf '\n================================================================================\n'
printf 'H3R1 MUTANT BATCH — %s of %s ran · %s RED · %s GREEN\n' "$ran" "$TOTAL" "$red" "$green"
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
