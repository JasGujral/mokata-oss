#!/usr/bin/env bash
# Drives the 0.0.31 X2a mutant list (design note §6, M1-M16; rule-attack folds M22-M35) through
# scripts/mutate.sh — the ONLY sanctioned mutator. Never hand-edit a file to see whether a test catches it.
#
#   PYTHON=/path/to/venv/bin/python tests/_x2a_mutants.sh
#
# Consumes mutate.sh's EXIT CONTRACT: a VERDICT (RED/GREEN) is a completed run; any harness failure
# STOPS THE BATCH DEAD, because on exit 4 the mutator deliberately leaves the target mutated.
#
# The subjects are the rule/census/ledger/edit tool (tests/_x2a_codemod.py), the door
# (src/mokata/swallow.py) and its pinned copy (src/mokata_emit/__init__.py); each mutant removes one
# thing the rule or the door depends on, and tests/test_x2_errors_recorded.py must go red.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
M="${MUTATE_SH:-scripts/mutate.sh}"

C=tests/_x2a_codemod.py
D=src/mokata/swallow.py
E=src/mokata_emit/__init__.py
T='test_x2_errors_recorded.py'

TOTAL=36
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

# ==== the matcher and the rule (E1-E3) =========================================================

mutant "M1 tuple members past the first are dropped" "$C" \
  '        for e in t.elts:' \
  '        for e in t.elts[:1]:' "$T"

mutant "M2 the door counts at any position" "$C" \
  '        elif h.body and is_door_call(h.body[0], door):' \
  '        elif h.body and any(is_door_call(s, door) for s in h.body):' "$T"

mutant "M3 an if without else is terminal" "$C" \
  '        return terminal(s.body) and terminal(s.orelse)' \
  '        return terminal(s.body)' "$T"

mutant "M4 continue is ignored" "$C" \
  '            if isinstance(c, (ast.Break, ast.Continue)) and not in_loop:' \
  '            if isinstance(c, ast.Break) and not in_loop:' "$T"

mutant "M5 the door legalises BaseException in src/mokata" "$C" \
  '        elif (rep.pkg == "mokata" and names & {"BaseException"} and status != "R"):' \
  '        elif (rep.pkg == "mokata" and names & {"BaseException"} and status == "PENDING"):' "$T"

mutant "M22 a with is terminal when its body is (a suppressing context manager)" "$C" \
  '    if isinstance(s, _TRY):
        if terminal(s.finalbody):' \
  '    if isinstance(s, (ast.With, ast.AsyncWith)):
        return terminal(s.body)
    if isinstance(s, _TRY):
        if terminal(s.finalbody):' "$T"

mutant "M23 an unresolvable except type is narrow" "$C" \
  '    return bool(names & (BROAD | {BARE, DYNAMIC}))' \
  '    return bool(names & (BROAD | {BARE}))' "$T"

mutant "M24 module aliases are not followed" "$C" \
  '    aliases = module_aliases(tree)' \
  '    aliases = {}' "$T"

mutant "M25 bare is legal with the door" "$C" \
  '        if BARE in names:
            rep.reds.append' \
  '        if False:
            rep.reds.append' "$T"

mutant "M26 the door name may be bound any number of ways" "$C" \
  '        if len(binds) != 1 or len(ok) != 1:' \
  '        if not ok:' "$T"

mutant "M27 a door call outside a broad handler is fine" "$C" \
  '        if id(c) not in first_of_broad:' \
  '        if False:' "$T"

mutant "M28 suppress() of a broad type is not seen" "$C" \
  '        if isinstance(n, ast.Call) and _is_suppress(n):' \
  '        if False:' "$T"

mutant "M29 return in a finally is not seen" "$C" \
  '        if isinstance(n, _TRY) and n.finalbody and escapes(n.finalbody):' \
  '        if False:' "$T"

mutant "M16 a handler that already carries the door reads as pending (no converted check)" "$C" \
  '            status = "D"' \
  '            status = "PENDING"' "$T"

# ==== the ledger (E4) ==========================================================================

mutant "M6 the ledger reds only on a rise" "$C" \
  '        elif got < want:' \
  '        elif False:' "$T"

mutant "M30 pending may rise past the base" "$C" \
  '    if head.get("pending", 0) > pending_cap:' \
  '    if False:' "$T"

mutant "M31 rows need not sum to total" "$C" \
  '    if sum(rows.values()) != head.get("total"):' \
  '    if False:' "$T"

mutant "M32 the reraise count is not recorded" "$C" \
  '    if head.get("reraise") != census.reraise:' \
  '    if False:' "$T"

# ==== the door (E5-E11) ========================================================================

mutant "M7 the door records the message" "$D" \
  '           getattr(kind, "__name__", "NoneType"))' \
  '           str(sys.exc_info()[1]))' "$T"

mutant "M8 the door prints to stderr" "$D" \
  '    table[key] = table.get(key, 0) + 1' \
  '    table[key] = table.get(key, 0) + 1; sys.stderr.write("swallowed\n")' "$T"

mutant "M9 the flush's except OSError is removed" "$D" \
  '        logs = sorted(n for n in os.listdir(folder) if n.endswith(".log"))
    except OSError:' \
  '        logs = sorted(n for n in os.listdir(folder) if n.endswith(".log"))
    except ZeroDivisionError:' "$T"

mutant "M10 the key cap is removed" "$D" \
  '    if key not in table and len(table) >= _CAP:' \
  '    if False:' "$T"

mutant "M11 a flush of an empty table writes a file" "$D" \
  '    if not table:
        return
    _TABLE[0] = {}' \
  '    _TABLE[0] = {}' "$T"

mutant "M12 one shared log name" "$D" \
  '            name = "%020d-%d-%d.log" % (time.time_ns(), os.getpid(), _STATE[2])' \
  '            name = "shared.log"' "$T"

mutant "M37 a name already taken drops the batch (no retry)" "$D" \
  '            except FileExistsError:
                continue' \
  '            except ZeroDivisionError:
                continue' "$T"

mutant "M13 the prune keeps everything" "$D" \
  '    for old in logs[:-_KEEP]:' \
  '    for old in logs[:0]:' "$T"

mutant "M14 the door imports typing" "$D" \
  'import sys

_CAP = 256' \
  'import sys
import typing

_CAP = 256' "$T"

mutant "M33 the location is the file path (a home path leaks)" "$D" \
  '    key = (frame.f_globals.get("__name__", "?"), frame.f_lineno, code.co_name,' \
  '    key = (code.co_filename, frame.f_lineno, code.co_name,' "$T"

mutant "M34 the emit copy drifts" "$E" \
  '_SWALLOW_KEEP = 64' \
  '_SWALLOW_KEEP = 65' "$T"

# ==== the edit tool (E13, E14) =================================================================

mutant "M15 the edit tool rewrites body[0] instead of inserting" "$C" \
  '        new.insert(at, line)' \
  '        new[at:at + 1] = [line]' "$T"

mutant "M35 the AST proof is off" "$C" \
  '    if ast.dump(new_tree) != ast.dump(ast.parse(old)):' \
  '    if False:' "$T"

mutant "M36 the line proof is off" "$C" \
  '    if rest != old_lines:' \
  '    if False:' "$T"

# ==== the exemption row (D34) ===================================================================

mutant "M37 an exempt file may import mokata" "$C" \
  '    if exempt and _import_style(tree):' \
  '    if False:' "$T"

mutant "M38 the exempt row is graded upward only" "$C" \
  '        elif got != want:' \
  '        elif got > want:' "$T"

mutant "M39 the census ignores the exemption" "$C" \
  '            status = "X" if exempt else "PENDING"' \
  '            status = "PENDING"' "$T"

mutant "M40 an exemption with no row passes" "$C" \
  '            problems.append(f"{rel} is exempt in the census but has no exemption row")' \
  '            pass' "$T"

# ==== verdict ==================================================================================

printf '\n================================================================================\n'
printf 'X2a MUTANTS: %s ran of %s — %s RED, %s GREEN\n' "$ran" "$TOTAL" "$red" "$green"
if [ "$green" -ne 0 ]; then
    printf 'SURVIVORS (each is a pin that does not grade):\n%s' "$survivors"
    printf '================================================================================\n'
    exit 1
fi
printf 'Every mutant was caught.\n'
printf '================================================================================\n'
