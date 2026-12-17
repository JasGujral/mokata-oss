# Concept: memory (default-on, self-healing)

Memory is a native part of mokata — **on by default**, not an add-on. There are three
individually-toggleable types. Which memory writes ask and which write directly is listed in [what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt).

## The memory triad (C1/C2/C3)

| Type | What it holds |
|---|---|
| `persistent` | project facts / conventions |
| `decision` | project decisions ("why we did X") |
| `episodic` | past conversation turns (searchable) |

Each item carries provenance, a TTL (`expires_at` / `valid_for`), and
`supersedes`/`depends_on` edges; status is `active` / `superseded` / `stale`.

## Typed memory — the project "brain" (Stage 36)

On top of the storage type, each item carries a first-class **`kind`** — the institutional
knowledge a team wants mokata to honour, captured via the guided **`/onboard`**
([how-to](../how-to/capture-project-rules-and-context.md)) and stored **structured, not
verbatim** (the LLM distils, types, normalises, and dedups the input):

| kind | holds | surfaced |
|---|---|---|
| `rule` | hard rules | **always-on** (briefing every run) |
| `guardrail` | safety/quality constraints | **always-on** |
| `best-practice` | recommended patterns | **JIT** (when relevant) |
| `context` | domain facts / formulas | **JIT** |
| `reference` | distilled doc key-points + source | **JIT** |

See the whole brain grouped by kind with `mokata memory [--kind <k>]`, and update any entry —
asks first (or takes `--yes`), routed through self-healing — with `mokata memory edit <subject>`.

**Frugal surfacing (P11) is the point.** Only `rule`/`guardrail` go **always-on**, injected
into the SessionStart briefing within the rules **line budget** — if more are captured than
fit, the most relevant are shown and the rest flagged (`mokata memory --kind rule`); the budget
is not exceeded. `context`/`reference`/`best-practice` are retrieved **just-in-time** — only
the entries relevant to the task in play, not the whole corpus. More captured knowledge, not
more tokens per run.

## Pluggable backends (C4) — storage only

Chosen through the router (`memory_store`): **SQLite** (default, stdlib, the guaranteed
floor) or **Postgres** (a shared database — below). Storage only — the memory *logic* is
mokata's own. When a richer backend isn't reachable, selection degrades to the SQLite floor.

> **REMOVED in 0.0.18: Obsidian and native-memory.** The **Obsidian** markdown-vault backend and
> **native-memory** (an adapter delegating to an injected client) were deprecated in 0.0.15 and
> are **gone**. **Your Obsidian vault is still a directory of
> markdown files** on disk. A repo whose manifest still names one is told so: it
> **refuses loudly** where there is data behind it (naming the vault and the remedy) rather than
> serving an empty store, and says so once per repo where there is not. To bring the items
> across, run the migration under the last release that shipped it —
> `pip install 'mokata==0.0.18'`, `mokata migrate obsidian`, then upgrade again — or drop it with
> `mokata config set memory_store sqlite`. See
> [configure storage backends](../how-to/configure-storage-backends.md#obsidian-and-native-memory-removed-in-0018).

### Shared team memory — Postgres (mokata owns the schema)

Point a whole team's mokata at one **Postgres** DSN and everyone reads/writes the **same
memory store, live**: a new teammate inherits the team's decisions and conventions
immediately, and one person's update is seen by all. mokata **owns the schema** (it creates
its own namespaced **`mokata_memory`** table and implements full CRUD), so this is a real
managed store, not a pass-through — and the dedicated name means mokata can share a database
with an app that has its own `memory` table without colliding.

> **Migration note:** before 0.0.1 the table was the generic `memory`; it is now `mokata_memory`.
> If you ran an early build against a shared Postgres, rename it once —
> `ALTER TABLE memory RENAME TO mokata_memory;` — or let mokata create the new (empty) table and
> `mokata memory migrate` your items into it. Writes to the shared store carry provenance (who/when/source), and two clients disagreeing
surface a **contradiction** (the self-healing old→new diff) rather than merging.

It's **opt-in**: a remote store is only used when you wire it, the DSN comes from
an **environment variable** (`tools.postgres.config.dsn_env`, not inline in the committed
manifest), the adapter is trust-dialed, and if `psycopg` (the optional `mokata[postgres]`
extra) is absent or the DB is unreachable it **degrades to the SQLite floor**. What can leave the
machine is listed in [what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt). The same `MemoryBackend` contract generalizes to any database. See
[configure storage backends & paths](../how-to/configure-storage-backends.md).

### Back up & restore — `memory export` / `memory import`

This is the **backup** surface, **not** a sharing channel — cross-repo/team sharing is the
team Postgres above and nothing else.

`mokata memory export` writes a **committable**, human-readable JSON **backup** you own —
by default a UTC-timestamped `.mokata/backups/memory-<UTC>.json`, so successive backups
do not overwrite each other — carrying the active items **with provenance**; it only reads the
source. `mokata memory import <file>` is a **restore that asks first** (`--yes` answers): it
previews (counts + a keys-only sample), dedups, adds new items, and routes a conflicting fact
through the self-healing old→new surface, preserving
provenance. Every restored item lands through the `WriteGate` and is secret-scanned on
ingest, so a round trip is content-identical. The backup
is a file you keep, not a mokata service. (MCP: `memory_export` / `memory_import` stage a
proposal.)

> **Removed channel (0.0.18).** The legacy `memory-share.json` **channel** is gone — the
> filename no longer means anything special, so writing a backup there is an ordinary export and
> warns about nothing. **Your file stays where it is.** A `memory-share.json` *is* a mokata memory
> backup, so restore it the normal way: `mokata memory import --file <path>`. No downgrade and no
> migration command — `mokata migrate memory-share` now says so and points at that file.

### Move the store — `memory migrate`

`mokata memory migrate --to <backend>` ports the **live store** between `sqlite` / `postgres` /
`pgvector` — e.g. your local SQLite onto the team's shared
Postgres (the on-ramp to the live store above). It asks first (`--yes` answers), is **idempotent** (re-run
upserts by id), and **non-destructive** (the source stays unless you add `--drop-source`, which
asks separately); if the destination can't be built it reports and writes nothing. Where `export/import` backs the store up to a *file*, `migrate` moves the
*store* between databases.

Distinct from it, `mokata migrate <channel>` — `vault` — is the **one-time
migration off a deprecated channel** into the canonical shape. See
[the CLI reference](../reference/cli.md).

## Tiered retrieval — lexical → graph → semantic

`recall_relevant(query)` pulls the memory *relevant to the task*, not the whole corpus (P11),
by fusing up to three tiers into one ranked, top-k result with a deterministic ordering:

1. **lexical** — a **real search engine, ranked in the database**: SQLite **FTS5 + `bm25()`**,
   or Postgres **`tsvector` + `ts_rank()`** — one ranked SQL query returning top-k, not a
   Python scan over the whole store. Where a backend can't rank in SQL (or `sqlite3` was built
   without FTS5), it **degrades honestly** to **Jaccard** keyword overlap — the always-present
   zero-dep floor — and says so. `mokata doctor` prints which engine is actually ranking you
   (`fts5` / `tsvector` / `jaccard`), so the tier is named.

> 🔴 **Known limitation — the SQLite FTS5/BM25 tier currently ranks *worse* than the Jaccard
> floor it replaced on a large store, and it still does in this release.** `normalize_lexical_scores`
> scales each engine's scores against the best score *in its own result set*, which flattens exactly
> the gap that would have ranked a mid-pack answer. Measured on a 100,000-item benchmark against the
> Jaccard floor — same probes, same code, only the corpus size differs — the FTS tier is
> **−5.6pp recall (0.5000 → 0.4444)** and **−10.8pp MRR@10 (0.8334 → 0.7258)**. At 5,000 items the
> same comparison loses **no** recall and only −3.3pp MRR, so a small store hides more than half of
> it. First disclosed in the **0.0.16** notes and still unfixed: 0.0.17 and 0.0.18 each shipped no
> ranking work, and neither does the release you are reading. The repair is rank-preserving
> normalization rather than a constant to tune. **If you run a large
> store and your lexical results look mis-ordered, this is why.**
2. **graph-proximity** — a code-graph-keyed boost that is **live by default**: when a memory
   store is built from a repo, it auto-wires the [knowledge layer](knowledge.md), so an item
   referencing a symbol the **code graph confirms** is real and related to the query is lifted.
   It keys on an **adopted** graph specifically: on either floor — the embedded AST floor or
   grep — the tier contributes nothing and lexical + semantic hold. A graph that
   *errors* mid-recall is reported rather than looking like a graph that simply found no
   anchor.
3. **semantic** — embedding similarity (the top tier), via a **vector backend** (pgvector —
   mokata owns the `mokata_memory_vectors` schema and queries the index, no full-store scan)
   or, for any other backend, the embedding **stamped on each item at write time**.

The **embedder is a pluggable seam** wired by `settings.memory.embedder`, and the tier is
**opt-in**: with **no embedder configured the semantic tier is simply OFF** and lexical
(+ graph) still work. Two embedders ship:

- **`hashing`** — deterministic, local, dependency-free. It works with **zero deps and no
  network**, and mokata says plainly that it is **token-hash overlap, *not* meaning**.
- **`model2vec`** — the blessed extra, `mokata[embeddings]` (static embeddings, numpy-only,
  no torch, CPU-fast, ~30MB, runs locally, no API key). This is what makes semantic recall
  *actually semantic*.

**The extra is installed by you.** The install is your consent:
`uv tool install "mokata[full]"` (or `mokata[embeddings]`) fetches it, and
`mokata setup claude --mode memory|full` only **detects** it, switches the tier on and **warms
the model** (a ~30 MB one-time download; when that is blocked, setup and `mokata doctor` say
why — offline, proxy, TLS). Setup never installs anything itself; when the package is missing it
prints the one install line for your installer. The interactive onboarding wizard still
**asks once** (fail-closed off a TTY, a decline remembered). `--mode seatbelt` structurally never
touches it. `settings.memory.embedder = auto` then picks the extra when it is usable and
**falls back to hashing** when it isn't.

Vectors from two different embedders are not comparable, so a vector index is **stamped** with
the embedder that built it; a mismatch **refuses** rather than ranking nonsense, and the way
out is the previewed **`mokata memory reembed`**, which asks first (it shows the item count and
both embedder ids before writing anything).

Degrade-clean end to end: no `psycopg` / no `pgvector` / no embedder / a model that won't load
⇒ semantic absent (or downgraded to hashing, with the reason). Frugal: embeddings are computed **once, on the write**;
recall embeds only the query and returns only the top-k.

`mokata doctor` prints the **retrieval stack** — the semantic and lexical engines actually
ranking your recall, each with an honest label — so a hashing+jaccard install is a supported,
legible configuration.

### Explainable retrieval (Stage 59)

Every recall hit carries a short, deterministic **"why it surfaced"** phrase so a surfaced
memory is not a black box — it names the strongest signal that pulled the item in plus its
kind:

| phrase | what pulled it in |
| --- | --- |
| `[context] matched "auth"` | a lexical keyword overlap (the JIT floor) — names the query token |
| `[reference] semantically near your query` | an embedding neighbour (semantic tier) |
| `[context] graph-anchored "load"` | a code-graph anchor (graph tier) — names the matched anchor |
| `[guardrail] always-on (project guardrail)` | an always-on rule/guardrail, injected (no query) |

It's pure and reads only (no LLM, no wall-clock, no stat bump beyond the existing recall
instrumentation) and **frugal** — one short phrase per hit, so the top-k/no-corpus-dump bound
still holds. Threaded through `recall_relevant` (`RetrievalHit.explain(query)`) and `jit_recall`
(`explain_recall(query, hits)`); inside Claude Code, `recall(query=…)` returns each hit with its
`why`.

## Confirming writes (C6)

The write API takes a `confirm` callback or an `assume_yes` flag; a declined write commits
nothing. Which memory writes go through that question is listed in [what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt).

## Grounded writes — citations must resolve

A learning that cites code is checked **before** it is stored. Every citation must resolve
against the repo, or the write is **refused** and the refusal names the unresolved citation —
nothing is written and no approval is requested:

| Citation | Where it comes from | How it is checked |
|---|---|---|
| a path (`src/a.py`, `src/a.py:120`, `docs/x.md#L3-L9`) | `about_code`, or a relative path in the value | the file exists inside the repo; a line anchor is within the file |
| a commit (`commit 3f2a91c`) | the value, or `retire_when: after:<sha>` | `git cat-file --batch-check` — one call for all of them |
| a symbol (`BillingService.refund`) | `about_code`, or `retire_when: removed:<symbol>` | the adopted code graph, when one is adopted; otherwise accepted and the basis says **not verified** |
| a link (`https://…`) | the value | well-formed only — mokata does not fetch it |

The check costs one stat, line count or graph lookup per citation and does not walk the repo, so it
stays fast on large repositories. In prose only unambiguous forms count as citations — a relative
path with a `/` and a source suffix or a line anchor, a hex id after `commit`/`sha`/`rev`, a URL —
so ordinary text such as "a/b testing" is not mistaken for one. Episodic conversation turns are
records of what was said and are not grounded.

Text inside `<private>…</private>` is **excluded** from what is stored (replaced with a visible
marker) before the secret scan and the approval prompt; an unbalanced tag refuses the write. The
secret scan still refuses any credential that was not tagged.

### Overlap — update, don't duplicate

Before a write lands, mokata scores it against existing entries on five dimensions: kind,
subject, value, shared citations and scope. At **4–5/5** the write **updates the existing entry
in place** (the approval prompt says so and shows both); at **2–3/5** it lands as a new entry and
the prompt suggests consolidating. At least one of subject, value or citations has to match —
kind and scope alone never count. Either way the prompt shows what will happen.

### `retire_when` — when a learning should be retired

A learning can carry **expiry predicates**, checked like any other citation when it is written:

- `deleted:<path>` — the file is gone;
- `removed:<symbol>` — the code graph no longer resolves the symbol;
- `after:<commit>` — the commit is now in `HEAD`'s history;
- `date:<YYYY-MM-DD>` — the date has passed.

When one fires, the learning surfaces as a `retire_due` proposal. Resolve it with one **refresh
verb**, each asking for approval (`mokata memory refresh` asks or takes `--yes`; over MCP `apply_proposal` stages a proposal):

- **keep** — still true; drop the fired predicate;
- **update** — rewrite it in place (grounded again);
- **consolidate** — fold it into another entry;
- **replace** — a new learning supersedes it;
- **delete** — remove it (the audit ledger and git history keep the record).

Nothing is retired automatically, and a predicate mokata cannot evaluate (no graph, an unknown
commit) does not fire.

## Self-healing by surfacing (C5)

mokata *detects* contradictions (two active items, same subject, different value) and
staleness (elapsed TTL) and **surfaces** each as an old → new diff for you to **approve /
edit / reject**. The default is no change. Detection writes
nothing — only an explicit `apply` changes anything.

```bash
mokata memory          # active items, read/write ratio, pending heal proposals
```

## Consolidation (C7) — proposal-only

A pass that **proposes** merges (duplicates), summaries (episodic clusters), and prunes
(already-stale items) — and does not apply them itself. Each proposal is an old → new diff,
approved like C5 and logged to the audit ledger.

## Per-type toggles (C9) & instrumentation (C8)

`settings.memory.{persistent,decision,episodic}` toggle types independently (default on);
disabling the whole `memory` layer turns them all off. A disabled type is refused on write
and not surfaced on read. mokata logs the read/write ratio — if writes ≫ reads, the
feature is failing.

## Memory-health nudge (Stage 59)

The health signals above become **one actionable line** instead of a number you have to read.
mokata turns the self-healing backlog (stale · contradictory, from C5 detection) plus the C8
read/write ratio (the **unused-memory** signal — writes not yet balanced by a recall) into a
nudge that points at the review path:

```
mokata · memory health: 2 stale · 1 contradictory · 3 unused — review with
`mokata memory` / `mokata govern`.
```

It's surfaced on `mokata memory`, the `mokata govern` view, and the `govern` MCP tool. It is
**read-only + deterministic** (derived from values already in hand; no extra reads, no stat
bump) and **proposal-only** — it *points at* the resolve path and does not edit or
prune memory. **Degrade-clean:** a healthy store nudges nothing (the line is empty).

## Auto-proposed guardrails (Stage 59)

When a **correction recurs** — a write you declined, a change you reverted, a spec conflict —
mokata distils it into a guardrail-rule **proposal** (the G5 `learn_from_ledger` pass). These
proposals are surfaced where you'd act on them: `mokata rules`, the `rules` MCP tool, and the
**`/onboard`** capture flow. They are **proposal-only** — you approve, edit, or reject
each through the normal capture; the onboard protocol does not add a rule on its own. Quiet and bounded
when there are none.

## Using and healing memory

The procedures for the concepts above. Read-only inspection first:

```bash
mokata memory     # active items, read/write ratio, pending proposals + the health nudge
```

### Back up and restore

```bash
mokata memory export                       # → .mokata/backups/memory-<UTC>.json
mokata memory export ./team-brain.json     # or name the destination
mokata memory import ./team-brain.json     # asks first (--yes to skip the prompt)
```

The default destination is not under `temp_local/`, so the backup is committable. Cross-repo/team
sharing is the team Postgres store (see [team setup](../how-to/team-setup.md)), not this surface.

### Change the embedder

After changing the embedder, a mismatched index is refused (the semantic tier goes off and recall
falls to lexical). Migrate it:

```bash
mokata memory reembed        # previewed (the item count + old→new embedder), then asks first
```

### See why a hit surfaced

```python
from mokata.memory import explain_recall
hits = store.recall_relevant("auth token rotation")   # or jit_recall(store, query)
for e in explain_recall("auth token rotation", hits):
    print(e.line())     # - auth.policy: rotate tokens daily  ↳ [context] matched "auth"
```

### Record facts and decisions

Programmatically, a write asks for confirmation unless you pass `assume_yes`:

```python
from mokata.config import Surface
from mokata.memory import MemoryStore, MemoryItem, DECISION

store = MemoryStore.from_surface(Surface.load("."))
store.remember(MemoryItem.create("db.engine", "postgres"), assume_yes=True)
store.remember_decision("api.style", "REST", assume_yes=True)
```

A citation that does not resolve is refused, and the message names it:

```python
store.remember(MemoryItem.create("billing", "refunds live in src/payments/refund.py:12"),
               assume_yes=True)
# refused: ungrounded memory write — 1 citation(s) do not resolve:
#   'src/payments/refund.py:12' in value (no such file in the repo). Nothing was written. …
```

### Retire a learning when its code changes

Give a fact one or more `retire_when` predicates:

```python
store.remember(MemoryItem.create(
    "billing", "refunds go through refund() in src/billing.py",
    retire_when=["deleted:src/billing.py", "date:2027-01-01"]), assume_yes=True)
```

Over MCP, pass `retire_when=["deleted:src/billing.py"]` to `remember`. When one fires, the fact
shows up in `mokata memory` and in `detect_issues()` as `retire_due`. Choose a refresh verb:

```bash
mokata memory refresh                                    # list what fired
mokata memory refresh billing --verb keep                # still true — drop the fired predicate
mokata memory refresh billing --verb update --value "…"  # rewrite in place
mokata memory refresh billing --verb consolidate --into <id> --value "…"
mokata memory refresh billing --verb replace --value "…"
mokata memory refresh billing --verb delete
```

Every verb asks for approval (or takes `--yes`). Over MCP, use `apply_proposal` with the verb as
the `decision`; it is propose-only until you run `mokata approve <id>`.

### Heal contradictions and stale facts

```python
for p in store.detect_issues():          # read-only: detects, writes nothing
    print(store.render_proposal(p))      # old → new diff
    store.apply_proposal(p, "approve", assume_yes=True)   # or "edit" / "reject"
```

`detect_issues()` finds contradictions and stale facts; nothing changes until you apply, and the
default is no change.

### Intentions — "remind me when X"

An **intention** is a memory of something you mean to do later. Unlike a fact, it has a
**due condition**:

- a date, which is due on or after that day;
- a keyword, which is due when the word appears in the branch name or in a path you've changed;
- a path, which is due when a matching file changes.

Over MCP you record one with `remember`, using `kind="intention"` and `due_at="2026-11-01"`,
`when_keyword="auth"` or `when_path="src/auth"`. The proposal shows the due condition, so it is part of what you approve.

There is no background process. mokata checks intentions in two places:

- **When a session starts.** The briefing shows *"N intention(s) due"*.
- **During `detect_issues()`.** Each due intention becomes an `intention_due` proposal.
  - **approve** marks it done. The intention is archived, not deleted.
  - **defer** leaves it, and it shows up again next time.

If an intention's due condition can't be read, the briefing reports it as **UNREADABLE**, and
mokata leaves it untouched.

### Consolidate and search episodes

```python
for p in store.propose_consolidations():   # merge dupes / summarize / prune
    store.apply_consolidation(p, "approve", assume_yes=True)
```

Nothing is applied until you approve a proposal, and the decisions are logged to the audit ledger.

```python
from mokata.memory import EpisodicMemory
epi = EpisodicMemory(store)
epi.record("session-1", "we chose postgres as the database engine", assume_yes=True)
epi.search("which database did we choose")   # embeddings optional; lexical fallback
```

To point the backend at a custom SQLite path or a hosted Postgres database, see
[configure storage backends & paths](../how-to/configure-storage-backends.md). See also the
[configuration reference](../reference/manifest.md).
