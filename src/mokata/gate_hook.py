"""SI.1 — the run-state gates, decided from PERSISTED state alone (0.0.13 seatbelt cluster, 2).

Every mokata gate fired INSIDE mokata's MCP write tools. The model could simply use its NATIVE
`Write`/`Edit` and no gate ever ran — "the whole seatbelt has a door with no lock" (doc 74). SI.2
made the TDD phase survive the process; THIS module is the lock: a `PreToolUse` hook (see
`hook_gate.gate_guard_main`) that runs on the native file-mutation tools, decides from state on disk,
and exits 2 on a violation. The gate stops being advice the model may ignore and becomes an exit
code it cannot — enforcement moves from *inside our tools* to *the harness itself*.

This module is the DECISION; the hook is only its I/O. It is pure and side-effect-free (except the
once-per-session notice marker), so the whole table below is unit-testable without a subprocess.

The enforced gates — and their persisted signals
-------------------------------------------------
A gate is enforced only where a signal on disk can DECIDE it. Both gates are **positively
triggered**: they fire only when this run's own state proves a mokata pipeline run is under way.
Absence of state means "no run is driving this edit", NOT "a violation" — so a mokata repo being
hand-edited outside a run is never policed. That floor is not a compromise, it is the point: a gate
that makes the editor unusable would be uninstalled, and an uninstalled gate enforces nothing.

    run-scoped signal (key)                    written by
    ---------------------------------------    ---------------------------------------------
    approved_approach__<run_id>                brainstorm.persist_approach (approach APPROVED)
    emitted_spec__<run_id>                     engine/phases.py (the `emit` phase)
    tdd_phase__<run_id>                        govern/tdd.TddGuard.record_red / record_green (SI.2)

The decision for a native write to an IMPLEMENTATION file (a test file is ALWAYS allowed — you must
be able to write the failing test, and a gate that blocks the test blocks the fix):

    approach absent AND spec absent    -> ALLOW   no active mokata run; not our business
                                                 (A2a/0.0.19: the allow is no longer SILENT —
                                                 it carries the once-per-window notice, in
                                                 three states: registered / absent /
                                                 could-not-read. The VERDICT is unchanged.)
    approach present, spec absent      -> BLOCK   `spec-persisted`  (coding before the spec)
    spec present, red-set EMPTY        -> BLOCK   `no-code-without-failing-test`
    spec present, red-set NON-EMPTY    -> ALLOW   a failing test is on record
                                                 (R2/0.0.26: unless the spec's plan no longer
                                                 matches its approved hash, or the write is
                                                 outside the spec scope / the ACTIVE task's
                                                 scope — `spec-scope`, see `plan_tasks`)

The direction of the TDD gate — read this before "fixing" it
-------------------------------------------------------------
RED is the PERMISSION to implement, not the prohibition. `TddGuard.allow_implementation(test_id)` is
`test_id in self._red`: implementation is refused until a test for it has been recorded FAILING.
So the violation this hook blocks is an implementation write with **no failing test on record at
all** (`phase == unset` / an empty red-set) — never "a write while RED", which is exactly the state
`/mokata:develop` is FOR. Inverting it would block the model precisely when mokata tells it to write
the code, and wave it through when the backed gate says stop.

The red-set is a HIGH-WATER MARK, not a level: `phase_of` returns `green` when every RED test has
since passed, but the red-set still CONTAINS those ids — matching `allow_implementation`'s
red-membership test, under which a greened test still licenses implementation for the rest of the
run (a refactor after green is not a gate violation). So this hook keys on `red-set empty` (nothing
was ever owed), NOT on `phase != red`. A refinement cycle re-records RED for its new behaviour.

Window identity — why this hook refuses to guess
-------------------------------------------------
A hook is a SEPARATE, short-lived process spawned by Claude Code per tool call. It does not share
memory, env, or identity with the MCP process that owns the run: mokata's `run_id` is a `uuid4`
minted INSIDE the MCP server (`session.py`), and Claude Code's own `session_id` (which the hook DOES
receive on stdin) is a different namespace. Neither process can see the other's id. So the run is
resolved WITHOUT guessing (SI.2's contract, extended to all three run-scoped keys):

    1. the `MOKATA_SESSION_ID` pin, if the hook's env carries one   (exact)
    2. else, if exactly ONE run id has run-scoped state in this repo, that run  (unambiguous)
    3. else, with two or more candidate runs, NARROW on the MS.S2 live-session registry (R-MCP):
       the candidates whose MCP process is ALIVE and rooted at this repo. Exactly ONE survivor ->
       that run (its window is the real driver). Zero or 2+ -> stay ambiguous.
    4. else AMBIGUOUS -> fail OPEN + a once-per-session notice. Never a block.

Rules 3–4 are what make wrong-window blocking STRUCTURALLY impossible: the registry can only ever
REMOVE ambiguity (name the single live driver), never manufacture a pick — with two live windows on
one repo the narrowing yields two survivors and the hook still declines to choose, so it can never
enforce window A's RED against window B's editor no matter which of them is red. Enforcement lands
where the repo has one run's state, where the pin is set, or where the registry resolves the repo to
a single live run; everywhere else the honest answer is "I cannot tell", and the honest behaviour is
to get out of the way.

Now USED for disambiguation (this is R-MCP's change): the MS.S2 live-session registry. It became a
SOUND narrower once the MCP server started self-registering its run on the FIRST tool call
(`mcp/server._with_registration`) — registration is now STRUCTURAL, not user-dependent, so it no
longer matters whether anyone ran `mokata windows`. `_live_runs` reads it (never prunes — a read,
not a write) and keeps only pid-alive entries rooted here; an absent/unreadable registry simply
narrows nothing and the hook falls open exactly as rule 4. (The SessionStart hook's own transient
registration is unrelated — its pid dies instantly and is pruned; only the live MCP process survives
the pid-alive filter.)

Cheap by construction: stdlib + `state` + `tdd_state` (SI.2's surface — no engine, no govern, no
config/manifest/router). At most four small JSON reads, plus — on the AMBIGUOUS path only — ONE more
for the registry narrowing (`_live_runs`); the happy paths (pin, single candidate) read nothing new.
No lock taken (every write lands by `os.replace`, so a lock-free read can never see a torn file).
Never raises: any error, anywhere, degrades to ALLOW.

Stdlib-only; clean-room. Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations
from .swallow import swallowed

import os
from dataclasses import dataclass
from typing import Optional, Sequence, Set, Tuple

from . import MOKATA_DIR, TEMP_LOCAL_DIRNAME
# AMEND-STEP-2-IS-UNADVERTISED — the regressed-run refusal below was the ONE place step 2 was
# stated, as a pair of literals. It now reads the same constants doctor and the tool result read,
# so the three cannot drift about what finishing an amendment is called.
from .awaiting import AMEND_ABORT_CMD, AMEND_FINISH_CMD
from .run_resolver import (APPROACH_PREFIX, CHECKPOINT_PREFIX, RunResolution,
                           SPEC_PREFIX)
from .repo_paths import as_name
from .spec_scope import SCOPE_KEY, amend_from_state, amend_key, classify, scope_from_dict
from .state import StateStore
from .tdd_state import PHASE_UNSET, TDD_STATE_PREFIX, from_state, state_dir

# The PreToolUse block code. A non-zero exit blocks the tool call; 2 is mokata's reserved
# gate/security-block code (pinned to `hook_io.BLOCK_EXIT` by test_si_1_*).
BLOCK_EXIT = 2

# The enforced gates. The first two ids are the SAME strings the in-tool gates already use
# (`govern/tdd.py:GATE_ID`, `engine/spec_gate.py:SPEC_PERSISTED_GATE_ID`), spelled as literals here
# to keep the hook's import surface cheap — pinned to their owners by test_si_1_*. This hook is a
# NET UNDER those gates, not a second opinion: same id, same meaning, new enforcement point.
#
# SI-DEV adds the third: a write OUTSIDE what the spec authorized — or spelling something the spec
# explicitly DEFERRED — is a scope change, and scope enters through the gate or not at all (P4). It
# is one gate id, not two, because the amend-in-progress block is the SAME gate in its regressed
# phase: a human who overrides `spec-scope` is saying "I am taking responsibility for scope", and
# that one decision should not have to be made twice.
GATE_TDD = "no-code-without-failing-test"
GATE_SPEC = "spec-persisted"
GATE_SCOPE = "spec-scope"

# PH-GATE.S0 — the PHASE-write gate. Its id IS the pipeline's brainstorm boundary
# (`pipeline.PHASE_GATES["brainstorm"].id`), so the hook is a NET UNDER that boundary, not a second
# opinion — the same "same id, new enforcement point" discipline as the three above. Enforcing it
# here is what turns the `approach-approval` boundary from advisory into a BACKED gate (doc 76 FU-1;
# pinned to the pipeline id by test_ph_gate_s0). It fires only inside a REGISTERED run (a
# `pipeline_run__<run_id>` checkpoint on disk) whose phase is still brainstorm — no approach
# approved, no spec emitted — so a native implementation write before an approach exists is blocked.
GATE_PHASE = "approach-approval"
GATES: Tuple[str, ...] = (GATE_SPEC, GATE_TDD, GATE_SCOPE, GATE_PHASE)

# R1 + R4 (0.0.26 Lane R) — the LOOP gates. Not run-state gates (those four judge a write against
# the run's phase); these stop a LOOP the agent is in, each with the same P14 override:
#   * `stop-evidence` (R1) — the Stop/SubagentStop evidence gate (`stop_gate`): a "done" with an
#     acceptance criterion no test names, or a test still RED, is sent back to work.
#   * `fix-breaker` (R4) — three failed fix attempts at one failure block the fourth implementation
#     write (here, in `_decide_for_run`).
#   * `review-loop` (R4) — five failed review rounds in a row refuse the sixth
#     (`progress_events.record_review_verdict`).
# Literals for the same import-surface reason as above; pinned to `loop_guard`/`stop_gate`.
GATE_STOP_EVIDENCE = "stop-evidence"
GATE_FIX_BREAKER = "fix-breaker"
GATE_REVIEW_LOOP = "review-loop"
LOOP_GATES: Tuple[str, ...] = (GATE_STOP_EVIDENCE, GATE_FIX_BREAKER, GATE_REVIEW_LOOP)
#: The loop gates the gate-guard enforces on NATIVE writes (the others guard a stop and a record).
NATIVE_WRITE_LOOP_GATES: Tuple[str, ...] = (GATE_FIX_BREAKER,)
#: Every gate a human may override for one session (`mokata gate override`).
OVERRIDABLE: Tuple[str, ...] = GATES + LOOP_GATES

# RUN-REG (0.0.22 C1) — NOT one of the overridable `GATES`: it is the precondition that a session
# which ASKED for a pipeline has a run to be checked against. There is no run to file an override
# against yet, and the way out is to register (or `/clear` the pipeline), never to waive it.
GATE_RUN_REG = "run-registration"

# The run-scoped state keys this hook reads live on `run_resolver` (imported at the top of the
# module), which is where RUN-ID-DRIFT put "what counts as a run" — the hook re-exports rather than
# re-declares, so the candidate set the gate reasons about and the one the resolver scans cannot
# drift apart. The `__<run_id>` suffix is `session_state.SessionScopedStore._phys`'s physical
# naming; the checkpoint's mere EXISTENCE is what PH-GATE.S0 binds on (RUN-REG writes it at
# protocol start, so a registered run is structural).

# The P14 session-scoped override (written by `mokata gate override`, read here). Keyed by run_id,
# so it EXPIRES with the run: a new session mints a new run_id, which has no override file, and
# enforcement is back. There is deliberately NO env-var kill switch — an env var is a side door any
# process can open silently, not an explicit, re-confirmed, ledgered human decision (P14).
OVERRIDE_PREFIX = "gate_override__"

# The once-per-session ambiguity notice marker. Keyed by Claude Code's OWN session id (the one
# identity the hook reliably has, straight off stdin) so the notice is shown once per WINDOW.
# Dot-prefixed and NOT `.json`, so state-dir scans (progress.list_runs, and this module's own
# candidate scan) never pick it up — the same convention as StateStore's lock sidecars.
NOTICE_PREFIX = ".gate_notice__"

# Source files whose creation/edit IS "writing implementation". Anything else (markdown, JSON, YAML,
# TOML, config, assets) is never blocked: the gates are about code-before-test/spec, and blocking a
# README edit mid-run would be exactly the "house arrest" the positive-trigger rule exists to avoid.
_SOURCE_EXTS = frozenset({
    ".py", ".pyi", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte",
    ".go", ".rs", ".java", ".kt", ".kts", ".rb", ".php", ".cs", ".swift", ".scala",
    ".c", ".h", ".cc", ".cpp", ".hpp", ".cxx", ".m", ".mm", ".sh", ".bash", ".sql",
})

# Directory names that mark a test tree, and the basename shapes that mark a test file.
_TEST_DIRS = frozenset({"tests", "test", "__tests__", "spec", "specs", "testing"})
_TEST_STEM_PREFIXES = ("test_", "test-")
_TEST_STEM_SUFFIXES = ("_test", "-test", ".test", ".spec", "_spec")

# The tool_input keys naming the target path, per native tool (Write/Edit/MultiEdit/NotebookEdit).
_PATH_KEYS = ("file_path", "notebook_path", "path", "target_file")

# The tool_input keys carrying the CONTENT about to be written — `content` (Write), `new_string`
# (Edit), `new_source` (NotebookEdit), and MultiEdit's per-edit `new_string`s. SI-DEV needs these:
# a deferred feature is usually added to a file that is otherwise perfectly authorized (that is how
# the incident happened — the batch endpoint went into the same module as the single-item ones), so
# path alone cannot see it. The text can. The hook only ever MATCHES LITERAL MARKERS in it — it does
# not interpret the code, and it is never sent anywhere.
_CONTENT_KEYS = ("content", "new_string", "new_source")
_EDITS_KEY = "edits"

# The most content the marker scan will read. A marker is a short literal token; scanning an
# unbounded blob to find one would put a file-size-dependent cost on every native write, which is
# exactly the kind of latency a hook must not have. 256 KiB covers any source file a model writes.
MAX_SCAN_BYTES = 256 * 1024


# ======================================================================================
# verdict
# ======================================================================================

@dataclass(frozen=True)
class GateOutcome:
    """A gate verdict for ONE native write (doc 85 §3: `*Outcome` = gate verdict)."""

    allowed: bool
    reason: str
    gate: Optional[str] = None          # the gate that decided (None when nothing applied)
    overridden: bool = False            # allowed only because of a ledgered P14 override
    notice: Optional[str] = None        # a once-per-session note (never a block)
    run_id: Optional[str] = None        # 0.0.22 C2 — the run whose state BLOCKED (blocks only)

    @property
    def exit_code(self) -> int:
        return 0 if self.allowed else BLOCK_EXIT


ALLOW_NO_ROOT = GateOutcome(True, "not a mokata project")


# ======================================================================================
# paths
# ======================================================================================

def find_mokata_root(start: str = ".") -> Optional[str]:
    """The nearest ancestor of `start` holding an initialized `.mokata/manifest.json`, else None.

    The cheap twin of `config.find_project_root` (which would drag in detect/manifest/router). It
    answers only the question the hook asks — "is this an initialized mokata repo, and where is its
    root" — so a NON-mokata repo costs one `os.path.exists` per ancestor and an instant exit 0.
    Pinned to `config.find_project_root` for initialized repos by test_si_1_*.

    WT-ROOT — the walk itself moved to `repo_identity.resolve_mokata_root`, the ONE resolver that
    knows a git worktree is not a different repository, so this and `find_project_root` cannot
    disagree about a worktree. The cheap path is unchanged: a main checkout still resolves on the
    first probe, and a non-mokata repo still walks to None and exits 0 in silence.

    This function stays SILENT and side-effect-free, and that is a deliberate choice rather than the
    old oversight. The unresolved-worktree case DOES now speak — but not from here. This hook is a
    FRESH PROCESS on every native tool call, so `note_degraded`'s once-per-subsystem memory (which
    is per-process) would mean once per Write, per Edit, per MultiEdit, forever. A notice that fires
    on every keystroke-sized action is not a warning, it is noise that trains the reader to ignore
    it. The voice belongs on the surfaces where "once" is real and a human is actually reading —
    `Surface.load` (the error the user is shown) and the SessionStart briefing — and that is where
    `RootResolution.unresolved_worktree` is consumed."""
    from .repo_identity import resolve_mokata_root
    return resolve_mokata_root(start).root


def is_test_path(path: str) -> bool:
    """True when `path` names a TEST file — by its directory (a `tests/` tree) or its basename
    (`test_x.py`, `x_test.go`, `x.test.ts`, `x.spec.ts`). Test writes are ALWAYS allowed."""
    if not path:
        return False
    # The payload's `file_path` crossed in from the harness and is matched against `/`-spelled
    # declarations (`_TEST_DIRS`), so it is a NAME arriving from outside — `as_name` is that
    # boundary. ⭐ This is a GATE: on Windows a payload spelled `tests\\x.py` used to be
    # normalised here by a local `.replace`, and a local conversion is what the last three
    # rounds each re-broke somewhere else.
    parts = [p for p in as_name(path).split("/") if p]
    if any(p.lower() in _TEST_DIRS for p in parts[:-1]):
        return True
    stem = os.path.splitext(parts[-1])[0].lower() if parts else ""
    if stem.startswith(_TEST_STEM_PREFIXES):
        return True
    return stem.endswith(_TEST_STEM_SUFFIXES)


def is_implementation_path(path: str) -> bool:
    """True when a write to `path` is a write of IMPLEMENTATION code — a source file that is not a
    test file. Everything else (docs, config, data, assets, unknown extensions) is out of scope and
    is never blocked."""
    if not path:
        return False
    ext = os.path.splitext(path)[1].lower()
    if ext not in _SOURCE_EXTS:
        return False
    return not is_test_path(path)


def is_implementation_file(root: str, path: str) -> bool:
    """0.0.32 G1 — the GATE's form of `is_implementation_path`: a source file that is not a test by
    `test_roots.is_test_file` (where it is, not what it is called). Gate callers with a root in hand
    read this one."""
    if not path or os.path.splitext(path)[1].lower() not in _SOURCE_EXTS:
        return False
    from .test_roots import is_test_file
    return not is_test_file(root, path)


def target_path(tool_input: object) -> Optional[str]:
    """The file a native tool is about to mutate, from its `tool_input`."""
    if not isinstance(tool_input, dict):
        return None
    for key in _PATH_KEYS:
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def target_content(tool_input: object) -> str:
    """The TEXT a native tool is about to write, from its `tool_input` — "" when there is none.

    Handles every native shape: `content` (Write), `new_string` (Edit), `new_source`
    (NotebookEdit), and MultiEdit's `edits: [{new_string: …}, …]` (all of them concatenated — a
    deferred marker in edit #3 counts exactly as much as one in edit #1).

    Bounded by `MAX_SCAN_BYTES`, and never raises: content the hook cannot read is content it
    cannot judge, which means ALLOW."""
    if not isinstance(tool_input, dict):
        return ""
    parts = []
    for key in _CONTENT_KEYS:
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            parts.append(value)
    edits = tool_input.get(_EDITS_KEY)
    if isinstance(edits, list):
        for edit in edits:
            if not isinstance(edit, dict):
                continue
            for key in _CONTENT_KEYS:
                value = edit.get(key)
                if isinstance(value, str) and value:
                    parts.append(value)
    return "\n".join(parts)[:MAX_SCAN_BYTES]


def bash_command(tool_input: object) -> str:
    """The shell command a `Bash` tool call is about to run — "" when there is none.

    SELF-PROTECT (0.0.16 stage 3) parses this for write destinations (`sed -i`, `tee`, redirects,
    `cp` destinations). The RUN-STATE gates deliberately do NOT read it and are unchanged: they
    decide from a target path, and a shell command's real target is a heuristic, not a fact — which
    is fine for an absolute path block and not fine for a methodology gate. Bounded by
    `MAX_SCAN_BYTES` for the same reason `target_content` is; never raises."""
    if not isinstance(tool_input, dict):
        return ""
    value = tool_input.get("command")
    return value[:MAX_SCAN_BYTES] if isinstance(value, str) else ""


# ======================================================================================
# run resolution (the window-identity obligation)
# ======================================================================================
#
# RUN-ID-DRIFT — the hook no longer HAS a resolver. It reads THE resolver (`run_resolver`), which
# owns the candidate scan, the live-registry narrowing and the ladder. The hook's own copies of
# `_run_ids`/`_live_runs`/`_same_repo`/`resolve_run`/`RunResolution` are deleted rather than kept
# beside it: a second resolver answering the same question differently is OSS #44, and the gate is
# the surface where disagreeing with the rest of mokata means enforcing one run's RED against
# another run's editor.
#
# The hook still does NOT pass a `session_id` to THE resolver. It has Claude Code's session id on
# stdin, but the general BOUND rung is written by SessionStart from a one-live-run GUESS, and letting
# that widen ENFORCEMENT would police a second window by the first window's run. 0.0.22 C1 gives the
# gate a narrower, PROVEN source instead: `run_intent.session_claim`, a binding only this session's
# own registration can write (see `check_write`). Ambiguity without a claim still fails OPEN with a
# once-per-session notice; that guarantee is untouched.


def resolve_run(root: str, run_id: Optional[str] = None) -> "RunResolution":
    """Which run's gates apply to a write in `root` — THE resolver, called with no session binding.

    Never guesses: two or more candidate runs that no rung can narrow to exactly one is `ambiguous`,
    which the caller MUST fail open on. That is the whole guarantee against wrong-window blocking."""
    from .run_resolver import resolve_run as _resolve
    return _resolve(root, run_id=run_id)


# ======================================================================================
# the P14 override (read side)
# ======================================================================================

def override_key(run_id: str) -> str:
    return OVERRIDE_PREFIX + run_id


def read_override(root: str, run_id: str) -> frozenset:
    """The gate ids this run has an explicit, ledgered override for (empty when none).

    Session-scoped by construction: the key carries the run_id, so the override dies with the run.
    Degrade-clean — an absent/corrupt file is simply no override (fail CLOSED on the override, which
    means the gate still enforces; a broken override must never silently disable a gate)."""
    try:
        data = StateStore(state_dir(root)).read(override_key(run_id))
    except OSError:
        return frozenset()
    if not isinstance(data, dict):
        return frozenset()
    scopes = data.get("scopes")
    if not isinstance(scopes, list):
        return frozenset()
    return frozenset(s for s in scopes if isinstance(s, str) and s in OVERRIDABLE)


# ======================================================================================
# the decision
# ======================================================================================

def _exists(store: StateStore, prefix: str, run_id: str) -> bool:
    try:
        return store.exists(prefix + run_id)
    except OSError:
        return False


def _run_registered(store: StateStore, run_id: str) -> bool:
    """Is a mokata pipeline run REGISTERED for `run_id` — i.e. a `pipeline_run__<run_id>` checkpoint
    is on disk? PH-GATE.S0's phase gate binds on this: a registered run with no approach and no spec
    is a run still in its brainstorm phase. Degrade-clean: an unreadable checkpoint reads as
    NOT-registered, so the phase gate falls OPEN on a state it cannot read (a broken checkpoint must
    never manufacture a block — the same fail-open discipline as every other read here)."""
    return _exists(store, CHECKPOINT_PREFIX, run_id)


def _checkpoint_unverifiable(store: StateStore, run_id: str) -> Optional[str]:
    """WHY `_run_registered` said no, in the ONE case its answer is not a fact — or None when the
    honest answer is simply "the checkpoint is not there".

    `_run_registered` is degrade-clean and STAYS that way: an unreadable checkpoint and an absent
    one both read as NOT-registered, because a broken checkpoint must never manufacture a block.
    That is the right VERDICT and the wrong SENTENCE. The two are different facts, and doc 85 §7g
    forbids them sharing a representation on the way to a human — a notice asserting "no run is
    registered" while the truth is "mokata could not look" is mokata stating its own state as fact
    when it does not know it, which is the harm OSS #28 is about.

    So this asks the one question nothing else asks: could the path be looked at at all? An
    `OSError` that is not `FileNotFoundError` means the answer is UNKNOWN, and its `strerror` is
    the errno's own words ("Permission denied") — no path, no key, no run id, nothing a retained
    transcript should not carry. `hook_wiring.HookWiringReport.unverifiable` is the same shape,
    built one stage earlier for the same reason.

    ⛔ READ-ONLY, never raises, and it DOES NOT FEED THE DECISION. `allowed` is already True on
    both states by the time this is called (the SI.1 floor at `:17-19`); this feeds the wording."""
    try:
        os.stat(store.path(CHECKPOINT_PREFIX + run_id))
    except FileNotFoundError:
        return None                       # plainly absent — the notice may say so as a fact
    except OSError as exc:
        return exc.strerror or exc.__class__.__name__
    return None                           # it is there after all (a race); degrade to "absent"


def _red_set(store: StateStore, run_id: str) -> Optional[Set[str]]:
    """This run's RED test ids — or **None when the state cannot be trusted**, and None must ALLOW.

    The tri-state is the point. `StateStore.read` degrades a CORRUPT file to `None`, which
    `from_state` then renders as an empty red-set — indistinguishable from "no test was ever
    recorded". Collapsing the two would make a truncated write BLOCK the user's editor, which is
    exactly the fail-open violation this hook must not commit. So "absent" (a real, decidable empty
    red-set) and "present but unreadable" (uncertainty) are answered separately."""
    key = TDD_STATE_PREFIX + run_id
    try:
        if not store.exists(key):
            return set()                                 # no TDD state: nothing was ever RED
        data = store.read(key)
    except OSError:
        return None                                      # unreadable -> uncertain -> ALLOW
    if not isinstance(data, dict) or not isinstance(data.get("red"), list):
        return None                                      # present but corrupt/wrong-shape -> ALLOW
    # 0.0.30 TR-3 — the licence is a RED mokata SAW (`observed`: it ran the test and the runner's
    # own report named it failed), never the `red` list, which a claim (`TddGuard.record_red`) or a
    # run with no runner report also fills. A run recorded before 0.0.30 has no `observed`: blocked,
    # with the way on (run the test through mokata).
    from .tdd_state import observed_of
    return set(observed_of(data))


def _read(store: StateStore, key: str) -> Optional[dict]:
    """One JSON read that never raises — an unreadable key is simply absent (fail open)."""
    try:
        data = store.read(key)
    except OSError:
        return None
    return data if isinstance(data, dict) else None


#: 0.0.29 lane G (#83) — the brainstorm progress record the approach-approval block reads (the
#: session-scoped `brainstorm.BRAINSTORM_PROGRESS_KEY`, `<key>__<run>`; run id == session id).
PROGRESS_PREFIX = "brainstorm_progress__"
#: A progress record larger than this is not parsed on the hook's block path: the original text is
#: shown instead (never a guess). Measured (macOS, 0.0.29 lane G evidence `g-gate-block-latency.txt`):
#: a 30.5 MiB record blocks in ~18 ms (p50, in-process), inside the 150 ms gate target; above it
#: the read is skipped.
PROGRESS_READ_MAX_BYTES = 32 * 1024 * 1024


def _progress_says_approved(store: StateStore, run_id: str) -> bool:
    """Does this run's brainstorm progress record an APPROVED approach with a CHOSEN one? Only a
    literal `approved is True` and a `chosen` that names one of the record's `approaches` (exactly
    what `BrainstormSession.from_dict` restores as a chosen approach) say yes; absent, unreadable,
    corrupt, oversized or anything else says no. Never raises; feeds the WORDING of a block, never
    a verdict."""
    key = PROGRESS_PREFIX + run_id
    try:
        if os.stat(store.path(key)).st_size > PROGRESS_READ_MAX_BYTES:
            return False
    except (OSError, ValueError):
        return False
    data = _read(store, key)
    if data is None:
        return False
    chosen = data.get("chosen")
    if data.get("approved") is not True or not isinstance(chosen, str) or not chosen:
        return False
    approaches = data.get("approaches")
    return isinstance(approaches, list) and any(
        isinstance(a, dict) and a.get("name") == chosen for a in approaches)


def _record_red_sentence() -> str:
    """0.0.29 lane G (#82-2) — the NON-override road to a RED the user already has, named before the
    override. Imported lazily, on the block branch only (as `APPROVE_CMD` is)."""
    from .awaiting import TEST_RUN_PERSON_CMD, TEST_RUN_RED_CMD
    return ("Run the test through mokata so it sees it fail: "
            f"`{TEST_RUN_RED_CMD}` (or, in your terminal, `{TEST_RUN_PERSON_CMD}`).")


def _red_set_empty(store: StateStore, run_id: str) -> Optional[bool]:
    """Has this run recorded NO failing test at all? True (empty) / False (something is on record) /
    **None when the state cannot be trusted** — and None must ALLOW.

    The tri-state is the point. `StateStore.read` degrades a CORRUPT file to `None`, which
    `from_state` then renders as an empty red-set — indistinguishable from "no test was ever
    recorded". Collapsing the two would make a truncated write BLOCK the user's editor, which is
    exactly the fail-open violation this hook must not commit. So "absent" (a real, decidable empty
    red-set) and "present but unreadable" (uncertainty) are answered separately.

    Reads the persisted red-set rather than the derived phase, because `green` still licenses
    implementation (the red-set is a high-water mark — see the module docstring)."""
    red = _red_set(store, run_id)
    return None if red is None else not red


def _pending_emit_proposals(root: str, run_id: str) -> list:
    """A3 — the ids of spec emits already awaiting THIS human, for THIS run. Newest first.

    Read-only and DEGRADE-CLEAN: an unreadable approval store names no proposals, which returns the
    block to exactly the sentence it printed before this row existed. It can never change the
    verdict — the caller has already decided to refuse (§4).

    IDS ONLY. A proposal carries a `summary` and a `preview` of the spec it would write, and this
    string is rendered into a hook refusal that a transcript may retain — so it obeys the
    `awaiting` module's secret-safety rule verbatim: the id, and nothing else.

    Both imports are LAZY and on the refusal branch only, so the hook's hot allow path is unchanged
    and the tool name is READ from its declaring site rather than retyped here (a second spelling of
    `spec_emit` is a second thing to keep in step)."""
    try:
        from . import approval
        from .engine.emit import EMIT_TOOL
        return [p.proposal_id for p in approval.pending(root)
                if p.run_id == run_id and p.tool == EMIT_TOOL
                and not getattr(p, "approved", False)]
    except Exception:                    # noqa: BLE001 — a surfacing read never changes a verdict
        swallowed()
        return []


def _human_bound_bases() -> Tuple[str, ...]:
    from .run_resolver import BASIS_EXPLICIT, BASIS_PINNED
    return (BASIS_EXPLICIT, BASIS_PINNED)


def check_write(root: str, path: str, run_id: Optional[str] = None,
                content: str = "", session_id: Optional[str] = None) -> GateOutcome:
    """THE decision: may this native write to `path` proceed? See the module docstring's table.

    Pure and total — it never raises and never writes. Every uncertainty (no root, no run, ambiguous
    run, unreadable state, an undeclared scope) resolves to ALLOW.

    `content` is the TEXT about to be written (`target_content` pulls it off the envelope). It is
    used for ONE thing: matching the literal markers a spec declared as DEFERRED. A caller that
    supplies none still gets every path-level check — the marker check simply has nothing to look
    at, which is an allow, not a guess."""
    from .plugin_runtime import localize_commands   # lazy: hook import budget
    if not path:
        return GateOutcome(True, "no target path")
    # 0.0.32 G1 — where the file IS (under a test root), never what it is called: `test_ids.py`
    # under `src/` is implementation (`GATE-TEST-PATH-NAME-PATTERN`).
    from .test_roots import is_test_file
    if is_test_file(root, path):
        return GateOutcome(True, "test file — always writable (you must be able to write the "
                                 "failing test)")
    if os.path.splitext(path)[1].lower() not in _SOURCE_EXTS:
        return GateOutcome(True, "not an implementation file")

    # RUN-REG structural (0.0.22 C1, R-C1a option C) — THIS session's own claim comes first. A
    # session that asked for a pipeline and whose registration came back is policed by exactly that
    # run, whatever else the repo holds (parallel runs, Jas 2026-10-09); one that asked and has NOT
    # registered waits. A session that never asked has no claim, and everything below is unchanged.
    unbound_session = False
    if session_id and run_id is None:
        from .run_intent import CLAIM_BOUND, CLAIM_NONE, CLAIM_OPEN, session_claim
        claim, claimed = session_claim(root, session_id)
        unbound_session = claim == CLAIM_NONE
        if claim == CLAIM_OPEN:
            return GateOutcome(
                False,
                localize_commands(f"{GATE_RUN_REG}: /mokata:brainstorm was started in this session, but no run is "
                f"registered for it yet, so {os.path.basename(path)} has no run to be checked "
                f"against. -> to unblock: let brainstorm do its step 1 (the `session_save` MCP "
                f"tool with register=true), or /clear to drop the pipeline and edit by hand.", root),
                gate=GATE_RUN_REG)
        if claim == CLAIM_BOUND:
            run_id = claimed

    run = resolve_run(root, run_id)
    # INT-2a (B-F4) + 0.0.32 G1 (`GATES-OFF-UNBOUND-AMBIGUOUS`) — a session that never asked for a
    # pipeline is policed by THE ONE RUN NO OTHER SESSION OWNS, and its gates-off has one meaning
    # and one sentence (`_unbound_run`). A pin or an explicit run is a human binding: unchanged.
    if unbound_session and run.basis not in _human_bound_bases():
        picked = _unbound_run(root, session_id, run)
        if isinstance(picked, GateOutcome):
            return picked
        run = picked
    if run.ambiguous:
        return GateOutcome(
            True, "two or more mokata runs have state here and no run is pinned — refusing to "
                  "guess which window this edit belongs to",
            notice=(
                "mokata: run-state gates are OFF for this window — this repo holds state for "
                f"{len(run.candidates)} runs and none is pinned, so mokata cannot tell which run "
                "your edits belong to and will not guess (it would risk blocking on another "
                "window's state). Pin one with MOKATA_SESSION_ID to re-enable enforcement."),
        )
    if run.run_id is None:
        # A2/F7 (0.0.19) — MESSAGE ONLY. The verdict is the SI.1 floor above (`:17-19`) and it
        # does not move: no run has state here, so no run is driving this edit, so this is not
        # our business and `allowed` stays True. What was missing is that the allow said NOTHING,
        # and a user watching mokata not block reads that silence as approval — #28's actual harm
        # is not "the gate is opt-in", it is "you cannot tell whether you have one". So the allow
        # now carries the same once-per-session NOTICE the ambiguous branch above already pairs
        # with its allow: one line per window, on the first implementation write, naming how to
        # turn enforcement ON. It is deliberately not a block — a gate that makes the editor
        # noisy is a gate that gets uninstalled, which is `:19` costing us everything.
        return GateOutcome(
            True, "no mokata run has state in this repo",
            notice=(
                localize_commands("mokata: run-state gates are OFF for this window — no mokata run has state in "
                "this repo, so mokata is not policing these edits (hand-editing outside a run "
                "is never blocked, by design). Start a tracked run with /mokata:brainstorm to "
                "turn enforcement on.", root)),
        )

    # SL.S3 (0.0.22 C2) — a BLOCK is stamped with the run whose state produced it, so the hook can
    # record it as an IN-LOOP catch for that run. Allows are left untouched (nothing was caught).
    out = _decide_for_run(root, path, run, content)
    if not out.allowed:
        from dataclasses import replace
        out = replace(out, run_id=run.run_id)
    return out


#: The ONE meaning of gates-off for an unbound session (0.0.32 G1); `{facts}` states the counts.
UNBOUND_OFF = ("mokata: run-state gates are OFF for this window — it is not bound to a mokata run, "
               "and no single run that another session does not own is here to police it ({facts}). "
               "Start /mokata:brainstorm in this window to have it tracked (or pin a run with "
               "MOKATA_SESSION_ID).")


def _owned_by_others(root: str, session_id: str) -> dict:
    """{run_id: [session ids]} for every run ANOTHER session's own registration claims — one scan
    of the intent records (bounded by sessions, never by runs). A read fault is no claim, which keeps
    a run policing: a fault never widens the exemption (`run_intent.run_claimants`' rule)."""
    from .errors import MokataError
    from .run_intent import INTENT_PREFIX
    owned: dict = {}
    d = state_dir(root)
    try:
        with os.scandir(d) as entries:
            names = [e.name for e in entries
                     if e.name.startswith(INTENT_PREFIX) and e.name.endswith(".json")]
    except OSError:
        return owned
    store = StateStore(d)
    for name in names:
        sid = name[:-len(".json")][len(INTENT_PREFIX):]
        if sid == session_id:
            continue
        try:
            data = store.read(INTENT_PREFIX + sid)
        except (OSError, ValueError, MokataError):   # one unreadable record: one unknown claimant
            continue
        rid = str(data.get("run_id") or "").strip() if isinstance(data, dict) else ""
        if rid:
            owned.setdefault(rid, []).append(sid)
    return owned


def _unbound_run(root: str, session_id: str, run: "RunResolution"):
    """0.0.32 G1 — which run polices an UNBOUND session (claim NONE, not pinned): the run the
    resolver names when no other session owns it; else the one run in the repo no other session
    owns; else none, and the allow carries `UNBOUND_OFF`. Returns a `RunResolution` or the OFF
    `GateOutcome`. Another session's run never polices this window and never makes it ambiguous.

    The candidates are the RESOLVER's: a shipped run is retired by the same filter
    (`run_resolver._unshipped`), so a finished run nobody owns never polices a window (round 1, M3)."""
    from .plugin_runtime import localize_commands   # lazy: hook import budget
    from .run_resolver import BASIS_SINGLE, _unshipped, run_ids
    owned = _owned_by_others(root, session_id)
    if run.run_id is not None and run.run_id not in owned:
        return run
    every = run_ids(state_dir(root))                 # never raises: an unreadable dir is {}
    candidates = _unshipped(root, every)             # the resolver's retirement, one filter
    unowned = [c for c in candidates if c not in owned]
    if len(unowned) == 1:
        return RunResolution(unowned[0], BASIS_SINGLE)
    theirs = [c for c in candidates if c in owned]
    return GateOutcome(
        True, "this session is not bound to a mokata run and no single unowned run polices it",
        notice=localize_commands(UNBOUND_OFF.format(
            facts=_unbound_facts(len(every) - len(candidates), theirs, unowned)), root))


def _unbound_facts(shipped: int, theirs: list, unowned: list) -> str:
    """The counts inside `UNBOUND_OFF`'s brackets: why no single run polices the window."""
    facts = []
    if not (shipped or theirs or unowned):
        facts.append("no run has state here")
    if theirs:
        names = ", ".join(theirs[:3]) + (", …" if len(theirs) > 3 else "")
        whose = "another session" if len(theirs) == 1 else "other sessions"
        facts.append(f"{len(theirs)} owned by {whose}: {names}")
    if len(unowned) > 1:
        facts.append(f"{len(unowned)} unowned, none pinned")
    if shipped:
        facts.append(f"{shipped} shipped")
    return "; ".join(facts)


def _decide_for_run(root: str, path: str, run: "RunResolution", content: str) -> GateOutcome:
    """The run-state gates for a write in a RESOLVED run (split out of `check_write` at C2 so a
    block can carry its run id). Same order, same verdicts."""
    from .plugin_runtime import localize_commands   # lazy: hook import budget
    store = StateStore(state_dir(root))
    has_approach = _exists(store, APPROACH_PREFIX, run.run_id)
    spec_data = _read(store, SPEC_PREFIX + run.run_id)
    has_spec = spec_data is not None or _exists(store, SPEC_PREFIX, run.run_id)

    # The positive trigger. No approach, no spec -> nothing past the brainstorm phase is on record.
    # SPLIT by whether a run is REGISTERED (a checkpoint on disk):
    #   * PH-GATE.S0 — a run IS registered ⇒ its persisted phase is still brainstorm (an approach
    #     is not yet approved and no spec is emitted), so an implementation write is premature. This
    #     is the idea→code jump doc 76 FU-1 names; it now exits 2, escapable only by the P14 override.
    #   * NO registered run ⇒ ordinary hand-editing in a mokata repo. Not policed — the SI.1
    #     fail-open floor, byte-identical (and it stays cheap: the override read is skipped here).
    if not has_approach and not has_spec:
        if not _run_registered(store, run.run_id):
            # A2a/F9 (0.0.19) — MESSAGE ONLY. The verdict is the SI.1 floor above (`:17-19`) and it
            # does not move: no registered run is driving this edit, so this is not our business
            # and `allowed` stays True. Stage 03 gave the `run.run_id is None` allow a voice; THIS
            # is the other silent one, and the worse of the two — a run whose id RESOLVES and is
            # then not policed reads as approval far more strongly than a repo holding no run at
            # all. Same `notice_once` marker, so a window is told once across BOTH branches.
            #
            # ⛔ THREE STATES, NEVER TWO (doc 85 §7g). `_run_registered` degrades an UNREADABLE
            # checkpoint to the same False as an ABSENT one — correct for the verdict, a LIE in a
            # sentence — so the wording asks `_checkpoint_unverifiable` which of the two this is.
            # The VERDICT is identical for both; only the sentence differs.
            why = _checkpoint_unverifiable(store, run.run_id)
            if why:
                notice = (
                    "mokata: run-state gates are OFF for this window — mokata could not read "
                    f"this run's checkpoint ({why}), so whether a mokata run is under way is "
                    "UNKNOWN and mokata will not block on state it could not read (this is not "
                    "the same as there being no run). Make mokata's state directory readable, "
                    "then re-check with mokata doctor.")
            else:
                notice = (
                    localize_commands("mokata: run-state gates are OFF for this window — this run has no REGISTERED "
                    "mokata pipeline, so mokata is not policing these edits (an unregistered run "
                    "with no approved approach or spec is not blocked, by design). Register one with /mokata:brainstorm to turn "
                    "enforcement on.", root))
            return GateOutcome(True, "no active mokata run — not policed", notice=notice)
        if GATE_PHASE in read_override(root, run.run_id):
            return GateOutcome(True, f"{GATE_PHASE}: overridden for this session",
                               gate=GATE_PHASE, overridden=True)
        if _progress_says_approved(store, run.run_id):
            # 0.0.29 lane G (#83) — MESSAGE ONLY, the verdict is the same block. An OBSERVATION of
            # two records, never a diagnosis: the progress record says approved + chosen, and no
            # approval is on record. (When the whole state directory refuses writes the progress
            # record is absent too, and the original text shows: the `session_save` answer at
            # approval time is the loud channel; this sentence is the second, best-effort one.)
            return GateOutcome(
                False,
                f"{GATE_PHASE}: this run's brainstorm progress records an approved, chosen "
                f"approach, but no approval is on record — its save may not have landed (if the "
                f"`session_save` answer that carried it said so). {os.path.basename(path)} is "
                f"implementation. Re-call `session_save` with the approved brainstorm, or "
                f"override: mokata gate override {GATE_PHASE} --reason \"<why>\"",
                gate=GATE_PHASE,
            )
        return GateOutcome(
            False,
            localize_commands(f"{GATE_PHASE}: brainstorm in progress — approve an approach first. "
            f"{os.path.basename(path)} is implementation, but no approach is approved for this run "
            f"yet. Explore and approve one approach (/mokata:brainstorm), or override: "
            f"mokata gate override {GATE_PHASE} --reason \"<why>\"", root),
            gate=GATE_PHASE,
        )

    overrides = read_override(root, run.run_id)

    # Gate 1 — spec-persisted. Fires AHEAD of the TDD gate, matching `engine/spec_gate.py`'s
    # documented order ("fired AHEAD of no-code-without-failing-test").
    if not has_spec:
        if GATE_SPEC in overrides:
            return GateOutcome(True, f"{GATE_SPEC}: overridden for this session",
                               gate=GATE_SPEC, overridden=True)
        # A3 (0.0.19) — MESSAGE ONLY, never the verdict (doc 85 §4). The block below is the same
        # block, on the same condition, returning the same `allowed=False` and the same gate id;
        # what changes is that when a spec emit is ALREADY WAITING ON THIS HUMAN, the exit that
        # REDEEMS the gate is named before the one that DISABLES it. Naming only `override` while
        # an approvable proposal sat on disk is what trained users to reach for the off-switch.
        awaiting_ids = _pending_emit_proposals(root, run.run_id)
        if awaiting_ids:
            from .awaiting import APPROVE_CMD, EMIT_FINISH_CMD
            approve = "  ".join(APPROVE_CMD.format(proposal_id=p) for p in awaiting_ids)
            return GateOutcome(
                False,
                localize_commands(f"{GATE_SPEC}: a spec emit is ALREADY WAITING ON YOU — approve it and this gate "
                f"opens. {os.path.basename(path)} is implementation. Run: {approve} — then re-run "
                f"`{EMIT_FINISH_CMD}` to land it. (Or emit afresh (/mokata:spec), or override: "
                f"mokata gate override {GATE_SPEC} --reason \"<why>\")", root),
                gate=GATE_SPEC,
            )
        return GateOutcome(
            False,
            localize_commands(f"{GATE_SPEC}: an approach is approved for this run but no spec is emitted — "
            f"{os.path.basename(path)} is implementation. Emit the spec first (/mokata:spec), "
            f"or override: mokata gate override {GATE_SPEC} --reason \"<why>\"", root),
            gate=GATE_SPEC,
        )

    # SI-DEV — the FORCED REGRESSION. An amendment is in flight: this run has left `develop` and is
    # back at SPEC, so development writes are blocked until the new scope is re-gated. Checked ahead
    # of the TDD gate because it outranks it: while the spec is being rewritten there is no approved
    # spec to be writing code against at all.
    amend = amend_from_state(_read(store, amend_key(run.run_id)))
    if amend.is_open:
        if GATE_SCOPE in overrides:
            return GateOutcome(True, f"{GATE_SCOPE}: overridden for this session",
                               gate=GATE_SCOPE, overridden=True)
        return GateOutcome(
            False,
            f"{GATE_SCOPE}: a spec amend is IN PROGRESS (v{amend.from_version} -> "
            f"v{amend.to_version}"
            f"{': ' + amend.item if amend.item else ''}) — this run has regressed to the SPEC "
            f"phase and development writes are blocked until the amendment is approved. Finish it "
            f"(mokata approve <id>, then re-run `{AMEND_FINISH_CMD}`), abandon it "
            f"({AMEND_ABORT_CMD}), or override: mokata gate override {GATE_SCOPE} "
            f"--reason \"<why>\"",
            gate=GATE_SCOPE,
        )

    # R4 — the 3-fix BREAKER. Three failed fix attempts at the same failure: the fourth blind fix is
    # blocked until the failure is root-caused (/mokata:debug) or a human takes it. Ahead of the TDD
    # gate because a RED test is exactly what a fix loop has — it must not license the fourth fix.
    if GATE_FIX_BREAKER not in overrides:
        from .loop_guard import breaker_message, tripped_failures
        tripped = tripped_failures(root, run.run_id)
        if tripped:
            return GateOutcome(False, breaker_message(tripped), gate=GATE_FIX_BREAKER)

    # Gate 2 — no-code-without-failing-test. The spec is emitted; implementation now requires a
    # failing test ON RECORD for this run. RED is the licence, not the violation.
    red = _red_set(store, run.run_id)
    if red is None:
        return GateOutcome(True, f"{GATE_TDD}: this run's TDD state is unreadable — failing open "
                                 f"rather than blocking on a state mokata cannot read",
                           gate=GATE_TDD)
    if not red:
        if GATE_TDD in overrides:
            return GateOutcome(True, f"{GATE_TDD}: overridden for this session",
                               gate=GATE_TDD, overridden=True)
        return GateOutcome(
            False,
            localize_commands(f"{GATE_TDD}: no failing test is on record for this run — {os.path.basename(path)} is "
            f"implementation. Write the failing test first and watch it fail (/mokata:test). "
            f"{_record_red_sentence()} Or override: mokata gate override {GATE_TDD} "
            f"--reason \"<why>\"", root),
            gate=GATE_TDD,
        )

    # SI-DEV — the RED an AMENDMENT owes. The red-set is a HIGH-WATER MARK, so mid-develop it is
    # already non-empty and the gate above waves everything through. A spec that just GREW would
    # therefore license implementation of the new behaviour with no failing test for it at all —
    # the exact hole the amendment was supposed to close. The amend record carries the tests its new
    # criteria owe (mapped by the completeness gate itself); they must be RED before the new work is.
    owed = amend.owed(red)
    if owed:
        if GATE_TDD in overrides:
            return GateOutcome(True, f"{GATE_TDD}: overridden for this session",
                               gate=GATE_TDD, overridden=True)
        return GateOutcome(
            False,
            localize_commands(f"{GATE_TDD}: the spec was amended to v{amend.to_version} and its new acceptance "
            f"criteria still owe a failing test — {', '.join(owed)} "
            f"{'is' if len(owed) == 1 else 'are'} not RED yet. Write "
            f"{'it' if len(owed) == 1 else 'them'} and watch "
            f"{'it' if len(owed) == 1 else 'them'} fail (/mokata:test). "
            f"{_record_red_sentence()} Or override: "
            f"mokata gate override {GATE_TDD} --reason \"<why>\"", root),
            gate=GATE_TDD,
        )

    # R2 (0.0.26) — PLAN ATTESTATION. Implementation proceeds only against the plan a human
    # approved: the persisted spec must still hash to the SHA-256 the committer sealed it with. A
    # mismatch (the plan changed after approval) or an unsealed spec (one approved before tasks[] +
    # the hash existed — user-owned `.mokata/` data, refused loudly per rule 1) BLOCKS, and is NOT
    # overridable: the way on is re-approval, never a waiver. A spec file that cannot be READ at all
    # stays the SI.1 fail-open floor above (`spec_data is None`) — unreadable is not "changed".
    if spec_data is not None:
        from .plan_tasks import attest
        attestation = attest(spec_data)
        if not attestation.ok:
            return GateOutcome(
                False,
                f"{GATE_SCOPE}: {attestation.reason}. {os.path.basename(path)} is implementation "
                f"and the plan it would implement is not the approved one.",
                gate=GATE_SCOPE,
            )

    # SI-DEV — the SCOPE. The spec is emitted, a failing test is on record, and nothing is being
    # amended: the only question left is whether this write is inside what the human APPROVED. It is
    # judged against the spec's declared scope and nothing else — and every undeclared case (no
    # scope section, an unreadable one, a spec that predates SI-DEV, an authorized list that draws
    # no map) fails OPEN. See `spec_scope.classify`.
    verdict = classify(scope_from_dict((spec_data or {}).get(SCOPE_KEY)), path, content, root=root)
    if not verdict.allowed:
        if GATE_SCOPE in overrides:
            return GateOutcome(True, f"{GATE_SCOPE}: overridden for this session",
                               gate=GATE_SCOPE, overridden=True)
        deferred = f" (deferred: {verdict.item})" if verdict.item else ""
        return GateOutcome(
            False,
            f"{GATE_SCOPE}: scope change — this write is outside spec v{_version_of(spec_data)}"
            f"{deferred}. {verdict.reason}. A user's instruction is authorization to ASK, not to "
            f"build: run `{AMEND_FINISH_CMD}` (gated — the new scope is re-approved and re-tested), "
            f"or override: mokata gate override {GATE_SCOPE} --reason \"<why>\"",
            gate=GATE_SCOPE,
        )

    # R2 (0.0.26) — TASK BY TASK. Inside the spec's scope, the write must also sit inside the
    # ACTIVE task's scope (`plan_tasks.active_task`: the cursor's current task, else the first open
    # task whose dependencies are done). Same gate, same P14 override as the spec scope above.
    if spec_data is not None:
        from .plan_tasks import TASKS_KEY, classify_task, read_cursor, tasks_from_state
        task_verdict = classify_task(tasks_from_state(spec_data.get(TASKS_KEY)),
                                     read_cursor(root, run.run_id), path, root=root)
        if not task_verdict.allowed:
            if GATE_SCOPE in overrides:
                return GateOutcome(True, f"{GATE_SCOPE}: overridden for this session",
                                   gate=GATE_SCOPE, overridden=True)
            return GateOutcome(
                False,
                f"{GATE_SCOPE}: outside the active task — {task_verdict.reason}. Develop works "
                f"task by task; widening a task is a plan change (`{AMEND_FINISH_CMD}`), or "
                f"override: mokata gate override {GATE_SCOPE} --reason \"<why>\"",
                gate=GATE_SCOPE,
            )

    return GateOutcome(True, f"{GATE_TDD}: a failing test is on record for this run")


def _version_of(spec_data: Optional[dict]) -> int:
    try:
        return int((spec_data or {}).get("version", 1) or 1)
    except (TypeError, ValueError):
        return 1


# ======================================================================================
# the once-per-session notice
# ======================================================================================

def notice_once(root: str, session_id: str, message: str) -> Optional[str]:
    """`message`, but only the FIRST time it is asked for in `session_id` — else None.

    The marker is created with `O_EXCL`, so the "first" is decided by the filesystem and two
    concurrent hooks cannot both emit. Transient state under `temp_local/` (ungated — P2 governs
    DURABLE writes). Never raises: if the marker cannot be written we simply say it once more,
    which is a repeated notice, never a block."""
    if not session_id:
        return message
    marker = os.path.join(state_dir(root), NOTICE_PREFIX + session_id)
    try:
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return None                                      # already said, this window
    except OSError:
        return message
    os.close(fd)
    return message


__all__ = [
    "BLOCK_EXIT", "GATES", "GATE_FIX_BREAKER", "GATE_PHASE", "GATE_REVIEW_LOOP",
    "GATE_STOP_EVIDENCE", "LOOP_GATES", "NATIVE_WRITE_LOOP_GATES", "OVERRIDABLE", "GATE_RUN_REG", "GATE_SCOPE", "GATE_SPEC", "GATE_TDD", "GateOutcome",
    "RunResolution", "APPROACH_PREFIX", "SPEC_PREFIX", "CHECKPOINT_PREFIX", "OVERRIDE_PREFIX",
    "MAX_SCAN_BYTES",
    "bash_command", "check_write", "find_mokata_root", "is_implementation_file",
    "is_implementation_path", "is_test_path",
    "notice_once", "override_key", "read_override", "resolve_run", "target_content", "target_path",
]
