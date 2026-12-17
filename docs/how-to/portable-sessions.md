# How-to: portable / shareable sessions (start here, resume there)

Your **session** is the work-in-flight: the resumable run checkpoint(s), the approved approach,
the emitted spec, and any in-progress brainstorm. It lives under **`.mokata/temp_local/`** — local
and gitignored, so by default it does **not** travel.

`mokata session` makes it portable. **push** packages the session into a **machine-path-free,
versioned, content-hashed, provenance-stamped** bundle and shares it under a tag; on another
machine (or for a teammate) **pull** re-hydrates it so **`mokata resume`** picks up exactly where
you left off.

On a **solo** repo the bundle is a file at **`.mokata/session-bundles/<tag>.json`** in the repo root
— outside `temp_local/`, so it travels with the repo (commit/sync it, or hand the file over). On a
**team-connected** repo it goes to the team's shared Postgres instead. No service is required for
the solo path.

## What a session bundle is

A **session bundle** is the portable form of that state: a single, self-contained file you can carry
to another machine or hand to a teammate, from which `mokata resume` continues the work. It is
**composed from existing primitives**, not a new state store: the run checkpoints
(`pipeline_run__<id>`), the brainstorm progress, the approved approach, and the emitted spec are all
read back through the same `StateStore` that the pipeline writes to. The bundle just collects,
packages, ships, and re-hydrates them.

It is a versioned JSON object (schema **v2**; see [Bundle versions](#bundle-versions)) carrying:

- **`state`** — the collected session keys, **machine-path-free** (absolute paths are stripped to
  basenames, so nothing machine-specific travels);
- **`repo_fingerprint`** — a deterministic, content-free signature of the *codebase* (its top-level
  layout), used to detect a cross-codebase pull;
- **`content_hash`** — a SHA-256 over the substantive payload — the schema, kind, fingerprint,
  run id, and state, plus (at schema v2) the transcript, meta, and cross-repo marker — *not* the
  provenance, so a re-push of the same session at a later time stays idempotent;
- **`provenance`** — author, source (a repo label, never a machine path), and created timestamp;
- **`resume`** — a small descriptor (run id, resume phase, done/total) so `list` reads well.

It is **deterministic**: the same `(session, tag, author, timestamp)` always produces the same
bytes. For how its gates work, see [governance & audit](../concepts/governance.md).

## Where the bundle travels — transports

The same bundle can ride more than one **transport** (`--to` on push, `--from` on pull); the byte
store changes:

| Transport | Where | Use it for |
|---|---|---|
| `local` | `.mokata/session-bundles/<tag>.json` | this machine / committing the file |
| `postgres` | a shared, owned DB table (`mokata_session_bundle`) | a **shared team store** — everyone pushes/pulls one place |

### The default is DERIVED from your repo's mode

You usually don't pass `--to` / `--from` at all. The transport is **derived from the repo mode**:
a **team-connected** repo pushes and pulls over **`postgres`**, a **solo** repo over **`local`**.
That way a teammate on a shared repo does not write a private local file while believing they
shared it. An explicit `--to` / `--from` value is always honored verbatim.

Two escape hatches:

- **`--file`** forces the **local file** transport regardless of mode — the explicit way to keep a
  bundle off the team DB on a team-connected repo.
- **mode resolution fails closed.** If the manifest is unreadable, mokata refuses rather than
  guessing `local` — *cannot determine repo mode … fix `.mokata/manifest.json` or pass an explicit
  transport / `--file`*.

!!! warning "`--to vault` / `--from vault` was REMOVED in 0.0.18 — and your bundles are fine"
    The vault session transport is gone. **Your bundles are still there.** Those bundles are the
    same JSON the `local` transport reads — the store was a directory, not a format — so:

    ```bash
    mv .mokata/vault/sessions/*.json .mokata/session-bundles/
    mokata session list                  # they are all there
    mokata session pull <tag>            # …and pull still asks first, verifies the hash and scans for secrets
    ```

    There is nothing to convert and no older mokata to install. `mokata session list` tells you
    unprompted if this repo still holds any, and names them; typing `--to vault` gets you that same
    answer rather than *"invalid choice"*.

    ⚠ The **design vault** at `.mokata/vault/` is a different thing and is **not** removed —
    `mokata vault list / search / pull / push` all still work. See
    [share a design vault](share-a-design-vault.md).

**Postgres is opt-in.** It reads its DSN from `MOKATA_SESSION_PG_DSN` (or the shared
`MOKATA_PG_DSN`) — never inline in the committed manifest. Its table (`mokata_session_bundle`) is
provisioned once by **`mokata team init`** (mokata runs no DDL at runtime, so the role you use
day-to-day needs no `CREATE` rights). With no `psycopg`, no DSN, or no provisioned schema it
**degrades clean**: a clear message naming the failure and its fix, and no crash. `psycopg` is an optional extra
(`pip install "mokata[postgres]"`); the core stays dependency-free.

**Project-scoped on a shared DSN (Stage 71a).** When several projects share one Postgres DSN, the
`postgres` transport is **scoped by project key**, so a tag like `auth` never collides across
projects and `session list` shows only the current project. Two clones of the **same** repo resolve
to the same key (via the git remote, or a pinned `settings.project.id`), so cross-machine resume
still works; `--all` / `--project` widen the listing. See
[Multi-project on one shared backend](multi-project-shared-backend.md).

## Save the session

```bash
mokata session save     # snapshot this session's in-flight state; `mokata resume` continues it
```

`session save` snapshots the in-flight session — brainstorm progress, the approved approach, the run
checkpoints — so it's **recoverable**. `session save` does not ask: it writes **local state under
`.mokata/temp_local/`** (the `session_save` MCP tool writes directly too; see [what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt)). The question
comes at the **share** step, `push`.

Nothing in flight yet → a friendly no-op (start a brainstorm/run first).

## Push the current session

```bash
mokata session push auth-refactor          # transport derived from the repo mode
# override it:               --to local       (a file in this repo)
#                            --to postgres    (the shared team store; needs a DSN)
#                            --file           (force the local file, whatever the mode)
# optionally: --run <id> (scope to one run; default: every recorded run)  --author alice
```

Pushing is a **durable write**: a **secret** anywhere in the
session is refused by the secret scan (an approval does not lift it), and then `mokata session push`
asks you to confirm (`--yes` answers the question). The push is recorded in the audit ledger. The bundle is **machine-path-free** (absolute paths are stripped so it
travels), carries **provenance** (author, source, created) + a **content hash**, and a **repo
fingerprint** used to catch a cross-codebase pull.

No session in progress → a friendly no-op (nothing to package).

### The three share flags

| Flag | What it does |
|---|---|
| `--save-first` | **snapshot, then bundle** — one atomic action, so there is no gap between the session you're looking at and the one you share |
| `--allow-in-progress` | consent to share **unfinished thinking** — a brainstorm with no approved approach |
| `--requirements-only` | bundle **only the distilled requirements** (the original ask + goal + constraints + requirement lines) as a **cross-repo handoff** — no approaches, no approval, no transcript |

Sharing unfinished thinking is a decision you make with a flag. Push an unapproved
brainstorm with no flag and it **refuses**:

```text
session: refusing to share an in-progress session (in-progress: 6 answered turns, no approved
approach) — re-run with --allow-in-progress to share unfinished thinking (or --requirements-only
to share just the distilled requirements).
```

A completed session (an approved approach, or a spec/checkpoint) needs no flag at all.

`--requirements-only` is the other way to say yes — and it's the one for handing work to a
**different codebase**: because it carries only the requirements, the cross-codebase fingerprint
check below is **replaced by an origin label** the receiver sees at the gate ("captured in
`<repo>` — cross-repo by design").

```bash
mokata session push auth-refactor --save-first                       # snapshot + share, atomically
mokata session push spike --allow-in-progress                        # share the thinking so far
mokata session push auth-reqs --requirements-only --file             # hand the requirements over
```

### Re-pushing a tag

Re-pushing the same tag:

- **identical session** → a no-op (reported, nothing written);
- **changed session** → **refused** unless you pass `--force` (which overwrites the bundle).

## List what's shared

```bash
mokata session list      # spans local (+ shared Postgres when a DSN is set)
                         # each row: tag @transport · resume point · author · date
```

## Pull and resume on the other side

Sync the repo (or copy the bundle file) to the other machine, then:

```bash
mokata session pull auth-refactor                         # transport derived from the repo mode
mokata session pull auth-refactor --from local            # force the local file store
mokata session pull auth-refactor --from postgres         # pull from the shared team store
mokata session pull auth-refactor --into /path/to/clone   # or target another repo
mokata resume                                             # continues from the bundle's resume point
```

Because the bundle is **untrusted on pull**, `mokata session pull` asks you to confirm
(`--yes` answers the question), scans for secrets again, and:

- the **content hash is verified** — a corrupted bundle is caught, not served;
- a **cross-codebase mismatch** (the bundle came from a different repo than the target) is
  **surfaced** and *not* applied unless you pass `--force`:

    ```text
    'auth-refactor' was captured on a DIFFERENT codebase (repo fingerprints differ) — re-pull with
    --force to apply it here anyway, or pull into the matching repo. Nothing was hydrated.
    ```

- a **missing or corrupt bundle** is a clean error, not a crash;
- the **approach approval does not cross machines** (below).

The same pull path is used for the shared Postgres store.

### What crosses, and what doesn't

The **approval of an approach is yours to give, on your machine**. So on pull the approval is
**stripped**: the approved-approach record is dropped, the brainstorm's approved flag is cleared,
and a line is appended to the record —

```text
imported: approval not transferred — re-approve on this machine (HARD-GATE)
```

— so an approach approved before the push arrives **unapproved**, and re-earns approval here.

Be precise about the scope of that claim:

| | Crosses? |
|---|---|
| the **approved approach** | **no** — stripped on pull; re-approve here |
| the **emitted spec** | **yes**, intact — it is *not* de-approved |
| the brainstorm turns / run checkpoints / provenance | yes — that's the point of the bundle |
| **write proposals**, **gate overrides**, **TDD red/green state** | **not bundled** |

### Bundle versions

The bundle schema is **v2**. A **v1 bundle still pulls fine** (back-compat — an old bundle is not
orphaned). A bundle **newer** than the mokata reading it is **refused**:

```text
session bundle is schema v3 but this mokata reads up to v2 — upgrade to pull it (refusing to
silently drop its newer sections)
```

## Rename a session (a name you chose, not a hash)

Refer to work by a human-friendly name. Renaming asks you to confirm where it writes (`--yes` answers the question):

```bash
mokata session name explore auth-refactor       # rename the tag
# --force ONLY to overwrite a colliding name; --to picks the transport
```

It's **idempotent** (renaming to the current name is a no-op), a name **collision is refused**
unless `--force`, and **provenance is preserved** (the original author/source/created stay, plus a
`prior_names` trail) — the content-hash is untouched, so the session itself is unchanged. The name
is what `push` / `pull` / `resume` and the status badge read.

## In Claude Code

The same flow is one step from the slash commands `mokata setup claude` wires:

```text
/session push auth-refactor
/session list
/session pull auth-refactor
/session name explore auth-refactor
/resume
```

The MCP tools mirror the CLI: `session_list` is read-only (and spans transports), and
`session_push` / `session_pull` / `session_name` stage a proposal — they hand back a
`proposal_id` and write nothing until you approve it with `mokata approve <id>` (bare
`mokata approve` lists what's waiting), while `session_save` writes directly. Each carries a `transport` argument
(`local` | `postgres`), defaulting to the mode-derived one; an unreachable remote
returns a clean `unavailable` status.

See also [share a design vault](share-a-design-vault.md) and
[the pipeline & gates](../concepts/pipeline.md).
