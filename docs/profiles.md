# mokata — Profiles

A profile is a named bundle that decides which layers and capabilities a fresh config
turns on. `mokata init --profile <name>` picks one; everything stays toggleable
afterward (per-layer and per-tool), and the manifest is a committed, reviewable artifact.

Each profile yields a **deterministic enabled set** — same profile in, same stack out.

| Profile | Layers enabled | code_graph chain | memory_store chain |
|---|---|---|---|
| `minimal` | engine, governance | — (none) | — (none) |
| `standard` **(default)** | engine, knowledge, memory, governance | ast → ripgrep → grep | sqlite |
| `full` | engine, knowledge, memory, governance | code-review-graph → serena → ast → ripgrep → grep | sqlite |
| `custom` | all (starting point) | full chains (hand-tune) | full chains (hand-tune) |

## How toggling works

- **Layers** (`engine`, `knowledge`, `memory`, `governance`) toggle in the manifest. A
  disabled layer's capabilities are dropped from the router at resolution time — they
  simply don't resolve.
- **Tools** carry an `enabled` flag. A disabled tool is treated as absent, so the router
  degrades to the next provider in the chain.
- **Memory types** (`persistent`, `decision`, `episodic`) toggle independently under
  `settings.memory`. Memory is on by default; turning a type off removes it cleanly
  (writes refused, reads do not surface it).
- **The trust dial** (`settings.trust`) is one flat map keyed by write **surface** (`mcp`,
  `cli`) or by a single **tool** — the tool's level beats the surface's. Levels are
  `read-only` · `propose-only` · `gated-write` (the default). What the dial does on the MCP surface is on
  [the trust page](security.md#the-trust-dial). On `cli` the dial is accepted and
  validated but **not yet enforced**. See the
  [manifest reference](reference/manifest.md#settings-the-generic-toggle-store).
- **Capabilities are chosen through one router.** There is a single detection path:
  `router.resolve(<need>)` picks the first present provider in the declared fallback
  order. The embedded stdlib-AST floor answers structural `code_graph` queries when no graph is
  adopted (grep is the universal floor beneath it); SQLite (stdlib) is the guaranteed floor for
  `memory_store`.

## What each profile wires

`minimal` wires no graph or memory providers. `standard` (the default) wires the embedded AST floor,
grep and SQLite. `full` also declares the external graph providers (MCP / external tools); a
provider only acts when it is actually present. What can leave the machine, and when, is listed
once in [what mokata enforces](security.md#what-mokata-enforces-and-what-it-doesnt).

## Default & how to change your profile

`standard` is the **default** — the spec-driven engine plus the codebase graph and
decision/persistent memory on lean, local, dependency-free defaults (grep + SQLite). It is
the safest first run, and the one we recommend starting from.

To use a different profile:

- **At init:** `mokata init --profile full` (or `minimal` / `custom`). To switch an existing
  project, re-run with `--force`: `mokata init --profile full --force` (it asks first, or takes `--yes`; an
  overwrite guard protects your committed config).
- **Or name an on-ramp instead:** `mokata init --mode {seatbelt,memory,full}` is a graduated
  adoption alias — `seatbelt` and `memory` both resolve to `standard`, `full` to `full` — plus a
  printed 5-minute quickstart. It is mutually exclusive with `--profile`, and **only the profile
  is persisted**: a manifest written by `--mode memory` is byte-identical to one written by
  `--profile standard`, so nothing here becomes a second config axis. The modes differ in
  *flavour*, not in wiring — `memory`/`full` additionally offer the optional local embeddings
  model when run interactively, `seatbelt` never does.
- **Fine-tune by hand:** edit `.mokata/manifest.json` — flip a layer's `enabled`, or a
  tool's `enabled` flag — then `mokata validate`. `mokata doctor` flags any problems.
- **See what's active:** `mokata status` (live capabilities) and `mokata coverage`
  (coverage + gaps + overlaps).

Reach for `full` when you want every graph/memory provider wired (each still degrades to its
floor when the tool is absent), or `minimal` for just the governed TDD engine.
