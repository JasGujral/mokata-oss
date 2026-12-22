"""The command parser behind the passphrase-record matcher (0.0.32 W5, `W5-WINDOWS-MATCHER-RESIDUE`).

The matcher used to judge SPELLINGS, so every wrapper (`cmd /c`, `powershell -c`, `pwsh -c`,
`-EncodedCommand`), every escape (`^`, backtick) and every bound value (`-Path:<glob>`,
`findstr /d:<dirs>`) was a spelling it did not know. This module reads a command the way the shells
do: ONE tokenizer with three quoting dialects (`posix`, `cmd`, `ps`) splits it into pipeline stages of
(program, arguments); wrappers are unwrapped recursively, to `WRAP_DEPTH`, in the dialect they run;
each stage is spelled back as one canonical line — escapes resolved, quotes gone, a bound value
(`-P:v`, `/x:v`) given as its own word. The matcher then judges every reading.

The tokenizer never raises on input: a quote left open runs to the end (as cmd does). What it cannot
judge — a wrapper past the bound, an `-EncodedCommand` that does not decode — raises ValueError, and
the caller refuses (fail CLOSED).

Bound: each wrapper level yields at most two readings (the raw rest of the stage, and its words
joined), deduplicated, so a text is read at most 2**WRAP_DEPTH times per top-level dialect.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import base64
import binascii
import re
from typing import List, NamedTuple, Sequence, Tuple


#: How many wrappers deep a command is unwrapped; one deeper is not judged (and so refused).
WRAP_DEPTH = 6




class Token(NamedTuple):
    value: str
    start: int
    end: int
    op: bool


_OPS2 = ("||", "&&")


#: Fix round 1 (M1): an UNQUOTED `{` `,` `}` is written into a word as one of these, so brace
#: expansion (`_brace_words`) sees only the braces the shell would expand; quoted ones stay letters.
_LB, _CM, _RB = "\ue000", "\ue001", "\ue002"

#: The most words one brace-expanded word may become. Past it a PATH-bearing word is not judged.
BRACE_LIMIT = 1024

_ANSI_C = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r",
           "t": "\t", "v": "\v", "\\": "\\", "'": "'", '"': '"', "?": "?"}

_ANSI_NUM_RE = re.compile(r"([0-7]{1,3})|x([0-9A-Fa-f]{1,2})|u([0-9A-Fa-f]{1,4})|U([0-9A-Fa-f]{1,8})")


def _ansi_c(text: str, i: int, buf: List[str]) -> int:
    """Bash's `$'…'` from `i` (the `$`), decoded: `\\n`-style letters, `\\nnn` octal, `\\xHH`,
    `\\uHHHH`, `\\UHHHHHHHH`, `\\cX`. A decoded NUL ends the string there, as it does in bash."""
    n = len(text)
    i += 2
    dead = False
    while i < n and text[i] != "'":
        c = text[i]
        if c != "\\" or i + 1 >= n:
            out, i = c, i + 1
        elif text[i + 1] in _ANSI_C:
            out, i = _ANSI_C[text[i + 1]], i + 2
        elif text[i + 1] == "c" and i + 2 < n:
            out, i = chr(ord(text[i + 2]) & 0x1F), i + 3
        else:
            m = _ANSI_NUM_RE.match(text, i + 1)
            if m:
                code = int(m.group(1), 8) & 0xFF if m.group(1) else \
                    int(m.group(2) or m.group(3) or m.group(4), 16)
                out, i = (chr(code) if code <= 0x10FFFF else ""), m.end()
            else:
                out, i = text[i:i + 2], i + 2
        if out == "\0":
            dead = True
        if not dead:
            buf.append(out)
    return i + 1


def _posix_char(text: str, i: int, buf: List[str]) -> int:
    """One POSIX shell character (or quoted run) at `i` into `buf`; the next index."""
    n, c = len(text), text[i]
    if c == "$" and text[i + 1:i + 2] == "'":
        return _ansi_c(text, i, buf)
    if c == "$" and text[i + 1:i + 2] == '"':          # `$"…"` is a double-quoted string
        return _posix_char(text, i + 1, buf)
    if c == "$" and text[i + 1:i + 2] == "{":          # `${…}` is a parameter, not a brace list
        depth, j = 0, i + 1
        while j < n:
            depth += {"{": 1, "}": -1}.get(text[j], 0)
            if depth == 0:
                break
            j += 1
        buf.append(text[i:j + 1])
        return j + 1
    if c in "{,}":
        buf.append({"{": _LB, ",": _CM, "}": _RB}[c])
        return i + 1
    if c == "\\":
        if i + 1 < n:
            buf.append(text[i + 1])
        return i + 2
    if c == "'":
        j = text.find("'", i + 1)
        j = n if j < 0 else j
        buf.append(text[i + 1:j])
        return j + 1
    if c == '"':
        i += 1
        while i < n and text[i] != '"':
            if text[i] == "\\" and i + 1 < n and text[i + 1] in '"\\$`\n':
                buf.append(text[i + 1])
                i += 2
            else:
                buf.append(text[i])
                i += 1
        return i + 1
    buf.append(c)
    return i + 1


def _cmd_char(text: str, i: int, buf: List[str]) -> int:
    """One cmd.exe character at `i`: `^` escapes the next, `"…"` is literal, `'` is a letter."""
    n, c = len(text), text[i]
    if c == "^":
        if i + 1 < n:
            buf.append(text[i + 1])
        return i + 2
    if c == '"':
        j = text.find('"', i + 1)
        j = n if j < 0 else j
        buf.append(text[i + 1:j])
        return j + 1
    buf.append(c)
    return i + 1


def _ps_quoted(text: str, i: int, buf: List[str], quote: str) -> int:
    """A PowerShell `'…'` (with `''`) or `"…"` (with `""` and backtick escapes) run from `i`."""
    n = len(text)
    i += 1
    while i < n:
        if quote == '"' and text[i] == "`" and i + 1 < n:
            buf.append(text[i + 1])
            i += 2
            continue
        if text[i] == quote:
            if text[i + 1:i + 2] == quote:
                buf.append(quote)
                i += 2
                continue
            break
        buf.append(text[i])
        i += 1
    return i + 1


def _ps_char(text: str, i: int, buf: List[str]) -> int:
    """One PowerShell character at `i`: backtick escapes the next, `'…'` and `"…"` quote."""
    c = text[i]
    if c == "`":
        if i + 1 < len(text):
            buf.append(text[i + 1])
        return i + 2
    if c in "'\"":
        return _ps_quoted(text, i, buf, c)
    buf.append(c)
    return i + 1


_CHAR = {"posix": _posix_char, "cmd": _cmd_char, "ps": _ps_char}


_SEQ_RE = re.compile(r"^(-?\d+|[A-Za-z])\.\.(-?\d+|[A-Za-z])(?:\.\.(-?\d+))?$")


def _sequence(inner: str, budget: List[int]) -> "List[str] | None":
    """`{1..3}`, `{a..c}`, `{1..9..2}` as bash spells them; None when `inner` is no sequence. One
    longer than the budget spends it all (and yields nothing)."""
    m = _SEQ_RE.match(inner)
    if not m or m.group(1).isalpha() != m.group(2).isalpha():
        return None
    alpha = m.group(1).isalpha()
    lo, hi = (ord(m.group(1)), ord(m.group(2))) if alpha else (int(m.group(1)), int(m.group(2)))
    step = abs(int(m.group(3) or 1)) or 1
    if abs(hi - lo) // step + 1 > budget[0]:
        budget[0] = -1
        return []
    seq = range(lo, hi + 1, step) if lo <= hi else range(lo, hi - 1, -step)
    return [chr(v) if alpha else str(v) for v in seq]


def _expand(word: str, budget: List[int]) -> List[str]:
    """Bash brace expansion of one word (left to right, nested lists, sequences), plus fish's
    single-item `{a}` → `a` (read BOTH ways: literal and expanded). Past the bound it returns
    what it has, with `budget[0]` below zero — the caller's sign that the reading is incomplete."""
    i = word.find(_LB)
    while i >= 0:
        depth, commas, j = 0, [], -1
        for k in range(i, len(word)):
            ch = word[k]
            if ch == _LB:
                depth += 1
            elif ch == _RB:
                depth -= 1
                if depth == 0:
                    j = k
                    break
            elif ch == _CM and depth == 1:
                commas.append(k)
        if j < 0:                                           # unmatched: a letter
            word = word[:i] + "{" + word[i + 1:]
            i = word.find(_LB, i)
            continue
        inner = word[i + 1:j]
        if commas:
            cuts = [i] + commas + [j]
            alts = [word[a + 1:b] for a, b in zip(cuts, cuts[1:])]
        else:
            alts = _sequence(inner, budget)
            if alts is None:
                alts = ["{" + inner + "}", inner] if inner else None
        if alts is None:                                    # `{}`: letters
            word = word[:i] + "{}" + word[j + 1:]
            i = word.find(_LB, i)
            continue
        budget[0] -= len(alts)
        out: List[str] = []
        for a in alts:
            if budget[0] < 0:
                break
            out += _expand(word[:i] + a + word[j + 1:], budget)
        return out
    return [word]


def _letters(word: str) -> str:
    return word.replace(_LB, "{").replace(_CM, ",").replace(_RB, "}")


def _brace_words(word: str) -> List[str]:
    """The words one POSIX word becomes. Past `BRACE_LIMIT` a word that names a path (`/`, `~`) is
    not judged (ValueError → refused); any other word stays as typed (`echo {1..100000}`)."""
    if _LB not in word:
        return [_letters(word)]
    budget = [BRACE_LIMIT]
    words = _expand(word, budget)
    if budget[0] < 0:
        lit = _letters(word)
        if "/" in lit or lit.startswith("~"):
            raise ValueError(f"a brace list that expands past {BRACE_LIMIT} words")
        return [lit]
    return list(dict.fromkeys(_letters(w) for w in words))


def tokenize(text: str, dialect: str) -> List[Token]:
    """Words and operators of `text` in `dialect` (`posix`, `cmd` or `ps`). Operators: `|`, `||`,
    `&&`, `;` (not in cmd: there it delimits arguments, `findstr /d:a;b`), `&`, newline, `(`, `)`,
    and `{` `}` in `ps`. `<` `>` only break words. A POSIX word is brace-expanded (one Token per
    word it becomes); one that names a path and expands past `BRACE_LIMIT` raises ValueError."""
    read = _CHAR[dialect]
    out: List[Token] = []
    buf: List[str] = []
    start = -1
    i, n = 0, len(text)

    def word(end: int) -> None:
        for w in _brace_words("".join(buf)):
            out.append(Token(w, start, end, False))
    while i < n:
        c = text[i]
        two = text[i:i + 2]
        is_op = two in _OPS2 or c in "\n|&()" or (c == ";" and dialect != "cmd") \
            or (dialect == "ps" and c in "{}")
        if c in " \t\r<>" or is_op:
            if start >= 0:
                word(i)
                buf.clear()
                start = -1
            if is_op:
                op = two if two in _OPS2 else c
                out.append(Token(op, i, i + len(op), True))
                i += len(op)
            else:
                i += 1
            continue
        if start < 0:
            start = i
        i = read(text, i, buf)
    if start >= 0:
        word(n)
    return out


def stages(tokens: Sequence[Token]) -> List[Tuple[List[Token], bool]]:
    """(the stage's words, whether a `|` feeds it) for every stage."""
    out: List[Tuple[List[Token], bool]] = []
    cur: List[Token] = []
    piped = False
    for t in tokens:
        if t.op:
            if cur:
                out.append((cur, piped))
            cur = []
            piped = t.value == "|"
            continue
        cur.append(t)
    if cur:
        out.append((cur, piped))
    return out


def head_of(word: str) -> str:
    """A program word as the shells run it: no directory, no `.exe/.com/.cmd/.bat`, case folded."""
    return re.sub(r"\.(?:exe|com|cmd|bat)$", "", re.split(r"[\\/]", word.lower())[-1])


#: Words that run the rest of their stage as the command (`sudo cmd /c …`, `start /b cmd /c …`).
_PREFIX = frozenset("env sudo doas nohup nice time exec command builtin start call".split())

_ASSIGN_RE = re.compile(r"^[A-Za-z_]\w*=")

_POSIX_SHELLS = frozenset("sh bash zsh dash ksh fish su".split())

_PS_SHELLS = frozenset(("powershell", "pwsh", "powershell_ise"))

#: PowerShell host parameters that take a value (any unambiguous prefix of them).
_PS_VALUED = ("executionpolicy", "windowstyle", "inputformat", "outputformat", "version",
              "workingdirectory", "configurationname", "configurationfile", "custompipename",
              "settingsfile", "psconsolefile", "encodedarguments")
_PS_VALUED_SHORT = frozenset(("ep", "ex", "w", "if", "of", "o", "v", "wd", "ea"))


def _program_at(words: Sequence[Token]) -> int:
    """Index of the stage's program word, after assignments and prefix words (and their switches)."""
    k = 0
    while k < len(words):
        v = words[k].value
        if _ASSIGN_RE.match(v):
            k += 1
            continue
        if head_of(v) in _PREFIX:
            k += 1
            while k < len(words) and (words[k].value.startswith("-")
                                      or re.match(r"^/[A-Za-z]{1,2}$", words[k].value)):
                k += 1
            continue
        break
    return k


def _raw_rest(text: str, words: Sequence[Token], j: int) -> str:
    if j >= len(words):
        return ""
    raw = text[words[j].start:words[-1].end].strip()
    if len(raw) >= 2 and raw[0] == raw[-1] == '"':
        raw = raw[1:-1]
    return raw


def _joined(words: Sequence[Token], j: int) -> str:
    return " ".join(w.value for w in words[j:])


def _decode(b64: str) -> str:
    try:
        return base64.b64decode(b64, validate=True).decode("utf-16-le")
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"an -EncodedCommand that does not decode ({type(exc).__name__})") from exc


def _ps_param(word: str) -> str:
    m = re.match(r"^(?:--|-|/)([A-Za-z_]+)$", word)
    return m.group(1).lower() if m else ""


def wrapped(text: str, words: Sequence[Token]) -> List[Tuple[str, str]]:
    """The (inner command, its dialect) pairs a wrapper stage runs; [] when it is no wrapper."""
    k = _program_at(words)
    if k >= len(words):
        return []
    head = head_of(words[k].value)
    rest = list(words[k + 1:])
    if head == "cmd":
        for j, w in enumerate(rest):
            v = w.value.lower()
            if re.match(r"^/[ckr]", v):
                glued = w.value[2:]
                raw, joined = _raw_rest(text, rest, j + 1), _joined(rest, j + 1)
                if glued:
                    raw, joined = (glued + " " + raw).strip(), (glued + " " + joined).strip()
                return [(raw, "cmd"), (joined, "cmd")]
            if not v.startswith("/"):
                return []
        return []
    if head in _PS_SHELLS:
        j = 0
        while j < len(rest):
            name = _ps_param(rest[j].value)
            if not name:
                return [(_raw_rest(text, rest, j), "ps"), (_joined(rest, j), "ps")]
            if name in ("cwa", "commandwithargs") or "command".startswith(name):
                return [(_raw_rest(text, rest, j + 1), "ps"), (_joined(rest, j + 1), "ps")]
            if name in ("ec", "e") or (len(name) >= 2 and "encodedcommand".startswith(name)):
                if j + 1 >= len(rest):
                    raise ValueError("an -EncodedCommand with no value")
                return [(_decode(rest[j + 1].value), "ps")]
            if name in ("f", "file") or (len(name) >= 2 and "file".startswith(name)):
                return []                                   # a script file: its text is not here
            if name in _PS_VALUED_SHORT or any(len(name) >= 3 and p.startswith(name) for p in _PS_VALUED):
                j += 2
                continue
            j += 1
        return []
    if head in _POSIX_SHELLS:
        for j, w in enumerate(rest):
            v = w.value
            if v.startswith("-") and not v.startswith("--") and "c" in v[1:] and j + 1 < len(rest):
                return [(rest[j + 1].value, "posix")]
        return []
    if head in ("iex", "invoke-expression"):
        vals = [w for w in rest if _ps_param(w.value) not in ("command", "c")]
        return [(" ".join(w.value for w in vals), "ps")]
    if head == "eval":
        return [(_joined(rest, 0), "posix")]
    if head == "wsl":
        j = 0
        while j < len(rest) and rest[j].value.startswith("-"):
            j += 2 if rest[j].value in ("-d", "--distribution", "-u", "--user", "--cd") else 1
        return [(_joined(rest, j), "posix")]
    return []


_BOUND_LONG_RE = re.compile(r"^--?[A-Za-z][\w-]*:(.+)$")
_BOUND_SLASH_RE = re.compile(r"^/[A-Za-z]:(.+)$")


def canonical(words: Sequence[Token]) -> str:
    """A stage spelled back: words as the shell sees them, plus each bound value as its own word(s)."""
    out: List[str] = []
    for w in words:
        out.append(w.value)
        m = _BOUND_LONG_RE.match(w.value)
        if m:
            out += [p for p in m.group(1).split(",") if p]
            continue
        m = _BOUND_SLASH_RE.match(w.value)
        if m:
            # the list's `;` would split the stage when the line is read again: spell it as `,`
            out[-1] = w.value.replace(";", ",")
            out += [p for p in re.split(r"[;,]", m.group(1)) if p]
    return " ".join(out)


def readings(text: str, dialects: Sequence[str], depth: int = 0) -> List[str]:
    """Every canonical reading of `text`: one per dialect, and those of every wrapper inside it,
    recursively. Raises ValueError past `WRAP_DEPTH` wrappers."""
    out: List[str] = []
    for dialect in dialects:
        lines: List[str] = []
        for words, piped in stages(tokenize(text, dialect)):
            if lines:
                lines.append(" | " if piped else "\n")
            lines.append(canonical(words))
            inner = list(dict.fromkeys(i for i in wrapped(text, words) if i[0].strip()))
            if inner and depth + 1 > WRAP_DEPTH:
                raise ValueError(f"a command wrapped more than {WRAP_DEPTH} deep")
            for body, d in inner:
                out += readings(body, (d,), depth + 1)
        out.append("".join(lines))
    return list(dict.fromkeys(out))
