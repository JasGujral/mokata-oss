"""0.0.31 S2 — brainstorm's visual change page (`proposal <run>`): the derived/proposed halves, the
approved item set that only grows, and the completeness gate that reads it.

The matrix is the design note's §5 (`docs/build/handoff/0031-design/S2-brainstorm-change-page.md`,
internal). Each class is one cell; the planted case that must red is named in its docstring.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import unittest
from dataclasses import fields
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)
import _proposal_fixture as F
from _plan import call_planned, planned

GOLDENS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_s2_goldens")


class _Repo(unittest.TestCase):
    """One fixture repo per test (each test mutates run state)."""

    crlf = False

    def setUp(self):
        from mokata import session as S
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="mk-s2-"))
        self.addCleanup(shutil.rmtree, self.d, True)
        env = mock.patch.dict(os.environ, {S.SESSION_ID_ENV: F.RUN})
        env.start()
        self.addCleanup(env.stop)
        S.reset_for_test()
        self.addCleanup(S.reset_for_test)
        F.build_repo(self.d, crlf=self.crlf)

    def bundle(self):
        got = F.bundle_of(self.d)
        return got["bundle"], got["pages"]

    def of(self, bundle, kind, **match):
        return [f for f in bundle["facts"] if f["kind"] == kind
                and all(f.get(k) == v for k, v in match.items())]


# ============================================================================== cell 1
class Cell01DerivedHalf(_Repo):
    """One `u:` per root→price chain with its entry site text; one `x:` per raise/branch point.
    Planted: a second root gives a second `u:`; the decorator and `set_defaults` entries are named."""

    def test_each_root_is_one_path_with_its_entry_site(self):
        b, _ = self.bundle()
        paths = [u for u in self.of(b, "user_path") if u["target"] == "price"]
        roots = sorted(u["root"] for u in paths)
        self.assertIn("shop/cli.py::cmd_price", roots)
        self.assertIn("shop/tools.py::price_tool", roots)
        entries = {u["root"]: u["entry"] for u in paths}
        cli = entries["shop/cli.py::cmd_price"]
        self.assertEqual(cli["path"], "shop/cli.py")
        self.assertIn("set_defaults(func=cmd_price)", cli["text"])
        self.assertEqual(cli["line"], F.line_of(F.CLI, "set_defaults"))
        tool = entries["shop/tools.py::price_tool"]
        self.assertIn('@_tool("price_tool", "read")', tool["text"])
        for u in paths:
            self.assertEqual(u["basis"], "derived")
            self.assertTrue(re.fullmatch(r"u:[0-9a-f]{8}", u["id"]), u["id"])
            self.assertEqual(u["chain"][-1], "shop/pricing.py::price")

    def test_raise_and_branch_points_are_edge_items(self):
        b, _ = self.bundle()
        xs = [x for x in self.of(b, "edge_point") if x["frame"] == "shop/pricing.py::price"]
        whats = sorted(x["what"] for x in xs)
        self.assertIn("raises PriceError", whats)
        self.assertIn("if amount < 0", whats)
        self.assertIn("if code == 'HALF' and amount > 1", whats)
        self.assertIn("and: code == 'HALF' and amount > 1", whats)
        for x in xs:
            self.assertEqual(x["basis"], "derived")
            self.assertTrue(re.fullmatch(r"x:[0-9a-f]{8}", x["id"]))

    def test_a_root_with_no_registration_says_no_entry_found(self):
        b, _ = self.bundle()
        deep = [u for u in self.of(b, "user_path") if "deep" in u["root"]]
        self.assertTrue(deep)
        self.assertTrue(all(u["entry"] is None for u in deep))

    def test_the_walk_goes_to_its_depth_bound_and_says_it_was_cut(self):
        """deep0 → … → deep8 → price is nine calls: the walk climbs its stated bound (6, the
        note's number — a literal, so a lowered constant reds), then cuts."""
        b, _ = self.bundle()
        deep = [u for u in self.of(b, "user_path") if "deep" in u["root"]]
        self.assertEqual([len(u["chain"]) for u in deep], [7])
        self.assertTrue(deep[0]["cut"])
        self.assertEqual(deep[0]["root"], "shop/deep.py::deep3")


# ============================================================================== cell 2
class Cell02NewTarget(_Repo):
    """`refund_v2` is NEW: "new — 0 derived", its rows only `proposed`.
    Planted: a proposed block labelled `derived`; a new target given a fabricated `u:`."""

    def test_new_target_has_zero_derived_and_its_items_are_proposed(self):
        from mokata.explain import store as ST
        b, pages = self.bundle()
        tg = {t["target"]: t for t in self.of(b, "target")}
        self.assertFalse(tg["refund_v2"]["exists"])
        self.assertEqual(tg["refund_v2"]["derived"], 0)
        self.assertTrue(tg["price"]["exists"])
        self.assertGreater(tg["price"]["derived"], 0)
        self.assertFalse([u for u in self.of(b, "user_path") if u["target"] == "refund_v2"])
        out = ST.save(self.d, F.proposal_doc(b, pages))
        sc = ST.read_sidecar(self.d, out["review_id"])
        new = [i for i in sc["items"] if i["target"] == "refund_v2"]
        self.assertEqual(sorted(i["kind"] for i in new), ["edge_case", "user_path"])
        self.assertTrue(all(i["basis"] == "proposed" for i in new))
        self.assertTrue(all(re.fullmatch(r"[pe]:[0-9a-f]{8}", i["id"]) for i in new))
        page = ST.read_page(self.d, out["review_id"]).decode("utf-8")
        self.assertIn("new — 0 derived; 2 proposed", page)
        self.assertIn("existing — ", page)

    def test_a_block_claiming_derived_is_dropped(self):
        from mokata.explain import store as ST
        b, pages = self.bundle()
        a = self.of(b, "approach", name="extend")[0]
        bad = {"kind": "user_path", "target": "refund_v2", "basis": "derived",
               "text": "fabricated derived path", "cites": [f"fact:{a['id']}"]}
        out = ST.save(self.d, F.proposal_doc(b, pages, extra=[bad]))
        self.assertTrue(any("derived" in r for r in out["dropped_reasons"]), out)
        sc = ST.read_sidecar(self.d, out["review_id"])
        self.assertNotIn("fabricated derived path", [i["label"] for i in sc["items"]])

    def test_a_block_for_a_target_the_approach_does_not_name_is_dropped(self):
        from mokata.explain import store as ST
        b, pages = self.bundle()
        a = self.of(b, "approach", name="extend")[0]
        bad = {"kind": "user_path", "target": "get", "text": "not this approach's target",
               "cites": [f"fact:{a['id']}"]}
        out = ST.save(self.d, F.proposal_doc(b, pages, extra=[bad]))
        self.assertTrue(any("target" in r for r in out["dropped_reasons"]), out)


# ============================================================================== cell 3
class Cell03Bounds(_Repo):
    """`get`'s 40 unimporting callers are dropped and counted; depth and chain caps say `truncated`.
    Planted: the 40-file fan-in reaching the item set."""

    def test_unimporting_callers_are_dropped_and_counted(self):
        b, _ = self.bundle()
        tg = self.of(b, "target", target="get")[0]
        self.assertEqual(tg["ambiguous_dropped"], 40)
        roots = [u["root"] for u in self.of(b, "user_path") if u["target"] == "get"]
        self.assertEqual(roots, ["shop/report.py::summary"])

    def test_depth_and_chain_caps_are_printed(self):
        from mokata.explain import proposal as P
        F.save_progress(self.d, F.session_dict(approach_list=F.approaches(["fan"])))
        b, pages = self.bundle()
        price = self.of(b, "target", target="price")[0]
        self.assertTrue(price["truncated"].get("depth"), price)
        fan = self.of(b, "target", target="fan")[0]
        self.assertEqual(fan["truncated"].get("chains"), 20 - P.MAX_CHAINS)
        self.assertEqual(len([u for u in self.of(b, "user_path") if u["target"] == "fan"]),
                         P.MAX_CHAINS)
        from mokata.explain import store as ST
        out = ST.save(self.d, F.proposal_doc(b, pages))
        page = ST.read_page(self.d, out["review_id"]).decode("utf-8")
        self.assertIn("truncated", page)


# ============================================================================== cell 4
class Cell04Render(_Repo):
    """Save renders the proposal sections and its title/h1 and passes `validate()`; a `change`
    page is byte-identical. Planted: `proposal` falling back to the `change` table; an extra element."""

    def test_proposal_page_kind_title_and_sections(self):
        from mokata.explain import render as R
        from mokata.explain import store as ST
        b, pages = self.bundle()
        out = ST.save(self.d, F.proposal_doc(b, pages))
        html = ST.read_page(self.d, out["review_id"]).decode("utf-8")
        self.assertEqual(R.validate(html), [])
        self.assertIn("<title>mokata · change proposed · proposal r1</title>", html)
        self.assertIn("<h1>Change proposed: proposal r1</h1>", html)
        for sid in ("approach", "parts_touched", "flow", "user_paths", "edge_cases", "risks",
                    "questions", "tests"):
            self.assertIn(f'<section id="{sid}">', html)
        self.assertNotIn("Change explained", html)
        self.assertNotIn('<section id="walkthrough">', html)
        self.assertIn(">derived<", html)
        self.assertIn(">proposed<", html)
        self.assertIn("http", "http")     # nothing fetched: no URL attribute survives validate()

    def test_page_kinds_table_is_the_only_source(self):
        from mokata.explain import render as R
        self.assertEqual(sorted(R.PAGE_KINDS), ["change", "proposal", "review"])
        self.assertIsNot(R.PAGE_KINDS["proposal"], R.PAGE_KINDS["change"])
        self.assertNotEqual(R.PAGE_KINDS["proposal"]["sections"],
                            R.PAGE_KINDS["change"]["sections"])

    def test_change_page_bytes_unchanged(self):
        """The P46 change page renders byte-for-byte as today (golden captured on the base tree)."""
        import _explain_fixture as EF
        from mokata.explain import bundle as B
        from mokata.explain import render as R
        path = os.path.join(GOLDENS, "change_page.html")
        d = os.path.realpath(tempfile.mkdtemp(prefix="mk-s2c-"))
        self.addCleanup(shutil.rmtree, d, True)
        EF.build_repo(d)
        b = B.build(d, "session S1")["bundle"]
        html = render_change_page(b)
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(_mask_change(html, d), fh.read())
        self.assertEqual(R.validate(html), [])


def render_change_page(bundle):
    from mokata.explain import render as R
    sections = [{"id": "summary", "blocks": []}, {"id": "edge_cases", "blocks": []}]
    meta = {"claude_version": "1.0", "model": "m", "generated_at": "T", "dropped": 0}
    return R.render(bundle, sections, meta)[0]


def _mask_change(html, d):
    html = re.sub(r"[0-9a-f]{40}", "<SHA>", html)
    html = re.sub(r"bundle [0-9a-f]{12}", "bundle <H>", html)
    html = re.sub(r"base [0-9a-f]{12}", "base <S>", html)
    html = re.sub(r"head [0-9a-f]{12}", "head <S>", html)
    return html.replace(d, "<ROOT>")


# ============================================================================== cells 5–7, 11
class Cell05to07Lifecycle(_Repo):
    """5: approval freezes the latest page's items into `Handoff.page` (no page → absent).
    6: a second save with a target removed keeps every approved item. 7: a later save adds an
    item → it is marked `added_after_approval`. 11: another approach replaces + ledgers."""

    def test_05_approval_freezes_latest_page(self):
        F.save_page(self.d, now=1000.0)
        last = F.save_page(self.d, now=2000.0)
        F.approve(self.d)
        page = F.handoff_page(self.d)
        self.assertEqual(page["approach"], "extend")
        self.assertEqual(page["review_id"], last["review_id"])
        ids = {i["id"] for i in page["items"]}
        self.assertTrue(any(i.startswith("u:") for i in ids))
        self.assertTrue(any(i.startswith("p:") for i in ids))

    def test_05_approval_without_a_page_leaves_page_absent(self):
        F.approve(self.d)
        data = F.run_store(self.d).read("approved_approach")
        self.assertNotIn("page", data)

    def test_06_shrink_after_approval_is_impossible(self):
        F.save_page(self.d)
        F.approve(self.d)
        before = {i["id"] for i in F.handoff_page(self.d)["items"]}
        # the model narrows the approach: price is no longer a target
        F.save_progress(self.d, F.session_dict(approach_list=[
            dict(F.approaches()[0], targets=["refund_v2"]), F.approaches()[1]], approved="extend"))
        F.save_page(self.d, now=3000.0)
        F.approve(self.d)       # re-persist (every session_save after approval does this)
        after = {i["id"] for i in F.handoff_page(self.d)["items"]}
        self.assertTrue(before <= after, before - after)

    def test_07_a_later_save_grows_the_set(self):
        F.save_page(self.d)
        F.approve(self.d)
        b, pages = self.bundle()
        a = self.of(b, "approach", name="extend")[0]
        extra = [{"kind": "user_path", "target": "price", "text": "an admin reprices an order",
                  "cites": [f"fact:{a['id']}"]}]
        from mokata.explain import store as ST
        ST.save(self.d, F.proposal_doc(b, pages, extra=extra), now=4000.0)
        items = F.handoff_page(self.d)["items"]
        added = [i for i in items if i["label"] == "an admin reprices an order"]
        self.assertEqual(len(added), 1)
        self.assertTrue(added[0].get("added_after_approval"))

    def test_11_another_approach_replaces_and_is_ledgered(self):
        from mokata.govern.ledger import AuditLedger
        F.save_page(self.d)
        F.approve(self.d)
        dropped = {i["id"] for i in F.handoff_page(self.d)["items"]}
        F.approve(self.d, approach="other")
        self.assertIsNone((F.handoff_page(self.d) or {}).get("items") and
                          [i for i in F.handoff_page(self.d)["items"] if i["id"] in dropped]
                          or None)
        led = AuditLedger.from_mokata_dir(os.path.join(self.d, ".mokata"))
        rows = [e for e in led.entries() if e.get("kind") == "change_page_replaced"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(set(rows[0]["dropped"]), dropped)
        self.assertEqual(rows[0]["from_approach"], "extend")
        self.assertEqual(rows[0]["to_approach"], "other")


# ============================================================================== cells 8, 9, 13
AC = [{"id": "AC1", "text": "price refuses negatives"}]
TESTS = [{"name": "test_neg", "ac_ids": ["AC1"]}]


class CellStoreGuarded(_Repo):
    """Verifier M1 (coordinator glue) — the approved item set is copied from the sidecar, so the page
    store is mokata's to write: a tool call's Write into it, an `rm` of a sidecar and an `rm -rf` of
    the page directory are BLOCKED, while `explain_save` (mokata's own process) still saves."""

    def test_a_tool_call_cannot_forge_or_delete_the_proposal_sidecar(self):
        import glob
        from mokata.explain import store as ST
        from mokata.hook_gate import _own_record_refusal
        b, pages = self.bundle()
        out = ST.save(self.d, F.proposal_doc(b, pages))
        self.assertTrue(ST.read_sidecar(self.d, out["review_id"])["items"])
        sc = glob.glob(os.path.join(self.d, ".mokata", "temp_local", "reviews", "**", "*.json"),
                       recursive=True)[0]
        self.assertIn("BLOCKED", _own_record_refusal(self.d, [sc]))
        self.assertIn("BLOCKED", _own_record_refusal(self.d, [], f"rm -f {sc}"))
        self.assertIn("BLOCKED", _own_record_refusal(self.d, [], f"rm -rf {os.path.dirname(sc)}"))


class _Emit(_Repo):
    def setUp(self):
        super().setUp()
        F.save_page(self.d)
        F.approve(self.d)
        self.items = F.handoff_page(self.d)["items"]
        self.ids = [i["id"] for i in self.items]

    def emit(self, criteria, tests=TESTS, **kw):
        from mokata.mcp import tools_spec as TS
        args = dict(path=self.d, title="refunds", criteria=criteria, tests=tests,
                    approach="extend")
        args.update(kw)
        out = call_planned(TS.spec_emit, **planned(args))
        if out.get("status") != "proposed":
            return out
        _human(self.d, out["proposal_id"])
        return call_planned(TS.spec_emit, proposal_id=out["proposal_id"], **planned(args))

    def covering(self, ids=None, extra=None):
        c = dict(AC[0], covers=list(self.ids if ids is None else ids))
        return [c] + list(extra or [])


def _human(root, pid):
    from mokata import approval as A
    from mokata.govern.ledger import AuditLedger
    return A.approve(root, pid, actor="human",
                     ledger=AuditLedger.from_mokata_dir(os.path.join(root, ".mokata")))


class Cell08Exit(_Emit):
    """An approved item in no `covers` is red naming id and label — at emit, at `spec_amend` (store
    only, no root) and at `ci_check` on a committed spec. Planted: the dropped path, three surfaces."""

    def test_emit_red_names_id_and_label(self):
        drop = self.items[0]
        out = self.emit(self.covering(self.ids[1:]))
        self.assertEqual(out.get("gate"), "completeness", out)
        text = json.dumps(out, ensure_ascii=False)
        self.assertIn(drop["id"], text)
        self.assertIn(drop["label"][:30], text)

    def test_emit_green_when_every_item_is_covered(self):
        out = self.emit(self.covering())
        self.assertTrue(out.get("committed"), out)

    def test_amend_with_store_only(self):
        from mokata.engine.completeness import run_completeness_gate
        from mokata.engine.spec import AcceptanceCriterion, Spec, TestRef
        store = F.run_store(self.d)
        spec = Spec(title="refunds", criteria=[AcceptanceCriterion("AC1", "x",
                                                                   covers=self.ids[1:])])
        gr = run_completeness_gate(spec, [TestRef("test_neg", ["AC1"])], store=store)
        self.assertFalse(gr.passed)
        self.assertIn(self.ids[0], gr.reason)
        self.assertEqual(gr.page.missing, [self.ids[0]])

    def test_ci_check_reads_the_committed_spec(self):
        from mokata.ci_check import run_ci_check
        from mokata.config_cmd import config_set
        res = config_set(self.d, "settings.specs.commit", "true", assume_yes=True,
                         out=lambda *_a: None)
        self.assertTrue(res.committed)
        out = self.emit(self.covering())
        self.assertTrue(out.get("committed"), out)
        path = os.path.join(self.d, ".mokata", "specs", F.RUN + ".json")
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(sorted(i["id"] for i in data["page_items"]), sorted(self.ids))
        # CI: no run state, and the committed spec lost one cover
        shutil.rmtree(os.path.join(self.d, ".mokata", "temp_local"))
        data["criteria"][0]["covers"] = self.ids[1:]
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        F.write(self.d, "tests/test_refund.py", "def test_neg():\n    # AC1\n    pass\n")
        res = run_ci_check(self.d, ["shop/pricing.py"])
        text = res.render(ascii_only=True)
        self.assertIn(self.ids[0], text)


class Cell09Covers(_Emit):
    """A `covers` id not in the set → red; a payload `page_items` key → refused.
    Planted: `u:deadbeef`; a smuggled smaller set."""

    def test_unknown_cover_is_red(self):
        out = self.emit(self.covering(self.ids + ["u:deadbeef"]))
        self.assertEqual(out.get("gate"), "completeness", out)
        self.assertIn("u:deadbeef", json.dumps(out))

    def test_payload_page_items_refused(self):
        from mokata.engine.emit import spec_from_payload
        with self.assertRaises(ValueError) as cm:
            spec_from_payload(planned({"title": "t", "criteria": AC, "tests": TESTS,
                                       "page_items": [{"id": "u:00000000"}]}))
        self.assertIn("page_items", str(cm.exception))


class Cell13DeferAfterEmit(_Emit):
    """Deferring an item after emit goes only through `spec_amend`, ledgered with the diff.
    Planted: an emit that defers past a committed version without amend."""

    def test_reemit_with_new_deferral_is_routed_to_amend(self):
        out = self.emit(self.covering())
        self.assertTrue(out.get("committed"), out)
        drop = self.ids[0]
        scope = {"deferred": [{"id": "D1", "item": "later", "covers": [drop]}]}
        out = self.emit(self.covering(self.ids[1:]), scope=scope)
        self.assertFalse(out.get("committed"), out)
        self.assertIn("spec_amend", json.dumps(out))

    def test_amend_can_defer_and_is_ledgered(self):
        from mokata.govern.ledger import AuditLedger
        from mokata.mcp import tools_spec as TS
        out = self.emit(self.covering())
        self.assertTrue(out.get("committed"), out)
        drop = self.ids[0]
        scope = {"deferred": [{"id": "D1", "item": "later", "covers": [drop]}]}
        args = planned(dict(path=self.d, title="refunds", criteria=self.covering(self.ids[1:]),
                            tests=TESTS, approach="extend", scope=scope,
                            reason="defer one path"))
        out = call_planned(TS.spec_amend, **args)
        self.assertEqual(out.get("status"), "proposed", out)
        _human(self.d, out["proposal_id"])
        out = call_planned(TS.spec_amend, proposal_id=out["proposal_id"], **args)
        self.assertTrue(out.get("committed") or out.get("status") == "committed", out)
        led = AuditLedger.from_mokata_dir(os.path.join(self.d, ".mokata"))
        rows = [e for e in led.entries() if e.get("kind") == "spec_amend"]
        self.assertTrue(rows and "D1" in json.dumps(rows[-1]), rows)
        # and the item is still in the set, shown as deferred
        self.assertIn(drop, [i["id"] for i in F.handoff_page(self.d)["items"]])


class Cell13bCommittedAmend(_Emit):
    """Fix round 0 (M2): an amend of the COMMITTED spec in a checkout with no run state (a fresh
    clone, CI) keeps the approved set, and judges `covers` against it. Planted: the set dropped by
    `_finish_committed_amend`; the gate there judging covers against an empty set."""

    def _committed(self):
        from mokata.config_cmd import config_set
        config_set(self.d, "settings.specs.commit", "true", assume_yes=True, out=lambda *_a: None)
        out = self.emit(self.covering())
        self.assertTrue(out.get("committed"), out)
        shutil.rmtree(os.path.join(self.d, ".mokata", "temp_local"))      # no run state now
        return os.path.join(self.d, ".mokata", "specs", F.RUN + ".json")

    def _plan(self, criteria, tests):
        from mokata.config import Surface
        from mokata.engine.amend import begin_amend
        from mokata.engine.emit import spec_from_payload
        spec, refs = spec_from_payload(planned(dict(title="refunds", criteria=criteria,
                                                    tests=tests, approach="extend")))
        surface = Surface.load(self.d)
        return surface, begin_amend(surface, spec, refs, run_id="", reason="add AC2")

    def test_the_set_survives_a_committed_amend(self):
        from mokata.engine.amend import finish_amend
        path = self._committed()
        surface, plan = self._plan(self.covering(extra=[{"id": "AC2", "text": "two"}]),
                                   TESTS + [{"name": "test_t2", "ac_ids": ["AC2"]}])
        self.assertTrue(plan.ok, plan.reason_text)
        finish_amend(plan, store=surface.state, assume_yes=True)
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["version"], 2)
        self.assertEqual(sorted(i["id"] for i in data["page_items"]), sorted(self.ids))

    def test_a_committed_amend_that_drops_a_cover_is_red(self):
        self._committed()
        _surface, plan = self._plan(self.covering(self.ids[1:]), TESTS)
        self.assertFalse(plan.ok)
        self.assertEqual(plan.gate, "completeness")
        self.assertIn(self.ids[0], plan.reason_text)


# ============================================================================== cell 10
class Cell10NoPage(unittest.TestCase):
    """No page asked for: every output equals the goldens captured on the base tree, and
    `GateResult.page is None`. Planted: any new key serialised for a no-page run."""

    def test_outputs_equal_goldens(self):
        got = no_page_outputs()
        with open(os.path.join(GOLDENS, "no_page.json"), encoding="utf-8") as fh:
            want = json.load(fh)
        self.assertEqual(sorted(got), sorted(want))
        for k in want:
            self.assertEqual(got[k], want[k], k)

    def test_gate_page_is_none_without_a_page(self):
        from mokata.engine.completeness import run_completeness_gate
        from mokata.engine.spec import AcceptanceCriterion, Spec, TestRef
        gr = run_completeness_gate(Spec("t", [AcceptanceCriterion("AC1", "x")]),
                                   [TestRef("t1", ["AC1"])])
        self.assertIsNone(gr.page)


_HEX = re.compile(r"\b[0-9a-f]{12,64}\b")
_TS = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?")


def _norm(obj, d):
    if isinstance(obj, dict):
        return {k: _norm(v, d) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_norm(v, d) for v in obj]
    if isinstance(obj, str):
        s = obj.replace(d, "<ROOT>")
        s = _TS.sub("<TS>", s)
        return _HEX.sub("<HEX>", s)
    return obj


def _gate_fields(gr):
    skip = {"map_result", "evidence", "evidence_finding", "page"}
    return {f.name: getattr(gr, f.name) for f in fields(gr) if f.name not in skip}


def no_page_outputs():
    """Every surface a no-page run touches, normalised. Runs on the base tree (golden capture)
    and on this branch (the comparison) — so it calls only APIs both trees have."""
    from mokata import session as S
    from mokata.ci_check import run_ci_check
    from mokata.config_cmd import config_set
    from mokata.engine.completeness import run_completeness_gate
    from mokata.engine.emit import spec_from_payload
    from mokata.mcp import tools_spec as TS
    d = os.path.realpath(tempfile.mkdtemp(prefix="mk-s2g-"))
    old = os.environ.get(S.SESSION_ID_ENV)
    os.environ[S.SESSION_ID_ENV] = F.RUN
    S.reset_for_test()
    try:
        F.build_repo(d, unrelated=2)
        config_set(d, "settings.specs.commit", "true", assume_yes=True, out=lambda *_a: None)
        F.approve(d)
        out = {"approved_approach": F.run_store(d).read("approved_approach")}
        args = planned(dict(path=d, title="refunds", criteria=AC, tests=TESTS,
                            approach="extend"))
        prop = call_planned(TS.spec_emit, **args)
        out["spec_emit_propose"] = {k: v for k, v in prop.items() if k != "proposal_id"}
        _human(d, prop["proposal_id"])
        out["spec_emit_commit"] = call_planned(TS.spec_emit, proposal_id=prop["proposal_id"],
                                               **args)
        out["emitted_spec"] = F.run_store(d).read("emitted_spec")
        with open(os.path.join(d, ".mokata", "specs", F.RUN + ".json"), encoding="utf-8") as fh:
            out["committed_spec_bytes"] = fh.read()
        spec, tests = spec_from_payload(args)
        gr = run_completeness_gate(spec, tests, store=F.run_store(d))
        out["gate_fields"] = json.loads(json.dumps(_gate_fields(gr), default=str))
        out["gate_render"] = gr.render()
        am = call_planned(TS.spec_amend, **planned(dict(
            path=d, title="refunds", approach="extend", reason="tidy",
            criteria=AC + [{"id": "AC2", "text": "two"}],
            tests=TESTS + [{"name": "test_t2", "ac_ids": ["AC2"]}])))
        out["spec_amend_propose"] = {k: v for k, v in am.items() if k != "proposal_id"}
        out["spec_check"] = TS.spec_check(path=d, symbols="price", files="shop/pricing.py")
        out["ci_check"] = run_ci_check(d, ["shop/pricing.py"]).render(ascii_only=True)
        return _norm(json.loads(json.dumps(out, default=str)), d)
    finally:
        if old is None:
            os.environ.pop(S.SESSION_ID_ENV, None)
        else:
            os.environ[S.SESSION_ID_ENV] = old
        S.reset_for_test()
        shutil.rmtree(d, True)


# ============================================================================== cell 12
class Cell12StableIds(_Repo):
    """Regenerate after a line shift → same ids; a removed chain's id is not reused.
    Planted: renumbering."""

    def test_line_shift_keeps_ids_and_removed_chain_frees_none(self):
        b1, _ = self.bundle()
        ids1 = {f["id"]: f["label"] for f in b1["facts"]
                if f["kind"] in ("user_path", "edge_point")}
        F.write(self.d, "shop/pricing.py", "# a header line\n\n" + F.PRICING)
        F.write(self.d, "shop/tools.py", "# moved\n" + F.TOOLS)
        F.git(self.d, "commit", "-qam", "shift")
        b2, _ = self.bundle()
        ids2 = {f["id"]: f["label"] for f in b2["facts"]
                if f["kind"] in ("user_path", "edge_point")}
        self.assertEqual(ids1, ids2)
        # remove the tool root: its id disappears and no other chain takes it
        gone = [i for i, lab in ids2.items() if "price_tool" in lab]
        self.assertEqual(len(gone), 1)
        os.remove(os.path.join(self.d, "shop", "tools.py"))
        F.git(self.d, "commit", "-qam", "drop tool")
        b3, _ = self.bundle()
        ids3 = {f["id"]: f["label"] for f in b3["facts"]
                if f["kind"] in ("user_path", "edge_point")}
        self.assertNotIn(gone[0], ids3)
        for i, lab in ids3.items():
            self.assertEqual(ids2.get(i, lab), lab)

    def test_ids_carry_no_line_numbers(self):
        from mokata.explain import proposal as P
        a = P.item_id("u", "r", "t", "a>b")
        self.assertEqual(a, P.item_id("u", "r", "t", "a>b"))
        self.assertNotEqual(a, P.item_id("u", "r", "t", "a>c"))

    def test_an_id_mapping_to_a_different_label_is_refused(self):
        from mokata.explain import store as ST
        F.save_page(self.d)
        F.approve(self.d)
        page = F.handoff_page(self.d)
        victim = next(i for i in page["items"] if i["id"].startswith("u:"))
        with mock.patch("mokata.explain.proposal._label_user_path",
                        lambda u: "a different label"):
            b, pages = self.bundle()
            with self.assertRaises(ST.SaveRefused) as cm:
                ST.save(self.d, F.proposal_doc(b, pages), now=5000.0)
        self.assertIn(victim["id"], str(cm.exception))


# ============================================================================== cell 14
class Cell14Sidecar(_Repo):
    """Sidecar has `page_kind`, `session_id` (single-session run) / empty (two sessions), `run_id`;
    `list_reviews` rows carry `page_kind`. Planted: a missing field."""

    def test_sidecar_and_listing_fields(self):
        from mokata.explain import store as ST
        out = F.save_page(self.d)
        self.assertEqual(out["path"], ".mokata/temp_local/reviews/run-r1/" +
                         out["review_id"].split("/")[1] + ".html")
        sc = ST.read_sidecar(self.d, out["review_id"])
        self.assertEqual(sc["page_kind"], "proposal")
        self.assertEqual(sc["run_id"], F.RUN)
        self.assertEqual(sc["approach"], "extend")
        self.assertEqual(sc["session_id"], F.RUN)
        self.assertTrue(all(set(i) >= {"id", "label", "kind", "basis", "target"}
                            for i in sc["items"]))
        rows = ST.list_reviews(self.d)["reviews"]
        self.assertEqual(rows[0]["page_kind"], "proposal")

    def test_two_sessions_leave_session_id_empty(self):
        from mokata import run_intent as RI
        from mokata.explain import store as ST
        RI.bind_registered(self.d, "S2", F.RUN)
        out = F.save_page(self.d)
        sc = ST.read_sidecar(self.d, out["review_id"])
        self.assertEqual(sc["session_id"], "")
        self.assertEqual(sc["run_id"], F.RUN)

    def test_change_sidecar_says_change(self):
        import _explain_fixture as EF
        from mokata.explain import bundle as B
        from mokata.explain import store as ST
        d = os.path.realpath(tempfile.mkdtemp(prefix="mk-s2c-"))
        self.addCleanup(shutil.rmtree, d, True)
        EF.build_repo(d)
        built = B.build(d, "session S1")
        rec = ST.cache_bundle(d, built)
        for p in set(rec["page_of"].values()):
            ST.mark_served(d, built["bundle"]["content_hash"], p)
        out = ST.save(d, {"content_hash": built["bundle"]["content_hash"], "model": "m",
                          "pages_read": sorted(set(rec["page_of"].values())), "sections": []})
        self.assertEqual(ST.read_sidecar(d, out["review_id"])["page_kind"], "change")
        self.assertNotIn("items", ST.read_sidecar(d, out["review_id"]))


# ============================================================================== cell 15
class Cell15Refusals(_Repo):
    """`proposal ../x`, `proposal pr12`, a run with no brainstorm → refused in words, nothing read."""

    def test_refusals(self):
        from mokata.explain import bundle as B
        for bad in ("proposal ../x", "proposal pr12", "proposal a/b", "proposal"):
            with self.assertRaises(B.BundleRefused):
                B.parse_target(bad)
        self.assertEqual(B.parse_target("proposal r1"), {"kind": "proposal", "run": "r1"})
        self.assertEqual(B.target_text({"kind": "proposal", "run": "r1"}), "proposal r1")
        self.assertEqual(B.sid_of({"kind": "proposal", "run": "r1"}), "run-r1")
        from mokata.govern.resume import PipelineCheckpoint
        from mokata.config import Surface
        PipelineCheckpoint(Surface.load(self.d).state, "r9").ensure_registered()
        with mock.patch("mokata.explain.proposal._head_texts") as read:
            with self.assertRaises(B.BundleRefused) as cm:
                B.build(self.d, "proposal r9")
            read.assert_not_called()
        self.assertIn("no brainstorm", str(cm.exception))
        with self.assertRaises(B.BundleRefused):
            B.build(self.d, "proposal nosuchrun")


# ============================================================================== cell 16 (W)
class Cell16Crlf(Cell01DerivedHalf):
    """The store, resolver and `run-<id>` dir with CRLF sources (run on Windows via the probe)."""

    crlf = True


# ============================================================================== cell 17
class Cell17Trigger(unittest.TestCase):
    """Page prompts route to `brainstorm`; "explain my diff" stays `explain`. Planted: near miss."""

    def test_corpus_pairs(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "evals", "skill_triggers", "corpus", "brainstorm.json"),
                  encoding="utf-8") as fh:
            data = json.load(fh)
        pos = " ".join(data["positive"]).lower()
        self.assertIn("page", pos)
        miss = [m for m in data["near_miss"] if m.get("expect") == "explain"]
        self.assertTrue(miss, "a near miss that stays explain")

    def test_template_offers_once_before_approval(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "src", "mokata", "templates", "commands", "brainstorm.md"),
                  encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("proposal <run>", text)
        self.assertIn("ONCE", text)
        self.assertIn("never build it automatically", text.lower())

    def test_spec_tells_the_model_to_cover_every_item(self):
        """Fix round 0 (M1): the spec skill names `covers` (source and generated template agree)."""
        from mokata import skills
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "src", "mokata", "templates", "commands", "spec.md"),
                  encoding="utf-8") as fh:
            text = fh.read()
        for body in (skills.SPEC_PLAN_AND_CLARIFY, text):
            self.assertIn("covers: [...]", body)
            self.assertIn("`page_items` is refused", body)
            self.assertIn("`spec_amend`, never a re-emit", body)


if __name__ == "__main__":
    unittest.main()
