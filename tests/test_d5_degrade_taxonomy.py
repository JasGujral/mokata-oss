"""D5 — DEGRADE_NOTICE EVERYWHERE + the MokataError taxonomy (0.0.13, "Correctness & Trust").

The bug: failures vanished into `except Exception: pass`. The user's feature silently didn't work,
doctor saw nothing, the ledger recorded nothing. D1+D2's "loud but lying" schema degrade was ONE
instance of a whole class; this stage sweeps the class.

Doc 74 counted "168 `except Exception` / ~25 bare `pass`". Re-counted at the head of this stage:
**210 `except Exception`, 2 `except BaseException`, ZERO bare `except:`** — the codebase grew, and
the bare-except count was simply wrong (there were none). Since 0.0.31 X2a every broad handler
re-raises or records itself through one door: `test_x2_errors_recorded.py` grades that.

What this file proves:

  * TAXONOMY — every exception class mokata defines subclasses `MokataError`, and the ones that
    mean "a capability degraded to a floor" subclass `DegradedCapability` carrying the right
    `failure_class` from `degrade.py`'s vocabulary. One vocabulary, not two. The AST sweep means a
    NEW exception class that forgets the base FAILS CI — the SI.4/SI.6 guard pattern, because the
    reason 210 sites existed is that nothing structurally noticed them.

  * NO BEHAVIOURAL CHANGE — re-parenting kept every secondary base (`LockTimeout` is still a
    `TimeoutError`, `SkillNotFound` still a `KeyError`), so every existing `except` clause in the
    codebase and in user code still catches exactly what it caught before.

  * THE NOTICE — a capability degrade is announced ONCE per subsystem, classed, and carries a
    remediation that is TRUE for that class (the D1 lesson: a schema failure must never be told to
    run `mokata sync`).

  * THE REGISTRY — the notices are remembered, so "what silently degraded?" has one answer.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import ast
import io
import os
import unittest

import _support  # noqa: F401  (puts src/ on the path)

from mokata import degrade
from mokata.degrade import (FAILURE_CORRUPT, FAILURE_DOC_SCHEMA, FAILURE_ENGINE, FAILURE_LOCAL_IO,
                            FAILURE_SCHEMA, FAILURE_TIMEOUT, FAILURE_UNREACHABLE, FAILURE_UNSET,
                            FAILURE_WAL, CapabilityDegradeNotice, emitted_notices, note_degraded,
                            reset_degrade_notices)
from mokata.errors import ControlSignal, DegradedCapability, MokataError, failure_class_of

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "mokata")

# The exception classes that mean "a capability could not be built — degrade to a documented
# floor", and the failure class each one honestly carries. This is the DESCRIPTIVE list: every
# entry has a real raiser in src/ (the D5 brief forbids inventing a class nothing raises).
DEGRADE_FAMILY = {
    "DsnUnset": FAILURE_UNSET,                      # the DSN env var was never set
    "PostgresUnavailable": FAILURE_UNREACHABLE,     # → the SQLite floor
    "VectorUnavailable": FAILURE_UNREACHABLE,       # → the lexical floor
    # DB.S4 — two embeddings-tier degrades, and they are ENGINE, not UNREACHABLE, on purpose.
    # `unreachable` renders as "the shared database is unreachable", and that sentence is false
    # for both: one is a local model file that would not load, the other is a perfectly healthy
    # index whose vectors were written by a different embedder. A misclassified failure sends the
    # user to check a connection that was never the problem.
    "ModelUnavailable": FAILURE_ENGINE,             # model2vec absent/unloadable → hashing
    "ModelNotCached": FAILURE_ENGINE,               # 0.0.29 C1: model not on disk, no fetch consent
    "EmbedderStampMismatch": FAILURE_ENGINE,        # embedder ≠ the stamp → lexical, + re-embed
    "SessionTransportUnavailable": FAILURE_UNREACHABLE,
    "SharedAuditUnavailable": FAILURE_UNREACHABLE,  # → the log stays LOCAL
    "SharedEventsUnavailable": FAILURE_UNREACHABLE,  # CM.S5 → the stream stays LOCAL
    "SubagentUnavailable": FAILURE_UNREACHABLE,     # → sequential flow
    "BackendError": FAILURE_UNREACHABLE,            # knowledge query → the grep floor
    "CrgUnavailable": FAILURE_UNREACHABLE,          # code-review-graph down → the AST floor
    # 0.0.29 E — the crg index is being rebuilt under the read (its stamp moved twice); the
    # ripple falls back to asking the tool per node, the same remedy as an unreachable index.
    "IndexBuilding": FAILURE_UNREACHABLE,
    # 0.0.26 O2 — the graph is healthy and holds no node for the target. Inherits BackendError's
    # class; the layer catches it BEFORE the degrade path, so it never reaches `note_degraded` and
    # never renders the "unreachable" sentence — the floor answers with a note naming both backends.
    "GraphNotIndexed": FAILURE_UNREACHABLE,
    # A1 (0.0.19) — the SIBLING, and the pairing is the point. `CrgUnavailable` says the tool
    # COULD NOT answer; this says it DID NOT — it is running, its pipe is open, and nothing came
    # back inside the bound. Two facts, two classes, two remedies (doc 85 §7g). It is deliberately
    # NOT a subclass: `except CrgUnavailable` would absorb it and the split would leave no mark.
    "CrgTimeout": FAILURE_TIMEOUT,                  # CRG alive and mute → the AST floor, LOUDLY
    "CrgVersionSkew": FAILURE_UNREACHABLE,          # CRG version out of range → the AST floor
    "_ProbeUnavailable": FAILURE_UNREACHABLE,       # teamdb's internal probe failure
    "_JournalUnavailable": FAILURE_UNREACHABLE,     # team_journal's connect failure
}

# Every OTHER exception class mokata defines is a HARD error: it propagates, nothing falls back,
# and `failure_class` is "" — honest, because there is no remediation to name. Listed explicitly
# so that adding a class forces a decision about which side of the line it is on.
HARD_ERRORS = {
    # 0.0.32 H7b — each refuses by name and changes nothing; the CLI door prints it (rc 1): a
    # memory.db carrying another schema (StoreSchemaRefused, left byte-identical), a filesystem
    # whose flock raises a non-contention errno (LockUnsupported, raised once, not retried), and a
    # recorded server that owns its port but does not answer (ServerBusy, no second server).
    "StoreSchemaRefused", "LockUnsupported", "ServerBusy",
    # 0.0.31 H3 — a routing declaration (group / neighbour / signals) missing, malformed or
    # contradicting its twin. HARD: the catalog build refuses and names the unit; a guessed group
    # would be a wrong --help, and there is no floor to fall back to.
    "CatalogError",
    # 0.0.30 G5 — the committed spec changed on disk while an amend in a fresh clone waited for the
    # human: refused inside the gate's commit, nothing written, no floor to fall back to.
    "CommittedCopyMoved",
    # 0.0.27 P46 CHANGE-EXPLAINER. HARD, each refusing with a message and writing nothing: a target
    # that is not session/run/range/live (BundleRefused), a page that fails the allowlist or a
    # document for an unknown bundle (PageRefused, SaveRefused), and a store directory that is a
    # link / reparse point / unsafe name, or a repo nobody set up (UnsafeStore). There is no floor
    # to fall back to: the only "fallback" would be writing through a link or showing an
    # unvalidated page.
    "BundleRefused", "PageRefused", "SaveRefused", "UnsafeStore",
    # 0.0.27 P21 — the gated merge. HARD, each named to the caller and never retried: git cannot be
    # run the safe way (`GitSafeError`), the index lock is busy/lost (`LockError`), a merge request
    # that cannot be answered as asked (`MergeGateError`), the full suite cannot run (`SuiteError`).
    # A merge has no floor to fall back to — a degraded merge is a wrong merge.
    "GitSafeError", "LockError", "MergeGateError", "SuiteError",
    # 0.0.28 F — the spec legs cannot be run as merge evidence as asked (not a session worktree, no
    # bound run, git cannot say where the tree is): HARD, named, nothing recorded.
    "SpecLegError",
    # 0.0.26 P0 — the IDE contract and route registry. HARD: a route two features own, or a
    # contract that does not parse, refuses to build the app — there is no floor to fall back to.
    "ContractError", "RouteConflict",
    # 0.0.27 P14 — a next-step hint built with no cited fact. HARD: a bug in a rule (a hint is
    # derived, never guessed); there is no floor to fall back to.
    "HintRefused",
    # 0.0.27 P5 — an "expand context" page whose side cannot be read (binary, gone, not in the
    # rev). HARD: nothing falls back — the route answers `state: "unavailable"` with the reason and
    # the gap stays unexpanded; there is no floor of lines it could show instead.
    "ContextUnavailable",
    # 0.0.27 P9 — one side of a changed image that cannot be shown (not on that side, too large,
    # not the image its name claims, unreadable). HARD: the route answers it with its state and the
    # words the page shows ("too large to diff - 200.0 MB, open externally"); there is no floor.
    "ImageUnavailable",
    # 0.0.26 R5 — an unbalanced `<private>` tag on a memory write. HARD: the write is refused; the
    # only "fallback" would be storing text the author marked private.
    "UnbalancedPrivateTag",
    # 0.0.27 P13 — a proof trace asked of a target that cannot be traced (no such run, a bad ref).
    # HARD: the route answers it as a refusal; a trace of a guessed target would be a false proof.
    "TraceRefused",
    # 0.0.31 X1 (SX-6) — `settings.small_route.test_roots` that is not a list of literal directories
    # (HARD: the route is refused; guessing a test root would exempt files from the bound), and a
    # git read the small-route measure needed (HARD inside `small_route`: each entry turns it into
    # `Unknown`, so the route is refused — never a measured number).
    "TestRootsInvalid", "_GitFailed",
    "MokataError", "AuthoringError", "BrainstormError", "BrainstormGateError",
    # 0.0.23 D15 — an intention's due condition that cannot be STORED (no condition, a date that
    # is not a date). HARD: the remember call returns an error and writes nothing — there is no
    # floor, since a reminder stored with a guessed due date is a wrong reminder.
    "IntentionError",
    # 0.0.23 D12 — the certification rig's stdio client lost its server (no answer, exit, non-JSON).
    # HARD: the criterion it was grading is reported FAIL with this message; nothing falls back.
    "McpClientError",
    "ConfigCommandError", "ConfigError",
    # DB.S7a — an edge kind outside the CLOSED typed set. HARD, and deliberately not a degrade:
    # there is no floor to fall to. Coercing an unknown kind to a default would store a relation no
    # traversal knows how to interpret, and dropping it silently would lose an assertion the caller
    # believed it had made. The whole point of a closed set is that admitting a kind is a reviewed
    # schema change — so an unrecognised one propagates and the write does not happen.
    "EdgeKindError",
    # 0.0.22 C1 — a run finish with no run to key it to, or no landing named. HARD: there is no
    # floor to fall to — a finish recorded run-less is one no reader can attribute, so it is not
    # written and the caller says so (the CLI exits 1, the MCP twin returns `recorded: false`).
    "FinishRefused",
    "GraphDegradedError", "LockTimeout",
    "ManifestError",
    "ManifestShareError", "MemoryDisabledError", "MemoryDocTooNew",
    "MemoryError", "MemoryShareError", "MigrateError", "NetworkEgressBlocked",
    "PhaseError", "PlanError", "ProvisionError", "RedBeforeGreenError", "RefineError",
    "RefineGateError",
    # 0.0.26 R4 — the review loop is over its cap (five failed rounds in a row). HARD: round six is
    # not recorded and there is no floor — the CLI exits 3 (ESCALATE), the MCP twin answers
    # `status: "escalate"`, and the human decides (`mokata gate override review-loop`).
    "ReviewLoopCapped",
    # 0.0.31 S3 — a review verdict below the kept High+Med on the run's saved review pages.
    # HARD: the verdict is not recorded; the MCP twin answers a `blocking` ValidationError.
    "ReviewPageFloor",
    # DB.S4 — the re-embed migration could not OPEN the vector index. Hard, not degraded, and
    # deliberately unlike every other memory path: a recall has a floor to fall to (lexical), a
    # MIGRATION has none. Silently doing nothing while reporting success is how a user ends up
    # trusting a stale index — the exact outcome the stamp binding exists to prevent.
    "ReembedError",
    # THE NAME/PATH INVARIANT (0.0.18) — a value offered as a repo NAME is spelled like a PATH.
    # HARD, and there is genuinely no floor: a value that cannot be a name cannot be half a name,
    # and coercing it would write into the index the exact thing `repo_paths` exists to keep out.
    # It carries a secondary `ValueError` base for the same reason `LockTimeout` carries
    # `TimeoutError` — every caller that already wrapped `os.path.relpath` in `except ValueError`
    # keeps working, which is what makes routing a producer a one-line change.
    "NotARepoName",
    "RevertError",
    # 0.0.31 S0 — a spec `domains` value no registry entry names. HARD: there is no floor — a
    # dropped domain is a skill silently not loaded; it carries `ValueError` for existing catchers.
    "UnknownDomain",
    "SessionBundleError", "SetupError", "ConfigWriteRefused", "HarvestError", "SkillNotFound", "SkillSourceError", "StackError",
    # MCP-R.D1d — a caller-side bad ARGUMENT on the MCP surface. Hard, not degraded: nothing fell
    # back to a floor and no weaker answer was substituted, the call simply did not run. It
    # propagates to `_serve`, which converts it to a `status:"refused"` result.
    "ValidationError",
    "VaultError",
    # SECRET-IGNORE — all three REFUSE, none degrades, and that is the whole point of the
    # feature's safety. `NotIgnorable` (the token IS a recognised credential shape) and
    # `IgnoreError` (bad path / blank reason / nothing to ignore) propagate to the CLI as a
    # non-zero exit. `TamperedIgnoreFile` is the one that would be TEMPTING to model as a
    # degrade — "the ignore list is unreadable, carry on without it" — and it deliberately is
    # not: there is no floor to fall to, because the two candidate floors are "honour a store
    # nobody can vouch for" and "silently suppress nothing while the user believes they are
    # suppressed". `load_for_scan` converts it to `(None, <loud notice>)` at the ONE call site
    # that must never raise (the scanner), which is a named refusal with a printed reason — not
    # a silent fallback.
    "IgnoreError", "NotIgnorable", "TamperedIgnoreFile",
    # SIMP.S3 (0.0.18 stage 10) — a repo asked for a channel this release REMOVED, and it holds
    # data. HARD, and the classification is the interesting half: a `DegradedCapability` means
    # there is a floor that gives a WEAKER BUT TRUE answer, and here the only candidate floor is
    # the empty SQLite store. That does not answer "open my Obsidian vault" weakly; it answers it
    # wrongly, and reporting "0 items" for a store mokata can no longer open is the §7g collapse
    # the refusal exists to refuse. So there is nothing to fall back to, `failure_class` is ""
    # and honest, and it propagates.
    "RemovedChannelError",
    # 0.0.23 C1 — `mokata ide` refuses a path from the page that is not a plain repo-relative name
    # inside the repository (traversal, absolute, drive, symlink out). HARD: answered 400, nothing
    # is opened, and there is no weaker-but-true answer to fall back to.
    "PathRefused",
    # 0.0.27 P4 — Copy Ref / Copy with Context / Find Usages. HARD, all three: `RefRefused` (a ref,
    # path, line or symbol id that names no one place — answered 400, never a guessed location),
    # `Expired` (a replaced, discarded or pre-restart result — answered 410, never another result's
    # rows) and `SpillFull` (the spill could not be written — the job FAILS; a result is complete
    # or absent, never cut at the byte the disk ran out). None has a weaker-but-true answer.
    "RefRefused",
    "Expired",
    "SpillFull",
    # 0.0.29 lane B (ruling D16) — the Windows cmd guard refused a statusLine / baseline line BY
    # NAME, with the reason and the fix. HARD: nothing falls back; the line does not run, the
    # statusLine shows a visible refusal and `mokata doctor` lists it. Also an `OSError`, so every
    # door caller's "could not start" path still holds.
    "CmdLineRefused",
    # 0.0.29 H4 — a private-set record that exists but is refused (foreign, weak, not a regular
    # file). HARD: "no record" and "a refused record" are different answers; nothing falls back to
    # the refused bytes, and each surface names the file and `mokata doctor --fix`.
    "RecordRefused",
    # 0.0.30 C (ST-8) — a state file that exists but the state door could not read, on a key whose
    # policy is REFUSE. HARD: the bytes are untouched, the mutator never ran, and the line names the
    # file, a fixed code and `mokata doctor --fix`. Not an OSError/ValueError on purpose.
    "StateUnreadable",
    # 0.0.30 C (D22) — a state KEY that would name a file outside the store (empty, absolute,
    # a separator, `..`). HARD: nothing is opened; a bundle carrying one is refused whole.
    "StateKeyRefused",
    # 0.0.29 H-a round 2 (M3) — a settings file `mokata doctor --fix` was about to rewrite differs
    # from the bytes its plan showed. HARD: nothing is written to it; the apply names it and rc is 1.
    "ChangedSincePlan",
    # 0.0.23 C2 — a regex the user typed that does not compile. HARD: the reason is shown; a silent
    # switch to a literal search would answer a question nobody asked.
    "BadPattern",
    # 0.0.23 C3 — a graph-view request with a missing or unknown parameter. HARD: answered 400.
    "BadRequest",
    # 0.0.26 P32 — a health action (rebuild an index, update mokata) that ran and reported failure.
    # HARD: its job ends `failed` with the action's own message (the Activity drawer and the panel
    # show it); nothing is retried behind the human's back. (P32 removed lane S's `TimedOut`,
    # `ClientGone` and `Abandoned` with the deadline they served.)
    "ActionFailed",
    # 0.0.26 P39 — the Welcome screen's gate: `ConsentStale` (the click carried a token for a plan
    # that is not the one in force — never shown, or changed since) and `Unavailable` (the action
    # cannot run here now: already set up, a dependency missing, a build running). HARD: answered
    # 409 / `available: false` with the reason; nothing starts, and there is no weaker action to
    # run in its place — a consent is for exactly what was shown.
    "ConsentStale",
    "Unavailable",
    # 0.0.25 ID2 — the embedded terminal refuses a request it will not serve (a program outside the
    # closed set, the cap reached, an unknown id, a platform with no pty). HARD: answered 4xx with
    # the reason; nothing is spawned, and there is no weaker process to start instead.
    "TerminalRefused",
    # 0.0.30 TR-1 / TR-3 (lane B). HARD, each refusing with a message and recording nothing: a human
    # act that cannot proceed (HumanActError — no passphrase file, a shared directory, a tampered
    # record), a command lane 0 cannot read (ScanError — the hook then fails open LOUDLY), and tests
    # that cannot be observed as asked (ObserveError — no runnable test command, no run). There is
    # no weaker act to perform instead: a passphrase cannot be half-checked.
    "HumanActError",
    "ScanError",
    "ObserveError",
    # 0.0.30 round 3 (H-A) — the manifest door refusing a trusted-key change the person did not make.
    # HARD: nothing is written and nothing weaker is written instead.
    "TrustedKeysChanged",
    # 0.0.30 round 4 (D21 H1) — a caller-named destination inside `.mokata/` or `.claude/`. HARD:
    # nothing is written there or anywhere instead.
    "ProtectedDestination",
    # 0.0.25 ID2 — an IDE → session context item that cannot be sent (uncontained path, sensitive
    # file, bad lines, still a secret after redaction). HARD: answered 400, nothing is stored; a
    # partial send would put text the human did not choose (or a secret) into the session.
    "ContextRefused",
    # 0.0.27 P12 — the activity timeline refuses a bad question (no session id, a `before` that is
    # not the previous page's `next` cursor). HARD: answered 400 with the reason
    # (`ide/features/activity.py`); nothing is served, and there is no weaker page to return —
    # a guessed cursor would show a slice of the history nobody asked for.
    "ActivityRefused",
    # 0.0.27 P24 — the read-only LSP bridge (`ide/lsp.py`). HARD, all three: `MethodRefused` (a
    # write-shaped LSP method was about to be sent — it was not; there is no weaker write to make),
    # `ServerGone` (the language server exited with a question pending — the question fails at
    # once; the route's graph answer is LABELLED `source: graph` + `lsp.state: crashed`, never
    # passed off as the server's) and `ServerError` (the server answered a JSON-RPC error, shown
    # with its code). None of them falls back silently.
    "MethodRefused", "ServerGone", "ServerError",
    # 0.0.29 A (D14) — `ServerSilent`: a call-hierarchy question the server said nothing about for
    # `lsp.CALLS_SILENCE_S`. HARD: the question is cancelled and the route answers from the call
    # graph LABELLED `lsp.state: no-answer` with the NOT RUN sentence; never passed off as the server's.
    "ServerSilent",
    # 0.0.27 P8 — a file that cannot be shown as a table (NUL bytes, UTF-32, unreadable). HARD:
    # answered as a 200 whose `state` + `note` say why in plain words (`ide/features/table.py`);
    # there is no weaker rendering to fall back to — a guess at the encoding is garbage on screen.
    "NotATable",
    # 0.0.28 E1 — the key walker met an END that closes a base64 run longer than it could hold
    # back (`govern/secrets.KeyRunTooLong`): the run's start already went by. HARD: every line site
    # turns it into its own refusal (copy refused, context refused, "inside" for a window); there
    # is no weaker-but-true answer — the rest of the key would go out.
    "KeyRunTooLong",
}

# Hard errors that fail CLOSED (nothing degrades to a floor) but are still ABOUT a schema, so
# doctor can say WHICH. Two, and the distinction between them is the point:
#   ProvisionError    the shared DB's DDL could not be applied → FAILURE_SCHEMA.
#   MemoryDocTooNew   D6 — a memory DOC declares a schema this build does not speak (a teammate on
#                     a newer mokata wrote it) → FAILURE_DOC_SCHEMA. NOT a DegradedCapability: the
#                     only "floor" available is "write it anyway, minus the fields you couldn't
#                     read", and that floor IS the bug. So it refuses instead of degrading.
CLASSED_HARD_ERRORS = {"ProvisionError": FAILURE_SCHEMA,
                       "MemoryDocTooNew": FAILURE_DOC_SCHEMA}

# The THIRD side of the line, and the only one that is not an error at all: a private CONTROL-FLOW
# signal — a `raise` used to leave a block, caught within a few lines by the frame that armed it.
#
# These are deliberately NOT `MokataError`s. `except MokataError` means "catch a failure mokata
# DEFINED"; a signal reports no failure, so letting a domain-error handler intercept one converts a
# designed non-local exit into a silently skipped one — the exact bug-swallowing D5 exists to end.
# They are still SWEPT (the AST sweep below recognises the `ControlSignal` base), so the escape
# hatch is a NAMED classification, not a hole: a new signal that forgets it fails CI like any other
# unclassified class.
#
#   _GroupRollback  DB.S6/I1 — rolls one approval's transaction back when a member loses its CAS.
#                   Nothing degraded and nothing failed: the compare-and-set did precisely its job,
#                   the group is left untouched in the shared store, and the human is asked. Caught
#                   one frame up, unconditionally; it never escapes `team_journal`.
#   Cancelled       0.0.26 P32 — a job's Cancel (or its last viewer leaving): raised at the next
#                   checkpoint of the walk doing the work (`knowledge.cancel.checkpoint`) and caught
#                   by the job runner that armed the flag, which marks the job `cancelled`. Nothing
#                   failed; an `except MokataError` in the layer must not swallow it and carry on.
#   _Unknown        0.0.27 P14 — a fact the next-step ladder needed could not be settled (an
#                   unreadable store, a read bound reached). Caught one frame up in
#                   `hints.derive_batch`, where it becomes the answer `status: unknown` naming the
#                   store. Nothing is swallowed: the reason IS the answer.
# 0.0.27 P46 r5 N3 — an oversize bundle whose spill was released (NeedsRebuild) or whose spill
# file vanished under a read (SpillGone, caught in explain/store.py and turned into NeedsRebuild).
# Neither is an error a user sees: both ROUTE the request to a rebuild that runs as a job with
# progress and Cancel — the tool answers `building`, never a failure and never an inline build.
# 0.0.29 lane G: `Silent`/`Spooled` (baseline.py) are raised from the door's progress hook to end
# a run and caught by `baseline_status` a few lines up — control flow, not failures.
CONTROL_SIGNALS = {"_GroupRollback", "Cancelled", "_Unknown", "NeedsRebuild", "SpillGone",
                   "Silent", "Spooled"}


def _exception_classes():
    """Every exception class defined in src/, by AST — so a new one cannot be added without this
    test seeing it. Keyed by name → (relpath, base names)."""
    found = {}
    # This asks what mokata SHIPS, and `sync-public.sh` mirrors with `rsync`, so an untracked
    # `.py` under `src/` really is published: the corpus is what ships, not what is committed.
    for rel, path in _support.iter_files(SRC, _support.SHIPS):
        if not rel.endswith(".py"):
            continue
        rel = os.path.normpath(rel)
        with open(path, "r", encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=path)
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            bases = [b.id for b in node.bases if isinstance(b, ast.Name)]
            bases += [b.attr for b in node.bases if isinstance(b, ast.Attribute)]
            looks_like_error = (
                node.name.endswith(("Error", "Unavailable", "Timeout", "Blocked", "NotFound"))
                or any(b.endswith(("Error", "Exception", "Unavailable")) for b in bases)
                # after D5 a re-parented class's base is MokataError/DegradedCapability, which
                # the suffix rules above would miss (`DsnUnset` names neither) — the sweep must
                # still SEE it, or a re-parented class reads as "stale" and gets deleted.
                or "DegradedCapability" in bases or "MokataError" in bases
                # DB.S6 — a control-flow signal names neither error base and its own name
                # matches no suffix rule, so without this the sweep would go BLIND to the one
                # family that is allowed out of the error taxonomy — and "allowed out" would
                # quietly become "unnoticed".
                or "ControlSignal" in bases)
            if looks_like_error and node.name not in ("DegradedCapability", "MokataError",
                                                      "ControlSignal"):
                found[node.name] = (rel, bases)
    return found


class TestTheTaxonomyIsComplete(unittest.TestCase):
    """Every exception mokata defines is a MokataError. A new one that forgets FAILS here."""

    def test_every_exception_class_is_classified(self):
        classes = _exception_classes()
        known = set(DEGRADE_FAMILY) | HARD_ERRORS | CONTROL_SIGNALS
        unclassified = sorted(set(classes) - known)
        detail = "\n".join(f"    {n}  ({classes[n][0]})" for n in unclassified)
        self.assertEqual(
            unclassified, [],
            "UNCLASSIFIED EXCEPTION CLASS(ES) — a new exception appeared in src/ and nobody said "
            "whether it is a DEGRADE (a capability fell back to a floor → subclass "
            "DegradedCapability + name its failure_class), a HARD error (it propagates → subclass "
            "MokataError, failure_class stays \"\"), or a CONTROL SIGNAL (it is not a failure at "
            "all → subclass ControlSignal + list it in CONTROL_SIGNALS).\n\n" + detail)

    def test_the_register_carries_no_stale_entries(self):
        """A classification for a class that no longer exists is a lie that makes the next reader
        trust the whole list less (the SI.6 rule)."""
        classes = _exception_classes()
        stale = sorted((set(DEGRADE_FAMILY) | HARD_ERRORS | CONTROL_SIGNALS)
                       - set(classes) - {"MokataError"})
        self.assertEqual(stale, [], f"these classes no longer exist — remove them: {stale}")

    def test_every_mokata_exception_subclasses_MokataError(self):
        """The point of a base: `except MokataError` catches a failure mokata DEFINED, and does not
        catch an AttributeError from a typo. 210 `except Exception` handlers could not tell those
        apart — which is why every one of them was silently a bug-swallower too.

        The control-signal family is exempt BY NAME, not by accident — see the test below, which
        pins the opposite property for exactly the classes named in `CONTROL_SIGNALS`."""
        exempt = CONTROL_SIGNALS | {"ControlSignal"}
        for name, cls in sorted(_live_classes().items()):
            if name in exempt:
                continue
            with self.subTest(cls=name):
                self.assertTrue(issubclass(cls, MokataError),
                                f"{name} must subclass MokataError (errors.py)")

    def test_a_control_signal_is_NOT_catchable_as_a_mokata_error(self):
        """The exemption, stated as the property it buys. A signal means "unwind to there", not
        "this failed" — so a caller catching mokata's failures must not intercept one and skip the
        unwind the raiser depends on."""
        live = _live_classes()
        for name in sorted(CONTROL_SIGNALS):
            with self.subTest(cls=name):
                cls = live[name]
                self.assertTrue(issubclass(cls, ControlSignal),
                                f"{name} is registered as a control signal — it must carry the "
                                f"ControlSignal base so the sweep above can still see it")
                self.assertFalse(issubclass(cls, MokataError),
                                 f"{name} is control flow, not a failure — `except MokataError` "
                                 f"must not be able to swallow it")

    def test_the_degrade_family_subclasses_DegradedCapability_with_its_class(self):
        live = _live_classes()
        for name, expected in sorted(DEGRADE_FAMILY.items()):
            with self.subTest(cls=name):
                cls = live[name]
                self.assertTrue(issubclass(cls, DegradedCapability),
                                f"{name} means 'a capability fell back to a floor' — it must "
                                f"subclass DegradedCapability")
                self.assertEqual(cls.failure_class, expected,
                                 f"{name} carries the wrong failure_class — degrade.py owns this "
                                 f"vocabulary and the exception must speak it")

    def test_a_hard_error_carries_no_failure_class(self):
        """"" is the honest value: it propagates, nothing falls back, there is no remediation to
        name. Inventing a class for it would be a word no failure ever earns."""
        live = _live_classes()
        for name in sorted(HARD_ERRORS - {"MokataError"} - set(CLASSED_HARD_ERRORS)):
            with self.subTest(cls=name):
                self.assertEqual(live[name].failure_class, "",
                                 f"{name} is a hard error — it must not claim a degrade class")

    def test_the_classed_hard_errors(self):
        live = _live_classes()
        for name, expected in CLASSED_HARD_ERRORS.items():
            self.assertEqual(live[name].failure_class, expected)
            self.assertFalse(issubclass(live[name], DegradedCapability),
                             f"{name} fails CLOSED — it is not a degrade")


class TestReParentingChangedNoBehaviour(unittest.TestCase):
    """The re-parenting must be invisible to every existing `except` clause — in the codebase AND
    in user code. A taxonomy that breaks callers is not worth having."""

    def test_secondary_bases_are_preserved(self):
        live = _live_classes()
        self.assertTrue(issubclass(live["LockTimeout"], TimeoutError),
                        "LockTimeout is caught as a TimeoutError — `except TimeoutError` must "
                        "still catch it")
        self.assertTrue(issubclass(live["SkillNotFound"], KeyError),
                        "SkillNotFound is caught as a KeyError")
        self.assertTrue(issubclass(live["SkillSourceError"], RuntimeError))
        self.assertTrue(issubclass(live["NetworkEgressBlocked"], RuntimeError))

    def test_subclass_relationships_within_the_taxonomy_are_preserved(self):
        live = _live_classes()
        self.assertTrue(issubclass(live["BrainstormGateError"], live["BrainstormError"]))
        self.assertTrue(issubclass(live["MemoryDisabledError"], live["MemoryError"]))
        self.assertTrue(issubclass(live["RefineGateError"], live["RefineError"]))

    def test_raising_sites_still_construct_the_same_way(self):
        """No __init__ was touched: DsnUnset still takes (and exposes) the env-var NAME."""
        from mokata.dsn import DsnUnset
        exc = DsnUnset("MOKATA_PG_DSN")
        self.assertEqual(exc.env_name, "MOKATA_PG_DSN")
        self.assertIn("MOKATA_PG_DSN", str(exc))
        self.assertEqual(failure_class_of(exc), FAILURE_UNSET)

    def test_failure_class_of_a_plain_python_bug_is_empty(self):
        """The distinction the whole stage rests on: a designed degrade is classed; an
        AttributeError from a typo is not, and a site can now tell them apart in code."""
        self.assertEqual(failure_class_of(AttributeError("typo")), "")
        self.assertEqual(failure_class_of(ValueError("bad")), "")

    def test_an_instance_may_override_the_class_stamp(self):
        """D1's per-instance stamp: the SAME PostgresUnavailable means UNREACHABLE from a dead host
        and SCHEMA from a denied CREATE, and the remediation differs. The instance wins."""
        from mokata.memory.backends_postgres import PostgresUnavailable
        exc = PostgresUnavailable("relation does not exist")
        self.assertEqual(failure_class_of(exc), FAILURE_UNREACHABLE)
        exc.failure_class = FAILURE_SCHEMA
        self.assertEqual(failure_class_of(exc), FAILURE_SCHEMA)


class TestTheCapabilityNotice(unittest.TestCase):
    """The non-team degrade notice: MS.S4's WalDegradeNotice pattern, generalized once."""

    def setUp(self):
        reset_degrade_notices()
        self.addCleanup(reset_degrade_notices)

    def test_it_names_the_subsystem_the_fallback_and_the_class(self):
        out = io.StringIO()
        note_degraded("ledger", FAILURE_CORRUPT,
                      fallback="the hash-chain could NOT be verified",
                      fix="restore the audit ledger, then re-run `mokata doctor`",
                      out=out.write)
        line = out.getvalue()
        self.assertIn("ledger", line)
        self.assertIn("DEGRADED", line)
        self.assertIn("the hash-chain could NOT be verified", line)
        self.assertIn("restore the audit ledger", line)

    def test_it_does_NOT_claim_writes_are_journaled(self):
        """The CM.S2 team notice opens "Writes are journaled and NOT lost" — a claim about the TEAM
        WRITE PATH. On a corrupt ledger it is not merely irrelevant, it is UNTRUE, and a false
        reassurance is exactly the D5 bug wearing a helpful face."""
        out = io.StringIO()
        note_degraded("ledger", FAILURE_CORRUPT, fallback="x", fix="restore it", out=out.write)
        self.assertNotIn("journaled", out.getvalue())

    def test_it_never_interpolates_a_path(self):
        """Secret-safety (CM.S1): a notice names the subsystem and the class, never a directory
        layout."""
        notice = CapabilityDegradeNotice(subsystem="memory-journal", env_name="",
                                         failure_class=FAILURE_LOCAL_IO,
                                         fallback="reads fell back to the bare backend",
                                         detail="Permission denied")
        self.assertNotIn("/", notice.render().replace("`mokata", "").split("(")[0])

    def test_exactly_one_notice_per_subsystem_per_process(self):
        """A briefing or a recall loop must not spam. CM.S2's machinery, unforked."""
        out = io.StringIO()
        first = note_degraded("code-graph", FAILURE_UNREACHABLE, fallback="grep floor",
                              fix="check the graph tool", out=out.write)
        second = note_degraded("code-graph", FAILURE_UNREACHABLE, fallback="grep floor",
                               fix="check the graph tool", out=out.write)
        self.assertTrue(first)
        self.assertFalse(second, "the second notice for the same subsystem must be suppressed")
        self.assertEqual(out.getvalue().count("DEGRADED"), 1)

    def test_two_subsystems_both_speak(self):
        """A window that is both graph-degraded and ledger-degraded is telling the user two
        different true things, and must be able to say both (the MS.S4 rule)."""
        out = io.StringIO()
        note_degraded("code-graph", FAILURE_UNREACHABLE, fallback="grep", fix="x", out=out.write)
        note_degraded("ledger", FAILURE_CORRUPT, fallback="unverified", fix="y", out=out.write)
        self.assertEqual(out.getvalue().count("DEGRADED"), 2)

    def test_the_team_notice_is_untouched(self):
        """CM.S2/D1/D2's notice must render byte-identically — D5 ADDS a shape, it does not bend
        the existing one into saying something new."""
        from mokata.degrade import DegradeNotice
        notice = DegradeNotice(subsystem="memory", env_name="MOKATA_PG_DSN",
                               failure_class=FAILURE_SCHEMA, detail="d")
        rendered = notice.render()
        self.assertIn("served from the LOCAL fallback, NOT shared team memory", rendered)
        self.assertIn("Writes are journaled and NOT lost", rendered)
        self.assertIn("mokata team init", rendered)

    def test_every_failure_class_has_a_label(self):
        """A class with no label renders as its raw slug — a word the user has to decode."""
        for fc in (FAILURE_UNSET, FAILURE_UNREACHABLE, FAILURE_SCHEMA, FAILURE_WAL,
                   FAILURE_LOCAL_IO, FAILURE_CORRUPT, FAILURE_ENGINE):
            notice = CapabilityDegradeNotice(subsystem="s", env_name="", failure_class=fc)
            self.assertNotEqual(notice.class_label, fc, f"{fc} has no human label")


class TestTheEmittedNoticeRegistry(unittest.TestCase):
    """"What silently degraded?" — before D5 this had NO answer: the notice printed once into a
    scrollback and was gone."""

    def setUp(self):
        reset_degrade_notices()
        self.addCleanup(reset_degrade_notices)

    def test_emitted_notices_starts_empty(self):
        self.assertEqual(emitted_notices(), [])

    def test_an_emitted_notice_is_remembered(self):
        note_degraded("code-graph", FAILURE_UNREACHABLE, fallback="the grep floor",
                      fix="check the graph tool", out=lambda _m: None)
        notices = emitted_notices()
        self.assertEqual(len(notices), 1)
        self.assertEqual(notices[0].subsystem, "code-graph")
        self.assertEqual(notices[0].failure_class, FAILURE_UNREACHABLE)

    def test_a_repeat_does_not_double_record(self):
        for _ in range(3):
            note_degraded("ledger", FAILURE_CORRUPT, fix="x", out=lambda _m: None)
        self.assertEqual(len(emitted_notices()), 1)

    def test_an_isolated_seen_set_does_not_pollute_the_session_registry(self):
        """A test's forced failure must not show up in a real doctor run."""
        note_degraded("code-graph", FAILURE_UNREACHABLE, fix="x", out=lambda _m: None,
                      seen=set())
        self.assertEqual(emitted_notices(), [],
                         "an injected `seen` is an isolated group — it must not be recorded")


class TestDoctorAnswersWhatDegraded(unittest.TestCase):
    """D5 item 4 — `mokata doctor` surfaces the session's emitted notices.

    Before this, "what silently degraded?" had no answer even after D5 made the degrades loud: the
    notice printed ONCE into a scrollback and was gone. The user who scrolled past it — or who never
    saw it, because it fired inside a hook while they were reading code — had no way to ask again.
    A degrade you cannot ask about is only marginally better than one that never spoke (P16/P17)."""

    def setUp(self):
        reset_degrade_notices()
        self.addCleanup(reset_degrade_notices)

    def test_a_healthy_session_prints_nothing(self):
        """No permanent "0 degrades" line. A section that is almost always empty and always present
        is a section the user learns to skip — and it is the one that matters when it is not."""
        from mokata.govern.doctor import render_degrade_report
        self.assertEqual(render_degrade_report(), "")

    def test_doctor_lists_every_subsystem_that_degraded(self):
        from mokata.govern.doctor import render_degrade_report
        note_degraded("code-graph", FAILURE_UNREACHABLE, fallback="recall is on the lexical floor",
                      fix="check the graph tool", out=lambda _m: None)
        note_degraded("secret-guard", FAILURE_ENGINE,
                      fallback="writes are NOT being scanned for secrets",
                      fix="reinstall mokata", out=lambda _m: None)
        report = render_degrade_report()

        self.assertIn("degraded this session (2)", report)
        self.assertIn("code-graph", report)
        self.assertIn("secret-guard", report)
        # each carries its CLASS and its REMEDIATION — the D1 lesson: a notice that names the wrong
        # fix is worse than none, because the user runs it and it changes nothing, forever.
        self.assertIn("writes are NOT being scanned for secrets", report)
        self.assertIn("reinstall mokata", report)
        self.assertIn("check the graph tool", report)

    def test_the_report_rides_on_the_DoctorReport(self):
        """It is a field on the report, not a print — so the MCP/JSON consumers of doctor see it
        too, and it cannot be lost by a surface that renders its own layout."""
        from mokata.govern.doctor import DoctorReport
        note_degraded("ledger", FAILURE_CORRUPT, fallback="the hash-chain could NOT be verified",
                      fix="restore the ledger", out=lambda _m: None)
        from mokata.govern.doctor import render_degrade_report
        rendered = DoctorReport(findings=[], degrade_report=render_degrade_report()).render()
        self.assertIn("ledger", rendered)
        self.assertIn("the hash-chain could NOT be verified", rendered)

    def test_a_capability_notice_never_claims_the_team_write_reassurance(self):
        """The cross-check that ties the stage together: doctor must not tell a user whose LEDGER is
        corrupt that "writes are journaled and NOT lost" — that sentence is about the team write
        path and is simply untrue here. This is the D1+D2 bug ("loud but lying") in a new costume,
        and it is the one D5 must not reintroduce while making everything else loud."""
        from mokata.govern.doctor import render_degrade_report
        note_degraded("ledger", FAILURE_CORRUPT, fallback="the hash-chain could NOT be verified",
                      fix="restore the ledger", out=lambda _m: None)
        self.assertNotIn("journaled", render_degrade_report())


def _live_classes():
    """The exception classes, IMPORTED — so we assert on real MROs, not on source text."""
    from mokata import netguard, oslock, skills, stacks, teamdb, team_audit, team_journal, vault
    # CM.S5 (0.0.21 stage 11) — `SharedEventsUnavailable`, the shared event store's degrade.
    from mokata import team_events
    # 0.0.22 C1 — `FinishRefused`, the run finish's hard refusal.
    from mokata import progress_events
    # 0.0.22 D6 — `HarvestError`, the session-harvest CLI's usage refusal.
    from mokata import harvest
    # 0.0.23 D12/D15 — `McpClientError` (the cert rig's stdio client), `IntentionError` (PM.S1).
    from mokata import harness_cert
    # 0.0.31 H3 — `CatalogError`, the catalog build's refusal of a bad routing declaration.
    from mokata import catalog
    from mokata.memory import intentions
    from mokata import config, config_cmd, brainstorm, dsn, manifest, pipeline, plans, refine
    from mokata import agent_skills, harness_setup, session_bundle, session_transport, share
    # SIMP.S3 (0.0.18 stage 10) — `RemovedChannelError` lives here, beside the REMOVED registry
    # whose refusal it carries.
    from mokata import deprecation
    # 0.0.31 X1 — `TestRootsInvalid`, `_GitFailed` (the small route's two hard errors).
    from mokata import small_route, test_roots  # noqa: F401
    # 0.0.32 H7b — `ServerBusy` (a busy review window is not a dead one; `LockUnsupported` and
    # `StoreSchemaRefused` arrive through `oslock` and the memory backends above).
    from mokata.ide import launch as _ide_launch
    from mokata.execmode import tasks
    from mokata.govern import authoring, graph_required, revert, secret_ignore, tdd
    from mokata.knowledge import crg_client, query
    # 0.0.29 G — `Silent`/`Spooled`, the baseline run's control signals.
    from mokata import baseline
    # 0.0.30 TR-1/TR-3 — `HumanActError`/`ScanError` (the passphrase, lane 0), `ObserveError`.
    from mokata import human_acts, test_runs  # noqa: F401
    # 0.0.29 E — `IndexBuilding`, the crg index read while code-review-graph rebuilds it.
    from mokata.knowledge import crg_nodes
    # 0.0.26 P0 — `ContractError` (the IDE contract), `RouteConflict` (the IDE route registry).
    from mokata.ide import contract as _ide_contract, routes as _ide_routes  # noqa: F401
    # 0.0.27 P13 — `TraceRefused` (a proof trace of a target that cannot be traced).
    from mokata.ide import proof as _ide_proof  # noqa: F401
    # 0.0.27 P46 — `BundleRefused`, `PageRefused`, `SaveRefused`, `UnsafeStore` (the explainer).
    from mokata.explain import bundle as _xb, render as _xr, safedir as _xs, store as _xst  # noqa: F401
    # 0.0.27 P46 r5 — `SpillGone` (the oversize bundle's spill), a control signal.
    from mokata.explain import spill as _xsp  # noqa: F401
    # 0.0.30 G5 — `CommittedCopyMoved` (the committed-spec amend's moved-file refusal).
    from mokata.engine import amend as _amend  # noqa: F401
    # 0.0.27 P21 — the gated merge's four hard errors.
    from mokata import git_safe, merge_gate, merge_lock, merge_spec, merge_suite  # noqa: F401
    # 0.0.26 P32 — `ActionFailed` (a health action's job), `Cancelled` (a job's cancel signal).
    from mokata.ide import health as _ide_health  # noqa: F401
    # 0.0.26 P39 — `ConsentStale`, `Unavailable` (the Welcome screen's gate).
    from mokata.ide import firstrun as _ide_firstrun  # noqa: F401
    from mokata.knowledge import cancel as _cancel  # noqa: F401
    # 0.0.26 R5 — `UnbalancedPrivateTag` (the memory `<private>` tag refusal).
    from mokata.memory import private as _private  # noqa: F401
    # DB.S4 adds `embed` (ModelUnavailable) and `reembed` (ReembedError) to the sweep's reach.
    # DB.S7a adds `edges` (EdgeKindError — the closed typed-edge set's hard refusal).
    from mokata.memory import (backends, backends_postgres, edges, embed, item, migrate, reembed,
                               share as mshare, store, store_types, vector)
    # MCP-R.D1d — the MCP surface's input-validation fault (SDK-free to import).
    from mokata.mcp import validation as mcp_validation
    # 0.0.23 C1 — `PathRefused`, the IDE's path containment refusal.
    from mokata.ide import nav as ide_nav
    # 0.0.27 P4 — `RefRefused`, `Expired`, `SpillFull`.
    from mokata.ide import usages as ide_usages
    # 0.0.23 C2 — `BadPattern`, the IDE search's bad-regex refusal.
    from mokata.ide import search as ide_search
    # 0.0.23 C3 — `BadRequest`, the IDE server's bad-parameter refusal.
    from mokata.ide import web as ide_server
    # 0.0.25 ID2 — `TerminalRefused` (the embedded terminal) and `ContextRefused` (IDE → session).
    from mokata.ide import context as ide_context, terminal as ide_terminal
    # 0.0.27 P12 — `ActivityRefused` (the activity timeline's bad-question refusal).
    from mokata.ide import activity as _ide_activity  # noqa: F401
    # 0.0.27 P24 — the read-only LSP bridge's `MethodRefused`, `ServerGone`, `ServerError`.
    from mokata.ide import lsp as _ide_lsp  # noqa: F401
    # 0.0.27 P8 — `NotATable` (the CSV view's refusal of a file that is not delimited text).
    from mokata.ide import tableview as _ide_tableview  # noqa: F401
    # 0.0.27 P5 — `ContextUnavailable` (an "expand context" page with no readable side).
    from mokata.ide import diffview as _ide_diffview  # noqa: F401
    # 0.0.27 P9 — `ImageUnavailable` (one side of a changed image that cannot be shown).
    from mokata.ide import imagediff as _ide_imagediff  # noqa: F401
    # 0.0.27 P14 — `HintRefused` (a cite-less hint) and `_Unknown` (the ladder's control signal).
    from mokata import hints as _hints  # noqa: F401
    from mokata import domains as _domains  # noqa: F401  (0.0.31 S0 — `UnknownDomain`)
    # 0.0.28 E1 — `KeyRunTooLong` (the key walker cannot hold a run back).
    from mokata.govern import secrets as _secrets  # noqa: F401
    from mokata import human_acts_scan, team_journal_flush  # noqa: F401  (ScanError, _GroupRollback moved here)

    mods = (netguard, oslock, skills, stacks, teamdb, team_audit, team_events, team_journal,
            vault, config,
            config_cmd, brainstorm, dsn, manifest, pipeline, plans, refine, agent_skills,
            harness_setup, session_bundle, session_transport, share, deprecation, tasks,
            authoring,
            graph_required, revert, secret_ignore, tdd,
            crg_client, query, backends, backends_postgres, edges, embed, item,
            migrate, reembed, mshare, store, store_types, vector, mcp_validation,
            progress_events, harvest, harness_cert, intentions)
    mods += (human_acts, test_runs, human_acts_scan, team_journal_flush)
    mods += (catalog,)
    mods += (_ide_launch,)
    mods += (_domains,)
    mods += (_amend,)
    mods += (ide_nav,)
    mods += (ide_usages,)
    mods += (ide_search,)
    mods += (ide_server,)
    mods += (ide_terminal, ide_context)
    mods += (_ide_contract, _ide_routes)
    mods += (_ide_health, _cancel, _ide_firstrun)
    mods += (_private,)
    mods += (_ide_activity,)
    mods += (_ide_lsp, _ide_tableview, _ide_proof)
    mods += (_xb, _xr, _xs, _xst, _xsp)
    mods += (_ide_diffview, _ide_imagediff)
    mods += (_hints,)
    mods += (_secrets,)
    # 0.0.29 lane B — `CmdLineRefused` lives in `errors` (quiet_spawn re-exports it lazily, so the
    # hook path never imports `errors`).
    from mokata import errors as _errors
    mods += (_errors,)
    mods += (crg_nodes,)
    mods += (baseline,)
    mods += (git_safe, merge_gate, merge_lock, merge_spec, merge_suite)
    mods += (small_route, test_roots)
    live = {"MokataError": MokataError}
    for mod in mods:
        for name in dir(mod):
            obj = getattr(mod, name)
            if isinstance(obj, type) and issubclass(obj, BaseException):
                live.setdefault(name, obj)
    return live


if __name__ == "__main__":
    unittest.main()
