# Troubleshooting

Each entry is a symptom, its cause, and the fix, with a link to the page that owns the fact. For
`mokata-hook: command not found`, see [its own page](fix-mokata-hook-command-not-found.md).

**`.mokata/` is missing, or a command exits non-zero at once.** Commands that need an initialized
repo fail fast when `.mokata/` is not there. Run `mokata init` (or `mokata setup claude`) first.
See [Install mokata](install-mokata.md).

**The completeness gate keeps blocking emit.** That is the design: it blocks on an empty spec and on
any acceptance criterion without a mapped test. `mokata enter completeness_gate` shows which
criterion is unmapped; write that test and re-run. See [the pipeline and its gates](../concepts/pipeline.md).

**A graph or memory query says `degraded`.** You are on the grep floor (no adopted code graph) or the
SQLite floor. Results are approximate but always available; nothing hard-fails for a missing
provider. Install a richer provider, then `mokata status` shows whether the router picked it up. See
[Use a codebase graph](use-a-codebase-graph.md) and [the knowledge layer](../concepts/knowledge.md).

**A query still warns `STALE` after `mokata index`.** A file changed since the last index; a stale
result says so on purpose. Re-run `mokata index`. See [the knowledge layer](../concepts/knowledge.md).

**Parallel did not parallelize.** Without a subagent-capable harness, `--parallel` degrades to the
sequential flow and says so. That is expected on the bare CLI. See
[execution modes](../concepts/execution-modes.md).

**Claude Code refused a write with `BLOCKED [<gate>] ...`.** That is the gate-guard hook. Read the
gate id in the brackets: what each gate blocks, what to do about it, and `mokata gate status`,
`mokata gate override` and `mokata gate clear` are on [the CLI reference](../reference/cli.md);
`mokata spec amend --abort` clears a stuck amendment.

**The gates seem to have stopped firing.** Two runs have state in one repo and none is pinned, so
mokata will not guess which window an edit belongs to and turns the gates off (it says so, once).
`mokata windows` shows the runs; `MOKATA_SESSION_ID` pins one; `mokata worktree create "<topic>"`
gives a window its own tree. See [Use the plugin](use-the-plugin.md).

**A write was blocked and there is no override.** That is the secret-guard. Its block has no
override, and it applies even to a write you approved. Remove the secret (for example move it to
`.env`, which the path layer already protects) and retry. See
[the skills catalog](../reference/skills.md) and [Security](../security.md).

**The model says it is waiting for you to approve something.** A staged write does not land on the
model's say-so. `mokata approve` lists what is waiting; the rest, including expiry and the
passphrase, is on [the CLI reference](../reference/cli.md) and
[the trust page](../security.md#what-mokata-enforces-and-what-it-doesnt).

**You want to undo something mokata wrote.** Writes through the reversible state store keep their
prior value in the undo log (see [governance](../concepts/governance.md)). To wipe state,
`mokata reset` (`--keep-config` keeps the manifest, `--backup DIR` keeps a copy).

**You want to see which errors mokata caught and carried on from.** mokata counts them in
`~/.cache/mokata/swallowed/*.log` (under `$XDG_CACHE_HOME` when that is set), one tab-separated line
per place: module, line, function, error type, count. A line records the error's type and where it
was caught, never its message. A process killed before it exits, such as a hook stopped at its
timeout, adds no lines. See
[the privacy policy](https://github.com/JasGujral/mokata-oss/blob/main/PRIVACY.md).

**You want to know what leaves your machine.** It is listed on
[the trust page](../security.md#what-leaves-the-machine).

**You want to confirm exactly what the agent did.** `mokata audit` shows the gate decisions, tool
calls, hooks and writes mokata recorded, from `.mokata/temp_local/audit/ledger.jsonl`. See
[governance and audit](../concepts/governance.md).
