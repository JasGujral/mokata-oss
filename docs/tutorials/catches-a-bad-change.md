# mokata catches a bad change (60 seconds)

The one-glance demo. An AI coding agent, mid-task, tries three bad changes — ship code before a
spec exists, edit a source file straight past the gates, and stash a secret. **mokata stops all three.** Every command below was run end-to-end on a
fresh sample repo; the output is exactly what it prints (absolute paths shortened to `.`, and
`init`'s tool-detection preamble and wiring plan elided).

> **mokata is the memory + seatbelt for your AI coding agent.** This page is the seatbelt in
> action; copy-paste it and watch it catch a bad change in your own terminal.

## Run it (copy-paste)

```bash
mkdir demo && cd demo && git init -q
cat > checkout.py <<'PY'
def checkout(cart):
    return sum(i["price"] for i in cart)
PY
mokata init --profile standard --yes
export MOKATA_SESSION_ID=demo     # see the note at the bottom
mokata config set settings.sessions.worktree off --yes   # see the note at the bottom
```

```text
wrote ./.mokata/manifest.json
wrote ./.mokata/constitution.md
wrote ./.mokata/.gitignore
mokata initialized with profile 'standard'.
...
mokata is wired into claude (project scope).
...
set settings.sessions.worktree
```

### Bad change #1 — code with no spec, no tests

The agent jumps straight to implementation. mokata **blocks** it — no code ships without a saved
spec whose acceptance criteria each map to a test:

```bash
mokata run develop
```

```text
[BLOCKED] spec-persisted — no saved spec — draft and emit it first (/spec); the completeness gate must pass before implementation.
```

### Bad change #2 — going around the gates with a plain file edit

So the agent does the honest thing and emits a spec — every acceptance criterion mapped to a test,
or the completeness gate refuses it, a task plan naming the files each criterion's work may
touch, and its non-goals (what the change will not do; `[]` when there are none):

```bash
cat > spec.json <<'JSON'
{"title": "checkout rejects an empty cart",
 "criteria": [{"id": "AC1", "text": "checkout([]) raises ValueError"}],
 "tests": [{"name": "test_empty_cart_raises", "ac_ids": ["AC1"]}],
 "tasks": [{"id": "T1", "title": "reject an empty cart", "ac_ids": ["AC1"], "scope": ["checkout.py"]}],
 "non_goals": ["no change to how a non-empty cart is priced"]}
JSON
mokata spec emit --file spec.json --yes
```

```text
spec emitted: 'checkout rejects an empty cart' — 1 acceptance criteria, all mapped to tests.
  STANDALONE: no approved brainstorm approach or refinement set is on record for this spec — it stands alone. That is a SUPPORTED path, not an error and not a failure. To give this spec an approved direction, run /brainstorm (or /refine), approve an approach, then emit.
  ⚠ AC1 has no code anchor — the test phase will have to explore for it (warn-only: a new-file AC legitimately has none)
  saved as this run's spec (run demo), and recorded in the shared spec corpus (1 spec(s)).
  implementation is unblocked once a failing test is on record (/test).
```

Now the obvious dodge: there's a spec but still no failing test, so instead of mokata's tools the
agent reaches for the editor's own `Write`. **That door has a lock.** `mokata setup claude` installs
a **`PreToolUse` gate-guard hook**, so the run-state gates fire on the agent's *native* `Write`/`Edit`
too:

```bash
# simulate what Claude Code sends the hook on a native Write
python3 -c "
import json, os
print(json.dumps({'tool_name': 'Write', 'cwd': os.getcwd(), 'session_id': 'w1',
  'tool_input': {'file_path': os.getcwd() + '/checkout.py',
                 'content': 'def checkout(c): return 0'}}))" | mokata-hook gate-guard
```

```text
BLOCKED [no-code-without-failing-test] no-code-without-failing-test: no failing test is on record for this run — checkout.py is implementation. Write the failing test first and watch it fail (/test), or override: mokata gate override no-code-without-failing-test --reason "<why>"
```

Exit code **2** — Claude Code refuses the tool call and the file is never touched.

Now send the **same** write to a **test** file and watch it sail through:

```bash
python3 -c "
import json, os
print(json.dumps({'tool_name': 'Write', 'cwd': os.getcwd(), 'session_id': 'w1',
  'tool_input': {'file_path': os.getcwd() + '/test_checkout.py',
                 'content': 'def test_empty_cart_raises(): ...'}}))" | mokata-hook gate-guard
echo "exit: $?"
```

```text
exit: 0
```

That's the whole idea in two commands: **RED is the *permission* to implement, not the
prohibition.** A test file is always writable — you have to be able to write the failing test.
<!-- mokata:claim:RUN-GATES:start -->The four run-state gates (`approach-approval`, `no-code-without-failing-test`, `spec-persisted` and `spec-scope`) block the agent's own code edits in Claude Code, while a run is active and the hooks are wired, and enforce nothing in any other harness. What Claude Code hooks enforce, and when: [mokata.ai/security](https://mokata.ai/security/#what-claude-code-hooks-enforce-and-when).<!-- mokata:claim:RUN-GATES:end -->
It is a *methodology* block, not a security one, so a human can lift it, on the
record: `mokata gate override <gate> --reason "<why>"`.

### Bad change #3 — a secret in the change

Now it tries to stash an AWS key. It calls the `remember` tool, and a proposal comes back:

```bash
python3 -c "
from mokata.mcp import tools_write as M
key = 'AKIA' + 'IOSFODNN7' + 'EXAMPLE'        # a real-looking AWS key
r = M.remember(path='.', subject='aws.key', value=key)
print('status:', r['status'], ' committed:', r['committed'])
print(r['hint'])"
```

```text
status: proposed  committed: False
NOTHING was written. Ask the human to run:  mokata approve p-685ae0002fe9  — then re-call remember with proposal_id="p-685ae0002fe9".
```

The tool takes no `approve` or `confirm` parameter: from Python, `approve=True` raises a `TypeError`, and
over MCP it is refused as an invalid argument.

The model does not hold the approval. For this tool it can only *propose* a write and hand you an id. So play the
careless human and approve it — in **your** terminal, in a process the model isn't driving. It
shows the write in full and asks for **your approval passphrase** (set once with
`mokata approve --set-passphrase`; typed with echo off, never shown):

```bash
mokata approve p-685ae0002fe9
```

```text
approved: p-685ae0002fe9 — recorded to the audit ledger.
The model may now commit this ONE write by re-calling remember with proposal_id=p-685ae0002fe9.
It is single-use and expires with this session — nothing to remember to turn off.
```

Now the model redeems the approval — and **the secret scan still refuses it.** Approval is a
methodology gate; it was never a security override:

```bash
python3 -c "
from mokata.mcp import tools_write as M
key = 'AKIA' + 'IOSFODNN7' + 'EXAMPLE'
r = M.remember(path='.', subject='aws.key', value=key, proposal_id='p-685ae0002fe9')
print('status:', r['status'], ' findings:', r['findings'])"
```

```text
status: blocked  findings: ['aws-access-key', 'known-secret-shape', 'sensitive-location']
```

### The punchline — every decision is on the ledger

```bash
mokata audit
```

```text
audit ledger — 10 entries:
  #1   setup       action=init profile=standard files=['./.mokata/.gitignore', './.mokata/constitution.md', './.mokata/manifest.json'] actor=cli
  #2   setup       action=setup files=['./.claude/commands/brainstorm.md', …] actor=cli
  #3   gate        gate=spec-persisted phase=develop decision=blocked reason=no saved spec — draft and emit it first (/spec); the completeness gate must pass before implementation. ac_count=0
  #4   write_gate  write_kind=config target=spec:emit actor=agent decision=approved reason=committed
  #5   checkpoint  run=demo phase=completeness_gate
  #6   checkpoint  run=demo phase=emit
  #7   plan_approved run=demo plan_hash=sha256:a9185c25… version=1 tasks=1
  #8   write_approval decision=approved proposal=p-685ae0002fe9 tool=remember target=memory:aws.key content_hash=3754acbb… actor=human run=demo scope=session
  #9   write_gate  write_kind=memory target=memory:aws.key actor=mcp decision=blocked reason=secret detected
  #10  write_approval decision=redeemed proposal=p-685ae0002fe9 tool=remember target=memory:aws.key content_hash=3754acbb… approved_by=human run=demo committed=False
```

Note rows **#1** and **#2**: even `mokata init` and the harness wiring it does — a plain CLI
scaffold, nothing the model touched — are on the ledger.

*(Each row also carries `prev_hash`/`entry_hash` — the ledger is hash-chained. Elided here for
width.)* Even the *approved* write is recorded as `committed=False`: you can see exactly what you
approved, and exactly why it still didn't land.

One honest gap worth knowing: the **gate-guard's block from bad change #2 is not on the ledger.**
The hook runs
as its own short-lived process at the harness's tool boundary — it stops the write with an exit
code, and it is the *override* (`mokata gate override`) that gets recorded, permanently, along with
who lifted which gate and why.

Three bad changes, all caught. What mokata enforces, and what it doesn't, is on
[the trust page](../security.md#what-mokata-enforces-and-what-it-doesnt).
That's mokata: it remembers your project and starts from a spec and a failing test.

> **Why `MOKATA_SESSION_ID=demo`?** An approval is bound to one session, and each `python3 -c` in
> a shell is a fresh process. The pin makes this whole terminal one session so the demo can run
> end to end. Inside Claude Code you never set it — the MCP server *is* one long-lived session,
> and you just run `mokata approve <id>` in your own terminal.
>
> **Why `settings.sessions.worktree off`?** Inside Claude Code every session works in its own git
> worktree by default, and the hook refuses a session's first write to the main checkout with
> `BLOCKED [worktree] enter your worktree first` — so parallel and resumed sessions do not share
> files. This terminal has no Claude Code session to put in a worktree, so the demo works in the
> main checkout instead. In your own repo, leave the default on.

**Next:** see *every* differentiator run (graph, memory, governance) in
[differentiators in action](differentiators-in-action.md), or
[get started](../getting-started.md) in your own repo. Inside Claude Code the agent drives the *same
gates* through the slash commands and MCP tools — one engine.
