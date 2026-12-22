# Privacy Policy — mokata

_Last updated: 2026-06-27_

mokata is an open-source plugin for Claude Code. The network calls it can make are listed under
"When you ask it to" below; what it writes and what it enforces is on
[one page](https://mokata.ai/security/#what-mokata-enforces-and-what-it-doesnt).

## What mokata collects

mokata has **no telemetry, no analytics, and no tracking.** It does not send usage data to
MoStack or any third party, and contains no advertising. The one request it makes to the maintainers'
release server is the update check you ask for, listed below.

## What mokata stores, and where

mokata stores its working state **locally**, inside your project, under the `.mokata/`
directory (configuration, memory, audit ledger, and run state). If you configure an external backend,
that data goes where you point it, as described below.

mokata's observability hooks (the ones that only record — file writes, turn ends, session ends,
compactions) hand each Claude Code hook event to a short-lived local spool in your home directory,
`~/.mokata/hook-spool/` (`MOKATA_HOOK_SPOOL` moves it). The directory is owner-only and each event file
is readable by you alone (on Windows, both inherit your user profile's permissions). An event holds the
hook's input from Claude Code, and for a file write it also holds a copy of that file as it was right
after the write (up to 1 MiB; a larger file is recorded by size alone, and an event over 8 MiB skips
the spool and is recorded immediately instead). An event stays in the spool only until a background
mokata process has recorded it into the project's `.mokata/` state, normally well under a second.
Then it is deleted.

When one of mokata's broad error handlers catches an error in its own code and carries on, it counts it in a small log in your user
cache directory, `~/.cache/mokata/swallowed/` (under `$XDG_CACHE_HOME` when that is set; on Windows,
`.cache\mokata\swallowed\` in your user profile). A line holds the error's type, where mokata caught
it (module, line number and function) and how many times. It holds no error message, argument or file
path. Each file is readable by you alone (on Windows, it inherits your user profile's permissions),
and the folder keeps the newest 64 files. The counts are added when the process exits, and a
long-running process (the review window, the MCP server) also adds them when its table fills, or when
it catches another error a minute or more after its last file. A process that is killed first, such as a hook stopped at its timeout,
loses its counts.

When mokata fails to record which command a prompt was routed to, it leaves one empty file in the same cache
directory, under `mokata/route-failures/`, in a folder named by a hash of the repository's path; the file's
name is the time it failed, and the folder keeps the newest 64. `mokata audit --routes` counts them for that
repository only.

When mokata reads git output, it sets your global and system git config aside. If that config holds keys
that say what your files mean (`safe.directory`, line endings, excludes and attributes files, filter drivers,
`lfs.*`), mokata copies only those keys into a file readable by you alone, in a private folder in your
system's temporary directory, and removes it when the process exits.

<!-- mokata:claim:LOC-2:start -->
## When you ask it to

mokata sends no telemetry. A network call happens only when you ask for one, or through a tool you wire:

- `mokata update`, and the review window's update check, ask the release server for the newest version.
- The review window's pull-request fetch reads a pull request with your own login.
- The one-time meaning-search model download comes from huggingface.co.
- A team Postgres you configure is reached with its driver (`psycopg`).
- `mokata branch-protection-check` asks GitHub with `gh api`.
- An installer you approve (`pip` or `uv`) downloads packages.
- The plugin's `uvx` start downloads the pinned mokata package from PyPI the first time its MCP server starts.
<!-- mokata:claim:LOC-2:end -->

## Optional external services (you control these)

mokata can optionally be wired to external storage you choose and configure yourself — for
example a Postgres / pgvector database, or an adopted code-graph server such as
code-review-graph or serena. These integrations are **off by default**. If you enable one, mokata reaches the
endpoint **you** specify, using credentials supplied via your own environment variables. Your use of any such third-party service is
governed by that service's own privacy policy.

## Claude Code

mokata runs inside Claude Code and issues no model calls of its own — Claude Code (and the
Anthropic API behind it) is the model. Any data sent to Anthropic is governed by Anthropic's
own privacy policy, not by mokata.

## Secrets

mokata includes a secret scanner that blocks credentials and high-entropy tokens in the writes
it checks (memory, shared files, commits). The scan runs in-process and makes no network call.

## Changes

This policy may be updated; the "Last updated" date above reflects the current version, and the
history is visible in the repository.

## Contact

Questions: **jasmeet.gujral@mostacktechnology.com** ·
Project: <https://github.com/JasGujral/mokata-oss>
