# How-to: use a codebase graph

mokata can answer **structural** questions about your code — who calls a function, who
implements an interface, what the blast radius of a change is — by orchestrating a codebase
graph tool. There are three tiers, tried in order:

1. an **adopted graph** (`code-review-graph` / `serena`) — full, cross-language structural
   precision;
2. the **embedded stdlib-AST floor** — ships with mokata, zero-dependency, answers structural
   queries **cleanly (`degraded=False`)** on Python out of the box;
3. the **grep floor** — the universal lexical emergency floor beneath everything, marked
   `degraded=True`.

**Graph is mandatory-by-default.** `settings.graph.required` defaults to **true**, so
mokata will *refuse to present a degraded (grep-floor) blast radius as decision input* — you
either adopt a real graph or explicitly accept the degraded evidence for the session (see
[Graph is mandatory-by-default](#graph-is-mandatory-by-default) below). This guide shows how to
tell which tier you're on and how to wire a real graph.

## Which am I on?

`mokata status` and `mokata doctor` both surface an actionable hint:

```text
# graph wired:
code graph active (code-review-graph) — use `mokata query callers <sym>` / `callees <sym>` /
`blast_radius <sym>` for structural queries.

# the embedded AST floor (the default on a Python repo with no graph adopted):
code graph: floor 'ast' — the embedded AST floor is answering structurally (real Python
call/import edges, no install needed) and you can run `mokata query callers <sym>` /
`callees <sym>` / `blast_radius <sym>` today. It is not a full graph: adopt one for
cross-language and dynamic edges (plus semantic search) — `mokata graph adopt`, or
`mokata init --profile full`.

# only the grep floor:
code graph: floor 'grep' — no codebase graph wired, and no AST floor here (the embedded AST
floor answers Python repos), so answers are lexical (safe, but approximate). To enable richer
structural queries, install a graph tool (code-review-graph or serena) and wire it:
`mokata init --profile full`, or add it via `mokata config set tools.<graph>...` / the manifest.
```

> The hint names the backend that **actually answers** — the same vocabulary `mokata graph
> status` uses — so the two surfaces can't disagree.

## Graph is mandatory-by-default

`settings.graph.required` defaults to **true**. When a decision input — a Lens-1 blast radius, a
`spec-check` touch-set, a domain classification — resolves only to the **grep floor** (degraded),
mokata **refuses it** rather than letting a lexical guess drive a decision. You get two roads out:

- **Adopt a real graph** — `mokata graph adopt [code-review-graph|serena]` (default
  `code-review-graph`) asks you to confirm, then pins it into the manifest (`--yes` answers the question). The embedded AST floor
  stays the fallback, so adoption is *recommended, never required*.
- **Accept the degraded evidence for this session** — pass `--allow-degraded` (e.g. on
  `mokata spec-check`). It asks you to confirm (`--yes` answers the question), is **session-scoped**,
  and **ledgered**, and the result stays marked degraded — with `--reason "<why>"` recorded.

Inspect the live state any time:

```bash
mokata graph status    # which backend actually answers today (graph / AST floor / grep), degrade-clean
```

The AST floor answering `degraded=False` on Python is **not** a degraded state — it is only the
*grep* floor that trips the `graph.required` refusal.

## What mokata detects on `PATH`

Each `code_graph` provider is found by its executable name, so install it where that exact command
resolves: `code-review-graph`, `serena` (optional, type-accurate navigation via LSP), and `rg` for
ripgrep, the fast lexical floor (`brew install ripgrep`, `sudo apt-get install -y ripgrep`,
`sudo dnf install -y ripgrep` or `sudo pacman -S ripgrep`). `command -v <name>` printing a path is
what mokata needs to bind it. The `memory_store` chain needs nothing: SQLite ships with Python.

## Wire a graph

The recommended path is `code-review-graph` **with its embeddings extra** — that enables
semantic (hybrid FTS + local-embedding) symbol search on top of the structural queries:

1. **Install** it (an external tool mokata orchestrates — not a mokata dependency):

   ```bash
   pip install "code-review-graph[embeddings]"
   ```

   The `[embeddings]` extra uses CRG's **bundled local model** (`all-MiniLM-L6-v2`) — no API
   key. Skip the extra and structural queries still work;
   mokata prints the install hint for the semantic tier and degrades cleanly.

2. **Adopt it** (asks first — pins the tool into the committed `code_graph` chain):

   ```bash
   mokata graph adopt code-review-graph
   ```

   If the tool isn't installed yet, `graph adopt` offers an assisted install first; on adopt it
   also provisions the semantic index when the extra is present. `serena` is the supported
   alternative: `mokata graph adopt serena`.

   Wiring alternatives: on a **fresh** repo, `mokata init --profile full` wires the whole chain
   (`code-review-graph → serena → ast → ripgrep → grep`); on an **already-initialized** repo use
   `mokata reconfigure --profile full` (see
   [configure a profile](configure-a-profile.md#switch-an-existing-repos-profile-eg-up-to-full)),
   or point the manifest at a custom endpoint (Stage 24A config):

   ```bash
   mokata config set tools.code-review-graph.config.endpoint http://localhost:7000
   ```

   A configured path/endpoint is reflected back in the `status`/`doctor` hint so you can
   confirm what's live.

3. **Confirm** with `mokata graph status` — the precise report of which backend answers
   (adopted graph / AST floor / grep) — or `mokata status` for the one-line hint.

### The index: built once, never waited on

code-review-graph answers from an index of your repo (~6 min and ~1 GB on a 1M-line repo, seconds
on a small one). mokata builds it for you:

- **`mokata setup claude --mode full`** builds it as part of setup, with progress (files parsed, then
  post-processing; a heartbeat when the tool is quiet). There is **no time limit** — measured on a
  2-CPU box: django (1.1M lines) 1–3 min, microsoft/TypeScript (6.4M lines, 32k files) 36 min. Ctrl+C
  skips it — the partial index is removed (code-review-graph cannot resume a partial build) and the
  first query builds it in the background instead. Re-running setup is incremental
  (`code-review-graph update`: seconds). The setup table's `code-review-graph index` row says
  *built* or *not built* and why.
- The same setup builds the IDE's **meaning-search index** (TypeScript: 75k chunks in ~2 min) with
  progress; Ctrl+C keeps what is embedded and the next run resumes. **Word search** uses ripgrep,
  which `mokata[full]` installs on Windows x64, macOS and Linux x64/arm64 (elsewhere the pure-Python
  floor answers, and the setup row says so).
- In the IDE, search is **one box**: `.*` (regex), `Aa` (match case) and **Meaning** are toggles
  (Alt+R / Alt+C / Alt+M in the box), and the scope is all files or the changed files. Word results
  come in pages of 1,000 with **Load more**, so no hit is out of reach. Files over 1 MB are
  searched too, and each one shows its size. On kubernetes (7.3M lines) the first hits appear
  about 0.4 s after you stop typing. A warm meaning query takes 0.1–0.4 s.
- **First use** on a repo whose index was never built: the query is answered by the AST floor with
  the note *"code-review-graph is building its index (started HH:MM) — answered by the 'ast'
  floor"*, and ONE background build starts (a lock keeps parallel sessions and the IDE from
  starting a second). When it finishes, code-review-graph answers. No query ever waits for it.
- **A failed build** is recorded and shown by `mokata graph status`, `mokata doctor` and the IDE's
  health panel with its error and a rebuild action (`mokata graph build`); automatic retries back
  off (1 min, 2, 4 … up to 1 h), so a broken tool is not re-run on every query.
- After that, freshness keeps the index current **incrementally** (`code-review-graph update`) — it
  never runs on an index that does not exist yet.

The index lives in `.code-review-graph/`, which code-review-graph gitignores itself (`*`); mokata's
own walks skip it.

## Wire an external graph database (Neo4j) — REMOVED in 0.0.18

!!! warning "The Neo4j backend was removed in mokata 0.0.18"
    mokata briefly supported an external **Neo4j** graph as an optional `code_graph` provider. It
    was deprecated at 0.0.15 — a third database contradicts mokata's two-stores shape — and
    **removed at 0.0.18**. This section documented how to wire it; the instructions are gone
    because following them no longer works.

    **Your Neo4j server is yours.** mokata queried a graph your team populated; it did not build
    or store one, and this release no longer connects to it. There was never a `mokata migrate neo4j` and there deliberately never needed to be: a code
    graph is **derived** data, and the canonical one already answers here — the embedded AST floor
    on Python out of the box, or an adopted `code-review-graph` / `serena` for cross-language
    depth (wired above).

    **If a repo's committed chain still names `neo4j`**, mokata says so once, on stderr, then
    answers from the AST floor. Clear the dead
    entry with:

    ```bash
    mokata reconfigure --remove neo4j     # asks first; reversible, no residue
    mokata index                          # refresh against what answers now
    ```

### 3 & 4. Keep it fresh — `mokata index`, then `mokata lat-check`

```bash
mokata index        # refresh the freshness index; names the active graph backend
mokata lat-check    # flag concept↔code drift against the wired backend
```

`mokata index` prints which backend the refresh runs against, so the loop is explicit:

```text
# graph wired:
index: code graph 'code-review-graph' wired — `mokata lat-check` flags drift against it.

# only the grep floor:
index: no code graph wired — refresh runs on the grep floor (`mokata lat-check` still flags
concept drift lexically).
```

`mokata index` also says what it covered. The freshness index indexes **Python files only**; it
prints the languages it indexed and how many source files of other languages it skipped as
unsupported, so a TypeScript, JavaScript or Go repo never reads a "done" index as full coverage:

```text
index: languages indexed: python; 40 file(s) skipped as unsupported (3 go, 12 javascript, 25 typescript). Skipped files are counted only for go, java, javascript, rust, typescript; other languages are neither indexed nor counted
```

The MCP `index_status` tool reports the same (`languages_indexed`, `unsupported_files` with its
`count` and the `counted_for_languages`, `unsupported_by_language`). `.pyi` stubs and upper-case
`.PY` files are Python. Before a first `mokata index`, it says `not built` — never zeros.

Run these whenever the code or the graph changes. Both operate over the **wired adapter when
present and the grep floor when not** — same commands either way.

## The structural queries it unlocks

```bash
mokata query defs <symbol>           # where it's defined
mokata query refs <symbol>           # everywhere it's referenced
mokata query callers <symbol>        # who calls it
mokata query callees <symbol>        # what it calls
mokata query implementers <name>     # who implements/subclasses it
mokata query imports <module>        # who imports it
mokata query blast_radius <symbol>   # transitive impact of a change
```

The first six are **navigation** — they replace opening a file or grepping for a name. mokata's
skills are instructed to ask the graph first and to fall back to Read/grep only afterwards,
marking the answer degraded when they do; a lexical navigation answer carries
`grep floor — install code-review-graph for full navigation`.

One honest gap: `code-review-graph` exposes no definition-site query, so `defs` is answered by
the embedded AST floor (exact on Python) even when the graph is adopted. The answer names the
backend that produced it, so you always know which one you got.

## Which languages work

The queries above work across **Python, JS/TS, Go, Rust, and Java**. The *real* graph covers
whatever languages the adopted tool supports; the **grep floor** is language-aware on its own
(extension awareness + per-language lexical patterns — `function`/`def`/`func`/`fn`,
`import`/`require`/`use`, `class`/`impl`/`interface`), with **no parser** — it's the
heuristic floor and says so (`degraded`).

| Language | Files | Grep-floor structural queries | AC-tagged tests it finds |
|---|---|---|---|
| Python | `.py` `.pyi` | callers / callees / imports / implementers | pytest `def test_*` |
| JS / TS | `.js` `.jsx` `.ts` `.tsx` | callers / callees / imports / implementers (`extends`/`implements`) | jest/vitest `test(...)` / `it(...)` |
| Go | `.go` | callers / callees / imports *(interfaces are structural — `implementers` degrades)* | `func Test*` |
| Rust | `.rs` | callers / callees / imports / implementers (`impl Trait for Type`) | `#[test]` |
| Java | `.java` | callers / callees / imports / implementers | JUnit `@Test` |
| anything else | any extension | **generic** identifier matching — never crashes | — |

Wire a real graph tool (above) for precise, cross-language structural answers; the floor is
always there underneath so the queries never hard-fail on a stack the graph tool doesn't cover.
An unknown language falls back to **generic identifier matching** (degrade-clean, no crash).

## When the graph is unavailable

If a real graph is absent or errors mid-query, mokata degrades **in order** and marks the result degraded. On a Python repo the **embedded AST floor** carries the structural queries cleanly
(`degraded=False`); only when even that can't answer (a zero-Python repo, or non-Python files)
does it fall to the **grep floor**, marked degraded. A graph rebuild failure answers from the AST
floor on *current* files, never from a stale graph. This holds for an adopted graph too: an
absent binary, a version skew, or an unreachable server ⇒ mokata drops to the next tier and your
`mokata query …` / `index` / `lat-check` commands all still work.

The one place degrade is **not** waved through: a *grep-floor* result offered as **decision
input** (a blast radius, a `spec-check` touch-set, a domain classification). With
`graph.required` on (the default) that is **refused** until you adopt a graph or accept it for
the session with `--allow-degraded` — see
[Graph is mandatory-by-default](#graph-is-mandatory-by-default). You never lose the ability to
*ask*; a lexical guess just can't drive a decision unless you accept it. See
[the knowledge layer](../concepts/knowledge.md) and
[configure a profile](configure-a-profile.md).
