"""Split out of ``mokata.govern.secrets`` (0.0.31 X2b2): a pure move, no behaviour change."""

from __future__ import annotations

import math
import os
import re
from typing import Any, List, Optional, Tuple
from mokata.govern.secrets import Finding, KEY_TOLERANT, _CASE_RUN_RE, _ENV_NAME_RE, _FUNCTION_WORDS, _IDENT_SEP_RE, _JOIN_HEAD, _JOIN_TAIL, _KNOWN_SHAPES, _MAX_CONSONANT_RUN, _MAX_SEGMENT, _MIN_WORD, _SENSITIVE_NAMES, _SENSITIVE_SUFFIXES, _SIGNATURES, _SLUG_SEP_RE, _UUID_GROUPS, _VOWELS, _WORDISH_CHAR_FRACTION, _WORDISH_SEGMENT_FRACTION, _candidate_runs, _is_capitalized_word, _is_pure_hex, _mask_binding_names, _scan_key_material


def _shannon(s: str) -> float:
    if not s:
        return 0.0
    counts = {c: s.count(c) for c in set(s)}
    n = len(s)
    return -sum((c / n) * math.log2(c / n) for c in counts.values())


def _scan_signatures(text: str) -> List[Finding]:
    out: List[Finding] = []
    for i, line in enumerate(text.splitlines() or [text], start=1):
        for kind, rx in _SIGNATURES:
            if rx.search(line):
                out.append(Finding("signature", kind, "matched known pattern", i))
    return out + _scan_key_material(text)


def _segments(tok: str) -> List[str]:
    """Decompose an identifier into its word segments, splitting on BOTH separators and
    casing transitions — the two ways real code marks a word boundary:

        getUserAuthToken2FromRequest -> get User Auth Token 2 From Request
        MOKATA_SESSION_ID_OVERRIDE_2 -> MOKATA SESSION ID OVERRIDE 2
        parseHTTPResponseHeader      -> parse HTTP Response Header   (acronym kept whole)

    This is what makes the exemption identifier-AWARE rather than casing-blind (SECRET-FP)."""
    out: List[str] = []
    for piece in _IDENT_SEP_RE.split(tok):
        out.extend(_CASE_RUN_RE.findall(piece))
    return out


def _is_wordish(seg: str) -> bool:
    """A segment that is dictionary-free but WORD-SHAPED. Deliberately not a dictionary: the
    point is to accept `kubernetes`, `Binding`, `MOKATA` and reject a slice of a key.
    Requires a vowel, a sane length, and no consonant run longer than `length`/`strength`.

    ONE exception, checked FIRST: a member of the closed `_FUNCTION_WORDS` list is a word
    whatever its length. It bypasses the vowel test too, because `by` and `my` carry none —
    `y` is not a vowel here, deliberately (see `_VOWELS`), and that must not un-word them.
    Case-insensitive, so `the`/`The`/`THE` read the same across snake, camel and SCREAMING."""
    if seg.isalpha() and seg.lower() in _FUNCTION_WORDS:
        return True
    if not seg.isalpha() or not (_MIN_WORD <= len(seg) <= _MAX_SEGMENT):
        return False
    if not any(c in _VOWELS for c in seg):
        return False
    run = 0
    for c in seg:
        run = 0 if c in _VOWELS else run + 1
        if run > _MAX_CONSONANT_RUN:
            return False
    return True


def _has_boundary_marker(tok: str) -> bool:
    """Does the token carry a WORD BOUNDARY a human put there — a `-`/`_` separator, or a
    casing transition (two alpha runs meeting, as in `getUser` or `HTTPResponse`)?

    A digit is NOT a boundary marker. Without this, any long alpha run split only by a digit
    reads as two "words": measured, a REVERSED AWS key (`ELPMAXE7NNDOFSOIAIKA`) decomposes
    into two vowel-bearing runs and would buy the exemption. Every real convention this
    stage must support — camel, Pascal, SCREAMING_SNAKE, snake, kebab — carries one of these
    markers by construction, so requiring it costs no legitimate identifier.

    ONE EXCEPTION (SECRET-VALUE-SCAN, a grounded deviation). A digit run IS a boundary when the
    alpha run FOLLOWING it is a Capitalized word (`Xxx…`) — camelCase/PascalCase carried across
    a digit. Measured need: the JSON-Schema draft-validator attribute name referenced in
    mokata's OWN `src/mokata/schema.py` blocked at three sites, two of them a comment and a
    quoted string on the VALUE side, so binding awareness alone could not reach them; both of
    its alpha segments are word-shaped and only the missing boundary marker blocked it.

    This is the narrowest rule that separates that case from the mangled keys above: those
    decompose into ALL-CAPS runs either side of their digit, and an ALL-CAPS run is never a
    Capitalized word, so a reversed or digit-split key gains nothing from the exception."""
    if _IDENT_SEP_RE.search(tok):
        return True
    for piece in _IDENT_SEP_RE.split(tok):
        runs = _CASE_RUN_RE.findall(piece)
        if any(a.isalpha() and b.isalpha() for a, b in zip(runs, runs[1:])):
            return True
        if any(a.isdigit() and _is_capitalized_word(b) for a, b in zip(runs, runs[1:])):
            return True
    return False


def _strip_separators(s: str) -> str:
    """Undo `-`/`_` chunking, so a key split into word-shaped pieces is tested as the key."""
    return _SLUG_SEP_RE.sub("", s)


def _matches_known_shape(candidate: str) -> Optional[str]:
    """The name of the known-secret shape this candidate IS, or None.

    Tests the candidate raw and separator-stripped, `fullmatch` in both cases: the candidate
    must BE the shape, never merely contain or begin with it.

    A THIRD form (0.0.29 H1): the candidate with its TAG pieces (`_SLUG_TAG_RE`) removed, so a
    key chunked around an injected project tag is still the key. The tag allowance in
    `_is_slug` must never be a way to hide a floor shape."""
    forms = [candidate, _strip_separators(candidate)]
    pieces = _SLUG_SEP_RE.split(candidate)
    if len(pieces) > 1:
        untagged = "".join(p for p in pieces if not _SLUG_TAG_RE.fullmatch(p))
        if untagged and untagged != forms[1]:
            forms.append(untagged)
    for form in forms:
        for name, rx in _KNOWN_SHAPES:
            if rx.fullmatch(form):
                return name
    return None


# A project TAG piece: one or two upper-case letters and up to two digits, nothing else
# (`I`, `B5`, `W5`, `AC10`). Mokata's lane/row/acceptance names carry one between lower-case
# word pieces (`0028‐I‐mcp‐reliability`; U+2010 stands for the separator in these comments so
# the module does not trip the guard it describes). 0.0.29 H1.
_SLUG_TAG_RE = re.compile(r"[A-Z]{1,2}[0-9]{0,2}")


_SLUG_LOWER_RE = re.compile(r"[a-z0-9]+")


_SLUG_MAX_TAGS = 2


def _is_slug(tok: str) -> bool:
    """A separated slug — path component, temp-dir name, filename stem, cache key, or one of
    the project's own lane/row names with a short upper-case TAG piece in it.

    THE LOWER-CASE HALF is the 0.0.14 predicate's one sound half, kept deliberately and
    byte-identical when no piece is upper-case. Word structure cannot replace it: real slugs
    are frequently not word-shaped at all. The case that forced it is macOS's own per-user
    temp directory, which is unavoidable in any content that mentions a temp path:

        /var/folders/y9/r2xr67z10lb6p5n3t_m1_c740000gn/T/

    Blocking that would fire for every macOS user. It does NOT apply when every separated
    piece is pure hex: hex chunks joined by `_`/`-` are a plausible way to split a key past a
    contiguous-run matcher. (Canonical UUIDs are exempted BEFORE this, by shape.)

    THE TAG HALF (0.0.29 H1, `SECRET-GUARD-ENTROPY-ON-NAMES`). Mokata names lanes, rows and
    acceptance criteria with a short upper-case tag between lower-case pieces, and the guard
    blocked its own stems written bare (in prose, a `-k` id). A piece may instead be a TAG
    (`[A-Z]{1,2}[0-9]{0,2}`), when ALL of these hold:
      * at most two pieces are tags;
      * at least one lower-case piece is wordish (`_is_wordish`);
      * not every NON-tag piece is pure hex.
    A mixed-case piece, a 3-letter or 5-character tag, a third tag, and a tag-bearing token
    with no word piece are never exempt; the known-shape floor runs before all of this.

    WHY THE TAG HALF OPENS NOTHING NEW. Every token it exempts, with its tag pieces deleted,
    is a lower-case slug the 0.0.14 half ALREADY exempts (or a single wordish lower-case
    piece) — and the tag half is STRICTER, since it also demands a word piece. A generated key's chunks are mixed-case, so it fails on its
    first mixed piece. MEASURED (`test_h1_names_are_not_secrets.TagInjectedKeys`, 120k seeded
    keys, lower-alnum chunks with 1-2 injected tags): with NO wordish chunk the tag rule
    unblocks 0.000%; with one random 6-8-letter wordish chunk it unblocks ~98.9% — and the
    SAME keys without their tags pass at 100.000% under the 0.0.14 half already, so the
    exposure is the pre-existing lower-case-chunked one, not a new one. Real-shaped families
    (AWS, `ghp_`, `xoxb-`, JWT, base64/urlsafe-32, hex40/64) give the SAME verdicts as master
    with and without injected tags on 30k seeds each
    (`RealShapesUnchanged`)."""
    pieces = [p for p in _SLUG_SEP_RE.split(tok) if p]
    if len(pieces) < 2:                                  # no separator — not a slug
        return False
    if not any(c.isupper() for c in tok):
        return not all(_is_pure_hex(p) for p in pieces)  # all-hex chunks are a split key
    tags = [p for p in pieces if _SLUG_TAG_RE.fullmatch(p)]
    rest = [p for p in pieces if not _SLUG_TAG_RE.fullmatch(p)]
    if len(tags) > _SLUG_MAX_TAGS or not rest:
        return False
    if not all(_SLUG_LOWER_RE.fullmatch(p) for p in rest):   # a mixed-case piece
        return False
    if not any(_is_wordish(p) for p in rest):            # a tag token needs a word piece
        return False
    return not all(_is_pure_hex(p) for p in rest)


def _is_uuid_shaped(tok: str) -> bool:
    """The canonical UUID grouping (8-4-4-4-12 hex) appearing among the token's separated
    pieces. UUIDs are a named, fixed shape — like the SRI-hash exemption above — so they are
    matched exactly rather than via the generic hex-chunk path, which must stay BLOCKED
    (hex chunks joined by separators are a plausible way to smuggle a key past a
    contiguous-run matcher)."""
    pieces = _IDENT_SEP_RE.split(tok)
    n = len(_UUID_GROUPS)
    for i in range(len(pieces) - n + 1):
        window = pieces[i:i + n]
        if tuple(len(p) for p in window) == _UUID_GROUPS \
                and all(_is_pure_hex(p) for p in window):
            return True
    return False


def _has_word_structure(tok: str) -> bool:
    """Is this an identifier a human wrote, or a generated key?

    An identifier decomposes (on casing transitions AND `-`/`_` separators) into word-shaped
    segments; a key decomposes into one-and-two-character debris. So the exemption is: the
    MAJORITY of the token's substance AND the MAJORITY of its alpha segments must be
    word-shaped. Digit segments are counted as substance but never as words, and never held
    against the segment majority — `…_2` is a suffix, not evidence either way.

    Replaces the 0.0.14 predicate, which exempted a token only when a separator was present
    AND there was NO uppercase — so every camelCase / PascalCase / SCREAMING_SNAKE identifier
    ≥20 chars carrying a digit hard-blocked (the live spec-check false positive, doc 86
    rider). Recognised as word structure: camelCase, PascalCase, SCREAMING_SNAKE, snake_case,
    kebab-case, and digit-suffixed variants of each.

    This is one term of a CONJUNCTION, not a bypass: a token blocks when it is high-entropy
    AND char-class mixed AND has no word structure. It is also TIGHTER than the predicate it
    replaces in one respect — lowercase hex/base64 chunks joined by `_` or `-` used to be
    exempt purely for lacking a capital letter, and now block.

    WHY BOTH TERMS SURVIVE THE `84:74` FIX — the counterexample, recorded because the row's
    OWN recommendation was to drop the segment-count term and keep only the char term. That is
    UNSAFE and measured so: a token of one long English word plus random debris
    (`Secretariat` + 15 chars of chunked noise) scores char = 0.550 and would PASS a char-only
    rule, while seg = 1/6 = 0.167 is what actually catches it. The camouflage is cheap to
    build and the char term cannot see it. So the fix went the other way — both terms and both
    0.50 thresholds stay, and `_FUNCTION_WORDS` widens what counts as a WORD instead. Pinned
    by `test_secret_fp.TestFunctionWordsAreWords.test_the_camouflage_token_still_blocks`.

    KNOWN LIMITATION: a separator-mangled uppercase key whose every chunk is vowel-bearing
    (`AKIA_IOSFODNN7_EXAMPLE`) is exempt here, where 0.0.15 blocked it. Nothing structural
    separates it from `MOKATA_SESSION_ID_OVERRIDE_2`; separating them needs a dictionary.
    The canonical CONTIGUOUS form of every such key is caught by the signature layer above,
    which is where named credential formats are meant to be caught — this backstop is for
    unnamed generated-looking runs, not for deliberately obfuscated ones."""
    if not _has_boundary_marker(tok):                    # no human-placed word boundary
        return False
    segs = _segments(tok)
    if len(segs) < 2:                                    # a single blob is not structure
        return False
    if any(len(s) > _MAX_SEGMENT for s in segs):         # a 20+-char run is a blob, not a word
        return False
    total = sum(len(s) for s in segs)
    alpha = [s for s in segs if s.isalpha()]
    if not total or not alpha:
        return False
    wordish = [s for s in alpha if _is_wordish(s)]
    return (sum(len(s) for s in wordish) / total >= _WORDISH_CHAR_FRACTION
            and len(wordish) / len(alpha) >= _WORDISH_SEGMENT_FRACTION)


def _is_alphabet_listing(tok: str) -> bool:
    """A character-set CONSTANT written out in order — `"0123456789abc…XYZ-_"`, an unambiguous
    code alphabet `"ABCDEFGHJKMNPQRSTUVWXYZ23456789"` (0.0.26 O14b: both in mokata's own `src/`,
    both walled by secret-guard). Its code points almost never step DOWN: a listing descends only
    where one class ends and the next begins. A generated key descends at about every other
    character, so allowing one descent per ten characters costs nothing measurable: for a random
    20-char run the chance of <= 2 descents is on the order of 1e-9."""
    descents = sum(1 for a, b in zip(tok, tok[1:]) if ord(b) < ord(a))
    return descents <= len(tok) // 10


def _is_env_var_name(tok: str) -> bool:
    """A SCREAMING_SNAKE environment-variable / constant NAME written where it is not bound
    (prose, a quoted string): `MOKATA_G2_JUDGE_API_KEY` (0.0.26 O14b). Three-letter words (`API`,
    `KEY`) sit below `_MIN_WORD`, so the word-structure term could not see it. Narrow on purpose:
    at least four `_`-separated pieces, every piece vowel-bearing or a short letter+digit tag
    (`G2`, `V1`), and at least two pieces genuinely word-shaped. A generated key carries no
    separators; one deliberately chunked into vowel-bearing words is the documented limitation of
    `_has_word_structure`, which this does not widen."""
    if not _ENV_NAME_RE.fullmatch(tok):
        return False
    pieces = tok.split("_")
    for piece in pieces:
        if any(c in _VOWELS for c in piece):
            continue
        if len(piece) <= 3 and piece[0].isalpha() and piece[1:].isdigit():
            continue
        return False
    return sum(1 for piece in pieces if _is_wordish(piece)) >= 2


# 0.0.30 F2 (SECRET-ENTROPY-FLAGS-MACOS-TMPDIR) — path components the OPERATING SYSTEM named.
# macOS gives every account a per-user directory `/var/folders/<2>/<30>` (provenance:
# `confstr(_CS_DARWIN_USER_TEMP_DIR | _CS_DARWIN_USER_CACHE_DIR)`; the name is exactly 30 chars of
# `[0-9a-z_+]`, the system accounts' under `zz/` too). Its random name is not a secret a program
# chose, yet with no `_` in it no exemption could see that. ONE entry, keyed on its FIXED POSITION
# after the literal OS parent — never on the segment alone. Separators are `/` or JSON's `\/`. The
# end is a negative look-ahead: `:`, `,`, `)`, `;`, a quote, space, `/`, line end and a
# sentence-final `.` end it; a following name character (`<30>-x`, `<30>.bak`) means it is not the
# OS's name and nothing is blanked. Exactly the 30 characters are blanked, for PASS 2 ONLY.
_OS_SEP = r"\\?/"


_OS_ASSIGNED_DIRS = (
    re.compile(rf"(?:{_OS_SEP}System{_OS_SEP}Volumes{_OS_SEP}Data)?(?:{_OS_SEP}private)?"
               rf"{_OS_SEP}var{_OS_SEP}folders{_OS_SEP}[0-9a-z_+]{{2}}{_OS_SEP}"
               r"([0-9a-z_+]{30})(?![0-9A-Za-z_+\-]|\.[0-9A-Za-z])"),
)


#: What may stand right before a path's first separator: line start, whitespace, a quote, or one
#: of these. A preceding `/` (a URL's `//private/var/…`, `file:///var/…`) or a word character is
#: NOT a path start.
_PATH_START = frozenset("\"'`=:([{,;<>")


def _path_start_ok(line: str, i: int) -> bool:
    """Is index `i` (the path's first separator) where a path STARTS? Also after a one-letter flag
    (`-I/var/…`, `-L/var/…`) that itself stands where a path may start."""
    def opens(j: int) -> bool:
        return j < 0 or line[j].isspace() or line[j] in _PATH_START
    if opens(i - 1):
        return True
    return (i >= 2 and line[i - 1].isalpha() and line[i - 2] == "-" and opens(i - 3))


def _mask_os_assigned(line: str) -> str:
    """`line` with every OS-assigned directory NAME (`_OS_ASSIGNED_DIRS`) blanked — columns kept."""
    if "folders" not in line:
        return line
    chars = None
    for rx in _OS_ASSIGNED_DIRS:
        for m in rx.finditer(line):
            if not _path_start_ok(line, m.start()):
                continue
            chars = chars if chars is not None else list(line)
            for k in range(*m.span(1)):
                chars[k] = " "
    return line if chars is None else "".join(chars)


def _scan_entropy(text: str) -> List[Finding]:
    """Backstop for a rich-alphabet, high-entropy run that has no word structure (a
    generated-looking key/token). The blocking test is a CONJUNCTION — high entropy AND a
    char-class mix AND the ABSENCE of word structure — so everything that legitimately looks
    high-entropy but isn't a credential is exempted up front: path/URL segments, identifiers
    in any casing convention, UUIDs, pure-hex digests (git SHAs, md5/sha256 hex), and
    SRI/lockfile hashes.

    Above that conjunction sits the known-shape FLOOR: a candidate that IS a documented
    credential shape (raw or separator-stripped) blocks before any exemption is consulted.

    TWO PASSES, and the split between them is the whole point of SECRET-VALUE-SCAN:

      1. THE FLOOR runs on the RAW line and is POSITION-INDEPENDENT. A credential shape is a
         credential wherever it sits — value side, name side, or bare. This is precisely what
         makes value-side scanning safe to do at all: a secret cannot buy the name exemption
         by being written in name position, because the floor (and the signature layer above,
         which is also position-independent) never consults position. Both of the floor's arms
         — raw AND separator-stripped — stay in this pass.

      2. THE ENTROPY BACKSTOP runs on the line with binding NAMES masked out, so it judges
         assigned VALUES and bare runs only. A suspicious NAME may still raise a value's
         suspicion — that is what the `secret-assignment` signature already does — but a name
         is never itself a credential.

    A run with no binding on its line is untouched by the mask and keeps the conjunction
    exactly as it was, so a secret pasted alone, in prose, in a URL, in a comment, or inside a
    heredoc body still blocks."""
    out: List[Finding] = []
    for i, line in enumerate(text.splitlines() or [text], start=1):
        for sub in _candidate_runs(line):                   # PASS 1 — floor, RAW line
            shape = _matches_known_shape(sub)
            if shape:
                out.append(Finding("entropy", "known-secret-shape",
                                   f"IS the {shape} shape "
                                   f"(anchored full match, separator-stripped)", i))
        # PASS 2 — VALUE side only, with the OS's own directory names blanked (F2)
        for sub in _candidate_runs(_mask_binding_names(_mask_os_assigned(line))):
            if _matches_known_shape(sub):       # already reported by the floor above
                continue
            if _is_uuid_shaped(sub):            # canonical 8-4-4-4-12 UUID
                continue
            if _has_word_structure(sub):        # camel/Pascal/SCREAMING/snake/kebab
                continue
            if _is_slug(sub):                   # path component / temp dir / slug / tag
                continue
            if _is_pure_hex(sub):               # git SHA / md5 / sha256 hex digest
                continue
            if _is_alphabet_listing(sub):       # a character-set constant, in order
                continue
            if _is_env_var_name(sub):           # SCREAMING_SNAKE env-var / constant name
                continue
            if _shannon(sub) >= 3.5:
                out.append(Finding("entropy", "high-entropy-token",
                                   f"len={len(sub)} entropy>=3.5", i, token=sub))
    return out


# --- 0.0.30 F3 (REDACT-RESIDUAL-SHAPES (b)): the joined view for a split non-key secret ----------
# The two passes above judge ONE line at a time, so a credential split across lines by string
# concatenation — pieces under the 20-char floor, or a vendor prefix on one line and its body on
# the next — is seen by neither. `_scan_joined` glues a CHAIN of such lines (`_glue_concat`, a
# concatenation-only cousin of the key walker's `_glue`; bounded per edge by `_JOIN_TAIL`/`_JOIN_HEAD`) and judges the glued text with the same
# signature regexes, the floor and the pass-2 backstop. Only CONCATENATION joins: a `+` at the
# junction, a `\` line continuation, or two string literals side by side. A `,` never joins (list
# items are not one string). A finding is reported only when what it matched SPANS a junction
# (no single line holds it whole — that line's own scan already speaks for it), and then on EVERY
# line of the chain, so the line redactor replaces each piece and the ignore store keys on the
# glued token. One chain is held at a time, closed at `_JOINED_PIECES` lines or `_JOINED_CHARS`
# characters (the junction at the bound starts the next chain, so it is never skipped): linear.
_F3_QUOTES = "\"'`"


_JOINED_PIECES = 8


_JOINED_CHARS = 2048


#: a CONCATENATION junction only: quote, `+` or nothing, quote. Not the key walker's `_JUNCTION`,
#: which also glues `,` (`"a", "b"` is two list items, not one string) and `.`/`&`/`|`.
_F3_JUNCTION = re.compile(r"[\"'`][ \t]{0,16}\+?[ \t]{0,16}[\"'`]")


#: an escaped line break or tab inside a literal SEPARATES (the key walker deletes `\n`, because a
#: key body's lines are one base64 run; for a token, `abc\n123` is two words)
_F3_ESCAPES = re.compile(r"\\[nrt]")


#: what stands beside a `+` that is an operator: a space, a quote, a bracket, `=`/`,`/`:` (an expression).
_F3_PLUS_BESIDE = " \t\"'`()[]{}=,:"


def _glue_concat(v: str) -> str:
    return _F3_ESCAPES.sub(" ", _F3_JUNCTION.sub("", v))


#: blank or comment-only lines bridged between two pieces of one chain (round 2, V3: ordinary
#: formatting — `"…"  # part`, a blank line, a comment line — must not break a split secret)
_F3_BETWEEN = 2


def _code_of(line: str) -> str:
    """`line` without a trailing comment (`#` or `//` OUTSIDE a literal, at the line start or after
    whitespace) — the part a concatenation junction is read from. A `#` inside a literal is text."""
    if "#" not in line and "//" not in line:
        return line
    q, i, n = "", 0, len(line)
    while i < n:
        ch = line[i]
        if q:
            if ch == "\\":
                i += 2
                continue
            if ch == q:
                q = ""
        elif ch in _F3_QUOTES:
            q = ch
        elif (ch == "#" or line.startswith("//", i)) and (i == 0 or line[i - 1].isspace()):
            return line[:i].rstrip()
        i += 1
    return line


def _concat_joins(prev: str, line: str) -> bool:
    """Does `line` continue `prev` by CONCATENATION (`+`, a `\\` continuation, adjacent literals)?"""
    tail = prev[-_JOIN_TAIL:].rstrip()
    head = line[:_JOIN_HEAD].lstrip()
    p, c = tail[-1:], head[:1]
    if not p or not c:
        return False
    # 0.0.30 W5: a `+` is an OPERATOR only when it stands apart. A base64 line may start or end with
    # `+` (one of its 64 characters): flush against base64 text it is text, and reading it as a
    # concatenation glued an unrelated line above a key into the key's chain.
    plus_after = p == "+" and (len(tail) == 1 or tail[-2] in _F3_PLUS_BESIDE)
    plus_before = c == "+" and (len(head) == 1 or head[1] in _F3_PLUS_BESIDE)
    return plus_after or plus_before or p == "\\" or (p in _F3_QUOTES and c in _F3_QUOTES)


def _judge_chain(lines: List[str], a: int, b: int, parts: List[str]) -> List[Finding]:
    """Findings of the glued chain `lines[a..b]` that no single line of it holds whole."""
    glued = _glue_concat("".join(parts))
    # a line's OWN glued view: what one line holds whole (even split on that line) is that line's
    # matter — F3 speaks only for what spans a LINE junction
    raw = [_glue_concat(_code_of(ln)) for ln in lines[a:b + 1]]

    def alone(s: str) -> bool:
        return any(s in ln for ln in raw)
    found: List[Tuple[str, str, str, str, str]] = []                # … and the glued match
    for kind, rx in _SIGNATURES:
        m = rx.search(glued)
        if m and not alone(m.group(0)):
            found.append(("signature", kind, "matched known pattern", "", m.group(0)))
    for sub in _candidate_runs(glued):
        shape = _matches_known_shape(sub)
        if shape and not alone(sub):
            found.append(("entropy", "known-secret-shape",
                          f"IS the {shape} shape (anchored full match, separator-stripped)", "",
                          sub))
    for f in _scan_entropy(glued):
        if f.kind == "high-entropy-token" and f.token and not alone(f.token):
            found.append(("entropy", f.kind, f.detail, f.token, f.token))
    out: List[Finding] = []
    span = f"split across lines {a + 1}-{b + 1}"
    for layer, kind, detail, token, hit in found:
        for k in range(a + 1, b + 2):
            if _holds_part(raw[k - a - 1], hit):
                out.append(Finding(layer, kind, f"{span}: {detail}", k, token=token))
    return out


_F3_RUN = re.compile(r"[0-9A-Za-z+/=_\-]+")


def _holds_part(line: str, hit: str) -> bool:
    """Does this line of a chain hold a PIECE of `hit` (the glued match)? A chain can run on to a
    line that only continues the expression (`"…" +` then `next = 1`): that line holds no piece
    and is not flagged. A piece is a run sharing four characters in a row with the match, or —
    on a line that is a literal (it has a quote) — a shorter run that sits in the match whole."""
    literal = any(q in line for q in _F3_QUOTES)
    for run in _F3_RUN.findall(line):
        if len(run) >= 4:
            if any(run[i:i + 4] in hit for i in range(len(run) - 3)):
                return True
        elif literal and run in hit:
            return True
    return False


def _scan_joined(text: str) -> List[Finding]:
    lines = text.splitlines()
    if len(lines) < 2:
        return []
    out: List[Finding] = []
    seen = set()

    def close(a: int, b: int, parts: List[str]) -> None:
        if b > a:
            for f in _judge_chain(lines, a, b, parts):
                key = (f.line, f.layer, f.kind, f.token, f.detail.split(": ", 1)[-1])
                if key not in seen:
                    seen.add(key)
                    out.append(f)

    def piece_of(prev_part: str) -> str:
        prev_part = prev_part.rstrip()
        return prev_part[:-1] if prev_part.endswith("\\") else prev_part

    prev = _code_of(lines[0])
    start, last, parts = 0, 0, [prev[-_JOIN_TAIL:]]
    size, between = len(parts[0]), 0
    for i in range(1, len(lines)):
        code = _code_of(lines[i])
        if not code.strip():                 # a blank or comment-only line: no piece, no junction
            between += 1
            continue
        joined = between <= _F3_BETWEEN and _concat_joins(prev, code)
        between = 0
        if not joined:
            close(start, last, parts)
            start, last, prev, parts = i, i, code, [code[-_JOIN_TAIL:]]
            size = len(parts[0])
            continue
        if len(parts) >= _JOINED_PIECES or size >= _JOINED_CHARS:
            close(start, last, parts)                      # bounded: judge, then start again
            start, parts = last, [prev[-_JOIN_TAIL:]]      # … AT the junction (never skipped)
            size = len(parts[0])
        parts[-1] = piece_of(parts[-1])
        head = code[:_JOIN_HEAD].lstrip()
        parts.append(head)
        size += len(head)
        last, prev = i, code
    close(start, last, parts)
    return out


def _scan_path(path: str) -> List[Finding]:
    base = os.path.basename(path)
    if base in _SENSITIVE_NAMES or base.startswith(".env") \
            or base.endswith(_SENSITIVE_SUFFIXES):
        return [Finding("path", "sensitive-location", path)]
    return []


def scan(text: str = "", path: Optional[str] = None,
         for_send: bool = False, ignores: Any = None) -> List[Finding]:
    """Run every applicable layer. `for_send=True` adds the egress layer: any secret in
    outbound content is fatal.

    SECRET-IGNORE — `ignores` (a `secret_ignore.IgnoreStore`, or None) suppresses findings the
    repo has RECORDED as false positives. Three properties make that safe, and all three live
    here rather than in the store:

      * ONLY `is_ignorable` findings are eligible — the entropy backstop's guess and the
        TOLERANT key marker (`key-marker-tolerant`: a damaged-looking marker or an unmarked key
        body, 0.0.28 E-Q5), and nothing else. A FIRM key finding (`private-key`), the rest of
        `_scan_signatures` and the known-shape FLOOR (which also reports on layer
        `entropy`, as `known-secret-shape`) are filtered before this and never consulted
        against the store. A forged store cannot reach them.
      * The suppression is keyed to hash(token) + `path`, so it is this exact string in this
        one file. `path=None` matches nothing.
      * Egress is computed AFTER suppression, not before: an ignored guess is not a secret and
        must not manufacture an egress block, while a real finding still must. A tolerant key
        finding is the exception: on a send (`for_send=True`) it is NEVER suppressed — a record
        lets a write through a gate, never a key out of the machine.

    `ignores=None` (every pre-0.0.16 caller) is byte-identical to before."""
    findings: List[Finding] = []
    if text:
        findings += _scan_signatures(text)
        findings += _scan_entropy(text)
        findings += _scan_joined(text)          # 0.0.30 F3: a secret split across lines
    if path:
        findings += _scan_path(path)
    if ignores is not None:
        from .secret_ignore import is_ignorable
        # E-Q5: a TOLERANT key finding is recordable at the gate and the hook, but egress is
        # fatal for both tiers — on a send it is never suppressed.
        findings = [f for f in findings
                    if not (is_ignorable(f) and not (for_send and f.kind == KEY_TOLERANT)
                            and ignores.is_ignored(f.token, path))]
    if for_send and any(f.layer in ("signature", "entropy") for f in findings):
        findings.append(Finding("egress", "secret-egress-blocked",
                                "secret content must not leave the machine"))
    return findings


def has_secrets(findings: List[Finding]) -> bool:
    return bool(findings)
