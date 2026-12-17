# Review what your agent wrote (`mokata ide`)

`mokata ide` opens the **review window**: a page on your own machine that shows, and edits nothing
unless you confirm it, what changed in the working tree and, for a session's native edits, who made them and when. It is built for supervising agent work — checking a
session's writes before you approve or ship them — not for editing.

![The review window on its sample dataset](../assets/review-window.png)

## Open it

From inside a Claude Code session, type:

```text
/review-window
```

mokata's prompt hook opens the window in your browser and focuses it on **that session** — its
run, the files it wrote, its timeline. If a window is already open for the repository, it is
re-focused instead of a second one being started. Running several sessions in parallel? Each one
is its own row; type the command in a session to point the window at it.

From a terminal:

```bash
mokata ide                 # open (or re-focus) the window for this repository
mokata ide --session ID    # focus a particular session
mokata ide --demo          # a clearly labelled SAMPLE dataset, to look around first
```

The window needs the `[ide]` extra, which is normally already present with mokata's MCP SDK. If it
is missing, mokata prints the one line to install it: `pip install "mokata[ide]"`.

## What it shows

- **Live changes** — the working tree against `HEAD`, uncommitted and untracked files included,
  updating as sessions write.
- **What a session wrote** — for each file a session wrote with a native edit (not Bash, and not over 1 MiB), its content before the session's
  first write against its latest one. This is "what is coded by this session", even when several
  sessions share the repository.
- **Timeline** — every native write a session made (a Bash write is not snapshotted), from mokata's own snapshot of the file before and
  after it. Pick one write to see it, or two to diff any two moments.
- **Compare branches** — `base...head`, the review a pull request shows.
- **Pull requests** — paste a GitHub PR URL. It is fetched with *your* git login; mokata stores no
  token, and it refuses a PR whose repository does not match your `origin`.

Every section says what will appear there when it is empty, so a fresh repository is still
readable.

## How it is laid out

Three tabs across the top bar, each a screen with its views as sub-tabs:

- **Review** — **Diff** (the changed files, one at a time; the inspector beside it shows a
  changed symbol's callers, tests and blast radius, with **Expand graph** to see it drawn — Back or
  Esc returns to the diff), **Proof** (acceptance criterion → test → code, full width) and
  **Explain**. Marking the last file seen ends the review and offers the next steps: Proof, then
  the worktree's gated merge.
- **Sessions** — every session, its card, and its **Timeline**, **Plan & spec** and **Worktree**.
- **Code** — the repository's files, search and outline, with references and history beside the
  code.

What waits on you (an approval, a blocked gate) is one bar under the top bar, on every tab. The
**health** chip opens what is missing or degraded; on a first run it says **Get started** and lists
what each capability needs. `g r` / `g s` / `g c` switch tabs and `?` lists every key; the
one-character shortcuts can be turned off from that list.

## See the proof: AC → test → code (Review › Proof)

The **Proof** screen shows, for a change, every acceptance
criterion of the spec, the tests recorded for it with their **RED-then-GREEN** history, the code
those tests exercise, and the approvals and gate verdicts that let each part in. On top of it, a
**risk overlay**: criteria with no test, tests that never went red ("not TDD-proven"), code changed
without a test, blast radius, gates red or skipped.

It is computed from records mokata already keeps — the emitted spec, the run's test record, the
TDD phase, the code graph, the audit ledger, the progress log. Nothing is guessed and nothing is
asked of a model: the Proof screen involves **no API key**.

### On a repository you just opened (no run yet)

Open the window as above, then **Review › Proof** (the Proof sub-tab under the Review tab — or
**Open Proof** when the last changed file is marked seen). On a repository with no mokata run the
screen opens on the **working tree**: the changed definitions, which tests reach each one (from the
code graph, or the built-in AST floor when no graph is installed — the screen names which), their
callers (blast radius), and the definitions no test reaches, flagged. The **What to prove** picker
at the top also takes a **commit range** (`base` … `head`). Under the trace, **Tests by acceptance
criterion** groups the run's tests by the AC they prove and re-runs one or all.

Without a run there are no acceptance criteria to prove, and the screen says so. The AC half comes
from a run.

### The full trace (a run)

In Claude Code with the mokata plugin: `/brainstorm` → `/spec` emits the spec and seeds the AC→test
map from the tests it names → write the tests and have mokata **run** them, so it sees them fail
(the agent calls the MCP `baseline` tool with `tests=["tests/test_parser.py::test_empty_input"]`; in
your own terminal:

```bash
mokata progress test-run tests/test_parser.py::test_empty_input \
  --ac AC-1=tests/test_parser.py::test_empty_input
```

which asks for your approval passphrase) → implement → run them through mokata again to record
them **passing**. mokata records what the test runner reports, never a claim. Open **Proof** and pick
the run. A test's state is its **latest** recorded outcome; *TDD-proven* means its first recorded
run was red, it went green after that, and its latest run is green. A test only ever recorded
passing is *not TDD-proven*; an AC with no recorded test is *untested*.

Record every test by its **full id** — pytest's node id, `--test tests/test_x.py::TestX::test_y`
(or `tests/test_x.py::test_y` for a module-level test). A bare name (`--test test_y`) is shown but
**never proves**. The rule, for every recorded test: it proves only when its full id names a file
git tracks in the tree being judged (not ignored) whose Python AST defines that exact
`Class::test` **once**. Two classes with one method name are two tests; a class the file does not
hold is *unlocated*; a name the file defines twice makes `path::name` *ambiguous*. Anything else is
shown with its reason and proves nothing: *ambiguous*, *unlocated*, *unparsed* (a file mokata
cannot parse), *ignored* (gitignored / untracked at head), *deleted* (git shows the removal). A
parametrised id (`test_x[case]`) maps to its test, and the test is proven only when every recorded
id of it went red, then green, and is green now.

Every spelling of one file is one test: `tests/./x.py`, `tests//x.py`, `tests/../tests/x.py`,
`tests\x.py` — and, where the filesystem folds case (probed, whatever git's
`core.ignorecase` says), `Tests/x.py` — all name `tests/x.py`, so a red under
any of them counts. An id pytest printed relative to its own rootdir (`tests/x.py` run inside
`backend/`, which holds a `pytest.ini` / `pyproject.toml` / `tox.ini` / `setup.cfg`) resolves to
`backend/tests/x.py`. If more than one tracked file could be meant — a root-level `tests/x.py`
beside `backend/tests/x.py`, config file or not — the id is *ambiguous*. A test a
runner would never collect (a class neither `Test*` nor derived, a class with `__init__`,
`__test__ = False`, a fixture, a def under `if __name__ …`) is *unlocated*. A proof is of the test
**as it ran**: edit it after its green — a `@skip`, an `assert 0` — and it is no longer proven
until you run it again. A later red under a bare or dotted name that could be this test
(`test_y`, `tests.test_x.TestX.test_y`) blocks the proof too.

A bare name is never guessed into a full id: run tests by their full id (`path::Class::test`). A
bare name recorded by an older run stays bare, proves nothing, and its AC says so: *bare id: run
with full ids to prove*.

A proof is of the test **as it runs**: its stamp covers the test itself, the non-test code of its
file and class (helpers, `setUp`, marks) and every `conftest.py` on its path — formatting and
comments do not count. Out of reach, by design: code the test imports from other modules, plugins,
ini options, and the code under test (that is what the test is for).

A commit range is judged **at its head**: if the working tree is not that commit, or a changed or
test file — or a file the blast walk crossed — is modified or untracked, coverage reads *unknown*
and the screen says why — an uncommitted test never makes committed code "covered".

### The demo, reproducible

```bash
python scripts/demo_proof.py
```

builds a small repository of its own (never yours) with one run seeded exactly as above — one AC
proven red→green, one covered by a test that never went red, one with no test; a definition no test
reaches; one gate red and one skipped — and opens the IDE on it. `mokata ide --demo` shows the same
screen on a clearly labelled SAMPLE with nothing behind it.

### At scale

The trace is bounded by the **change set**, not the repository: one graph question per changed
definition, so a million-line repository with a three-file change costs three files. Thousands of
criteria and tests are **paged** (the pager under the flow), never capped; when a page holds more
nodes than the picture draws, the screen says *drawing N of M* and **show all** lists the same page
as a table. A wide change set runs as a visible job (the Activity drawer: progress per file,
Cancel).

### For tools built on it

`GET /api/proof?run=…|session=…|base=…&head=…|live=1[&page=&size=]` answers the trace as versioned
JSON (`version`, the `Trace` schema in `mokata/ide/features/proof.contract.json`); `GET
/api/proof/targets` lists what can be asked. The change explainer (P46) reads the same shape.

## What it does and does not do

- **It edits nothing by itself.** Apart from its own state and derived indexes under `.mokata/` (a search can build one), it acts only on a click you confirm: merge, sync, delete or clean a worktree, set up or update mokata, rebuild an index, run a terminal or the tests, decide a proposal with your approval passphrase. The list is under *About this window*.
- **Its network calls each need a click:** the update check, a PR fetch (your own git login) and the one-time model download.
- **It listens on `127.0.0.1` only.** A one-time pairing link (never on a command line) becomes
  a session; requests with the wrong host or origin are refused, and nothing outside the repository
  is read — not through a symlink, a device file or a pipe.
  The embedded terminal needs your approval passphrase once per window session; it locks again after 10 minutes without typing or when you press Lock, a running program keeps running, and closing the window ends its terminals after 45 seconds. While it is unlocked, an agent driving your browser, or another process running as you, can use it, and the terminal is a shell the gates do not see.
- **It does not outlive its use.** Started from a session, it exits after 30 idle minutes;
  `mokata ide --foreground` serves until you press Ctrl-C.

The per-session features need Claude Code 2.1.295 or newer; `mokata doctor` tells you if yours is
older.

## Related

- [Watch a run (lanes + this window's Sessions screen)](watch-a-run.md) — the run's progress, as it happens.
- [Use a codebase graph](use-a-codebase-graph.md) — what the graph adds to the code half of the Proof screen.
- [CLI reference: `mokata ide`](../reference/cli.md) — every flag.
