"""0.0.25 Lane HB — HOOK-BUDGET met for real by the `mokata-hook` command hooks (doc 109 §17.2).

Business rules — what must be true for the user:
  * Every Claude Code tool call runs mokata's gate hooks, and every turn runs its observability hooks,
    each as a fresh Python process. A gate hook answers within doc 109's 150 ms p95 and an
    observability hook within 50 ms p95 — and, since 0.0.29 F, inside ONE MEASURED CEILING per hook
    per fixture (`perf.HOOK_BUDGET_CEILINGS_MS`: 1.5x the worst normalised p95 measured on the
    probe's OSes and a Mac, never above the target unless an owned gap), so a 2x regression in any
    hook reds on every OS. No CI relax (`perf.margin_relax()` is 1): each cell divides by the bare
    interpreter measured beside it. Every timed case prints an `[HB-MEASURE]` row (raw samples, the
    floor, the load) — the measurements the ceilings are re-derived from.
  * The speed-up changes no verdict: the gate/secret modules are the contract and stay green; the
    lazy package re-exports give back exactly the objects the eager ones did; the manifest verdict
    is the built-in validator's, with or without `jsonschema`; the session draft is byte-identical.
  * Outside a mokata repo (the plugin installed globally, a user in any other repo), the
    observability hooks that have nothing to do answer from the standard library alone — and only
    when the real resolver would also have said "no mokata repo here".

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import ast
import copy
import importlib
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)
import _split_family as _SF

from mokata import harvest as H
from mokata import perf, schema
from mokata_emit import DEFERRED, QUIET_OUTSIDE_MOKATA, SYNC_OBSERVE
from mokata_emit import surely_not_mokata as _surely_not_mokata
from mokata.init import init_repo
from mokata.quiet_spawn import hidden
from mokata.repo_identity import resolve_mokata_root

SRC = str(Path(__file__).resolve().parents[1] / "src")
LAZY_PACKAGES = ("mokata.govern", "mokata.memory", "mokata.knowledge", "mokata.adapters",
                 "mokata.engine")


def _silent(*_a, **_k):
    pass


def _fresh(code: str, cwd: str = None, stdin: str = "") -> subprocess.CompletedProcess:
    """Run `code` in a FRESH interpreter with this tree's `src/` first — the hook's own situation."""
    env = dict(os.environ, PYTHONPATH=SRC)
    return subprocess.run([sys.executable, "-c", code], input=stdin, cwd=cwd, env=_support.child_env(env), text=True,
                          encoding="utf-8", capture_output=True, timeout=120, **hidden())


def _git(*args: str) -> None:
    subprocess.run(["git", *args], check=True, capture_output=True, stdin=subprocess.DEVNULL,
                   **hidden())


def _commit(d: str) -> None:
    _git("-C", d, "-c", "user.email=hb@example.invalid", "-c", "user.name=hb", "commit",
         "--allow-empty", "-qm", "init")


# ======================================================================================
# 1 · the lazy package re-exports give back exactly what the eager ones did
# ======================================================================================

class TheLazyPackagesExportExactlyWhatTheyDid(unittest.TestCase):
    """A caller writing `from mokata.govern import WriteGate` must get the same object as before; the
    only change is WHEN the defining submodule loads."""

    def _eager_list(self, pkg: str):
        path = importlib.import_module(pkg).__file__
        tree = ast.parse(Path(path).read_text(encoding="utf-8"))
        guard = [n for n in tree.body if isinstance(n, ast.If)
                 and getattr(n.test, "id", "") == "TYPE_CHECKING"]
        self.assertEqual(1, len(guard), f"{pkg}: the eager list must stay under TYPE_CHECKING")
        out = {}
        for node in guard[0].body:
            self.assertIsInstance(node, ast.ImportFrom)
            for alias in node.names:
                out[alias.asname or alias.name] = (node.module, alias.name)
        return out

    def test_the_static_list_the_export_map_and_all_are_one_list(self):
        for pkg in LAZY_PACKAGES:
            mod = importlib.import_module(pkg)
            eager = self._eager_list(pkg)
            self.assertEqual(eager, dict(mod._EXPORTS), pkg)
            self.assertEqual(set(eager), set(mod.__all__), pkg)

    def test_every_name_is_the_defining_modules_own_object(self):
        for pkg in LAZY_PACKAGES:
            mod = importlib.import_module(pkg)
            for name, (sub, attr) in mod._EXPORTS.items():
                want = getattr(importlib.import_module(f"{pkg}.{sub}"), attr)
                self.assertIs(want, getattr(mod, name), f"{pkg}.{name}")

    def test_a_submodule_is_still_reachable_as_an_attribute_and_a_typo_is_still_an_error(self):
        import mokata.memory as memory
        self.assertIs(importlib.import_module("mokata.memory.store"), memory.store)
        with self.assertRaises(AttributeError):
            memory.no_such_name_here            # noqa: B018
        self.assertFalse(hasattr(memory, "__wrapped__"))

    def test_the_per_tool_call_secret_scan_does_not_load_the_governance_layer(self):
        """The business reason for the laziness: `secret-guard` runs on every Write/Edit/Bash and
        needs `govern.secrets` — not karpathy, doctor, the memory package or jsonschema. Reached through the
        package's export map (0.0.31 X2b2 moved the scan to `secrets_scan`), so a later move cannot blind it."""
        p = _fresh("import sys, mokata.govern as g; g.scan, g.has_secrets\n"
                   "print(sorted(m for m in sys.modules if m.startswith(('mokata.', 'jsonschema'))))")
        self.assertEqual(0, p.returncode, p.stderr)
        loaded = set(json.loads(p.stdout.replace("'", '"')))
        for heavy in ("mokata.govern.karpathy", "mokata.govern.doctor", "mokata.memory",
                      "mokata.govern.enforce", "jsonschema"):
            self.assertNotIn(heavy, loaded)


# ======================================================================================
# 2 · the manifest verdict is the built-in validator's — jsonschema only adds phrasing
# ======================================================================================

def _valid():
    from _support import sample_manifest_data
    return sample_manifest_data()


class TheManifestVerdictNeverNeedsJsonschema(unittest.TestCase):
    """Every hook that loads the Surface validates the manifest. Importing jsonschema cost ~60–80 ms
    a hook on every real install (the `mcp` dependency pulls it in), so it now runs only on a
    manifest the built-in pass already rejects. That is only sound if the built-in checks enforce
    EVERY constraint the JSON Schema states — proven here constraint by constraint, and by fuzz."""

    def _builtin_only(self, data):
        with mock.patch.dict(sys.modules, {"jsonschema": None}):
            return schema.validate_manifest(data)

    def test_each_schema_constraint_is_enforced_without_jsonschema(self):
        cases = {
            "manifest_version is a bool": lambda d: d.__setitem__("manifest_version", True),
            "manifest_version is a float": lambda d: d.__setitem__("manifest_version", 1.0),
            "mokata.version missing": lambda d: d["mokata"].pop("version"),
            "profile empty": lambda d: d.__setitem__("profile", ""),
            "settings not an object": lambda d: d.__setitem__("settings", []),
            "layer without enabled": lambda d: d.__setitem__("layers", {"x": {}}),
            "capability description not a string": lambda d: next(iter(d["capabilities"].values()))
            .__setitem__("description", 3),
            "capability layer not a string": lambda d: next(iter(d["capabilities"].values()))
            .__setitem__("layer", 3),
            "fallback empty": lambda d: next(iter(d["capabilities"].values()))
            .__setitem__("fallback", []),
            "fallback entry not a string": lambda d: next(iter(d["capabilities"].values()))
            .__setitem__("fallback", [7]),
            "tool version not a string": lambda d: next(iter(d["tools"].values()))
            .__setitem__("version", 2),
            "tool enabled not a bool": lambda d: next(iter(d["tools"].values()))
            .__setitem__("enabled", "yes"),
            "tool kind unknown": lambda d: next(iter(d["tools"].values())).__setitem__("kind", "x"),
            "detect.name not a string": lambda d: next(iter(d["tools"].values()))["detect"]
            .__setitem__("name", 5),
            "detect.type missing": lambda d: next(iter(d["tools"].values()))["detect"].pop("type"),
            "tools missing": lambda d: d.pop("tools"),
            "capabilities missing": lambda d: d.pop("capabilities"),
        }
        self.assertEqual([], self._builtin_only(_valid()))
        for label, mutate in cases.items():
            data = _valid()
            mutate(data)
            self.assertTrue(self._builtin_only(data), f"built-in pass accepted: {label}")

    def test_fuzz_whatever_jsonschema_rejects_the_builtin_pass_rejects(self):
        try:
            import jsonschema
        except ImportError:
            self.skipTest("jsonschema absent on this leg — the constraint-by-constraint test covers it")
        validator = jsonschema.Draft202012Validator(schema.MANIFEST_JSON_SCHEMA)
        values = [None, True, False, 0, 1, 2, 1.0, -1, "", "x", "grep", "cli", "command", [], ["x"],
                  [1], {}, {"enabled": True}, {"type": "command"}, {"a": 1}]
        rnd = random.Random(20261019)

        def paths(obj, pre=()):
            yield pre
            if isinstance(obj, dict):
                for k, v in obj.items():
                    yield from paths(v, pre + (k,))
            elif isinstance(obj, list):
                for i, v in enumerate(obj):
                    yield from paths(v, pre + (i,))

        base = _valid()
        rejected = 0
        for _ in range(3000):
            data = copy.deepcopy(base)
            for _m in range(rnd.randint(1, 3)):
                where = rnd.choice(list(paths(data))[1:])
                parent = data
                for k in where[:-1]:
                    parent = parent[k]
                if rnd.random() < 0.7:
                    parent[where[-1]] = copy.deepcopy(rnd.choice(values))
                elif isinstance(parent, dict):
                    del parent[where[-1]]
                else:
                    parent.pop(where[-1])
                if rnd.random() < 0.2 and isinstance(parent, dict):
                    parent[rnd.choice(["version", "description", "name", "layer", "enabled"])] = \
                        copy.deepcopy(rnd.choice(values))
            if any(True for _e in validator.iter_errors(data)):
                rejected += 1
                self.assertTrue(schema._builtin_errors(data), json.dumps(data)[:400])
        self.assertGreater(rejected, 500)          # the fuzz really exercised rejection

    def test_a_valid_manifest_loads_without_importing_jsonschema(self):
        with tempfile.TemporaryDirectory() as d:
            init_repo(root=d, profile="standard", assume_yes=True, out=_silent)
            p = _fresh("import sys\nfrom mokata.config import Surface\nSurface.load(%r)\n"
                       "print('jsonschema' in sys.modules)" % d)
        self.assertEqual(0, p.returncode, p.stderr)
        self.assertEqual("False", p.stdout.strip())

    def test_a_rejected_manifest_still_gets_jsonschemas_richer_messages_first(self):
        mod = type(sys)("jsonschema")

        class _V:
            def __init__(self, _s):
                pass

            def iter_errors(self, _d):
                return iter([type("E", (), {"path": ["tools"], "message": "rich"})()])

        mod.Draft202012Validator = _V
        bad = _valid()
        bad.pop("tools")
        with mock.patch.dict(sys.modules, {"jsonschema": mod}):
            errs = schema.validate_manifest(bad)
            self.assertEqual("tools: rich", errs[0])
            self.assertIn("tools must be an object", errs)
            self.assertEqual([], schema.validate_manifest(_valid()))


# ======================================================================================
# 3 · the stdlib fast path answers only where the real resolver would say "no mokata repo"
# ======================================================================================

class TheFastPathIsSoundAgainstTheResolver(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls._t = tempfile.TemporaryDirectory()
        t = os.path.realpath(cls._t.name)
        cls.layouts = {}
        plain = os.path.join(t, "plain", "sub")
        os.makedirs(plain)
        cls.layouts["plain dir"] = plain
        repo = os.path.join(t, "repo")
        os.makedirs(os.path.join(repo, "src"))
        _git("init", "-q", repo)
        _commit(repo)
        cls.layouts["git repo, no mokata"] = os.path.join(repo, "src")
        mrepo = os.path.join(t, "mrepo")
        os.makedirs(os.path.join(mrepo, "src"))
        _git("init", "-q", mrepo)
        init_repo(root=mrepo, profile="standard", assume_yes=True, out=_silent)
        _commit(mrepo)
        cls.layouts["mokata repo subdir"] = os.path.join(mrepo, "src")
        _git("-C", mrepo, "worktree", "add", "-q", os.path.join(t, "wt-m"))
        cls.layouts["worktree of a mokata repo, manifest uncommitted"] = os.path.join(t, "wt-m")
        _git("-C", repo, "worktree", "add", "-q", os.path.join(t, "wt-r"))
        cls.layouts["worktree of a plain repo"] = os.path.join(t, "wt-r")
        os.symlink(mrepo, os.path.join(repo, "src", "inner"))
        cls.layouts["symlink inside a plain repo, into a mokata repo"] = \
            os.path.join(repo, "src", "inner")
        os.symlink(os.path.join(mrepo, "src"), os.path.join(t, "link"))
        cls.layouts["symlinked path to a mokata subdir"] = os.path.join(t, "link")
        gl = os.path.join(t, "gitlink")
        os.makedirs(gl)
        os.symlink(os.path.join(mrepo, ".git"), os.path.join(gl, ".git"))
        cls.layouts[".git is a symlink to a mokata repo's"] = gl
        sub = os.path.join(t, "submodule-like")
        os.makedirs(sub)
        with open(os.path.join(sub, ".git"), "w", encoding="utf-8") as fh:
            fh.write(f"gitdir: {os.path.join(mrepo, '.git')}\n")
        cls.layouts[".git is a file pointing into a mokata repo"] = sub

    @classmethod
    def tearDownClass(cls):
        cls._t.cleanup()

    def test_it_says_not_mokata_only_where_the_resolver_finds_no_root(self):
        decided = 0
        for label, path in self.layouts.items():
            if _surely_not_mokata(path):
                decided += 1
                self.assertIsNone(resolve_mokata_root(path).root, label)
        self.assertGreaterEqual(decided, 2)            # it really answers the common cases
        self.assertTrue(_surely_not_mokata(self.layouts["plain dir"]))
        self.assertTrue(_surely_not_mokata(self.layouts["git repo, no mokata"]))

    def test_it_never_decides_a_mokata_repo_or_a_worktree(self):
        for label in ("mokata repo subdir", "worktree of a mokata repo, manifest uncommitted",
                      ".git is a file pointing into a mokata repo",
                      ".git is a symlink to a mokata repo's"):
            self.assertFalse(_surely_not_mokata(self.layouts[label]), label)
        self.assertFalse(_surely_not_mokata(None))     # garbage never short-circuits a hook

    def test_outside_mokata_the_quiet_hooks_load_no_engine_and_say_nothing(self):
        """The plugin's hooks fire in every repo the user opens. Outside a mokata repo the quiet
        observability hooks must exit 0 with no output, having imported only the front door — and,
        for the ones the front door spools (0.0.26 O3), not even the dispatcher, and spooling
        nothing (the plugin route; the per-project settings route always reaches its handler)."""
        d = self.layouts["git repo, no mokata"]
        payload = json.dumps({"session_id": "S1", "cwd": d, "hook_event_name": "Stop",
                              "tool_name": "mcp__mokata__session_save",
                              "tool_response": {"registered": "r1"}})
        code = ("import sys, json\nfrom mokata_emit import main\nrc = main(sys.argv[1:])\n"
                "sys.stderr.write('\\nMODS ' + json.dumps(sorted(m for m in sys.modules "
                "if m.startswith('mokata'))) + ' ' + str('dataclasses' in sys.modules))\n"
                "raise SystemExit(rc)")
        spool = os.path.join(self._t.name, "quiet-spool")
        for sub in QUIET_OUTSIDE_MOKATA:
            for extra in (["--via-plugin"],):
                env = dict(os.environ, PYTHONPATH=SRC, MOKATA_HOOK_SPOOL=spool)
                p = subprocess.run([sys.executable, "-c", code, sub, *extra], input=payload,
                                   cwd=d, env=_support.child_env(env), text=True, encoding="utf-8",
                                   capture_output=True, timeout=60, **hidden())
                self.assertEqual(0, p.returncode, (sub, p.stderr))
                self.assertEqual("", p.stdout, sub)
                mods, dc = p.stderr.rsplit("MODS ", 1)[1].rsplit(" ", 1)
                want = (["mokata_emit"] if sub in DEFERRED + SYNC_OBSERVE
                        else sorted(["mokata", "mokata.swallow", "mokata_emit"]
                            + ["mokata." + f[:-3] for f in _SF.family_paths("hook_cli.py")]))
                self.assertEqual(want, json.loads(mods), sub)
                self.assertEqual("False", dc, sub)
                self.assertFalse(os.path.exists(os.path.join(d, ".mokata")), sub)
                self.assertFalse(os.path.isdir(spool) and os.listdir(_support.fixture_root(spool)), sub)

    def test_in_a_mokata_repo_the_same_hooks_still_do_their_work(self):
        """The fast path must not swallow the real case: a bound session's Stop still drafts."""
        from mokata import run_intent as RI
        from mokata.config import Surface
        from mokata.govern.resume import PipelineCheckpoint
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            _git("init", "-q", d)
            init_repo(root=d, profile="standard", assume_yes=True, out=_silent)
            PipelineCheckpoint(Surface.load(d).state, "r1").ensure_registered()
            self.assertTrue(RI.bind_registered(d, "S1", "r1"))
            payload = json.dumps({"session_id": "S1", "cwd": d, "hook_event_name": "Stop",
                                  "last_assistant_message": "done"})
            env = dict(os.environ, PYTHONPATH=SRC)
            env["MOKATA_HOOK_SPOOL"] = os.path.join(d, "spool")
            # HB-STOP-SPOOL-CLEANUP-RACE-WINDOWS (0.0.29 F, B-Q2) — the hook runs as a door tree, so
            # the test can wait for the drainer it started to EXIT (Windows: the drainer is in the
            # hook's Job Object; ACTIVE_PROCESS_ZERO is the event) before the tree it held is
            # removed. Before, the temp dir went right after the spool emptied, while the drainer
            # still had one directory listing to make: a PermissionError on Windows.
            from mokata.quiet_spawn import spawn_jobbed
            err = os.path.join(d, "hook.err")
            with open(err, "wb") as fe:
                tree = spawn_jobbed([sys.executable, "-m", "mokata_emit", "stop", "--via-plugin"],
                                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=fe,
                                    cwd=d, env=_support.child_env(env))
                try:
                    tree.proc.stdin.write(payload.encode("utf-8"))
                    tree.proc.stdin.close()
                    rc = tree.wait_exit()            # the hook's own exit (an event, no clock)
                    _wait_drained(env["MOKATA_HOOK_SPOOL"])
                    tree.wait_empty()                # every process of the hook's tree has exited
                finally:
                    tree.close()
            with open(err, encoding="utf-8", errors="replace") as fh:
                self.assertEqual(0, rc, fh.read())
            drafts = H.drafts(d)
            self.assertEqual(1, len(drafts))
            self.assertIn("- last word: done", drafts[0].value)


# ======================================================================================
# 4 · the session draft reads the record once and is byte-identical
# ======================================================================================

class TheHarvestReadsTheRecordOnce(unittest.TestCase):

    def test_the_two_step_note_equals_the_one_pass_note(self):
        def one_pass(lines, last):
            lines = list(lines)
            if isinstance(last, str) and last.strip():
                msg = " ".join(last.split())
                if len(msg) > H.LAST_MESSAGE_CHARS:
                    msg = msg[:H.LAST_MESSAGE_CHARS - 1] + "…"
                lines.append(f"- last word: {msg}")
            note = "\n".join(lines)
            return note[:H.MAX_NOTE_CHARS - 1] + "…" if len(note) > H.MAX_NOTE_CHARS else note

        rnd = random.Random(7)
        for _ in range(5000):
            lines = ["- " + "x" * rnd.randint(0, H.MAX_NOTE_CHARS // 2)
                     for _ in range(rnd.randint(0, 6))]
            last = rnd.choice([None, "", "  ", "thanks", "y " * rnd.randint(1, 400)])
            self.assertEqual(one_pass(lines, last),
                             H._with_last_word(H._bounded_note("\n".join(lines)), last))

    def test_a_harvest_builds_the_note_once(self):
        with tempfile.TemporaryDirectory() as d:
            init_repo(root=d, profile="standard", assume_yes=True, out=_silent)
            with mock.patch("mokata.run_intent.session_claim", return_value=("bound", "r1")), \
                    mock.patch.object(H, "build_note", wraps=H.build_note) as spy:
                H.harvest(d, "S1", "stop", "bye")
            self.assertEqual(1, spy.call_count)


# ======================================================================================
# 5 · HOOK-BUDGET enforced: every wired hook, cold process, p95, against its kind's number
# ======================================================================================

def _payloads(d: str) -> dict:
    base = {"session_id": "S1", "cwd": d, "transcript_path": "/dev/null",
            "permission_mode": "default"}
    write = {"file_path": os.path.join(d, "src", "a.py"), "content": "x = 2\n" * 300}
    return {
        "secret-guard": dict(base, hook_event_name="PreToolUse", tool_name="Write", tool_input=write),
        "gate-guard": dict(base, hook_event_name="PreToolUse", tool_name="Write", tool_input=write),
        "dirty-track": dict(base, hook_event_name="PostToolUse", tool_name="Write",
                            tool_input=write, tool_response={"success": True}),
        # 0.0.26 O3: a REAL registration — run-bind is synchronous, so the timed path is the bind
        # itself (a `session_save` that registered nothing is answered on the standard library).
        "run-bind": dict(base, hook_event_name="PostToolUse", tool_name="mcp__mokata__session_save",
                         tool_input={"register": True}, tool_response={"registered": "r1"}),
        "user-prompt-submit": dict(base, hook_event_name="UserPromptSubmit",
                                   prompt="fix the parser bug"),
        "pre-compact": dict(base, hook_event_name="PreCompact", trigger="auto"),
        "subagent-start": dict(base, hook_event_name="SubagentStart", agent_id="A1",
                               agent_type="general"),
        "subagent-stop": dict(base, hook_event_name="SubagentStop", agent_id="A1"),
        "stop": dict(base, hook_event_name="Stop"),
        # R1 (0.0.26) — the synchronous evidence gate, timed on a completion CLAIM (the path that
        # resolves the run; without a claim it answers sooner).
        "stop-gate": dict(base, hook_event_name="Stop",
                          last_assistant_message="All tests pass — the feature is done."),
        "session-start": dict(base, hook_event_name="SessionStart", source="startup"),
        "session-end": dict(base, hook_event_name="SessionEnd", reason="exit"),
        "statusline": dict(base, model={"display_name": "Opus"}, workspace={"current_dir": d}),
    }


def _wait_drained(spool: str, timeout: float = 60.0) -> None:
    """Block until the O3 drainer has emptied `spool` (entries, in-flight work AND its lock)."""
    import time
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not os.path.isdir(spool) or not os.listdir(_support.fixture_root(spool)):
            return
        time.sleep(0.02)
    raise AssertionError(f"spool not drained in {timeout}s: {os.listdir(_support.fixture_root(spool))}")


def _refresh_mark(root: str):
    """What SessionStart's refresher will have changed once it has run: the briefing cache's
    `lines.json` (`briefing_cache.store`, written by every refresh before it releases its lock)."""
    try:
        return os.stat(os.path.join(root, ".mokata", "temp_local", "briefing",
                                    "lines.json")).st_mtime_ns
    except OSError:
        return None


def _confirmed(measure, holds, batches: int) -> list:
    """THE BREACH RULE (0.0.29 F round 3, verifier r2 M2) — a breach must CONFIRM itself before a
    cell fails: a batch that meets the bound ends the case green; a batch that breaches it is
    re-measured in a FRESH batch (new processes, its own interleaved interpreter floor), up to
    `batches`, and the case is red only when EVERY batch breached. A real regression (a hook 2x
    slower) is slow in every batch; a load spike is not. The cells grade `min` of what was seen.
    Graded at a load average below ~8 (the 0.0.29 F evidence records `uptime` around each run)."""
    seen = []
    for _ in range(batches):
        seen.append(measure())
        if holds(seen[-1][0]):
            break
    return seen


class TheBreachConfirmsItself(unittest.TestCase):
    """guard — the rule above, on scripted measurements (no clock): one noisy breach then a pass is
    green after two batches; a breach in every batch is red after all of them; a pass is one batch."""

    def _run(self, values):
        it = iter(values)
        seen = _confirmed(lambda: (next(it),), lambda v: v <= 100, 3)
        return [v for (v,) in seen], min(seen)[0] <= 100

    def test_a_noisy_breach_is_re_measured_and_passes(self):
        self.assertEqual(([180, 90], True), self._run([180, 90, 999]))

    def test_a_breach_in_every_batch_is_red(self):
        self.assertEqual(([180, 170, 190], False), self._run([180, 170, 190]))

    def test_a_pass_is_one_batch(self):
        self.assertEqual(([50], True), self._run([50, 999, 999]))


def _wait_refreshed(root: str, mark, guard: float = 600.0) -> None:
    """Block until SessionStart's detached briefing refresher (0.0.26 O12b) has RUN and released its
    lock — an event (0.0.29 F): `lines.json` moved past `mark` and `refresh.lock` is gone. Before,
    this gave the lock one second to appear and returned if it had not, so a refresher still
    starting raced the next timed run (and, in the miss cell, re-stored the answer the cell had just
    deleted). Like the drain, it is off the harness's clock. Outside a mokata repo there is none.
    `guard` is a hang guard (a refresher that never finishes), not a grade."""
    import time
    base = os.path.join(root, ".mokata", "temp_local", "briefing")
    from mokata.config import Surface
    if not Surface.is_initialized(root):
        return                  # no refresher outside a mokata repo (other hooks may still have
                                # made `.mokata/temp_local` there: the directory is not the test)
    lock = os.path.join(base, "refresh.lock")
    deadline = time.monotonic() + guard
    while time.monotonic() < deadline:
        if _refresh_mark(root) != mark and not os.path.exists(lock):
            return
        time.sleep(0.02)
    raise AssertionError(f"SessionStart's refresher did not finish in {guard:g}s ({base})")


def _p95(xs):
    xs = sorted(xs)
    return xs[max(0, int(round(0.95 * len(xs))) - 1)]


def _load() -> "list":
    try:
        return [round(x, 2) for x in os.getloadavg()]
    except (AttributeError, OSError):
        return []


def _measure_row(key: str, seen: list, samples: list, floor: list) -> None:
    """One `[HB-MEASURE]` line (stderr): what `tests/data/hook_budget_measured.json` is derived
    from — the graded value (best batch, normalised), every batch, the raw samples and floor of the
    last batch, and the load average beside it (siblings building in parallel move it)."""
    best = min(seen)
    sys.stderr.write("\n[HB-MEASURE] " + json.dumps({
        "key": key, "os": sys.platform, "p95_norm": round(best[0], 1),
        "batches": [[round(a, 1), round(b, 1), round(c, 1)] for a, b, c in seen],
        "samples": [round(x, 1) for x in samples], "floor": [round(x, 1) for x in floor],
        "load": _load()}, sort_keys=True) + "\n")


class HookBudgetHoldsForEveryWiredHook(unittest.TestCase):
    """doc 109 §17.2, measured the way the harness experiences it: a fresh process per call through
    the plugin's own launcher (`hooks.json` -> `mokata-hook-launch` -> the pinned runtime, with
    Claude Code's `PYTHONDONTWRITEBYTECODE=1` set: `_support.plugin_route_hook`, 0.0.28 W5) into
    the `mokata_emit` front door (0.0.26 O3:
    observe hooks are spooled and drained by a detached process; the drain is let finish between
    calls and is NOT timed, as it is not on the harness's clock) — on the PLUGIN route (`--via-plugin`, the globally installed one — the heavier of
    the two routes, it also checks for a settings-route twin), the payload on stdin, p95 over N calls
    after two warm-ups. Three fixtures:
    OUTSIDE a mokata repo (the plugin installed globally), a mokata REPO with no run, and a session
    BOUND to a run (where the hooks do their real work). Noise-robust without loosening the bound: a
    case passes when ANY of up to three batches meets it — a real regression misses all three. Each
    p95 is divided by `perf.interpreter_factor` of a bare `python -c pass` measured interleaved with
    it, so a box slowed by parallel suites is not read as a slow hook (factor 1 on an idle box)."""

    N = 15
    BATCHES = 3
    FLOOR = (sys.executable, "-c", "pass")

    @classmethod
    def setUpClass(cls):
        from mokata import run_intent as RI
        from mokata.config import Surface
        from mokata.govern.resume import PipelineCheckpoint
        cls._t = tempfile.TemporaryDirectory()
        t = os.path.realpath(cls._t.name)
        cls.dirs = {}
        for name in ("outside", "repo", "bound"):
            d = os.path.join(t, name)
            os.makedirs(os.path.join(d, "src"))
            _git("init", "-q", d)
            with open(os.path.join(d, "src", "a.py"), "w", encoding="utf-8") as fh:
                fh.write("x = 1\n")
            if name != "outside":
                init_repo(root=d, profile="standard", assume_yes=True, out=_silent)
            cls.dirs[name] = d
        PipelineCheckpoint(Surface.load(cls.dirs["bound"]).state, "r1").ensure_registered()
        RI.bind_registered(cls.dirs["bound"], "S1", "r1")
        cls.relax = perf.margin_relax()
        cls.rows = []

    @classmethod
    def tearDownClass(cls):
        if cls.rows:
            sys.stderr.write("\n[HOOK-BUDGET] cold-process p95 ms (%s; relax x%g):\n"
                             % (sys.platform, cls.relax)
                             + "".join(f"  {r}\n" for r in cls.rows))
        cls._t.cleanup()

    def _batch(self, sub: str, d: str, body, before=None) -> "tuple":
        """(hook p95, bare-interpreter p50) — the floor runs INTERLEAVED with the hook, so both see
        the same box at the same moment (`perf.interpreter_factor`). `body` is the payload, or a
        callable giving run `i`'s; `before(i)` runs untimed ahead of run `i` (the miss cell)."""
        import statistics
        import time
        spool = os.path.join(self._t.name, "spool")
        argv, env = _support.plugin_route_hook(
            sub, "--via-plugin",
            env=dict(os.environ, PYTHONPATH=SRC, CLAUDE_PROJECT_DIR=d, MOKATA_HOOK_SPOOL=spool),
            home=os.path.join(self._t.name, "home"))
        xs, floor, outs = [], [], []
        for i in range(self.N + 2):
            if before is not None:
                before(i)
            payload = body(i) if callable(body) else body
            mark = _refresh_mark(d) if sub == "session-start" else None
            t0 = time.perf_counter()
            p = subprocess.run(argv, input=payload, cwd=d,
                               env=_support.child_env(env), capture_output=True, timeout=60, **hidden())
            t1 = time.perf_counter()
            _wait_drained(spool)
            if sub == "session-start":
                _wait_refreshed(d, mark)       # O12b: SessionStart's detached refresher, untimed
            t1b = time.perf_counter()
            subprocess.run(self.FLOOR, stdin=subprocess.DEVNULL, capture_output=True, timeout=60,
                           **hidden())
            if i >= 2:
                xs.append((t1 - t0) * 1000.0)
                floor.append((time.perf_counter() - t1b) * 1000.0)
                outs.append(p.stdout.decode("utf-8", "replace"))
        self._last = (xs, floor)
        self._outs = outs
        return _p95(xs), statistics.median(floor)

    def _check(self, fixture: str, subs) -> None:
        d = self.dirs[fixture]
        payloads = _payloads(d)
        over = []
        for sub in subs:
            budget, is_target = perf.hook_budget_ms(sub, fixture)
            body = json.dumps(payloads[sub]).encode("utf-8")
            def measure(sub=sub, body=body):
                p95, floor = self._batch(sub, d, body)
                return (p95 / perf.interpreter_factor(floor), p95, floor)
            seen = _confirmed(measure, lambda v, sub=sub: perf.hook_budget_holds(sub, fixture, v),
                              self.BATCHES)
            best = min(seen)
            _measure_row(f"{sub}@{fixture}", seen, *self._last)
            label = "target" if is_target else "measured ceiling"
            self.rows.append(f"{fixture:<8} {sub:<19} p95 {best[0]:7.1f} normalised ({best[1]:.1f} "
                             f"raw, floor {best[2]:.1f})  {label} {budget:g}")
            if not perf.hook_budget_holds(sub, fixture, best[0]):   # this OS's measured column
                over.append(f"{sub} @ {fixture}: {best[0]:.1f} > {budget * self.relax:g} {seen}")
        self.assertEqual([], over)

    def test_every_wired_hook_has_a_kind_and_doc_109s_numbers_are_the_targets(self):
        from mokata.hook_cli import _SUBCOMMANDS
        self.assertEqual(set(_SUBCOMMANDS), set(perf.HOOK_KINDS))
        # U14 (0.0.26): the `context` kind is RULED at 150 ms — no longer a proposal.
        self.assertEqual({"observe": 50.0, "gate": 150.0, "context": 150.0},
                         perf.HOOK_BUDGET_TARGETS_MS)
        self.assertEqual({"session-start", "user-prompt-submit", "subagent-start", "statusline"},
                         {s for s, k in perf.HOOK_KINDS.items() if k == "context"})
        # U13: what the front door spools is the observe kind — nothing that answers — minus
        # `run-bind`, which stays synchronous (the gate reads its binding on the next tool call).
        self.assertEqual(set(DEFERRED) | set(SYNC_OBSERVE),
                         {s for s, k in perf.HOOK_KINDS.items() if k == "observe"})
        self.assertEqual(("run-bind",), SYNC_OBSERVE)

    def test_outside_a_mokata_repo(self):
        self._check("outside", list(perf.HOOK_KINDS))

    def test_in_a_mokata_repo_with_no_run(self):
        self._check("repo", list(perf.HOOK_KINDS))

    def test_in_a_session_bound_to_a_run(self):
        self._check("bound", list(perf.HOOK_KINDS))


#: The fixture's line length — at or under the SHORTEST line the progress log's writer can emit
#: (`TheFixtureIsTheWorstCase` pins it): what a start pays per log line scales with the line COUNT in
#: the 8 MiB window, not its bytes, so the worst case is the shortest line. 130 B is 64.5k lines.
WORST_LINE_BYTES = 130


def _worst_case_line(iso: str, run: str) -> str:
    """One `WORST_LINE_BYTES` line with every `ENVELOPE_KEYS` key, as short as it can be made."""
    from mokata.progress_events import ENVELOPE_KEYS
    import uuid
    ev = dict.fromkeys(ENVELOPE_KEYS)
    ev.update(event_id=uuid.uuid4().hex[:8], ts=iso, schema_version=1, type="p",
              stage="d", run_id=run, data={"n": ""})
    pad = WORST_LINE_BYTES - len(json.dumps(ev, separators=(",", ":"))) - 1
    ev["data"]["n"] = "x" * pad
    line = json.dumps(ev, separators=(",", ":")) + "\n"
    assert len(line.encode("utf-8")) == WORST_LINE_BYTES, len(line)
    return line


class TheFixtureIsTheWorstCase(unittest.TestCase):
    """The budget cell below is only the worst case if no real line is shorter than its lines."""

    def test_no_line_the_writer_emits_is_shorter_than_the_fixtures(self):
        from mokata.progress_events import ProgressLog
        with tempfile.TemporaryDirectory() as t:
            path = os.path.join(t, "log.jsonl")
            # every field the caller controls at its emptiest: no type, no stage, no run, no data
            ProgressLog(path).append_event("", "", run_id=None, data={})
            with open(path, "rb") as fh:
                line = fh.read()
        ts = json.loads(line)["ts"]
        shortest = len(line) - (len(ts) - len(ts.split(".")[0] + "+00:00") if "." in ts else 0)
        self.assertGreaterEqual(shortest, WORST_LINE_BYTES,
                                "a real line can be shorter than the budget fixture's: lower "
                                "WORST_LINE_BYTES to it")

    def test_the_fixture_line_is_that_long_and_an_event(self):
        line = _worst_case_line("2030-01-01T00:00:00Z", "r1")
        self.assertEqual(WORST_LINE_BYTES, len(line.encode("utf-8")))
        from mokata.progress_events import ENVELOPE_KEYS
        self.assertEqual(set(ENVELOPE_KEYS), set(json.loads(line)))


class SessionStartHoldsOnEverySourceAtTheLogBound(unittest.TestCase):
    """0.0.28 F rounds 3-4 — SessionStart on EVERY source (startup, resume, clear, compact) with the
    progress log AT its read bound (8 MiB, every line newer than the run's start, so every backward
    reader walks all of it) of WORST-CASE lines (`WORST_LINE_BYTES`, 64.5k of them) and a full
    timeline (`TIMELINE_KEEP` lines), measured exactly as above, on both fixtures that read it:
    `bound` (the session bound to a run: re-anchor, working set, current stage, the next-step
    derivation) and `repo` (no run). Each source must hold at `perf.MARGIN` of its ceiling, not at
    the ceiling: a cell that passes at 399 of 400 is a cell that flakes on the runners.

    0.0.29 F (refute H2) — TWO cells. HIT: one session id and one Claude process, `/clear` and
    `/compact` (the starts the stored answer is for), the refresher's stored next-step answer left
    in place, so every timed start is served from the store (asserted by state, per source: a
    hit's line says how old it is). MISS: a fresh session id per run AND the stored answer
    deleted before each, so the derivation walks the 8 MiB log every time — the path a real start in
    a new Claude process takes. Each has its own measured ceiling (`session-start@<fixture>-8mib-
    <cell>`); the miss ceilings are the owned gaps (`perf.HOOK_BUDGET_OWNED_GAPS`)."""

    MARGIN = perf.MARGIN
    N = HookBudgetHoldsForEveryWiredHook.N
    BATCHES = HookBudgetHoldsForEveryWiredHook.BATCHES
    FLOOR = HookBudgetHoldsForEveryWiredHook.FLOOR
    _batch = HookBudgetHoldsForEveryWiredHook._batch

    @classmethod
    def setUpClass(cls):
        import time
        import uuid
        from mokata import run_intent as RI
        from mokata.config import Surface
        from mokata.govern.resume import PipelineCheckpoint
        from mokata.hints import LOG_BYTE_CAP, TIMELINE_KEEP, timeline_path
        from mokata.progress_events import PROGRESS_EVENTS_FILENAME
        from mokata.tdd_state import state_dir
        cls._t = tempfile.TemporaryDirectory()
        now = time.time()
        iso = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now + 60)) + "Z"
        cls.dirs = {}
        for fixture in ("bound", "repo"):
            d = os.path.join(os.path.realpath(cls._t.name), fixture)
            os.makedirs(os.path.join(d, "src"))
            _git("init", "-q", d)
            with open(os.path.join(d, "src", "a.py"), "w", encoding="utf-8") as fh:
                fh.write("x = 1\n")
            init_repo(root=d, profile="standard", assume_yes=True, out=_silent)
            if fixture == "bound":
                PipelineCheckpoint(Surface.load(d).state, "r1").ensure_registered()
                RI.bind_registered(d, "S1", "r1")
            os.makedirs(state_dir(d), exist_ok=True)
            with open(os.path.join(state_dir(d), PROGRESS_EVENTS_FILENAME), "a",
                      encoding="utf-8") as fh:
                n = 0
                while n < LOG_BYTE_CAP:
                    line = _worst_case_line(iso, "r1")
                    fh.write(line)
                    n += len(line)
            tl = timeline_path(d)
            os.makedirs(os.path.dirname(tl), exist_ok=True)
            with open(tl, "w", encoding="utf-8") as fh:
                for i in range(TIMELINE_KEEP):
                    fh.write(json.dumps({"id": uuid.uuid4().hex, "t": now - 3600 + i * 0.1,
                                         "session": "S1", "run": "r1", "path": f"src/m{i % 400}.py",
                                         "kind": "after" if i % 2 else "before", "sha": "a" * 40,
                                         "state": "ok", "size": 1234}) + "\n")
            cls.dirs[fixture] = d
        cls.relax = perf.margin_relax()

    @classmethod
    def tearDownClass(cls):
        cls._t.cleanup()

    def _fixture(self, fixture, cell):
        from mokata import briefing_cache as BC
        key = f"{fixture}-8mib-{cell}"
        ceiling, _target = perf.hook_budget_ms("session-start", key)
        allowed = ceiling * self.MARGIN * self.relax
        d = self.dirs[fixture]
        resume = os.path.join(BC.cache_dir(d), BC.RESUME_FILENAME)
        over, rows, said = [], [], []
        # the hit is claimed only inside one Claude process — `/clear`, `/compact` (note §3e:
        # `startup`/`resume` are a new process, whose pid fact flips: they are the miss cell's)
        sources = ("clear", "compact") if cell == "hit" else ("startup", "resume", "clear",
                                                               "compact")
        for source in sources:
            def body(i, source=source):
                sid = "S1" if cell == "hit" else f"S-miss-{source}-{i}-{os.getpid()}"
                return json.dumps({"session_id": sid, "cwd": d, "transcript_path": "",
                                   "hook_event_name": "SessionStart", "source": source}).encode()

            def drop(_i):
                if os.path.exists(resume):
                    os.remove(resume)              # the next start finds no stored answer
            def measure(body=body, drop=drop):
                p95, floor = self._batch("session-start", d, body,
                                         before=drop if cell == "miss" else None)
                said.extend((source, o) for o in self._outs)
                return (p95 / perf.interpreter_factor(floor), p95, floor)
            seen = _confirmed(measure, lambda v: v <= allowed, self.BATCHES)
            best = min(seen)
            _measure_row(f"session-start@{key}:{source}", seen, *self._last)
            rows.append(f"{source:<8} p95 {best[0]:7.1f} normalised ({best[1]:.1f} raw, floor "
                        f"{best[2]:.1f})  allowed {allowed:g} ({self.MARGIN:g} x ceiling "
                        f"{ceiling * self.relax:g})")
            if best[0] > allowed:
                over.append(f"{source}: {best[0]:.1f} > {allowed:g} {seen}")
        sys.stderr.write(f"\n[HOOK-BUDGET 8 MiB x {WORST_LINE_BYTES} B lines] session-start @ "
                         f"{key}:\n" + "".join(f"  {r}\n" for r in rows))
        if fixture == "bound":
            # the cell is what it says by STATE: a stored answer is said with its age, a derived
            # one never is (`bootstrap._cached_resume_hint`)
            aged = re.compile(r"[Nn]ext step[^\n]*\(derived [^()]* ago\)")
            got = sorted({(src, bool(aged.search(o))) for src, o in said})
            if cell == "hit":
                self.assertEqual([(s, True) for s in sorted({s for s, _ in said})], got,
                                 "a timed start in the hit cell derived instead of hitting")
            else:
                self.assertEqual([(s, False) for s in sorted({s for s, _ in said})], got,
                                 "the miss cell was served a stored answer")
        self.assertEqual([], over)

    def test_every_source_holds_its_margin_bound_miss(self):
        self._fixture("bound", "miss")

    def test_every_source_holds_its_margin_bound_hit(self):
        self._fixture("bound", "hit")

    def test_every_source_holds_its_margin_repo_miss(self):
        self._fixture("repo", "miss")

    def test_every_source_holds_its_margin_repo_hit(self):
        self._fixture("repo", "hit")

if __name__ == "__main__":
    unittest.main()
