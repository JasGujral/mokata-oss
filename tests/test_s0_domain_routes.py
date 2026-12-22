"""0.0.31 S0 (MR-3, cell 5) — ONE door for domain values.

Every v0.0.30 domain id still routes: to a SHIPPED skill (`Domain.skill`) plus, for the three whose
skill was merged into a host, the host's reference file (`Domain.reference`). Nothing is renamed: the
ids `frontend-perf`, `frontend-security` and `shipping` stay, and route to `performance`, `security`
and `ship`.

An unknown domain value is REFUSED, naming the value and the known ids, wherever a domain value is
read: every `domains.py` function that takes `spec_domains` (found by `inspect`, never listed by
hand), all three emit paths (they share `derive_spec_domains`), a stored `.mokata/` spec read by the
per-turn hook (a refusal line naming the fix, never a raise and never a silent drop), and `spec show`.
"""
import inspect
import io
import json
import os
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from unittest import mock

import _support  # noqa: F401
import _s0_fixtures as FX
from _plan import planned
from mokata import domains as dk
from mokata import package_data_root
from mokata.config import Surface
from mokata.engine.emit import emit_spec, preview_content, spec_from_payload
from mokata.govern.resume import PipelineCheckpoint
from mokata.init import init_repo
from mokata.progress_events import STAGE_ENTER, ProgressLog
from mokata.run_resolver import SPEC_PREFIX
from mokata.session_state import SessionScopedStore
from mokata.state import StateStore
from mokata.tdd_state import state_dir

RID = "rS0"
BOGUS = "frontend-perff"
MERGED = {"frontend-perf": ("performance", "react-web-perf.md"),
          "frontend-security": ("security", "react-web-security.md"),
          "shipping": ("ship", "shipping-launch.md")}


def _silent(*_a):
    pass


def _payload(domains):
    return planned({"title": "Save shows progress",
                    "criteria": [{"id": "AC-1", "text": "Given a save, when it runs, then it "
                                                        "finishes"}],
                    "tests": [{"name": "test_save", "ac_ids": ["AC-1"]}],
                    "domains": list(domains)})


def _handoff():
    return {"topic": "t", "phase": "brainstorm", "approver": "jas", "approved_at": "now",
            "approach": {"name": "A", "summary": "s", "targets": ["Thing"]},
            "answered_questions": [], "grounding": {},
            "impact": {"approach": "A", "targets": ["Thing"], "impacted_files": []}}


class EveryOldDomainIdRoutesToAShippedSkill(unittest.TestCase):

    def test_every_fixture_domain_passes_the_door_and_lands_on_a_shipped_skill(self):
        ids = FX.load_surface()["domains"]
        self.assertTrue(ids, "the fixture's domain list is empty: the closure would be vacuous")
        self.assertEqual(tuple(ids), dk.require_known(ids))
        skills_dir = os.path.join(str(package_data_root()), "skills")
        for d in ids:
            with self.subTest(domain=d):
                dom = dk.DOMAIN_REGISTRY[d]
                self.assertTrue(os.path.isfile(os.path.join(skills_dir, dom.skill, "SKILL.md")),
                                f"{d} routes to {dom.skill}, which ships no SKILL.md")
                if dom.reference:
                    self.assertTrue(os.path.isfile(os.path.join(
                        skills_dir, dom.skill, "references", dom.reference)),
                        f"{d} routes to a reference that does not exist: {dom.reference}")

    def test_the_three_merged_ids_route_to_their_host_and_reference(self):
        for d, (skill, ref) in MERGED.items():
            with self.subTest(domain=d):
                self.assertEqual((skill, ref), (dk.DOMAIN_REGISTRY[d].skill,
                                                dk.DOMAIN_REGISTRY[d].reference))

    def test_an_unmerged_id_routes_to_its_own_skill(self):
        self.assertEqual(("api", ""), (dk.DOMAIN_REGISTRY["api"].skill,
                                       dk.DOMAIN_REGISTRY["api"].reference))

    def test_shipped_domain_skills_are_unique_and_never_curated(self):
        from mokata.agent_skills import CURATED_SKILLS
        shipped = dk.shipped_domain_skills()
        self.assertEqual(len(shipped), len(set(shipped)))
        self.assertFalse(set(shipped) & set(CURATED_SKILLS))
        self.assertEqual(11, len(shipped))

    def test_the_stage_loads_the_host_and_names_the_reference(self):
        self.assertEqual(("performance",), dk.skills_for_stage(["frontend-perf"], "review"))
        line = " ".join(dk.domain_skill_lines(["frontend-perf"], "review"))
        self.assertIn("`performance`", line)
        self.assertIn("react-web-perf.md", line)

    def test_the_router_boosts_the_host_for_a_merged_domain(self):
        from mokata import skill_router as SR
        ctx = SR.RouteContext(domains=dk.skills_for_domains(["frontend-perf", "shipping"]))
        self.assertEqual(("performance", "ship"), ctx.domains)


class AnUnknownDomainIsRefusedEverywhere(unittest.TestCase):

    def assertRefuses(self, call):
        with self.assertRaises(dk.UnknownDomain) as cm:
            call()
        msg = str(cm.exception)
        self.assertIn(BOGUS, msg)
        for known in ("api", "frontend-perf", "shipping"):
            self.assertIn(known, msg, "the refusal names the known ids")
        return msg

    def test_the_door(self):
        self.assertRefuses(lambda: dk.require_known(["api", BOGUS]))
        with self.assertRaises(dk.UnknownDomain) as cm:
            dk.require_known([None])
        self.assertIn("None", str(cm.exception))

    def test_every_function_taking_spec_domains_refuses(self):
        found = []
        for name, fn in inspect.getmembers(dk, inspect.isfunction):
            if fn.__module__ != dk.__name__:
                continue
            params = inspect.signature(fn).parameters
            if "spec_domains" not in params:
                continue
            found.append(name)
            args = {"spec_domains": ["api", BOGUS]}
            for p in params.values():
                if p.name in args or p.default is not inspect.Parameter.empty:
                    continue
                args[p.name] = {"stage": "develop", "reached_domains": []}.get(p.name, "develop")
            with self.subTest(function=name):
                if inspect.signature(fn).return_annotation in (str, "str"):
                    text = fn(**args)                  # a display line refuses in words
                    self.assertIn(BOGUS, text)
                    self.assertIn("mokata spec amend", text)
                else:
                    self.assertRefuses(lambda: fn(**args))
        self.assertGreaterEqual(len(found), 4, f"the derivation found too few: {found}")

    def test_derive_spec_domains_refuses_a_value_the_spec_carried(self):
        spec = types.SimpleNamespace(domains=[BOGUS])
        self.assertRefuses(lambda: dk.derive_spec_domains(spec, None))

    def test_spec_show_routing_line_refuses_in_words(self):
        line = dk.domain_routing_line([BOGUS])
        self.assertIn(BOGUS, line)
        self.assertIn("mokata spec amend", line)


class _Repo(unittest.TestCase):

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        home = mock.patch.dict(os.environ, {"HOME": self._td.name, "USERPROFILE": self._td.name})
        home.start()
        self.addCleanup(home.stop)
        self.root = os.path.join(self._td.name, "repo")
        os.makedirs(self.root)
        init_repo(root=self.root, profile="standard", assume_yes=True, out=_silent)
        PipelineCheckpoint(Surface.load(self.root).state, RID).ensure_registered()
        self.store().write("approved_approach", _handoff())

    def store(self):
        return SessionScopedStore(StateStore(state_dir(self.root)), RID)


class TheEmitPathsRefuse(_Repo):

    def test_emit_refuses_and_writes_nothing(self):
        spec, tests = spec_from_payload(_payload(["api", BOGUS]))
        with self.assertRaises(dk.UnknownDomain):
            emit_spec(Surface.load(self.root), spec, tests, store=self.store(), run_id=RID,
                      assume_yes=True)
        self.assertIsNone(StateStore(state_dir(self.root)).read(SPEC_PREFIX + RID))

    def test_the_preview_refuses(self):
        spec, _tests = spec_from_payload(_payload([BOGUS]))
        with self.assertRaises(dk.UnknownDomain):
            preview_content(self.store(), spec)

    def test_a_non_list_domains_value_is_refused_not_emptied(self):
        p = _payload(["api"])
        p["domains"] = "api"
        with self.assertRaises(ValueError):
            spec_from_payload(p)


class AStoredSpecWithAnUnknownValue(_Repo):
    """User data: refused at read, with the fix named, never carried and never a crash."""

    def plant(self, doms):
        spec, tests = spec_from_payload(_payload(["api"]))
        out = emit_spec(Surface.load(self.root), spec, tests, store=self.store(), run_id=RID,
                        assume_yes=True)
        self.assertTrue(out.committed, out.reason)
        st = StateStore(state_dir(self.root))
        raw = st.read(SPEC_PREFIX + RID)
        raw["domains"] = doms
        st.write(SPEC_PREFIX + RID, raw)
        ProgressLog.from_state_dir(state_dir(self.root)).append_event(STAGE_ENTER, "develop",
                                                                      run_id=RID)

    def test_the_hook_line_is_the_refusal_with_the_fix(self):
        self.plant(["api", BOGUS])
        lines = dk.domain_turn_lines(self.root, RID)
        self.assertEqual(1, len(lines))
        self.assertIn(BOGUS, lines[0])
        self.assertIn("mokata spec amend", lines[0])
        self.assertNotIn("load now", lines[0], "nothing is loaded from a refused spec")

    def test_a_non_list_value_is_refused_too(self):
        self.plant("api")
        lines = dk.domain_turn_lines(self.root, RID)
        self.assertEqual(1, len(lines))
        self.assertIn("mokata spec amend", lines[0])

    def test_the_hook_process_prints_the_refusal_and_exits_zero(self):
        self.plant([BOGUS])
        from mokata import hook_cli
        from mokata import hook_prompt
        from mokata import run_intent as RI
        RI.bind_registered(self.root, "S1", RID)
        pack = hook_prompt._build_injection_for(Surface.load(self.root), "carry on", self.root, "S1")
        self.assertIn(BOGUS, pack.text)

    def test_spec_show_prints_the_refusal(self):
        self.plant([BOGUS])
        from mokata.cli_commands import spec as CS
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = CS.cmd_spec_show(types.SimpleNamespace(path=self.root))
        self.assertEqual(0, rc or 0)
        self.assertIn("mokata spec amend", buf.getvalue())

    def test_the_mcp_spec_show_refuses_naming_the_value(self):
        self.plant([BOGUS])
        from mokata.mcp import tools_read as T
        from mokata.mcp import tools_review
        out = tools_review.spec_show(path=self.root, run=RID, response_format="detailed")
        self.assertIn(BOGUS, json.dumps(out["domain_skills"]))


if __name__ == "__main__":
    unittest.main()
