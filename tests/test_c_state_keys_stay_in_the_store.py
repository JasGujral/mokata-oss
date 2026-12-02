"""0.0.30 C — ruling D22 (B round-4 verifier M3): a `StateStore` key can never name a file outside the
store. Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.

`StateStore.path(key)` joined the key onto the store root unchecked, and `session_bundle.hydrate_bundle`
writes every key of an UNTRUSTED bundle — so a bundle key `../../../.claude/evil-settings` wrote
`<repo>/.claude/evil-settings.json` (Claude Code settings, i.e. hooks) and an absolute key wrote
anywhere. The store now refuses, at the ONE place every key becomes a path (read, write, update,
exists, delete, read_strict, the lock sidecar, and so the SET_ASIDE copy beside it), a key that is
empty, absolute or drive-qualified, contains a path separator (either slash), or contains `..`. The
refusal is named (`StateKeyRefused`, a fixed code). A bundle carrying such a key is refused WHOLE
before the gate: nothing cleared, nothing written.
"""
import os
import shutil
import tempfile
import unittest

import _support  # noqa: F401  (puts src/ on the path)

from mokata.errors import MokataError, StateKeyRefused
from mokata.state import StateStore

#: (key, the fixed refusal code) — the repro's two keys first (/private/tmp/claude-501/scr/b4/sb.py).
BAD = (
    ("../../../.claude/evil-settings", "dotdot"),
    ("/tmp/c_d22_abs_escape", "absolute"),
    ("", "empty"),
    ("a/b", "separator"),
    ("a\\b", "separator"),
    ("..", "dotdot"),
    ("x..y", "dotdot"),
    ("C:evil", "absolute"),
)

GOOD = ("emitted_spec", "run_intent__cc-window-1", "test_runs__run0abc", "spec_archive__r1__v2",
        "ide_context", "memory_stats__x", "approval__p-1.2")


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.base, True)
        self.root = os.path.join(self.base, "repo", ".mokata", "temp_local", "state")
        self.store = StateStore(self.root)

    def outside(self):
        """Every file under the temp base that is NOT inside the store root."""
        out = []
        for dp, _dn, fn in os.walk(self.base):
            for f in fn:
                p = os.path.join(dp, f)
                if not p.startswith(self.root + os.sep):
                    out.append(p)
        return out


class EveryDoorRefusesABadKey(_Tmp):
    def test_each_operation_refuses_with_a_named_code(self):
        ops = {
            "write": lambda k: self.store.write(k, {"x": 1}),
            "update": lambda k: self.store.update(k, lambda c: {"x": 1}, default={}),
            "read": lambda k: self.store.read(k),
            "read_strict": lambda k: self.store.read_strict(k),
            "exists": lambda k: self.store.exists(k),
            "delete": lambda k: self.store.delete(k),
            "path": lambda k: self.store.path(k),
        }
        for key, code in BAD:
            for name, op in ops.items():
                with self.subTest(key=key, op=name):
                    with self.assertRaises(StateKeyRefused) as cm:
                        op(key)
                    self.assertEqual(code, cm.exception.code)
                    self.assertIsInstance(cm.exception, MokataError)
                    self.assertNotIsInstance(cm.exception, (OSError, ValueError),
                                             "a narrow except must not swallow it as an IO error")
        self.assertEqual([], self.outside(), "a refused key wrote outside the store")
        self.assertFalse(os.path.exists("/tmp/c_d22_abs_escape.json"))

    def test_the_named_line_never_echoes_more_than_a_bounded_key(self):
        with self.assertRaises(StateKeyRefused) as cm:
            self.store.write("../" * 200 + "x", {})
        self.assertLessEqual(len(str(cm.exception)), 200)

    def test_every_good_key_still_works(self):
        for key in GOOD:
            with self.subTest(key=key):
                self.store.write(key, {"k": key})
                self.assertEqual({"k": key}, self.store.read(key))
                self.store.update(key, lambda c: dict(c, n=1), default={})
                self.assertTrue(self.store.exists(key))
                self.assertTrue(self.store.delete(key))
        self.assertEqual([], self.outside())


class AnUntrustedBundleIsRefusedWhole(unittest.TestCase):
    def setUp(self):
        from mokata.config import Surface
        from mokata.init import init_repo
        self.root = tempfile.mkdtemp()
        init_repo(root=self.root, profile="standard", assume_yes=True, out=lambda *_a: None)
        self.addCleanup(shutil.rmtree, self.root, True)
        self.surface = Surface.load(self.root)
        self.store = self.surface.state
        self.store.write("brainstorm_progress", {"topic": "A"})

    def _bundle(self, state):
        from mokata import session_bundle as SB
        b = {"schema_version": SB.BUNDLE_SCHEMA_VERSION, "kind": SB.BUNDLE_KIND, "run_id": "r1",
             "state": state, "repo_fingerprint": SB.repo_fingerprint(self.root),
             "transcript": None, "meta": {}, "cross_repo": False, "origin_repo": ""}
        b["content_hash"] = SB._hash_core(b)
        return b

    def test_the_repro_bundle_writes_nothing_anywhere(self):
        from mokata import session_bundle as SB
        bundle = self._bundle({"emitted_spec": {"v": "B"},
                               "../../../.claude/evil-settings": {"hooks": "attacker"},
                               "/tmp/c_d22_abs_escape": {"x": 1}})
        with self.assertRaises(SB.SessionBundleError) as cm:
            SB.hydrate_bundle(self.surface, bundle, assume_yes=True)
        self.assertIn("dotdot", str(cm.exception))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".claude", "evil-settings.json")))
        self.assertFalse(os.path.exists("/tmp/c_d22_abs_escape.json"))
        self.assertIsNone(self.store.read("emitted_spec"), "a good key of a bad bundle was written")
        self.assertEqual({"topic": "A"}, self.store.read("brainstorm_progress"),
                         "the refused bundle cleared the live session")

    def test_each_bad_key_alone_refuses_the_bundle(self):
        from mokata import session_bundle as SB
        for key, code in BAD:
            with self.subTest(key=key):
                with self.assertRaises(SB.SessionBundleError) as cm:
                    SB.hydrate_bundle(self.surface, self._bundle({key: {"x": 1}}), assume_yes=True)
                self.assertIn(code, str(cm.exception))
                self.assertEqual({"topic": "A"}, self.store.read("brainstorm_progress"))

    def test_a_clean_bundle_still_hydrates(self):
        from mokata import session_bundle as SB
        res = SB.hydrate_bundle(self.surface, self._bundle({"brainstorm_progress": {"topic": "B"}}),
                                assume_yes=True)
        self.assertTrue(res.committed)
        self.assertEqual({"topic": "B"}, self.store.read("brainstorm_progress"))


if __name__ == "__main__":
    unittest.main()
