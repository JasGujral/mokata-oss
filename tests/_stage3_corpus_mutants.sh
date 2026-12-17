#!/usr/bin/env bash
# Drives the corpus-control mutant list (0.0.31 M0 `CORPUS-WALKS-READ-UNTRACKED`, which replaced the
# stage-3 declaration sweep) through scripts/mutate.sh — the ONLY sanctioned mutator (doc 85 §7b).
#
#   PYTHON=/path/to/venv/bin/python bash tests/_stage3_corpus_mutants.sh
#
# Every mutant aims at one rule of the control and is graded by the PLANTED cells of
# `test_stage3_corpus_walk.py` (fixture repos, planted test modules run in-process, planted sources),
# never by the real tree alone (§7i). `mutate.sh` runs the selected tests against the pristine target
# first and exits 7 if they were already failing, so every verdict is attributable to its mutation.
#
# ⚠ WHAT THIS BATCH DOES NOT GRADE, named rather than padded:
#   * `read_corpus` / `render` / `Site.__repr__` — the reader and presentation.
#   * The corpus CHOICE (TRACKED or SHIPS) at each converted site: a judgement recorded at the site.
#   * The 3.10 floor: one interpreter per run.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
M="${MUTATE_SH:-$ROOT/scripts/mutate.sh}"
export PYTHON="${PYTHON:-python3}"

D=tests/_support.py                 # the door and the runtime net
S=tests/_corpus_sweep.py            # the static net
F=tests/_fixture_root.py            # the fixture claim, checked
T='test_stage3_corpus_walk.py'

TOTAL=16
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

# ==== A. the door (cells 1-4) ===================================================================

mutant "M01 ★★ the door walks the disk for a repo root" "$D" \
  '    if not inside_repo(root, repo_key):' \
  '    if True:' "$T"

mutant "M02 ★ SHIPS drops --others: an untracked file that ships is invisible" "$D" \
  '"--cached", "--others", "--exclude-per-directory=.gitignore")' \
  '"--cached", "--exclude-per-directory=.gitignore")' "$T"

mutant "M03 SHIPS keeps git's dir/ entries for nested checkouts" "$D" \
  '                      if r and not r.endswith("/")))' \
  '                      if r))' "$T"

mutant "M04 ★ the sync's rsync rules are not applied" "$D" \
  '        rels = [r for r in rels if not mb.rsync_excluded(r, compiled)]' \
  '        rels = list(rels)' "$T"

mutant "M05 ★★ the toplevel check is removed: a .git-less dir under a parent repo is answered" "$D" \
  '    if top != key[0]:' \
  '    if False:' "$T"

mutant "M06 a fixture repo is cached: a planted repo that changes reads stale" "$D" \
  '    cacheable = key[0] == _REPO_KEY' \
  '    cacheable = True' "$T"

mutant "M07 ★ the door binds the patchable subprocess.Popen" "$D" \
  '        proc = _REAL_POPEN(["git", "-C", repo, *args], stdin=_subprocess.DEVNULL,' \
  '        proc = _subprocess.Popen(["git", "-C", repo, *args], stdin=_subprocess.DEVNULL,' "$T"

# ==== B. the runtime net (cell 5) ===============================================================

mutant "M08 ★ the mkdtemp registry is ignored: a repo-located temp dir reds" "$D" \
  '            if p is None or not _in_repo(p) or _under_mkdtemp(p):' \
  '            if p is None or not _in_repo(p):' "$T"

mutant "M09 ★★ the door is exempted by NAME, not identity" "$D" \
  '        if code in _DOOR_CODES:' \
  '        if code in _DOOR_CODES or code.co_name in ("iter_files", "files", "listdir"):' "$T"

mutant "M10 ★ scripts/ frames are treated as product code" "$D" \
  '        if kind == "scripts":
            outer = f.f_back' \
  '        if kind == "scripts":
            return None
            outer = f.f_back' "$T"

mutant "M11 ★ the spawn check is skipped" "$D" \
  '            if not _spawn_hits_repo(argv, args[2]):' \
  '            if True:' "$T"

mutant "M12 paths OUTSIDE the repo are policed" "$D" \
  '            if p is None or not _in_repo(p) or _under_mkdtemp(p):' \
  '            if p is None or _under_mkdtemp(p):' "$T"

# ==== C. the static net (cell 6) ================================================================

mutant "M13 ★★ an UNRESOLVED root is green: the allowlist becomes a denylist" "$S" \
  '    if anchor in (FIXTURE_ANCHORED, SYSTEM_ANCHORED):' \
  '    if anchor in (FIXTURE_ANCHORED, SYSTEM_ANCHORED, UNRESOLVED):' "$T"

mutant "M14 ★ import aliases are not resolved" "$S" \
  '    if head in aliases:' \
  '    if False:' "$T"

mutant "M15 ★ fixture_root does not raise inside the repo" "$F" \
  '    if inside_repo(path):' \
  '    if False:' "$T"

mutant "M16 the swallowed-raise latch does not fail the test" "$D" \
  '            if len(CORPUS_LATCH) > latched and result is not None:' \
  '            if False:' "$T"

# ==== verdict ===================================================================================

printf '\n================================================================================\n'
printf 'corpus-control mutants: %s ran of %s declared — %s RED, %s GREEN (survivors)\n' \
    "$ran" "$TOTAL" "$red" "$green"
if [ "$ran" -ne "$TOTAL" ]; then
    printf 'BATCH INCOMPLETE — %s of %s never ran.\n' "$((TOTAL - ran))" "$TOTAL"
    exit 71
fi
if [ "$green" -ne 0 ]; then
    printf 'SURVIVORS — these rules are graded by NOTHING:\n%s' "$survivors"
    exit 1
fi
printf 'All %s RED.\n' "$TOTAL"
printf '================================================================================\n'
