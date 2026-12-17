"""approve — the SI.3 out-of-band human approval for a durable MCP write.

This command is the DEFAULT act the model cannot perform. A mokata MCP tool that stages a write returns a
*proposal* and commits nothing; only an approval minted by a person (HERE, or in the review window), in a separate process, through a
terminal the model does not own — lets that write land, exactly once.

It is the same discipline SI.1 put on the gate override (`cli_commands/gate.py`), for the same
reason. 0.0.30 (J5): there is NO MCP approve tool — the opt-in in-chat one (AP-MCP) was deleted,
because under the approval passphrase it would have been the one approval that skips it.

  * **explicit**       — you name the proposal id the model showed you. There is no "approve all",
                         and deliberately NO env-var auto-approve: an env var is a side door any
                         process can open silently, which is the opposite of a human decision.
                         The write decided is the write shown (a content change meanwhile refuses).
  * **shown in full**  — the tool, the target, and what would be written are printed BEFORE the
                         question, so the thing you approve is the thing you saw.
  * **passphrase**     — 0.0.30 TR-1 (J15): the person's APPROVAL PASSPHRASE, typed with echo off at
                         a terminal (`human_acts.require_person`). Off a TTY it FAILS CLOSED (P2).
                         There is no `--yes` and no `--actor`: no flag, env var, piped stdin or
                         process ancestry stands in for it, and the passphrase is never shown.
  * **single-use**     — the approval licenses exactly ONE commit of exactly the content you saw
                         (content-hashed), then it is burned.
  * **run-scoped**     — it belongs to the PIPELINE run it was proposed for, and expires on a
                         clock. RE-ENTRY: that is the run holding the approved approach / emitted
                         spec, NOT the MCP process that happened to be alive — so restarting the
                         server or going back to /brainstorm no longer kills an approval you just
                         gave (`mcp.consent._approval_run`).
  * **ledgered**       — who / when / which write / which hash, on the hash-chained audit ledger.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""
from __future__ import annotations

from ._common import add_command

import argparse
import os

from .. import MOKATA_DIR
from ._common import AuditLedger


def _root(path: str) -> str:
    """The repo whose proposals we are approving.

    Deliberately does NOT go through `_load_surface`: that exits(1) on a repo with no manifest, and
    `init` (and `stacks_install`) can be proposed against an UNINITIALIZED repo — refusing to
    approve it would make init the single tool the human could not gate. An initialized repo still
    gets the normal root-walk (so `mokata approve` works from a subdirectory); an uninitialized one
    falls back to the path as given, which is exactly where `init` staged its proposal."""
    from ..config import ConfigError, Surface
    from ..manifest import ManifestError
    try:
        return Surface.load(path).root
    except (ConfigError, ManifestError, OSError):
        return path


def _ledger(root: str):
    return AuditLedger.from_mokata_dir(os.path.join(root, MOKATA_DIR))


def cmd_approve(args: argparse.Namespace) -> int:
    """Approve ONE proposed durable write — or, with no id, list what is waiting on you."""
    from .. import approval
    from ..human_acts import actor, require_person

    root = _root(args.path)

    if getattr(args, "set_passphrase", False):
        return _set_passphrase(root)

    # `--list` is the road back for a human who lost the id, and it is the command mokata itself
    # EMITS (`awaiting.LIST_CMD`) from every propose-path result, from doctor, and from the
    # description contract on every gated write. A bare `mokata approve` lists too — the flag is
    # the spelling the product advertises, so the product must accept it.
    if args.list_pending or not args.proposal_id:
        return _list(root)

    p = approval.load(root, args.proposal_id)
    if p is None:
        print(f"error: no such proposal '{args.proposal_id}' — it never existed, expired, or was "
              f"pruned.")
        print("       Ask the model to re-run the write; it will show you a fresh proposal id.")
        return 1
    if p.status == approval.STATUS_USED:
        print(f"error: proposal '{p.proposal_id}' was already used — an approval licenses exactly "
              f"one write.")
        return 1
    if p.status == approval.STATUS_REJECTED:
        print(f"proposal '{p.proposal_id}' was rejected (by {p.approved_by or 'a human'}) — it "
              f"licenses nothing. Ask the model to re-run the write to see it again.")
        return 0 if getattr(args, "reject", False) else 1
    if p.expired():
        print(f"error: proposal '{p.proposal_id}' has expired. Ask the model to re-run the write.")
        return 1

    # Show the write IN FULL before asking. The thing you approve is the thing you saw.
    print("mokata · a durable write is waiting for your approval:\n")
    print(approval.render(p))
    print()

    if getattr(args, "reject", False):
        # 0.0.26 P38 — the NO, on the same bar as the yes: shown in full, ledgered. 0.0.30 TR-1: the
        # bar is the approval passphrase (J15), typed with echo off; nothing else answers it.
        print(f"To REJECT this {p.tool} write (it will not be written), type your approval "
              f"passphrase.")
        refused = require_person("reject", root=root)
        if refused:
            print(f"nothing was rejected — {refused}")
            return 1
        if _changed_since_shown(root, p):
            return 1
        res = approval.reject(root, p.proposal_id, actor=actor(), ledger=_ledger(root))
        print(("rejected: " if res.ok else "error: ") + f"{p.proposal_id} — {res.message}")
        return 0 if res.ok else 1

    if p.status == approval.STATUS_APPROVED:
        print(f"already approved (by {p.approved_by or 'you'}) — the model can redeem it once.")
        return 0

    print(f"To approve this {p.tool} write — it commits ONCE, then the approval is burned — type your "
          f"approval passphrase.")
    refused = require_person("approve", root=root)
    if refused:
        print(f"nothing was approved and nothing will be written — {refused}")
        return 1
    if _changed_since_shown(root, p):
        return 1

    res = approval.approve(root, p.proposal_id, actor=actor(), ledger=_ledger(root))
    if not res.ok:
        print(f"error: {res.message}")
        return 1

    print(f"approved: {p.proposal_id} — recorded to the audit ledger.")
    print(f"The model may now commit this ONE write by re-calling {p.tool} with "
          f"proposal_id={p.proposal_id}.")
    print("It is single-use and expires with this session — nothing to remember to turn off.")
    return 0


def _changed_since_shown(root: str, shown) -> bool:
    """The write decided is the write shown: a proposal whose content changed while the person was
    typing is refused (and said), never decided."""
    from .. import approval
    now = approval.load(root, shown.proposal_id)
    if now is None or now.content_hash != shown.content_hash:
        print(f"error: proposal '{shown.proposal_id}' changed while you were deciding — nothing was "
              f"decided. Run `mokata approve {shown.proposal_id}` again to see it as it is now.")
        return True
    return False


def _set_passphrase(root: str) -> int:
    """`mokata approve --set-passphrase` — set (or change: the old one is asked first) the approval
    passphrase. Typed with echo off, twice; never shown. Ledgered."""
    from .. import human_acts as H
    from ..prompt import real_terminal
    import sys
    if not (real_terminal(sys.stdin) and real_terminal(sys.stdout)):
        print("not set — the approval passphrase is typed at a terminal (stdin and stdout must be a "
              "terminal), never piped or passed as an argument.")
        return 1
    why = H.agent_origin()
    if why:
        print(f"note: this looks like an agent's shell ({why}) — if you are the person, go on; never "
              f"paste your passphrase into a chat.")
    state = H.passphrase_check(None, route="cli", root=root)
    old = None
    if state.set:
        old = H._read_secret("Current approval passphrase: ", None)
        if not old:
            print("not changed — no passphrase was typed")
            return 1
    elif state.reason and "no approval passphrase is set" not in state.reason:
        print(f"not set — {state.reason}")
        return 1
    print(f"Choose an approval passphrase: at least {H.MIN_LENGTH} characters, not all digits. "
          f"mokata never shows it and keeps only a slow hash at {H.passphrase_path()}.")
    new = H.read_new_passphrase()
    if new is None:
        print("not set — the two entries were empty or did not match")
        return 1
    try:
        got = H.set_passphrase(new, old, root=root)
    except H.HumanActError as exc:
        print(str(exc))
        return 1
    print(f"approval passphrase {'changed' if old else 'set'} — "
          f"{H._set_line(got['created_at'])}")
    return 0


def _age(seconds: float) -> str:
    m = int(max(0.0, seconds)) // 60
    if m < 1:
        return "just now"
    return f"{m // 60}h{m % 60:02d}m ago" if m >= 60 else f"{m}m ago"


def _list(root: str) -> int:
    """What is waiting on the human — id, tool, age, and the command that resolves it.

    READ-ONLY, and deliberately CONTENT-FREE. This is the one approve surface that asks for no
    passphrase, so unlike `mokata approve <id>` — which shows the write in full and takes the
    person's approval passphrase — its output may be pasted into a transcript. (An agent's tools
    cannot run it: hook lane 0 refuses `mokata approve` in every form, 0.0.30 TR-1; the agent learns
    what waits from the MCP tools' AWAITING blocks.) So it obeys the `awaiting` module's discipline
    exactly: ids, tools and commands, never `summary`, `preview`, or `target` (a memory write's
    target is `memory:<subject>` — the user's own words). The full write is one command away, at
    the human's terminal, where it belongs."""
    import time

    from .. import approval

    items = approval.pending(root)
    if not items:
        print("mokata · nothing is waiting on you ✓ — no durable writes are pending.")
        return 0
    now = time.time()
    # APPROVED-STILL-READS-AS-AWAITING — the row mark already told these apart, but the HEADING
    # counted them together and every row closed with "approve it with: mokata approve <id>". So
    # the one surface that knew the difference still asked an approved write's owner to decide it
    # again. Count and instruct by decision, from the same `p.approved` the mark reads.
    waiting, approved = _by_decision(items)
    if waiting:
        print(f"mokata · {len(waiting)} durable write(s) waiting for your approval:\n")
        for p in waiting:
            print(f"  {p.proposal_id}  {p.tool:16} awaiting your approval")
            print(f"    proposed {_age(now - p.created_at)} — "
                  f"expires in {p.expires_in(now) // 60}m")
            print(f"    see it in full and approve it with: mokata approve {p.proposal_id}")
            print()
    if approved:
        print(f"mokata · {len(approved)} write(s) you have ALREADY APPROVED — nothing more is "
              f"asked of you:\n")
        for p in approved:
            print(f"  {p.proposal_id}  {p.tool:16} APPROVED (redeemable once)")
            print(f"    proposed {_age(now - p.created_at)} — "
                  f"expires in {p.expires_in(now) // 60}m")
            print(f"    approved, not yet written — the model commits it by re-calling {p.tool}")
            print()
    return 0


def _by_decision(items):
    """(waiting-on-you, already-approved) — the ONE split, imported from `awaiting` so this surface
    and doctor's cannot disagree about whose move it is."""
    from ..awaiting import by_decision
    return by_decision(items)


def register(sub, common):
    p_approve = add_command(sub, "approve", group="pipeline", engage='Engage when a proposed write is waiting for a human yes: approve or decline a pending proposal by id with your passphrase, or list what is pending approval', not_='for reviewing code or a pull request (that is review), or for granting tool permissions in Claude Code', parents=[common],
        help="approve ONE proposed durable write (the human act an MCP tool cannot perform)")
    p_approve.add_argument("proposal_id", nargs="?", default="",
                           help="the proposal id the model showed you (omit to list pending)")
    p_approve.add_argument("--list", dest="list_pending", action="store_true",
                           help="list the writes waiting on you — id, tool and age, read-only "
                                "(the same as passing no id; this is the spelling mokata emits)")
    p_approve.add_argument("--reject", action="store_true",
                           help="REJECT the proposal instead (same passphrase; ledgered); "
                                "an approval not yet redeemed is taken back")
    p_approve.add_argument("--set-passphrase", action="store_true",
                           help="set (or change) your approval passphrase — typed with echo off, "
                                "never shown; every approval asks for it")
    p_approve.set_defaults(func=cmd_approve)
