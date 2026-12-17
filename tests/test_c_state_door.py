"""0.0.30 lane C — ST-8: ONE STATE DOOR. A state file that exists but cannot be read is never written over.

`StateStore.update` (and `state.rmw_json` for a file outside a store) used to read through a reader that
answered `None` for "no file", "not JSON" and "could not open" alike, then hand `default` to the mutator
and write its result OVER the file it could not read. A corrupt undo log, run binding, TDD record or
merge journal was thereby silently replaced — and for a key a gate reads, "absent" is what un-blocks.

The door (`C-fail-loud.md` §3a, folded rule `0030-evidence/C/C.rule.md` R1) decides an unreadable file
by the KEY'S POLICY (`state.policy_for`): REFUSE (raise `StateUnreadable`, bytes untouched, mutator not
called, a code-only sidecar) or SET_ASIDE (bytes kept at `<name>.json.corrupt-*`, the live path never
absent, the mutator runs on the default). Empty = a crash artefact (aside, every class); could-not-open
= refused (every class, never renamed). Rows 1–6, 8, 9, 11, 12 of the matrix live here; rows 0, 10,
10b in `test_c_writer_ledger`.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import errno
import glob
import io
import json
import multiprocessing as mp
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)

from mokata import atomicfile, state
from mokata.errors import MokataError, StateUnreadable
from mokata.state import REFUSE, SET_ASIDE, StateStore, policy_for

_CTX = mp.get_context("spawn")

#: A marker that stands for "content that must never be echoed" (never a real credential shape).
CANARY = "zz" + "canary-marker-" + "4417"
GARBAGE = ('{"canary": "%s", "torn' % CANARY).encode()


def _key_for(entry: str) -> str:
    return entry + "abc" if entry.endswith("__") else entry


def _store_keys(cls):
    """Every table entry of class `cls` that names a StateStore key (the `rmw_json` rows are files)."""
    files = {"flush_liveness", "session_index", "reset_tombstone", "team_publish_marks"}
    return [e for e, c in state.UNREADABLE_POLICY.items() if c == cls and e not in files]


def _asides(d, name):
    return sorted(glob.glob(os.path.join(d, glob.escape(name) + ".json.corrupt-*")))


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.store = StateStore(self.d)

    def put(self, name, data: bytes):
        os.makedirs(self.store.root, exist_ok=True)
        with open(self.store.path(name), "wb") as fh:
            fh.write(data)

    def bytes_of(self, name):
        with open(self.store.path(name), "rb") as fh:
            return fh.read()


# ---------------------------------------------------------------------------------------- policy
class Policy(unittest.TestCase):
    def test_unlisted_key_is_refused_D3(self):
        self.assertEqual(policy_for("some_new_key"), REFUSE)
        self.assertEqual(policy_for("some_new_key__abc"), REFUSE)

    def test_scoped_key_matches_its_base(self):
        self.assertEqual(policy_for("emitted_spec__sess1"), REFUSE)
        self.assertEqual(policy_for("memory_stats__x"), SET_ASIDE)

    def test_bare_entry_needs_a_boundary(self):
        # `memory_statsX` is not `memory_stats` (the attack's Low): it is unlisted → REFUSE.
        self.assertEqual(policy_for("memory_statsX"), REFUSE)
        self.assertEqual(policy_for("ide_context_other"), REFUSE)

    def test_longest_prefix_wins(self):
        with mock.patch.dict(state.UNREADABLE_POLICY, {"zz__": SET_ASIDE, "zz__long__": REFUSE}):
            self.assertEqual(policy_for("zz__long__1"), REFUSE)
            self.assertEqual(policy_for("zz__short"), SET_ASIDE)


# ------------------------------------------------------------------------------- row 1: REFUSE
class RefuseClass(_Tmp):
    def test_every_refuse_prefix_refuses_and_keeps_the_bytes(self):
        for entry in _store_keys(REFUSE) + ["never_heard_of_it"]:
            with self.subTest(key=entry):
                key = _key_for(entry)
                self.put(key, GARBAGE)
                called = []
                with self.assertRaises(StateUnreadable) as cm:
                    self.store.update(key, lambda cur: called.append(cur) or {"x": 1}, default={})
                self.assertEqual(called, [], "the mutator must never run on an unreadable file")
                self.assertEqual(self.bytes_of(key), GARBAGE)
                self.assertEqual(cm.exception.code, "parse")
                self.assertEqual(cm.exception.key, key)
                self.assertEqual(_asides(self.d, key), [])
                side = state.sidecar_path(self.store.path(key))
                with open(side, encoding="utf-8") as fh:
                    text = fh.read()
                rec = json.loads(text)
                self.assertEqual(set(rec), {"code", "since"})
                self.assertEqual(rec["code"], "parse")
                self.assertNotIn(CANARY, text)

    def test_refusal_is_not_an_oserror_or_valueerror(self):
        self.assertTrue(issubclass(StateUnreadable, MokataError))
        self.assertFalse(issubclass(StateUnreadable, (OSError, ValueError)))

    def test_sidecar_since_is_the_first_refusal(self):
        self.put("undo_log", GARBAGE)
        with self.assertRaises(StateUnreadable):
            self.store.update("undo_log", lambda c: c, default={})
        side = state.sidecar_path(self.store.path("undo_log"))
        with open(side, encoding="utf-8") as fh:
            first = json.load(fh)["since"]
        with self.assertRaises(StateUnreadable):
            self.store.update("undo_log", lambda c: c, default={})
        with open(side, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["since"], first)

    def test_non_utf8_and_bom_and_deep_nesting_are_parse_refusals(self):
        for raw in (b"\xff\xfe\x00{", b"\xef\xbb\xbf{}", b"[" * 100000):
            with self.subTest(raw=raw[:8]):
                self.put("undo_log", raw)
                with self.assertRaises(StateUnreadable) as cm:
                    self.store.update("undo_log", lambda c: {"records": []}, default={})
                self.assertEqual(cm.exception.code, "parse")
                self.assertEqual(self.bytes_of("undo_log"), raw)


# ---------------------------------------------------------------------------- row 2: SET_ASIDE
class SetAsideClass(_Tmp):
    def test_every_set_aside_prefix_keeps_the_bytes_and_starts_fresh(self):
        for entry in _store_keys(SET_ASIDE):
            with self.subTest(key=entry):
                key = _key_for(entry)
                self.put(key, GARBAGE)
                err = io.StringIO()
                with redirect_stderr(err):
                    new = self.store.update(key, lambda cur: {"seen": cur, "n": 1},
                                            default={"d": 1})
                self.assertEqual(new, {"seen": {"d": 1}, "n": 1})
                self.assertEqual(json.loads(self.bytes_of(key)), new)
                asides = _asides(self.d, key)
                self.assertEqual(len(asides), 1)
                with open(asides[0], "rb") as fh:
                    self.assertEqual(fh.read(), GARBAGE)
                self.assertIn(asides[0], err.getvalue())
                self.assertEqual(err.getvalue().count("\n"), 1, "said once")
                self.assertNotIn(CANARY, err.getvalue())
                self.assertFalse(os.path.exists(state.sidecar_path(self.store.path(key))))
                os.unlink(asides[0])


# --------------------------------------------------------------------- row 2b: never absent
class NeverAbsent(_Tmp):
    def test_the_replace_fails_after_the_aside_the_bytes_stay_live(self):
        self.put("bash_windows", GARBAGE)

        def boom(tmp, path, **kw):
            raise OSError(errno.ENOSPC, "No space left on device")
        with mock.patch.object(atomicfile, "_replace", boom):
            with self.assertRaises(StateUnreadable) as cm:
                self.store.update("bash_windows", lambda c: {"x": 1}, default={})
        self.assertTrue(cm.exception.code.startswith("os-"))
        self.assertEqual(self.bytes_of("bash_windows"), GARBAGE)
        self.assertEqual(_asides(self.d, "bash_windows"), [])
        self.assertEqual([n for n in os.listdir(self.d) if n.startswith(".tmp-")], [])

    def test_live_path_exists_at_every_step_of_a_set_aside(self):
        # The aside is made by a primitive that keeps the live file (H1): observe at the instant the
        # aside exists and the replace has not happened yet.
        self.put("bash_windows", GARBAGE)
        seen = []
        real = atomicfile._replace

        def watch(tmp, path, **kw):
            seen.append((os.path.exists(path), len(_asides(self.d, "bash_windows"))))
            return real(tmp, path, **kw)
        with mock.patch.object(atomicfile, "_replace", watch), redirect_stderr(io.StringIO()):
            self.store.update("bash_windows", lambda c: {"x": 1}, default={})
        self.assertEqual(seen, [(True, 1)])

    def test_temp_write_failure_makes_no_aside(self):
        # The temp file comes FIRST (M21): a failure there leaves no aside and no change.
        self.put("bash_windows", GARBAGE)
        with mock.patch.object(atomicfile, "_exclusive_temp",
                               side_effect=OSError(errno.ENOSPC, "full")):
            with self.assertRaises(OSError):
                self.store.update("bash_windows", lambda c: {"x": 1}, default={})
        self.assertEqual(_asides(self.d, "bash_windows"), [])
        self.assertEqual(self.bytes_of("bash_windows"), GARBAGE)

    def test_a_second_aside_of_the_same_ms_and_pid_never_overwrites_the_first(self):
        p = self.store.path("bash_windows")
        self.put("bash_windows", b"one")
        a1 = atomicfile.copy_aside(p, now_ms=42)
        self.put("bash_windows", b"two")
        a2 = atomicfile.copy_aside(p, now_ms=42)
        self.assertNotEqual(a1, a2)
        with open(a1, "rb") as f1, open(a2, "rb") as f2:
            self.assertEqual((f1.read(), f2.read()), (b"one", b"two"))

    def test_the_aside_needs_no_hard_links_and_shares_no_inode(self):
        # A hard-link aside shares the live file's inode: an in-place write of the live path (a hand
        # edit) would rewrite the kept bytes. The aside is an exclusive COPY (found by the test
        # above while building — recorded in the report).
        p = self.store.path("bash_windows")
        self.put("bash_windows", b"bytes")
        with mock.patch.object(os, "link", side_effect=OSError(errno.EPERM, "no links")):
            a = atomicfile.copy_aside(p)
        with open(a, "rb") as fh:
            self.assertEqual(fh.read(), b"bytes")
        self.assertEqual(self.bytes_of("bash_windows"), b"bytes")


# ------------------------------------------------------------------------- row 3: crash artefact
class CrashArtefact(_Tmp):
    def test_empty_whitespace_nul_on_a_refuse_key_is_moved_aside(self):
        for raw in (b"", b"  \n\t", b"\x00\x00\x00"):
            with self.subTest(raw=raw):
                self.put("undo_log", raw)
                err = io.StringIO()
                with redirect_stderr(err):
                    new = self.store.update("undo_log", lambda c: {"records": [1]}, default={})
                self.assertEqual(new, {"records": [1]})
                asides = _asides(self.d, "undo_log")
                self.assertEqual(len(asides), 1)
                with open(asides[0], "rb") as fh:
                    self.assertEqual(fh.read(), raw)
                self.assertIn("(empty)", err.getvalue())
                os.unlink(asides[0])


# ----------------------------------------------------------------------------- row 4: cannot open
class CannotOpen(_Tmp):
    def test_oserror_is_refused_for_both_classes_never_renamed(self):
        for key in ("undo_log", "bash_windows"):
            with self.subTest(key=key):
                os.mkdir(self.store.path(key))          # opening a directory raises an OSError
                with self.assertRaises(StateUnreadable) as cm:
                    self.store.update(key, lambda c: {"x": 1}, default={})
                self.assertTrue(cm.exception.code.startswith("os-"), cm.exception.code)
                self.assertTrue(os.path.isdir(self.store.path(key)))
                self.assertEqual(_asides(self.d, key), [])

    def test_a_read_error_on_a_copyable_file_is_refused_never_set_aside(self):
        # The directory case above cannot tell "refused" from "tried to set aside and failed" (a
        # directory cannot be copied either way): M3 survived it. A regular file whose READ fails
        # (an EACCES, an EIO) is copyable, so a SET_ASIDE here would move it and write over it.
        for key in ("undo_log", "bash_windows"):
            with self.subTest(key=key):
                raw = b'{"kept": true}'
                self.put(key, raw)
                failed = state.StrictRead(state.UNREADABLE, reason="os-PermissionError",
                                          path=self.store.path(key))
                with mock.patch.object(state, "_door_read", return_value=failed), \
                        redirect_stderr(io.StringIO()):
                    with self.assertRaises(StateUnreadable) as cm:
                        self.store.update(key, lambda c: {"x": 1}, default={})
                self.assertEqual("os-PermissionError", cm.exception.code)
                with open(self.store.path(key), "rb") as fh:
                    self.assertEqual(raw, fh.read())
                self.assertEqual(_asides(self.d, key), [])


# --------------------------------------------------------------------------- row 5: not an object
class NotAnObject(_Tmp):
    def test_scalar_json_is_unreadable_per_policy(self):
        for raw in (b"null", b"42", b'"text"', b"true"):
            with self.subTest(raw=raw):
                self.put("undo_log", raw)
                with self.assertRaises(StateUnreadable) as cm:
                    self.store.update("undo_log", lambda c: {"records": []}, default={})
                self.assertEqual(cm.exception.code, "not-object")
                self.put("bash_windows", raw)
                with redirect_stderr(io.StringIO()):
                    self.store.update("bash_windows", lambda c: {"w": c}, default={})
                self.assertEqual(len(_asides(self.d, "bash_windows")), 1)
                for a in _asides(self.d, "bash_windows"):
                    os.unlink(a)

    def test_a_json_array_is_readable(self):
        # `spec_corpus` and the reset tombstone are JSON ARRAYS by design (the note's "not an object"
        # would have refused every corpus update — recorded as a place the note was wrong).
        self.put("spec_corpus", b"[]")
        got = self.store.update("spec_corpus", lambda c: c + [{"t": 1}], default=[])
        self.assertEqual(got, [{"t": 1}])


# ---------------------------------------------------------------------------- row 6: two writers
def _gated_update(root, key, entered, go, out):
    import contextlib
    import io as _io
    from mokata.errors import StateUnreadable
    from mokata.state import StateStore

    def m(cur):
        entered.set()
        go.wait(60)
        return {"n": int((cur or {}).get("n", 0)) + 1}
    try:
        with contextlib.redirect_stderr(_io.StringIO()):
            StateStore(root).update(key, m, default={})
        out.put("ok")
    except StateUnreadable:
        out.put("refused")


class TwoWriters(_Tmp):
    def _race(self, key):
        self.put(key, GARBAGE)
        entered1, entered2, go = _CTX.Event(), _CTX.Event(), _CTX.Event()
        out = _CTX.Queue()
        p1 = _CTX.Process(target=_gated_update, args=(self.d, key, entered1, go, out))
        p1.start()
        if policy_for(key) == SET_ASIDE:
            # the first writer is INSIDE the lock, holding it, before the second starts
            self.assertTrue(entered1.wait(60), "first writer never entered the lock")
        p2 = _CTX.Process(target=_gated_update, args=(self.d, key, entered2, go, out))
        p2.start()
        go.set()
        got = sorted([out.get(timeout=120), out.get(timeout=120)])
        p1.join(60)
        p2.join(60)
        return got

    def test_set_aside_one_aside_both_mutations(self):
        self.assertEqual(self._race("bash_windows"), ["ok", "ok"])
        self.assertEqual(len(_asides(self.d, "bash_windows")), 1)
        self.assertEqual(json.loads(self.bytes_of("bash_windows")), {"n": 2})

    def test_refuse_both_refuse(self):
        self.assertEqual(self._race("undo_log"), ["refused", "refused"])
        self.assertEqual(self.bytes_of("undo_log"), GARBAGE)


# ----------------------------------------------------------------------- row 7: Windows held open
@unittest.skipUnless(os.name == "nt", "POSIX renames an open file; Windows-only (mirror probe)")
class HeldOpen(_Tmp):
    def test_held_open_past_the_retry_is_refused_bytes_kept(self):
        self.put("bash_windows", GARBAGE)
        with mock.patch.object(atomicfile, "REPLACE_RETRIES", 0):
            fh = open(self.store.path("bash_windows"), "rb")
            try:
                with self.assertRaises(StateUnreadable):
                    self.store.update("bash_windows", lambda c: {"x": 1}, default={})
            finally:
                fh.close()
        self.assertEqual(self.bytes_of("bash_windows"), GARBAGE)


# ----------------------------------------------------------------------- row 8: business flows
class NamedFlows(_Tmp):
    def setUp(self):
        super().setUp()
        self.root = self.d
        from mokata.tdd_state import state_dir
        self.sd = state_dir(self.root)
        os.makedirs(self.sd, exist_ok=True)
        self.store = StateStore(self.sd)

    def _assert_named(self, cm, key):
        line = cm.exception.line()
        self.assertIn(self.store.path(key), line)
        self.assertIn("mokata doctor --fix", line)
        self.assertNotIn(CANARY, line)

    def test_undo_log(self):
        from mokata.govern.revert import ReversibleStateStore
        self.put("undo_log", GARBAGE)
        rs = ReversibleStateStore(self.store)
        with self.assertRaises(StateUnreadable) as cm:
            rs.write("target", {"v": 1})
        self._assert_named(cm, "undo_log")
        self.assertEqual(self.bytes_of("undo_log"), GARBAGE)

    def test_proposal_raced_between_screen_and_lock(self):
        from mokata import approval
        key = approval.state_key("p1")
        self.put(key, GARBAGE)
        real_read = StateStore.read

        def screened(store, name):
            if name == key:
                return {"id": "p1"}                    # the screen saw a good record
            return real_read(store, name)
        with mock.patch.object(StateStore, "read", screened), \
                mock.patch.object(approval, "from_state", lambda cur: object() if cur else None):
            # Rebase onto B (verifier M3): the door's refusal reaches `redeem` as a REFUSED consent
            # (never a crash of the tool, never a grant); the bytes are kept and the sidecar says it.
            got = approval.redeem(self.root, "p1", tool="t", args={}, run_id="r")
        self.assertEqual(approval.REFUSED, got.state)
        self.assertEqual(self.bytes_of(key), GARBAGE)
        self.assertTrue(os.path.exists(os.path.join(self.store.root, "." + key + ".json.unreadable")))

    def test_tdd_state(self):
        from mokata import tdd_state
        key = tdd_state.state_key("r1")
        self.put(key, GARBAGE)
        with self.assertRaises(StateUnreadable) as cm:
            tdd_state.record(self.store, "r1", red=["t1"])
        self._assert_named(cm, key)
        self.assertEqual(self.bytes_of(key), GARBAGE)

    def test_merge_journal(self):
        from mokata import merge_gate
        key = merge_gate.JOURNAL_PREFIX + "m1"
        self.put(key, GARBAGE)
        with self.assertRaises(StateUnreadable) as cm:
            merge_gate._journal(self.root, "m1", state="x")
        self._assert_named(cm, key)
        self.assertEqual(self.bytes_of(key), GARBAGE)

    def test_run_binding(self):
        from mokata import run_intent
        key = run_intent._key("s1")
        self.put(key, GARBAGE)
        err = io.StringIO()
        with redirect_stderr(err):
            ok = run_intent.bind_registered(self.root, "s1", "run-1")
        self.assertFalse(ok)
        self.assertEqual(self.bytes_of(key), GARBAGE)
        self.assertTrue(os.path.exists(state.sidecar_path(self.store.path(key))))
        self.assertNotIn(CANARY, err.getvalue())

    def test_session_registry_says_it_and_never_raises(self):
        from mokata import degrade, session_registry
        self.put(session_registry.SESSION_REGISTRY_KEY, GARBAGE)
        surface = mock.Mock()
        surface.root = self.root
        surface.state = self.store
        with mock.patch.object(session_registry, "_registry_store", lambda s: self.store), \
                mock.patch.object(degrade, "note_degraded") as said:
            got = session_registry.list_sessions(surface)
        self.assertEqual(got, [])
        self.assertTrue(said.called)
        text = json.dumps([str(a) for a in said.call_args.args] +
                          [str(v) for v in said.call_args.kwargs.values()])
        self.assertIn("mokata doctor --fix", text)
        self.assertNotIn(CANARY, text)
        self.assertEqual(self.bytes_of(session_registry.SESSION_REGISTRY_KEY), GARBAGE)


# ---------------------------------------------------------------------- row 9: converted writers
class ConvertedWriters(_Tmp):
    def test_a_refused_quality_counter_is_said_never_read_as_cycle_one(self):
        # Round 2 (L5): `_bump` used to swallow the refusal in its broad except and answer "cycle 1"
        # forever — the ESCALATE cap could never be reached and nobody was told.
        from mokata.engine import spec_quality as Q
        key = Q._quality_key("r1")
        self.put(key, GARBAGE)
        with self.assertRaises(StateUnreadable):
            Q._bump(self.store, "r1", reset=False, findings=[])
        self.assertEqual(self.bytes_of(key), GARBAGE)

    def test_corrupt_emitted_spec_reemit_refuses(self):
        from mokata.engine import emit
        from mokata.engine.spec_gate import SPEC_STATE_KEY
        self.put(SPEC_STATE_KEY, GARBAGE)
        verdict = emit.reemit_verdict(self.store, "r1")
        self.assertTrue(verdict.refused, verdict)
        self.assertIn("mokata doctor --fix", verdict.reason)
        self.assertEqual(self.bytes_of(SPEC_STATE_KEY), GARBAGE)

    def test_reemit_verdict_through_a_scoped_store(self):
        from mokata.engine import emit
        from mokata.engine.spec_gate import SPEC_STATE_KEY
        from mokata.session_state import SessionScopedStore
        scoped = SessionScopedStore(self.store, "s1")
        self.put(SPEC_STATE_KEY + "__s1", GARBAGE)
        self.assertTrue(emit.reemit_verdict(scoped, "r1").refused)
        self.assertEqual(scoped.read_strict(SPEC_STATE_KEY).state, state.UNREADABLE)

    def test_spec_commit_refuses_and_no_archive_is_written(self):
        from mokata.engine import emit
        from mokata.engine.spec_gate import SPEC_STATE_KEY
        self.put(SPEC_STATE_KEY, GARBAGE)
        spec = mock.Mock()
        spec.to_dict.return_value = {"title": "t", "criteria": []}
        spec.scope = None
        with mock.patch.object(emit, "require_plan", lambda s: None), \
                mock.patch("mokata.brainstorm.load_decisions", lambda s: []), \
                mock.patch.object(emit, "derive_scope", lambda s, d: s), \
                mock.patch("mokata.engine.spec_anchor.derive_anchors", lambda s, a: None), \
                mock.patch("mokata.domains.derive_spec_domains", lambda *a, **k: None):
            with self.assertRaises(StateUnreadable):
                emit.spec_commit(self.store, spec, tree=self.d, version=2,
                                 archive_key="spec_archive__r1__v1")
        self.assertFalse(self.store.exists("spec_archive__r1__v1"))
        self.assertEqual(self.bytes_of(SPEC_STATE_KEY), GARBAGE)

    def test_corpus_refuses(self):
        from mokata.engine.emit import SPEC_CORPUS_KEY
        self.put(SPEC_CORPUS_KEY, GARBAGE)
        with self.assertRaises(StateUnreadable):
            self.store.update(SPEC_CORPUS_KEY, lambda c: c, default=[])
        self.assertEqual(self.bytes_of(SPEC_CORPUS_KEY), GARBAGE)

    def test_tombstone_set_aside_and_continues(self):
        from mokata.govern import lifecycle
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        path = lifecycle._tombstone_path(home)
        os.makedirs(os.path.dirname(path))
        with open(path, "wb") as fh:
            fh.write(GARBAGE)
        with redirect_stderr(io.StringIO()):
            lifecycle._write_tombstone(self.d, ["a"], False, "me", False, user_home=home)
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(len(json.load(fh)), 1)
        asides = glob.glob(_support.fixture_root(glob.escape(path) + ".corrupt-*"))
        self.assertEqual(len(asides), 1)
        with open(asides[0], "rb") as fh:
            self.assertEqual(fh.read(), GARBAGE)

    def test_flush_liveness_set_aside_and_continues(self):
        from mokata import flush_liveness as fl
        surface = mock.Mock()
        surface.mokata_dir = os.path.join(self.d, ".mokata")
        path = fl._state_path(surface)
        os.makedirs(os.path.dirname(path))
        with open(path, "wb") as fh:
            fh.write(GARBAGE)
        with redirect_stderr(io.StringIO()):
            got = fl.update_state(surface, lambda s: fl.LivenessState(attempts=s.attempts + 1))
        self.assertEqual(got.attempts, 1)
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["attempts"], 1)
        self.assertEqual(len(glob.glob(_support.fixture_root(glob.escape(path) + ".corrupt-*"))), 1)

    def test_session_index_schema_mismatch_set_aside_history_kept(self):
        from mokata import session_index as si
        path = si.path_of(self.d, "sess1")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        old = json.dumps({"schema": "not-this-one", "segments": [{"kept": True}]}).encode()
        with open(path, "wb") as fh:
            fh.write(old)
        with redirect_stderr(io.StringIO()):
            ok = si._update(self.d, "sess1", lambda rec: None, 1.0)
        self.assertTrue(ok)
        asides = glob.glob(_support.fixture_root(glob.escape(path) + ".corrupt-*"))
        self.assertEqual(len(asides), 1)
        with open(asides[0], "rb") as fh:
            self.assertEqual(fh.read(), old)
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["schema"], si.SCHEMA)

    def test_team_marks_refuse(self):
        from mokata import team_events
        path = team_events.publish_marks_path(self.d)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(GARBAGE)
        with self.assertRaises(StateUnreadable):
            team_events.save_mark(self.d, "ns", None, 5, "anchor")
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), GARBAGE)

    def test_revert_write_refuses_a_corrupt_target(self):
        from mokata.govern.revert import ReversibleStateStore
        self.put("approved_approach", GARBAGE)
        rs = ReversibleStateStore(self.store)
        with self.assertRaises(StateUnreadable):
            rs.write("approved_approach", {"v": 1})
        self.assertEqual(self.bytes_of("approved_approach"), GARBAGE)
        self.assertFalse(self.store.exists("undo_log"))


# ------------------------------------------------------------------------- row 11: remedy exists
class RemedyExists(_Tmp):
    def test_line_doctor_fix_next_update_sidecar_gone(self):
        from mokata.govern import doctor
        self.put("undo_log", GARBAGE)
        with self.assertRaises(StateUnreadable) as cm:
            self.store.update("undo_log", lambda c: c, default={"records": []})
        self.assertIn("mokata doctor --fix", cm.exception.line())
        rows = doctor.state_unreadable_rows([self.d])
        self.assertEqual([(r["kind"], r["key"]) for r in rows], [("refused", "undo_log")])
        steps = doctor.state_fix_steps([self.d])
        self.assertEqual([s["path"] for s in steps], [self.store.path("undo_log")])
        done = doctor.apply_state_fix(steps)
        self.assertEqual(len(done), 1)
        with open(done[0], "rb") as fh:
            self.assertEqual(fh.read(), GARBAGE)       # nothing deleted
        got = self.store.update("undo_log", lambda c: {"records": [1]}, default={"records": []})
        self.assertEqual(got, {"records": [1]})
        self.assertFalse(os.path.exists(state.sidecar_path(self.store.path("undo_log"))))

    def test_doctor_fix_plan_offers_and_applies_the_state_step(self):
        from mokata.cli_commands import diagnostics
        from mokata.tdd_state import state_dir
        sd = state_dir(self.d)
        os.makedirs(sd)
        store = StateStore(sd)
        with open(store.path("undo_log"), "wb") as fh:
            fh.write(GARBAGE)
        with self.assertRaises(StateUnreadable):
            store.update("undo_log", lambda c: c, default={})
        steps = [s for s in diagnostics.fix_plan(self.d) if s.kind == "state-aside"]
        self.assertEqual(len(steps), 1)
        self.assertTrue(any("MOVE ASIDE" in ln for ln in diagnostics.plan_lines(steps)))
        out = []
        rc = diagnostics.apply_fix(self.d, steps, out=out.append)
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.exists(store.path("undo_log")))
        undo = glob.escape(store.path("undo_log")) + ".corrupt-*"
        self.assertEqual(len(glob.glob(_support.fixture_root(undo))), 1)

    def test_doctor_lists_refused_and_aside(self):
        from mokata.govern import doctor
        self.put("undo_log", GARBAGE)
        with self.assertRaises(StateUnreadable):
            self.store.update("undo_log", lambda c: c, default={})
        self.put("bash_windows", GARBAGE)
        with redirect_stderr(io.StringIO()):
            self.store.update("bash_windows", lambda c: {}, default={})
        found = doctor.state_door_findings([self.d])
        self.assertEqual(sorted(f.code for f in found), ["state-moved-aside", "state-refused"])
        for f in found:
            self.assertNotIn(CANARY, f.detail)

    def test_a_hand_restored_file_is_no_longer_reported(self):
        from mokata.govern import doctor
        self.put("undo_log", GARBAGE)
        with self.assertRaises(StateUnreadable):
            self.store.update("undo_log", lambda c: c, default={})
        self.put("undo_log", b'{"records": []}')
        self.assertEqual(doctor.state_unreadable_rows([self.d]), [])
        self.assertFalse(os.path.exists(state.sidecar_path(self.store.path("undo_log"))))

    def test_a_blind_good_write_clears_the_sidecar(self):
        self.put("undo_log", GARBAGE)
        with self.assertRaises(StateUnreadable):
            self.store.update("undo_log", lambda c: c, default={})
        self.store.write("undo_log", {"records": []})
        self.assertFalse(os.path.exists(state.sidecar_path(self.store.path("undo_log"))))

    def test_briefing_says_each_refused_key_until_resolved(self):
        from mokata import briefing_cache
        from mokata.tdd_state import state_dir
        sd = state_dir(self.d)
        os.makedirs(sd)
        store = StateStore(sd)
        with open(store.path("undo_log"), "wb") as fh:
            fh.write(GARBAGE)
        with self.assertRaises(StateUnreadable):
            store.update("undo_log", lambda c: c, default={})
        lines = briefing_cache.state_refused_lines(self.d)
        self.assertEqual(len(lines), 1)
        self.assertIn("undo_log", lines[0])
        self.assertIn("mokata doctor --fix", lines[0])
        self.assertNotIn(CANARY, lines[0])
        with open(store.path("undo_log"), "wb") as fh:
            fh.write(b'{"records": []}')
        self.assertEqual(briefing_cache.state_refused_lines(self.d), [])


# --------------------------------------------------------------------------- row 12: at scale
class ListingAtScale(unittest.TestCase):
    def test_fifty_thousand_files_one_listdir(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        for i in range(50000):
            open(os.path.join(d, f"k{i}.json"), "wb").close()
        for i in range(50):
            with open(os.path.join(d, f".r{i}.json.unreadable"), "w", encoding="utf-8") as fh:
                fh.write('{"code": "parse", "since": 1}')
            with open(os.path.join(d, f"r{i}.json"), "wb") as fh:
                fh.write(GARBAGE)
            open(os.path.join(d, f"a{i}.json.corrupt-1-2-{i}"), "wb").close()
        real = os.listdir
        calls = []

        def counting(p="."):
            calls.append(p)
            return real(p)
        with mock.patch.object(os, "listdir", counting):
            rows = state.unreadable_listing(d)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(rows), 100)
        self.assertEqual(sum(r["kind"] == "refused" for r in rows), 50)


# ------------------------------------------------- rebase onto B: B's narrow excepts (verifier M2/M3)
class BsNarrowExceptsHoldTheRefusal(unittest.TestCase):
    """Lane B's `except OSError` around an update was written before `StateUnreadable` existed and,
    by design, does not subclass `OSError` (M7). Each site keeps its own degrade and adds the refusal."""

    def setUp(self):
        from mokata.init import init_repo
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        init_repo(root=self.d, profile="standard", assume_yes=True, out=lambda s: None)

    def test_emit_with_a_corrupt_run_record_does_not_crash_after_the_spec_lands(self):
        # M2: `spec_commit` seeds the planned AC→test map AFTER the spec has landed. A refusal there
        # escaped as an emit crash — reported as a failure for a spec that was in fact written.
        from mokata import test_runs as TR
        rid = "run0abc"
        sd = TR.state_dir(self.d)
        os.makedirs(sd, exist_ok=True)
        path = StateStore(sd).path(TR.key(rid))
        with open(path, "wb") as fh:
            fh.write(GARBAGE)

        class T:
            name = "t"
            ac_ids = ["AC1"]
        TR.seed_ac_map(self.d, rid, [T()])             # no raise: the Stop gate asks later
        with open(path, "rb") as fh:
            self.assertEqual(GARBAGE, fh.read(), "refused, never overwritten")
        self.assertTrue(os.path.exists(os.path.join(sd, "." + TR.key(rid) + ".json.unreadable")))

    def test_redeem_refuses_when_the_update_is_refused(self):
        # M3: the screen reads the proposal fine, then the door refuses inside the lock (the file
        # went bad between the two). That is a refusal of THIS approval, never a crash of the tool.
        from mokata import approval as A
        refused = StateUnreadable("/x/approval.json", "approval", "parse")
        with mock.patch.object(A, "from_state", return_value=object()), \
                mock.patch.object(StateStore, "update", side_effect=refused):
            got = A.redeem(self.d, "p1", tool="t", args={}, run_id="r")
        self.assertEqual(A.REFUSED, got.state)
        self.assertEqual(A.REFUSED_UNKNOWN, got.code)


if __name__ == "__main__":
    unittest.main()
