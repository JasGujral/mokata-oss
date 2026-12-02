"""0.0.26 P38 `APPROVE-IN-IDE` — the approval card's routes (PRD G6 / R29).

Everything goes through mokata's EXISTING approval channel (`mokata/approval.py`): the IDE never
proposes, never redeems and never writes a proposal record itself — it calls `approval.approve` /
`approval.reject` (the same functions `mokata approve` calls), with `actor="ide:<os user>"` and the
audit ledger, and only after the person typed their APPROVAL PASSPHRASE into the card's masked field
(0.0.30 TR-1, J15; `human_acts.passphrase_check` — the same lock and count as the terminal).

  GET  /api/approvals                  pending proposals (in full) + whether a passphrase is set
                                       and whether it is locked (and until when); `?id=` also
                                       answers that one proposal in any state, with its ledger rows
  POST /api/approvals/decide {id, decision, passphrase}   approve / reject with the passphrase

The passphrase is never echoed in an answer, never logged, never on the event stream. The 0.0.26
terminal one-time code is gone from this card (a host tool can read a terminal); it stays only for
the language-server trust card (`ide/approve_codes.py`, D15). Any window works — no `--foreground`.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List, Optional

from ... import approval
from ...awaiting import APPROVE_CMD
from .. import approve_codes as AC

REJECT_CMD = "mokata approve --reject {proposal_id}"
LEDGER_TAIL_BYTES = 256 * 1024    # the card's ledger rows come from the ledger's tail, never a scan


def card(p: approval.Proposal, now: Optional[float] = None) -> Dict[str, Any]:
    """One proposal as the card shows it — the write IN FULL (`approval.render`, or the group render)
    plus the commands that decide it in a terminal."""
    now = time.time() if now is None else now
    expired = p.expired(now)
    state = p.status if p.status in (approval.STATUS_USED, approval.STATUS_REJECTED) else (
        "expired" if expired else p.status)
    group = p.tool.endswith("_group") or "would write ALL" in p.preview
    return {
        "proposal_id": p.proposal_id, "tool": p.tool, "target": p.target, "summary": p.summary,
        "run": p.run_id, "status": state, "decided_by": p.approved_by,
        "decided_at": p.approved_at, "created_at": p.created_at,
        "expires_in": 0 if expired else p.expires_in(now),
        "render": approval.render_group(p, now) if group else approval.render(p, now),
        "command": APPROVE_CMD.format(proposal_id=p.proposal_id),
        "reject_command": REJECT_CMD.format(proposal_id=p.proposal_id),
        "decidable": state in (approval.STATUS_PROPOSED, approval.STATUS_APPROVED),
    }


def ledger_rows(root: str, proposal_id: str, limit: int = 10) -> List[Dict[str, Any]]:
    """This proposal's `write_approval` ledger rows (approved / rejected / redeemed), newest last —
    read from the ledger's TAIL only (bounded; the chain itself is `mokata audit`'s job)."""
    from ... import MOKATA_DIR
    from ...govern.ledger import AuditLedger
    path = AuditLedger.path_for(os.path.join(root, MOKATA_DIR))
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - LEDGER_TAIL_BYTES))
            raw = fh.read().decode("utf-8", "replace")
    except OSError:
        return []
    out = []
    for line in raw.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue                                   # the first line of a tail may be partial
        if isinstance(e, dict) and e.get("kind") == approval.LEDGER_KIND \
                and e.get("proposal") == proposal_id:
            out.append({k: e.get(k) for k in ("seq", "at", "decision", "actor", "approved_by",
                                              "tool", "target", "content_hash", "run", "committed",
                                              "entry_hash")})
    return out[-limit:]


def routes(reg, ctx) -> None:
    import asyncio
    from starlette.responses import JSONResponse

    state = ctx.state

    def _here() -> Dict[str, Any]:
        """Approve-here's state: the passphrase's (set? locked until?) — never the passphrase."""
        from ...human_acts import passphrase_check
        st = passphrase_check(None, route="ide", root=state.root)
        return {"available": bool(st.set and not st.locked_until), "reason": st.reason,
                "passphrase": st.public()}

    def _ledger():
        from ... import MOKATA_DIR
        from ...govern.ledger import AuditLedger
        return AuditLedger.from_mokata_dir(os.path.join(state.root, MOKATA_DIR))

    def _with_ledger(c: Dict[str, Any]) -> Dict[str, Any]:
        # an APPROVED card (e.g. approved in a terminal) shows the ledger row that says so
        return {**c, "ledger": ledger_rows(state.root, c["proposal_id"])} if c["status"] == "approved" else c

    def read(request) -> Dict[str, Any]:
        if state.demo:
            return {"sample": True, "pending": [],
                    "approve_here": {"available": False, "reason": AC.SAMPLE}, "one": None}
        now = time.time()
        out: Dict[str, Any] = {"sample": False, "approve_here": _here(),
                               "pending": [_with_ledger(card(p, now)) for p in approval.pending(state.root, now)],
                               "one": None}
        pid = ctx.q(request, "id")
        if pid:
            p = approval.load(state.root, pid)
            out["one"] = None if p is None else {**card(p, now),
                                                 "ledger": ledger_rows(state.root, pid)}
        return out

    def _bad(status: int, error: str, note: str, **extra) -> Any:
        return JSONResponse({"error": error, "note": note, **extra}, status_code=status)

    def _decidable(pid: str):
        p = approval.load(state.root, pid)
        if p is None:
            return None, _bad(409, "UnknownProposal", "no such proposal — it never existed, expired "
                                                      "or was pruned")
        c = card(p)
        if not c["decidable"]:
            return None, _bad(409, "NotDecidable", f"this proposal is {c['status']} — nothing to "
                                                   "decide", proposal=c)
        return p, None

    async def decide(request):
        b = await ctx.body(request)
        b = b if isinstance(b, dict) else {}
        pid, decision = str(b.get("id") or ""), str(b.get("decision") or "")
        text = b.get("passphrase")
        b.pop("passphrase", None)                    # never kept beyond this check
        if not pid or decision not in AC.DECISIONS:
            return _bad(400, "BadRequest", "id and decision (approve|reject) are required")
        if state.demo:
            return _bad(409, "Sample", AC.SAMPLE)
        if not isinstance(text, str) or not text:
            return _bad(400, "BadRequest", "type your approval passphrase")
        p, err = await asyncio.to_thread(_decidable, pid)
        if err is not None:
            return err
        from ...human_acts import passphrase_check
        # 0.0.30 D25 — the window's ONE budget for texts handed to B (shared with the terminal
        # door, `AppState.passphrase_door`): a paired viewer has passed no human step, so its wrong
        # answers here and at the terminal together never reach B's lock. Spent: B is asked
        # nothing, and the person's way is the terminal command.
        door = state.passphrase_door
        command = APPROVE_CMD.format(proposal_id=pid)
        if not door.take():
            text = None
            return _bad(429, "PassphraseRefused", "too many wrong passphrases at this window — "
                        "it asks no more until `mokata ide` is restarted; approve in your "
                        "terminal instead", command=command)
        before = await asyncio.to_thread(passphrase_check, None, route="ide", root=state.root)
        if before.locked_until or not before.set:
            door.give_back()                         # B was not asked the text: nothing spent
            res = before
        else:
            res = await asyncio.to_thread(passphrase_check, text, route="ide", root=state.root)
            if res.ok:
                door.restore()                       # B reset its count too
            elif not res.set:
                door.give_back()
        text = None
        if not res.ok:
            status = 423 if res.locked_until else (409 if not res.set else 403)
            return _bad(status, "Locked" if res.locked_until else
                        ("NoPassphrase" if not res.set else "BadPassphrase"), res.reason,
                        passphrase=res.public(), command=command)

        def apply() -> Dict[str, Any]:
            from ..review_context import ide_actor
            fn = approval.approve if decision == "approve" else approval.reject
            now_p = approval.load(state.root, pid)
            if now_p is None or now_p.content_hash != p.content_hash:
                return {"ok": False, "code": "content-changed", "decision": decision,
                        "message": "the proposal changed while you were deciding — nothing was "
                                   "decided", "proposal": card(now_p) if now_p else None,
                        "ledger": ledger_rows(state.root, pid)}
            res = fn(state.root, pid, actor=f"ide:{ide_actor()}", ledger=_ledger())
            after = res.proposal or approval.load(state.root, pid)
            return {"ok": res.ok, "code": res.code, "message": res.message, "decision": decision,
                    "proposal": card(after) if after else None, "ledger": ledger_rows(state.root, pid)}
        out = await asyncio.to_thread(apply)
        return JSONResponse(out, status_code=200 if out["ok"] else 409)

    reg.register("/api/approvals", read, kind="json", feature="approvals")
    reg.register("/api/approvals/decide", decide, kind="action", feature="approvals")
