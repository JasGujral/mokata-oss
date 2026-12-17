#!/usr/bin/env bash
# Drives the 0.0.31 C0-docs mutant list (design note §6, M1-M13; fix round 1, (e): M14-M24) through scripts/mutate.sh — the ONLY
# sanctioned mutator. Never hand-edit a file to see whether a test catches it.
#
#   PYTHON=/path/to/venv/bin/python tests/_c0_shipped_docs_mutants.sh
#
# Consumes mutate.sh's EXIT CONTRACT: a VERDICT (RED/GREEN) is a completed run; any harness failure
# STOPS THE BATCH DEAD, because on exit 4 the mutator deliberately leaves the target mutated.
#
# The subject is the grader inside tests/test_c0_shipped_docs.py: each mutant removes one thing
# the shipped-docs rule depends on, and the module's planted cells must go red.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
M="${MUTATE_SH:-scripts/mutate.sh}"

D=tests/test_c0_shipped_docs.py
T='test_c0_shipped_docs.py'

TOTAL=24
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

# ==== (a) nav = corpus =========================================================================

mutant "M1 the corpus ignores exclude_docs — an excluded brand doc is demanded in the nav" "$D" \
  '            and not is_excluded(t[len("docs/"):], self.exclude))' \
  '            )' "$T"

mutant "M2 corpus-in-nav dropped — an orphan page passes" "$D" \
  '    orphans = [p for p in site.corpus if p not in in_nav]' \
  '    orphans = []' "$T"

mutant "M3 nav-in-corpus dropped — a nav entry naming no file passes" "$D" \
  '    dangling = [n for n in in_nav if n not in site.corpus]' \
  '    dangling = []' "$T"

# ==== (b) no dead reference ====================================================================

mutant "M4 the mokata.ai URL kind is not graded" "$D" \
  '            grade(src, "url", m.group(0), resolves_site_path(site, m.group(1)))' \
  '            grade(src, "url", m.group(0), True)' "$T"

mutant "M5 product_docs.TOPICS is not graded" "$D" \
  '        grade("product_docs.TOPICS", "topic", slug, _norm_slug(s) in site.live)' \
  '        grade("product_docs.TOPICS", "topic", slug, True)' "$T"

mutant "M6 override hrefs are not graded" "$D" \
  '                grade(src, "href", t, resolves_site_path(site, t))' \
  '                grade(src, "href", t, True)' "$T"

# ==== (c) no shared name =======================================================================

mutant "M7 no singularization — profiles.md and configure-a-profile.md stop colliding" "$D" \
  '    return w[:-1] if w.endswith("s") and not w.endswith("ss") else w' \
  '    return w' "$T"

mutant "M8 the allowlist admits every pair" "$D" \
  '    unallowed = sorted(tuple(sorted(p)) for p in found if p not in allow)' \
  '    unallowed = sorted(tuple(sorted(p)) for p in found if False)' "$T"

# ==== (d) the ledger and the stubs =============================================================

mutant "M9 ledger-in-pages-or-stubs dropped — a deleted page with no redirect passes" "$D" \
  '        if slug not in site.live and slug not in site.stubs:' \
  '        if False:' "$T"

mutant "M10 pages-in-ledger dropped — a new page never enters the ledger" "$D" \
  '        if slug not in led:
            probs.append("new page %s' \
  '        if False:
            probs.append("new page %s' "$T"

mutant "M11 the stub byte check is removed" "$D" \
  '        if body != want:' \
  '        if False:' "$T"

# ==== anti-vacuity and the boundary ============================================================

mutant "M12 an empty corpus on a checkout returns green" "$D" \
  '        self.assertGreater(len(site.corpus), 0, "empty corpus on a checkout grades nothing")
        self.assertGreater(len(site.nav), 0, "empty nav on a checkout grades nothing")' \
  '        pass' "$T"

mutant "M13 the dev tree skips the sync-exclude subtraction" "$D" \
  '        return mb.exclude_entries(script_text)' \
  '        return frozenset()' "$T"

# ==== (e) nothing shipped names a removed page (fix round 1) ====================================

mutant "M14 the removed set is empty — no stub is read as a removed page" "$D" \
  '    return dict((slug, stub_title(_read(site.root, rel))) for slug, rel in site.stubs.items())' \
  '    return {}' "$T"

mutant "M15 a label naming a removed page is never a hit" "$D" \
  '                if not named:' \
  '                if False:' "$T"

mutant "M16 the fragment is ignored — any heading on the page carries the name" "$D" \
  '                    if frag:' \
  '                    if False:' "$T"

mutant "M17 the target file's own name no longer carries it" "$D" \
  '                named = _carries(basename.rsplit(".", 1)[0].replace("-", " "), title)' \
  '                named = False' "$T"

mutant "M18 the old URL kind is not graded" "$D" \
  '                hit(src, text, m.start(), "url", slug, m.group(0))' \
  '                pass' "$T"

mutant "M19 a .md token naming a removed page is not graded" "$D" \
  '                    hit(src, text, m.start(), "path", slug, tok)' \
  '                    pass' "$T"

mutant "M20 a directory-qualified slug is not graded" "$D" \
  '            for m in rx.finditer(text):' \
  '            for m in []:' "$T"

mutant "M21 HISTORY is not subtracted — the changelog would be graded" "$D" \
  '        if src in stubs or src in HISTORY:' \
  '        if src in stubs:' "$T"

mutant "M22 an override href to a removed slug is not graded" "$D" \
  '            if src.endswith(".html") and not _external(target) and not target.startswith("#"):' \
  '            if False:' "$T"

mutant "M23 a stub naming no title passes the ledger" "$D" \
  '        if title is None:' \
  '        if False:' "$T"

mutant "M24 inline code is not blanked — a link written as code is graded" "$D" \
  '    return _INLINE.sub(lambda m: re.sub(r"[^\n]", "x", m.group(0)), md)' \
  '    return md' "$T"

# ==== verdict ==================================================================================

printf '\n================================================================================\n'
printf 'C0-DOCS MUTANTS: %s ran of %s — %s RED, %s GREEN\n' "$ran" "$TOTAL" "$red" "$green"
if [ "$green" -ne 0 ]; then
    printf 'SURVIVORS (each is a pin that does not grade):\n%s' "$survivors"
    printf '================================================================================\n'
    exit 1
fi
printf 'Every mutant was caught.\n'
printf '================================================================================\n'
