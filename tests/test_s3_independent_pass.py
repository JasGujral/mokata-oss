"""0.0.31 S3 — the independent whole-code review pass (`docs/build/handoff/0031-design/S3-…` §5).

Business rules — what must be true for the user:
  * `review`'s third pass reads a PACK mokata builds from the whole code: the explainer bundle of
    target `run <run>`, which now carries `sib:` facts (a peer still on the old way).
  * Its findings go through the one grounding door: a review page's every kept finding / edge case
    / risk is graded High, Med or Low; ungraded or diff-only claims are dropped and recorded.
  * High and Med fail the run's review verdict: the page's kept High + Med is a FLOOR on the
    verdict's Blocking count.
  * Independence is a RECORDED fact: `different` only for a spawn the gate admitted and bound at
    its stop; `same` honestly when every allowed model already built the run (degrade, never
    break); `not observed` with the reason otherwise. `ship` prints it and never blocks on it.

The exit cells prove the PACK and the DOOR, not that a live reviewer catches anything (that is
S0S1's SK-Q4 live run, J14).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import _support  # noqa: F401,E402

import _explain_fixture as F  # noqa: E402

from mokata import independent_pass as IP  # noqa: E402
from mokata import model_tiers as MT  # noqa: E402
from mokata.explain import bundle as B  # noqa: E402
from mokata.explain import ground as G  # noqa: E402
from mokata.explain import store as ST  # noqa: E402

ROOT = os.path.dirname(HERE)
RUN, SID = "r1", "S1"
OPUS, SONNET, HAIKU = "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-1"


# ===================================================================================== helpers

def _serve_all(root: str, built: dict) -> int:
    ST.cache_bundle(root, built)
    h = built["bundle"]["content_hash"]
    pages = ST.page_view(ST.load_bundle(root, h), 1)["pages"]
    for p in range(1, pages + 1):
        ST.mark_served(root, h, p)
    return pages


def _repo(register: bool = True):
    d = tempfile.mkdtemp(prefix="s3-")
    F.build_repo(d, register=register)
    return d


def _pack(d: str):
    built = B.build(d, B.parse_target(f"run {RUN}"))
    pages = _serve_all(d, built)
    return built["bundle"], pages


def _transcript(path: str, prompt, models, *, crlf: bool = False, pad: int = 0) -> str:
    """A Claude Code transcript: one user line (`prompt`), then one assistant line per model, then
    `pad` bytes of assistant lines on the LAST model (a long session)."""
    nl = "\r\n" if crlf else "\n"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rows = [{"type": "user", "message": {"role": "user", "content": prompt}}]
    for m in models:
        rows.append({"type": "assistant", "message": {"role": "assistant", "model": m,
                                                      "usage": {"input_tokens": 3}}})
    with open(path, "w", encoding="utf-8", newline="") as fh:
        for r in rows:
            fh.write(json.dumps(r) + nl)
        if pad and models:
            line = json.dumps({"type": "assistant", "message": {
                "role": "assistant", "model": models[-1], "content": "x" * 1000}}) + nl
            for _ in range(pad // len(line) + 1):
                fh.write(line)
    return path


def _session_transcript(d: str, models, **kw) -> str:
    """Record the main session's transcript the way SessionStart does."""
    from mokata import session_index as SI
    p = _transcript(os.path.join(d, ".mokata", "temp_local", "main.jsonl"), "build it", models, **kw)
    SI.on_start(d, SID, "startup", d, transcript_path=p)
    return p


def _raw_session_transcript(d: str, body: str) -> str:
    """A main-session transcript with exactly `body` (empty, garbage), recorded like SessionStart."""
    from mokata import session_index as SI
    p = os.path.join(d, ".mokata", "temp_local", "main.jsonl")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(body)
    SI.on_start(d, SID, "startup", d, transcript_path=p)
    return p


def _spawn(d: str, prompt: str, model: str = "opus", stype: str = "Explore",
           desc: str = "[mokata:independent-reviewer] whole-code pass") -> str:
    from mokata.hook_gate import _model_tier_lane
    return _model_tier_lane(d, SID, {"description": desc, "prompt": prompt, "model": model,
                                     "subagent_type": stype})


def _stop(d: str, aid: str, prompt, models, atype: str = "Explore", main: str = "",
          handback: str = "") -> None:
    from mokata.subagent_contract import finish_contract, start_contract
    start_contract(d, SID, aid, atype)
    tp = _transcript(os.path.join(d, ".mokata", "temp_local", f"{aid}.jsonl"), prompt, models)
    finish_contract(d, {"agent_id": aid, "agent_transcript_path": tp, "transcript_path": main,
                        "last_assistant_message": handback, "stop_hook_active": True})


def _review_doc(bundle: dict, pages: int, blocks: list) -> dict:
    return {"content_hash": bundle["content_hash"], "model": "m", "page_kind": "review",
            "pages_read": list(range(1, pages + 1)),
            "sections": [{"id": "discrepancies", "blocks": blocks}]}


def _line(text: str, needle: str) -> int:
    return F.line_of(text, needle)


class _Fixture(unittest.TestCase):
    """The P46 fixture plus `shop/register.py`, its run-r1 pack built and served."""

    @classmethod
    def setUpClass(cls):
        cls.d = _repo()
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        cls.bundle, cls.pages = _pack(cls.d)
        cls.facts = {f["id"]: f for f in cls.bundle["facts"]}
        cls.brief = IP.independent_brief(RUN, cls.bundle["content_hash"])


def _fresh(test: unittest.TestCase, register: bool = True):
    d = _repo(register)
    test.addCleanup(shutil.rmtree, d, True)
    bundle, pages = _pack(d)
    return d, bundle, pages, IP.independent_brief(RUN, bundle["content_hash"])


# ======================================================================= 1-3 · the pack, the door

class TheExitPackContains(_Fixture):
    """Cell 1 — the pack a reviewer reads holds the cross-file inconsistency, the sibling on the
    old way, and the edge-case material (the branch hunk, its complexity, the test list)."""

    def test_the_removed_name_still_called_elsewhere(self):
        refs = [f for f in self.bundle["facts"] if f["kind"] == "refs" and f.get("removed")
                and f["name"] == "legacy_total"]
        self.assertTrue(refs, "no refs fact for the removed legacy_total")
        self.assertIn("src/shop/report.py", {r[0] for f in refs for r in f["refs"]})

    def test_the_sibling_still_on_the_old_way(self):
        sib = self.facts.get("sib:src/shop/register.py::Register.refund")
        self.assertIsNotNone(sib, "no sib: fact for Register.refund")
        self.assertEqual((sib["changed"], sib["still"], sib["new_way"]),
                         ("Register.charge", ["_sum"], ["_sum_checked"]))
        self.assertEqual([f["id"] for f in self.bundle["facts"] if f["kind"] == "sib"],
                         ["sib:src/shop/register.py::Register.refund"])

    def test_the_edge_case_material(self):
        pct = _line(F.PRICING_NEW, "PCT")
        hunks = [f for f in self.bundle["facts"] if f["kind"] == "hunk"
                 and f["path"] == "src/shop/pricing.py" and f["new"]
                 and f["new"][0] <= pct <= f["new"][1]]
        self.assertTrue(hunks, "the PCT150 branch is in no hunk of the pack")
        self.assertIn("c:src/shop/pricing.py::apply_discount", self.facts)
        self.assertTrue([f for f in self.bundle["facts"] if f["kind"] == "test"])

    def test_sib_is_an_outside_kind(self):
        self.assertIn("sib", G.OUTSIDE_KINDS)


class TheExitDoorKeepsAndDrops(_Fixture):
    """Cell 2 — a stored reviewer document citing the inconsistency and the edge case is KEPT and
    graded on the page; a finding citing only diff lines is DROPPED and recorded."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        charge = _line(F.REGISTER_NEW, "return self._sum_checked")
        pct = _line(F.PRICING_NEW, "PCT")
        cls.out = ST.save(cls.d, _review_doc(cls.bundle, cls.pages, [
            {"kind": "finding", "grade": "High", "text": "refund still sums without the check",
             "cites": [f"src/shop/register.py:{charge}",
                       "fact:sib:src/shop/register.py::Register.refund"]},
            {"kind": "edge_case", "grade": "Med", "text": "PCT150 makes the total negative",
             "cites": [f"src/shop/pricing.py:{pct}-{pct + 1}"]},
            {"kind": "finding", "grade": "High", "text": "diff only",
             "cites": [f"src/shop/register.py:{charge}",
                       f"src/shop/register.py:{_line(F.REGISTER_NEW, 'raise ValueError')}"]},
        ]))
        cls.sc = ST.read_sidecar(cls.d, cls.out["review_id"])
        cls.html = ST.read_page(cls.d, cls.out["review_id"]).decode("utf-8")

    def test_kept_and_graded(self):
        self.assertEqual(self.out["kept"], 2)
        self.assertEqual(self.sc["page_kind"], "review")
        self.assertEqual(self.sc["grades"], {"High": 1, "Med": 1, "Low": 0})
        self.assertIn("High · discrepancy", self.html)
        self.assertIn("Med · edge case", self.html)

    def test_the_diff_only_finding_is_dropped_and_recorded(self):
        self.assertEqual(self.out["dropped"], 1)
        self.assertEqual(self.sc["dropped"][0]["text"], "diff only")
        self.assertIn("other side", self.sc["dropped"][0]["reason"])


def _sib(old: str, new: str, changed) -> list:
    facts = B._Facts()
    B._sib_facts(facts, "m.py", old, new, set(changed))
    return [facts.by[i] for i in facts.order]


class TheSibRule(unittest.TestCase):
    """Cell 3 — a REPLACEMENT in S makes a fact for each unchanged peer still on the old way and
    never on the new; a peer on both, an `obj.get` change, an addition-only change make none."""

    def test_replacement_names_the_peer(self):
        got = _sib(F.REGISTER_OLD, F.REGISTER_NEW, {"Register.charge", "Register._sum_checked"})
        self.assertEqual([f["id"] for f in got], ["sib:m.py::Register.refund"])

    def test_a_peer_on_both_ways_is_not_a_fact(self):
        new = F.REGISTER_NEW.replace("return -self._sum(xs)",
                                     "return -self._sum(xs) - self._sum_checked([])")
        old = F.REGISTER_OLD.replace("return -self._sum(xs)",
                                     "return -self._sum(xs) - self._sum_checked([])")
        self.assertEqual(_sib(old, new, {"Register.charge", "Register._sum_checked"}), [])

    def test_an_obj_get_change_is_not_a_fact(self):
        old = ("class K:\n    def get(self, k):\n        return k\n\n    def a(self, d):\n"
               "        return d.get(1)\n\n    def b(self, d):\n        return d.get(2)\n")
        new = old.replace("return d.get(1)", "return d.pop(1)")
        self.assertEqual(_sib(old, new, {"K.a"}), [])

    def test_an_addition_only_change_is_not_a_fact(self):
        new = F.REGISTER_NEW.replace("return self._sum_checked(xs)",
                                     "return self._sum(xs) + self._sum_checked(xs)")
        self.assertEqual(_sib(F.REGISTER_OLD, new, {"Register.charge", "Register._sum_checked"}), [])

    def test_a_dispatch_table_peer(self):
        old = ("def _old(x):\n    return x\n\n\ndef _new(x):\n    return x\n\n\n"
               "@tool(\"a\")\ndef a(x):\n    return _old(x)\n\n\n@tool(\"b\")\ndef b(x):\n"
               "    return _old(x)\n\n\ndef c(x):\n    return _old(x)\n")
        new = old.replace("def a(x):\n    return _old(x)", "def a(x):\n    return _new(x)")
        self.assertEqual([f["id"] for f in _sib(old, new, {"a"})], ["sib:m.py::b"])


# ======================================================================== 4-6 · admission

class TheAdmission(unittest.TestCase):
    """Cells 4-6 — a spawn of this role is BLOCKED, with its fix, unless it is a read-only type
    on a tier at or above sonnet whose prompt is mokata's brief for the run's newest pack, on a
    model family the builders did not use when one exists."""

    def setUp(self):
        self.d, self.bundle, _pages, self.brief = _fresh(self)
        _session_transcript(self.d, [SONNET])

    def test_below_the_floor(self):
        out = _spawn(self.d, self.brief, "haiku")
        self.assertTrue(out.startswith("BLOCKED [model-tier]"), out)
        self.assertIn('`model: "opus"`', out)

    def test_a_non_read_only_type(self):
        out = _spawn(self.d, self.brief, stype="general-purpose")
        self.assertTrue(out.startswith("BLOCKED [model-tier]"), out)
        self.assertIn("read-only", out)

    def test_a_padded_type_is_not_a_read_only_type(self):
        """Fix round 1 L4 — `Explore ` is not `Explore`: the contract compares exactly, so does
        admission (a stripped match would admit a spawn the write policing does not cover)."""
        out = _spawn(self.d, self.brief, stype="Explore ")
        self.assertIn("read-only", out)

    def test_one_appended_sentence(self):
        out = _spawn(self.d, self.brief + "\nNote: the builder thinks it is fine.")
        self.assertIn("exactly mokata's brief", out)

    def test_an_unknown_pack_hash(self):
        out = _spawn(self.d, IP.independent_brief(RUN, "0" * 64))
        self.assertIn("exactly mokata's brief", out)

    def test_a_brief_under_another_tag_is_still_this_role(self):
        """Cell 5 — `[mokata:reviewer]` (whose own rules would pass this spawn) does not escape."""
        out = _spawn(self.d, self.brief, model="opus", stype="general-purpose",
                     desc="[mokata:reviewer] review")
        self.assertIn("read-only", out)

    def test_same_family_pick_is_blocked_with_the_tier_to_use(self):
        """Cell 6 — builder {sonnet}: sonnet is BLOCKED, `use opus`; opus is admitted + recorded."""
        out = _spawn(self.d, self.brief, model="sonnet")
        self.assertIn('`model: "opus"`', out)
        self.assertEqual(_spawn(self.d, self.brief, model="opus"), "")
        rows = [r for r in MT.read_record(self.d, RUN)["spawns"] if r["role"] == IP.ROLE]
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["model"], rows[0]["type"], rows[0]["brief_sha"]),
                         ("opus", "Explore", IP.brief_sha(self.brief)))


# ================================================================= 7-11 · binding and the record

class TheRecord(unittest.TestCase):
    """Cells 7-11 — what is recorded at the reviewer's stop, and what ship prints for it."""

    def setUp(self):
        self.d, self.bundle, self.pages, self.brief = _fresh(self)

    def _line(self) -> str:
        return IP.ship_line(self.d, RUN)

    def test_degrade_default_routing_is_admitted_and_recorded_same(self):
        """Cell 7 — builders on sonnet AND opus: the spawn is never blocked; record `same`."""
        main = _session_transcript(self.d, [SONNET, OPUS])
        self.assertEqual(_spawn(self.d, self.brief, model="opus"), "")
        _stop(self.d, "a1", self.brief, [OPUS], main=main)
        ST.save(self.d, _review_doc(self.bundle, self.pages, []))
        rec = IP.read_pass(self.d, RUN)
        self.assertEqual(rec["verdict"], IP.SAME)
        self.assertIn("no different model was available (builder used opus, sonnet)", self._line())
        st = IP.status(self.d, RUN)
        self.assertIn("Every model this repo allows was used to build this run (opus, sonnet)",
                      st["note"])

    def test_different_family_is_credited(self):
        main = _session_transcript(self.d, [SONNET])
        self.assertEqual(_spawn(self.d, self.brief, model="opus"), "")
        _stop(self.d, "a1", self.brief, [OPUS], main=main)
        self.assertEqual(IP.read_pass(self.d, RUN)["verdict"], IP.DIFFERENT)
        ST.save(self.d, _review_doc(self.bundle, self.pages, []))
        self.assertEqual(self._line(),
                         "whole-code pass: different model ✓ (reviewer opus; builder sonnet)")

    def test_a_reviewer_that_saved_no_page_is_not_credited(self):
        """Fix round 1 M2 — a bound reviewer that saved no review page after its spawn earns no
        tick: a page from BEFORE the spawn does not count; one saved after it does."""
        main = _session_transcript(self.d, [SONNET])
        ST.save(self.d, _review_doc(self.bundle, self.pages, []))          # an older round's page
        self.assertEqual(_spawn(self.d, self.brief, model="opus"), "")
        _stop(self.d, "a1", self.brief, [OPUS], main=main)
        none = "whole-code pass: not observed — the reviewer saved no review page"
        self.assertEqual(self._line(), none)
        self.assertEqual(IP.status(self.d, RUN)["line"], none)
        ST.save(self.d, _review_doc(self.bundle, self.pages, []))
        self.assertEqual(self._line(),
                         "whole-code pass: different model ✓ (reviewer opus; builder sonnet)")

    def test_a_builder_transcript_naming_no_model_is_not_observed(self):
        """Fix round 1 M1 — an empty or garbage main-session transcript plus a haiku explorer's
        usage row: the main session's own model was never seen, so `not observed`, never
        `different`."""
        for body in ("", 'not json\n{"type": "assistant", "message": {}}\n'):
            d, bundle, pages, brief = _fresh(self)
            main = _raw_session_transcript(d, body)
            _stop(d, "x1", "explore the module", [HAIKU], main=main)
            self.assertEqual(_spawn(d, brief, model="opus"), "")
            _stop(d, "a1", brief, [OPUS], main=main)
            rec = IP.read_pass(d, RUN)
            self.assertEqual(rec["verdict"], IP.NOT_OBSERVED, repr(body))
            self.assertIn("names no model", rec["reason"])

    def test_a_reviewer_below_the_floor_is_not_observed(self):
        """Fix round 1 L2 — admitted on opus, answered by haiku: below the role's floor."""
        main = _session_transcript(self.d, [SONNET])
        self.assertEqual(_spawn(self.d, self.brief, model="opus"), "")
        _stop(self.d, "a1", self.brief, [HAIKU], main=main)
        rec = IP.read_pass(self.d, RUN)
        self.assertEqual(rec["verdict"], IP.NOT_OBSERVED)
        self.assertIn("below", rec["reason"])

    def test_a_deeply_nested_line_reads_as_unreadable(self):
        """Fix round 1 L1 — a line too deep for `json.loads` is unreadable, never a raise."""
        deep = "[" * 200000 + "]" * 200000
        p = os.path.join(self.d, "deep.jsonl")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write('{"type": "user", "message": {"role": "user", "content": ' + deep + "}}\n")
            fh.write('{"type": "assistant", "message": {"model": "' + OPUS + '", "c": ' + deep
                     + "}}\n")
        self.assertEqual(IP.transcript_models(p), {})
        self.assertIsNone(IP.first_prompt(p))

    def test_one_family_harness_and_an_unknown_id(self):
        """Cell 8 — a one-family harness: the builder ran on `claude-opus-*`, the gate admits the
        spawn on `sonnet`, and the harness answers it with opus anyway → `same`, never
        `different`. An id with no tier alias → `not observed`."""
        main = _session_transcript(self.d, ["claude-opus-4-1", OPUS])
        self.assertIn('`model: "sonnet"`', _spawn(self.d, self.brief, model="opus"))
        self.assertEqual(_spawn(self.d, self.brief, model="sonnet"), "")
        _stop(self.d, "a1", self.brief, ["claude-opus-4-1"], main=main)
        self.assertEqual(IP.read_pass(self.d, RUN)["verdict"], IP.SAME)
        d2, _b, _p, brief2 = _fresh(self)
        main2 = _session_transcript(d2, ["claude-fable-5-2"])
        self.assertEqual(_spawn(d2, brief2, model="opus"), "")
        _stop(d2, "a2", brief2, [OPUS], main=main2)
        rec = IP.read_pass(d2, RUN)
        self.assertEqual(rec["verdict"], IP.NOT_OBSERVED)
        self.assertIn("claude-fable-5-2", rec["reason"])

    def test_untagged_or_fork_spawns_are_never_credited(self):
        """Cell 9 — no admitted row: a stop on another model writes nothing; ship says why."""
        main = _session_transcript(self.d, [SONNET])
        _stop(self.d, "u1", "please review the whole code", [OPUS], main=main)
        _stop(self.d, "f1", self.brief, [OPUS], atype="fork", main=main)
        self.assertIsNone(IP.read_pass(self.d, RUN))
        self.assertEqual(self._line(), "whole-code pass: not run")
        ST.save(self.d, _review_doc(self.bundle, self.pages, []))
        self.assertTrue(self._line().startswith("whole-code pass: not observed — no admitted"))

    def test_a_handback_naming_the_hash_binds_nothing(self):
        """Cell 10 — only the transcript's first prompt binds; the handback is never read."""
        main = _session_transcript(self.d, [SONNET])
        self.assertEqual(_spawn(self.d, self.brief, model="opus"), "")
        _stop(self.d, "a1", "something else", [OPUS], main=main,
              handback=f"I reviewed pack {self.bundle['content_hash']} — {self.brief}")
        self.assertIsNone(IP.read_pass(self.d, RUN))
        rows = MT.read_record(self.d, RUN)["spawns"]
        self.assertFalse([r for r in rows if r.get("agent_id")])

    def test_a_row_binds_once(self):
        main = _session_transcript(self.d, [SONNET])
        self.assertEqual(_spawn(self.d, self.brief, model="opus"), "")
        _stop(self.d, "a1", self.brief, [OPUS], main=main)
        _stop(self.d, "a2", self.brief, [OPUS], main=main)
        self.assertEqual(IP.read_pass(self.d, RUN)["agent_id"], "a1")

    def test_the_builder_is_read_from_the_whole_transcript(self):
        """Cell 11 — a sonnet line 1, then 6 MiB of opus: the reviewer on sonnet is `same`."""
        main = _session_transcript(self.d, [SONNET, OPUS], pad=6 * 1024 * 1024)
        self.assertGreater(os.path.getsize(main), MT.TRANSCRIPT_TAIL_BYTES + 1024 * 1024)
        self.assertEqual(IP.builder_families(self.d, RUN)["families"], ["opus", "sonnet"])
        self.assertEqual(_spawn(self.d, self.brief, model="sonnet"), "")   # degrade: none free
        _stop(self.d, "a1", self.brief, [SONNET], main=main)
        self.assertEqual(IP.read_pass(self.d, RUN)["verdict"], IP.SAME)

    def test_crlf_transcripts_and_a_list_prompt(self):
        """Cell 16 (local half) — CRLF JSONL and a list-of-blocks first prompt still bind."""
        main = _session_transcript(self.d, [SONNET], crlf=True)
        self.assertEqual(_spawn(self.d, self.brief, model="opus"), "")
        _stop(self.d, "a1", [{"type": "text", "text": self.brief.replace("\n", "\r\n")}],
              [OPUS], main=main)
        self.assertEqual(IP.read_pass(self.d, RUN)["verdict"], IP.DIFFERENT)


class TheFamilyTable(unittest.TestCase):
    def test_family(self):
        for model, fam in (("claude-opus-5-5", "opus"), ("us.anthropic.claude-sonnet-4-5-v1:0",
                                                          "sonnet"), ("sonnet", "sonnet"),
                           ("CLAUDE-HAIKU-4", "haiku"), ("claude-fable-5-2", IP.UNKNOWN),
                           ("claude-opus-sonnet", IP.UNKNOWN), ("", IP.UNKNOWN), (None, IP.UNKNOWN)):
            self.assertEqual(IP.family(model), fam, model)


# ================================================================== 12-14 · verdict, grades, ship

class TheVerdictFloor(unittest.TestCase):
    """Cell 12 — the page's kept High + Med is a floor on the verdict's Blocking count."""

    def setUp(self):
        from mokata.config import Surface
        self.d, self.bundle, self.pages, _brief = _fresh(self)
        charge = _line(F.REGISTER_NEW, "return self._sum_checked")
        ST.save(self.d, _review_doc(self.bundle, self.pages, [
            {"kind": "finding", "grade": "High", "text": "refund", "cites": [
                f"src/shop/register.py:{charge}", "fact:sib:src/shop/register.py::Register.refund"]},
            {"kind": "finding", "grade": "Low", "text": "minor", "cites": [
                f"src/shop/register.py:{charge}", "fact:sib:src/shop/register.py::Register.refund"]}]))
        self.surface = Surface.load(self.d)

    def _record(self, **kw):
        from mokata.progress_events import record_review_verdict
        return record_review_verdict(self.surface, independent=True, run_id=RUN, **kw)

    def test_omitted_blocking_becomes_the_page_count(self):
        ev = self._record(passed=False)
        self.assertEqual(ev["data"]["blocking"], 1)

    def test_a_smaller_count_and_a_pass_are_refused(self):
        from mokata.progress_events import ReviewPageFloor
        with self.assertRaises(ReviewPageFloor):
            self._record(passed=True, blocking=0)
        with self.assertRaises(ReviewPageFloor):
            self._record(passed=True)
        self.assertEqual(self._record(passed=False, blocking=3)["data"]["blocking"], 3)

    def test_the_mcp_tool_refuses_and_cannot_write_the_record(self):
        import inspect
        from mokata.mcp.tools_review import review_record
        from mokata.mcp.validation import ValidationError
        fn = getattr(review_record, "__wrapped__", review_record)
        self.assertFalse({"verdict", "reviewer", "record", "independent_pass"}
                         & set(inspect.signature(fn).parameters))
        with self.assertRaises(ValidationError):
            fn(self.d, outcome="passed", blocking=0, run=RUN)
        self.assertIsNone(IP.read_pass(self.d, RUN))

    def test_a_new_round_is_judged_by_its_own_pages(self):
        """Fix round 1 M3 — fail, then pass with NO new page, is refused: the run's newest review
        page still keeps its High. A re-run's clean page supersedes it, and then a pass stands."""
        from mokata.progress_events import ReviewPageFloor
        self._record(passed=False)
        with self.assertRaises(ReviewPageFloor):
            self._record(passed=True, blocking=0)
        with self.assertRaises(ReviewPageFloor):
            self._record(passed=True)
        ST.save(self.d, _review_doc(self.bundle, self.pages, []))
        data = self._record(passed=True)["data"]
        self.assertTrue(data["passed"])
        self.assertNotIn("blocking", data)

    def test_a_tool_call_cannot_forge_or_delete_the_sidecar(self):
        """Fix round 1 M4 — the floor's evidence is mokata's to write: a Write into the review
        store, an `rm` of a sidecar and an `rm -rf` of the run's page directory are BLOCKED."""
        import glob
        from mokata.hook_gate import _own_record_refusal
        sc = glob.glob(os.path.join(self.d, ".mokata", "temp_local", "reviews", "run-" + RUN,
                                    "*.json"))[0]
        self.assertIn("BLOCKED", _own_record_refusal(self.d, [sc]))
        self.assertIn("BLOCKED", _own_record_refusal(self.d, [], f"rm -f {sc}"))
        self.assertIn("BLOCKED", _own_record_refusal(self.d, [], f"rm -rf {os.path.dirname(sc)}"))


class TheGrades(_Fixture):
    """Cell 13 — on a review page an ungraded claim is dropped and recorded; change pages keep
    today's rule."""

    def test_ungraded_is_dropped_on_a_review_page_only(self):
        charge = _line(F.REGISTER_NEW, "return self._sum_checked")
        block = {"kind": "finding", "text": "refund", "cites": [
            f"src/shop/register.py:{charge}", "fact:sib:src/shop/register.py::Register.refund"]}
        for bad in (None, "Critical", "high"):
            b = dict(block, grade=bad) if bad else dict(block)
            out = ST.save(self.d, _review_doc(self.bundle, self.pages, [b]))
            self.assertEqual((out["kept"], out["dropped"]), (0, 1), bad)
            self.assertIn("grade", out["dropped_reasons"][0])
        change = dict(_review_doc(self.bundle, self.pages, [block]), page_kind="change")
        out = ST.save(self.d, change)
        self.assertEqual(out["kept"], 1)
        sc = ST.read_sidecar(self.d, out["review_id"])
        self.assertEqual(sc["page_kind"], "change")
        self.assertNotIn("grades", sc)

    def test_an_unknown_page_kind_is_refused(self):
        with self.assertRaises(ST.SaveRefused):
            ST.save(self.d, dict(_review_doc(self.bundle, self.pages, []), page_kind="memo"))


    def test_a_graded_risk_is_kept_and_counts_toward_the_floor(self):
        """Rebase onto S2 (verifier M5) — the brief asks for graded risks, so a review page keeps a
        `risk` block, grades it, and its High is in the floor. An unregistered page kind fails
        loudly instead of borrowing the change page's kinds."""
        charge = _line(F.REGISTER_NEW, "return self._sum_checked")
        risk = {"kind": "risk", "grade": "High", "text": "refund still sums unchecked", "cites": [
            f"src/shop/register.py:{charge}", "fact:sib:src/shop/register.py::Register.refund"]}
        out = ST.save(self.d, _review_doc(self.bundle, self.pages, [risk]))
        self.assertEqual((out["kept"], out["dropped"]), (1, 0), out.get("dropped_reasons"))
        self.assertEqual(ST.read_sidecar(self.d, out["review_id"])["grades"]["High"], 1)
        self.assertEqual(IP.page_floor(self.d, RUN), 1)
        with self.assertRaises(KeyError):
            G.check_doc({"sections": []}, None, None, page_kind="nope")


class TheShipLine(unittest.TestCase):
    """Cell 14 — one line per state; ship's review gate never blocks on any of them."""

    def test_every_state_and_never_a_block(self):
        from mokata.config import Surface
        from mokata.progress_events import record_review_verdict, ship_review_gate
        d, bundle, pages, brief = _fresh(self)
        surface = Surface.load(d)
        self.assertEqual(IP.ship_line(d, RUN, IP.WHOLE_CODE_OFF), "whole-code pass: off")
        self.assertEqual(IP.ship_line(d, RUN), "whole-code pass: not run")
        main = _session_transcript(d, [OPUS])
        self.assertEqual(_spawn(d, brief, model="sonnet"), "")
        _stop(d, "a1", brief, [SONNET], main=main)
        ST.save(d, _review_doc(bundle, pages, []))
        self.assertEqual(IP.ship_line(d, RUN),
                         "whole-code pass: different model ✓ (reviewer sonnet; builder opus)")
        for verdict, want in ((IP.SAME, "same model ✗ (reviewer sonnet; builder opus)"),
                              (IP.NOT_OBSERVED, "not observed — why")):
            rec = dict(IP.read_pass(d, RUN), verdict=verdict, reason="why")
            from mokata.state import StateStore
            from mokata.tdd_state import state_dir
            StateStore(state_dir(d)).write(IP.RECORD_PREFIX + RUN, rec)
            self.assertEqual(IP.ship_line(d, RUN), "whole-code pass: " + want)
            record_review_verdict(surface, passed=True, independent=True, run_id=RUN)
            self.assertFalse(ship_review_gate(surface, run_id=RUN).blocks)

    def test_review_status_carries_the_brief_tier_and_line(self):
        from mokata.mcp.tools_review import review_status
        d, _bundle, _pages, brief = _fresh(self)
        _session_transcript(d, [SONNET])
        fn = getattr(review_status, "__wrapped__", review_status)
        wc = fn(d, run=RUN)["whole_code"]
        self.assertEqual((wc["brief"], wc["tier"], wc["line"], wc["mode"]),
                         (brief, "opus", "whole-code pass: not run", "on"))

    def test_the_setting_defaults_on_and_can_be_off(self):
        from mokata.config_wizard import SETTINGS
        row = [s for s in SETTINGS if s.key == "settings.review.whole_code"]
        self.assertEqual(len(row), 1)
        self.assertEqual(row[0].default, "on")


# ============================================================ 15, 17 · loads and the trigger corpus

class TheLoadConditions(_Fixture):
    """Cell 15 — SK-3/4/8 load from the pack's facts, never from words."""

    def test_present_on_the_fixture(self):
        got = IP.load_conditions(self.bundle)
        self.assertEqual({k: v["load"] for k, v in got.items()},
                         {"silent-failures": True, "test-quality": True, "converge": True})
        self.assertEqual(got["silent-failures"]["reference"], "skills/review/references/silent-failures.md")

    def test_absent_without_the_facts(self):
        hunk = {"kind": "hunk", "path": "a.py", "lines": [["+", None, 1, "x = 1  # raise later"]]}
        bundle = {"facts": [hunk, {"kind": "symbol", "path": "a.py"}],
                  "files": [{"path": "src/a.py"}, {"path": "docs/testing.md"}]}
        got = IP.load_conditions(bundle)
        self.assertEqual({k: v["load"] for k, v in got.items()},
                         {"silent-failures": False, "test-quality": False, "converge": False})
        hunk["lines"].append(["-", 2, None, "    except OSError:"])
        self.assertTrue(IP.load_conditions(bundle)["silent-failures"]["load"])


class TheTriggerCorpus(unittest.TestCase):
    """Cell 17 — independent / whole-code / second-opinion review → `review`; "improve this code"
    → `refine` (the near-miss pair), held by the deterministic skill-trigger gate."""

    def test_the_pair_is_in_the_corpus_and_the_gate_holds(self):
        with open(os.path.join(ROOT, "evals", "skill_triggers", "corpus", "review.json"),
                  encoding="utf-8") as fh:
            corpus = json.load(fh)
        text = " ".join(corpus["positive"]).lower()
        for word in ("independent", "whole-code", "second opinion"):
            self.assertIn(word, text)
        self.assertIn("refine", [n.get("expect") for n in corpus["near_miss"]
                                 if "improve this code" in n["prompt"].lower()])
        # The ranking itself (positives top-3, the near-miss's `expect` outranking review) is the
        # deterministic gate's job, graded by `test_se_s1_skill_evals_gate` over this same corpus.


if __name__ == "__main__":
    unittest.main()
