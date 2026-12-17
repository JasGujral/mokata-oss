"""Split out of ``mokata.human_acts`` (0.0.31 X2b2): a pure move, no behaviour change."""

from __future__ import annotations
from .swallow import swallowed

import os
import posixpath
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from .errors import MokataError
from mokata.human_acts import GATE_HUMAN_ACT, PASSPHRASE_FILENAME, _MINT_RE, _real_home, _win_known_folder, is_trusted_key, passphrase_path


class ScanError(MokataError):
    """The text could not be read as a command (lane 0 then fails OPEN, loudly). A HARD error at
    the scanner (D5): the hook that catches it prints the degraded line itself."""


_PY_RE = re.compile(r"^(?:python[\d.]*|py|pypy3?|pythonw)$")


_SHELL_C = frozenset({"sh", "bash", "zsh", "dash", "ksh", "fish", "su", "pwsh", "powershell", "cmd",
                      "osascript"})


#: Verbs that run their (string) arguments as a command line again.
_REPARSERS = frozenset({"script", "setsid", "nohup", "sudo", "doas", "xargs", "watch", "at", "batch",
                        "tmux", "screen", "ssh", "start", "env", "timeout", "nice", "time",
                        "stdbuf", "caffeinate", "exec", "eval", "command", "builtin", "unbuffer",
                        "expect", "runuser", "chroot", "flock", "ionice", "taskset"})


_STDIN_SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "fish", "at", "batch", "python",
                           "python3", "pwsh", "powershell", "cmd"})


_RUNNER_PREFIX = {("uv", "run"), ("pipx", "run"), ("poetry", "run"), ("pdm", "run"),
                  ("hatch", "run"), ("rye", "run"), ("pixi", "run")}


_MAX_DEPTH = 6


def _base(word: str) -> str:
    b = re.split(r"[\\/]", word)[-1].lower()
    for ext in (".exe", ".cmd", ".bat", ".com", ".ps1"):
        if b.endswith(ext):
            b = b[:-len(ext)]
    return b


_CLI_FLAGS: List[Tuple[frozenset, frozenset]] = []


def _cli_flags() -> Tuple[frozenset, frozenset]:
    """(value-taking, zero-argument) option strings of EVERY mokata parser — DERIVED from
    `cli.build_parser` (round 2, M2), so `mokata --path . approve p` cannot hide the verb behind a
    flag's value. Built once per process, and only when a `mokata` argv carries a flag. A parser that
    cannot be built leaves both sets empty: every flag is then tried both ways (`_mokata_act`)."""
    if not _CLI_FLAGS:
        val: set = set()
        zero: set = set()
        try:
            import argparse

            from .cli import build_parser
            seen: set = set()
            stack = [build_parser()]
            while stack:
                p = stack.pop()
                if id(p) in seen:
                    continue
                seen.add(id(p))
                for a in p._actions:
                    if isinstance(a, argparse._SubParsersAction):
                        stack.extend(a.choices.values())
                        continue
                    for o in a.option_strings:
                        (zero if a.nargs == 0 else val).add(o)
        except Exception:  # noqa: BLE001 — no parser: every flag is ambiguous (tried both ways)
            swallowed()
            val, zero = set(), set()
        _CLI_FLAGS.append((frozenset(val), frozenset(zero)))
    return _CLI_FLAGS[0]


def _positional(ops: Sequence[str], ambiguous_takes_value: bool) -> List[str]:
    """The non-flag words of a `mokata` argv. A flag the parser says takes a value skips the next word;
    a flag that takes one in some parser and none in another — or one no parser knows — skips it only
    when `ambiguous_takes_value`."""
    flags = any(o.startswith("-") and o != "-" for o in ops)
    val, zero = _cli_flags() if flags else (frozenset(), frozenset())
    out: List[str] = []
    skip = False
    for o in ops:
        if skip:
            skip = False
            continue
        if o.startswith("-") and o != "-":
            if "=" in o or o == "--":
                continue
            known_val, known_zero = o in val, o in zero
            if known_val and not known_zero:
                skip = True
            elif not known_zero or known_val:            # ambiguous, or no parser knows it
                skip = ambiguous_takes_value
            continue
        out.append(o)
    return out


def _mokata_act(ops: Sequence[str]) -> Optional[str]:
    """The act a `mokata` argv (after the verb) runs, if any — read both ways when a flag is
    ambiguous, so an unknown flag can never hide the verb."""
    for amb in (True, False):
        act = _act_of(_positional(ops, amb))
        if act:
            return act
    return None


def _act_of(words: Sequence[str]) -> Optional[str]:
    if not words:
        return None
    w0 = words[0].lower()
    w1 = words[1].lower() if len(words) > 1 else ""
    if w0 == "approve":
        return "approve"
    if w0 == "gate" and w1 == "override":
        return "gate-override"
    if w0 == "progress" and w1 == "test-run":
        return "test-run"
    if w0 == "config" and w1 == "wizard":
        return "config-wizard"
    if w0 == "config" and w1 == "set" and len(words) > 2 and is_trusted_key(words[2]):
        return "config-trusted"
    return None


def _tokens(text: str) -> List[str]:
    from .selfprotect import _tokenize
    toks = _tokenize(text)
    if toks is None:
        raise ScanError("the command cannot be split into words (an unbalanced quote?)")
    return toks


def command_acts(text: str, depth: int = 0) -> List[str]:
    """The human acts `text` (one command line) would run, re-parsing the string arguments of
    re-parsers and naming inline code that touches a mint symbol. Raises ScanError when it cannot be
    read. Linear in the text."""
    if not text or depth > _MAX_DEPTH:
        return []
    from .selfprotect import _segments, _split_redirects
    acts: List[str] = _fed_bodies(text, depth)
    text = _HEREDOC_RE.sub(lambda m: m.group("head") + "\n", text)   # the body is not argv
    toks = _tokens(text)
    segs = _segments(toks)
    # a pipeline into a shell / `at` runs the previous segment's text: `echo "mokata approve p" | sh`
    piped_into: List[bool] = []
    i = 0
    for t in toks:
        if t in ("|", "|&"):
            piped_into.append(True)
        elif t in (";", "&&", "||", "&", "\n", "(", ")", ";;", "()"):
            piped_into.append(False)
    prev_strings: List[str] = []
    for n, seg in enumerate(segs):
        words = _split_redirects(seg)[1]
        acts += _segment_acts(words, depth)
        verb = _base(_first_word(words))
        if n > 0 and n - 1 < len(piped_into) and piped_into[n - 1] and verb in _STDIN_SHELLS:
            for s in prev_strings:
                acts += command_acts(s, depth + 1)
        prev_strings = [w for w in words[1:]]
        i += 1
    return acts


#: `<<TAG` / `<<-TAG` / `<<'TAG'` … body … TAG (the body ends at the first line that is the tag).
_HEREDOC_RE = re.compile(r"(?P<head><<-?[ \t]*(?P<q>['\"]?)(?P<tag>[A-Za-z_][\w.-]*)(?P=q)[^\n]*)\n"
                         r"(?P<body>.*?)(?:\n[ \t]*(?P=tag)[ \t]*(?=\n|$)|$)", re.S)


#: `<<< "text"` / `<<< 'text'` / `<<< word`.
_HERESTRING_RE = re.compile(r"<<<[ \t]*(?P<s>\"(?:[^\"\\]|\\.)*\"|'[^']*'|[^\s;|&]+)")


def _feeder(text: str, at: int) -> str:
    """The verb of the command whose redirect starts at `at` (the line's last segment before it)."""
    line = text[:at].rsplit("\n", 1)[-1]
    seg = re.split(r"\|\|?|&&|;|\(", line)[-1].split()
    k = 0
    while k < len(seg) and (re.match(r"^[A-Za-z_]\w*=", seg[k]) or seg[k] in _SHELL_KEYWORDS):
        k += 1
    return _base(seg[k]) if k < len(seg) else ""


def _fed_bodies(text: str, depth: int) -> List[str]:
    """The acts in heredoc and here-string bodies fed to a shell (`bash <<EOF … EOF`,
    `bash <<< "mokata approve p"`) or to Python (named mint symbols). Round 2, M2."""
    if "<<" not in text:
        return []
    acts: List[str] = []
    for rx, key in ((_HEREDOC_RE, "body"), (_HERESTRING_RE, "s")):
        for m in rx.finditer(text):
            body = m.group(key) or ""
            if key == "s" and body[:1] in ("'", '"'):
                body = body[1:-1]
            # the whole line feeds the body: a later `| sh` on the heredoc's line runs it too
            line_end = text.find("\n", m.start())
            line = text[text.rfind("\n", 0, m.start()) + 1:line_end if line_end >= 0 else len(text)]
            verbs = {_feeder(text, m.start())} | {_base(w) for w in re.split(r"[\s|;&()]+", line) if w}
            if verbs & _STDIN_SHELLS - {"python", "python3"} or verbs & {"sh", "bash", "zsh"}:
                acts += command_acts(body, depth + 1)
            if any(_PY_RE.match(v) for v in verbs if v) and _MINT_RE.search(body):
                acts.append("mint")
    return acts


def _first_word(words: Sequence[str]) -> str:
    for w in words:
        if "=" in w and not w.startswith("-") and re.match(r"^[A-Za-z_]\w*=", w):
            continue
        return w
    return ""


def _is_verb(word: str) -> bool:
    if word.startswith("-"):
        return False
    b = _base(word)
    return (b in ("mokata", "mokata-launch", "uvx", "uv", "pipx", "poetry", "pdm", "hatch", "rye",
                  "pixi", "npx", "bunx", "pnpx") or bool(_PY_RE.match(b)) or b in _SHELL_C
            or b in _REPARSERS)


#: Shell words that open or continue a compound command; the command after them is a command.
_SHELL_KEYWORDS = frozenset({"if", "then", "else", "elif", "do", "while", "until", "{", "}", "!",
                             "fi", "done", "esac"})


def _segment_acts(words: List[str], depth: int) -> List[str]:
    # drop leading VAR=value assignments and compound-command keywords (`if …; then mokata …; fi`,
    # `for …; do mokata …; done`, `{ mokata …; }`) — round 2, M2
    k = 0
    while k < len(words) and (re.match(r"^[A-Za-z_]\w*=", words[k]) or words[k] in _SHELL_KEYWORDS):
        k += 1
    words = words[k:]
    if not words:
        return []
    verb = _base(words[0])
    ops = words[1:]
    if verb in ("mokata", "mokata-launch"):
        act = _mokata_act(ops)
        return [act] if act else []
    if verb in ("uvx", "pipx") and ops:
        # `uvx [--from mokata] [--python 3.12] mokata <verb>` — the options may name mokata too, so
        # every early `mokata` word is tried as the program (bounded: options come first).
        for j, o in enumerate(ops[:8]):
            if _base(o) in ("mokata", "mokata-launch"):
                act = _mokata_act(ops[j + 1:])
                if act:
                    return [act]
        return []
    if ops and (verb, ops[0].lower()) in _RUNNER_PREFIX:
        # `uv run [--project . --with x …] mokata …`: the runner's own options come first, so the
        # first word that is itself a command verb starts the inner argv (bounded: options first)
        rest = ops[1:]
        for j, o in enumerate(rest[:16]):
            if not o.startswith("-") and _is_verb(o):
                return _segment_acts(rest[j:], depth + 1)
        return []
    if verb in ("npx", "bunx", "pnpx"):
        return _segment_acts(ops, depth)
    if _PY_RE.match(verb):
        acts: List[str] = []
        for j, o in enumerate(ops):
            if o == "-m" and j + 1 < len(ops):
                if ops[j + 1] in ("mokata", "mokata.cli", "mokata.__main__"):
                    act = _mokata_act(ops[j + 2:])
                    return [act] if act else []
                break
            if o == "-c" and j + 1 < len(ops):
                if _MINT_RE.search(ops[j + 1]):
                    acts.append("mint")
                break
            if o.startswith("-c") and len(o) > 2:
                if _MINT_RE.search(o[2:]):
                    acts.append("mint")
                break
        return acts
    from .bash_lane import _INLINE_FLAGS
    if verb in _INLINE_FLAGS and verb not in _SHELL_C:
        flags = _INLINE_FLAGS[verb]
        for j, o in enumerate(ops):
            if o in flags and j + 1 < len(ops) and _MINT_RE.search(ops[j + 1]):
                return ["mint"]
        return []
    if verb in _SHELL_C or verb in _REPARSERS:
        acts = []
        # every string operand may be a command line; and the operands from the first non-flag on
        # may be one argv (`sudo mokata approve p`, `ssh host mokata approve p`, `script -c "…"`)
        for o in ops:
            if " " in o or "\t" in o or ";" in o:
                acts += command_acts(o, depth + 1)
            if verb == "osascript" and _MINT_RE.search(o):
                acts.append("mint")
        # the FIRST operand that is itself a command verb starts the inner argv (one candidate, so
        # the scan stays linear: `sudo sudo … sudo` is not tried at every suffix)
        for j, o in enumerate(ops):
            if _is_verb(o) and depth < _MAX_DEPTH:
                acts += _segment_acts(ops[j:], depth + 1)
                break
        return acts
    return []


#: Host tools that type into a person's terminal or screen: their string fields are command text.
_HOST_TOOL_RE = re.compile(r"^mcp__.*__(?:run_in_terminal|open_terminal_tab|send_keys|type_text)$|"
                           r"^mcp__computer-use__.*(?:type|key|batch).*$")


#: The tools whose `command` is a shell command.
SHELL_TOOLS = ("Bash", "PowerShell", "Monitor")


#: The Claude Code matcher fragment for lane 0's tools (beside the gate-guard's existing tools).
#: Flat alternation (no groups): `harness_setup.http_gate_matcher` splits matchers on `|`.
MATCHER_FRAGMENT = ("PowerShell|Monitor|mcp__.*__run_in_terminal|mcp__.*__open_terminal_tab|"
                    "mcp__.*__send_keys|mcp__.*__type_text|mcp__computer-use__.*")


_HOST_FIELDS = ("command", "text", "input", "keys")


def _strings(value: Any, depth: int = 0) -> Iterable[str]:
    if depth > 6:
        return
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            if isinstance(v, str) and k in _HOST_FIELDS:
                yield v
            elif isinstance(v, (dict, list)):
                yield from _strings(v, depth + 1)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v, depth + 1)


def is_host_tool(tool_name: str) -> bool:
    return bool(_HOST_TOOL_RE.match(tool_name or ""))


def _secret_names() -> Tuple[str, ...]:
    """The spellings that name the passphrase file or its directory in a command: the file's name,
    and the directory's absolute path plus its `~`, `$HOME` and `${HOME}` forms."""
    try:
        p = passphrase_path()
        home = _real_home()
    except Exception:  # noqa: BLE001 — no account home: only the file's name is looked for
        swallowed()
        return ("/" + PASSPHRASE_FILENAME,)
    d = os.path.dirname(p)
    # the file's name only as a path's last component (round 4: a commit message that mentions it
    # names no file); the directory only as a whole component (`~/.config/mokata.toml` is another)
    names = ["/" + PASSPHRASE_FILENAME, d, os.path.realpath(d)]
    from .repo_paths import name_of
    for base in {home, os.path.realpath(home)}:
        from . import fs_identity as FI
        if FI.require_inside(d, base) and not FI.same_entry(d, base):
            rel = "/" + name_of(d, base)
            names += ["~" + rel, "$HOME" + rel, "${HOME}" + rel]
    return tuple(dict.fromkeys(n for n in names if n))


#: Round 3 (D20): readers that walk a tree or pack it — aimed at the passphrase directory OR AN
#: ANCESTOR of it (`~/.config`, `~`, `/`) they reach the file without naming it.
_TREE_READERS = frozenset(("rg", "ag", "ack", "tar", "gtar", "bsdtar", "zip", "7z", "7za", "rsync",
                           "ditto", "cpio", "pax", "mv", "ln"))


_RECURSIVE_FLAG = {"grep": "rR", "egrep": "rR", "fgrep": "rR", "ggrep": "rR",
                   "cp": "rRa", "gcp": "rRa", "scp": "r", "diff": "r", "gdiff": "r"}


_GREPS = frozenset(("grep", "egrep", "fgrep", "ggrep"))


#: 0.0.30 W5 F3.1 — Windows tree copiers/packers (cmd, PowerShell): aimed at the folder or an
#: ancestor they reach the record without naming it. `copy-item` only recurses with its flag.
_WIN_TREE_READERS = frozenset("robocopy xcopy compress-archive move-item mi move".split())


_WIN_RECURSE_COPIERS = frozenset("copy-item cpi copy cp findstr".split())


_WIN_RECURSE_FLAGS = frozenset(("/s", "/e"))


#: Round 2 (M-1): a PowerShell switch is `-Recurse`, any abbreviation of it (`-r`, `-rec`), and the
#: `-Switch:$value` form; `:$false` / `:0` turns it off.
_WIN_RECURSE_LONG = "-recurse"


_WIN_EXE_SUFFIX_RE = re.compile(r"\.(?:exe|com|cmd|bat)$")


#: native cmd.exe tools whose `/x` words are switches, not paths (`xcopy src dst /c` is not a drive).
_WIN_SWITCH_HEADS = frozenset("xcopy robocopy dir copy move del erase findstr attrib tree cmd".split())


# (`/s` and `/e` stay: they are the recurse switches `_win_recurses` reads)
# Only a BARE switch is stripped: `/x:<value>` stays, because its value can be a path the
# matcher must see (findstr `/D:<dirs>` `/F:<file>` `/G:<file>`; W5 round-2 check H-1).
_WIN_SWITCH_RE = re.compile(r"(?<=\s)/(?![SsEe](?:\s|$))[A-Za-z](?=\s|$)")


#: Round 4 (D21 M4): commands that turn the names fed to them into reads — the far end of a pipe.
_CONSUMERS = frozenset(("while", "xargs", "read", "parallel", "source", ".", "sh", "bash", "zsh",
                        "dash", "ksh", "fish", "python", "python3", "perl", "ruby", "node",
                        # 0.0.30 W5 F3.1 — PowerShell: `gci -r $env:APPDATA | gc`
                        "get-content", "gc", "select-string", "sls", "foreach-object", "%"))


#: Round 2 (M-1): on Windows `cat` and `type` ARE Get-Content, and the copiers read what they are fed.
_WIN_CONSUMERS = frozenset(("cat", "type", "more", "copy", "cp", "cpi", "copy-item", "foreach",
                            "findstr", "move", "mi", "move-item"))


_SUBST_RE = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")


_FOR_RE = re.compile(r"\bfor\s+\w+\s+in\s+([^;\n]*)")


_PIPE_SPLIT_RE = re.compile(r"\|\||&&|[;&\n]")


_USER_RE = re.compile(r"\$\{(?:USER|LOGNAME)[^}]*\}|\$(?:USER|LOGNAME)\b|`\s*(?:whoami|id\s+-un)\s*`"
                      r"|\$\(\s*(?:whoami|id\s+-un)\s*\)")


_ECHO_RE = re.compile(r"\$\(\s*echo\s+([^()\s]+)\s*\)|`\s*echo\s+([^`\s]+)\s*`")


_HERE_PREFIX_RE = re.compile(r"^(?:~[+-]|\$\{?(?:OLD)?PWD\}?|\.\.?)(?=/|$)")


_RECURSIVE_LONG = ("--recursive", "--dereference-recursive", "--archive")


_FIND_RUNS = frozenset(("-exec", "-execdir", "-ok", "-okdir"))


_FD_HEADS = frozenset(("fd", "fdfind"))


_FD_RUNS = frozenset(("-x", "--exec", "-X", "--exec-batch"))


_PREFIX_WORDS = frozenset(("sudo", "command", "env", "nice", "nohup", "time", "exec", "builtin"))


_GLOB_CHARS = ("*", "?", "[")


_SEGMENT_RE = re.compile(r"\|\||&&|[;|&\n]")


_TOKEN_RE = re.compile(r"[\s;|&<>()=,]+")


def _secret_targets() -> Tuple[List[str], List[str]]:
    """(the passphrase file's absolute spellings, its directory's) — the path and its realpath."""
    p = passphrase_path()
    files = list(dict.fromkeys((p, os.path.realpath(p))))
    dirs = list(dict.fromkeys(os.path.dirname(f) for f in files))
    return files, dirs


def _normalise(text: str, home: str, config: str) -> str:
    """A command as the shell would spell its paths (round 3, D20): adjacent quoted strings joined
    (`'…/'+'mokata/…'`), quotes dropped, `$HOME` / `${HOME}` / `${XDG_CONFIG_HOME…}` / `~` / `~user`
    expanded. Paths are collapsed per token by `_path`."""
    t = re.sub(r"(['\"])\s*\+\s*(['\"])", "", text)
    t = re.sub(r"[\"']", "", t)
    if os.name != "nt":
        t = t.replace("\\", "")
    t = re.sub(r"\$\{XDG_CONFIG_HOME[^}]*\}|\$XDG_CONFIG_HOME\b", lambda _m: config, t)
    # round 4: EVERY `${HOME…}` form (`${HOME:-x}`, `${HOME%/}`) is the home folder, and the
    # account's name (`$USER`, `whoami`) is the home folder's last component
    t = re.sub(r"\$\{HOME[^}]*\}|\$HOME\b", lambda _m: home, t)
    t = _USER_RE.sub(lambda _m: os.path.basename(home.rstrip("/")), t)
    t = re.sub(r"(^|[\s=:(,;|&<>`])~[A-Za-z0-9._-]*(?=/|$|[\s;|&<>)`])",
               lambda m: m.group(1) + home, t)
    return _ECHO_RE.sub(lambda m: m.group(1) or m.group(2), t)


def _path(token: str) -> str:
    """`token` collapsed as a POSIX path (`//`, `/./`, `..`); "" when it is not an absolute path."""
    if not token.startswith("/"):
        return ""
    import posixpath
    return posixpath.normpath("/" + token.lstrip("/"))


def _parts(path: str) -> List[str]:
    return [p for p in path.split("/") if p]


def _glob_hits(token: str, target: str, *, prefix: bool) -> bool:
    """Does glob `token` match `target` (component by component)? With `prefix`, a token that matches
    the target's leading components — an ANCESTOR of it — counts too."""
    import fnmatch
    tp, gp = _parts(target), _parts(token)
    if len(gp) > len(tp) or (len(gp) < len(tp) and not prefix):
        return False
    return all(fnmatch.fnmatchcase(t, g) for t, g in zip(tp, gp))


def _tail_hits(token: str, target: str) -> bool:
    """A RELATIVE token (`.config/m*/a*`, `~+/../.config/…`, `m*/a*` after a `cd`) whose components
    match the target's last ones. Two components at least, and one with a letter that is not a
    wildcard — `*/*` names everything and so nothing in particular."""
    import posixpath
    t = _HERE_PREFIX_RE.sub("", token).lstrip("/")
    gp = [g for g in posixpath.normpath(t or ".").split("/") if g not in ("", ".", "..")]
    tp = _parts(target)
    if len(gp) < 2 or len(gp) > len(tp) or not any(re.search(r"[^*?\[\]]", g) for g in gp[:-1]):
        return False
    import fnmatch
    return all(fnmatch.fnmatchcase(t, g) for t, g in zip(tp[-len(gp):], gp))


def _names_path(token: str, target: str, *, ancestor: bool) -> bool:
    p = _path(token)
    if not p:
        return "/" in token and _tail_hits(token, target)
    if any(c in p for c in _GLOB_CHARS):
        return _glob_hits(p, target, prefix=ancestor)
    return p == target or (ancestor and (p == "/" or target.startswith(p.rstrip("/") + "/")))


def _win_head(word: str) -> str:
    """A command word as Windows runs it: no directory, no `.exe/.com/.cmd/.bat`, case folded."""
    return _WIN_EXE_SUFFIX_RE.sub("", re.split(r"[\\/]", word.lower())[-1])


def _win_recurses(word: str) -> bool:
    """Is `word` a recurse switch — cmd `/s` `/e`, PowerShell `-Recurse`, any abbreviation, and the
    `-Switch:$value` form (`:$false` / `:0` is the switch turned off)?"""
    w = word.lower()
    if w in _WIN_RECURSE_FLAGS:
        return True
    name, colon, value = w.partition(":")
    if len(name) < 2 or not name.startswith("-") or not _WIN_RECURSE_LONG.startswith(name):
        return False
    return not (colon and value in ("$false", "0"))


def _tree_reader(words: List[str], whole: str, win: bool = False) -> bool:
    k = 0
    while k < len(words) and (words[k] in _PREFIX_WORDS or re.match(r"^[A-Za-z_]\w*=", words[k])):
        k += 1
    if k >= len(words):
        return False
    head, rest = os.path.basename(words[k]), words[k + 1:]
    if win:
        head = _win_head(words[k])
    if head in _TREE_READERS:
        return True
    if win:
        if head in _WIN_TREE_READERS or (head in _WIN_RECURSE_COPIERS
                                         and any(_win_recurses(w) for w in rest)):
            return True
        if head == "for" and rest and rest[0].lower() == "/r":     # cmd `for /r <dir> %f in (…)`
            return True
    if head == "find":
        return any(w in _FIND_RUNS for w in rest) or "xargs" in whole
    if head in _FD_HEADS:                   # round 5 (D22): `fd … -x/--exec <reader>` runs it per file
        return any(w in _FD_RUNS or w.startswith(("--exec=", "--exec-batch=")) for w in rest)
    if head == "git":
        # `git -C <dir> …` runs inside the folder named; `git grep --no-index` reads any tree
        return "-C" in rest or ("grep" in rest and "--no-index" in rest)
    if head in _GREPS and any(w in ("-d", "--directories", "-drecurse") or w == "recurse"
                              for w in rest) and "recurse" in "".join(rest):
        return True
    flags = _RECURSIVE_FLAG.get(head)
    if not flags:
        return False
    return any(w in _RECURSIVE_LONG or (w.startswith("-") and not w.startswith("--")
                                         and any(c in w[1:] for c in flags)) for w in rest)


def _words(text: str) -> List[str]:
    return [w for w in _TOKEN_RE.split(text) if w]


def _names_dir(text: str, dirs: Sequence[str]) -> bool:
    """Does `text` name the passphrase's folder or an ancestor of it?"""
    return any(_names_path(w, d, ancestor=True) for w in _words(text) for d in dirs)


def _consumed(norm: str, dirs: Sequence[str], win: bool = False) -> bool:
    """Round 4 (D21 M4): a listing of the folder or an ancestor whose OUTPUT is used — `$(…)`,
    backticks, a `for … in` list, or a pipe into a command that reads the names it is fed. `ls
    ~/.config` alone prints names; `cat $(ls ~/.config)` reads what they name."""
    for m in _SUBST_RE.finditer(norm):
        if _names_dir(m.group(1) or m.group(2) or "", dirs):
            return True
    if any(_names_dir(m.group(1), dirs) for m in _FOR_RE.finditer(norm)):
        return True
    for pipeline in _PIPE_SPLIT_RE.split(norm):
        stages = pipeline.split("|")
        for here, there in zip(stages, stages[1:]):
            nxt = _words(there)
            if not nxt:
                continue
            head = _win_head(nxt[0]) if win else os.path.basename(nxt[0])
            if (head in _CONSUMERS or (win and head in _WIN_CONSUMERS)) and _names_dir(here, dirs):
                return True
    return False


def _mentions(text: str, names: Optional[Sequence[str]] = None) -> bool:
    """One of `_secret_names()` (or the `names` given) in `text` as whole path components —
    `~/.config/mokata` but not `~/.config/mokata.toml` or `~/.config/mokata-other` (round 4)."""
    return bool(_FILE_ARG_RE.search(text)) or \
        any(re.search(re.escape(n) + r"(?![\w.-])", text)
            for n in (_secret_names() if names is None else names))


#: The file's bare name as a path PIECE — after `/`, `,`, `{` or `(` (a join, a brace list, a call's
#: argument) — not as a word in prose.
_FILE_ARG_RE = re.compile(r"[,{(]\s*['\"]?" + re.escape(PASSPHRASE_FILENAME) + r"(?![\w.-])")


def names_the_secret(text: str) -> bool:
    """Does a command reach the approval passphrase file? Round 2 (D19 a) refused every command that
    NAMES it; round 3 (D20) normalises first (quotes, `$HOME`, `${XDG_CONFIG_HOME…}`, `~user`, `//`,
    `/./`, `..`, joined string literals), matches glob tokens against the real file and directory
    (`~/.config/mok*/app*`), and refuses a recursive or archive reader (`grep -r`, `find … -exec`,
    `tar`, `zip`, `cp -r`, `rsync`) aimed at the directory or an ancestor of it.

    A text match can never be complete — a path built in a variable, or reached relative to a `cd`,
    is not seen (`B-LANE0-TEXT-MATCH-LIMITS`); the passphrase's strength and scrypt's cost stand
    behind it."""
    if not text:
        return False
    if _mentions(text):
        return True
    try:
        home = _real_home()
        files, dirs = _secret_targets()
    except Exception:  # noqa: BLE001 — no account home: the name check above is all there is
        swallowed()
        return False
    norm = _normalise(text, home, os.path.dirname(dirs[0]))
    if _scan_normalised(norm, files, dirs, None):
        return True
    return _is_windows() and windows_names_the_secret(text, **_win_account_kwargs())


def _scan_normalised(norm: str, files: Sequence[str], dirs: Sequence[str],
                     names: Optional[Sequence[str]], win: bool = False) -> bool:
    """The matcher proper, on a command already spelled as POSIX paths: a name of the record, a
    listing of its folder that is consumed, a token naming the file or the folder, a recursive or
    archive reader aimed at the folder or an ancestor of it."""
    if _mentions(norm, names) or _consumed(norm, dirs, win):
        return True
    for seg in _SEGMENT_RE.split(norm):
        words = [w for w in _TOKEN_RE.split(seg) if w]
        tree = _tree_reader(words, norm, win)
        for w in words:
            if any(_names_path(w, f, ancestor=False) for f in files):
                return True
            if any(_names_path(w, d, ancestor=tree) for d in dirs):
                return True
    return False


# ------------------------------------------------------------- Windows spellings (0.0.30 W5 F3.1)
def _is_windows() -> bool:
    return os.name == "nt"


def _win_profile() -> str:
    """The user's PROFILE folder (`C:\\Users\\x`, what `~`/`$HOME`/`%USERPROFILE%` mean) from the
    shell's known-folder API (FOLDERID_Profile), never from the environment."""
    return _win_known_folder("{5E6C858F-0E22-4760-9AFE-EA3317B67173}")


def _win_account() -> Tuple[str, str, str]:
    """(profile folder, roaming-app-data folder, the passphrase record) of THIS account."""
    return _win_profile(), _real_home(), passphrase_path()


def _win_account_kwargs() -> Dict[str, str]:
    profile, appdata, record = _win_account()
    return {"profile": profile, "appdata": appdata, "record": record}


_WIN_ENV = {"appdata": "appdata", "userprofile": "profile", "home": "profile", "homepath": "homepath",
            "homedrive": "homedrive", "xdg_config_home": "appdata", "systemdrive": "systemdrive"}


def _win_splitdrive(path: str) -> Tuple[str, str]:
    """(`C:`, the rest) for a path with a drive letter, ("", path) without — the same on every host
    (`os.path.splitdrive` drops drive forms on POSIX)."""
    m = re.match(r"^([A-Za-z]:)(.*)$", path, re.S)
    return (m.group(1), m.group(2)) if m else ("", path)


def _win_expand(text: str, profile: str, appdata: str) -> str:
    """Every home / environment spelling of the two folders, as the real path (the account's, never
    the process environment's: an agent can set both). cmd `%X%`, PowerShell `$env:X` / `${env:X}`,
    bash `$HOME` / `${HOME...}` / `~` / `~user` / `$USER`."""
    drive, tail = _win_splitdrive(profile)
    # `%SystemDrive%` is not knowable from the profile; empty leaves a drive-less rooted path, which
    # the matcher reads as any drive
    real = {"appdata": appdata, "profile": profile, "homepath": tail or profile, "homedrive": drive,
            "systemdrive": ""}

    def env(m: "re.Match[str]") -> str:
        key = _WIN_ENV.get(m.group(1).lower())
        return real[key] if key else m.group(0)
    t = re.sub(r"(['\"])\s*\+\s*(['\"])", "", text)
    t = re.sub(r"[\"']", "", t)
    t = re.sub(r"%(\w+)%", env, t)
    t = re.sub(r"\$\{env:(\w+)\}|\$env:(\w+)",
               lambda m: env(re.match(r"(.*)", m.group(1) or m.group(2))), t, flags=re.I)
    t = re.sub(r"\$\{XDG_CONFIG_HOME[^}]*\}|\$XDG_CONFIG_HOME\b", lambda _m: appdata, t)
    t = re.sub(r"\$\{HOME[^}]*\}|\$HOME\b", lambda _m: profile, t)
    t = _USER_RE.sub(lambda _m: re.split(r"[\\/]", profile.rstrip("\\/"))[-1], t)
    t = re.sub(r"(^|[\s=:(,;|&<>`])~[A-Za-z0-9._-]*(?=[\\/]|$|[\s;|&<>)`])",
               lambda m: m.group(1) + profile, t)
    return t


def _win_canon(text: str) -> str:
    r"""One spelling for a Windows path: POSIX-shaped, the drive as the first component, lower
    case. `C:\a\B`, `C:/a/b`, `/c/a/b`, `/cygdrive/c/a/b`, `/mnt/c/a/b`, the long form
    `\\?\C:\a\b` and the admin share `\\localhost\c$\a\b` all become `/c/a/b`."""
    t = re.sub(r"\\", "/", text.lower())               # case first: `\\LOCALHOST\C$`, `UNC`, `C:`
    t = re.sub(r"(?<![\w.$])//\?/unc/[^/\s]+/([a-z])\$(?=/|$)", r"/\1", t)    # `\\?\UNC\<any host>\c$`
    t = re.sub(r"(?<![\w.$])//[?.]/(?=[a-z]:)", "", t)                      # `\\?\C:`, `\\.\C:`
    t = re.sub(r"(?<![\w.$])//[^/\s]+/([a-z])\$(?=/|$)", r"/\1", t)       # `\\<any host>\c$`
    t = re.sub(r"(?<![a-z0-9_])([a-z]):(?=/|$)", r"/\1", t)
    t = re.sub(r"(?<![\w.-])/(?:cygdrive|mnt)/([a-z])(?=/|$)", r"/\1", t)
    return t


def windows_names_the_secret(text: str, *, profile: str, appdata: str, record: str) -> bool:
    """Does `text` reach the passphrase record in ANY Windows spelling? Expands the home and
    environment forms to the account's folders, folds separators, drive prefixes and case into one
    canonical path, and runs the SAME matcher the POSIX side uses (`_scan_normalised`). A pure
    function of the account's folders, so it is testable on every OS. Like its POSIX twin it is a
    text match: an 8.3 short name or a path built in a variable is not seen
    (`B-LANE0-TEXT-MATCH-LIMITS`); the passphrase's strength and scrypt's cost stand behind it."""
    if not text:
        return False
    norm = _win_canon(_win_strip_switches(_win_expand(text, profile, appdata)))
    file_c = _win_canon(record)
    # a rooted path with no drive (`\\Users\\x`) is on the profile's drive: match the record's
    # path with and without its drive component
    bare = re.sub(r"^/[a-z](?=/)", "", file_c)
    files = list(dict.fromkeys((file_c, bare)))
    dirs = list(dict.fromkeys((posixpath.dirname(file_c), posixpath.dirname(bare))))
    names = ["/" + PASSPHRASE_FILENAME.lower(), dirs[0]]
    return _scan_normalised(norm, files, dirs, names, win=True)


def _win_strip_switches(text: str) -> str:
    """Drop the `/x` single-letter switches of a native cmd.exe tool (`xcopy src dst /c`), which
    would otherwise read as the drive `/c` — an ancestor of the record. Only for those heads: for
    `rg salt /c` the word IS a drive."""
    parts = re.split(r"(\|\||&&|[;|&\n])", text)
    for i in range(0, len(parts), 2):
        m = re.match(r"\s*(\S+)", parts[i])
        if m and _win_head(m.group(1)) in _WIN_SWITCH_HEADS:
            parts[i] = _WIN_SWITCH_RE.sub("", parts[i])
    return "".join(parts)


def tool_acts(tool_name: str, tool_input: Any, command: str = "") -> List[str]:
    """The human acts a tool call would run: a shell tool's `command`, or the string fields of a
    host-terminal tool. `command` (test mode) is scanned as a Bash command. Raises ScanError."""
    acts: List[str] = []
    if command:
        acts += command_acts(command)
        if names_the_secret(command):
            acts.append("secret-read")
    if tool_name in SHELL_TOOLS and isinstance(tool_input, dict):
        c = tool_input.get("command")
        if isinstance(c, str) and c != command:
            acts += command_acts(c)
            if names_the_secret(c):
                acts.append("secret-read")
    elif is_host_tool(tool_name) and isinstance(tool_input, (dict, list)):
        for s in _strings(tool_input):
            if names_the_secret(s):
                acts.append("secret-read")
            for line in s.splitlines() or [s]:
                acts += command_acts(line)
    return acts


def refusal(acts: Sequence[str]) -> str:
    """The BLOCKED line for lane 0."""
    what = {"approve": "decide a proposal (`mokata approve`)",
            "gate-override": "override a gate", "test-run": "record a test run from the CLI",
            "config-trusted": "change a setting the gates or the test runner trust",
            "config-wizard": "run the config wizard",
            "mint": "mint a decision or a test result in code",
            "secret-read": "read your approval passphrase's record (its hash)"}.get(acts[0], acts[0])
    if acts[0] == "secret-read":
        return (f"BLOCKED [{GATE_HUMAN_ACT}] this command names your approval passphrase's record "
                f"(`{PASSPHRASE_FILENAME}` or its directory). No agent tool may read, copy, move or "
                f"change it: its hash is what an offline guess would start from.")
    return (f"BLOCKED [{GATE_HUMAN_ACT}] this would {what} — a human act. It needs the person's approval "
            f"passphrase, typed in their own terminal or in the review window, which an agent does not "
            f"have. Ask the person to run it; for a test result use the MCP tool "
            f"`baseline(tests=[\"<full id>\"])`, which runs the test and records what the runner "
            f"reports.")
