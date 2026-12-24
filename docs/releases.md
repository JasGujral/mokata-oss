# Releases

What changed for you, newest first, one short entry per release. Only major changes appear here. The
complete history of every release, with its known limitations in full, is in the
[changelog](https://github.com/JasGujral/mokata-oss/blob/main/CHANGELOG.md). Releases before 0.0.27
are in the changelog only.

**What counts as major**

- a new capability you can invoke
- a breaking change
- a fix for a crash, hang, data loss, wrong result or security issue
- a platform gained or dropped
- a change to install or upgrade

Refactors, tests, internal tooling, CI, doc edits and low-severity fixes never appear here.

## 0.0.32 — 2026-12-21
**The review window is readable and works from the keyboard.**

The window reads plainly, passes an accessibility check on every screen, and opens a change as the whole file.

**New**

- **Panels that resize and remember their size,** with the terminal below or beside your code.
- **A Full file view** of a change, with the changed lines marked in place.
- **Keyboard and screen-reader access:** one key out of the terminal, focus kept in dialogs, a keyboard list for the graph.

**Fixed**

- **Data loss:** Removing a worktree no longer deletes untracked work your git config hid.
- **Wrong result:** Your git config no longer changes what mokata reads from git; LFS files read correctly.
- **Security:** Explaining a change starts a model run only from an unlocked terminal.

**Before you upgrade**

- A spec must state its non-goals (`[]` for none); `spec_emit` refuses one without them.
- The first MCP tool list is the core 27 of 74 tools; `tools_load` adds the rest.

[Full changelog and 51 known limitations](https://github.com/JasGujral/mokata-oss/blob/main/CHANGELOG.md#0032--2026-12-21)

## 0.0.31 — 2026-12-08
**mokata suggests the right skill and gets a second review.**

A prompt can draw one line naming the skill it resembles, and review adds an independent pass over the whole code.

**New**

- **A one-line routing suggestion,** and `mokata --help` grouped with a start-here list.
- **An independent whole-code review pass;** High and Medium findings fail the review.
- **A page for a brainstorm proposal;** the IDE opens these pages and renders Markdown and Mermaid.
- **A small-change route** for at most 3 files and 40 lines, re-measured at review, ship and merge.
- **Errors caught by mokata's broad error handlers are counted** in a local file, never their message.

**Before you upgrade**

- Thirty skills are now twenty-five; every earlier name still resolves.
- The first MCP tool list is the core 38 of 74 tools; `tools_load` adds the rest.

[Full changelog and 48 known limitations](https://github.com/JasGujral/mokata-oss/blob/main/CHANGELOG.md#0031--2026-12-08)

## 0.0.30 — 2026-11-28
**Approvals need your passphrase; first run is faster.**

An agent can no longer approve its own work, and setup ends in a real result on your repository.

**New**

- **An approval passphrase** you set once; an agent's shell is refused for approvals.
- **A first run that ends in a real result:** one plan, one approval, then a tour of your own code.
- **A Releases page** listing only the major changes of each release.

**Fixed**

- **Security:** The IDE pairing token is no longer on a command line or in a replayable cookie.
- **Security:** The secret guard never allows a write because it could not scan.
- **Data loss:** A state file that cannot be read is no longer written over.

**Before you upgrade**

- Approvals ask for a passphrase (`mokata approve --set-passphrase`); `--yes` is gone from them.
- Claude Code 2.1.295 or newer is required.

[Full changelog and 38 known limitations](https://github.com/JasGujral/mokata-oss/blob/main/CHANGELOG.md#0030--2026-11-28)

## 0.0.29 — 2026-11-18
**Cancel means stopped, and long suites finish.**

Cancelling an MCP call or pressing Ctrl-C now ends the whole process tree the call started, on Linux, macOS and Windows.

**New**

- **Callees from the code graph** when no language server runs.
- **Long suites over MCP report progress** while they run, and say how they ended.

**Fixed**

- **Security:** File access is decided by what is on disk, not by how a path is spelled.
- **Security:** Windows: a baseline command can no longer be found in the repository folder.

**Before you upgrade**

- Windows: some status-line, baseline and test-runner commands are now refused; `mokata doctor` lists each one.
- MCP `baseline` no longer has a wall-clock limit; it ends on silence, its output bound, or cancel.
- `mokata doctor --fix` has no `--yes`; it acts only on a typed yes at a real terminal.
- The spec checks in the merge gate have no age limit any more; they go stale when a decision changes.

[Full changelog and 26 known limitations](https://github.com/JasGujral/mokata-oss/blob/main/CHANGELOG.md#0029--2026-11-18)

## 0.0.28 — 2026-11-12
**Fewer hangs, fewer leaks, and Windows behaves.**

Test, merge, baseline and language-server processes on Windows are now held and ended as a whole.

**New**

- **Callers and Callees from a language server**, as tabs in Find Usages.
- **`mokata mcp docs`** renders a reference page of every MCP tool.

**Fixed**

- **Hang:** The MCP server no longer hangs when a child reads its input, when many calls are slow, or when its log is unread.
- **Security:** Files that hold tokens and trust are private from the first instant on Windows, macOS and Linux.

**Before you upgrade**

- MCP callers: the `approve`, `confirm` and `mtype` arguments are gone; consent is the `proposal_id` alone.
- MCP calls are now checked before they run: an unknown or missing argument is refused with the fix named.
- `mokata baseline` has a new NOT RUN state (exit 1), and `mokata worktree merge` now also needs the spec checks.
- Test proofs recorded before 0.0.28 must be re-run; the Language panel no longer lists references (use Find Usages).

[Full changelog and 23 known limitations](https://github.com/JasGujral/mokata-oss/blob/main/CHANGELOG.md#0028--2026-11-12)

## 0.0.27 — 2026-11-04
**Read a change your way, check that it is proven.**

The review window gains split and unified diffs, image, CSV and theme support, a proof screen and a read-only language server.

**New**

- **Split or unified diff**, with the changed words inside a line marked.
- **The PR check carries evidence** from the run's gate and the committed run record.
- **`mokata worktree merge`** merges a session's worktree only with full-suite evidence at the head.

**Fixed**

- **Security:** A visible write to `.git/hooks` or `.git/config` now asks for your approval.
- **Security:** Well-formed private keys are redacted whole in the context the IDE sends to a session.

**Before you upgrade**

- Removed: the HTML `mokata watch` dashboard, Vim navigation, the change treemap and the Replay scrubber.
- Specs without a `tests[]` map must be re-emitted to be graded by the PR check; there is no migration.
- `mokata ci-check` now exits 2 when it cannot resolve the base to compare against.

[Full changelog and 15 known limitations](https://github.com/JasGujral/mokata-oss/blob/main/CHANGELOG.md#0027--2026-11-04)
