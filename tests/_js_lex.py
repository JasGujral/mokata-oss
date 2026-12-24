"""A small JavaScript tokenizer for the IDE front-end guards (0.0.32 P0I, doc 115 §7).

`tokens(src)` returns the CODE tokens of a script: identifiers and keywords (`name`), punctuators (`punc`), string
literals (`str`, the value without its quotes, escapes left as written), numbers (`num`), regex literals (`re`) and
template literals (`tpl`, its text parts only). Comments are dropped. A template's `${…}` expressions are read as code
and their tokens appear in the stream in place, between the template's own `tpl` tokens, so a lookup can never hide
in a template. A file that does not tokenize to balanced brackets raises `ValueError` — a guard reads that as a red,
never a skip.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import collections

Token = collections.namedtuple("Token", "kind value pos line")

#: after these a `/` starts a regex literal (after anything else it is division)
_REGEX_AFTER_PUNC = set("(,=:[!&|?{};+-*%<>~^") | {"=>", "...", "&&", "||", "??", "==", "===", "!=", "!==",
                                                    "<=", ">=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=",
                                                    "&&=", "||=", "??=", "**", "<<", ">>", ">>>"}
_REGEX_AFTER_WORD = {"return", "typeof", "of", "in", "instanceof", "new", "delete", "void", "throw", "case",
                     "do", "else", "yield", "await"}
_PUNCS = sorted(["{", "}", "(", ")", "[", "]", ";", ",", "<", ">", "<=", ">=", "==", "!=", "===", "!==", "+", "-",
                 "*", "%", "**", "++", "--", "<<", ">>", ">>>", "&", "|", "^", "!", "~", "&&", "||", "??", "?",
                 "?.", ":", "=", "+=", "-=", "*=", "%=", "**=", "<<=", ">>=", ">>>=", "&=", "|=", "^=", "&&=",
                 "||=", "??=", "=>", ".", "...", "/", "/=", "#", "@"], key=len, reverse=True)
_OPEN = {"(": ")", "[": "]", "{": "}"}


def _is_ident_start(c):
    return c.isalpha() or c in "_$" or ord(c) > 127


def _is_ident(c):
    return c.isalnum() or c in "_$" or ord(c) > 127


class _Lexer:
    """The scanner's state (the source, the cursor `i`, the line, the output and the bracket stack) and one method per
    kind of token, each well under the size limit. `step()` consumes one token or one stretch of trivia."""

    def __init__(self, src):
        self.src = src
        self.n = len(src)
        self.i = 0
        self.line = 1
        self.out = []
        self.stack = []        # open brackets; a "tpl" entry marks a `${` that returns to its template

    def regex_allowed(self):
        if not self.out:
            return True
        t = self.out[-1]
        if t.kind == "punc":
            return t.value in _REGEX_AFTER_PUNC
        if t.kind == "name":
            return t.value in _REGEX_AFTER_WORD
        return False

    def read_template(self, j):
        """`j` is just past a backtick or a `}` that closes a `${`. Emit the text part; return the index after
        the closing backtick, or after the `${` (pushing a marker)."""
        src, n = self.src, self.n
        start, buf = j, []
        while j < n:
            c = src[j]
            if c == "\\":
                buf.append(src[j:j + 2])
                j += 2
                continue
            if c == "`":
                self.out.append(Token("tpl", "".join(buf), start, self.line))
                return j + 1
            if c == "$" and j + 1 < n and src[j + 1] == "{":
                self.out.append(Token("tpl", "".join(buf), start, self.line))
                self.stack.append("tpl")
                return j + 2
            if c == "\n":
                self.line += 1
            buf.append(c)
            j += 1
        raise ValueError("unterminated template literal at line %d" % self.line)

    def trivia(self):
        """Skip whitespace or one comment; True when it consumed something."""
        src, i = self.src, self.i
        c = src[i]
        if c == "\n":
            self.line += 1
            self.i += 1
        elif c in " \t\r\f\v\ufeff":
            self.i += 1
        elif src.startswith("//", i):
            j = src.find("\n", i)
            self.i = self.n if j < 0 else j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            if j < 0:
                raise ValueError("unterminated comment at line %d" % self.line)
            self.line += src.count("\n", i, j)
            self.i = j + 2
        else:
            return False
        return True

    def string(self):
        src, n, i = self.src, self.n, self.i
        c = src[i]
        j = i + 1
        while j < n and src[j] != c:
            if src[j] == "\\":
                j += 1
            elif src[j] == "\n":
                raise ValueError("unterminated string at line %d" % self.line)
            j += 1
        if j >= n:
            raise ValueError("unterminated string at line %d" % self.line)
        self.out.append(Token("str", src[i + 1:j], i, self.line))
        self.i = j + 1

    def regex(self):
        src, n, i = self.src, self.n, self.i
        j, cls = i + 1, False
        while j < n:
            if src[j] == "\\":
                j += 2
                continue
            if src[j] == "\n":
                raise ValueError("unterminated regex at line %d" % self.line)
            if src[j] == "[":
                cls = True
            elif src[j] == "]":
                cls = False
            elif src[j] == "/" and not cls:
                break
            j += 1
        j += 1
        while j < n and _is_ident(src[j]):
            j += 1
        self.out.append(Token("re", src[i:j], i, self.line))
        self.i = j

    def name(self):
        src, n, i = self.src, self.n, self.i
        j = i + 1
        while j < n and _is_ident(src[j]):
            j += 1
        self.out.append(Token("name", src[i:j], i, self.line))
        self.i = j

    def number(self):
        src, n, i = self.src, self.n, self.i
        j = i + 1
        while j < n and (_is_ident(src[j]) or src[j] == "." or
                         (src[j] in "+-" and src[j - 1] in "eE" and not src[i:j].lower().startswith("0x"))):
            j += 1
        self.out.append(Token("num", src[i:j], i, self.line))
        self.i = j

    def punc(self):
        src, i = self.src, self.i
        for p in _PUNCS:
            if src.startswith(p, i):
                break
        else:
            raise ValueError("unexpected character %r at line %d" % (src[i], self.line))
        if p in _OPEN:
            self.stack.append(p)
        elif p in (")", "]", "}"):
            if not self.stack:
                raise ValueError("unbalanced %r at line %d" % (p, self.line))
            top = self.stack.pop()
            if top == "tpl":
                if p != "}":
                    raise ValueError("unbalanced %r in a template expression at line %d" % (p, self.line))
                self.i = self.read_template(i + 1)
                return
            if _OPEN[top] != p:
                raise ValueError("unbalanced %r (open %r) at line %d" % (p, top, self.line))
        self.out.append(Token("punc", p, i, self.line))
        self.i += len(p)

    def step(self):
        """Consume one token (or one stretch of trivia) at the cursor."""
        src, n, i = self.src, self.n, self.i
        c = src[i]
        if self.trivia():
            return
        if c in "\"'":
            self.string()
        elif c == "`":
            self.i = self.read_template(i + 1)
        elif c == "/" and self.regex_allowed():
            self.regex()
        elif _is_ident_start(c) or c == "\\":
            self.name()
        elif c.isdigit() or (c == "." and i + 1 < n and src[i + 1].isdigit()):
            self.number()
        else:
            self.punc()

    def finish(self):
        if self.stack:
            raise ValueError("unbalanced brackets at end (%s still open)" % "".join(s if s != "tpl" else "${"
                                                                                   for s in self.stack))
        return self.out


def tokens(src):
    lx = _Lexer(src)
    while lx.i < lx.n:
        lx.step()
    return lx.finish()


def is_classic(toks):
    """A classic script: no `import` statement and no `export` statement (doc 115 §4.4).

    `import` is a statement when it is not a member name (`x.import`) and is not a call (`import(...)`, which a classic
    script may use) or `import.meta` (module-only, so it counts). `export` is a statement unless it is a member name or
    an object key (`{export: 1}`)."""
    for k, t in enumerate(toks):
        if t.kind != "name" or t.value not in ("import", "export"):
            continue
        prev = toks[k - 1] if k else None
        nxt = toks[k + 1] if k + 1 < len(toks) else None
        if prev is not None and prev.kind == "punc" and prev.value in (".", "?."):
            continue                                             # a member: x.import / x.export
        if nxt is not None and nxt.kind == "punc" and nxt.value == ":" and prev is not None \
                and prev.kind == "punc" and prev.value in ("{", ","):
            continue                                             # an object key: {export: 1}
        if t.value == "import" and nxt is not None and nxt.kind == "punc" and nxt.value == "(":
            continue                                             # dynamic import(): classic-legal
        return False
    return True
