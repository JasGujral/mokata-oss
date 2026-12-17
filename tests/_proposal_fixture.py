"""The 0.0.31 S2 fixture repo: a brainstorm run whose approach names an EXISTING target and a NEW one.

  * `price()` (shop/pricing.py) — one raise site and branch points — reached from
      - a CLI handler `cmd_price` registered by `p.set_defaults(func=cmd_price)` (shop/cli.py)
      - a decorator-registered tool `price_tool` (`@_tool("price_tool", "read")`, shop/tools.py)
  * `get()` (shop/util.py) — a high-fan-in NAME: 40 unrelated files call some `.get(...)`; only
    shop/report.py imports it
  * a deep chain `deep0 -> deep1 -> ... -> deep8 -> price` (shop/deep.py) — past the depth bound
  * `fan()` (shop/fan.py) called by 20 separate roots — past the chains-per-target bound
  * one committed acceptance criterion anchored at shop/pricing.py
  * run `r1` (== session id) with a brainstorm on record: approach "extend" names `price` and the
    NEW `refund_v2`; approach "other" names `get`

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import json
import os
import subprocess
from typing import Any, Dict, List, Optional

import _srcpath  # noqa: F401  (puts src/ on the path; NOT the provisioning gate)

RUN = "r1"

PRICING = (
    "class PriceError(Exception):\n"
    "    pass\n"
    "\n\n"
    "def price(amount, code):\n"
    "    if amount < 0:\n"
    "        raise PriceError(\"negative amount\")\n"
    "    if code == \"HALF\" and amount > 1:\n"
    "        return amount / 2\n"
    "    return amount\n")
CLI = (
    "import argparse\n"
    "from shop.pricing import price\n"
    "\n\n"
    "def cmd_price(args):\n"
    "    return price(args.amount, args.code)\n"
    "\n\n"
    "def build(sub):\n"
    "    p = sub.add_parser(\"price\")\n"
    "    p.set_defaults(func=cmd_price)\n"
    "    return p\n")
TOOLS = (
    "from shop.pricing import price\n"
    "from shop.registry import _tool\n"
    "\n\n"
    "@_tool(\"price_tool\", \"read\")\n"
    "def price_tool(amount):\n"
    "    return price(amount, \"\")\n")
REGISTRY = (
    "def _tool(name, kind):\n"
    "    def wrap(fn):\n"
    "        return fn\n"
    "    return wrap\n")
UTIL = "def get(d, k):\n    return d[k]\n"
REPORT = ("from shop.util import get\n\n\ndef summary(d):\n    return get(d, \"x\")\n")


def deep_text(n: int = 9) -> str:
    parts = ["from shop.pricing import price\n"]
    for i in range(n):
        callee = f"deep{i + 1}(x)" if i + 1 < n else "price(x, \"\")"
        parts.append(f"\n\ndef deep{i}(x):\n    return {callee}\n")
    return "".join(parts)


def fan_text(n: int = 20) -> str:
    parts = ["def fan(x):\n    return x\n"]
    for i in range(n):
        parts.append(f"\n\ndef caller{i}(x):\n    return fan(x)\n")
    return "".join(parts)


def _silent(*_a, **_k):
    pass


def git(d: str, *a: str) -> str:
    return subprocess.run(["git", "-C", d, *a], check=True, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL).stdout


def write(d: str, rel: str, text: str, newline: str = "\n") -> None:
    p = os.path.join(d, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline=newline) as fh:
        fh.write(text)


def line_of(text: str, needle: str) -> int:
    for n, ln in enumerate(text.split("\n"), 1):
        if needle in ln:
            return n
    raise AssertionError(f"{needle!r} not in text")


def approaches(extra_targets: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    return [
        {"name": "extend", "summary": "extend price() and add refund_v2()",
         "pros": ["small"], "cons": ["touches pricing"],
         "targets": ["price", "refund_v2"] + list(extra_targets or [])},
        {"name": "other", "summary": "route through the util getter",
         "pros": ["no pricing change"], "cons": ["indirect"], "targets": ["get"]},
    ]


def session_dict(*, approved: Optional[str] = None,
                 approach_list: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """A `BrainstormSession.to_dict()` for run r1 — lenses on the table, optionally approved."""
    from mokata.brainstorm import Approach, BrainstormSession
    from mokata.brainstorm_impact import ApproachImpact, DesignFitVerdict
    from mokata.prior_art import PriorArtResult
    s = BrainstormSession("refunds")
    s.ask("what?")
    s.answer("refunds")
    s.propose_approaches([Approach.from_dict(a) for a in (approach_list or approaches())])
    for a in s.approaches:
        s.record_impact(a.name, ApproachImpact(approach=a.name))
        s.record_design_fit(a.name, DesignFitVerdict(approach=a.name, verdict="fits"))
        s.record_prior_art(a.name, PriorArtResult(approach=a.name, ran=True,
                                                  at="2026-12-07T00:00:00Z"))
    if approved:
        s.approve("jas", approved, at="2026-12-07T00:00:00Z")
    return s.to_dict()


def build_repo(d: str, *, crlf: bool = False, unrelated: int = 40) -> None:
    """Commit the tree, init mokata, register run r1 bound to session r1, save its brainstorm."""
    from mokata import run_intent as RI
    from mokata.config import Surface
    from mokata.govern.resume import PipelineCheckpoint
    from mokata.init import init_repo
    nl = "\r\n" if crlf else "\n"
    git(d, "init", "-q", "-b", "main")
    git(d, "config", "user.email", "t@t")
    git(d, "config", "user.name", "t")
    git(d, "config", "commit.gpgsign", "false")
    git(d, "config", "core.autocrlf", "false")
    init_repo(root=d, profile="standard", assume_yes=True, out=_silent)
    from mokata.config_cmd import config_set
    config_set(d, "settings.graph.required", "false", assume_yes=True, out=_silent)
    files ={"shop/__init__.py": "", "shop/pricing.py": PRICING, "shop/cli.py": CLI,
             "shop/tools.py": TOOLS, "shop/registry.py": REGISTRY, "shop/util.py": UTIL,
             "shop/report.py": REPORT, "shop/deep.py": deep_text(), "shop/fan.py": fan_text()}
    files["tests/test_refund.py"] = ("def test_neg():\n    \"\"\"AC1\"\"\"\n\n\n"
                                     "def test_t2():\n    \"\"\"AC2\"\"\"\n")
    for i in range(unrelated):
        files[f"other/m{i}.py"] = f"def f{i}(d):\n    return d.get(\"x\")\n"
    for rel, text in files.items():
        write(d, rel, text.replace("\n", nl) if crlf else text, newline="")
    spec = {"title": "pricing", "version": 1, "approach": "a", "domains": [],
            "criteria": [{"id": "AC-P1", "text": "a negative amount is refused",
                          "anchors": [{"file": "shop/pricing.py", "symbol": "price",
                                       "kind": "impl", "source": "spec",
                                       "confidence": "high"}]}],
            "tasks": [{"id": "T1", "title": "t", "ac_ids": ["AC-P1"], "scope": ["*"]}]}
    write(d, ".mokata/specs/pricing.json", json.dumps(spec, indent=1) + "\n")
    git(d, "add", "-A")
    git(d, "commit", "-qm", "base")
    surface = Surface.load(d)
    PipelineCheckpoint(surface.state, RUN).ensure_registered()
    RI.bind_registered(d, RUN, RUN)
    save_progress(d, session_dict())


def run_store(d: str) -> Any:
    from mokata.ide.plans import _run_store
    return _run_store(d, RUN)


def save_progress(d: str, sess: Dict[str, Any]) -> None:
    from mokata.brainstorm import BrainstormSession, save_brainstorm_progress
    save_brainstorm_progress(BrainstormSession.from_dict(sess), run_store(d))


def bundle_of(d: str, target: str = "proposal " + RUN) -> Dict[str, Any]:
    """Build + cache the proposal bundle the way the MCP job does; returns the cached record."""
    from mokata.explain import bundle as B
    from mokata.explain import store as ST
    built = B.build(d, target)
    rec = ST.cache_bundle(d, built)
    h = built["bundle"]["content_hash"]
    pages = max(rec["page_of"].values()) if rec["page_of"] else 1
    for p in range(1, pages + 1):
        ST.mark_served(d, h, p)
    return {"bundle": built["bundle"], "pages": pages}


def facts(bundle: Dict[str, Any], kind: str) -> List[Dict[str, Any]]:
    return [f for f in bundle["facts"] if f["kind"] == kind]


def proposal_doc(bundle: Dict[str, Any], pages: int, approach: str = "extend",
                 extra: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """The document Claude Code writes for the proposal page."""
    a = next(f for f in facts(bundle, "approach") if f["name"] == approach)
    blocks_paths = [{"kind": "user_path", "target": "refund_v2",
                     "text": "a user runs `shop refund` and refund_v2 returns the money",
                     "cites": [f"fact:{a['id']}"]}]
    blocks_edges = [{"kind": "edge_case", "target": "refund_v2",
                     "text": "a refund larger than the original charge",
                     "cites": [f"fact:{a['id']}"]}]
    return {"content_hash": bundle["content_hash"], "model": "claude-opus (self-reported)",
            "pages_read": list(range(1, pages + 1)), "approach": approach,
            "sections": [
                {"id": "approach", "blocks": [
                    {"kind": "prose", "text": "extend price with refunds",
                     "cites": [f"fact:{a['id']}"]}]},
                {"id": "user_paths", "blocks": blocks_paths + list(extra or [])},
                {"id": "edge_cases", "blocks": blocks_edges},
                {"id": "risks", "blocks": [{"kind": "risk", "text": "price is called by two "
                                            "entries", "cites": [f"fact:{a['id']}"]}]},
                {"id": "questions", "blocks": [{"kind": "question", "text": "partial refunds?",
                                                "cites": [f"fact:{a['id']}"]}]}]}


def save_page(d: str, approach: str = "extend",
              extra: Optional[List[Dict[str, Any]]] = None, now: float = 1000.0
              ) -> Dict[str, Any]:
    from mokata.explain import store as ST
    got = bundle_of(d)
    return ST.save(d, proposal_doc(got["bundle"], got["pages"], approach, extra), now=now)


def approve(d: str, approach: str = "extend") -> Any:
    """What brainstorm's checkpoint does when the user approves: `session_save` with the session."""
    from mokata import session as S
    from mokata.config import Surface
    from mokata.session_save import save_session
    S.set_for_test(S.Session(session_id=RUN, started_at="2026-12-07T00:00:00Z",
                             started_monotonic=0.0, pid=os.getpid()))
    return save_session(Surface.load(d), brainstorm=session_dict(approved=approach), run_id=RUN)


def handoff_page(d: str) -> Optional[Dict[str, Any]]:
    data = run_store(d).read("approved_approach")
    return (data or {}).get("page")


__all__ = ["RUN", "PRICING", "build_repo", "run_store", "save_progress", "bundle_of", "facts",
           "proposal_doc", "save_page", "approve", "handoff_page", "session_dict", "approaches",
           "git", "write", "line_of"]
