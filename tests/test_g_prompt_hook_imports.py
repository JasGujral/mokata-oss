"""0.0.30 G3 (`HOOK-PROMPT-DARWIN-CI-NO-HEADROOM`, ruling D13) — the prompt hook loads only what it uses.

The UserPromptSubmit hook runs on every turn against a 150 ms product target. In a session bound to a
run it needs two engine modules (`live_evidence`, `spec_anchor`), but `from .engine.live_evidence
import …` ran `mokata/engine/__init__.py`, which imported EVERY engine submodule: measured 16.3 ms of
the bound hook's ~68 ms on a Mac (`0030-evidence/G/engine_lazy_probe.out.txt`). `mokata.engine` is now
a lazy package by the `mokata.knowledge` door (PEP 562), and these tests grade the import set by
STATE — `sys.modules` in a fresh interpreter — so a heavier import set reds by NAME before it reds a
clock on a loaded runner.

  * every `from mokata.engine import X` in src/ and tests/ still resolves to the defining module's
    own object (and a name that is not exported is still an ImportError);
  * the bound hook holds `engine.live_evidence` + `engine.spec_anchor` and none of the six heavy
    engine modules;
  * the unbound hook loads no `mokata.engine` module at all, and its mokata module set is a pinned
    list.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

import ast
import importlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

import _support  # noqa: F401  (puts src/ on the path)

from mokata.init import init_repo
from mokata.quiet_spawn import hidden

_TESTS = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.join(os.path.dirname(_TESTS), "src")

#: The engine modules a bound prompt hook must NOT load (it calls none of them).
HEAVY = ("mokata.engine.phases", "mokata.engine.premortem", "mokata.engine.preview",
         "mokata.engine.ship", "mokata.engine.compliance", "mokata.engine.completeness")

#: The UNBOUND prompt hook's mokata module set (a repo with mokata, no run bound to the session).
#: A module added to the prompt path reds HERE, by name — before it reds the 150 ms clock on a
#: loaded macOS runner. Grow it only with the reason in the commit.
#: Pinned 2026-11-20 on the 0.0.30 base (54 modules, no `mokata.engine*`).
UNBOUND_MODULES = (
    # 0.0.31 RT-7: the route hint (one line at a session's first prompt or a stage change):
    # `route_hint` asks, `skill_router` ranks over the packaged `catalog`. Budgeted on its own
    # (ROUTE_HINT_BUDGET_SECS) and inside test_hb_hook_budget's measured ceilings.
    "mokata.catalog", "mokata.route_hint", "mokata.skill_router",
    "mokata", "mokata.atomicfile", "mokata.bootstrap", "mokata.config", "mokata.context_budget",
    "mokata.degrade", "mokata.deprecation", "mokata.detect", "mokata.dsn", "mokata.errors",
    # 0.0.30 D (FR-4): the fix door, via `memory.embed`'s MODEL_SIZE — stdlib-only at import
    "mokata.fixes",
    # 0.0.30 A: `bootstrap` imports the one briefing sentence (GATE-2, LOCAL_FIRST); stdlib-only at import
    "mokata.claims",
    "mokata.govern", "mokata.govern.cache", "mokata.govern.ledger", "mokata.govern.rules",
    # 0.0.31 X2b2: the pure-move split of govern/secrets; `scan` (loaded per turn) now lives in this sibling
    "mokata.govern.secrets", "mokata.govern.secrets_scan", "mokata.hook_io", "mokata.hook_prompt", "mokata.hook_session", "mokata.ide", "mokata.ide.context",
    "mokata.ide.statedir", "mokata.injection_ledger", "mokata.manifest", "mokata.memory",
    "mokata.memory._sqlite", "mokata.memory.access", "mokata.memory.backends", "mokata.memory.backends_postgres",
    "mokata.memory.brain", "mokata.memory.edges", "mokata.memory.embed", "mokata.memory.episodic",
    "mokata.memory.expansion", "mokata.memory.graph_anchors", "mokata.memory.item",
    "mokata.memory.lifecycle", "mokata.memory.scope", "mokata.memory.selection",
    # 0.0.31 X2b: the pure-move splits of backends/store; the same code, already loaded per turn, in more files
    "mokata.memory.store", "mokata.memory.store_healing", "mokata.memory.store_review",
    "mokata.memory.store_types", "mokata.memory.team_writer", "mokata.memory.tiered", "mokata.oslock",
    "mokata.project", "mokata.repo_identity", "mokata.repo_walk", "mokata.router",
    "mokata.run_intent", "mokata.run_mode", "mokata.schema", "mokata.session",
    "mokata.session_ancestry", "mokata.session_index", "mokata.session_state", "mokata.state",
    "mokata.tdd_state", "mokata.team_docs", "mokata.team_health",
    # 0.0.31 X2a: the swallow door, imported by every module that swallows; it imports `sys` only
    "mokata.swallow",
)


def _engine_import_sites():
    """(file, line, name) for every `from mokata.engine import X` / `from .engine import X` (src)."""
    out = []
    for top in (_SRC, _TESTS):
        for rel, path in _support.iter_files(top, _support.SHIPS):
            if not rel.endswith(".py"):
                continue
            with open(path, encoding="utf-8") as fh:
                try:
                    tree = ast.parse(fh.read())
                except SyntaxError:
                    continue
            pkg = None
            if path.startswith(_SRC):
                pkg = os.path.relpath(os.path.dirname(path), _SRC).replace(os.sep, ".")
            for node in ast.walk(tree):
                if not isinstance(node, ast.ImportFrom):
                    continue
                if node.level and pkg:
                    base = pkg.split(".")
                    base = base[: len(base) - (node.level - 1)]
                    mod = ".".join(base + ([node.module] if node.module else []))
                else:
                    mod = node.module or ""
                if mod == "mokata.engine":
                    out += [(os.path.relpath(path, os.path.dirname(_TESTS)), node.lineno, a.name)
                            for a in node.names]
    return out


class EveryEngineNameResolves(unittest.TestCase):
    """The lazy package changes WHEN a submodule loads, never WHAT a caller gets."""

    def test_every_import_site_gets_the_defining_modules_object(self):
        import mokata.engine as E
        sites = _engine_import_sites()
        self.assertGreaterEqual(len(sites), 15, "the sweep found the import sites: %r" % sites)
        for path, line, name in sites:
            with self.subTest("%s:%d %s" % (path, line, name)):
                if name not in E._EXPORTS:          # `from .engine import spec_history`: a module
                    self.assertIs(importlib.import_module("mokata.engine." + name),
                                  getattr(E, name), "neither an export nor a submodule")
                    continue
                sub, attr = E._EXPORTS[name]
                want = getattr(importlib.import_module("mokata.engine." + sub), attr)
                self.assertIs(want, getattr(E, name))

    def test_a_name_that_is_not_exported_is_still_an_import_error(self):
        import mokata.engine as E
        self.assertFalse(hasattr(E, "check_ship_readiness"))
        with self.assertRaises(ImportError):
            exec("from mokata.engine import check_ship_readiness", {})
        self.assertIs(importlib.import_module("mokata.engine.ship"), E.ship,
                      "a submodule is still reachable as an attribute")


def _fixture(kind):
    """A repo with mokata (`repo`), or one whose session S1 is BOUND to run r1 (`bound`) — the
    hook-budget fixtures (`test_hb_hook_budget.TheHooksMeetTheirBudget`)."""
    t = tempfile.mkdtemp(prefix="mk-g3-")
    d = os.path.realpath(t)
    os.makedirs(os.path.join(d, "src"))
    subprocess.run(["git", "init", "-q", d], check=True, capture_output=True,
                   stdin=subprocess.DEVNULL, **hidden())
    with open(os.path.join(d, "src", "a.py"), "w", encoding="utf-8") as fh:
        fh.write("x = 1\n")
    init_repo(root=d, profile="standard", assume_yes=True, out=lambda *a, **k: None)
    if kind == "bound":
        from mokata import run_intent as RI
        from mokata.config import Surface
        from mokata.govern.resume import PipelineCheckpoint
        PipelineCheckpoint(Surface.load(d).state, "r1").ensure_registered()
        RI.bind_registered(d, "S1", "r1")
    return d


_PROBE = (
    "import io, json, sys\n"
    "out = sys.argv[1]\n"
    "from mokata.hook_prompt import user_prompt_submit_main\n"
    "sys.stdin = io.StringIO(sys.argv[2])\n"
    "rc = user_prompt_submit_main([])\n"
    "with open(out, 'w', encoding='utf-8') as fh:\n"
    "    json.dump({'rc': rc, 'modules': sorted(m for m in sys.modules\n"
    "               if m == 'mokata' or m.startswith('mokata.'))}, fh)\n")


def _prompt_hook_modules(d):
    """The mokata modules a FRESH interpreter holds after one prompt hook in `d` (the hook's own
    situation: a new process per turn; never this test process's polluted `sys.modules`)."""
    from _hermetic_git import scrub
    out = os.path.join(d, "modules.json")
    payload = json.dumps({"session_id": "S1", "cwd": d, "transcript_path": os.devnull,
                          "permission_mode": "default", "hook_event_name": "UserPromptSubmit",
                          "prompt": "fix the parser bug"})
    env = dict(scrub(os.environ), PYTHONPATH=_SRC, CLAUDE_PROJECT_DIR=d)
    p = subprocess.run([sys.executable, "-c", _PROBE, out, payload], cwd=d, env=_support.child_env(env),
                       capture_output=True, text=True, encoding="utf-8",
                       stdin=subprocess.DEVNULL, **hidden())
    if p.returncode != 0 or not os.path.exists(out):
        raise AssertionError("the prompt hook probe failed:\n" + p.stdout + p.stderr)
    with open(out, encoding="utf-8") as fh:
        got = json.load(fh)
    if got["rc"] != 0:
        raise AssertionError("the prompt hook exited %r" % got["rc"])
    return got["modules"]


class ThePromptHookLoadsOnlyWhatItUses(unittest.TestCase):

    def setUp(self):
        import shutil
        self.addCleanup(lambda: [shutil.rmtree(d, True) for d in getattr(self, "_dirs", [])])
        self._dirs = []

    def _modules(self, kind):
        d = _fixture(kind)
        self._dirs.append(d)
        return _prompt_hook_modules(d)

    def test_bound_loads_the_two_engine_modules_it_calls_and_none_of_the_heavy_ones(self):
        mods = self._modules("bound")
        for need in ("mokata.engine.live_evidence", "mokata.engine.spec_anchor"):
            self.assertIn(need, mods, "the bound hook did not load %s — its develop evidence "
                                      "never ran (a broken lazy import reads as 'loaded less')"
                          % need)
        self.assertEqual([], [m for m in HEAVY if m in mods],
                         "the bound prompt hook loaded engine modules it never calls")

    def test_unbound_loads_no_engine_module_and_exactly_the_pinned_set(self):
        mods = self._modules("repo")
        self.assertEqual([], [m for m in mods if m == "mokata.engine" or m.startswith("mokata.engine.")],
                         "the unbound prompt hook loaded the engine")
        extra = sorted(set(mods) - set(UNBOUND_MODULES))
        gone = sorted(set(UNBOUND_MODULES) - set(mods))
        self.assertEqual(([], []), (extra, gone),
                         "the unbound prompt hook's import set moved: +%r -%r — a new import on "
                         "the per-turn path costs every turn; name it here with its reason"
                         % (extra, gone))


if __name__ == "__main__":
    unittest.main()
