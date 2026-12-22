mokata **0.0.32**. Set up or upgrade with one instruction, in your repo:
`uv tool install --upgrade "mokata[full]"` (or `pipx install --force "mokata[full]"`), then
`mokata setup claude --mode full`.
Requires **Python ≥ 3.12**, and for the Claude Code integration **Claude Code ≥ 2.1.295**. The plugin
route needs **[`uv`](https://docs.astral.sh/uv/) on your PATH**.

---

## 0.0.32 — "The review window is readable and works from the keyboard, a change opens as the whole file, and mokata reads git the same way whatever your git config says."

**⚠ Before you upgrade.** A spec must now state its non-goals: `spec_emit`, `spec_amend` and `mokata spec emit`
refuse a spec with no `non_goals` (`[]` says there are none). The first MCP tool list is the core 27 of 74 tools,
from 38; `tools_load` adds the rest, and every tool can still be called by name. What counts as a test is decided by
where the file sits: inside the repository's test folder, or a form a runner collects beside the code, so
`src/test_utils.py` is now gated as implementation. A session not bound to a run is policed only when exactly one
run is free; otherwise its gates are off and mokata says so. The window's list routes answer 200 rows per page.
mokata reads git output with your global and system git config set aside, apart from the keys that say what your
files mean. The window uses your system fonts.

**A readable window.** One type scale, plain words, one filled button per screen, and one sentence above the diff
that says how many acceptance criteria are proven and whether the gates passed.

**Usable from the keyboard and a screen reader.** Ctrl+\` leaves the terminal on every system, dialogs keep and
return focus, every control shows the same focus ring, state indicators reach 3:1 contrast in all four themes, every
tab is reachable at 320 px, and the graph has a keyboard list. An automated accessibility check runs over every
screen in the browser tests.

**A workspace.** Panels resize by drag and keyboard and remember their size; the terminal can sit below or beside
your code; a change opens as the full file with the changed lines marked in place; git-ignored files are hidden in
the explorer; sessions carry short titles; and after an upgrade one quiet line says what is new.

**Stability.** Your git config no longer changes what mokata parses, and LFS and other filter drivers are honoured.
A worktree removal no longer deletes untracked work your config hid. A full disk or read-only folder gives one clear
message, file names with non-ASCII characters read correctly, a memory store mokata cannot read is refused rather
than read as empty, and the window's lists are paged.

**🔒 Security.** Explaining a change starts a model run only from an unlocked terminal; lock files are created
readable by you alone; the check on commands that read the passphrase file looks inside shell wrappers.

Nothing here is a measured gain: the router's held-out precision is the same as in 0.0.31, and the thirteen skill
upgrades kept without a gain were not measured again.

## Known limitations
- **Approval residue.** The passphrase stops an agent that cannot see you type. It cannot stop a tool that
  scripts a browser on the review window while you type, or you telling someone the passphrase. The early
  refusal of an agent's command is a text match: a program the agent writes and runs outside every hook is
  not seen, though it still cannot approve without the passphrase.
- **Not every write waits for your approval.** MCP write proposals are staged until you run
  `mokata approve <id>`. These MCP tools record evidence directly, with no proposal and no approval:
  `baseline`, `explain_save`, `progress_mark`, `review_record`, `run_finish` and `session_save`;
  `review_record` is the evidence `ship` accepts that the review ran, and the agent records it itself.
  From an agent shell with no terminal and no `--yes`, these commands ask nothing and write directly:
  `export`, `mcp install`, `memory export`, `plan export`, `playbook`, `progress finish`,
  `progress fix-attempt`, `progress mark`, `progress record-review`, `progress working-set` and
  `vault pull`. The other command-line writes ask at a terminal or take `--yes`; that is a step on the
  audit ledger, not proof of a person, and an agent with a shell can pass it. The security page lists
  these commands from what the code does.
- **The trust dial needs no passphrase.** `mokata config set settings.trust.mcp <level> --yes` changes it
  without one, so an agent with a shell can loosen it. `settings.trust.cli` is accepted and enforces
  nothing.
- **A failing test an agent wrote counts as a failure.** An observed failure is not tied to the spec's test
  ids, so a test that only asserts false is a valid red.
- **Anyone who can ask for an approval can lock you out of it.** Five wrong answers lock every approval; the
  IDE routes each hold three tries per server, and a viewer can use them up.
- **Two IDE actions are not behind the passphrase:** Health's update button and the run-tests click. The
  language-server trust card still prints a one-time code to the server's terminal.
- **A blind write can still replace an unreadable state file** that an update would refuse.
- **The refusal of an agent's read of the passphrase file reads only the command's words.** It reads
  inside shell wrappers and escapes, but it does not see what exists only when the command runs: a path
  built in a variable, text decoded at run time (`base64 -d | sh`), or a script file
  (`powershell -File x.ps1`). A path reached relative to a `cd`, or spelled as an 8.3 short name, is not
  seen either. The file holds only a slow hash; the passphrase's length and the cost of each guess stand
  behind it.
- **Windows: the passphrase file's location follows `%USERPROFILE%`.** A program started with another
  `USERPROFILE` looks for the file there. On macOS and Linux the location comes from the account, not the
  environment.
- **A secret split across lines is joined only so far.** Three or more blank or comment lines between the
  pieces, a block comment (`/* */`) or an SQL `--` comment between them, a string that itself spans lines,
  more than 8 pieces or 2048 characters are not joined.
- **First run: 109 older fix messages are not yet in the one place.** They are listed, shrink-only, in a test
  data file, and the costs the first run shows are provisional.
- **The CodeQL baseline check reports but does not refuse** until a read of zero critical and zero high
  alerts has been seen; JavaScript and workflow files are not scanned.
- **Windows test runs.** A test command that resolves only to a batch file (`mvn.cmd`, `gradlew.bat`,
  an explicit `.cmd`/`.bat`, or one spelled with a trailing dot such as `run.cmd.`) or to a command
  host (`cmd.exe`, `powershell.exe`) cannot be run by mokata: it is refused before anything starts,
  the IDE re-run is disabled and the gated merge is not possible for that project, because the merge
  needs mokata's own suite result and merge-override does not substitute for it. Set the test command
  to a real executable (for example `node <runner.js>`), or merge that project from macOS, Linux or
  WSL.
- **Windows batch files found on PATH.** A `.bat` or `.cmd` on PATH that a status-line or baseline
  line names is run by its absolute path, but cmd reads the batch's own body with your repository as
  the current folder, so a command inside it can be found in the repository. A PATH entry inside the
  repository (a repo-local virtual environment, for example) is now resolved like any other.
- **Stopping a suite over MCP.** There is no separate stop operation: a told-running suite that keeps
  printing, or any suite with `silence_seconds` set to `0`, is stopped by cancelling the request (or
  re-calling and cancelling it) or by ending the server. A command that starts its own session
  (`setsid`) escapes the process-group end on POSIX, though ending the server still reaches it.
  An unattended `graph adopt --yes` has no time limit.
- **A changed working tree is detected by HEAD, status, size and modification time.** An edit to a
  gitignored file, or a same-size edit with its modification time restored, is not seen, so a
  re-call can be joined to the earlier run.
- **Spec checks in team mode.** Any teammate's decision write makes open spec-check results stale;
  re-run them before merging.
- **MCP.** The MCP server clears `GIT_ASKPASS`, so an https credential that comes only from an
  askpass helper (for example VS Code's) is not used by `vault_push` or `worktree_merge`. The
  `remember` tool reports a bad date in an intention (for example month 13) as "an intention needs
  a due condition" rather than as a bad date.
- **Plugin route:** for a short time during a release the marketplace can offer a version that PyPI
  does not serve yet. `mokata doctor --plugin` says so; wait and retry.
- **File privacy.** On a disk without access control (FAT, exFAT, some network mounts) a file the
  disk reports as yours is accepted, and the files are only as private as the disk. Files under `.mokata/runs/` are written
  with your normal file permissions (your umask); they hold run state, not tokens. ReFS file ids,
  UNC and NFS spellings of a repository path, and Windows reparse points at file creation are not
  verified (no test machine).
- **Containment.** A linked worktree's or submodule's git directory outside the repository is
  judged a moment later than the repository's own stores, so a swap at exactly that moment can still
  be seen. Bind mounts inside the repository, and a hard link inside it to a file outside, are that
  file; mokata cannot tell them apart.
- **Hook timings.** The first hook after an install or upgrade pays a one-time compile. On a very
  large progress log (8 MiB), the session-start hook can run above its 150 ms target. Hook limits on
  Linux and Windows are the macOS measurements times 2, not measured on those systems.
- **Redaction.** In rare shapes a few bytes of a private key's last line can be left (a 1-3
  character last line, a key written with two different comment styles, a line split around a
  variable), and one line right after a key with no header can be hidden as well. PGP and PKCS#12
  bodies are caught by their marker or file suffix only. A project tag whose only lowercase piece is
  a short function word or a hex-looking word is not treated as a tag.
- **Proof.** On Windows, a symlink written with `/` and `..` never proves, and a test reached through
  a junction never proves at HEAD. Hard links and bind mounts are the same bytes under two names;
  mokata cannot tell them apart.
- **Callers and Callees.** Callees from the code graph miss calls made in a decorator or a default
  argument, and a recursive function does not list itself. Without a language server the first
  answer waits for one index of the repository (shared, with progress and Cancel); two such waits
  can hold up a third question until one is cancelled.
- **Language server:** trust is not bound to the server's command line, and the trust status says
  so. A pnpm `global-dir` set in `.npmrc`, or a yarn `global-folder` set only in `.yarnrc`, is not
  read, so that server is not found (mokata says so and runs nothing). Hover, definition and
  references have no silence limit; they wait behind their job's Cancel.
- **Very large TypeScript repositories:** the first ripple page is fast, but the fully resolved
  picture (Continue) still takes about 195 seconds on the measured tree.
- **Review window.** The image pixel difference is shown but feeds no gate. The editor tabs have no
  arrow-key movement. A table count that fails with no reason prints `not counted: undefined`.
- **Setup.** `mokata unsetup` reformats a `settings.json` that uses an inline array or object
  in a layout Python's JSON writer cannot reproduce (the content is unchanged). `.code-review-graph/`
  stays after unwire (it is data, not wiring). A plugin installed before any Claude session ran is
  not detected, so the wizard asks as before. With the embedding model not yet downloaded, the
  notice says the engine could not be loaded.
- **Command hints.** One message (pgvector unavailable during a memory migration) still suggests
  `mokata team init --vector`; `mokata team init` has no `--vector` option. Some messages print the
  plugin form `/mokata:<name>` where a shorter form would also work; it is always valid.
- **`mokata index` is Python only.** Impact and blast radius from it do not cover Go, TypeScript,
  Rust or Java; the command says so.
- **The `.git/hooks` and `.git/config` gate has limits** (described in `docs/security.md`). It does
  not see a computed `cd` (`cd "$D"`, `cd -`, `popd`), Bash mokata cannot parse (variables, `eval`,
  heredoc-fed interpreters, `find -exec`, `xargs`), or commands that change config as a side effect
  (`git remote add`, `git push -u`, `git branch -u`); a hard link to `.git/config` is not seen on
  FAT, exFAT or some SMB shares. Approving the proposal takes your approval passphrase; the gate makes
  the write visible. Writes to `.gitattributes`, `.git/info/attributes` and `.gitmodules` are not gated, nor are
  global git config keys other than `core.hooksPath` (for example `core.sshCommand`).
- **The gated merge commit is unsigned** (`mokata worktree merge` runs no signing program).
- **Team audit.** The shared team audit log carries absolute local file paths from `init`, so a
  teammate sees your home and folder names; on macOS a repository under `$TMPDIR` can make the
  publish refuse (a random folder name is scored as a token).
- **CSV:** a single record over 64 MiB is refused; a keyed comparison of 1,000,000 rows in reverse
  order takes about 71 seconds (measured for 0.0.27); a keyed comparison matches keys exactly, so
  case matters, and there is no regex filter.
- **On a case-sensitive disk a directory named `.Git` is refused.**
- **Not in this release, and not scheduled:** hunk-level stage and discard, PR review submit and
  other git hosts.
- **Carried over from earlier releases, not re-verified for this release:** the Windows IDE terminal
  and the `.cmd` hook launcher are not verified on a real Windows desktop; Windows 8.3 short names
  and alternate streams are not verified for the IDE's file reads on a real Windows desktop; on
  Windows a spec proposal can wait ~20 s while another mokata process writes the same run's state;
  follow mode is unproven against a real `claude` session; runs created before 0.0.26 keep the
  previous re-entry behaviour until a new run is registered; a restarted MCP server is recognised
  only within two launcher processes of Claude's hooks; the clean-machine install workflow has not
  run on a release runner.
- **An unlocked IDE terminal is a shell the gates do not see.** After you type the passphrase it stays
  unlocked until you press Lock or type nothing for 10 minutes; typing at least once every 10 minutes keeps
  it unlocked with no upper limit. While it is unlocked, an agent driving your browser, or another process
  running as you, can use it. Browsers do not keep the unlock cookie apart per port.
- **The first MCP tool list is the core 27 of 74 tools.** A client that ignores the list-changed notice
  sees only those until it calls `tools_load`; every tool can still be called by name.
- **The routing suggestion is a word-matching guess.** It can name the wrong command, and it says nothing
  when no command is a clear match. On its held-out prompts it is right 115 times in 126 (0.913); the
  95% interval of that figure reaches down to 0.850. It only suggests; set `settings.route.hint` to `off`
  to silence it.
- **The skill upgrades are not shown to improve results.** A live comparison with and without each upgrade
  ran three times per task: too few runs to publish a gain, and on most of its tasks both versions did
  equally well. The change that loads the skills' shared text once could not be compared.
- **The small route can refuse a small change.** It refuses when it cannot find the run's own tree or the
  branch's base, when the change touches the files that enforce mokata's gates, and after three small specs
  on a branch since the last standard one; two branches cut from the same commit share that count.
- **Caught errors are counted, not shown.** The count files are local, and no mokata command reads them.
  The helper `mokata update` runs outside the package records none, and a process killed before it exits
  (a hook stopped at its timeout) loses its counts.
- **The independent review pass can run on the same model as the work.** It uses a different model family
  when one is available; otherwise it runs anyway and `ship` says "same model". Its High and Medium
  findings fail the review; `settings.review.whole_code` set to `off` skips it.
- **A brainstorm page is bounded.** It follows calls to a fixed depth and count; where a bound is hit the
  page says `truncated`. A saved page whose record is missing or unreadable is listed as "unreadable,
  regenerate" and never opened.
- **Brainstorm does not record the non-goals it hears.** The spec must state them; a non-goal that should
  be enforced also belongs in the spec's deferred scope.
- **The Full file view is plain.** It has no syntax highlighting, outline or find, and a very large file
  is drawn whole. Line-level highlights and the criterion, test and gate notes stay on the Diff view.
- **File tabs cannot be reordered,** and there is no "close others" or overflow list. A file Claude opens
  with `ide_open` opens in every window on that repository.
- **Git reads with your config set aside cost one more git call.** The first git read in each mokata
  process asks git once for the keys it keeps (in a private temporary file, removed when the process
  exits).
- **Not verified on Windows for this release:** a repository whose files Windows cannot create (`aux.txt`,
  a 300-character path), the test-folder decision's path spelling and links, the route report's per-
  repository marks, and line-ending and excludes settings read through the git config door. They pass on
  macOS; no Windows run has graded them.
