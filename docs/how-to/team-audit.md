# Team audit / shared activity log — shared OR local, conflict-free

Your audit ledger records gate decisions, tool calls and writes — who did what
across the governed brain. By default that log is **local**. A team can *optionally* make it
**shared** so everyone sees the team-wide who-did-what and why — on the team's **own** storage.

!!! note "Where a shared log lives"
    A *shared* team log lives on **your team's own managed Postgres** (Supabase / Neon /
    Amazon RDS — just a connection string, the same BYO DB as [team setup](team-setup.md)).
    mokata stores only the *name* of the environment variable that holds the DSN, not the DSN
    itself. What can leave your machine, and when, is listed in
    [what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt).

## Local is the default

Do nothing and your audit log stays **local** (`.mokata/…/audit/ledger.jsonl`), exactly as before:

```bash
mokata audit             # the local, append-only ledger
mokata audit --why       # a readable what + decision + why timeline (bounded)
```

## Opt in to sharing

Sharing is **opt-in**. Turn it on in the committed config, and name the
environment variable that holds your team's DSN (the same variable [team setup](team-setup.md)
uses, so memory, sessions, and audit resolve the same DB out of the box):

```bash
mokata config set settings.audit.shared true            # opt in (asks, or takes --yes)
mokata config set settings.audit.dsn_env MOKATA_PG_DSN  # the env-var NAME only (never the DSN)

export MOKATA_PG_DSN='postgresql://…@your-managed-host/db'   # the DSN lives in your env
pip install 'mokata[postgres]'                               # the optional driver

mokata team init      # provisions the shared schema (once, by one person) — see team setup
```

The shared log lives in a mokata-owned table that **`mokata team init`** provisions. Runtime commands
run no DDL (only `team init` does), so publishing needs **no `CREATE` rights** — a DML-only role with
`SELECT, INSERT` on `mokata_audit_log` is enough, and revoking `UPDATE`/`DELETE` makes the log
**append-only by grant**. (Already ran `team init` for team mode? Then you're done — memory,
sessions, and audit share the one schema.)

## Publish your entries — `mokata audit --share`

```bash
mokata audit --share          # asks you to approve publishing your new entries
mokata audit --share --yes    # scripted / non-interactive: --yes answers the question
```

Publishing sends data to the shared store you configured, so the command asks first:

- **Asks first** — at a terminal you approve the publish; if you decline, nothing is published to the shared log.
  `--yes` answers the question, and an agent with a shell can pass it too.
- **Standing consent is optional** — `mokata audit --consent grant` lets later publishes go out
  without asking each time; `--consent show` says whether it is on and `--consent revoke` turns it
  off. The secret scan still runs on every publish.
- **Secret-scanned** — a secret anywhere in the payload is refused, even when you approve it.
- **Append-only + per-actor + namespaced** — each entry becomes its **own** row tagged with **who**
  (the actor) and the **repo namespace**. Two teammates publishing at the same time each get their
  own rows and do not overwrite each other.
- **Idempotent** — only your *new* entries publish; re-running when nothing changed is a clean no-op.
- **The DSN secret is not stored** — only the env-var name lives in the manifest.

Attribution (**who**) comes from `MOKATA_ACTOR`, else `USER` / `USERNAME` — mokata adds no auth
system of its own; it records who published.

## Read the team-wide log — `mokata audit --team`

```bash
mokata audit --team              # who-did-what / why across ALL teammates (a read)
mokata audit --team --tail 20    # bounded to the most recent entries
```

The read **spans the shared log** for this repo — every actor's entries, oldest first, each line
prefixed with who did it. It only reads the shared log; it does not change your local ledger.

## Inside Claude Code

Everything is reachable in-harness (no dropping to a terminal):

- **`audit`** MCP read tool with **`team=true`** → the shared team-wide who-did-what.
- **`audit_share`** MCP **write** tool → publish your entries. It stages a proposal: you get a
  `proposal_id`, and nothing is published until you run `mokata approve <id>` in your terminal,
  which asks for your approval passphrase.

## Degrade-clean

No driver installed, no DSN exported, or a shared schema that isn't provisioned yet? Sharing and the
team read **stay local** with a message that **names the failure and its fix** (`mokata doctor` also reports
what fell back to a floor this session):

```text
shared audit unavailable (… needs a DSN in $MOKATA_AUDIT_PG_DSN / $MOKATA_PG_DSN …) —
your log stays LOCAL (degrade-clean). Export $MOKATA_PG_DSN and `pip install 'mokata[postgres]'`
to publish.
```

## What you get

Shared visibility into your team's **own** governed activity — who set which guardrail, which gates
fired, what was shipped. It is your data, on your storage, and reversible (turn sharing off with
`mokata config set settings.audit.shared false`).
