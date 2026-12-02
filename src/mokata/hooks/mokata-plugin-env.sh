# mokata plugin route — shared helpers for `mokata-hook-launch` and `mokata-launch` (0.0.26 L8).
#
# SOURCED (`. file`), never executed. Defines functions only. Like the shims that source it, it
# calls NO external binary: `dirname`, `cat`, `sed` live in /usr/bin, which a GUI-launched Claude
# Code's PATH may omit. Only shell builtins (`read`, `case`, `[`, `command -v`, parameter
# expansion, globbing) are used.
#
# The plugin route pins EVERYTHING to the plugin's own version (`plugin_runtime.py` has the why):
#   _mk_read_version   -> $_mk_version  : `__version__` of THIS checkout's src/mokata/__init__.py
#                                         (a guarded version field, equal to plugin.json's)
#   _mk_pinned_python  -> $_mk_py       : the interpreter of the pinned `uvx --from
#                                         "mokata[full]==$_mk_version"` environment, as recorded by
#                                         the plugin's MCP server in ${CLAUDE_PLUGIN_DATA}
#   _mk_find_uvx       -> $_mk_uvx      : `uvx`, on PATH or where the uv installers put it
#   _mk_py_ok CMD...   -> 0 when CMD is a Python at or above mokata's floor (3.12, PY-FLOOR-3.12,
#                         = `mokata.PYTHON_FLOOR` = pyproject's requires-python). An OLDER Python 3
#                         is remembered in $_mk_old ("3.10 (python3)") so the caller's last line can
#                         say WHY nothing ran, instead of "no Python found" on a box that has one.
#
# Callers must set $_src_dir (the checkout's `src/`) first.
#
# Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.

_mk_version=""
_mk_py=""
_mk_cr=$(printf '\r')          # printf is a builtin in every shell the hooks run under
_mk_uvx=""
_mk_old=""

_mk_py_ok() {
    # `$(...)` is a subshell, not an external binary; the version is printed BY the candidate.
    _mk_pv=$("$@" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null) || return 1
    case $_mk_pv in
        3.1[2-9]|3.[2-9][0-9]) return 0 ;;
        3.*) [ -n "$_mk_old" ] || _mk_old="$_mk_pv ($*)"; return 1 ;;
        *) return 1 ;;
    esac
}

# The tail every "nothing ran" line carries: the older Python it DID find, if any.
_mk_old_note() {
    if [ -n "$_mk_old" ]; then
        _mk_note=" — found Python $_mk_old, but mokata needs Python 3.12+"
    else
        _mk_note=""
    fi
}

_mk_read_version() {
    _mk_version=""
    [ -n "${_src_dir:-}" ] && [ -r "$_src_dir/mokata/__init__.py" ] || return 1
    while IFS= read -r _mk_l || [ -n "$_mk_l" ]; do
        case $_mk_l in
            __version__*)
                _mk_v=${_mk_l#*[\"\']}
                _mk_version=${_mk_v%%[\"\']*}
                break
                ;;
        esac
    done < "$_src_dir/mokata/__init__.py"
    [ -n "$_mk_version" ]
}

# ${CLAUDE_PLUGIN_DATA} is exported to hooks and MCP servers only. Run from the Bash tool (a slash
# command's launcher call) it is absent, so look where Claude Code keeps it:
# ${CLAUDE_CONFIG_DIR:-~/.claude}/plugins/data/mokata-<marketplace>/.
_mk_data_dir() {
    _mk_data=${CLAUDE_PLUGIN_DATA:-}
    [ -n "$_mk_data" ] && return 0
    _mk_base="${CLAUDE_CONFIG_DIR:-${HOME:-}/.claude}/plugins/data"
    for _mk_d in "$_mk_base"/mokata-*; do
        if [ -d "$_mk_d" ]; then
            _mk_data=$_mk_d
            return 0
        fi
    done
    return 1
}

_mk_pinned_python() {
    _mk_py=""
    [ -n "$_mk_version" ] || return 1
    _mk_data_dir || return 1
    _mk_rec="$_mk_data/runtime-$_mk_version.txt"
    [ -r "$_mk_rec" ] || return 1
    IFS= read -r _mk_py < "$_mk_rec" || [ -n "$_mk_py" ] || return 1
    # A record written with CRLF (Windows text mode, or an older mokata) ends in `\r`: drop it.
    _mk_py=${_mk_py%"$_mk_cr"}
    # uv may have pruned its cache since the record was written: a dead path is no runtime.
    [ -n "$_mk_py" ] && [ -x "$_mk_py" ]
}

# mokata's ONE user-cache rule (`mokata.pycache.user_cache_base`, 0.0.29 F) in builtins: is "$1" an
# ABSOLUTE path by this platform's own rule? POSIX: a leading `/` only. A drive with a root
# (`C:\x`, `C:/x`) or a UNC head (`\\srv\s`) only where the shell IS on Windows — Git Bash / MSYS /
# Cygwin, told by variables (`MSYSTEM`, `OSTYPE`), never by running a binary. Anything else is
# relative, and a relative cache base is ignored: taken as given it put the hooks' bytecode under
# whatever directory the hook ran in — the user's project (USER-CACHE-DIR-RELATIVE-XDG).
_mk_abs() {
    case $1 in
        /*) return 0 ;;
    esac
    _mk_win=""
    case ${MSYSTEM:-} in ?*) _mk_win=1 ;; esac
    case ${OSTYPE:-} in msys*|cygwin*) _mk_win=1 ;; esac
    [ -n "$_mk_win" ] || return 1
    case $1 in
        [A-Za-z]:[\\/]*) return 0 ;;
        [\\/][\\/][!\\/]*) return 0 ;;
    esac
    return 1
}

# BYTECODE (0.0.28 W5; one rule since 0.0.29 F). Claude Code exports PYTHONDONTWRITEBYTECODE=1 to
# every child, hooks included, and the pinned uv runtime is installed without .pyc: honouring it,
# every hook recompiled its ~60 modules. So the launched Python writes its bytecode into mokata's OWN
# per-user cache — `$XDG_CACHE_HOME` if absolute, else `$HOME/.cache` if absolute, then
# `mokata/pycache` — never beside the sources (a plugin checkout is not ours to dirty) and never
# under a relative path. No absolute base -> the variable stays and nothing is written. An
# unwritable cache costs the compile and nothing else: Python skips a write it cannot make.
_mk_bytecode_cache() {
    _mk_base=""
    if [ -n "${XDG_CACHE_HOME:-}" ] && _mk_abs "$XDG_CACHE_HOME"; then
        _mk_base=$XDG_CACHE_HOME
    elif [ -n "${HOME:-}" ] && _mk_abs "$HOME"; then
        _mk_base=$HOME/.cache
    fi
    if [ -n "$_mk_base" ]; then
        PYTHONPYCACHEPREFIX=$_mk_base/mokata/pycache
        export PYTHONPYCACHEPREFIX
        unset PYTHONDONTWRITEBYTECODE
    fi
}

_mk_find_uvx() {
    _mk_uvx=""
    if command -v uvx >/dev/null 2>&1; then
        _mk_uvx=$(command -v uvx)
        return 0
    fi
    _mk_dirs=${MOKATA_UV_DIRS-${HOME:-}/.local/bin:${HOME:-}/.cargo/bin:/opt/homebrew/bin:/usr/local/bin}
    _mk_oldifs=${IFS-}
    IFS=:
    for _mk_d in $_mk_dirs; do
        [ -n "$_mk_d" ] || continue
        for _mk_n in uvx uvx.exe; do
            if [ -x "$_mk_d/$_mk_n" ]; then
                IFS=$_mk_oldifs
                _mk_uvx="$_mk_d/$_mk_n"
                return 0
            fi
        done
    done
    IFS=$_mk_oldifs
    return 1
}

# ============================================================ 0.0.30 C — fail loud (ST-9, ST-10)
# The launcher's twins of `mokata_emit`'s doors, in BUILTINS only (rung 4 runs with no runtime at
# all). A test grades every literal here against `mokata_emit`: the subcommand allowlist, the
# cannot-scan mode table, and the message template.

# Where markers live: ${CLAUDE_PLUGIN_DATA} (Claude Code creates it for every plugin hook). No data
# dir → no marker: creating a directory would need `mkdir`, an external binary.
_mk_note_down() {      # $1 subcommand, $2 code — writes hooks-down.<sub> ONLY if absent
    _mk_down=${CLAUDE_PLUGIN_DATA:-}
    [ -n "$_mk_down" ] && [ -d "$_mk_down" ] || return 1
    case $1 in
        secret-guard|gate-guard|subagent-stop|stop-gate|dirty-track|run-bind|stop|session-end|pre-compact|session-start|user-prompt-submit|subagent-start) _mk_dsub=$1 ;;
        *) return 1 ;;
    esac
    case $2 in
        no-runtime|uv-failed) _mk_dcode=$2 ;;
        *) _mk_dcode=engine-error ;;
    esac
    _mk_dfile="$_mk_down/hooks-down.$_mk_dsub"
    [ -e "$_mk_dfile" ] && return 0
    ( set -C; printf '{"sub": "%s", "code": "%s", "class": ""}\n' "$_mk_dsub" "$_mk_dcode" > "$_mk_dfile" ) 2>/dev/null
    return 0
}

# The secret guard could not scan (`mokata_emit.render_cannot_scan`). The mode is taken ONLY from
# the text before the first "tool_input" (Claude Code writes `permission_mode` first; tool content
# could forge one later — §9 M7). Unknown mode → block. Exits 0 (ask) or 2 (block); never allows.
_mk_secret_verdict() { # $1 code
    _mk_line=""
    IFS= read -r _mk_line || :
    _mk_pre=${_mk_line%%\"tool_input\"*}
    _mk_mode=""
    for _mk_m in default acceptEdits plan auto dontAsk bypassPermissions; do
        case $_mk_pre in
            *"\"permission_mode\":\"$_mk_m\""*|*"\"permission_mode\": \"$_mk_m\""*) _mk_mode=$_mk_m; break ;;
        esac
    done
    _mk_tool="tool call"
    for _mk_t in Write Edit MultiEdit NotebookEdit Bash; do
        case $_mk_pre in
            *"\"tool_name\":\"$_mk_t\""*|*"\"tool_name\": \"$_mk_t\""*) _mk_tool=$_mk_t; break ;;
        esac
    done
    case $_mk_mode in
        default|auto|plan)
            _mk_msg="mokata could not scan this $_mk_tool for secrets ($1). Approve it only if you are sure it holds no secret. Fix: \`mokata doctor\`."
            printf '%s\n' "{\"hookSpecificOutput\": {\"hookEventName\": \"PreToolUse\", \"permissionDecision\": \"ask\", \"permissionDecisionReason\": \"$_mk_msg\"}}"
            exit 0 ;;
    esac
    [ -n "$_mk_mode" ] || _mk_mode=current
    printf '%s\n' "mokata could not scan this $_mk_tool for secrets ($1). It is blocked because the $_mk_mode permission mode cannot ask you: press Shift+Tab to the default mode to approve one unscanned write. Fix: \`mokata doctor\`." >&2
    exit 2
}

_mk_say() {            # $1 fixed text (no double quotes, no backslashes) — SessionStart, user AND model
    printf '%s\n' "{\"systemMessage\": \"$1\", \"hookSpecificOutput\": {\"hookEventName\": \"SessionStart\", \"additionalContext\": \"$1\"}}"
}

_mk_say_no_runtime() {
    _mk_say "mokata's hooks are not running: found neither a Python 3.12+ nor uv (no-runtime). Secret scanning and the run-state gates are off. Fix: install uv (https://docs.astral.sh/uv/getting-started/installation/) or Python 3.12+, then restart Claude Code."
}

_mk_say_installing() {
    _mk_say "mokata is installing (first run): secret scanning and gates start when /mcp shows mokata connected. If the mokata MCP server is disabled, run  uvx --python '>=3.12' --from 'mokata[full]==$_mk_version' mokata --version  once in a terminal."
}

# Rung 3's child (never `exec`): uv's own exit codes cannot block; mokata's own block (73) does.
_mk_uv_run() {
    MOKATA_LAUNCHED_VIA=uvx MOKATA_HOOK_SPENT_S=${_mk_spent:-0} "$_mk_uvx" --offline --python ">=3.12" --from "$_mk_from" python -m mokata_emit "$@"
    _mk_rc=$?
    case $_mk_rc in
        0) exit 0 ;;
        73) exit 2 ;;
        74) exit 1 ;;
    esac
    _mk_note_down "$1" uv-failed
    case $1 in
        secret-guard) _mk_secret_verdict uv-failed ;;
        session-start)
            _mk_say "mokata's session-start hook could not run through uv (uv-failed). Fix: run mokata doctor."
            exit 0 ;;
    esac
    echo "mokata: the $1 hook could not run through uv (uv-failed). Fix: run \`mokata doctor\`." >&2
    exit 1
}
