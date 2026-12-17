# How-to: configure a profile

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

`minimal` wires no graph or memory providers. `standard` (the default) wires the embedded AST floor,
grep and SQLite. `full` also declares the external graph providers (MCP / external tools); a
provider only acts when it is actually present. What can leave the machine, and when, is listed
once in [what mokata enforces](../security.md#what-mokata-enforces-and-what-it-doesnt).

## Pick a profile at init

```bash
mokata init --profile minimal    # engine only: the governed TDD engine, no graph or memory providers
mokata init                      # default: standard — knowledge + memory on lean local defaults
mokata init --profile full       # every known graph/memory provider wired
mokata init --profile custom     # everything wired as a starting point to hand-tune
```

`standard` is the default — engine + graph + memory on lean, local, dependency-free
defaults (grep + SQLite). Use `full` to wire every graph/memory provider (each degrades to
its floor when absent), or `minimal` for just the governed TDD engine.

### Or pick an adoption MODE instead

If you'd rather not think about providers, `--mode` is a graduated on-ramp — an **alias for a
profile plus a printed quickstart**. It is **mutually exclusive** with `--profile`:

```bash
mokata init --mode seatbelt   # just the gates
mokata init --mode memory     # gates + persistent memory
mokata init --mode full       # everything
```

`seatbelt` and `memory` both resolve to `standard`, `full` to `full`, plus a printed 5-minute
quickstart. **Only the profile is persisted**: a manifest written by `--mode memory` is
byte-identical to one written by `--profile standard`, so nothing here becomes a second config axis.
The modes differ in *flavour*, not in wiring — `memory` and `full` additionally **offer** the local
embeddings model when run interactively (see [memory](../concepts/memory.md));
`seatbelt` structurally never does.

### From inside Claude Code

Once mokata is wired (the plugin, or `pipx install mokata` → `mokata setup claude`), you don't need the terminal —
type **`/init full`** (or `standard` / `minimal`). It previews what it will write, asks you
to approve, then sets the profile. You can also just say *"set up mokata here"* and Claude will run
the `init` MCP tool, which stages a proposal you approve with `mokata approve <id>`; on a
brand-new project mokata also offers to initialize it for you once.

## Switch an existing repo's profile (e.g. up to `full`)

Already initialized? **Don't re-init** — run the re-runnable wizard:

```bash
mokata reconfigure --profile full
```

(Re-running init also works: `mokata init --profile full --force` asks first, or takes `--yes`;
an overwrite guard protects your committed config.)

It asks you to confirm (`--yes` answers the question), is idempotent, and is reversible: it re-wires providers on the already-initialized repo
(add/remove an integration, switch a backend, change the profile) and leaves your memory and run
state untouched. Inside Claude Code the same flow is the **`/reconfigure`** slash command.

`full` wires the whole graph/memory provider chain, but the graph tools themselves are external —
to get the full structural tier immediately after switching, install and adopt
`code-review-graph` (see [use a codebase graph](use-a-codebase-graph.md#wire-a-graph)):

```bash
pip install "code-review-graph[embeddings]"
mokata graph adopt code-review-graph
mokata graph status
```

## Tune the committed manifest

Everything is a toggle in `.mokata/manifest.json` (see the
[manifest reference](../reference/manifest.md)):

- **Layers** — set `layers.<name>.enabled` to `false` and that layer's capabilities drop
  from the router.
- **Tools** — set `tools.<id>.enabled` to `false`; the router degrades to the next provider
  in the capability's `fallback` chain.
- **Memory types** — `settings.memory.{persistent,decision,episodic}` toggle independently.
  Memory is on by default; turning a type off removes it cleanly (writes refused, reads do not
  surface it).
- **Trust dial** — `settings.trust` is a flat map to `read-only` / `propose-only` /
  `gated-write` (the default). See [what it actually governs](#the-trust-dial-what-it-governs)
  below — it is narrower than the name suggests.
- **Capabilities are chosen through one router.** There is a single detection path:
  `router.resolve(<need>)` picks the first present provider in the declared fallback order. The
  embedded stdlib-AST floor answers structural `code_graph` queries when no graph is adopted (grep
  is the universal floor beneath it); SQLite (stdlib) is the guaranteed floor for `memory_store`.
- **Output density** — `settings.governance.output_density: true` to enable F4 compression.
- **Karpathy gates** — `settings.governance.karpathy.<id>: false` to disable a gate.

- **Backend paths** — point a backend at a custom location (SQLite path,
  hosted Postgres) via each tool's `config` block: see
  [configure storage backends & paths](configure-storage-backends.md).
- **Codebase graph** — `full` wires a real graph (code-review-graph / serena) for structural
  queries, with the embedded stdlib-AST floor as the structural default and grep as the universal
  emergency floor: see [use a codebase graph](use-a-codebase-graph.md).

## The trust dial: what it governs

`settings.trust` is a **flat `{key: level}` map**. A key is either a write **surface** (`mcp`,
`cli`) or a **tool** name (`remember`, `config_set`, …), and the tool wins. Resolution is: the
tool's own level, else the surface's, else `gated-write`. So you can govern a whole surface in
one line and still carve out a single tool:

```jsonc
"settings": {
  "trust": {
    "mcp":      "propose-only",   // the default for MCP write tools
    "remember": "read-only"       // …except this one, which may not write at all
  }
}
```

**Where it is actually enforced — and where it is not.** Being precise here matters more than
being impressive:

- **The MCP write surface is the only place the dial has teeth today.** An MCP write tool that
  stages proposals and is set to `read-only` refuses to write at all, and that refusal is a
  **configuration bound, not a missing approval**: it refuses before it proposes, so there is no
  proposal to approve.
- **`settings.trust.cli` is accepted and validated, but enforces nothing today.** It is
  reserved — set it and no CLI behaviour changes. mokata says so rather than implying a rung it
  does not have.
- **Native `Write` / `Edit` are outside the dial entirely.** The dial governs mokata's own write
  tools; it is not a filesystem permission. What polices a native write is the PreToolUse
  **gate-guard** (run-state) and **secret-guard** (security), which are a separate mechanism.

**What the levels do on `mcp`** is on [the trust page](../security.md#the-trust-dial).

## Verify

```bash
mokata validate       # manifest parses + validates
mokata doctor         # missing providers, conflicts, bad trust, oversized rule tiers
mokata coverage       # which capabilities are covered + any gaps/overlaps
mokata status         # what each capability resolves to right now
```
