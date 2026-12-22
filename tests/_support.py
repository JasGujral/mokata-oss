"""Shared test support: put `src/` on the import path and build sample manifests."""

import os
import shutil
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

# --- STAGE 05: THE INTERPRETER REFUSES BEFORE IT COUNTS ----------------------------------------
# `NO-COMMAND-PROVISIONS-THE-INTERPRETER-THE-SUITE-NEEDS`. A full run on an unprovisioned
# interpreter returned 30 failures and 116 errors on a CORRECT tree, and the documented way to run
# the suite was that way. ⛔ An unprovisioned run must not be able to report a NUMBER at all — a
# skip reports `OK (skipped=146)`, which is a green with a footnote, and that is not the same fact
# (§7g). ⛔ `_provisioning` calls `os._exit` — `SystemExit` was tried first and `unittest`'s loader
# swallowed it into a `_FailedTest`, printing `Ran 1 test … FAILED (errors=1)`, i.e. a number, per
# module. See that module's docstring; the measurement is recorded there.
#
# ⚠ HERE AND NOT IN A `tests/__init__.py`, WHICH THE FIX SHAPE NAMED. Discovery runs with
# `-t tests`, so `tests/` is the top-level directory and not a package — a `tests/__init__.py`
# would not be imported at all, and the refusal would simply never fire. ⭐ EVERY test module in
# this tree imports `_support` to reach `src/`, which makes this the one import that is actually
# on every path. `test_a31_the_interpreter_and_the_path` grades that claim rather than trusting it.
#
# 🔴 `THE-PRECUT-PATH-MASKED-THE-RELEASE-PATH` (0.0.21 cut, 2026-10-05). `_provisioning` is this
# file's SIBLING, and the bare import below found it only because `tests/` happened to be on
# `sys.path` — true for the unit suite (`-t tests`) and for the precut (`PYTHONPATH=tests`), FALSE
# for `release.sh`'s integration leg (`discover -s tests/integration -t tests/integration`), which
# loads this file by PATH through `tests/integration/_support.py`. All 27 integration modules died
# at import on the release machine and on no other run. ⭐ Resolve the sibling relative to THIS
# FILE, not to whoever loaded it. APPENDED, not inserted at 0: `tests/` must never outrank the
# integration package's own same-named modules (`_support` above all) in that suite's lookup.
_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
if _TESTS_DIR not in sys.path:
    sys.path.append(_TESTS_DIR)
import _provisioning  # noqa: E402

_provisioning.refuse_unless_provisioned()


# --- 0.0.26 O15 `CRG-RESOLUTION-HERMETIC`: THE SUITE NEVER BORROWS THE DEVELOPER'S TOOLS ---------
# Measured on Jas's Mac at checkpoint 2: a core venv (`.[dev,ide]`, no code-review-graph) ran the
# unit suite at a real terminal while a `uv tool` mokata[full] had put a code-review-graph on PATH.
# Tests that meant "no external graph" got the uv tool's copy, printed `code-graph: DEGRADED`, a
# test FAILED, and the run sat silent. The product fix is `mokata.crg_resolve` (mokata's own env
# only); this is the suite's half, installed by the one import every module makes:
#
#   1. code-review-graph is OFF unless a test asks for it: `MOKATA_CRG=off` (inherited by every
#      subprocess a test starts), so a core venv and a full venv mean the SAME thing — the "5+
#      tests that wrongly assume CRG absent" in a full venv were this. A test that wants a graph
#      NAMES it: `MOKATA_CRG=<fake>`, `_crg_present` (stubbed at the wire), or `real_crg(tc)` (the
#      env's real one). `MOKATA_TEST_REAL_CRG=1` keeps the env's real one for a whole run (the
#      real-crg CI leg). And PATH is SCRUBBED of any `code-review-graph` that is not this
#      interpreter's own — the dir is replaced by a mirror of its other executables (dropped where
#      symlinks are refused, e.g. unprivileged Windows), so `git`, `rg`, `node` beside it resolve.
#   2. Every in-process spawn of a code-review-graph is CHECKED: it must be this environment's, a
#      fake under the temp dir, or the one the test named in `MOKATA_CRG`. Anything else raises
#      `HermeticViolation` — at the spawn, in the test that did it (`test_o15_*` sweeps the tree).
#   3. A WATCHDOG: any single test running past `MOKATA_TEST_WATCHDOG_S` (default 900 s) has every
#      thread's stack dumped to the real stderr (repeating), so a hang is never silent again.
import faulthandler as _faulthandler
import subprocess as _subprocess
import sysconfig as _sysconfig
import tempfile as _tempfile

HERMETIC_COMMANDS = ("code-review-graph",)


def _own_scripts_dirs():
    dirs = []
    for d in (_sysconfig.get_path("scripts"), os.path.dirname(sys.executable),
              os.path.join(sys.prefix, "Scripts" if os.name == "nt" else "bin")):
        if d and os.path.normcase(os.path.realpath(d)) not in dirs:
            dirs.append(os.path.normcase(os.path.realpath(d)))
    return dirs


def _mirror_without(d, names):
    """A temp dir of symlinks to every entry of `d` except `names`; None when symlinks fail."""
    from _fixture_root import FixtureInsideTheRepo, fixture_root
    mirror = _tempfile.mkdtemp(prefix="mokata-hermetic-path-")
    import atexit
    atexit.register(shutil.rmtree, mirror, True)
    try:
        # a PATH dir is not this repo's corpus; one that sits INSIDE the repo is dropped (as when
        # symlinks are refused), never listed (0.0.31 M0)
        for entry in os.listdir(fixture_root(d)):
            stem = os.path.splitext(entry)[0] if os.name == "nt" else entry
            if stem in names:
                continue
            os.symlink(os.path.join(d, entry), os.path.join(mirror, entry))
    except (OSError, FixtureInsideTheRepo):
        shutil.rmtree(mirror, ignore_errors=True)
        return None
    return mirror


def hermetic_path(path, own_dirs=None, names=HERMETIC_COMMANDS):
    """`path` with every dir that holds one of `names` OUTSIDE `own_dirs` replaced by a mirror
    without it (or dropped). Returns (new_path, [scrubbed dirs])."""
    own = own_dirs if own_dirs is not None else _own_scripts_dirs()
    out, scrubbed = [], []
    for d in (path or "").split(os.pathsep):
        if not d:
            continue
        hit = any(shutil.which(n, path=d) for n in names)
        if hit and os.path.normcase(os.path.realpath(d)) not in own:
            scrubbed.append(d)
            mirror = _mirror_without(d, names)
            if mirror:
                out.append(mirror)
            continue
        out.append(d)
    return os.pathsep.join(out), scrubbed


#: What the scrub removed at import (empty on a clean machine) — `test_o15_*` reads it.
os.environ["PATH"], HERMETIC_SCRUBBED = hermetic_path(os.environ.get("PATH", ""))
if os.environ.get("MOKATA_TEST_REAL_CRG") == "1":
    os.environ.pop("MOKATA_CRG", None)
else:
    os.environ["MOKATA_CRG"] = "off"

# --- 0.0.29 D1 `TESTS-INHERIT-HOST-GIT-CONFIG`: THE HOST'S GIT ENVIRONMENT NEVER REACHES A TEST ----
# The Claude desktop app exports `GIT_CONFIG_PARAMETERS` ('safe.bareRepository=explicit' ...) to
# every shell it opens; 37 tests that spread `os.environ` into a git child went red there and green
# in CI. The third member of the PATH / `MOKATA_CRG` family above: every `GIT_*` (the predicate is
# `mokata.git_safe.scrubbed_env`, through `_hermetic_git`) is DELETED from this process at import,
# so every child that spreads `os.environ` inherits a clean env. Not `GIT_TERMINAL_PROMPT=0` either:
# a test process holds no `GIT_*` it did not set itself. A test that wants a hostile git variable
# arranges it inside the test with `mock.patch.dict(os.environ, ...)` (p21, o12, p28 do), which
# restores to this scrubbed state. NAMES only are recorded — a value can carry a token.
import _hermetic_git  # noqa: E402

#: The host `GIT_*` names the scrub dropped at import (empty on a clean machine). Never values.
HERMETIC_GIT_SCRUBBED = _hermetic_git.host_git_names(os.environ)
for _name in HERMETIC_GIT_SCRUBBED:
    del os.environ[_name]

# --- 0.0.29 wave-1 bookend `SUITE-HANGS-ON-A-HOST-STDIN-THAT-NEVER-ENDS`: NO TEST READS THE HOST'S
# STDIN. The wave-1 suite hung nine hours in the app terminal: a test that calls a hook without a
# stdin double left a reader thread blocked on the terminal, and `mokata-mcp`'s fd-0 park (`dup2`
# onto fd 0) waits on macOS for that read. fd 0 is pointed at the null device here, so a stray read
# gets EOF at once and every child inherits the same. ⚠ AT THE DESCRIPTOR, NOT `sys.stdin`: the
# tty-prompt sweep decides "ambient stdin" by the identity of the `sys.stdin` object, and a test's
# own stdin double is still installed the way it always was.
def _null_fd0():
    try:
        null = os.open(os.devnull, os.O_RDONLY)
    except OSError:
        return False
    try:
        if null != 0:
            os.dup2(null, 0)
    except OSError:
        return False
    finally:
        if null != 0:
            os.close(null)
    return True


#: True once fd 0 is the null device in this process (and so in every child it spawns).
HERMETIC_STDIN = _null_fd0()

# --- 0.0.29 D9 (lane F `HOOK-PYCACHE-TESTS-WRITE-REAL-CACHE`): NO TEST WRITES THE REAL CACHE ------
# A test that runs a hook launcher compiled bytecode into the developer's real
# `$XDG_CACHE_HOME/mokata` (or `~/.cache/mokata`). Every test process gets a per-process temp
# `XDG_CACHE_HOME`, removed at exit. ⚠ Other tools resolve THEIR caches from the same variable (uv
# on POSIX, Hugging Face everywhere, Playwright's browsers and pip on Linux): each is pinned to the
# location it resolved to BEFORE the redirect (only when the user did not set it), so a browser,
# a model or a wheel the developer already has is found, not re-downloaded into a temp dir.
_USER_CACHE = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
if os.name != "nt":                                   # uv on Windows: %LOCALAPPDATA%, not XDG
    os.environ.setdefault("UV_CACHE_DIR", os.path.join(_USER_CACHE, "uv"))
os.environ.setdefault("HF_HOME", os.path.join(_USER_CACHE, "huggingface"))
if sys.platform.startswith("linux"):
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", os.path.join(_USER_CACHE, "ms-playwright"))
    os.environ.setdefault("PIP_CACHE_DIR", os.path.join(_USER_CACHE, "pip"))
#: The per-process cache every test (and every child it spawns) writes instead of the user's.
TEST_CACHE_HOME = _tempfile.mkdtemp(prefix="mokata-test-cache-")
import atexit as _atexit  # noqa: E402
_atexit.register(shutil.rmtree, TEST_CACHE_HOME, True)
os.environ["XDG_CACHE_HOME"] = TEST_CACHE_HOME

# --- 0.0.30 C (ST-9): NO TEST WRITES OR READS THE REAL `hooks-down.<sub>` MARKERS ------------------
# A marker's fallback home is the spool's base (`~/.mokata`). A test that drove a hook's failure
# path without isolating it left a REAL `~/.mokata/hooks-down.gate-guard` behind, and every later
# status line on that machine then said the gate guard was failing (`test_b_badge_session_scope`
# went red on the developer's machine only). The spool, and so the marker fallback, is per-process.
os.environ["MOKATA_HOOK_SPOOL"] = os.path.join(TEST_CACHE_HOME, "mokata-home", "hook-spool")
os.environ.pop("CLAUDE_PLUGIN_DATA", None)


def real_crg(testcase):
    """Opt THIS test into the environment's real code-review-graph resolution (MOKATA_CRG unset
    for its duration)."""
    from unittest import mock
    p = mock.patch.dict(os.environ)
    p.start()
    testcase.addCleanup(p.stop)
    os.environ.pop("MOKATA_CRG", None)


class HermeticViolation(AssertionError):
    """A test spawned a tool from outside its own environment without naming it."""


def _allowed_crg(exe):
    real = os.path.normcase(os.path.realpath(exe))
    if os.path.dirname(real) in _own_scripts_dirs():
        return True

    def _under(path, base):
        try:
            return os.path.commonpath([path, base]) == base
        except ValueError:                           # different drives (Windows)
            return False
    tmp = _tempfile.gettempdir()
    if _under(real, os.path.normcase(os.path.realpath(tmp))) or _under(
            os.path.normcase(os.path.abspath(exe)), os.path.normcase(os.path.abspath(tmp))):
        return True                                  # a fake the test built
    named = os.environ.get("MOKATA_CRG")
    return bool(named) and named.lower() not in ("off", "none", "0") and os.path.normcase(os.path.realpath(named)) == real


_REAL_POPEN_INIT = _subprocess.Popen.__init__


def _guarded_popen_init(self, args, *a, **kw):
    argv0 = args if isinstance(args, (str, bytes, os.PathLike)) else (args[0] if args else "")
    argv0 = os.fsdecode(argv0) if isinstance(argv0, (bytes, os.PathLike)) else argv0
    if not kw.get("shell") and isinstance(argv0, str):
        stem = os.path.basename(argv0)
        if os.name == "nt":
            stem = os.path.splitext(stem)[0]
        if stem in HERMETIC_COMMANDS:
            env = kw.get("env")
            exe = argv0 if os.path.dirname(argv0) else shutil.which(
                argv0, path=(env or os.environ).get("PATH"))
            if exe and not _allowed_crg(exe):
                raise HermeticViolation(
                    f"a test spawned {exe} — a {stem} from OUTSIDE this test environment that the "
                    f"test did not name. Name it (MOKATA_CRG / a temp-dir fake / `_crg_present`) "
                    f"or hide it (`hide_external_graphs`).")
    return _REAL_POPEN_INIT(self, args, *a, **kw)


_subprocess.Popen.__init__ = _guarded_popen_init

WATCHDOG_S = float(os.environ.get("MOKATA_TEST_WATCHDOG_S", "900") or 0)

# --- 0.0.30 W5 round 2 (M-3) `A-HANG-IS-A-61-MINUTE-JOB-CANCEL`: the watchdog above only DUMPS. A test
# that deadlocked (a Windows `close()` waiting on a reader that never returns) was dumped every 15
# minutes until the job's 61-minute ceiling cancelled it - a cancel names nothing, and the shard's
# modules were never seen green. The HARD bound ends the process: the test's id, its age and every
# thread's stack on the real stderr, then exit 1, so a hang is a named red after
# `MOKATA_TEST_HARD_BOUND_S` (default 1200 s - the slowest recorded MODULE is 528 s) and not a
# cancelled job. 0 turns it off. A daemon thread, not a signal: it must fire on Windows too.
HARD_BOUND_S = float(os.environ.get("MOKATA_TEST_HARD_BOUND_S", "1200") or 0)


import threading as _threading
_Timer = _threading.Timer       # captured now: a test that patches `threading.Timer` must not blind it


def _hard_bound_fired(test_id, seconds):
    stream = sys.__stderr__ or sys.stderr
    try:
        stream.write(f"\nHARD-BOUND: {test_id} ran longer than {seconds:g} s and was ended: a hang is a "
                     f"red, not a cancelled job. Every thread's stack follows.\n")
        stream.flush()
        _faulthandler.dump_traceback(file=stream, all_threads=True)
        stream.flush()
    finally:
        os._exit(1)


# --- 0.0.29 wave-1 bookend `TEST-LEAVES-THE-LIFELINE-ARMED`: the process lifeline (lane B,
# `quiet_spawn.enable_lifeline`) is process-global by design — `mokata-mcp` arms it once. A test
# that drives `server.main` in-process armed it for every test after it (`test_p24` then saw
# `pass_fds` it never asked for). A test that arms it and returns leaves it disarmed here.
def _lifeline_armed():
    q = sys.modules.get("mokata.quiet_spawn")
    return bool(q is not None and getattr(q, "_LIFELINE", None))


def _disarm_lifeline(test):
    q = sys.modules.get("mokata.quiet_spawn")
    fds = list(getattr(q, "_LIFELINE", None) or ()) if q is not None else []
    if not fds:
        return
    del q._LIFELINE[:]
    for fd in fds:
        try:
            os.close(fd)
        except OSError:
            pass


# The door's live-tree registry (`quiet_spawn._LIVE`, what Ctrl-C and the server's exit end) is
# process-global too: a test that spawns through a MOCKED `Popen` (p24's Windows-order rows) left
# Mock trees in it, and `test_b29` then ended three trees where it started one. Entries a test added
# and did not remove are forgotten after it — removed from the registry, never signalled.
def _live_trees():
    q = sys.modules.get("mokata.quiet_spawn")
    live = getattr(q, "_LIVE", None) if q is not None else None
    if live is None:
        return None
    with q._LIVE_LOCK:
        return set(live)


def _forget_trees_added_since(before):
    q = sys.modules.get("mokata.quiet_spawn")
    live = getattr(q, "_LIVE", None) if q is not None else None
    if live is None:
        return
    with q._LIVE_LOCK:
        for tree in list(live):
            if before is None or tree not in before:
                live.discard(tree)


def _install_watchdog():
    import unittest
    # ⚠ Installed even when both clocks are off: the wrapper also fails a test that tripped the corpus
    # net (`CORPUS_LATCH`, 0.0.31 M0), and that has no switch.
    if getattr(unittest.TestCase.run, "_mokata_watchdog", False):
        return
    real_run = unittest.TestCase.run

    def run(self, result=None):
        stream = sys.__stderr__
        armed = stream is not None and WATCHDOG_S > 0
        latched = len(CORPUS_LATCH)
        if armed:
            try:
                stream.write("")  # a closed stream cannot carry the dump
                _faulthandler.dump_traceback_later(WATCHDOG_S, repeat=True, file=stream)
            except (ValueError, OSError, AttributeError):
                armed = False
        lifeline_before = _lifeline_armed()
        live_before = _live_trees()
        hard = None
        if HARD_BOUND_S > 0:
            hard = _Timer(HARD_BOUND_S, _hard_bound_fired, (self.id(), HARD_BOUND_S))
            hard.daemon = True
            hard.start()
        try:
            out = real_run(self, result)
            if len(CORPUS_LATCH) > latched and result is not None:
                seen = CORPUS_LATCH[latched:]
                exc = CorpusOutsideTheDoor(
                    "this test enumerated the repo outside the door (the raise may have been "
                    "swallowed by the walker or the test):\n" + "\n".join(
                        "  %s  %s" % (w, what) for w, what in seen[:20]))
                result.addFailure(self, (CorpusOutsideTheDoor, exc, None))
            return out
        finally:
            if hard is not None:
                hard.cancel()
            if armed:
                _faulthandler.cancel_dump_traceback_later()
            if not lifeline_before:
                _disarm_lifeline(self)
            _forget_trees_added_since(live_before)
    run._mokata_watchdog = True
    unittest.TestCase.run = run


_install_watchdog()


# --- WINDOWS PORTABILITY: THE TWO THINGS A POSIX-ONLY AUTHOR GETS WRONG -------------------
# Both of these were found the expensive way — 19 of the 20 tests that reded on all three Windows
# legs of the 0.0.18 cut were one or the other of them, and NOT nineteen separate defects. They
# live here, together, because the repair has to be one place or the class comes straight back.
#
# ⚠ 1. `bash` IS NOT THE `bash` PATH NAMES. `subprocess.run(["bash", ...])` on Windows reaches
#    CreateProcess with a bare name, and CreateProcess searches **System32 BEFORE PATH**. On a
#    GitHub `windows-latest` runner `C:\Windows\System32\bash.exe` is the **WSL launcher**, so a
#    bare "bash" argv runs WSL — which has no distribution installed, prints
#    *"Windows Subsystem for Linux has no installed distributions."* in UTF-16, and exits 1.
#    Every assertion downstream then grades that message instead of the script.
#
#    `shutil.which` searches PATH in PATH's order and finds the Git Bash the runner actually
#    installs, which is why `tests/test_floor_provisioner.py` — the one file that already resolved
#    it this way — ran its script correctly on the same three legs that failed everywhere else.
#    That contrast is the evidence, and `BASH` below makes it the tree's single answer.
#
# ⚠ 2. `os.sep` LEAKS INTO TEXT THAT IS SPELLED WITH `/`. A repo-relative path built by
#    `os.path.join` / `os.path.relpath` is `mokata\deprecation.py` on Windows, and every
#    declaration it is compared against — a corpus key, an exemption table, the command a doc
#    tells a contributor to run — is spelled `mokata/deprecation.py` by a human. The comparison is
#    then false on exactly one platform, which is the platform nobody develops on.
#
#    A repo-relative path used as an IDENTITY is not a filesystem path: it is a name, and the name
#    is POSIX-spelled. `as_posix` / `posix_rel` are where that conversion happens, and
#    `mokata.repo_walk.posix_name` is the product-side twin (deliberately two: a test cannot import
#    product code to run a check ABOUT product code).
#
# ⚠ 3. A SHELL SUBPROCESS MUST SAY WHAT ITS STDIN IS — added in round 2, because fixing (1)
#    CAUSED it. While `bash` resolved to WSL every such call died in milliseconds having read
#    nothing; once it resolved to real Git Bash the subprocess actually ran, and on run
#    32094654167 the `windows · py3.12 · jsonschema=absent` unit step sat at 54m27s against ~25m
#    beside it. Pass `stdin=subprocess.DEVNULL`. `release.sh`'s `run_test_preflight` had the
#    precedent (`< /dev/null`) and the comment explaining it; nothing else in the tree did.
#
# ⚠ THE SWEEP THAT ENFORCES ALL THREE IS `tests/_windows_portability.py`, over a WALKED corpus.
#    The first version of it read `os.listdir(tests/)` and two named corpus builders, and two
#    cause-B sites reached the mirror through the gap. A guard's corpus is a claim.

#: The bash the *shell* would run, or None. Never pass a bare "bash" as argv[0] — see above.
BASH = shutil.which("bash")

#: The reason a bash-driven check did not run. An UN-RUN check, never a passing one (doc 85 §7g).
NO_BASH = ("no bash on PATH — this check drives a shell script and cannot be RUN here. That is an "
           "un-run check, not a passing one (doc 85 §7g).")


#: The plugin route's hook launcher — what `hooks.json` runs for every hook (`HOOK-RESOLVE`).
HOOK_LAUNCHER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "mokata",
                             "hooks", "mokata-hook-launch")


def plugin_route_hook(sub, *args, env, home):
    """`(argv, env)` for ONE hook run the way the plugin route runs it in production — the timed
    hook process of the budget tests (0.0.28 W5, verifier M1).

    Through the launcher, from its PINNED-runtime rung (the interpreter of the plugin's
    `uvx --from "mokata[full]==<v>"` environment, recorded in `CLAUDE_PLUGIN_DATA` by the MCP
    server): here `sys.executable`, with `PYTHONPATH` standing in for that environment's
    site-packages. And with `PYTHONDONTWRITEBYTECODE=1` SET, because Claude Code exports it to every
    child it spawns, hooks included. uv installs the pinned package without bytecode, so a hook
    that honoured the variable recompiled its ~60 modules on every call (63 ms of the prompt hook's
    190). Bytecode is the launcher's job (`mokata-hook-launch`): a budget that set up the bytecode
    itself graded the test's environment, not the product. Everything per-user lands under `home`:
    the runtime record and the launcher's cache (`XDG_CACHE_HOME`)."""
    import mokata
    data = os.path.join(home, "plugin-data")
    os.makedirs(data, exist_ok=True)
    with open(os.path.join(data, f"runtime-{mokata.__version__}.txt"), "w",
              encoding="utf-8") as fh:
        fh.write(sys.executable + "\n")
    out = {k: v for k, v in env.items() if k not in ("MOKATA_HOOK", "PYTHONPYCACHEPREFIX")}
    out.update(CLAUDE_PLUGIN_DATA=data, XDG_CACHE_HOME=os.path.join(home, "cache"),
               PYTHONDONTWRITEBYTECODE="1")
    return bash_argv(HOOK_LAUNCHER, sub, *args), out


def node_argv(js):
    """`[node, <file>]` running `js` — the page-logic tests' replacement for `node -e <js>`.
    Windows' CreateProcess caps a command line at 32,767 characters, and a feature module inlined
    into `-e` passes it (0.0.26 cut: WinError 206 on the windows legs). A file has no such cap."""
    fd, path = _tempfile.mkstemp(suffix=".js", prefix="mk-node-")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(js)
    import atexit
    atexit.register(lambda: os.path.exists(path) and os.remove(path))
    return [shutil.which("node"), path]


def bash_argv(*args):
    """argv for running bash, resolved through PATH rather than left to CreateProcess.

    Raises rather than falling back to a bare "bash": a fallback would silently restore the exact
    defect this exists for, on the one platform where it is invisible to the author."""
    if not BASH:
        raise RuntimeError(NO_BASH)
    return [BASH, *[str(a) for a in args]]


def as_posix(path, *, sep=os.sep):
    """A path spelled the way the repo spells it — `/`, on every platform.

    `sep` is a parameter so the Windows branch is DRIVEN on a POSIX host rather than being a line
    that only ever executes where nobody is looking (§7i)."""
    return path.replace(sep, "/") if sep != "/" else path


def posix_rel(path, start):
    """`os.path.relpath`, spelled as a repo-relative NAME rather than as a filesystem path."""
    return as_posix(os.path.relpath(path, start))


# --- SI.3 (0.0.13): driving a human-gated MCP write from a test --------------------------
# `approve=True` is no longer consent — it is a parameter the MODEL types, and SI.3 demoted it to
# nothing (see `mokata/approval.py`). A durable MCP write now needs an approval a HUMAN minted
# out-of-band with `mokata approve <id>`, in a process the model is not driving.
#
# A test is not a model, so a test IS allowed to play the human — but it must play the human
# HONESTLY: propose, mint the approval through the real `approval.approve` path (the same code the
# CLI runs), then redeem it by id. That is what this helper does, and it is the ONLY way a test
# should commit through an MCP write tool. A test that just passes `approve=True` and expects a
# commit is asserting the bug SI.3 fixed.

def mcp_commit(tool, **kwargs):
    """Drive an MCP write tool through the FULL human round-trip and return the committed result.

    propose -> the human approves out-of-band -> the model redeems the approval by id.

    Any non-proposal outcome (error / noop / conflict / unchanged / unavailable / a secret hard
    block on the propose scan) is returned as-is: there is nothing for a human to approve, and the
    caller's assertions about that outcome still hold."""
    from mokata import approval
    from mokata.govern.ledger import AuditLedger

    # R2 (0.0.26) — every spec carries its task plan. A spec_emit / spec_amend fixture that is
    # about something else gets the smallest honest one (`_plan.planned`); one that sends its own
    # `tasks` is untouched.
    if getattr(tool, "__name__", "") in ("spec_emit", "spec_amend"):
        from _plan import planned
        kwargs = planned(kwargs)
    proposed = tool(**kwargs)
    if not isinstance(proposed, dict):
        return proposed
    pid = proposed.get("proposal_id")
    if not pid:
        return proposed                     # nothing was staged — no approval to mint

    root = kwargs.get("path", ".")
    ledger = AuditLedger.from_mokata_dir(os.path.join(root, ".mokata"))
    approval.approve(root, pid, actor="test-human", ledger=ledger)   # <-- the out-of-band human act
    return tool(**dict(kwargs, proposal_id=pid))


# --- B4 (0.0.12): the sandbox-disk-artifact guard --------------------------------------
# A handful of tests build a REAL file-backed SQLite DB (the memory floor). On a native
# filesystem — CI runners and any normal dev machine — that works and those tests RUN + PASS.
# The mokata build sandbox uses an overlay FS that raises `sqlite3.OperationalError: disk I/O
# error` when SQLite opens the on-disk DB (doc 60 / doc 02 0.0.11 caveat): a broken-disk
# artifact unrelated to the code under test. `sqlite_disk_ok()` detects that case PRECISELY by
# doing the same create-table + write a file-backed SQLiteBackend does, so a guarded test skips
# EXACTLY (and only) where the on-disk artifact genuinely can't exist — never an always-skip,
# never a silent skip on an unrelated error. Probed once per process, then cached.
#
# B4-FU (0.0.12): the probe MUST exercise the SAME on-disk location `SQLiteBackend` writes to.
# The guarded playbook tests build the backend via `run_playbook(make_surface())` with `root="."`,
# so `select_memory_backend` puts the real DB at `<cwd>/.mokata/temp_local/memory/memory.db`.
# The original probe used a SYSTEM temp dir (e.g. /tmp) — but a split-disk sandbox can back /tmp
# SQLite fine while THAT repo-dir location raises `disk I/O error`. Probing /tmp therefore reported
# "disk ok", the 2 tests RAN and ERRORED (and the B4 meta-test FAILed). Probing the repo `.mokata`
# location makes the guard reflect the disk the backend actually uses, so those tests skip cleanly.
_SQLITE_DISK_OK = None

# The OperationalError messages that mean "this filesystem can't back an on-disk SQLite DB"
# (the sandbox artifact) — kept narrow so an UNRELATED OperationalError never triggers a skip.
_DISK_BROKEN_MARKERS = ("disk i/o error", "unable to open database")


def _sqlite_probe_dir():
    """The on-disk directory the probe exercises: the tests' own scratch (0.0.31 X1, L5). The guarded
    tests now run their SQLite backends under a temp root too, never the checkout's `.mokata/` (the
    store door refuses that), so the scratch is the disk they use."""
    return os.path.join(TEST_CACHE_HOME, "sqlite-probe")


def _probe_sqlite_disk():
    """Create + write a throwaway file-backed SQLite DB AT THE SAME on-disk location `SQLiteBackend`
    uses (`_sqlite_probe_dir()` — the repo `.mokata` dir, not /tmp). Return False ONLY when SQLite
    reports the broken-disk artifact there; True otherwise (default to RUNNING the test — an
    unrelated failure must surface as a real failure, not a silent skip)."""
    base = _sqlite_probe_dir()
    try:
        os.makedirs(base, exist_ok=True)
    except OSError:
        # Couldn't even stage the probe dir on this disk. Degrade clean: treat it as its own
        # decision (not a crash) and DEFAULT TO RUN — a dir-create failure is not the precise
        # broken-disk SQLite marker, so it must never masquerade as a clean skip.
        return True
    # A per-process unique name so a concurrent real backend under the same dir can't collide.
    probe_path = os.path.join(base, ".sqlite_disk_probe.%d.db" % os.getpid())
    try:
        conn = sqlite3.connect(probe_path)
        try:
            conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
            conn.execute("INSERT INTO t (v) VALUES (?)", ("x",))
            conn.commit()
            conn.execute("SELECT v FROM t").fetchall()
        finally:
            conn.close()
        return True
    except sqlite3.OperationalError as exc:
        if any(m in str(exc).lower() for m in _DISK_BROKEN_MARKERS):
            return False        # the sandbox broken-disk case → skip cleanly, never error
        return True             # an unrelated OperationalError → let the real test run
    except Exception:           # pragma: no cover - any other error is a real test concern
        return True
    finally:
        # Leave no artifact behind. A committed DB in rollback-journal mode has no side files once
        # the connection is closed; removing the main file is enough (ignore if never created).
        try:
            os.remove(probe_path)
        except OSError:
            pass


def sqlite_disk_ok():
    """True when this filesystem can back a real on-disk SQLite DB (CI + normal dev); False ONLY
    on the sandbox's broken-disk artifact. Cached after the first probe."""
    global _SQLITE_DISK_OK
    if _SQLITE_DISK_OK is None:
        _SQLITE_DISK_OK = _probe_sqlite_disk()
    return _SQLITE_DISK_OK


# --- The repo walk: a nested checkout is NOT this repo's source -------------------------
# A repo-wide sweep that walks the checkout root will happily descend into a SECOND checkout
# placed inside it and count its files as mokata's own. That is not hypothetical: a git
# worktree at `.claude/worktrees/…`, created by Claude Code for a parallel session, duplicated
# every action-pin file and turned `test_pin_drift_all_pins_guarded` red at a clean HEAD.
#
# The rule itself lives in `mokata.repo_walk` — ONE definition, because the product walkers
# (the knowledge index, both graph floors, the anchor scan, the AC mapper, `detect`) need the
# same boundary and a second copy here is the name-drift shape this repo has already paid for.
# It is keyed on STRUCTURE, not on a name: a directory carrying a `.git` entry is the root of a
# different checkout, `.git` as a DIRECTORY (clone, submodule) or as a FILE (the `gitdir:`
# pointer `git worktree add` writes).
from mokata.repo_walk import is_checkout_boundary  # noqa: E402  (after the sys.path fix above)


class NotACheckout(Exception):
    """`iter_tracked_files` was pointed at a directory git does not track.

    Raised rather than degraded to a walk ON PURPOSE. A silent fallback from "ask the index"
    to "walk the disk" is the exact false green this stage exists to remove: the caller would
    keep getting an answer, the answer would quietly change corpus, and nothing would go red.
    A sweep that cannot reach the index has not performed its check and must say so."""


def iter_tracked_files(root, skip_dirs=()):
    """Yield `(rel_posix_path, abs_path)` for every file GIT TRACKS under `root`.

    For a FIXTURE repo a test built (any root git can answer for). The repo's own tree is read
    through the door, `iter_files`, which answers from the same index and is cached and guarded.

    Three properties, none of them maintained by hand:

    * **Untracked and gitignored files are absent BY CONSTRUCTION**, not by a pruner. This
      repo's walk-based sweeps carry a `.mokata` entry, an `__pycache__` entry, an
      `.egg-info` suffix test — each added by an author who was bitten once. The index needs
      none of them: measured 2026-08-12, a disk walk of the repo yielded 33,861 paths of
      which 32,757 were untracked, and this function yields the 1,104 that are.
    * **A nested checkout is excluded FOR FREE.** `git ls-files` never reports another
      checkout's files, so the boundary `is_checkout_boundary` maintains structurally is a
      property of the index rather than a rule. That is why the row calls this the principled
      fix and not merely a faster one.
    * **A linked worktree works**, because git resolves the `gitdir:` pointer itself. Verified
      against a real `git worktree add`, not assumed — `SYNC-PUBLIC-GIT-EXCLUDE-IS-DIRECTORY-
      ONLY` (doc 84) is this repo's standing reminder that naive `.git` handling breaks there.

    Deleted-but-still-tracked paths are dropped: the index lists them, the disk does not have
    them, and every caller here is about to open what it is handed.
    """
    import subprocess

    root = os.path.abspath(root)
    try:
        proc = subprocess.run(
            ["git", "-C", root, "ls-files", "-z", "--cached", "--exclude-standard"],
            capture_output=True,
        )
    except OSError as exc:                        # no git binary at all
        raise NotACheckout("cannot run git at %s: %s" % (root, exc))
    if proc.returncode != 0:
        raise NotACheckout(
            "not a git checkout: %s (git ls-files exit %d: %s)"
            % (root, proc.returncode, proc.stderr.decode("utf-8", "replace").strip())
        )

    skip = set(skip_dirs)
    for rel in sorted(proc.stdout.decode("utf-8", "surrogateescape").split("\0")):
        if not rel:
            continue
        parts = rel.split("/")
        # Same two-form match as the walker: a bare directory name anywhere in the path, or a
        # repo-relative directory prefix.
        if any(p in skip for p in parts[:-1]):
            continue
        if any("/".join(parts[:i]) in skip for i in range(1, len(parts))):
            continue
        ab = os.path.join(root, *parts)
        if not os.path.isfile(ab):
            continue                              # tracked but deleted from the worktree
        yield (rel, ab)


# =================================================================================================
# 0.0.31 M0 `CORPUS-WALKS-READ-UNTRACKED` — ONE DOOR, TWO CORPORA, TWO NETS
# =================================================================================================
# A test that reads this repo's own tree reads one of two DECLARED corpora, and the declaration is
# the argument, not a comment:
#
#     TRACKED   what git tracks        `git ls-files --cached --exclude-standard`
#     SHIPS     what the mirror gets   `git ls-files --cached --others --exclude-per-directory=.gitignore`
#                                      minus nested checkouts (git's `dir/` entries) minus the rsync
#                                      filter rules of `scripts/sync-public.sh`, in order
#
# SHIPS is derived from the real sync, not assumed equal to the disk: rsync copies the working tree
# under its `--exclude` list, the mirror carries `.gitignore`, and its `git add -A` therefore keeps
# an untracked, not-ignored file and drops an ignored one. `--exclude-per-directory=.gitignore` (not
# `--exclude-standard`) because the mirror carries the `.gitignore` files and nothing else: this
# machine's `.git/info/exclude` and global excludes file are not the mirror's.
#
# A stray file, a gitignored file or a parked worktree under `.claude/worktrees/` can no longer move
# a verdict: none of them is in either corpus. Any OTHER enumeration of a path inside the repo, from
# test code, is red at runtime (the audit hook below) and in source (`_corpus_sweep`).
from _fixture_root import FixtureInsideTheRepo, fixture_root, inside_repo  # noqa: E402,F401

TRACKED = "tracked"
SHIPS = "ships"
CORPORA = (TRACKED, SHIPS)

#: This checkout's root (realpath). Every containment test compares normcase'd realpaths.
REPO = os.path.realpath(os.path.dirname(_TESTS_DIR))
_REPO_KEY = os.path.normcase(REPO)

#: Captured at import, like `_Timer`: a test that patches `subprocess.Popen` or `subprocess.run`
#: must not be able to feed the door a mock's answer (and poison every later test's corpus).
_REAL_POPEN = _subprocess.Popen

_CORPUS_CACHE = {}
_SNAPSHOTS = {}


class CorpusOutsideTheDoor(Exception):
    """Test code enumerated a path inside this repo without going through `iter_files`."""


def _door_git(repo, *args):
    """(rc, stdout bytes, stderr bytes) for `git -C repo *args`, with every `GIT_*` removed from the
    child's env (a pre-commit run's GIT_INDEX_FILE must not pick the index the door reads)."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    try:
        proc = _REAL_POPEN(["git", "-C", repo, *args], stdin=_subprocess.DEVNULL,
                           stdout=_subprocess.PIPE, stderr=_subprocess.PIPE, env=env)
    except OSError as exc:
        raise NotACheckout("cannot run git at %s: %s" % (repo, exc))
    out, err = proc.communicate()
    return proc.returncode, out, err


def _ship_rules(repo):
    """Compiled rsync rules for SHIPS. This checkout: the dev tree's script, [] on the public mirror
    (it IS the shipped tree; the script is absent by design), a refusal on an incoherent tree. A
    fixture repo a test planted: its own `scripts/sync-public.sh` when it has one, else no rules."""
    import _internal_subject
    import _mirror_bookkeeping as mb
    if os.path.normcase(os.path.realpath(repo)) != _REPO_KEY:
        script = mb.read_script(repo)
        return mb.compile_rules(mb.exclude_rules(script) or []) if script is not None else []
    state = _internal_subject.tree_state(repo).kind
    if state == _internal_subject.TREE_MIRROR:
        return []                       # the mirror IS the shipped tree; its script is absent by design
    if state != _internal_subject.TREE_DEV:
        raise NotACheckout("%s is neither the dev tree nor the mirror (%s): SHIPS is undefined"
                           % (repo, state))
    rules = mb.exclude_rules(mb.read_script(repo) or "")
    if not rules:
        raise NotACheckout("%s: the rsync rules of scripts/sync-public.sh could not be read" % repo)
    return mb.compile_rules(rules)


def _corpus_rels(repo, corpus):
    """Sorted repo-relative POSIX paths of `corpus` in checkout `repo`. Cached only for this
    checkout's own root (a fixture repo a test is still changing is never cached), and only an
    rc-0 answer is ever stored."""
    key = (os.path.normcase(os.path.realpath(repo)), corpus)
    cacheable = key[0] == _REPO_KEY
    if cacheable and key in _CORPUS_CACHE:
        return _CORPUS_CACHE[key]
    rc, top, err = _door_git(repo, "rev-parse", "--show-toplevel")
    if rc != 0:
        raise NotACheckout("not a git checkout: %s (rev-parse exit %d: %s)"
                           % (repo, rc, err.decode("utf-8", "replace").strip()))
    top = os.path.normcase(os.path.realpath(top.decode("utf-8", "surrogateescape").strip()))
    if top != key[0]:
        raise NotACheckout("%s is not the root of its own checkout (git answers for %s): never a walk"
                           % (repo, top))
    if corpus == TRACKED:
        args = ("ls-files", "-z", "--cached", "--exclude-standard")
    elif corpus == SHIPS:
        args = ("ls-files", "-z", "--cached", "--others", "--exclude-per-directory=.gitignore")
    else:
        raise ValueError("corpus must be one of %r, not %r" % (CORPORA, corpus))
    rc, out, err = _door_git(repo, *args)
    if rc != 0:
        raise NotACheckout("git ls-files failed at %s (exit %d: %s)"
                           % (repo, rc, err.decode("utf-8", "replace").strip()))
    rels = sorted(set(r for r in out.decode("utf-8", "surrogateescape").split("\0")
                      if r and not r.endswith("/")))          # `dir/` = a nested checkout
    if corpus == SHIPS:
        import _mirror_bookkeeping as mb
        compiled = _ship_rules(repo)
        rels = [r for r in rels if not mb.rsync_excluded(r, compiled)]
    rels = tuple(rels)
    if cacheable:
        _CORPUS_CACHE[key] = rels
    return rels


def _skipped(parts, skip):
    if any(p in skip for p in parts[:-1]):
        return True
    return any("/".join(parts[:i]) in skip for i in range(1, len(parts)))


def _walk_fixture(root, skip):
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = posix_rel(dirpath, root)
        rel_dir = "" if rel_dir == "." else rel_dir
        dirnames[:] = sorted(
            d for d in dirnames
            if d != ".git" and d not in skip and f"{rel_dir}/{d}".lstrip("/") not in skip
            and not is_checkout_boundary(os.path.join(dirpath, d)))
        for name in sorted(filenames):
            yield (f"{rel_dir}/{name}".lstrip("/"), os.path.join(dirpath, name))


def iter_files(root, corpus=TRACKED, skip_dirs=(), repo=None):
    """THE DOOR. Yield `(rel_posix, abs_path)` for every file of `corpus` under `root`.

    `root` inside `repo` (default: this checkout): answered from git, never from the disk; `rel` is
    relative to `root`. `root` outside it: a fixture a test built, walked with nested checkouts
    pruned. `skip_dirs` entries match a bare directory name anywhere or a `root`-relative prefix.
    Tracked-but-deleted files are dropped (every caller is about to open what it is handed)."""
    if corpus not in CORPORA:
        raise ValueError("corpus must be one of %r, not %r" % (CORPORA, corpus))
    skip = set(skip_dirs)
    repo = REPO if repo is None else repo
    repo_key = os.path.normcase(os.path.realpath(repo))
    if not inside_repo(root, repo_key):
        yield from _walk_fixture(fixture_root(root) if repo_key == _REPO_KEY else root, skip)
        return
    rels = _corpus_rels(repo, corpus)
    sub = posix_rel(os.path.realpath(root), os.path.realpath(repo))
    prefix = "" if sub == "." else sub + "/"
    for rel in rels:
        if prefix and not rel.startswith(prefix):
            continue
        own = rel[len(prefix):]
        parts = own.split("/")
        if skip and _skipped(parts, skip):
            continue
        ab = os.path.join(root, *parts)
        if os.path.isfile(ab):
            yield (own, ab)


def files(root, pattern="*", corpus=TRACKED, recursive=True, repo=None):
    """Sorted `pathlib.Path`s of the corpus files under `root` whose NAME matches `pattern`
    (`fnmatch`, case-sensitive): `rglob(pattern)` when `recursive`, `glob(pattern)` when not. The
    door's form for a `glob`/`rglob` over the repo."""
    import fnmatch
    import pathlib
    out = []
    for rel, ab in iter_files(root, corpus, repo=repo):
        if not recursive and "/" in rel:
            continue
        if fnmatch.fnmatchcase(rel.rsplit("/", 1)[-1], pattern):
            out.append(pathlib.Path(ab))
    return sorted(out)


def listdir(root, corpus=TRACKED, repo=None):
    """Sorted names of `root`'s immediate children that hold corpus files (a directory appears when
    any corpus file is under it). The door's form for an `os.listdir` over the repo: an untracked or
    ignored entry, or a nested checkout, is not a child here."""
    return sorted({rel.split("/", 1)[0] for rel, _ab in iter_files(root, corpus, repo=repo)})


def corpus_snapshot(corpus=TRACKED):
    """A per-process temp COPY of this checkout's `corpus`, for anything that needs a directory
    (a subprocess tool, a `scripts/` helper run on "the repo", `copytree`, `pip wheel`). Built
    once per process per corpus and removed at exit; callers must not write into it."""
    if corpus in _SNAPSHOTS and os.path.isdir(_SNAPSHOTS[corpus]):
        return _SNAPSHOTS[corpus]
    dest = _tempfile.mkdtemp(prefix="mokata-corpus-%s-" % corpus)
    _atexit.register(shutil.rmtree, dest, True)
    for rel, ab in iter_files(REPO, corpus):
        target = os.path.join(dest, *rel.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copy2(ab, target, follow_symlinks=False)
    _SNAPSHOTS[corpus] = dest
    return dest


# --- the runtime net: an audit hook, the allowlist is "inside the repo, only through the door" ---
# Every enumeration shape (os.walk, os.fwalk, Path.iterdir/rglob/walk, glob, shutil.copytree, any
# alias, a `scripts/` helper, a computed argv) fires `os.scandir`/`os.listdir`/`os.fwalk` or a spawn
# event with its path. The hook polices those only; every other event returns on its first
# comparison (D17). It reds when ALL hold:
#   * the path is inside this repo and not under a root a `tempfile.mkdtemp` created there;
#   * the innermost frame of the repo's OWN code (tests/, scripts/, src/) is in tests/ or scripts/
#     (a src/ frame is the product's walker contract, `mokata.repo_walk`, graded elsewhere);
#   * that frame is not one of the door's code objects (identity, never a name);
#   * the frames INNER to it (between the event and the repo frame) do not pass through the import
#     system, `shutil.rmtree` or `unittest.loader` (the runner's own enumeration).
# A raise inside a stdlib walker can be swallowed (`os.walk` eats OSError, a test may catch
# Exception), so every violation is also LATCHED and the test that caused it is failed by the run
# wrapper below. There is no switch that turns this off.
_POLICED = frozenset({"os.listdir", "os.scandir", "os.fwalk", "subprocess.Popen", "os.system",
                      "os.posix_spawn", "os.exec", "os.spawn", "tempfile.mkdtemp"})
_TREE_TOOLS = frozenset({"rg", "ag", "find", "tree", "du", "tar", "rsync"})
_RECURSIVE_WITH_FLAG = frozenset({"grep", "egrep", "fgrep", "ls"})
_SHELLS = frozenset({"sh", "bash", "zsh", "dash", "cmd"})

#: Violations seen in this process: (where, what). Never cleared; the run wrapper fails the test
#: during which one was added.
CORPUS_LATCH = []
_REPO_PREFIXES = tuple(sorted({_REPO_KEY, os.path.normcase(os.path.abspath(os.path.dirname(_TESTS_DIR)))}))
#: The policed code: tests/ and scripts/. Any OTHER file inside the repo (src/, bench/, a repo-local
#: venv) is product or third-party code with its own walker contract (`mokata.repo_walk`), not this net's.
_CODE_DIRS = tuple((os.path.join(r, d, ""), d) for r in _REPO_PREFIXES for d in ("tests", "scripts"))
#: Each repo prefix spelled as a directory (`os.path.join(r, "")` appends the native separator), so a
#: containment test is one `startswith` and a sibling `<repo>-scratch` stays outside.
_REPO_DIRS = tuple(os.path.join(r, "") for r in _REPO_PREFIXES)
_MKDTEMP_ROOTS = []
_CODE_KIND = {}
_DOOR_CODES = set()


def _in_repo(p):
    return p in _REPO_PREFIXES or p.startswith(_REPO_DIRS)


def _norm_event_path(path):
    """An event's path argument as a normcase'd absolute path, or None (an fd, or unreadable)."""
    if path is None:
        path = "."
    elif isinstance(path, int):
        return None
    try:
        path = os.fsdecode(os.fspath(path))
    except TypeError:
        return None
    return os.path.normcase(os.path.abspath(path))


def _under_mkdtemp(p):
    for root in _MKDTEMP_ROOTS:
        if p == root or p.startswith(os.path.join(root, "")):
            return True
    return False


def _kind_of(code):
    key = (code.co_filename, code.co_name, code.co_firstlineno)       # codes from two files can compare equal
    kind = _CODE_KIND.get(key)
    if kind is None:
        f = os.path.normcase(os.path.abspath(code.co_filename)) if code.co_filename[:1] != "<" else code.co_filename
        kind = "other"
        for prefix, name in _CODE_DIRS:
            if f.startswith(prefix):
                kind = name
                break
        else:
            if f[:1] != "<" and _in_repo(f):
                kind = "src"
            elif f.startswith("<frozen importlib") or f.startswith(_IMPORTLIB_DIR):
                kind = "exempt"
            elif f == _UNITTEST_LOADER or (f == _SHUTIL_FILE and "rmtree" in code.co_name):
                kind = "exempt"
        if code in _DOOR_CODES:
            kind = "door"
        elif code is _guarded_popen_init.__code__:
            kind = "other"                    # the hermetic spawn guard: look past it to its caller
        _CODE_KIND[key] = kind
    return kind


def _offending_frame():
    """The innermost tests/ or scripts/ frame that makes this event a violation, or None.

    A scripts/ frame offends only when test code reached it in-process (a tests/ frame further out): a
    scripts/ program that imports `_support` and runs standalone (`check-tracker-tables.py` from
    `release.sh`, or as a test's child process) is not a test, and its child-process walk is the bounded
    `CORPUS-CHILD-PROCESS-WALKS` residue, not this net's business.
    """
    f = sys._getframe(2)
    while f is not None:
        kind = _kind_of(f.f_code)
        if kind == "exempt":
            return None
        if kind == "tests":
            return f
        if kind == "scripts":
            outer = f.f_back
            while outer is not None:
                if _kind_of(outer.f_code) == "tests":
                    return f
                outer = outer.f_back
            return None
        if kind in ("src", "door"):
            return None
        f = f.f_back
    return None


def _tree_tool_argv(argv):
    """True when `argv` runs a recursive tree enumeration."""
    if not argv:
        return False
    tool = os.path.basename(str(argv[0])).lower()
    if tool.endswith(".exe"):
        tool = tool[:-4]
    rest = [str(a) for a in argv[1:]]
    if tool in _TREE_TOOLS:
        return True
    if tool in _RECURSIVE_WITH_FLAG:
        return any(a in ("--recursive", "--dereference-recursive")
                   or (a[:1] == "-" and a[1:2] != "-" and ("r" in a[1:] or "R" in a[1:])) for a in rest)
    if tool == "git":
        words = [a for a in rest if not a.startswith("-")]
        sub = words[0] if words else ""
        if "-C" in rest:
            i = rest.index("-C")
            words = [a for a in rest[i + 2:] if not a.startswith("-")]
            sub = words[0] if words else ""
        if sub == "grep":
            return True
        if sub == "ls-files":
            return any(a == "--others" or (a[:1] == "-" and a[1:2] != "-" and "o" in a[1:]) for a in rest)
    return False


def _segments(argv):
    """Each simple command a spawn runs: a `sh -c` string is split by shlex on `|`, `;`, `&&`."""
    if not argv:
        return []
    tool = str(argv[0]).replace("\\", "/").rsplit("/", 1)[-1].lower().replace(".exe", "")
    on_cmd = tool == "cmd" and len(argv) >= 3 and str(argv[-2]).lower() == "/c"
    if on_cmd or (tool in _SHELLS and len(argv) >= 3 and argv[1] in ("-c", "/c")):
        import shlex
        try:                                              # under cmd a backslash is a separator, not an escape
            words = (sys.modules["_child_census"].windows_argv(str(argv[-1])) if on_cmd
                     else shlex.split(str(argv[2]), posix=True))
        except ValueError:
            words = str(argv[2]).split()
        segs, cur = [], []
        for w in words:
            if w in ("|", ";", "&&", "||"):
                segs.append(cur)
                cur = []
            else:
                cur.append(w)
        segs.append(cur)
        return [s for s in segs if s]
    return [list(argv)]


def _spawn_hits_repo(argv, cwd):
    """True when a tree-tool spawn would enumerate inside the repo: an explicit path operand that
    resolves inside it, or (no path operand at all) a cwd inside it."""
    base = _norm_event_path(cwd)
    if base is None:
        return False
    for seg in _segments(argv):
        if not _tree_tool_argv(seg):
            continue
        seg_cwd = base
        if "-C" in seg[1:]:
            i = seg.index("-C")
            if i + 1 < len(seg):
                seg_cwd = os.path.normcase(os.path.join(base, str(seg[i + 1])))
        operands = []
        for a in seg[1:]:
            a = str(a)
            if a.startswith("-"):
                continue
            cand = os.path.normcase(os.path.abspath(os.path.join(seg_cwd, a)))
            if os.path.exists(cand):
                operands.append(cand)
        if operands:
            if any(_in_repo(c) and not _under_mkdtemp(c) for c in operands):
                return True
        elif _in_repo(seg_cwd) and not _under_mkdtemp(seg_cwd):
            return True
    return False


def _corpus_violation(frame, what):
    where = "%s:%d" % (frame.f_code.co_filename, frame.f_lineno)
    CORPUS_LATCH.append((where, what))
    raise CorpusOutsideTheDoor(
        "%s enumerates %s outside the door: read this repo through `_support.iter_files(root, "
        "corpus=TRACKED|SHIPS)` or `corpus_snapshot(...)` (0.0.31 M0)." % (where, what))


def _audit(event, args):
    if event not in _POLICED:
        return
    try:
        if event == "tempfile.mkdtemp":
            p = _norm_event_path(args[0])
            if p is not None and _in_repo(p):
                _MKDTEMP_ROOTS.append(p)
            return
        if event in ("os.listdir", "os.scandir", "os.fwalk"):
            p = _norm_event_path(args[0] if args else None)
            if p is None or not _in_repo(p) or _under_mkdtemp(p):
                return
            what = p
        elif event == "subprocess.Popen":
            argv = sys.modules["_child_census"].spawn_argv(args[1])     # Windows: one command line
            if not _spawn_hits_repo(argv, args[2]):
                return
            what = "the tree tool %r" % (" ".join(str(a) for a in argv)[:120],)
        elif event == "os.system":
            argv = ["sh", "-c", os.fsdecode(args[0])]
            if not _spawn_hits_repo(argv, None):
                return
            what = "the tree tool %r" % (os.fsdecode(args[0])[:120],)
        else:                                            # os.posix_spawn / os.exec / os.spawn
            argv = list(args[1]) if len(args) > 1 and args[1] is not None else []
            argv = [os.fsdecode(a) if isinstance(a, bytes) else a for a in argv]
            if not _spawn_hits_repo(argv, None):
                return
            what = "the tree tool %r" % (" ".join(str(a) for a in argv)[:120],)
        frame = _offending_frame()
    except CorpusOutsideTheDoor:
        raise
    except Exception:  # noqa: BLE001 — a bug in the net must never break an arbitrary stdlib call
        return
    if frame is not None:
        _corpus_violation(frame, what)


import importlib as _importlib  # noqa: E402
import unittest.loader as _unittest_loader  # noqa: E402
_IMPORTLIB_DIR = os.path.normcase(os.path.dirname(os.path.abspath(_importlib.__file__))) + os.sep
_UNITTEST_LOADER = os.path.normcase(os.path.abspath(_unittest_loader.__file__))
_SHUTIL_FILE = os.path.normcase(os.path.abspath(shutil.__file__))


def _codes_of(fn):
    out, stack = set(), [fn.__code__]
    while stack:
        c = stack.pop()
        out.add(c)
        stack.extend(k for k in c.co_consts if hasattr(k, "co_code"))
    return out


for _fn in (iter_files, files, listdir, corpus_snapshot, _corpus_rels, _door_git, _ship_rules,
            _walk_fixture):
    _DOOR_CODES |= _codes_of(_fn)

if not getattr(sys, "_mokata_corpus_audit", False):
    sys._mokata_corpus_audit = True
    sys.addaudithook(_audit)
    for _door in ("_child_census", "_store_door"): __import__(_door).install(globals())  # T1 children; X1 no real store

child_env = __import__("_child_census").with_site   # 0.0.32 T1: a copy of an env that still loads the child-site


# --- H-1a: the BEHAVIOURAL read-only pin ------------------------------------------------
# "This code path writes nothing durable" cannot be pinned by a name-based sweep (asserting no
# call to `record_usage`/`all_active` catches only the mutations someone thought to name, and
# passes for every one they didn't). The honest pin is a WHOLE-TREE byte snapshot around the
# call: hash every file under the repo root before and after, and require them equal. It catches
# a stats bump, a usage stamp, a cache file, a journal line — anything that touched the disk,
# named or not.
def tree_snapshot(root):
    """`{relpath: (size, sha256)}` for every file under `root`. Unreadable files are skipped
    (they are equally unreadable in both snapshots, so they cannot mask a change)."""
    import hashlib
    snap = {}
    for dirpath, dirnames, filenames in os.walk(fixture_root(root)):
        dirnames.sort()
        for name in sorted(filenames):
            ab = os.path.join(dirpath, name)
            try:
                with open(ab, "rb") as fh:
                    data = fh.read()
            except OSError:
                continue
            snap[posix_rel(ab, root)] = (len(data), hashlib.sha256(data).hexdigest())
    return snap


# A tiny, deterministic Python repo for exercising the knowledge-layer queries.
# Relationships (used by the structural-query tests):
#   helper  <- called by compute
#   compute <- called by Impl.run (mod_a) and main (mod_b)
#   Base    <- subclassed by Impl (mod_a) and OtherImpl (mod_b)
#   mod_a   <- imported by mod_b
_MOD_A = '''\
def helper():
    return 1


def compute():
    return helper() + helper()


class Base:
    def run(self):
        raise NotImplementedError


class Impl(Base):
    def run(self):
        return compute()
'''

_MOD_B = '''\
from mod_a import compute, Base


def main():
    return compute()


class OtherImpl(Base):
    pass
'''


def write_sample_repo(root):
    """Write the sample repo into `root` and return the path."""
    with open(os.path.join(root, "mod_a.py"), "w", encoding="utf-8") as fh:
        fh.write(_MOD_A)
    with open(os.path.join(root, "mod_b.py"), "w", encoding="utf-8") as fh:
        fh.write(_MOD_B)
    return root


# --- TM.S11a: satisfy the brainstorm decision-lens HARD-GATE in fixtures ----------------
# `session.approve()` now refuses until BOTH pre-spec lenses (blast radius + architectural fit)
# are on the table. For fixtures whose focus is a DOWNSTREAM phase (engine/premortem/completeness/
# lifecycle), this records both lenses (degraded Lens 1, a neutral "fits" Lens 2) then approves —
# so those tests exercise their real subject without re-deriving the lenses themselves.
def approve_with_lenses(session, approver, name, **kw):
    from mokata.brainstorm_impact import DesignFitVerdict, FITS
    session.assess_impacts()                    # Lens 1 (no layer → degraded, but on the table)
    for a in session.approaches:
        session.record_design_fit(a.name, DesignFitVerdict(a.name, FITS, []))   # Lens 2 (neutral)
    return session.approve(approver, name, **kw)


# --- Stage 65: a tiny polyglot repo, one file per language, same relationships ---------
# In every language: helper() <- called by compute(); compute() <- called by caller();
# a type Impl implements/extends Base; a module mod_a is imported; one AC-1-tagged test.
_POLYGLOT = {
    "svc.py": '''\
import mod_a


def helper():
    return 1


def compute():
    return helper()


def caller():
    return compute()


class Impl(Base):
    pass


def test_login():
    # AC-1 login works
    assert compute() == 1
''',
    "svc.ts": '''\
import { thing } from "./mod_a";


function helper() {
    return 1;
}


function compute() {
    return helper();
}


function caller() {
    return compute();
}


class Impl extends Base {
}


test("logs in", () => {
    // AC-1 login works
    expect(compute()).toBe(1);
});
''',
    "svc.go": '''\
package main

import "mod_a"


func helper() int {
    return 1
}


func compute() int {
    return helper()
}


func caller() int {
    return compute()
}


func TestLogin(t *testing.T) {
    // AC-1 login works
    compute()
}
''',
    "svc.rs": '''\
use mod_a;


fn helper() -> i32 {
    1
}


fn compute() -> i32 {
    helper()
}


fn caller() -> i32 {
    compute()
}


struct Impl;

impl Base for Impl {
}


#[test]
fn test_login() {
    // AC-1 login works
    assert_eq!(compute(), 1);
}
''',
    "Svc.java": '''\
import com.example.mod_a;


class Impl extends Base {
    int helper() {
        return 1;
    }

    int compute() {
        return helper();
    }

    int caller() {
        return compute();
    }

    @Test
    void testLogin() {
        // AC-1 login works
        compute();
    }
}
''',
}


def write_polyglot_repo(root):
    """Write one source file per supported language into `root`; return the path.

    The same structural relationships hold in each file so a single set of assertions can
    exercise the language-aware grep floor across Python/JS-TS/Go/Rust/Java."""
    for name, body in _POLYGLOT.items():
        with open(os.path.join(root, name), "w", encoding="utf-8") as fh:
            fh.write(body)
    return root


def polyglot_files():
    """Map language name -> the filename written by write_polyglot_repo (for per-file asserts)."""
    return {"python": "svc.py", "ts": "svc.ts", "go": "svc.go",
            "rust": "svc.rs", "java": "Svc.java"}


def sample_manifest_data():
    """A small, valid manifest with one degradable and one always-on capability."""
    return {
        "manifest_version": 1,
        "mokata": {"version": "0.1.0"},
        "profile": "standard",
        "layers": {
            "engine": {"enabled": True},
            "knowledge": {"enabled": True},
            "memory": {"enabled": True},
            "governance": {"enabled": True},
        },
        "capabilities": {
            "code_graph": {
                "description": "structural queries",
                "fallback": ["graphtool", "grep"],
            },
            "memory_store": {
                "description": "where memory lives",
                "fallback": ["sqlite"],
            },
        },
        "tools": {
            "graphtool": {
                "provides": "code_graph",
                "kind": "mcp",
                "version": None,
                "detect": {"type": "command", "name": "definitely-not-a-real-cmd-xyz"},
            },
            "grep": {
                "provides": "code_graph",
                "kind": "builtin",
                "version": None,
                "detect": {"type": "always"},
            },
            "sqlite": {
                "provides": "memory_store",
                "kind": "library",
                "version": None,
                "detect": {"type": "python_module", "name": "sqlite3"},
            },
        },
    }


# ======================================================================================
# stdin doubles — the ONE seam a test may drive to choose which consent arm it grades
# ======================================================================================
#
# 🔴 WHY THIS IS SHARED CODE AND NOT A HELPER EACH TEST WRITES.
#
# Every consent gate in mokata is fail-closed off a TTY: `prompt.read_yes_no` and
# `cli_commands/_common._cli_ask` both take the safe default WITHOUT calling `input()` when
# `stdin.isatty()` is false. That is correct at runtime and a trap in a suite, because it means
# **the machine decides which arm a test grades**. Off a TTY the test reaches the `NO_TTY` branch
# and passes; at a real terminal the same test reaches `input()` — and if it also redirected
# stdout, the prompt is swallowed and the run hangs, silently, until a human types into the void.
#
# Measured 2026-08-26 over all 7,616 tests (`tests/_tty_prompt_sweep.py`): three tests were in that
# state, and one of them had produced a failure that looked for all the world like a regression.
# Filed as `SUITE-HANGS-AT-A-TTY-ON-THREE-TESTS`.
#
# ⭐ `test_a3_decline_strands_at_spec` had the right answer already and had it first: install your
# own stdin, let the REAL reader read it (doc 85 §7e — drive the boundary, never patch the reader),
# and the arm you grade is the arm you chose, on every host. These are that file's doubles, moved
# here so the other three use the same ones rather than three more copies of a non-obvious shape.


class NoTtyStdin:
    """A captured / redirected stdin: not a terminal, and any read raises. This is what an agent
    harness, a pipe, or `< /dev/null` under capture actually hands the process."""

    def isatty(self):
        return False

    def readline(self, *a):
        raise OSError("reading from a non-interactive stdin")

    def read(self, *a):
        raise OSError("reading from a non-interactive stdin")

    def fileno(self):
        raise OSError("no fileno")


class TtyStdin:
    """A REAL terminal, as far as every check mokata makes is concerned, handing back a scripted
    answer. `input()` falls back to `sys.stdin.readline()` because `fileno()` raises, so the answer
    is read through the same path a human's keystroke takes."""

    def __init__(self, answer="n"):
        self._lines = [answer if answer.endswith("\n") else answer + "\n"]

    def isatty(self):
        return True

    def readline(self, *a):
        return self._lines.pop(0) if self._lines else ""

    def read(self, *a):
        return "".join(self._lines)

    def fileno(self):
        raise OSError("no fileno")


class stdin_is:
    """`with stdin_is(TtyStdin("y")):` — swap stdin, always put it back.

    ⛔ Restores in `__exit__` unconditionally: a test that left a double installed would decide the
    arm for every test after it in the same process, which is the ambient-decides defect this whole
    block exists to remove, moved one scope over."""

    def __init__(self, fake):
        self.fake = fake

    def __enter__(self):
        import sys as _sys
        self.orig = _sys.stdin
        _sys.stdin = self.fake
        return self.fake

    def __exit__(self, *_exc):
        import sys as _sys
        _sys.stdin = self.orig


# --- the release scripts, copied into a synthetic tree ------------------------------------------
#: `sync-public.sh` does not stand alone any more: since 0.0.21 stage 02 it asks
#: `scripts/verify-mirror.sh` for the mirror's default branch rather than guessing `main`
#: (`RELEASE-SH-HARDCODES-main`). A synthetic tree carrying only `sync-public.sh` is therefore not
#: a copy of the script — it is a copy that hits the script's own "my helper is missing" refusal,
#: and that refusal is what three test modules measured instead of what they meant to.
#:
#: ⚠ THREE CALL SITES WANTED THIS AND I ADDED THE THIRD, which is the moment to make it one
#: declaration rather than the moment to copy the line again. A fourth site that copies by hand
#: will drift the day a second companion appears; this one cannot.
SYNC_COMPANIONS = ("sync-public.sh", "verify-mirror.sh")


def install_release_scripts(repo_root, dest_scripts_dir, names=SYNC_COMPANIONS):
    """Copy the release scripts a synthetic source tree needs into `<tree>/scripts/`.

    Returns the names actually copied. A name that is absent from `repo_root` is SKIPPED rather
    than raised on: these files are internal-only, so a shipped-subset run legitimately has none
    of them, and the caller's own `skipUnless` guard is what decides whether that matters.
    """
    import shutil as _shutil
    os.makedirs(dest_scripts_dir, exist_ok=True)
    copied = []
    for name in names:
        src = os.path.join(repo_root, "scripts", name)
        if os.path.exists(src):
            _shutil.copy2(src, os.path.join(dest_scripts_dir, name))
            copied.append(name)
    return tuple(copied)


# --- 0.0.26 O11: THE GRAPH BACKEND A TEST MEANS, PINNED ----------------------------------------
# `mokata[full]` installs code-review-graph, and GR.S2(g) USES a detected one read-only on a repo
# that never adopted it (`knowledge.graph_adopt.detected_graph_overlay`). `detect.find_command`
# also looks in the running interpreter's scripts dir (0.0.25 I-02), so a venv that has CRG finds
# it even when that venv is not on PATH. A test that drives the real router through
# `Surface.load` therefore meant one thing in a core venv and another in a full one — 30+ tests
# went red in the full venv on a correct tree. A test that depends on which graph answers says so
# with ONE of these, and then means the same thing everywhere:
#
#   * `hide_external_graphs(tc)`  — the machine has no external graph (the core install);
#   * `crg_present_unbuilt(tc)`   — code-review-graph is installed and this repo never built its
#     index (the common `mokata[full]` first run). Every `query_graph_tool` call answers the reply
#     RECORDED from 2.3.9 in that state; returns the list of calls so a test can prove CRG was asked.
EXTERNAL_GRAPH_COMMANDS = ("code-review-graph", "serena")

# RECORDED from code-review-graph 2.3.9: `query_graph_tool(callers_of, …)` in a git repo it never
# built (`target` is filled in per call, as the tool does).
CRG_EMPTY_GRAPH_REPLY = {
    "status": "not_found",
    "confidence": "graph is empty: nothing is indexed, so this 0 says nothing about the code; "
                  "run `code-review-graph build`"}


def hide_external_graphs(testcase=None):
    """Pin "no external graph on this machine". With no `testcase`, for the whole module (call it
    from `setUpModule`; the patch is undone by `unittest.addModuleCleanup`)."""
    import unittest
    from unittest import mock
    from mokata import detect
    real = detect.find_command

    def find_command(name):
        return None if name in EXTERNAL_GRAPH_COMMANDS else real(name)
    p = mock.patch.object(detect, "find_command", find_command)
    p.start()
    (testcase.addCleanup if testcase is not None else unittest.addModuleCleanup)(p.stop)


# RECORDED from 2.3.9: the MCP `tools/call` result when `repo_root` is not a project (no .git,
# .svn or .code-review-graph) — every temp dir a test builds without `git init`.
CRG_NOT_A_PROJECT_RESULT = {
    "content": [{"type": "text", "text": "Error calling tool 'query_graph_tool': repo_root does "
                 "not look like a project root (no .git, .svn, or .code-review-graph directory "
                 "found)"}],
    "isError": True}


def _crg_present(testcase, *, index_built, reply):
    """Force code-review-graph PRESENT through the real detector and stub it at the MCP wire
    (`_McpStdioSession._rpc`), so the client's own reply parsing runs. The index probe and the
    background builder are stubbed too: no test ever spawns a real build. Returns the list of
    calls: `(tool, params)` per MCP call, `("index-probe", root)` per probe, `("build", root)` per
    background build started."""
    import json
    from unittest import mock
    from mokata import detect
    from mokata.knowledge import crg_build, crg_client
    from mokata.knowledge.crg_client import CodeReviewGraphClient
    real = detect.find_command
    calls = []

    def find_command(name):
        if name == "code-review-graph":
            return os.path.join(os.sep, "opt", "crg", "bin", name)
        return None if name in EXTERNAL_GRAPH_COMMANDS else real(name)

    def rpc(_self, method, params):
        if method != "tools/call":
            return {}
        calls.append((params.get("name"), dict(params.get("arguments") or {})))
        return json.loads(json.dumps(reply(params.get("arguments") or {})))

    def run_cli(_self, args):
        if list(args) == ["--version"]:
            return 0, "code-review-graph 2.3.9", ""
        return 1, "", "not available in this test"

    def probe(root):
        calls.append(("index-probe", root))
        return index_built() if callable(index_built) else index_built

    def spawn(root):
        calls.append(("build", root))
        return os.getpid()            # a live pid: the "build" stays running for the test
    for p in (mock.patch.object(detect, "find_command", find_command),
              mock.patch.object(crg_client._McpStdioSession, "_ensure", lambda _self: None),
              mock.patch.object(crg_client._McpStdioSession, "_rpc", rpc),
              mock.patch.object(CodeReviewGraphClient, "_default_run_cli", run_cli),
              mock.patch.object(crg_build, "index_built", probe),
              mock.patch.object(crg_build, "_spawn_worker", spawn)):
        p.start()
        testcase.addCleanup(p.stop)
    return calls


def crg_present_unbuilt(testcase):
    """code-review-graph is on this machine and the repo never built its index (the `mokata[full]`
    first run). 0.0.26 O13: the index probe says unbuilt, so the tool is NOT asked (no `serve`); a
    first query starts ONE background build (stubbed: recorded as `("build", root)`) and the floor
    answers. Should the tool be asked anyway, it answers the recorded empty-graph reply."""
    import json

    def reply(args):
        r = dict(CRG_EMPTY_GRAPH_REPLY)
        r["summary"] = f"No node found matching '{args.get('target')}'."
        return {"content": [{"type": "text", "text": json.dumps(r)}]}
    return _crg_present(testcase, index_built=False, reply=reply)


def crg_present_failing(testcase):
    """code-review-graph is on this machine, its index is built, and the tool FAILS when asked —
    the recorded 2.3.9 MCP error (`isError: true`). The layer must degrade loudly, never read it
    as a zero."""
    return _crg_present(testcase, index_built=True, reply=lambda _a: CRG_NOT_A_PROJECT_RESULT)


# --- the RULED membership of the backed-gate set (0.0.30 W2) ----------------------------------
# Six "this stage added no gate" pins (`test_dk_s{1..4}`, `test_h6_code_anchor_gate`,
# `test_sk_s3_ask_amend`) each hand-typed this list, so ONE legitimate, ruled addition
# (`git-control`, Jas J12 at 0.0.30 lane F) went red six times over. The pins keep their intent —
# the registry's backed set is EXACTLY the ruled one, so a gate a stage slips in reds every one of
# them — but the ruled set is typed here, once.
#
# Adding a member is a RULING, not an edit: the standing references' backed-gate membership
# paragraph names who ruled it, `test_gate_reachability.GATE_ENFORCERS` must give it a reachable
# enforcer, and THIS set changes in the same commit. The 0.0.25 D2 domain gates are excluded
# (`govern.domain_gates.DOMAIN_GATE_IDS`, pinned in `test_d2_domain_gates`), exactly as each pin
# always excluded them.
RULED_CORE_BACKED_GATES = frozenset({
    "approach-approval",            # PH-GATE.S0, 0.0.14
    "completeness",
    "deviation",
    "git-control",                  # 0.0.30 lane F, Jas J12 (GIT-CONTROL-UNDOCUMENTED)
    "small-route",                  # 0.0.31 X1, D23/D36 (SX-6): adds refusals only
    "hard-rule",
    "no-code-without-failing-test",
    "secret-guard",
    "self-protect",                 # 0.0.17 stage 5 (WriteGate.submit layer 0)
    "spec-persisted",
    "write-gate",
})


def core_backed_gates():
    """The registry's backed gates minus the D2 domain gates, sorted — what every pin compares to
    `sorted(RULED_CORE_BACKED_GATES)`. Imported lazily: every test module imports `_support`."""
    from mokata.govern.domain_gates import DOMAIN_GATE_IDS
    from mokata.skill_contracts import GATES
    return sorted(g for g, r in GATES.items()
                  if getattr(r, "backed", False) and g not in DOMAIN_GATE_IDS)
